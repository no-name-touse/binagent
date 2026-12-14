import threading
from uuid import uuid4

import pytest
from test_chat import png_bytes, send
from test_generation import enabled

from app.config import Settings
from app.generation import worker
from tools.content_moderation.content_moderation import ContentModerator, ModerationResult


def test_enabled_configuration_requires_access_key_pair():
    with pytest.raises(ValueError, match="AccessKey"):
        Settings(
            _env_file=None,
            _env_prefix="ISOLATED_BINAGENT_TEST_",
            moderation_enabled=True,
            alibaba_cloud_access_key_id="id",
        )


@pytest.mark.parametrize("decision,status", [("block", 422), ("review", 422), ("error", 503)])
def test_rejected_prompt_does_not_create_a_message_or_job(setup_app, monkeypatch, decision, status):
    app, client, chat = enabled(setup_app)
    app.state.settings.moderation_enabled = True
    monkeypatch.setattr(
        ContentModerator, "check_text", lambda *args, **kwargs: ModerationResult(decision, "")
    )
    assert send(client, chat).status_code == status
    assert client.get(f"/api/conversations/{chat}/messages").json()["messages"] == []


def test_prompt_is_checked_before_queueing_and_replays_work_during_outage(setup_app, monkeypatch):
    app, client, chat = enabled(setup_app)
    app.state.settings.moderation_enabled = True
    key = str(uuid4())
    calls = []

    def moderate(self, text, *, job_id):
        calls.append((text, job_id))
        assert client.get(f"/api/conversations/{chat}/messages").json()["messages"] == []
        return ModerationResult("allow", "")

    monkeypatch.setattr(ContentModerator, "check_text", moderate)
    first = send(client, chat, key=key)
    assert first.status_code == 201
    replay = send(client, chat, key=key)
    assert replay.status_code == 200
    assert replay.json()["messages"][1]["job"]["id"] == first.json()["messages"][1]["job"]["id"]
    assert calls == [("一只小猫", key)]


@pytest.mark.parametrize("decision", ["allow", "block", "review", "error"])
def test_generated_image_is_checked_before_watermark_and_publish(setup_app, monkeypatch, decision):
    app, client, chat = enabled(setup_app)
    job = send(client, chat).json()["messages"][1]["job"]
    settings = app.state.settings
    settings.moderation_enabled = True
    settings.watermark_enabled = True
    data = png_bytes()
    calls = []

    def generate(*args, **kwargs):
        calls.append("generate")
        return data

    def moderate(self, image, *, job_id):
        calls.append("moderate")
        assert image == data and job_id == job["id"]
        return ModerationResult(decision, "")

    def watermark(settings, image, mark_id, stop, *, expected_size):
        from hashlib import sha256

        from app.generation.watermark import WatermarkProof

        calls.append("watermark")
        return image, WatermarkProof(mark_id, sha256(image).hexdigest())

    monkeypatch.setattr(worker, "generate", generate)
    monkeypatch.setattr(ContentModerator, "check_generated_png", moderate)
    monkeypatch.setattr(worker, "apply_watermark", watermark)
    assert worker.run_one(app.state.engine, settings, threading.Event())
    result = client.get(f"/api/generation/jobs/{job['id']}").json()
    if decision == "allow":
        assert calls == ["generate", "moderate", "watermark"]
        assert result["status"] == "succeeded"
        output = client.get(f"/api/conversations/{chat}/messages").json()["messages"][-1]
        attachment = output["attachments"][0]
        assert attachment["watermark_verified"]
        assert client.get(attachment["url"]).content == data
    else:
        assert calls == ["generate", "moderate"]
        assert result["status"] == "failed"
        assert not result["output_message_id"]


def test_rejected_enhancement_never_reaches_image_model(setup_app, monkeypatch):
    app, client, chat = enabled(setup_app)
    job = send(client, chat).json()["messages"][1]["job"]
    app.state.settings.moderation_enabled = True
    app.state.settings.prompt_pe_enabled = True
    monkeypatch.setattr(worker, "enhance", lambda *args: "增强后")

    def moderate(self, prompt, *, job_id):
        assert prompt == "增强后" and job_id == job["id"]
        return ModerationResult("block", "")

    def unexpected_generate(*args, **kwargs):
        pytest.fail("Rejected enhanced prompt reached the image model")

    monkeypatch.setattr(ContentModerator, "check_text", moderate)
    monkeypatch.setattr(worker, "generate", unexpected_generate)
    assert worker.run_one(app.state.engine, app.state.settings, threading.Event())
    result = client.get(f"/api/generation/jobs/{job['id']}").json()
    assert result["status"] == "failed" and "增强后的提示词" in result["error_message"]


def test_text_only_moderation_checks_prompts_without_requiring_image_upload(setup_app, monkeypatch):
    app, client, chat = enabled(setup_app)
    settings = app.state.settings
    settings.moderation_enabled = True
    settings.moderation_image_enabled = False
    settings.prompt_pe_enabled = True
    checked = []

    def check_text(self, prompt, *, job_id):
        checked.append(prompt)
        return ModerationResult("allow", "")

    def unexpected_image(*args, **kwargs):
        pytest.fail("Text-only moderation called the image provider")

    monkeypatch.setattr(ContentModerator, "check_text", check_text)
    monkeypatch.setattr(ContentModerator, "check_generated_png", unexpected_image)
    monkeypatch.setattr(worker, "enhance", lambda *args: "增强后")
    monkeypatch.setattr(worker, "generate", lambda *args, **kwargs: png_bytes())
    job = send(client, chat).json()["messages"][1]["job"]
    assert worker.run_one(app.state.engine, settings, threading.Event())
    assert client.get(f"/api/generation/jobs/{job['id']}").json()["status"] == "succeeded"
    assert checked == ["一只小猫", "增强后"]
