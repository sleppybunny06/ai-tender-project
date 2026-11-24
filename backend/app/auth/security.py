import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from pwdlib import PasswordHash
from pydantic import BaseModel

from app.config import get_settings

ACCESS_TTL = timedelta(minutes=15)
REFRESH_TTL = timedelta(days=7)
ALGORITHM = "HS256"

_hasher = PasswordHash.recommended()


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class InvalidToken(Exception):
    pass


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password, password_hash)
    except Exception:
        return False


# A valid hash of a random password, checked for unknown emails so login timing doesn't reveal them.
DUMMY_HASH = _hasher.hash(uuid.uuid4().hex)


def _encode(user_id: uuid.UUID, version: int, token_type: str, ttl: timedelta) -> str:
    now = datetime.now(UTC)
    claims = {
        "sub": str(user_id),
        "ver": version,
        "type": token_type,
        "iat": now,
        "exp": now + ttl,
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(claims, get_settings().jwt_secret, algorithm=ALGORITHM)


def create_tokens(user_id: uuid.UUID, token_version: int = 0) -> TokenPair:
    return TokenPair(
        access_token=_encode(user_id, token_version, "access", ACCESS_TTL),
        refresh_token=_encode(user_id, token_version, "refresh", REFRESH_TTL),
    )


def decode_token(token: str, expected_type: Literal["access", "refresh"]) -> tuple[uuid.UUID, int]:
    """Returns (user id, token version). The caller must compare the version with the user's."""
    try:
        claims = jwt.decode(token, get_settings().jwt_secret, algorithms=[ALGORITHM])
    except jwt.PyJWTError as exc:
        raise InvalidToken(str(exc)) from exc
    if claims.get("type") != expected_type:
        raise InvalidToken("wrong token type")
    try:
        return uuid.UUID(claims["sub"]), int(claims.get("ver", 0))
    except (KeyError, ValueError, TypeError) as exc:
        raise InvalidToken("bad subject") from exc
