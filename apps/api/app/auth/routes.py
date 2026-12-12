import uuid
from datetime import datetime
from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.activity import log_activity
from app.auth.deps import AdminUser, CurrentUser, SessionDep
from app.auth.google import GoogleNotAllowed, GoogleTokenInvalid, get_google_verifier
from app.auth.ratelimit import login_limiter
from app.auth.security import (
    DUMMY_HASH,
    InvalidToken,
    TokenPair,
    create_tokens,
    decode_token,
    hash_password,
    verify_password,
)
from app.middleware import client_ip
from app.models import User

router = APIRouter(tags=["auth"])

Role = Literal["admin", "member"]
BAD_LOGIN = "incorrect email or password"


class LoginIn(BaseModel):
    email: str
    password: str


class GoogleLoginIn(BaseModel):
    id_token: str = Field(min_length=1, max_length=8000)


NOT_INVITED = "not_invited"


class RefreshIn(BaseModel):
    refresh_token: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: str
    name: str
    role: str
    is_active: bool
    created_at: datetime


class UserCreate(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=10, max_length=200)
    role: Role = "member"


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    role: Role | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=10, max_length=200)


@router.post("/auth/login", response_model=TokenPair)
async def login(body: LoginIn, request: Request, session: SessionDep) -> TokenPair:
    email = body.email.strip().lower()
    ip = client_ip(request.scope)
    wait = login_limiter.retry_after(email, ip)
    if wait is not None:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "too many login attempts", headers={"Retry-After": str(wait)}
        )
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    # Always run one hash, off the event loop, so response time doesn't reveal unknown emails.
    password_hash = user.password_hash if user is not None else DUMMY_HASH
    ok = await run_in_threadpool(verify_password, body.password, password_hash)
    if user is None or not user.is_active or not ok:
        login_limiter.record_failure(email, ip)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, BAD_LOGIN)
    return create_tokens(user.id, user.token_version)


@router.post("/auth/google", response_model=TokenPair)
async def google_login(
    body: GoogleLoginIn,
    request: Request,
    session: SessionDep,
    verify: Annotated[Callable[[str], str], Depends(get_google_verifier)],
) -> TokenPair:
    """Sign in with a Firebase ID token from the Google popup. Only an existing, active user whose
    email matches the verified Google account gets tokens; nobody is created here."""
    ip = client_ip(request.scope)

    def too_many(email: str) -> None:
        wait = login_limiter.retry_after(email, ip)
        if wait is not None:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS, "too many login attempts", headers={"Retry-After": str(wait)}
            )

    too_many("")
    try:
        email = await run_in_threadpool(verify, body.id_token)
    except GoogleTokenInvalid:
        login_limiter.record_failure("", ip)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid google session") from None
    except GoogleNotAllowed:
        login_limiter.record_failure("", ip)
        raise HTTPException(status.HTTP_403_FORBIDDEN, NOT_INVITED) from None
    too_many(email)
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None or not user.is_active:
        login_limiter.record_failure(email, ip)
        raise HTTPException(status.HTTP_403_FORBIDDEN, NOT_INVITED)
    return create_tokens(user.id, user.token_version)


@router.post("/auth/refresh", response_model=TokenPair)
async def refresh(body: RefreshIn, session: SessionDep) -> TokenPair:
    try:
        user_id, version = decode_token(body.refresh_token, "refresh")
    except InvalidToken:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid refresh token") from None
    user = await session.get(User, user_id)
    if user is None or not user.is_active or user.token_version != version:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid refresh token")
    return create_tokens(user.id, user.token_version)


@router.get("/auth/me", response_model=UserOut)
async def me(user: CurrentUser) -> User:
    return user


@router.get("/users", response_model=list[UserOut])
async def list_users(admin: AdminUser, session: SessionDep) -> list[User]:
    rows = await session.execute(select(User).where(User.company_id == admin.company_id).order_by(User.created_at))
    return list(rows.scalars())


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(body: UserCreate, admin: AdminUser, session: SessionDep) -> User:
    email = body.email.strip().lower()
    exists = await session.scalar(select(func.count()).select_from(User).where(User.email == email))
    if exists:
        raise HTTPException(status.HTTP_409_CONFLICT, "email already in use")
    user = User(
        company_id=admin.company_id,
        email=email,
        name=body.name.strip(),
        role=body.role,
        password_hash=await run_in_threadpool(hash_password, body.password),
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, "email already in use") from None
    await log_activity(
        session,
        company_id=admin.company_id,
        user_id=admin.id,
        action="user.created",
        entity_type="user",
        entity_id=user.id,
        details={"email": email, "role": body.role},
    )
    await session.commit()
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(user_id: uuid.UUID, body: UserUpdate, admin: AdminUser, session: SessionDep) -> User:
    user = await session.get(User, user_id)
    if user is None or user.company_id != admin.company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "user not found")
    changes = body.model_dump(exclude_unset=True)
    revoke = False
    if "password" in changes:
        user.password_hash = await run_in_threadpool(hash_password, changes.pop("password"))
        changes["password"] = "changed"
        revoke = True
    for field in ("name", "role", "is_active"):
        if field in changes:
            if field != "name" and getattr(user, field) != changes[field]:
                revoke = True
            setattr(user, field, changes[field])
    if revoke:  # log out every existing session of this user
        user.token_version += 1
    await log_activity(
        session,
        company_id=admin.company_id,
        user_id=admin.id,
        action="user.updated",
        entity_type="user",
        entity_id=user.id,
        details=changes,
    )
    await session.commit()
    return user
