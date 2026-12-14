import io
import threading
import uuid

import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_chat import png_bytes
from test_generation import enabled, fake_cli

from app.models import ChatAttachment


def submit(client, chat, *, ratio="16:9", resolution="1K", files=None, key=None):
    return client.post(
        f"/api/conversations/{chat}/messages",
        data={
            "text": "change the sky",
            "client_message_id": key or str(uuid.uuid4()),
            "aspect_ratio": ratio,
            "resolution": resolution,
        },
        files=files,
    )


def test_reference_and_resolution_round_trip_and_replay(setup_app):
    app, client, chat = enabled(setup_app)
    key = str(uuid.uuid4())
    files = [
        ("files", ("a.png", png_bytes(), "image/png")),
        ("files", ("b.png", png_bytes(), "image/png")),
    ]
    response = submit(client, chat, files=files, key=key)
    assert response.status_code == 201
    messages = response.json()["messages"]
    job = messages[1]["job"]
    assert (job["resolution"], job["width"], job["height"]) == ("1K", 1024, 576)
    assert len(messages[0]["attachments"]) == 2
    assert submit(client, chat, key=key).status_code == 200
    with Session(app.state.engine) as db:
        refs = db.scalars(select(ChatAttachment).order_by(ChatAttachment.position)).all()
        assert [ref.position for ref in refs] == [0, 1]
    assert client.get("/api/generation/capabilities").json()["reference_images"] is True
    assert client.get("/api/generation/capabilities").json()["resolutions"] == ["1K", "2K", "4K"]


@pytest.mark.parametrize("resolution", ["8K", "", "4096", "../secret"])
def test_invalid_resolution_saves_nothing(setup_app, resolution):
    _, client, chat = enabled(setup_app)
    assert submit(client, chat, resolution=resolution).status_code == 422
    assert client.get(f"/api/conversations/{chat}/messages").json()["messages"] == []


def test_paused_worker_preserves_queued_request(setup_app):
    from app.generation.worker import run_one

    app, client, chat = enabled(setup_app)
    app.state.settings.generation_paused = True
    response = submit(client, chat)
    assert response.status_code == 201
    job = response.json()["messages"][1]["job"]
    assert run_one(app.state.engine, app.state.settings, threading.Event()) is False
    assert client.get(f"/api/generation/jobs/{job['id']}").json()["status"] == "queued"
    assert client.get("/api/generation/capabilities").json()["paused"] is True
    assert "GPU" in response.json()["messages"][1]["text"]


def test_worker_passes_reference_bytes_and_dimensions_without_shell(setup_app, tmp_path):
    from app.generation.worker import run_one

    app, client, chat = enabled(setup_app)
    second_image = io.BytesIO()
    Image.new("RGB", (24, 15), "blue").save(second_image, "PNG")
    first, second = png_bytes(), second_image.getvalue()
    output = io.BytesIO()
    Image.new("RGB", (1024, 576), "coral").save(output, "PNG")
    repo = fake_cli(
        tmp_path,
        app.state.settings,
        "assert sys.argv[sys.argv.index('--width')+1] == '1024'\n"
        "assert sys.argv[sys.argv.index('--height')+1] == '576'\n"
        "refs=[pathlib.Path(sys.argv[i+1]) for i,x in enumerate(sys.argv) if x=='--reference']\n"
        "assert len(refs)==2 and all(p.is_file() for p in refs)\n"
        "assert all(p.parent==pathlib.Path(sys.argv[sys.argv.index('--output')+1]).parent for p in refs)\n"
        "assert refs[0].read_bytes()==pathlib.Path('ref0').read_bytes()\n"
        "assert refs[1].read_bytes()==pathlib.Path('ref1').read_bytes()\n"
        "pathlib.Path(sys.argv[sys.argv.index('--output')+1]).write_bytes(pathlib.Path('fixture').read_bytes())\n",
    )
    (repo / "fixture").write_bytes(output.getvalue())
    response = submit(
        client,
        chat,
        files=[
            ("files", ("../../secret.png", first, "image/png")),
            ("files", ("other.png", second, "image/png")),
        ],
    )
    assert response.status_code == 201
    refs = response.json()["messages"][0]["attachments"]
    for i, ref in enumerate(refs):
        (repo / f"ref{i}").write_bytes(client.get(ref["url"]).content)
    job = response.json()["messages"][1]["job"]
    assert run_one(app.state.engine, app.state.settings, threading.Event())
    assert client.get(f"/api/generation/jobs/{job['id']}").json()["status"] == "succeeded"
    history = client.get(f"/api/conversations/{chat}/messages").json()["messages"]
    assert (history[-1]["attachments"][0]["width"], history[-1]["attachments"][0]["height"]) == (
        1024,
        576,
    )
    assert list(app.state.settings.generation_work_dir.iterdir()) == []


@pytest.mark.parametrize(
    "ratio,expected",
    [
        ("1:1", (1024, 1024)),
        ("16:9", (1024, 576)),
        ("9:16", (576, 1024)),
        ("4:3", (1024, 768)),
        ("3:4", (768, 1024)),
    ],
)
@pytest.mark.parametrize("resolution,scale", [("1K", 1), ("2K", 2), ("4K", 4)])
def test_output_dimensions(ratio, expected, resolution, scale):
    from app.generation.options import dimensions

    assert dimensions(ratio, resolution) == tuple(n * scale for n in expected)


def test_non_square_verified_watermark_preserves_bytes_and_rejects_changed_size(
    setup_app, tmp_path
):
    from test_watermark import fake_watermark

    from app.generation.process import GenerationFailure
    from app.generation.watermark import apply_watermark

    app, _, _ = enabled(setup_app)
    fake_watermark(tmp_path, app.state.settings, size=(1024, 576))
    app.state.settings.generation_work_dir = tmp_path / "work"
    source = io.BytesIO()
    Image.new("RGB", (1024, 576), "coral").save(source, "PNG")
    data, proof = apply_watermark(
        app.state.settings, source.getvalue(), "123", threading.Event(), expected_size=(1024, 576)
    )
    assert data == source.getvalue() and proof.watermark_id == "123"
    with pytest.raises(GenerationFailure):
        apply_watermark(
            app.state.settings,
            source.getvalue(),
            "123",
            threading.Event(),
            expected_size=(576, 1024),
        )


def test_reference_only_active_request_requires_edit_instruction(setup_app):
    _, client, chat = enabled(setup_app)
    response = client.post(
        f"/api/conversations/{chat}/messages",
        data={"client_message_id": str(uuid.uuid4())},
        files=[("files", ("ref.png", png_bytes(), "image/png"))],
    )
    assert response.status_code == 422
    assert client.get(f"/api/conversations/{chat}/messages").json()["messages"] == []
