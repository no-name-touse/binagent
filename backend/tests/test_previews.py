import io

import pytest
from conftest import login
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import event, select
from sqlalchemy.orm import Session
from test_chat import new_chat, send

from app.models import ChatAttachment


def upload_large_reference(app, client):
    login(app, client)
    chat = new_chat(client)
    output = io.BytesIO()
    Image.effect_noise((2048, 1152), 65).convert("RGB").save(output, "PNG")
    response = send(
        client, chat, "sky", files=[("files", ("ref.png", output.getvalue(), "image/png"))]
    )
    assert response.status_code == 201
    return chat, response.json()["messages"][0]["attachments"][0]


def test_preview_is_small_and_original_is_byte_identical(setup_app):
    app, client, _ = setup_app
    chat, image = upload_large_reference(app, client)
    original = client.get(image["url"]).content
    preview = client.get(image["preview_url"])
    assert preview.status_code == 200 and preview.headers["content-type"] == "image/jpeg"
    assert len(preview.content) < 256 * 1024
    assert len(preview.content) < len(original) // 8
    with Image.open(io.BytesIO(preview.content)) as thumb:
        assert thumb.size == (768, 432)
        assert not thumb.getexif()
    assert client.get(image["url"]).content == original
    assert client.get(f"/api/conversations/{chat}/messages").headers["cache-control"] == "no-store"


@pytest.mark.parametrize("variant", ["url", "preview_url"])
def test_private_revalidation_authenticates_before_304_and_deletion(setup_app, variant):
    app, client, _ = setup_app
    chat, image = upload_large_reference(app, client)
    url = image[variant]
    first = client.get(url)
    assert first.headers["cache-control"] == "private, no-cache, must-revalidate"
    assert "Cookie" in first.headers["vary"]
    etag = first.headers["etag"]
    headers = {"If-None-Match": etag}
    cached = client.get(url, headers=headers)
    assert cached.status_code == 304 and cached.content == b""
    assert cached.headers["etag"] == etag
    assert client.get(url, headers={"If-None-Match": '"other"'}).status_code == 200
    assert client.get(url, headers={"If-None-Match": f'"other", W/{etag}'}).status_code == 304
    with TestClient(app) as anonymous:
        denied = anonymous.get(url, headers=headers)
        assert denied.status_code == 401 and denied.headers["cache-control"] == "no-store"
    login(app, client, "654321@qq.com")
    assert client.get(url, headers=headers).status_code == 404
    login(app, client)
    assert client.delete(f"/api/conversations/{chat}").status_code == 204
    assert client.get(url, headers=headers).status_code == 404


def test_expired_session_cannot_revalidate_and_preview_etag_differs(setup_app):
    app, client, clock = setup_app
    _, image = upload_large_reference(app, client)
    original = client.get(image["url"])
    preview = client.get(image["preview_url"])
    assert original.headers["etag"] != preview.headers["etag"]
    clock[0] += app.state.settings.session_seconds + 1
    assert (
        client.get(
            image["preview_url"], headers={"If-None-Match": preview.headers["etag"]}
        ).status_code
        == 401
    )


def test_backfill_is_idempotent_and_lazy_preview_does_not_change_original(setup_app):
    from app.chat.previews import backfill_previews

    app, client, _ = setup_app
    _, image = upload_large_reference(app, client)
    original = client.get(image["url"]).content
    with Session(app.state.engine) as db:
        row = db.get(ChatAttachment, image["id"])
        row.preview_data = None
        db.commit()
    assert client.get(image["preview_url"]).headers["content-type"] == "image/jpeg"
    assert backfill_previews(app.state.engine) == 1
    assert backfill_previews(app.state.engine) == 0
    assert client.get(image["url"]).content == original
    with Session(app.state.engine) as db:
        assert db.scalar(select(ChatAttachment.preview_data)) is not None


def test_revalidation_does_not_fetch_binary_columns_and_logout_revokes_access(setup_app):
    app, client, _ = setup_app
    _, image = upload_large_reference(app, client)
    original = client.get(image["url"])
    statements = []

    def record(_conn, _cursor, statement, _params, _context, _many):
        statements.append(statement)

    event.listen(app.state.engine, "before_cursor_execute", record)
    try:
        assert (
            client.get(
                image["url"], headers={"If-None-Match": original.headers["etag"]}
            ).status_code
            == 304
        )
    finally:
        event.remove(app.state.engine, "before_cursor_execute", record)
    assert not any(
        "chat_attachments.data" in s or "chat_attachments.preview_data" in s for s in statements
    )
    assert client.post("/api/auth/logout").status_code == 200
    assert (
        client.get(image["url"], headers={"If-None-Match": original.headers["etag"]}).status_code
        == 401
    )


def test_transparent_preview_has_white_background_and_preserves_small_dimensions():
    from app.chat.previews import make_preview

    source = io.BytesIO()
    image = Image.new("RGBA", (80, 40), (0, 0, 0, 0))
    image.save(source, "PNG")
    with Image.open(io.BytesIO(make_preview(source.getvalue()))) as preview:
        assert preview.size == (80, 40)
        assert preview.convert("RGB").getpixel((0, 0)) == (255, 255, 255)
