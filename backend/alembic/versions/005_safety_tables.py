"""Alembic migration creating do_not_contact and contact_log safety tables.

Revision ID: 005_safety_tables
Revises: 004_runs_and_leads
Create Date: 2026-12-09 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "005_safety_tables"
down_revision: str | Sequence[str] | None = "004_runs_and_leads"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create do_not_contact and contact_log tables."""
    op.create_table(
        "do_not_contact",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("entry_type", sa.String(length=16), nullable=False),
        sa.Column("value", sa.String(length=320), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "entry_type", "value", name="uq_dnc_user_type_value"),
    )
    op.create_index("ix_do_not_contact_user_id", "do_not_contact", ["user_id"], unique=False)

    op.create_table(
        "contact_log",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("domain", sa.String(length=255), nullable=True),
        sa.Column("run_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("lead_id", sa.String(length=64), nullable=True),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_contact_log_user_id", "contact_log", ["user_id"], unique=False)
    op.create_index("ix_contact_log_email", "contact_log", ["email"], unique=False)
    op.create_index("ix_contact_log_created_at", "contact_log", ["created_at"], unique=False)


def downgrade() -> None:
    """Drop contact_log and do_not_contact tables."""
    op.drop_index("ix_contact_log_created_at", table_name="contact_log")
    op.drop_index("ix_contact_log_email", table_name="contact_log")
    op.drop_index("ix_contact_log_user_id", table_name="contact_log")
    op.drop_table("contact_log")

    op.drop_index("ix_do_not_contact_user_id", table_name="do_not_contact")
    op.drop_table("do_not_contact")
