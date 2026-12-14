import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.main import create_app


def test_health_requires_migrated_database(tmp_path):
    settings = Settings(
        _env_file=None,
        _env_prefix="ISOLATED_TEST_",
        environment="development",
        database_url=f"sqlite:///{tmp_path / 'empty.db'}",
        secret_key="x" * 40,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 503


@pytest.mark.parametrize(
    "overrides",
    [
        {"mail_mode": "outbox", "secret_key": "x" * 40},
        {"mail_mode": "smtp", "secret_key": ""},
        {"mail_mode": "smtp", "secret_key": "change-me"},
        {"mail_mode": "smtp", "secret_key": "x" * 40, "cookie_secure": False},
    ],
)
def test_production_rejects_unsafe_configuration(overrides):
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None, _env_prefix="ISOLATED_TEST_", environment="production", **overrides
        )


def test_configuration_exception_does_not_disclose_secrets():
    secret = "synthetic-config-secret-" + "z" * 40
    password = "synthetic_smtp_password"
    with pytest.raises(ValidationError) as caught:
        Settings(
            _env_file=None,
            _env_prefix="ISOLATED_TEST_",
            environment="production",
            secret_key=secret,
            mail_mode="smtp",
            smtp_username="test@example.test",
            smtp_password=password,
        )
    text = str(caught.value)
    assert password not in text
    assert password[-12:] not in text
    assert secret[-12:] not in text


def test_configuration_exception_does_not_disclose_secret_key():
    with pytest.raises(ValidationError) as caught:
        Settings(
            _env_file=None,
            _env_prefix="ISOLATED_TEST_",
            environment="production",
            secret_key="synthetic-secret-key-" + "Q" * 40,
        )
    assert "Q" * 12 not in str(caught.value)


def test_test_configuration_ignores_real_mail_and_production_environment(
    setup_app, monkeypatch, tmp_path
):
    from conftest import build_test_settings

    from app.mail import smtplib

    app, _, _ = setup_app
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("MAIL_MODE", "smtp")
    monkeypatch.setenv("SMTP_PASSWORD", "synthetic-inherited-password")
    monkeypatch.setenv("SECRET_KEY", "synthetic-inherited-key")

    def forbid_smtp(*args, **kwargs):
        raise AssertionError("Test attempted real SMTP delivery")

    monkeypatch.setattr(smtplib, "SMTP_SSL", forbid_smtp)
    monkeypatch.setattr(smtplib, "SMTP", forbid_smtp)
    settings = build_test_settings(app.state.settings.database_url, tmp_path / "isolated-outbox")
    assert settings.environment == "development" and settings.mail_mode == "outbox"
    with TestClient(create_app(settings), headers={"Origin": "http://testserver"}) as client:
        assert (
            client.post("/api/auth/email-code", json={"email": "123456@qq.com"}).status_code == 200
        )
    assert list(settings.outbox_dir.glob("*.json"))
