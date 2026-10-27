"""add internal review fields to tool suggestions

Revision ID: c3e4a91f7b62
Revises: 53894cfbcb1e
Create Date: 2026-10-27
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3e4a91f7b62"
down_revision: Union[str, None] = "53894cfbcb1e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "tool_suggestions",
        sa.Column("admin_note", sa.Text(), nullable=True),
    )
    op.add_column(
        "tool_suggestions",
        sa.Column("handled_by", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "tool_suggestions",
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    raise RuntimeError(
        "Refusing to drop internal tool-suggestion review notes and metadata. "
        "Back up and explicitly preserve these records before any rollback."
    )
