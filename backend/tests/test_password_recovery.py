from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import last_code, login
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuthSession, EmailCode, User

EMAIL = "123456@qq.com"
NEW_PASSWORD = "New-canvas-password-2026"


def send_reset(app, client):
    result = client.post("/api/auth/password/reset-code", json={"email": EMAIL})
    assert result.status_code == 200, result.text
    return last_code(app)


def reset(client, code, password=NEW_PASSWORD):
    return client.post(
        "/api/auth/password/reset", json={"email": EMAIL, "code": code, "password": password}
    )


def test_existing_registration_conflict_even_during_cooldown_sends_no_mail(setup_app):
    app, client, _ = setup_app
    login(app, client)
    before = list(app.state.settings.outbox_dir.glob("*.json"))
    result = client.post("/api/auth/email-code", json={"email": EMAIL})
    assert result.status_code == 409
    assert "已有账号" in result.json()["detail"]
    assert list(app.state.settings.outbox_dir.glob("*.json")) == before


def test_recovery_changes_password_revokes_sessions_and_preserves_conversations(setup_app):
    app, client, _ = setup_app
    identity = login(app, client).json()["id"]
    conversation = client.post("/api/conversations").json()["id"]
    old_cookie = dict(client.cookies)
    code = send_reset(app, client)
    result = reset(client, code)
    assert result.status_code == 200
    assert "重置" in result.json()["message"]
    assert not client.cookies.get("binagent_session")
    with TestClient(app, cookies=old_cookie) as old:
        assert old.get("/api/auth/me").status_code == 401
    with Session(app.state.engine) as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1
        assert db.scalar(select(func.count()).select_from(AuthSession)) == 0
        assert db.get(EmailCode, EMAIL).consumed
    assert reset(client, code).status_code == 400
    assert (
        client.post(
            "/api/auth/password-login", json={"email": EMAIL, "password": "Test-canvas-2026"}
        ).status_code
        == 401
    )
    new_login = client.post(
        "/api/auth/password-login", json={"email": EMAIL, "password": NEW_PASSWORD}
    )
    assert new_login.status_code == 200 and new_login.json()["id"] == identity
    assert client.get(f"/api/conversations/{conversation}").status_code == 200


def test_reset_is_not_registration_or_passwordless_login(setup_app):
    app, client, _ = setup_app
    assert client.post("/api/auth/password/reset-code", json={"email": EMAIL}).status_code == 404
    client.post("/api/auth/email-code", json={"email": EMAIL})
    signup_code = last_code(app)
    assert reset(client, signup_code).status_code == 400
    verified = client.post("/api/auth/login", json={"email": EMAIL, "code": signup_code})
    assert verified.status_code == 200
    assert client.post("/api/auth/password/reset-code", json={"email": EMAIL}).status_code == 404


def test_registration_and_reset_codes_are_not_interchangeable(setup_app):
    app, client, _ = setup_app
    login(app, client)
    registration_code = last_code(app)
    code = send_reset(app, client)
    assert code != registration_code
    assert reset(client, registration_code).status_code == 400
    assert client.post("/api/auth/login", json={"email": EMAIL, "code": code}).status_code == 400
    assert reset(client, code).status_code == 200


@pytest.mark.parametrize("expires", [False, True])
def test_reset_attempts_and_expiry_are_enforced(setup_app, expires):
    app, client, clock = setup_app
    login(app, client)
    code = send_reset(app, client)
    if expires:
        clock[0] += 300
    else:
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(5):
            assert reset(client, wrong).status_code == 400
    assert reset(client, code).status_code == 400
    assert (
        client.post(
            "/api/auth/password-login", json={"email": EMAIL, "password": "Test-canvas-2026"}
        ).status_code
        == 200
    )


def test_reset_resend_cooldown_and_mail_failure_keep_previous_code(setup_app):
    app, client, clock = setup_app
    login(app, client)
    old_code = send_reset(app, client)
    assert client.post("/api/auth/password/reset-code", json={"email": EMAIL}).status_code == 429
    clock[0] += 60
    code = send_reset(app, client)
    assert code != old_code
    assert reset(client, old_code).status_code == 400
    clock[0] += 60

    def broken(*_):
        raise OSError("mail unavailable")

    app.state.reset_mailer = broken
    assert client.post("/api/auth/password/reset-code", json={"email": EMAIL}).status_code == 503
    assert reset(client, code).status_code == 200


def test_reset_send_shares_registration_quotas_including_failures(setup_app):
    app, client, clock = setup_app
    login(app, client)  # First of five allowed send attempts.

    def broken(*_):
        raise OSError("mail unavailable")

    app.state.reset_mailer = broken
    for _ in range(4):
        assert (
            client.post("/api/auth/password/reset-code", json={"email": EMAIL}).status_code == 503
        )
        clock[0] += 61
    assert client.post("/api/auth/password/reset-code", json={"email": EMAIL}).status_code == 429


def test_reset_quota_persists_for_missing_codes(setup_app):
    _, client, _ = setup_app
    for _ in range(20):
        assert reset(client, "123456").status_code == 400
    assert reset(client, "123456").status_code == 429


def test_concurrent_reset_consumes_code_once(setup_app):
    app, client, _ = setup_app
    login(app, client)
    code = send_reset(app, client)

    def submit(_):
        with TestClient(app, headers={"Origin": "http://testserver"}) as other:
            return reset(other, code).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(submit, range(2))) == [200, 400]


def test_reset_rechecks_resend_after_hashing_outside_database_lock(setup_app, monkeypatch):
    app, client, clock = setup_app
    login(app, client)
    old_code = send_reset(app, client)
    from app import password_recovery

    real_hash = password_recovery.hash_password
    new_code = []

    def interleaved_hash(password):
        clock[0] += 60
        # This request would deadlock on SQLite if hashing retained the email lock.
        new_code.append(send_reset(app, client))
        return real_hash(password)

    monkeypatch.setattr(password_recovery, "hash_password", interleaved_hash)
    assert reset(client, old_code).status_code == 400
    monkeypatch.setattr(password_recovery, "hash_password", real_hash)
    assert reset(client, new_code[0]).status_code == 200


def test_reset_validation_never_echoes_password(setup_app):
    _, client, _ = setup_app
    for value in ["p@5z!", "x" * 129]:
        result = reset(client, "123456", value)
        assert result.status_code == 422
        assert value not in result.text
