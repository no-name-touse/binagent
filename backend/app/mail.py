import json
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formataddr, parseaddr

from app.config import Settings


def send_code(settings: Settings, email: str, code: str) -> None:
    _send_code(settings, email, code, purpose="registration")


def send_reset_code(settings: Settings, email: str, code: str) -> None:
    _send_code(settings, email, code, purpose="password-reset")


def _send_code(settings: Settings, email: str, code: str, *, purpose: str) -> None:
    action = "重置密码" if purpose == "password-reset" else "注册"
    subject = f"BinAgent {action}验证码"
    if settings.mail_mode == "outbox":
        settings.outbox_dir.mkdir(parents=True, exist_ok=True)
        sent_at_ns = time.time_ns()
        path = settings.outbox_dir / f"{sent_at_ns}-{secrets.token_hex(4)}.json"
        with path.open("x", encoding="utf-8") as stream:
            path.chmod(0o600)
            json.dump(
                {
                    "to": email,
                    "code": code,
                    "sent_at_ns": sent_at_ns,
                    "subject": subject,
                    "purpose": purpose,
                    "from_name": settings.smtp_sender_name,
                    "expires_in_seconds": 300,
                },
                stream,
                ensure_ascii=False,
            )
        return
    message = EmailMessage()
    message["Subject"] = subject
    sender = parseaddr(settings.smtp_sender)[1]
    message["From"] = formataddr((settings.smtp_sender_name, sender))
    message["To"] = email
    message.set_content(
        f"你的 BinAgent {action}验证码为：{code}\n5 分钟内有效，请勿向他人透露。如非本人操作，请忽略。"
    )
    context = ssl.create_default_context()
    if settings.smtp_security == "ssl":
        with smtplib.SMTP_SSL(
            settings.smtp_host, settings.smtp_port, timeout=10, context=context
        ) as smtp:
            smtp.login(settings.smtp_username, settings.smtp_password)
            smtp.send_message(message, from_addr=sender, to_addrs=[email])
    else:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            smtp.ehlo()
            smtp.starttls(context=context)
            smtp.ehlo()
            smtp.login(settings.smtp_username, settings.smtp_password)
            smtp.send_message(message, from_addr=sender, to_addrs=[email])
