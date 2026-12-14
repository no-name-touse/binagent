import hashlib
import hmac
import secrets
from pathlib import Path

from sqlalchemy import case
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.models import EmailCode, RateLimit


def load_secret(configured: str) -> str:
    if configured:
        return configured
    path = Path(".local/dev-secret")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as stream:
            path.chmod(0o600)
            stream.write(secrets.token_urlsafe(48))
    except FileExistsError:
        pass
    return path.read_text(encoding="utf-8")


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def keyed_digest(secret: str, *parts: str) -> str:
    return hmac.new(secret.encode(), "\x00".join(parts).encode(), hashlib.sha256).hexdigest()


def insert_for(db, model):
    return (sqlite_insert if db.bind.dialect.name == "sqlite" else pg_insert)(model)


def lock_email(db, email: str) -> EmailCode:
    db.execute(insert_for(db, EmailCode).values(email=email).on_conflict_do_nothing())
    from sqlalchemy import select

    return db.scalar(select(EmailCode).where(EmailCode.email == email).with_for_update())


def rate_wait(db, secret: str, scope: str, identifier: str, limit: int, now: int) -> int:
    key = keyed_digest(secret, "rate", scope, identifier)
    expired = RateLimit.expires_at <= now
    statement = insert_for(db, RateLimit).values(key=key, count=1, expires_at=now + 3600)
    statement = statement.on_conflict_do_update(
        index_elements=[RateLimit.key],
        set_={
            "count": case((expired, 1), else_=RateLimit.count + 1),
            "expires_at": case((expired, now + 3600), else_=RateLimit.expires_at),
        },
    ).returning(RateLimit.count, RateLimit.expires_at)
    count, expires_at = db.execute(statement).one()
    return max(1, expires_at - now) if count > limit else 0
