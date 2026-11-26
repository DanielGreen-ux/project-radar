"""Add scheduled Web3.Career fetches and their run history.

Revision ID: d8f1a52c7e30
Revises: d4e7c21b9a05
Create Date: 2026-11-26 13:09:58
"""
from alembic import op
import sqlalchemy as sa

revision = "d8f1a52c7e30"
down_revision = "d4e7c21b9a05"
branch_labels = None
depends_on = None

TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "fetch_schedules",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_key", sa.String(length=80), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("amount", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("cadence", sa.String(length=20), nullable=False, server_default="daily"),
        sa.Column("run_at_local", sa.String(length=5), nullable=False, server_default="08:00"),
        sa.Column("timezone", sa.String(length=64), nullable=False, server_default="Africa/Lagos"),
        sa.Column("next_run_at", TZ, nullable=True),
        sa.Column("last_run_at", TZ, nullable=True),
        sa.Column("last_status", sa.String(length=40), nullable=True),
        sa.Column("last_summary", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=100), nullable=False),
        sa.Column("created_at", TZ, nullable=False),
        sa.Column("updated_at", TZ, nullable=False),
        sa.UniqueConstraint("source_key", name="uq_fetch_schedule_source"),
        sa.CheckConstraint("amount >= 1 AND amount <= 20", name="ck_fetch_schedule_amount"),
    )
    op.create_index("ix_fetch_schedules_source_key", "fetch_schedules", ["source_key"])
    op.create_index("ix_fetch_schedules_next_run_at", "fetch_schedules", ["next_run_at"])

    op.create_table(
        "fetch_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_key", sa.String(length=80), nullable=False),
        sa.Column("trigger", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("requested", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fetched", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("staged", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("refreshed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rejected", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "schedule_id",
            sa.Integer(),
            sa.ForeignKey("fetch_schedules.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", TZ, nullable=False),
    )
    op.create_index("ix_fetch_runs_source_time", "fetch_runs", ["source_key", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_fetch_runs_source_time", table_name="fetch_runs")
    op.drop_table("fetch_runs")
    op.drop_index("ix_fetch_schedules_next_run_at", table_name="fetch_schedules")
    op.drop_index("ix_fetch_schedules_source_key", table_name="fetch_schedules")
    op.drop_table("fetch_schedules")
