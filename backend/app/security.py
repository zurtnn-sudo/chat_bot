"""Password hashing + token generation — stdlib only (keeps the app air-gapped
with no extra dependencies)."""
from __future__ import annotations

import hashlib
import hmac
import secrets

_ITERATIONS = 200_000
_ALGO = "sha256"


def hash_password(password: str) -> tuple[str, str]:
    """Return (hash_hex, salt_hex) using PBKDF2-HMAC-SHA256."""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(_ALGO, password.encode("utf-8"), bytes.fromhex(salt), _ITERATIONS)
    return digest.hex(), salt


def verify_password(password: str, hash_hex: str, salt_hex: str) -> bool:
    """Constant-time check of `password` against a stored (hash_hex, salt_hex)."""
    digest = hashlib.pbkdf2_hmac(_ALGO, password.encode("utf-8"), bytes.fromhex(salt_hex), _ITERATIONS)
    return hmac.compare_digest(digest.hex(), hash_hex)  # constant-time compare


def new_token() -> str:
    """A URL-safe opaque bearer token (stored in auth_tokens, server-side revocable)."""
    return secrets.token_urlsafe(32)
