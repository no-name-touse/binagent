import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from conftest import login
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.models import AuthSession, EmailCode, PasswordResetCode, RateLimit, User


def test_cleanup_removes_expired_auth_records_and_preserves_active_data(setup_app):
    from app.cli import cleanup

    app, client, clock = setup_app
    identity = login(app, client).json()["id"]
    assert (
        client.post("/api/auth/password/reset-code", json={"email": "123456@qq.com"}).status_code
        == 200
    )
    clock[0] += 604801
    assert client.post("/api/auth/email-code", json={"email": "654321@qq.com"}).status_code == 200
    cleanup(app.state.engine, clock[0])
    with Session(app.state.engine) as db:
        assert db.get(User, identity) is not None
        assert db.get(EmailCode, "123456@qq.com") is None
        assert db.get(PasswordResetCode, "123456@qq.com") is None
        assert db.get(EmailCode, "654321@qq.com") is not None
        assert not db.scalars(select(AuthSession)).all()
        assert len(db.scalars(select(RateLimit)).all()) == 2


@pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL", "").startswith("postgresql"),
    reason="PostgreSQL locking regression",
)
def test_cleanup_does_not_deadlock_a_concurrent_resend(setup_app):
    from app.cli import cleanup

    app, client, clock = setup_app
    assert client.post("/api/auth/email-code", json={"email": "123456@qq.com"}).status_code == 200
    clock[0] += 3601
    rate_deleted = Event()
    email_locked = Event()

    def coordinate(connection, cursor, statement, parameters, context, executemany):
        if statement.startswith("DELETE FROM auth_rate_limits"):
            rate_deleted.set()
            assert email_locked.wait(10), "Authentication never acquired email row"
        if "FROM email_login_codes" in statement and "FOR UPDATE" in statement:
            email_locked.set()

    event.listen(app.state.engine, "after_cursor_execute", coordinate)
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            pending = executor.submit(cleanup, app.state.engine, clock[0])
            assert rate_deleted.wait(10), "Cleanup never reached rate table"
            response = client.post("/api/auth/email-code", json={"email": "123456@qq.com"})
            pending.result(timeout=15)
            assert response.status_code == 200
    finally:
        event.remove(app.state.engine, "after_cursor_execute", coordinate)
