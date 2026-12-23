"""Allow the 'sales' role and make 'viewer' the default.

Revision ID: 003
Revises: 002
Create Date: 2026-12-23
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: str | None = "002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_users_role", "users", type_="check")
    op.create_check_constraint(
        "ck_users_role",
        "users",
        sa.column("role").in_(("admin", "manager", "sales", "viewer")),
    )
    op.alter_column("users", "role", server_default="viewer")


def downgrade() -> None:
    # Fails if 'sales' users exist: the previous constraint did not allow that role.
    op.alter_column("users", "role", server_default="manager")
    op.drop_constraint("ck_users_role", "users", type_="check")
    op.create_check_constraint(
        "ck_users_role",
        "users",
        sa.column("role").in_(("admin", "manager", "viewer")),
    )
