import json
from email.utils import parseaddr

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.mail import send_code


def test_smtp_displays_brand_with_original_envelope_sender(monkeypatch):
    settings = Settings(
        _env_file=None,
        _env_prefix="ISOLATED_TEST_",
        mail_mode="smtp",
        smtp_sender="13462582396@163.com",
        smtp_username="13462582396@163.com",
        smtp_password="synthetic-secret",
        smtp_sender_name="BinAgent",
    )
    deliveries = []

    class CaptureSMTP:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def login(self, *_):
            pass

        def send_message(self, message, **kwargs):
            # SMTP is the external delivery boundary; inspect real EmailMessage serialization.
            deliveries.append((message, kwargs))

    monkeypatch.setattr("app.mail.smtplib.SMTP_SSL", CaptureSMTP)
    send_code(settings, "123456@qq.com", "123456")
    message, envelope = deliveries[0]
    assert parseaddr(str(message["From"])) == ("BinAgent", "13462582396@163.com")
    assert envelope["from_addr"] == "13462582396@163.com"
    assert "注册" in message["Subject"]
    assert "123456" in message.get_content()
    from app.mail import send_reset_code

    send_reset_code(settings, "123456@qq.com", "654321")
    message, _ = deliveries[1]
    assert "重置密码" in message["Subject"]
    assert "654321" in message.get_content()
    assert "123456" not in message.get_content()


@pytest.mark.parametrize("name", ["BinAgent\r\nBcc:bad@example.test", "bad\nname"])
def test_sender_display_name_rejects_header_injection(name):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, _env_prefix="ISOLATED_TEST_", smtp_sender_name=name)


def test_outbox_distinguishes_reset_from_registration(tmp_path):
    from app.mail import send_reset_code

    settings = Settings(_env_file=None, _env_prefix="ISOLATED_TEST_", outbox_dir=tmp_path)
    send_code(settings, "123456@qq.com", "123456")
    send_reset_code(settings, "123456@qq.com", "654321")
    entries = [json.loads(p.read_text(encoding="utf-8")) for p in tmp_path.glob("*.json")]
    assert {entry["purpose"] for entry in entries} == {"registration", "password-reset"}
    assert all(entry["from_name"] == "BinAgent" for entry in entries)
