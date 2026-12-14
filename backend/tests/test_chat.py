import io
import uuid
from concurrent.futures import ThreadPoolExecutor

from conftest import login
from fastapi.testclient import TestClient
from PIL import Image


def png_bytes():
    output = io.BytesIO()
    Image.new("RGB", (12, 9), "coral").save(output, format="PNG")
    return output.getvalue()


def new_chat(client):
    result = client.post("/api/conversations", json={})
    assert result.status_code == 201
    return result.json()["id"]


def send(client, conversation, text="一只小猫", files=None, key=None):
    return client.post(
        f"/api/conversations/{conversation}/messages",
        data={"text": text, "client_message_id": key or str(uuid.uuid4())},
        files=files,
    )


def test_chat_round_trip_persistence_and_truthful_pending_state(setup_app):
    app, client, _ = setup_app
    login(app, client)
    chat = new_chat(client)
    result = send(client, chat)
    assert result.status_code == 201
    user, status = result.json()["messages"]
    assert user["role"] == "user" and user["text"] == "一只小猫"
    assert status["role"] == "system" and status["job"]["status"] == "awaiting_service"
    assert "等待" in status["text"] and "已保存" in status["text"]
    history = client.get(f"/api/conversations/{chat}/messages").json()
    assert [m["id"] for m in history["messages"]] == [user["id"], status["id"]]
    assert client.get("/api/conversations").json()["items"][0]["title"] == "一只小猫"
    assert (
        client.get(f"/api/generation/jobs/{status['job']['id']}").json()["original_prompt"]
        == "一只小猫"
    )


def test_rename_and_pin_survive_messages_and_control_paginated_order(setup_app):
    app, client, clock = setup_app
    login(app, client)
    old = new_chat(client)
    clock[0] += 1
    recent = new_chat(client)
    url = f"/api/conversations/{old}"
    updated = client.patch(url, json={"title": "  雪地狐狸  ", "pinned": True})
    assert updated.status_code == 200
    assert updated.json()["title"] == "雪地狐狸" and updated.json()["pinned"] is True
    assert send(client, old, "首条消息").json()["conversation"]["title"] == "雪地狐狸"
    clock[0] += 1
    assert send(client, recent, "最近一条").status_code == 201
    first = client.get("/api/conversations?limit=1").json()
    assert first["items"][0]["id"] == old
    assert first["items"][0]["pinned"] is True
    assert (
        client.get(f"/api/conversations?offset={first['next_offset']}").json()["items"][0]["id"]
        == recent
    )
    assert client.patch(url, json={"pinned": False}).json()["title"] == "雪地狐狸"
    assert client.get("/api/conversations").json()["items"][0]["id"] == recent


def test_conversation_updates_validate_input_cookies_and_ownership(setup_app):
    app, client, _ = setup_app
    login(app, client)
    url = f"/api/conversations/{new_chat(client)}"
    for invalid in (
        {},
        {"title": " \n "},
        {"title": "长" * 81},
        {"title": None},
        {"title": "\0"},
        {"pinned": "false"},
        {"pinned": None},
        {"user_id": "x"},
    ):
        assert client.patch(url, json=invalid).status_code == 422
    with TestClient(app, headers={"Origin": "http://testserver"}) as anonymous:
        assert anonymous.patch(url, json={"pinned": True}).status_code == 401
    login(app, client, "654321@qq.com")
    assert client.patch(url, json={"pinned": True}).status_code == 404
    login(app, client)
    assert client.get(url).json()["pinned"] is False
    assert client.get(url).json()["title"] == "新对话"


def test_image_only_upload_is_private_and_validated(setup_app):
    app, client, _ = setup_app
    login(app, client)
    chat = new_chat(client)
    result = send(client, chat, "", files=[("files", ("reference.png", png_bytes(), "image/png"))])
    assert result.status_code == 201
    image = result.json()["messages"][0]["attachments"][0]
    assert image["width"] == 12 and image["height"] == 9 and image["kind"] == "reference"
    downloaded = client.get(image["url"])
    assert downloaded.status_code == 200 and downloaded.headers["content-type"] == "image/png"
    assert Image.open(io.BytesIO(downloaded.content)).size == (12, 9)
    with TestClient(app) as anonymous:
        assert anonymous.get(image["url"]).status_code == 401
    login(app, client, "654321@qq.com")
    assert client.get(image["url"]).status_code == 404
    assert client.get(f"/api/conversations/{chat}").status_code == 404
    assert client.get(f"/api/conversations/{chat}/messages").status_code == 404
    assert send(client, chat).status_code == 404
    assert client.delete(f"/api/conversations/{chat}").status_code == 404
    assert client.get("/api/conversations").json()["items"] == []


def test_invalid_upload_batch_saves_no_partial_messages(setup_app):
    app, client, _ = setup_app
    login(app, client)
    chat = new_chat(client)
    files = [
        ("files", ("a.png", png_bytes(), "image/png")),
        ("files", ("fake.png", b"not an image", "image/png")),
    ]
    assert send(client, chat, files=files).status_code == 422
    assert client.get(f"/api/conversations/{chat}/messages").json()["messages"] == []
    assert send(client, chat, "  ").status_code == 422
    assert send(client, chat, "x" * 6001).status_code == 422
    assert (
        send(client, chat, files=[("files", ("a.png", png_bytes(), "image/png"))] * 5).status_code
        == 422
    )
    assert (
        send(
            client, chat, files=[("files", ("big.png", b"a" * (8 * 1024 * 1024 + 1), "image/png"))]
        ).status_code
        == 413
    )


def test_idempotent_message_and_ordered_pagination(setup_app):
    app, client, _ = setup_app
    login(app, client)
    chat = new_chat(client)
    key = str(uuid.uuid4())
    first = send(client, chat, key=key).json()
    repeat = send(client, chat, key=key).json()
    assert [m["id"] for m in first["messages"]] == [m["id"] for m in repeat["messages"]]
    send(client, chat, "第二轮")
    recent = client.get(f"/api/conversations/{chat}/messages?limit=2").json()
    assert [m["sequence"] for m in recent["messages"]] == [3, 4]
    earlier = client.get(
        f"/api/conversations/{chat}/messages?limit=2&before={recent['next_before']}"
    ).json()
    assert [m["sequence"] for m in earlier["messages"]] == [1, 2]
    assert earlier["next_before"] is None
    assert client.delete(f"/api/conversations/{chat}").status_code == 204
    assert (
        client.get(f"/api/generation/jobs/{first['messages'][1]['job']['id']}").status_code == 404
    )


def test_concurrent_duplicate_message_is_saved_once(setup_app):
    app, client, _ = setup_app
    login(app, client)
    chat = new_chat(client)
    cookies = dict(client.cookies)
    key = str(uuid.uuid4())

    def submit(_):
        with TestClient(app, cookies=cookies, headers={"Origin": "http://testserver"}) as other:
            response = send(other, chat, key=key)
            assert response.status_code in (200, 201)
            return response.json()["messages"][0]["id"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(submit, range(2)))
    assert ids[0] == ids[1]
    assert len(client.get(f"/api/conversations/{chat}/messages").json()["messages"]) == 2


def test_upload_checks_auth_and_total_size_before_parsing(setup_app):
    app, client, _ = setup_app
    with TestClient(app, headers={"Origin": "http://testserver"}) as anonymous:
        assert (
            anonymous.post(
                f"/api/conversations/{uuid.uuid4()}/messages", content=b"bad multipart"
            ).status_code
            == 401
        )
    login(app, client)
    chat = new_chat(client)
    assert (
        client.post(
            f"/api/conversations/{chat}/messages",
            content=b"x",
            headers={"Content-Length": str(35 * 1024 * 1024)},
        ).status_code
        == 413
    )


def test_rejects_animated_images_and_strips_metadata(setup_app):
    from PIL.PngImagePlugin import PngInfo

    app, client, _ = setup_app
    login(app, client)
    chat = new_chat(client)
    gif = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(
        gif,
        format="GIF",
        save_all=True,
        append_images=[Image.new("RGB", (8, 8), "blue")],
        duration=100,
    )
    assert (
        send(client, chat, files=[("files", ("a.gif", gif.getvalue(), "image/png"))]).status_code
        == 422
    )
    png = io.BytesIO()
    metadata = PngInfo()
    metadata.add_text("private-source", "must-not-survive")
    Image.new("RGB", (8, 8), "red").save(png, format="PNG", pnginfo=metadata)
    result = send(
        client, chat, files=[("files", ("picture.png", png.getvalue(), "application/octet-stream"))]
    )
    assert result.status_code == 201
    url = result.json()["messages"][0]["attachments"][0]["url"]
    assert "private-source" not in Image.open(io.BytesIO(client.get(url).content)).info


def test_refresh_paginates_forward_without_gaps(setup_app):
    app, client, _ = setup_app
    login(app, client)
    chat = new_chat(client)
    for text in ("第一轮", "第二轮", "第三轮"):
        assert send(client, chat, text).status_code == 201
    first = client.get(f"/api/conversations/{chat}/messages?after=2&limit=2").json()
    assert [m["sequence"] for m in first["messages"]] == [3, 4]
    assert first["next_after"] == 4
    last = client.get(f"/api/conversations/{chat}/messages?after=4&limit=2").json()
    assert [m["sequence"] for m in last["messages"]] == [5, 6]
    assert last["next_after"] is None
    assert client.get(f"/api/conversations/{chat}/messages?after=2&before=6").status_code == 422


def test_palette_and_rgb_transparency_survive_upload(setup_app):
    app, client, _ = setup_app
    login(app, client)
    chat = new_chat(client)
    for mode, color, transparency in (("P", 0, 0), ("RGB", (255, 0, 0), (255, 0, 0))):
        source = Image.new(mode, (8, 8), color)
        png = io.BytesIO()
        source.save(png, format="PNG", transparency=transparency)
        result = send(
            client, chat, files=[("files", ("transparent.png", png.getvalue(), "image/png"))]
        )
        assert result.status_code == 201
        url = result.json()["messages"][0]["attachments"][0]["url"]
        restored = Image.open(io.BytesIO(client.get(url).content)).convert("RGBA")
        assert restored.getpixel((0, 0))[3] == 0


def test_ratio_persists_in_history_context_and_idempotent_retries(setup_app):
    from sqlalchemy.orm import Session

    from app.models import GenerationJob

    app, client, _ = setup_app
    login(app, client)
    chat = new_chat(client)
    key = str(uuid.uuid4())
    data = {"text": "竖屏海报", "client_message_id": key, "aspect_ratio": "9:16"}
    result = client.post(f"/api/conversations/{chat}/messages", data=data)
    assert result.status_code == 201
    job = result.json()["messages"][1]["job"]
    assert job["aspect_ratio"] == "9:16"
    with Session(app.state.engine) as db:
        assert db.get(GenerationJob, job["id"]).aspect_ratio == "9:16"
    data["aspect_ratio"] = "16:9"
    repeated = client.post(f"/api/conversations/{chat}/messages", data=data)
    assert repeated.status_code == 200
    assert repeated.json()["messages"][1]["job"]["aspect_ratio"] == "9:16"
    assert (
        client.get(f"/api/conversations/{chat}/messages").json()["messages"][1]["job"][
            "aspect_ratio"
        ]
        == "9:16"
    )
    assert send(client, chat).json()["messages"][1]["job"]["aspect_ratio"] == "1:1"


def test_invalid_or_ambiguous_ratios_save_no_messages(setup_app):
    app, client, _ = setup_app
    login(app, client)
    chat = new_chat(client)
    data = {"text": "bad ratio", "client_message_id": str(uuid.uuid4())}
    for ratio in ("wide", "0:1", "1:2", "", "1:1,9:16"):
        assert (
            client.post(
                f"/api/conversations/{chat}/messages", data={**data, "aspect_ratio": ratio}
            ).status_code
            == 422
        )
    assert client.post(
        f"/api/conversations/{chat}/messages",
        data=data,
        files=[("aspect_ratio", (None, "1:1")), ("aspect_ratio", (None, "9:16"))],
    ).status_code in (400, 422)
    assert client.get(f"/api/conversations/{chat}/messages").json()["messages"] == []
