"""Alembic migration creating runs and leads tables.

Revision ID: 004_runs_and_leads
Revises: 003_resume_analysis_fields
Create Date: 2026-12-08 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "004_runs_and_leads"
down_revision: str | Sequence[str] | None = "003_resume_analysis_fields"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create runs and leads tables with indexes and foreign keys."""
    op.create_table(
        "runs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("role", sa.String(length=200), nullable=False),
        sa.Column("job_description", sa.Text(), nullable=True),
        sa.Column("tone", sa.String(length=64), nullable=False, server_default="professional"),
        sa.Column("resume_mode", sa.String(length=16), nullable=False, server_default="auto"),
        sa.Column("pinned_resume_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="running"),
        sa.Column("send_mode", sa.String(length=16), nullable=False, server_default="draft"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_runs_user_id", "runs", ["user_id"], unique=False)

    op.create_table(
        "leads",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("url", sa.String(length=512), nullable=False),
        sa.Column("user_name", sa.String(length=200), nullable=True),
        sa.Column("user_company", sa.String(length=200), nullable=True),
        sa.Column("user_title", sa.String(length=200), nullable=True),
        sa.Column("user_email", sa.String(length=320), nullable=True),
        sa.Column("user_notes", sa.Text(), nullable=True),
        sa.Column("profile", sa.JSON(), nullable=True),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("email_status", sa.String(length=32), nullable=True),
        sa.Column("email_provider", sa.String(length=64), nullable=True),
        sa.Column("email_source", sa.String(length=16), nullable=True),
        sa.Column("manual_lookup_url", sa.String(length=1024), nullable=True),
        sa.Column("person", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("skip_reason", sa.Text(), nullable=True),
        sa.Column("selected_resume_id", sa.String(length=64), nullable=True),
        sa.Column("resume_reason", sa.Text(), nullable=True),
        sa.Column("resume_confidence", sa.Float(), nullable=True),
        sa.Column("hooks", sa.JSON(), nullable=True),
        sa.Column("subject", sa.String(length=255), nullable=True),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("critique_notes", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("mail_draft_id", sa.String(length=255), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_leads_run_id", "leads", ["run_id"], unique=False)


def downgrade() -> None:
    """Drop leads and runs tables."""
    op.drop_index("ix_leads_run_id", table_name="leads")
    op.drop_table("leads")
    op.drop_index("ix_runs_user_id", table_name="runs")
    op.drop_table("runs")
