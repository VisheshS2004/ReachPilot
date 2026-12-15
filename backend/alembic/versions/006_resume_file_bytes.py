"""Alembic migration adding file_bytes column to resumes for ephemeral-disk deploys.

Revision ID: 006_resume_file_bytes
Revises: 005_safety_tables
Create Date: 2026-12-15 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "006_resume_file_bytes"
down_revision: str | Sequence[str] | None = "005_safety_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add nullable binary file_bytes column to resumes table."""
    op.add_column("resumes", sa.Column("file_bytes", sa.LargeBinary(), nullable=True))


def downgrade() -> None:
    """Remove file_bytes column from resumes table."""
    op.drop_column("resumes", "file_bytes")
