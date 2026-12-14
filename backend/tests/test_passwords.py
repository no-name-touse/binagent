from concurrent.futures import ThreadPoolExecutor

from conftest import last_code
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import User

PASSWORD = "Canvas-strong-2026"


def register(app, client):
    assert client.post("/api/auth/email-code", json={"email": "123456@qq.com"}).status_code == 200
    result = client.post("/api/auth/login", json={"email": "123456@qq.com", "code": last_code(app)})
    assert result.status_code == 200
    return result


def test_registration_requires_password_before_chat_and_normal_login_sends_no_mail(setup_app):
    app, client, _ = setup_app
    result = register(app, client)
    assert result.json()["has_password"] is False
    assert client.get("/api/auth/me").json()["has_password"] is False
    assert client.post("/api/conversations").status_code == 403
    old_cookie = dict(client.cookies)
    configured = client.post("/api/auth/password/setup", json={"password": PASSWORD})
    assert configured.status_code == 200
    assert configured.json()["has_password"] is True
    assert client.post("/api/conversations").status_code == 201
    with TestClient(app, cookies=old_cookie) as old:
        assert old.get("/api/auth/me").status_code == 401
    with Session(app.state.engine) as db:
        account = db.scalar(select(User))
        assert account.password_hash.startswith("$argon2id$")
        assert PASSWORD not in account.password_hash
        assert "password_hash" not in configured.json()
    client.post("/api/auth/logout")

    def forbidden_mail(*args):
        raise AssertionError("Password login must never send mail")

    app.state.mailer = forbidden_mail
    signed_in = client.post(
        "/api/auth/password-login", json={"email": "123456@qq.com", "password": PASSWORD}
    )
    assert signed_in.status_code == 200
    assert signed_in.json()["id"] == configured.json()["id"]
    assert client.post("/api/conversations").status_code == 201


def test_password_failures_are_generic_and_limited(setup_app):
    app, client, _ = setup_app
    register(app, client)
    assert client.post("/api/auth/password/setup", json={"password": PASSWORD}).status_code == 200
    client.post("/api/auth/logout")
    wrong = client.post(
        "/api/auth/password-login", json={"email": "123456@qq.com", "password": "wrong-pass"}
    )
    unknown = client.post(
        "/api/auth/password-login", json={"email": "999999@qq.com", "password": "wrong-pass"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert client.get("/api/auth/me").status_code == 401
    for _ in range(20):
        result = client.post(
            "/api/auth/password-login", json={"email": "123456@qq.com", "password": "wrong-pass"}
        )
    assert result.status_code == 429


def test_email_code_cannot_bypass_or_replace_existing_password(setup_app):
    app, client, clock = setup_app
    register(app, client)
    code = last_code(app)
    assert client.post("/api/auth/password/setup", json={"password": PASSWORD}).status_code == 200
    assert (
        client.post("/api/auth/password/setup", json={"password": "Another-password"}).status_code
        == 409
    )
    client.post("/api/auth/logout")
    clock[0] += 61
    files_before = len(list(app.state.settings.outbox_dir.glob("*.json")))
    response = client.post("/api/auth/email-code", json={"email": "123456@qq.com"})
    assert response.status_code == 409
    assert response.json()["detail"] == "该邮箱已有账号，请使用密码登录"
    assert len(list(app.state.settings.outbox_dir.glob("*.json"))) == files_before
    assert (
        client.post("/api/auth/login", json={"email": "123456@qq.com", "code": code}).status_code
        == 400
    )
    assert client.get("/api/auth/me").status_code == 401


def test_password_validation_does_not_echo_passwords(setup_app):
    app, client, _ = setup_app
    register(app, client)
    for password in ("abc123", "s" * 129):
        result = client.post("/api/auth/password/setup", json={"password": password})
        assert result.status_code == 422
        assert password not in result.text
    for payload in ({"password": {"private": PASSWORD}}, {"password": PASSWORD, "extra": PASSWORD}):
        result = client.post("/api/auth/password/setup", json=payload)
        assert result.status_code == 422
        assert PASSWORD not in result.text
    assert client.post("/api/auth/password/setup", json={"password": PASSWORD}).status_code == 200


def test_concurrent_initial_password_setup_wins_once(setup_app):
    app, client, _ = setup_app
    register(app, client)
    cookies = dict(client.cookies)

    def setup(_):
        with TestClient(app, cookies=cookies, headers={"Origin": "http://testserver"}) as other:
            return other.post("/api/auth/password/setup", json={"password": PASSWORD}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(setup, range(2)))
    assert results.count(200) == 1
    assert all(status in (200, 401, 409) for status in results)
