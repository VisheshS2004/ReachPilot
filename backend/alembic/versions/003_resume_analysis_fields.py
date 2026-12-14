"""Alembic migration adding candidate_name and domains columns to resumes.

Revision ID: 003_resume_analysis_fields
Revises: 002_email_cache_and_usage
Create Date: 2026-12-08 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003_resume_analysis_fields"
down_revision: str | Sequence[str] | None = "002_email_cache_and_usage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add candidate_name and domains columns to resumes."""
    op.add_column("resumes", sa.Column("candidate_name", sa.String(length=200), nullable=True))
    op.add_column("resumes", sa.Column("domains", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Drop candidate_name and domains columns from resumes."""
    op.drop_column("resumes", "domains")
    op.drop_column("resumes", "candidate_name")
