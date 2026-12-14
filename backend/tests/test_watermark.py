import hashlib
import io
import sys
import threading
import time

import pytest
from sqlalchemy.orm import Session
from test_chat import png_bytes, send
from test_generation import enabled, fake_cli

from app.models import GenerationJob


def test_health_requires_watermark_migration(setup_app):
    from alembic import command
    from alembic.config import Config

    app, client, _ = setup_app
    migration = Config("alembic.ini")
    migration.attributes["settings"] = app.state.settings
    command.downgrade(migration, "0004")
    try:
        assert client.get("/api/health").status_code == 503
    finally:
        command.upgrade(migration, "head")


def test_migration_roundtrip_preserves_existing_attachments(setup_app):
    from alembic import command
    from alembic.config import Config

    from app.chat.pipeline import publish_result, set_job_state

    app, client, chat = enabled(setup_app)
    job = send(client, chat).json()["messages"][1]["job"]
    set_job_state(app.state.engine, job["id"], "processing")
    publish_result(app.state.engine, job["id"], "old image", [png_bytes()])
    image = client.get(f"/api/conversations/{chat}/messages").json()["messages"][-1]["attachments"][
        0
    ]
    original = client.get(image["url"]).content
    migration = Config("alembic.ini")
    migration.attributes["settings"] = app.state.settings
    command.downgrade(migration, "0004")
    command.upgrade(migration, "head")
    assert client.get(image["url"]).content == original
    metadata = client.get(f"/api/conversations/{chat}/messages").json()["messages"][-1][
        "attachments"
    ][0]
    assert metadata["watermark_id"] is None and metadata["watermark_verified"] is False


def marked_png():
    from PIL import Image

    output = io.BytesIO()
    image = Image.new("RGB", (4096, 4096), "coral")
    image.save(output, "PNG", icc_profile=b"sRGB-test-profile")
    return output.getvalue()


def test_claim_reserves_stable_string_watermark_id(setup_app):
    from app.generation.worker import claim_next

    app, client, chat = enabled(setup_app)
    app.state.settings.watermark_enabled = True
    job = send(client, chat).json()["messages"][1]["job"]
    claim_next(app.state.engine, watermark_enabled=True)
    with Session(app.state.engine) as db:
        value = db.get(GenerationJob, job["id"]).watermark_id
        assert isinstance(value, str) and 0 < int(value) < 2**61
        db.get(GenerationJob, job["id"]).status = "queued"
        db.commit()
    claim_next(app.state.engine, watermark_enabled=True)
    with Session(app.state.engine) as db:
        assert db.get(GenerationJob, job["id"]).watermark_id == value


def test_verified_bytes_hash_and_metadata_survive_publication_unchanged(setup_app):
    from app.chat.pipeline import publish_result
    from app.generation.watermark import WatermarkProof
    from app.generation.worker import claim_next

    app, client, chat = enabled(setup_app)
    job = send(client, chat).json()["messages"][1]["job"]
    claim_next(app.state.engine, watermark_enabled=True)
    with Session(app.state.engine) as db:
        watermark_id = db.get(GenerationJob, job["id"]).watermark_id
    data = marked_png()
    proof = WatermarkProof(watermark_id, hashlib.sha256(data).hexdigest())
    output = publish_result(app.state.engine, job["id"], "图片已生成", [data], watermark=proof)
    assert publish_result(app.state.engine, job["id"], "重复", [data], watermark=proof) == output
    history = client.get(f"/api/conversations/{chat}/messages").json()["messages"]
    image = history[-1]["attachments"][0]
    assert image["watermark_id"] == watermark_id
    assert image["watermark_verified"] is True
    stored = client.get(image["url"]).content
    assert stored == data
    assert image["output_sha256"] == hashlib.sha256(stored).hexdigest()


@pytest.mark.parametrize("wrong", ["hash", "id", "missing"])
def test_publication_rejects_unproven_watermark_without_partial_messages(setup_app, wrong):
    from app.chat.pipeline import publish_result
    from app.generation.watermark import WatermarkProof
    from app.generation.worker import claim_next

    app, client, chat = enabled(setup_app)
    job = send(client, chat).json()["messages"][1]["job"]
    claim_next(app.state.engine, watermark_enabled=True)
    with Session(app.state.engine) as db:
        watermark_id = db.get(GenerationJob, job["id"]).watermark_id
    data = png_bytes()
    proof = WatermarkProof(watermark_id, hashlib.sha256(data).hexdigest())
    if wrong == "hash":
        proof = WatermarkProof(watermark_id, "0" * 64)
    elif wrong == "id":
        proof = WatermarkProof(str((int(watermark_id) % (2**61 - 1)) + 1), proof.sha256)
    else:
        proof = None
    with pytest.raises(ValueError):
        publish_result(app.state.engine, job["id"], "bad", [data], watermark=proof)
    assert len(client.get(f"/api/conversations/{chat}/messages").json()["messages"]) == 2


def fake_watermark(tmp_path, settings, *, failure=None, size=(4096, 4096)):
    tool = tmp_path / "postprocess.py"
    tool.write_text(
        "import hashlib,json,pathlib,sys,time\n"
        "assert sys.argv[1] == 'process'\n"
        "source,output=map(pathlib.Path,sys.argv[2:4])\n"
        "value=sys.argv[sys.argv.index('--watermark-id')+1]\n"
        "pathlib.Path('watermark.started').touch()\n"
        + ("time.sleep(60)\n" if failure == "timeout" else "")
        + ("raise RuntimeError('PRIVATE-SECRET')\n" if failure == "crash" else "")
        + "output.write_bytes(source.read_bytes())\n"
        + f"data={{'status':'ready','watermark_verified':True,'format':'png','width':{size[0]},'height':{size[1]},"
        "'watermark_id':value,'output_sha256':hashlib.sha256(output.read_bytes()).hexdigest()}\n"
        + ("data['watermark_id']='0'\n" if failure == "id" else "")
        + ("data['output_sha256']='0'*64\n" if failure == "hash" else "")
        + ("output.write_bytes(b'bad')\n" if failure == "altered" else "")
        + ("data['watermark_verified']=False\n" if failure == "unverified" else "")
        + "print(json.dumps(data))\n",
        encoding="utf-8",
    )
    settings.watermark_python = sys.executable
    settings.watermark_tool = tool
    settings.watermark_enabled = True
    return tool


def test_adapter_checks_real_subprocess_json_and_exact_bytes(setup_app, tmp_path):
    from app.generation.watermark import apply_watermark

    app, _, _ = enabled(setup_app)
    fake_watermark(tmp_path, app.state.settings)
    app.state.settings.generation_work_dir = tmp_path / "work"
    data = marked_png()
    marked, proof = apply_watermark(
        app.state.settings, data, "2305843009213693951", threading.Event()
    )
    assert marked == data
    assert proof.watermark_id == "2305843009213693951"
    assert proof.sha256 == hashlib.sha256(data).hexdigest()
    assert list(app.state.settings.generation_work_dir.iterdir()) == []


def test_worker_publishes_verified_watermark_metadata(setup_app, tmp_path):
    from app.generation.worker import run_one

    app, client, chat = enabled(setup_app)
    fake_watermark(tmp_path, app.state.settings)
    repo = fake_cli(
        tmp_path,
        app.state.settings,
        "pathlib.Path(sys.argv[sys.argv.index('--output')+1]).write_bytes("
        "pathlib.Path('fixture').read_bytes())\n",
    )
    original = marked_png()
    (repo / "fixture").write_bytes(original)
    job = send(client, chat).json()["messages"][1]["job"]
    assert run_one(app.state.engine, app.state.settings, threading.Event())
    assert client.get(f"/api/generation/jobs/{job['id']}").json()["status"] == "succeeded"
    image = client.get(f"/api/conversations/{chat}/messages").json()["messages"][-1]["attachments"][
        0
    ]
    assert image["watermark_verified"] is True
    assert image["output_sha256"] == hashlib.sha256(original).hexdigest()
    assert client.get(image["url"]).content == original


@pytest.mark.parametrize("failure", ["timeout", "crash", "id", "hash", "altered", "unverified"])
def test_watermark_failure_never_publishes_unmarked_original(setup_app, tmp_path, failure):
    from app.generation.worker import run_one

    app, client, chat = enabled(setup_app)
    fake_watermark(tmp_path, app.state.settings, failure=failure)
    app.state.settings.watermark_timeout_seconds = 1
    repo = fake_cli(
        tmp_path,
        app.state.settings,
        "pathlib.Path(sys.argv[sys.argv.index('--output')+1]).write_bytes("
        "pathlib.Path('fixture').read_bytes())\n",
    )
    (repo / "fixture").write_bytes(marked_png())
    job = send(client, chat).json()["messages"][1]["job"]
    assert run_one(app.state.engine, app.state.settings, threading.Event())
    status = client.get(f"/api/generation/jobs/{job['id']}").json()
    assert status["status"] == "failed" and "PRIVATE" not in status["error_message"]
    assert len(client.get(f"/api/conversations/{chat}/messages").json()["messages"]) == 2


def test_cancellation_during_watermark_never_publishes_original(setup_app, tmp_path):
    from app.generation.worker import run_one

    app, client, chat = enabled(setup_app)
    fake_watermark(tmp_path, app.state.settings, failure="timeout")
    app.state.settings.watermark_timeout_seconds = 10
    repo = fake_cli(
        tmp_path,
        app.state.settings,
        "pathlib.Path(sys.argv[sys.argv.index('--output')+1]).write_bytes("
        "pathlib.Path('fixture').read_bytes())\n",
    )
    (repo / "fixture").write_bytes(marked_png())
    job = send(client, chat).json()["messages"][1]["job"]
    stop = threading.Event()
    started = tmp_path / "watermark.started"

    def cancel_after_start():
        deadline = time.monotonic() + 8
        while not started.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        stop.set()

    cancellation = threading.Thread(target=cancel_after_start)
    cancellation.start()
    try:
        run_one(app.state.engine, app.state.settings, stop)
    finally:
        cancellation.join(timeout=10)
    assert started.exists()
    status = client.get(f"/api/generation/jobs/{job['id']}").json()
    assert status["status"] == "failed" and "中断" in status["error_message"]
    assert len(client.get(f"/api/conversations/{chat}/messages").json()["messages"]) == 2
