"""Alembic migration creating email_lookup_cache and provider_usage tables.

Revision ID: 002_email_cache_and_usage
Revises: 001_create_resumes
Create Date: 2026-12-08 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002_email_cache_and_usage"
down_revision: str | Sequence[str] | None = "001_create_resumes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create email_lookup_cache and provider_usage tables."""
    op.create_table(
        "email_lookup_cache",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("linkedin_url", sa.String(length=512), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("person", sa.JSON(), nullable=True),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("linkedin_url", name="uq_email_lookup_cache_linkedin_url"),
    )
    op.create_index(
        "ix_email_lookup_cache_linkedin_url",
        "email_lookup_cache",
        ["linkedin_url"],
        unique=True,
    )

    op.create_table(
        "provider_usage",
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("lookups", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("hits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("credits_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("provider", "month"),
    )


def downgrade() -> None:
    """Drop email_lookup_cache and provider_usage tables."""
    op.drop_table("provider_usage")
    op.drop_index("ix_email_lookup_cache_linkedin_url", table_name="email_lookup_cache")
    op.drop_table("email_lookup_cache")
