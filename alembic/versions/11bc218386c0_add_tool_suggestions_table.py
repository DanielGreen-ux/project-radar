"""add tool_suggestions table

Revision ID: 11bc218386c0
Revises: aa2f0850a833
Create Date: 2026-10-18

Originally written as a raw SQLite CREATE TABLE (AUTOINCREMENT, DATETIME).
That cannot run on PostgreSQL, which is the target database, so the
statements are now expressed with SQLAlchemy constructs that compile per
dialect. No database has ever recorded this revision, so the change is safe.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = '11bc218386c0'
down_revision: Union[str, None] = 'aa2f0850a833'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tool_suggestions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tool_name", sqlmodel.sql.sqltypes.AutoString(length=100), nullable=True),
        sa.Column("category", sqlmodel.sql.sqltypes.AutoString(length=40), nullable=False),
        sa.Column("description", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("reason", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("reference_url", sqlmodel.sql.sqltypes.AutoString(length=500), nullable=True),
        sa.Column("email", sqlmodel.sql.sqltypes.AutoString(length=200), nullable=True),
        sa.Column("status", sqlmodel.sql.sqltypes.AutoString(length=40), nullable=False),
        sa.Column("ip_hash", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("user_agent", sqlmodel.sql.sqltypes.AutoString(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tool_suggestions_status", "tool_suggestions", ["status"], unique=False)
    op.create_index("ix_tool_suggestions_created_at", "tool_suggestions", ["created_at"], unique=False)
    op.create_index("ix_tool_suggestions_ip_hash", "tool_suggestions", ["ip_hash"], unique=False)


def downgrade() -> None:
    op.drop_table("tool_suggestions")
