"""add public profile fields to users

handle, bio, external_links. All nullable: every existing account keeps working
and simply has no linkable profile until a handle is set.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a7b8c9d0e1f2"
down_revision: Union[str, None] = "f1a2b3c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("handle", sa.String(length=40), nullable=True))
    op.add_column("users", sa.Column("bio", sa.String(length=500), nullable=True))
    op.add_column(
        "users", sa.Column("external_links", sa.String(length=600), nullable=True)
    )
    # Unique, but only across the handles that exist: a partial index lets
    # every existing NULL stay NULL without tripping a uniqueness violation.
    op.create_index(
        "uq_users_handle", "users", ["handle"], unique=True,
        postgresql_where=sa.text("handle IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_users_handle", table_name="users")
    op.drop_column("users", "external_links")
    op.drop_column("users", "bio")
    op.drop_column("users", "handle")
