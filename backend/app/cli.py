"""Admin command line.

    python -m app.cli create-admin --email E --name N    # asks for the password, hidden
    python -m app.cli seed-keywords      # add the company's starting keywords to the watch list
"""

import argparse
import asyncio
import getpass
import sys
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import hash_password
from app.db import get_sessionmaker
from app.models import Company, User, WatchItem
from sources.matching import DEFAULT_KEYWORDS


async def _company(session: AsyncSession) -> Company:
    company = (await session.execute(select(Company).order_by(Company.created_at))).scalars().first()
    if company is None:
        raise SystemExit("no company row: run `alembic upgrade head` first")
    return company


async def create_admin(email: str, name: str, password: str) -> str:
    email = email.strip().lower()
    async with get_sessionmaker()() as session:
        company = await _company(session)
        if await session.scalar(select(User).where(User.email == email)):
            raise SystemExit(f"user {email} already exists")
        session.add(User(company_id=company.id, email=email, name=name, role="admin", password_hash=hash_password(password)))
        await session.commit()
    return email


async def seed_keywords(session: AsyncSession, company_id: uuid.UUID) -> int:
    """Add DEFAULT_KEYWORDS that aren't on the watch list yet. Returns how many were added."""
    existing = set(
        (
            await session.execute(
                select(WatchItem.value).where(WatchItem.company_id == company_id, WatchItem.kind == "keyword")
            )
        ).scalars()
    )
    added = [k for k in DEFAULT_KEYWORDS if k not in existing]
    session.add_all(WatchItem(company_id=company_id, kind="keyword", portal=None, value=k) for k in added)
    await session.flush()
    return len(added)


async def _seed_keywords_cmd() -> int:
    async with get_sessionmaker()() as session:
        company = await _company(session)
        added = await seed_keywords(session, company.id)
        await session.commit()
    return added


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("create-admin", help="create an admin user")
    p.add_argument("--email", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--password", help="omit to be asked for it with hidden typing (keeps it out of shell history)")
    sub.add_parser("seed-keywords", help="add the company's starting keywords to the watch list (safe to re-run)")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    if args.command == "create-admin":
        if args.password is None:
            args.password = getpass.getpass("Password (at least 10 characters): ")
            if getpass.getpass("Repeat password: ") != args.password:
                raise SystemExit("passwords did not match")
        if len(args.password) < 10:
            raise SystemExit("password must be at least 10 characters")
        print("created admin", asyncio.run(create_admin(args.email, args.name, args.password)))
    elif args.command == "seed-keywords":
        print(f"added {asyncio.run(_seed_keywords_cmd())} keywords")


if __name__ == "__main__":
    main()
