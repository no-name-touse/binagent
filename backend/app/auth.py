import hmac
import secrets
import smtplib
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db import transaction
from app.models import AuthSession, User
from app.passwords import hash_password, verify_password
from app.schemas import (
    CodeOutput,
    EmailInput,
    LoginInput,
    MessageOutput,
    PasswordInput,
    PasswordLoginInput,
    ProfileInput,
    UserOutput,
)
from app.security import digest, keyed_digest, lock_email, rate_wait

router = APIRouter(prefix="/api", tags=["account"])


def view(user: User) -> UserOutput:
    return UserOutput(
        id=user.id,
        email=user.email,
        nickname=user.nickname,
        has_password=bool(user.password_hash),
        **{
            field: datetime.fromtimestamp(getattr(user, field), UTC)
            for field in ("created_at", "updated_at", "last_login_at")
        },
    )


def current_user(request: Request, db: Session, *, require_password: bool = True) -> User:
    token = request.cookies.get(request.app.state.settings.cookie_name, "")
    if not token or len(token) > 128:
        raise HTTPException(401, "请先登录")
    session = db.get(AuthSession, digest(token))
    if not session or session.expires_at <= int(request.app.state.clock()):
        raise HTTPException(401, "登录已过期，请重新登录")
    user = db.get(User, session.user_id)
    if not user:
        raise HTTPException(401, "请重新登录")
    if require_password and not user.password_hash:
        raise HTTPException(403, "请先设置登录密码")
    return user


def create_session(db, request, user, now, *, revoke_all=False):
    state = request.app.state
    previous = request.cookies.get(state.settings.cookie_name)
    if revoke_all:
        db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    elif previous:
        db.execute(delete(AuthSession).where(AuthSession.digest == digest(previous)))
    token = secrets.token_urlsafe(32)
    db.add(
        AuthSession(
            digest=digest(token),
            user_id=user.id,
            created_at=now,
            expires_at=now + state.settings.session_seconds,
        )
    )
    return token


def set_session_cookie(request, response, token):
    settings = request.app.state.settings
    response.set_cookie(
        settings.cookie_name,
        token,
        max_age=settings.session_seconds,
        httponly=True,
        secure=settings.secure_cookie,
        samesite="lax",
        path="/",
    )


def rate_pair(db, request, action, email, now):
    secret = request.app.state.secret
    ip = request.client.host if request.client else "unknown"
    email_limit, ip_limit = (5, 20) if action == "send" else (20, 60)
    email_wait = rate_wait(db, secret, f"{action}:email", email, email_limit, now)
    ip_wait = rate_wait(db, secret, f"{action}:ip", ip, ip_limit, now)
    return max(email_wait, ip_wait)


@router.post("/auth/email-code", response_model=CodeOutput)
def email_code(payload: EmailInput, request: Request):
    state = request.app.state
    now = int(state.clock())
    error = None
    with transaction(state.engine) as db:
        record = lock_email(db, payload.email)
        retry_after = rate_pair(db, request, "send", payload.email, now)
        if retry_after:
            error = HTTPException(
                429, "操作过于频繁，请稍后重试", headers={"Retry-After": str(retry_after)}
            )
        elif db.scalar(select(User.password_hash).where(User.email == payload.email)):
            error = HTTPException(409, "该邮箱已有账号，请使用密码登录")
        elif record.last_sent_at and now - record.last_sent_at < 60:
            remaining = max(1, 60 - (now - record.last_sent_at))
            error = HTTPException(
                429, f"请在 {remaining} 秒后重试", headers={"Retry-After": str(remaining)}
            )
        else:
            code = f"{secrets.randbelow(1000000):06d}"
            # A resend must not accidentally reproduce the previous valid code.
            while hmac.compare_digest(
                record.digest, keyed_digest(state.secret, "code", payload.email, code)
            ):
                code = f"{secrets.randbelow(1000000):06d}"
            try:
                state.mailer(state.settings, payload.email, code)
            except (OSError, smtplib.SMTPException):
                error = HTTPException(503, "邮件暂时无法发送，请稍后重试")
            else:
                record.digest = keyed_digest(state.secret, "code", payload.email, code)
                record.expires_at = now + 300
                record.attempts = 5
                record.consumed = False
                record.last_sent_at = now
    # Commit failed-attempt counters before returning errors.
    if error:
        raise error
    return CodeOutput(
        message="注册验证码已发送，请检查收件箱与垃圾邮件",
        retry_after_seconds=60,
    )


@router.post("/auth/login", response_model=UserOutput)
def login(payload: LoginInput, request: Request, response: Response):
    state = request.app.state
    now = int(state.clock())
    error = None
    token = None
    result = None
    with transaction(state.engine) as db:
        record = lock_email(db, payload.email)
        retry_after = rate_pair(db, request, "verify", payload.email, now)
        if retry_after:
            error = HTTPException(
                429, "验证过于频繁，请稍后重试", headers={"Retry-After": str(retry_after)}
            )
        elif (
            db.scalar(select(User.password_hash).where(User.email == payload.email))
            or record.consumed
            or record.expires_at <= now
            or record.attempts <= 0
        ):
            error = HTTPException(400, "验证码无效或已过期，请重新获取")
        elif not hmac.compare_digest(
            record.digest, keyed_digest(state.secret, "code", payload.email, payload.code)
        ):
            record.attempts -= 1
            error = HTTPException(400, "验证码无效或已过期，请重新获取")
        else:
            record.consumed = True
            user = db.scalar(select(User).where(User.email == payload.email))
            if user is None:
                user = User(
                    email=payload.email,
                    nickname="新朋友",
                    created_at=now,
                    updated_at=now,
                    last_login_at=now,
                )
                db.add(user)
                db.flush()
            else:
                user.last_login_at = now
            token = create_session(db, request, user, now)
            result = view(user)
    if error:
        raise error
    set_session_cookie(request, response, token)
    return result


@router.post("/auth/password/setup", response_model=UserOutput)
def setup_password(payload: PasswordInput, request: Request, response: Response):
    state = request.app.state
    with Session(state.engine) as db:
        user = current_user(request, db, require_password=False)
        email = user.email
        if user.password_hash:
            raise HTTPException(409, "账号已经设置密码，请使用密码登录")
    encoded = hash_password(payload.password.get_secret_value())
    with transaction(state.engine) as db:
        lock_email(db, email)
        user = current_user(request, db, require_password=False)
        user = db.scalar(
            select(User)
            .where(User.id == user.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if user.password_hash:
            raise HTTPException(409, "账号已经设置密码，请使用密码登录")
        now = int(state.clock())
        user.password_hash = encoded
        user.updated_at = now
        token = create_session(db, request, user, now, revoke_all=True)
        result = view(user)
    set_session_cookie(request, response, token)
    return result


@router.post("/auth/password-login", response_model=UserOutput)
def password_login(payload: PasswordLoginInput, request: Request, response: Response):
    state = request.app.state
    with transaction(state.engine) as db:
        retry_after = rate_pair(db, request, "password", payload.email, int(state.clock()))
        encoded = db.scalar(select(User.password_hash).where(User.email == payload.email))
    if retry_after:
        raise HTTPException(
            429, "登录过于频繁，请稍后重试", headers={"Retry-After": str(retry_after)}
        )
    if not verify_password(encoded, payload.password.get_secret_value()):
        raise HTTPException(401, "邮箱或密码错误")
    with transaction(state.engine) as db:
        lock_email(db, payload.email)
        user = db.scalar(select(User).where(User.email == payload.email).with_for_update())
        if not user or user.password_hash != encoded:
            raise HTTPException(401, "邮箱或密码错误")
        now = int(state.clock())
        user.last_login_at = now
        token = create_session(db, request, user, now)
        result = view(user)
    set_session_cookie(request, response, token)
    return result


@router.get("/auth/me", response_model=UserOutput)
def me(request: Request):
    with Session(request.app.state.engine) as db:
        return view(current_user(request, db, require_password=False))


@router.post("/auth/logout", response_model=MessageOutput)
def logout(request: Request, response: Response):
    state = request.app.state
    token = request.cookies.get(state.settings.cookie_name)
    if token:
        with transaction(state.engine) as db:
            db.execute(delete(AuthSession).where(AuthSession.digest == digest(token)))
    response.delete_cookie(
        state.settings.cookie_name,
        path="/",
        httponly=True,
        secure=state.settings.secure_cookie,
        samesite="lax",
    )
    return MessageOutput(message="已退出登录")


@router.patch("/users/me", response_model=UserOutput)
def update_profile(payload: ProfileInput, request: Request):
    with transaction(request.app.state.engine) as db:
        user = current_user(request, db)
        user.nickname = payload.nickname
        user.updated_at = int(request.app.state.clock())
        return view(user)
