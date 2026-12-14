import io
import os
import subprocess
import sys
import threading
import uuid

import pytest
from conftest import login
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_chat import new_chat, png_bytes, send

from app.models import GenerationJob


def enabled(setup_app):
    app, client, _ = setup_app
    login(app, client)
    app.state.settings.generation_enabled = True
    return app, client, new_chat(client)


def test_new_jobs_queue_but_old_jobs_remain_pending(setup_app):
    app, client, _ = setup_app
    login(app, client)
    chat = new_chat(client)
    old = send(client, chat).json()["messages"][1]["job"]
    app.state.settings.generation_enabled = True
    result = send(client, chat)
    assert result.status_code == 201
    assert result.json()["messages"][1]["job"]["status"] == "queued"
    assert client.get(f"/api/generation/jobs/{old['id']}").json()["status"] == "awaiting_service"


def test_active_model_accepts_reference_and_nonsquare(setup_app):
    _, client, chat = enabled(setup_app)
    assert (
        send(client, chat, files=[("files", ("ref.png", png_bytes(), "image/png"))]).status_code
        == 201
    )
    response = client.post(
        f"/api/conversations/{chat}/messages",
        data={
            "text": "fox",
            "client_message_id": str(uuid.uuid4()),
            "aspect_ratio": "16:9",
        },
    )
    assert response.status_code == 201
    assert len(client.get(f"/api/conversations/{chat}/messages").json()["messages"]) == 4
    capabilities = client.get("/api/generation/capabilities").json()
    assert capabilities["aspect_ratios"] == ["1:1", "16:9", "9:16", "4:3", "3:4"]
    assert capabilities["reference_images"] is True


def test_queue_limit_is_per_account_and_replay_does_not_consume_slot(setup_app):
    _, client, chat = enabled(setup_app)
    key = str(uuid.uuid4())
    first = send(client, chat, key=key)
    assert first.status_code == 201
    assert send(client, new_chat(client)).status_code == 201
    assert send(client, chat).status_code == 201
    assert send(client, chat).status_code == 429
    replay = send(client, chat, key=key)
    assert replay.status_code == 200
    assert replay.json()["messages"][1]["job"]["id"] == first.json()["messages"][1]["job"]["id"]


def fake_cli(tmp_path, settings, body):
    repo = tmp_path / "fake engine with spaces"
    repo.mkdir()
    module = repo / "h3_engine.py"
    module.write_text("import sys, pathlib, os, time\n" + body, encoding="utf-8")
    settings.h3_python = sys.executable
    settings.h3_repo = repo
    settings.h3_model_dir = repo
    settings.generation_work_dir = tmp_path / "work"
    return repo


def test_worker_runs_real_subprocess_and_publishes_private_image(setup_app, tmp_path):
    from app.generation.worker import run_one

    app, client, chat = enabled(setup_app)
    prompt = 'fox " $HOME; echo secret'
    image_bytes = io.BytesIO()
    Image.new("RGB", (4096, 4096), "coral").save(image_bytes, "PNG")
    fixture = image_bytes.getvalue()
    fake_cli(
        tmp_path,
        app.state.settings,
        f"assert sys.argv[1:4] == ['generate', '--model-dir', str(pathlib.Path.cwd())]\n"
        f"assert sys.argv[sys.argv.index('--prompt')+1] == {prompt!r}\n"
        f"pathlib.Path(sys.argv[sys.argv.index('--output')+1]).write_bytes({fixture!r})\n",
    )
    job = send(client, chat, prompt).json()["messages"][1]["job"]
    assert run_one(app.state.engine, app.state.settings, threading.Event()) is True
    updated = client.get(f"/api/generation/jobs/{job['id']}").json()
    assert updated["status"] == "succeeded" and updated["enhanced_prompt"] is None
    history = client.get(f"/api/conversations/{chat}/messages").json()["messages"]
    image = history[-1]["attachments"][0]
    assert Image.open(io.BytesIO(client.get(image["url"]).content)).size == (4096, 4096)
    login(app, client, "654321@qq.com")
    assert client.get(image["url"]).status_code == 404
    assert list(app.state.settings.generation_work_dir.iterdir()) == []


@pytest.mark.parametrize(
    "body", ["raise RuntimeError('PRIVATE SECRET')\n", "time.sleep(60)\n", "pass\n"]
)
def test_process_failure_timeout_and_missing_output_are_safe(setup_app, tmp_path, body):
    from app.generation.worker import run_one

    app, client, chat = enabled(setup_app)
    fake_cli(tmp_path, app.state.settings, body)
    app.state.settings.generation_timeout_seconds = 1
    job = send(client, chat).json()["messages"][1]["job"]
    assert run_one(app.state.engine, app.state.settings, threading.Event())
    updated = client.get(f"/api/generation/jobs/{job['id']}").json()
    assert updated["status"] == "failed"
    assert "PRIVATE" not in updated["error_message"]
    assert len(client.get(f"/api/conversations/{chat}/messages").json()["messages"]) == 2


def test_restart_fails_interrupted_only_and_deleted_job_is_skipped(setup_app):
    from app.generation.worker import claim_next, recover_interrupted

    app, client, chat = enabled(setup_app)
    running = send(client, chat).json()["messages"][1]["job"]
    setup_app[2][0] += 1
    queued = send(client, chat).json()["messages"][1]["job"]
    assert claim_next(app.state.engine)[0] == running["id"]
    recover_interrupted(app.state.engine)
    assert client.get(f"/api/generation/jobs/{running['id']}").json()["status"] == "failed"
    assert client.get(f"/api/generation/jobs/{queued['id']}").json()["status"] == "queued"
    client.delete(f"/api/conversations/{chat}")
    assert claim_next(app.state.engine) is None


def test_full_resolution_output_above_upload_limit_is_preserved(setup_app):
    from app.chat.pipeline import publish_result, set_job_state

    app, client, chat = enabled(setup_app)
    job = send(client, chat).json()["messages"][1]["job"]
    output = io.BytesIO()
    Image.frombytes("RGB", (4096, 4096), os.urandom(4096 * 4096 * 3)).save(output, "PNG")
    assert len(output.getvalue()) > 8 * 1024 * 1024
    set_job_state(app.state.engine, job["id"], "processing")
    publish_result(app.state.engine, job["id"], "图片已生成", [output.getvalue()])
    history = client.get(f"/api/conversations/{chat}/messages").json()["messages"]
    attachment = history[-1]["attachments"][0]
    assert (attachment["width"], attachment["height"]) == (4096, 4096)
    with Session(app.state.engine) as db:
        assert db.scalar(select(GenerationJob.status)) == "succeeded"


@pytest.mark.parametrize("size,format", [((12, 9), "PNG"), ((4096, 4096), "JPEG")])
def test_model_output_must_be_exact_4k_png(setup_app, tmp_path, size, format):
    from app.generation.worker import run_one

    app, client, chat = enabled(setup_app)
    data = io.BytesIO()
    Image.new("RGB", size, "coral").save(data, format)
    repo = fake_cli(
        tmp_path,
        app.state.settings,
        "pathlib.Path(sys.argv[sys.argv.index('--output')+1]).write_bytes("
        "pathlib.Path('fixture').read_bytes())\n",
    )
    (repo / "fixture").write_bytes(data.getvalue())
    job = send(client, chat).json()["messages"][1]["job"]
    run_one(app.state.engine, app.state.settings, threading.Event())
    assert client.get(f"/api/generation/jobs/{job['id']}").json()["status"] == "failed"


@pytest.mark.skipif(os.name != "posix", reason="Production Linux process-group shutdown")
def test_timeout_kills_inference_descendants(setup_app, tmp_path):
    from app.generation.h3 import GenerationFailure, generate

    app, _, _ = enabled(setup_app)
    repo = fake_cli(
        tmp_path,
        app.state.settings,
        "import subprocess\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "pathlib.Path('child.pid').write_text(str(child.pid))\n"
        "time.sleep(60)\n",
    )
    app.state.settings.generation_timeout_seconds = 1
    with pytest.raises(GenerationFailure):
        generate(app.state.settings, "fox", threading.Event())
    pid = int((repo / "child.pid").read_text())
    # A killed process can remain as a zombie until its subreaper collects it.
    state = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], check=False, capture_output=True, text=True
    )
    assert state.returncode != 0 or state.stdout.strip().startswith("Z")
