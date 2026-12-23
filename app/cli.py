"""Operator commands for roles. Requires shell access to the server, not the public API.

    ADMIN_EMAIL=... ADMIN_PASSWORD=... python -m app.cli create-admin
    python -m app.cli set-role user@example.com manager
"""

import argparse
import asyncio
import os
import sys

from pydantic import ValidationError as SchemaError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory, engine
from app.schemas.user import UserCreate, UserRole
from app.services.audit_service import AuditService
from app.services.auth_service import AuthService


class CliError(Exception):
    pass


async def create_admin(db: AsyncSession, env: dict[str, str]) -> str:
    """Create the admin described by ADMIN_EMAIL / ADMIN_PASSWORD / ADMIN_NAME."""
    email, password = env.get("ADMIN_EMAIL"), env.get("ADMIN_PASSWORD")
    if not email or not password:
        raise CliError("Set the ADMIN_EMAIL and ADMIN_PASSWORD environment variables")
    try:
        data = UserCreate(name=env.get("ADMIN_NAME") or "Admin", email=email, password=password)
    except SchemaError as exc:
        # Report field names and messages only, never the submitted values.
        problems = "; ".join(f"{e['loc'][0]}: {e['msg']}" for e in exc.errors())
        raise CliError(problems) from None

    service = AuthService(db)
    existing = await service.get_user_by_email(data.email)
    if existing:
        if existing.role == UserRole.admin:
            return f"Admin {data.email} already exists, nothing to do"
        # Never promote silently: someone else may have registered this address.
        raise CliError(
            f"{data.email} is already registered with role '{existing.role}'. "
            "If it is yours, run: python -m app.cli set-role <email> admin"
        )

    user = await service.register(data, role=UserRole.admin)
    await AuditService(db).log("user", user.id, "admin_created")
    return f"Admin {data.email} created"


async def set_role(db: AsyncSession, email: str, role: str) -> str:
    """Change the role of an existing user."""
    user = await AuthService(db).get_user_by_email(email)
    if not user:
        raise CliError(f"No user with email {email}")
    previous = user.role
    user.role = UserRole(role).value
    await db.flush()
    await AuditService(db).log(
        "user", user.id, "role_changed", payload={"from": previous, "to": user.role}
    )
    return f"{email}: {previous} -> {user.role}"


async def _run(args: argparse.Namespace) -> str:
    try:
        async with async_session_factory() as db:
            if args.command == "create-admin":
                message = await create_admin(db, dict(os.environ))
            else:
                message = await set_role(db, args.email, args.role)
            await db.commit()
            return message
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("create-admin", help="create the first admin from environment variables")
    role_parser = commands.add_parser("set-role", help="change the role of an existing user")
    role_parser.add_argument("email")
    role_parser.add_argument("role", choices=[r.value for r in UserRole])

    try:
        print(asyncio.run(_run(parser.parse_args())))
    except CliError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
