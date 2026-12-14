import json
import threading

import pytest
from test_generation import fake_cli

from app.generation import resident
from app.generation.process import GenerationFailure
from app.generation.resident import ResidentFast


@pytest.fixture(autouse=True)
def idle_gpu(monkeypatch):
    monkeypatch.setattr(resident, "gpu_idle", lambda: True)


def configure(settings, tmp_path):
    repo = fake_cli(
        tmp_path,
        settings,
        """
import json
from PIL import Image
assert sys.argv[1] == 'batch'
assert sys.argv[sys.argv.index('--requests')+1] == '-'
w, h = (int(sys.argv[sys.argv.index('--'+key)+1]) for key in ['width','height'])
with open('starts', 'a') as log:
    log.write(json.dumps([w,h])+'\\n')
for index, line in enumerate(sys.stdin, 1):
    request = json.loads(line)
    if request["prompt"] == "broken":
        print('@@H3 {"event":"result","index":2,"output":"unexpected.png"}', flush=True)
        continue
    if request["prompt"] == "timeout":
        time.sleep(20)
    Image.new("RGB",(w,h)).save(request['output'])
    print('@@H3 '+json.dumps(dict(event="result", index=index, output=request['output'],
                                 cold_start=index == 1, total_seconds=0.01)), flush=True)
""",
    )
    settings.h3_fast_repo = repo
    settings.h3_fast_enabled = True
    settings.generation_enabled = True
    settings.h3_nvfp4_checkpoint = repo / "test.safetensors"
    settings.h3_nvfp4_checkpoint.touch()
    settings.h3_fast_cuda_home = repo / "cuda"
    (settings.h3_fast_cuda_home / "bin").mkdir(parents=True)
    (settings.h3_fast_cuda_home / "bin/nvcc").touch()
    return repo


def test_reuses_process_only_for_matching_dimensions_and_releases_on_normal(
    setup_app, tmp_path, monkeypatch
):
    settings = setup_app[0].state.settings
    repo = configure(settings, tmp_path)
    stop = threading.Event()
    with ResidentFast(settings) as fast:
        fast.generate("sky", stop, width=1024, height=576)
        fast.generate("sea", stop, width=1024, height=576)
        fast.generate("hill", stop, width=576, height=1024)
        driver_released = iter((False, True))
        monkeypatch.setattr(resident, "gpu_idle", lambda: next(driver_released))
        fast.prepare("normal", 576, 1024, stop)
        assert next(driver_released, None) is None
        monkeypatch.setattr(resident, "gpu_idle", lambda: True)
        fast.generate("forest", stop, width=576, height=1024)
    assert [json.loads(line) for line in (repo / "starts").read_text().splitlines()] == [
        [1024, 576],
        [576, 1024],
        [576, 1024],
    ]
    assert not list(settings.generation_work_dir.glob("fast-*"))


@pytest.mark.parametrize("fault", ["broken", "timeout"])
def test_failed_stream_does_not_reuse_process_for_next_job(setup_app, tmp_path, fault):
    settings = setup_app[0].state.settings
    repo = configure(settings, tmp_path)
    stop = threading.Event()
    with ResidentFast(settings) as fast:
        fast.generate("sky", stop, width=1024, height=576)
        settings.generation_timeout_seconds = 1
        with pytest.raises(GenerationFailure):
            fast.generate(fault, stop, width=1024, height=576)
        settings.generation_timeout_seconds = 20
        fast.generate("sea", stop, width=1024, height=576)
    assert len((repo / "starts").read_text().splitlines()) == 2
    assert not list(settings.generation_work_dir.glob("fast-*"))


def test_fast_and_normal_share_identical_local_pe_and_release_resident_vram_first(
    setup_app, tmp_path, monkeypatch
):
    from uuid import uuid4

    from test_generation import enabled

    from app.generation import worker

    app, client, chat = enabled(setup_app)
    settings = app.state.settings
    repo = configure(settings, tmp_path)
    settings.prompt_pe_enabled = True
    events = []

    with ResidentFast(settings) as fast:
        # Warm up resident Fast process so it holds GPU memory before the next PE job
        fast.generate("warmup", threading.Event(), width=1024, height=576)
        assert fast.process is not None

        def fake_enhance(s, prompt, stop, **kwargs):
            # Resident Fast process must already be closed before local GPU PE starts!
            assert fast.process is None
            events.append((prompt, kwargs))
            return f"official-pe:{prompt}"

        monkeypatch.setattr(worker, "enhance", fake_enhance)
        monkeypatch.setattr(
            worker,
            "generate",
            lambda s, p, stop, **kw: fast.generate(p, stop, width=kw["width"], height=kw["height"]),
        )

        for mode in ("fast", "normal"):
            resp = client.post(
                f"/api/conversations/{chat}/messages",
                data={
                    "text": "misty mountain",
                    "client_message_id": str(uuid4()),
                    "aspect_ratio": "16:9",
                    "resolution": "1K",
                    "generation_mode": mode,
                },
            )
            assert resp.status_code == 201
            job_id = resp.json()["messages"][1]["job"]["id"]
            assert worker.run_one(app.state.engine, settings, threading.Event(), resident=fast)
            job = client.get(f"/api/generation/jobs/{job_id}").json()
            assert job["status"] == "succeeded"
            assert job["enhanced_prompt"] == "official-pe:misty mountain"

    assert events == [("misty mountain", {}), ("misty mountain", {})]
    assert len((repo / "starts").read_text().splitlines()) == 3
