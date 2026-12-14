import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import inspect, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.auth import current_user, router
from app.chat.images import MAX_BODY_BYTES
from app.chat.routes import router as chat_router
from app.config import Settings
from app.db import build_engine
from app.mail import send_code, send_reset_code
from app.password_recovery import router as password_recovery_router
from app.security import load_secret
from tools.submit_rate_limit import RateLimitUnavailable, SubmitRateLimiter


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = build_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(app):
        redis_url = settings.submit_rate_limit_redis_url.get_secret_value()
        limiter = None
        try:
            if redis_url:
                limiter = SubmitRateLimiter(
                    redis_url,
                    settings.submit_rate_limit_max_requests,
                    settings.submit_rate_limit_window_seconds,
                )
            app.state.submit_rate_limiter = limiter
            yield
        finally:
            engine.dispose()
            if limiter is not None:
                await limiter.aclose()

    app = FastAPI(title="BinAgent API", version="0.1.0", lifespan=lifespan)
    app.state.submit_rate_limiter = None
    app.state.settings = settings
    app.state.engine = engine
    app.state.secret = load_secret(settings.secret_key)
    app.state.clock = time.time
    app.state.mailer = send_code
    app.state.reset_mailer = send_reset_code
    app.include_router(router)
    app.include_router(password_recovery_router)
    app.include_router(chat_router)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Pydantic's default input/ctx fields can include raw passwords or full request bodies.
        errors = [
            {"type": error["type"], "loc": error["loc"], "msg": error["msg"]}
            for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": errors})

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        if (
            request.method not in {"GET", "HEAD", "OPTIONS"}
            and request.headers.get("origin") not in settings.allowed_origins
        ):
            return JSONResponse(status_code=403, content={"detail": "请求来源不受信任"})
        if (
            request.method == "POST"
            and request.url.path.startswith("/api/conversations/")
            and request.url.path.endswith("/messages")
        ):

            def authenticate_upload():
                with Session(engine) as db:
                    return current_user(request, db).id

            try:
                user_id = await run_in_threadpool(authenticate_upload)
            except HTTPException as exc:
                return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
            length = request.headers.get("content-length")
            if length and (not length.isdecimal() or int(length) > MAX_BODY_BYTES):
                return JSONResponse(status_code=413, content={"detail": "上传请求过大"})
            limiter = request.app.state.submit_rate_limiter
            if limiter is not None:
                try:
                    retry_after = await limiter.retry_after(user_id)
                except RateLimitUnavailable:
                    return JSONResponse(
                        status_code=503, content={"detail": "提交暂不可用，请稍后重试"}
                    )
                if retry_after is not None:
                    return JSONResponse(
                        status_code=429,
                        content={"detail": "提交过于频繁，请稍后重试"},
                        headers={"Retry-After": str(retry_after)},
                    )
            chunks = []
            size = 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_BODY_BYTES:
                    return JSONResponse(status_code=413, content={"detail": "上传请求过大"})
                chunks.append(chunk)
            request._body = b"".join(chunks)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    @app.get("/api/health", tags=["system"])
    def health():
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
                tables = set(inspect(connection).get_table_names())
                if (
                    not {
                        "users",
                        "email_login_codes",
                        "auth_sessions",
                        "auth_rate_limits",
                        "alembic_version",
                        "conversations",
                        "chat_messages",
                        "chat_attachments",
                        "generation_jobs",
                        "generation_job_inputs",
                        "password_reset_codes",
                    }
                    <= tables
                ):
                    raise RuntimeError("Database migrations required")
                schema = inspect(connection)
                for table, column in (
                    ("users", "password_hash"),
                    ("generation_jobs", "aspect_ratio"),
                    ("generation_jobs", "resolution"),
                    ("chat_attachments", "position"),
                    ("chat_attachments", "preview_data"),
                    ("generation_jobs", "generation_mode"),
                    ("conversations", "pinned"),
                    ("conversations", "title_customized"),
                    ("generation_jobs", "watermark_id"),
                    ("chat_attachments", "watermark_id"),
                    ("chat_attachments", "watermark_verified"),
                    ("chat_attachments", "output_sha256"),
                    ("chat_messages", "analysis"),
                    ("generation_jobs", "requirements"),
                ):
                    if column not in {item["name"] for item in schema.get_columns(table)}:
                        raise RuntimeError("Database migrations required")
        except (SQLAlchemyError, RuntimeError):
            return JSONResponse(status_code=503, content={"status": "not_ready"})
        return {"status": "ok"}

    return app
