"""Email verification for password changes, isolated from registration/login."""

import hmac
import secrets
import smtplib

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import delete, select

from app.auth import rate_pair
from app.db import transaction
from app.models import AuthSession, PasswordResetCode, User
from app.passwords import hash_password
from app.schemas import CodeOutput, EmailInput, MessageOutput, PasswordResetInput
from app.security import digest, keyed_digest, lock_email

router = APIRouter(prefix="/api/auth/password", tags=["account"])
INVALID_CODE = "验证码无效或已过期，请重新获取"


def reset_digest(state, email: str, code: str) -> str:
    return keyed_digest(state.secret, "password-reset", email, code)


@router.post("/reset-code", response_model=CodeOutput)
def send_reset_code(payload: EmailInput, request: Request):
    state = request.app.state
    now = int(state.clock())
    error = None
    with transaction(state.engine) as db:
        registration = lock_email(db, payload.email)
        retry = rate_pair(db, request, "send", payload.email, now)
        user = db.scalar(select(User).where(User.email == payload.email))
        record = db.get(PasswordResetCode, payload.email)
        if retry:
            error = HTTPException(
                429, "操作过于频繁，请稍后重试", headers={"Retry-After": str(retry)}
            )
        elif not user or not user.password_hash:
            error = HTTPException(404, "该邮箱尚未完成注册，请先注册并设置密码")
        elif record and record.last_sent_at and now - record.last_sent_at < 60:
            wait = max(1, 60 - (now - record.last_sent_at))
            error = HTTPException(429, f"请在 {wait} 秒后重试", headers={"Retry-After": str(wait)})
        else:
            code = f"{secrets.randbelow(1000000):06d}"
            while (
                record
                and hmac.compare_digest(record.digest, reset_digest(state, payload.email, code))
            ) or hmac.compare_digest(
                registration.digest, keyed_digest(state.secret, "code", payload.email, code)
            ):
                code = f"{secrets.randbelow(1000000):06d}"
            try:
                state.reset_mailer(state.settings, payload.email, code)
            except (OSError, smtplib.SMTPException):
                error = HTTPException(503, "邮件暂时无法发送，请稍后重试")
            else:
                if record is None:
                    record = PasswordResetCode(email=payload.email)
                    db.add(record)
                record.digest = reset_digest(state, payload.email, code)
                record.password_fingerprint = digest(user.password_hash)
                record.expires_at = now + 300
                record.last_sent_at = now
                record.attempts = 5
                record.consumed = False
    if error:
        raise error
    return CodeOutput(
        message="重置密码验证码已发送，请检查收件箱与垃圾邮件", retry_after_seconds=60
    )


def valid_code(record, user, candidate: str, now: int) -> bool:
    return bool(
        user
        and user.password_hash
        and record
        and not record.consumed
        and record.expires_at > now
        and record.attempts > 0
        and hmac.compare_digest(record.password_fingerprint, digest(user.password_hash))
        and hmac.compare_digest(record.digest, candidate)
    )


@router.post("/reset", response_model=MessageOutput)
def reset_password(payload: PasswordResetInput, request: Request, response: Response):
    state = request.app.state
    candidate = reset_digest(state, payload.email, payload.code)
    error = None
    # Commit rate/attempt counters and release every lock before expensive Argon2.
    with transaction(state.engine) as db:
        lock_email(db, payload.email)
        retry = rate_pair(db, request, "reset-verify", payload.email, int(state.clock()))
        record = db.get(PasswordResetCode, payload.email)
        user = db.scalar(select(User).where(User.email == payload.email))
        if retry:
            error = HTTPException(
                429, "验证过于频繁，请稍后重试", headers={"Retry-After": str(retry)}
            )
        elif not valid_code(record, user, candidate, int(state.clock())):
            if record and not record.consumed and record.attempts > 0:
                record.attempts -= 1
            error = HTTPException(400, INVALID_CODE)
        else:
            fingerprint = record.password_fingerprint
    if error:
        raise error
    encoded = hash_password(payload.password.get_secret_value())
    # Resend, expiry, password change or another successful reset may have occurred.
    with transaction(state.engine) as db:
        registration = lock_email(db, payload.email)
        record = db.get(PasswordResetCode, payload.email)
        user = db.scalar(select(User).where(User.email == payload.email).with_for_update())
        now = int(state.clock())
        if (
            not valid_code(record, user, candidate, now)
            or record.password_fingerprint != fingerprint
        ):
            raise HTTPException(400, INVALID_CODE)
        record.consumed = True
        registration.consumed = True
        user.password_hash = encoded
        user.updated_at = now
        db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    response.delete_cookie(
        state.settings.cookie_name,
        path="/",
        httponly=True,
        secure=state.settings.secure_cookie,
        samesite="lax",
    )
    return MessageOutput(message="密码已重置，请使用新密码登录")
