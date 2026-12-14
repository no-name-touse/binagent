"""Password work is intentionally performed outside database write transactions."""

import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

hasher = PasswordHasher()
_dummy_hash = hasher.hash(secrets.token_urlsafe(32))


def hash_password(password: str) -> str:
    return hasher.hash(password)


def verify_password(encoded: str | None, password: str) -> bool:
    try:
        verified = hasher.verify(encoded or _dummy_hash, password)
        return bool(encoded) and verified
    except (VerificationError, InvalidHashError):
        return False
