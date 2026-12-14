import json
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.main import create_app
from app.models import User


def build_test_settings(database_url, outbox_dir):
    return Settings(
        _env_file=None,
        _env_prefix="ISOLATED_BINAGENT_TEST_",
        environment="development",
        mail_mode="outbox",
        database_url=database_url,
        secret_key="test-secret-" + "x" * 40,
        outbox_dir=outbox_dir,
        allowed_origins=["http://testserver"],
    )


@pytest.fixture
def setup_app(tmp_path):
    database_url = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tmp_path / 'test.db'}"
    settings = build_test_settings(database_url, tmp_path / "outbox")
    migration = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    migration.attributes["settings"] = settings
    command.downgrade(migration, "base")
    command.upgrade(migration, "head")
    app = create_app(settings)
    clock = [360000]
    app.state.clock = lambda: clock[0]
    with TestClient(app, headers={"Origin": "http://testserver"}) as client:
        yield app, client, clock


def last_code(app, email="123456@qq.com"):
    entries = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in app.state.settings.outbox_dir.glob("*.json")
    ]
    return max((entry for entry in entries if entry["to"] == email), key=lambda e: e["sent_at_ns"])[
        "code"
    ]


def login(app, client, email="123456@qq.com"):
    with Session(app.state.engine) as db:
        configured = db.scalar(select(User.password_hash).where(User.email == email))
    if configured:
        return client.post(
            "/api/auth/password-login", json={"email": email, "password": "Test-canvas-2026"}
        )
    assert client.post("/api/auth/email-code", json={"email": email}).status_code == 200
    verified = client.post("/api/auth/login", json={"email": email, "code": last_code(app, email)})
    assert verified.status_code == 200
    return client.post("/api/auth/password/setup", json={"password": "Test-canvas-2026"})
