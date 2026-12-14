import pytest
from conftest import login
from fastapi import HTTPException
from test_chat import new_chat, png_bytes, send


def test_job_images_exclude_later_turns(setup_app):
    from sqlalchemy.orm import Session

    from app.chat.image_context import load_job_images
    from app.models import GenerationJob

    app, client, _ = setup_app
    login(app, client)
    chat = new_chat(client)
    first = send(
        client, chat, "画一只猫", files=[("files", ("cat.png", png_bytes(), "image/png"))]
    ).json()
    job_id = first["messages"][1]["job"]["id"]
    send(
        client,
        chat,
        "后续不应进入第一轮的上下文",
        files=[("files", ("later.png", png_bytes(), "image/png"))],
    )
    with Session(app.state.engine) as db:
        images = load_job_images(db, db.get(GenerationJob, job_id))
    assert len(images) == 1 and images[0] == png_bytes()


def test_real_image_publication_is_persisted_and_idempotent(setup_app):
    from app.chat.pipeline import publish_result, set_job_state

    app, client, _ = setup_app
    login(app, client)
    chat = new_chat(client)
    result = send(client, chat).json()
    job_id = result["messages"][1]["job"]["id"]
    set_job_state(app.state.engine, job_id, "processing", enhanced_prompt="a cat, soft lighting")
    output_id = publish_result(app.state.engine, job_id, "图片已生成", [png_bytes()])
    assert publish_result(app.state.engine, job_id, "重复回包", [png_bytes()]) == output_id
    messages = client.get(f"/api/conversations/{chat}/messages").json()["messages"]
    assert len(messages) == 3
    assert messages[-1]["role"] == "assistant" and messages[-1]["id"] == output_id
    assert messages[-1]["attachments"][0]["kind"] == "output"
    assert client.get(messages[-1]["attachments"][0]["url"]).status_code == 200
    job = client.get(f"/api/generation/jobs/{job_id}").json()
    assert job["status"] == "succeeded" and job["enhanced_prompt"] == "a cat, soft lighting"
    with pytest.raises(ValueError):
        set_job_state(app.state.engine, job_id, "failed", error_message="too late")


def test_invalid_result_keeps_original_job_and_messages(setup_app):
    from app.chat.pipeline import publish_result, set_job_state

    app, client, _ = setup_app
    login(app, client)
    chat = new_chat(client)
    job_id = send(client, chat).json()["messages"][1]["job"]["id"]
    set_job_state(app.state.engine, job_id, "processing")
    with pytest.raises(HTTPException):
        publish_result(app.state.engine, job_id, "bad", [b"fake image"])
    assert client.get(f"/api/generation/jobs/{job_id}").json()["status"] == "processing"
    assert len(client.get(f"/api/conversations/{chat}/messages").json()["messages"]) == 2
    set_job_state(app.state.engine, job_id, "failed", error_message="生成服务暂时不可用")
    assert (
        client.get(f"/api/generation/jobs/{job_id}").json()["error_message"] == "生成服务暂时不可用"
    )


def test_foreign_user_cannot_read_generation_job(setup_app):
    app, client, _ = setup_app
    login(app, client)
    chat = new_chat(client)
    job_id = send(client, chat).json()["messages"][1]["job"]["id"]
    login(app, client, "654321@qq.com")
    assert client.get(f"/api/generation/jobs/{job_id}").status_code == 404
