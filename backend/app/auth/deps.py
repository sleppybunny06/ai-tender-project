import secrets
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import InvalidToken, decode_token
from app.config import get_settings
from app.db import get_session
from app.models import User

SessionDep = Annotated[AsyncSession, Depends(get_session)]
_bearer = HTTPBearer(auto_error=False)


def _unauthorized(detail: str = "not authenticated") -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


async def current_user(
    session: SessionDep,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if creds is None:
        raise _unauthorized()
    try:
        user_id, version = decode_token(creds.credentials, "access")
    except InvalidToken:
        raise _unauthorized("invalid token") from None
    user = await session.get(User, user_id)
    if user is None or not user.is_active or user.token_version != version:
        raise _unauthorized("invalid token")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


async def require_admin(user: CurrentUser) -> User:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin only")
    return user


AdminUser = Annotated[User, Depends(require_admin)]


def require_header_token(header: str, setting: str) -> Callable[..., None]:
    """Dependency that checks a shared-secret header (cron, runner, diag) in constant time."""

    def _check(value: Annotated[str | None, Header(alias=header)] = None) -> None:
        expected = getattr(get_settings(), setting)
        if not expected or not value or not secrets.compare_digest(value, expected):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"invalid {header}")

    return _check
