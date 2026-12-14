"""Run `python -m app.cli cleanup` periodically to expire authentication records."""

import argparse
import time

from sqlalchemy import delete

from app.chat.previews import backfill_previews
from app.config import Settings
from app.db import build_engine, transaction
from app.models import AuthSession, EmailCode, PasswordResetCode, RateLimit


def cleanup(engine, now: int) -> dict[str, int]:
    removed = {}
    # Independent transactions never retain rate/session locks while waiting
    # for an email row held by authentication.
    for model in (AuthSession, RateLimit):
        with transaction(engine) as db:
            result = db.execute(delete(model).where(model.expires_at <= now))
            removed[model.__tablename__] = result.rowcount
    for model in (EmailCode, PasswordResetCode):
        with transaction(engine) as db:
            result = db.execute(
                delete(model).where(model.expires_at <= now, model.last_sent_at <= now - 3600)
            )
            removed[model.__tablename__] = result.rowcount
    return removed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["cleanup", "backfill-previews"])
    args = parser.parse_args()
    engine = build_engine(Settings().database_url)
    try:
        if args.command == "backfill-previews":
            print(f"previews created: {backfill_previews(engine)}")
        else:
            for table, count in cleanup(engine, int(time.time())).items():
                print(f"{table}: removed {count}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
