from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import last_code, login
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.main import create_app
from app.models import AuthSession, EmailCode, User


def test_complete_login_profile_logout_and_no_plaintext_secrets(setup_app):
    app, client, _ = setup_app
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/auth/me").status_code == 401
    result = login(app, client)
    assert result.status_code == 200
    assert result.json()["email"] == "123456@qq.com"
    assert client.get("/api/auth/me").json()["id"] == result.json()["id"]
    cookie = result.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert "secret" not in result.text and "digest" not in result.text
    raw_token = client.cookies.get("binagent_session")
    with Session(app.state.engine) as db:
        assert db.scalar(select(AuthSession)).digest != raw_token
        assert db.get(EmailCode, "123456@qq.com").digest != last_code(app)
    saved = client.patch("/api/users/me", json={"nickname": "  我的小画室  "})
    assert saved.status_code == 200 and saved.json()["nickname"] == "我的小画室"
    assert client.post("/api/auth/logout").status_code == 200
    client.cookies.set("binagent_session", raw_token)
    assert client.get("/api/auth/me").status_code == 401


def test_normalizes_email_and_reuses_existing_account(setup_app):
    app, client, clock = setup_app
    first = login(app, client)
    clock[0] += 61
    assert client.post("/api/auth/email-code", json={"email": " 123456@QQ.COM "}).status_code == 409
    second = client.post(
        "/api/auth/password-login",
        json={"email": " 123456@QQ.COM ", "password": "Test-canvas-2026"},
    )
    assert second.json()["id"] == first.json()["id"]
    with Session(app.state.engine) as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1


@pytest.mark.parametrize(
    "email",
    ["a@gmail.com", "a@qq.com.evil.test", "a\r\nBcc:b@qq.com", "", "x@@qq.com", "a b@qq.com"],
)
def test_rejects_non_qq_or_malformed_email(setup_app, email):
    _, client, _ = setup_app
    assert client.post("/api/auth/email-code", json={"email": email}).status_code == 422


def test_code_is_single_use(setup_app):
    app, client, _ = setup_app
    assert login(app, client).status_code == 200
    assert (
        client.post(
            "/api/auth/login", json={"email": "123456@qq.com", "code": last_code(app)}
        ).status_code
        == 400
    )


def test_wrong_attempts_persist_and_exhaust_at_five(setup_app):
    app, client, _ = setup_app
    client.post("/api/auth/email-code", json={"email": "123456@qq.com"})
    code = last_code(app)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        assert (
            client.post(
                "/api/auth/login", json={"email": "123456@qq.com", "code": wrong}
            ).status_code
            == 400
        )
    assert (
        client.post("/api/auth/login", json={"email": "123456@qq.com", "code": code}).status_code
        == 400
    )


def test_code_expires_at_five_minutes(setup_app):
    app, client, clock = setup_app
    client.post("/api/auth/email-code", json={"email": "123456@qq.com"})
    clock[0] += 300
    assert (
        client.post(
            "/api/auth/login", json={"email": "123456@qq.com", "code": last_code(app)}
        ).status_code
        == 400
    )


def test_resend_cooldown_persists_across_app_instances(setup_app):
    app, client, clock = setup_app
    assert client.post("/api/auth/email-code", json={"email": "123456@qq.com"}).status_code == 200
    with TestClient(
        create_app(app.state.settings), headers={"Origin": "http://testserver"}
    ) as other:
        other.app.state.clock = lambda: clock[0]
        assert (
            other.post("/api/auth/email-code", json={"email": "123456@qq.com"}).status_code == 429
        )
    clock[0] += 60
    assert client.post("/api/auth/email-code", json={"email": "123456@qq.com"}).status_code == 200


def test_new_code_invalidates_old_code(setup_app):
    app, client, clock = setup_app
    client.post("/api/auth/email-code", json={"email": "123456@qq.com"})
    old_code = last_code(app)
    clock[0] += 60
    client.post("/api/auth/email-code", json={"email": "123456@qq.com"})
    new_code = last_code(app)
    assert new_code != old_code
    assert (
        client.post(
            "/api/auth/login", json={"email": "123456@qq.com", "code": old_code}
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/auth/login", json={"email": "123456@qq.com", "code": new_code}
        ).status_code
        == 200
    )


def test_failed_mail_preserves_previous_valid_code(setup_app):
    app, client, clock = setup_app
    client.post("/api/auth/email-code", json={"email": "123456@qq.com"})
    code = last_code(app)
    clock[0] += 61

    def broken_mail(*_):
        raise OSError("mail provider unavailable")

    app.state.mailer = broken_mail
    assert client.post("/api/auth/email-code", json={"email": "123456@qq.com"}).status_code == 503
    assert (
        client.post("/api/auth/login", json={"email": "123456@qq.com", "code": code}).status_code
        == 200
    )


def test_email_hourly_send_limit_includes_delivery_failures(setup_app):
    app, client, clock = setup_app

    def broken_mail(*_):
        raise OSError("mail unavailable")

    app.state.mailer = broken_mail
    for _ in range(5):
        assert (
            client.post("/api/auth/email-code", json={"email": "123456@qq.com"}).status_code == 503
        )
        clock[0] += 61
    assert client.post("/api/auth/email-code", json={"email": "123456@qq.com"}).status_code == 429


def test_ip_send_limit_ignores_spoofed_forwarding_headers(setup_app):
    _, client, _ = setup_app
    for index in range(20):
        assert (
            client.post(
                "/api/auth/email-code", json={"email": f"{100000 + index}@qq.com"}
            ).status_code
            == 200
        )
    blocked = client.post(
        "/api/auth/email-code",
        json={"email": "999999@qq.com"},
        headers={"X-Forwarded-For": "8.8.8.8"},
    )
    assert blocked.status_code == 429


def test_verification_rate_limit_applies_to_nonexistent_codes(setup_app):
    _, client, _ = setup_app
    for _ in range(20):
        assert (
            client.post(
                "/api/auth/login", json={"email": "123456@qq.com", "code": "123456"}
            ).status_code
            == 400
        )
    assert (
        client.post(
            "/api/auth/login", json={"email": "123456@qq.com", "code": "123456"}
        ).status_code
        == 429
    )


def test_concurrent_first_login_consumes_code_once(setup_app):
    app, client, _ = setup_app
    client.post("/api/auth/email-code", json={"email": "123456@qq.com"})
    code = last_code(app)

    def verify(_):
        with TestClient(app, headers={"Origin": "http://testserver"}) as other:
            return other.post(
                "/api/auth/login", json={"email": "123456@qq.com", "code": code}
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(verify, range(2))) == [200, 400]
    with Session(app.state.engine) as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1


def test_concurrent_sends_only_deliver_once(setup_app):
    app, _, _ = setup_app

    def send(_):
        with TestClient(app, headers={"Origin": "http://testserver"}) as other:
            return other.post("/api/auth/email-code", json={"email": "123456@qq.com"}).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(send, range(2))) == [200, 429]
    assert len(list(app.state.settings.outbox_dir.glob("*.json"))) == 1


def test_user_cannot_modify_another_user(setup_app):
    app, client, _ = setup_app
    first = login(app, client).json()
    login(app, client, "654321@qq.com")
    assert (
        client.patch("/api/users/me", json={"nickname": "冒名", "user_id": first["id"]}).status_code
        == 422
    )
    with Session(app.state.engine) as db:
        assert db.get(User, first["id"]).nickname != "冒名"


def test_expired_session_is_rejected(setup_app):
    app, client, clock = setup_app
    login(app, client)
    clock[0] += 604800
    assert client.get("/api/auth/me").status_code == 401
    assert client.patch("/api/users/me", json={"nickname": "expired"}).status_code == 401


def test_session_survives_new_application_instance(setup_app):
    app, client, clock = setup_app
    login(app, client)
    other_app = create_app(app.state.settings)
    other_app.state.clock = lambda: clock[0]
    with TestClient(other_app, cookies=dict(client.cookies)) as other:
        assert other.get("/api/auth/me").json()["email"] == "123456@qq.com"


@pytest.mark.parametrize("origin", [None, "https://evil.test", "null"])
def test_mutations_require_trusted_origin(setup_app, origin):
    app, _, _ = setup_app
    with TestClient(app) as client:
        headers = {} if origin is None else {"Origin": origin}
        assert (
            client.post(
                "/api/auth/email-code", json={"email": "123456@qq.com"}, headers=headers
            ).status_code
            == 403
        )


def test_quota_retry_after_matches_remaining_window(setup_app):
    app, client, clock = setup_app

    def broken_mail(*_):
        raise OSError("mail unavailable")

    app.state.mailer = broken_mail
    for _ in range(5):
        assert (
            client.post("/api/auth/email-code", json={"email": "123456@qq.com"}).status_code == 503
        )
    clock[0] += 3599
    response = client.post("/api/auth/email-code", json={"email": "123456@qq.com"})
    assert response.status_code == 429 and response.headers["Retry-After"] == "1"
    clock[0] += 1
    assert client.post("/api/auth/email-code", json={"email": "123456@qq.com"}).status_code == 503
