"""Admin command line: `python -m app.cli create-admin --email E --name N --password P`."""

import argparse
import asyncio
import sys

from sqlalchemy import select

from app.auth.security import hash_password
from app.db import get_sessionmaker
from app.models import Company, User


async def create_admin(email: str, name: str, password: str) -> str:
    email = email.strip().lower()
    async with get_sessionmaker()() as session:
        company = (await session.execute(select(Company))).scalars().first()
        if company is None:
            raise SystemExit("no company row: run `alembic upgrade head` first")
        if await session.scalar(select(User).where(User.email == email)):
            raise SystemExit(f"user {email} already exists")
        session.add(User(company_id=company.id, email=email, name=name, role="admin", password_hash=hash_password(password)))
        await session.commit()
    return email


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("create-admin", help="create an admin user")
    p.add_argument("--email", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--password", required=True)
    args = parser.parse_args(argv)
    if len(args.password) < 10:
        raise SystemExit("password must be at least 10 characters")
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    print("created admin", asyncio.run(create_admin(args.email, args.name, args.password)))


if __name__ == "__main__":
    main()
