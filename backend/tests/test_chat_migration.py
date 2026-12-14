from pathlib import Path

from alembic import command
from alembic.config import Config
from conftest import build_test_settings
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import build_engine
from app.main import create_app
from app.models import AuthSession
from app.security import digest


def test_chat_upgrade_preserves_existing_account_and_session(tmp_path):
    settings = build_test_settings(f"sqlite:///{tmp_path / 'upgrade.db'}", tmp_path / "outbox")
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.attributes["settings"] = settings
    command.upgrade(config, "0001")
    engine = build_engine(settings.database_url)
    with Session(engine) as db:
        db.execute(
            text(
                "INSERT INTO users (id,email,nickname,created_at,updated_at,last_login_at) VALUES ('existing-user','123456@qq.com',:nickname,10,10,10)"
            ),
            {"nickname": "保留的用户"},
        )
        db.flush()
        db.add(
            AuthSession(
                digest=digest("existing-token"),
                user_id="existing-user",
                created_at=10,
                expires_at=9999999999,
            )
        )
        db.commit()
    command.upgrade(config, "head")
    with TestClient(
        create_app(settings),
        headers={"Origin": "http://testserver"},
        cookies={"binagent_session": "existing-token"},
    ) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/auth/me").json()["nickname"] == "保留的用户"
        assert client.get("/api/auth/me").json()["has_password"] is False
        assert client.post("/api/conversations", json={}).status_code == 403
        assert (
            client.post(
                "/api/auth/password/setup", json={"password": "Legacy-password-2026"}
            ).status_code
            == 200
        )
        assert client.post("/api/conversations", json={}).status_code == 201
    command.downgrade(config, "0001")
    with Session(engine) as db:
        assert (
            db.scalar(text("SELECT nickname FROM users WHERE id='existing-user'")) == "保留的用户"
        )
    engine.dispose()


def test_password_ratio_upgrade_preserves_legacy_job_and_can_round_trip(tmp_path):
    settings = build_test_settings(f"sqlite:///{tmp_path / 'legacy-job.db'}", tmp_path / "outbox")
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.attributes["settings"] = settings
    command.upgrade(config, "0002")
    engine = build_engine(settings.database_url)
    statements = [
        "INSERT INTO users (id,email,nickname,created_at,updated_at,last_login_at) VALUES ('u','123@qq.com','legacy',10,10,10)",
        "INSERT INTO conversations (id,user_id,title,next_sequence,created_at,updated_at) VALUES ('c','u','legacy',3,10,10)",
        "INSERT INTO chat_messages (id,conversation_id,sequence,role,text,created_at) VALUES ('m1','c',1,'user','legacy prompt',10),('m2','c',2,'system','waiting',10)",
        "INSERT INTO generation_jobs (id,conversation_id,user_message_id,status_message_id,status,original_prompt,created_at,updated_at) VALUES ('j','c','m1','m2','awaiting_service','legacy prompt',10,10)",
    ]
    with engine.begin() as db:
        for statement in statements:
            db.execute(text(statement))
    command.upgrade(config, "head")
    with engine.connect() as db:
        assert db.scalar(text("SELECT aspect_ratio FROM generation_jobs WHERE id='j'")) == "1:1"
        assert (
            db.scalar(text("SELECT generation_mode FROM generation_jobs WHERE id='j'")) == "normal"
        )
        assert db.scalar(text("SELECT password_hash FROM users WHERE id='u'")) is None
    command.downgrade(config, "0002")
    command.upgrade(config, "head")
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM chat_messages")) == 2
        assert (
            db.scalar(text("SELECT original_prompt FROM generation_jobs WHERE id='j'"))
            == "legacy prompt"
        )
    engine.dispose()


def test_health_rejects_schema_before_password_ratio_migration(tmp_path):
    settings = build_test_settings(f"sqlite:///{tmp_path / 'not-ready.db'}", tmp_path / "outbox")
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.attributes["settings"] = settings
    command.upgrade(config, "0002")
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/health").status_code == 503
        command.upgrade(config, "head")
        assert client.get("/api/health").json() == {"status": "ok"}


def test_recovery_migration_preserves_password_and_session_and_round_trips(tmp_path):
    settings = build_test_settings(
        f"sqlite:///{tmp_path / 'recovery-upgrade.db'}", tmp_path / "outbox"
    )
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.attributes["settings"] = settings
    command.upgrade(config, "0003")
    engine = build_engine(settings.database_url)
    with engine.begin() as db:
        db.execute(
            text(
                "INSERT INTO users (id,email,nickname,password_hash,created_at,updated_at,last_login_at) VALUES ('u','123@qq.com','existing','existing-hash',10,10,10)"
            )
        )
        db.execute(
            text(
                "INSERT INTO auth_sessions (digest,user_id,created_at,expires_at) VALUES ('existing-session','u',10,9999999999)"
            )
        )
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/health").status_code == 503
        command.upgrade(config, "head")
        assert client.get("/api/health").status_code == 200
        command.downgrade(config, "0003")
        assert client.get("/api/health").status_code == 503
        command.upgrade(config, "head")
        assert client.get("/api/health").status_code == 200
    with engine.connect() as db:
        assert db.scalar(text("SELECT password_hash FROM users WHERE id='u'")) == "existing-hash"
        assert db.scalar(text("SELECT count(*) FROM auth_sessions")) == 1
    engine.dispose()
