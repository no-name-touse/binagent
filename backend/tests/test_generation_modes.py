import io
import threading
from uuid import uuid4

from PIL import Image
from test_chat import png_bytes
from test_generation import enabled, fake_cli

from app.generation.worker import run_one


def submit(client, chat, *, mode=None, files=None, client_id=None, resolution="1K", ratio="16:9"):
    data = {
        "text": "Snowy forest",
        "client_message_id": client_id or str(uuid4()),
        "aspect_ratio": ratio,
        "resolution": resolution,
    }
    if mode is not None:
        data["generation_mode"] = mode
    return client.post(f"/api/conversations/{chat}/messages", data=data, files=files)


def test_generation_mode_controls_checkpoint_across_queue_and_replay(setup_app, tmp_path):
    app, client, chat = enabled(setup_app)
    settings = app.state.settings
    body = """
fast = '--nvfp4-checkpoint' in sys.argv
if fast:
    assert pathlib.Path(sys.argv[sys.argv.index('--nvfp4-checkpoint')+1]).is_file()
    assert pathlib.Path(sys.argv[sys.argv.index('--cuda-home')+1]).is_dir()
else:
    assert '--cuda-home' not in sys.argv
pathlib.Path('called').open('a').write(('fast' if fast else 'normal')+'\\n')
pathlib.Path(sys.argv[sys.argv.index('--output')+1]).write_bytes(pathlib.Path('fixture.png').read_bytes())
"""
    repo = fake_cli(tmp_path, settings, body)
    settings.h3_fast_repo = repo
    settings.h3_nvfp4_checkpoint = repo / "test.safetensors"
    settings.h3_nvfp4_checkpoint.touch()
    settings.h3_fast_cuda_home = repo / "cuda"
    (settings.h3_fast_cuda_home / "bin").mkdir(parents=True)
    (settings.h3_fast_cuda_home / "bin/nvcc").touch()
    settings.h3_fast_enabled = True
    output = io.BytesIO()
    Image.new("RGB", (1024, 576), "coral").save(output, "PNG")
    (repo / "fixture.png").write_bytes(output.getvalue())
    assert client.get("/api/generation/capabilities").json()["generation_modes"] == [
        "normal",
        "fast",
    ]
    key = str(uuid4())
    normal = submit(client, chat, client_id=key)
    assert normal.status_code == 201
    assert normal.json()["messages"][1]["job"]["generation_mode"] == "normal"
    settings.h3_fast_enabled = False
    assert submit(client, chat, mode="fast").status_code == 422
    replay = submit(client, chat, mode="fast", client_id=key)
    assert replay.status_code == 200
    assert replay.json()["messages"][1]["job"]["generation_mode"] == "normal"
    settings.h3_fast_enabled = True
    assert submit(client, chat, mode="typo").status_code == 422
    setup_app[2][0] += 1
    fast = submit(client, chat, mode="fast")
    assert fast.status_code == 201
    job = fast.json()["messages"][1]["job"]
    assert job["generation_mode"] == "fast"
    assert run_one(app.state.engine, settings, threading.Event())
    assert run_one(app.state.engine, settings, threading.Event())
    assert (repo / "called").read_text().splitlines() == ["normal", "fast"]
    latest = client.get(f"/api/generation/jobs/{job['id']}").json()
    assert (latest["status"], latest["generation_mode"]) == ("succeeded", "fast")


def test_fast_edit_preserves_references_and_portrait_resolution(setup_app, tmp_path):
    app, client, chat = enabled(setup_app)
    settings = app.state.settings
    repo = fake_cli(
        tmp_path,
        settings,
        """
assert '--nvfp4-checkpoint' in sys.argv
assert sys.argv[sys.argv.index('--width')+1] == '1152'
assert sys.argv[sys.argv.index('--height')+1] == '2048'
refs = [pathlib.Path(sys.argv[i+1]) for i, value in enumerate(sys.argv) if value == '--reference']
assert len(refs) == 2
assert refs[0].read_bytes() == pathlib.Path('reference-0.png').read_bytes()
assert refs[1].read_bytes() == pathlib.Path('reference-1.png').read_bytes()
pathlib.Path(sys.argv[sys.argv.index('--output')+1]).write_bytes(pathlib.Path('fixture.png').read_bytes())
""",
    )
    settings.h3_fast_repo = repo
    settings.h3_fast_enabled = True
    settings.h3_nvfp4_checkpoint = repo / "test.safetensors"
    settings.h3_nvfp4_checkpoint.touch()
    settings.h3_fast_cuda_home = repo / "cuda"
    (settings.h3_fast_cuda_home / "bin").mkdir(parents=True)
    (settings.h3_fast_cuda_home / "bin/nvcc").touch()
    output = io.BytesIO()
    Image.new("RGB", (1152, 2048), "coral").save(output, "PNG")
    (repo / "fixture.png").write_bytes(output.getvalue())
    second = io.BytesIO()
    Image.new("RGB", (40, 32), "blue").save(second, "PNG")
    response = submit(
        client,
        chat,
        mode="fast",
        resolution="2K",
        ratio="9:16",
        files=[
            ("files", ("a.png", png_bytes(), "image/png")),
            ("files", ("b.png", second.getvalue(), "image/png")),
        ],
    )
    assert response.status_code == 201
    user, status = response.json()["messages"]
    job = status["job"]
    assert (job["generation_mode"], job["resolution"], job["width"], job["height"]) == (
        "fast",
        "2K",
        1152,
        2048,
    )
    for index, attachment in enumerate(user["attachments"]):
        (repo / f"reference-{index}.png").write_bytes(client.get(attachment["url"]).content)
    assert run_one(app.state.engine, settings, threading.Event())
    latest = client.get(f"/api/generation/jobs/{job['id']}").json()
    assert (latest["status"], latest["generation_mode"], latest["width"], latest["height"]) == (
        "succeeded",
        "fast",
        1152,
        2048,
    )
