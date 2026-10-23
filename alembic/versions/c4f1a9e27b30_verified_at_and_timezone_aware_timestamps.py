"""verified_at and timezone-aware timestamps

Revision ID: c4f1a9e27b30
Revises: 11bc218386c0
Create Date: 2026-10-23 22:20:00.000000

Two changes that belong together because both are about a timestamp meaning
what it says:

1. `opportunities.verified_at` — when an administrator last set the
   verification verdict. It existed only as an idempotent ALTER TABLE in
   app/database.py, a stopgap written when create_all() could not add it.

2. Every timestamp column moves from TIMESTAMP to TIMESTAMP WITH TIME ZONE.
   The application has always written UTC, but naive columns silently drop
   the offset, so values come back without a timezone and any code that
   forgets to re-attach one is subtly wrong. PostgreSQL only: SQLite has no
   such type and stores the ISO string either way.

Existing rows were written by application code that always used UTC, so the
conversion reads naive values as UTC rather than as server-local time.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'c4f1a9e27b30'
down_revision: Union[str, None] = '11bc218386c0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Every timestamp column in the schema, after the models were updated to
# DateTime(timezone=True). Keep this in step with app/models/types.py.
TIMESTAMP_COLUMNS = {
    "admin_users": ["last_login_at", "created_at", "updated_at"],
    "analysis_runs": ["created_at"],
    "categories": ["created_at", "updated_at"],
    "community_reports": ["created_at", "updated_at"],
    "opportunities": [
        "date_discovered",
        "last_checked_at",
        "created_at",
        "updated_at",
    ],
    "risk_indicators": ["created_at"],
    "sources": ["last_checked_at", "created_at"],
    "tool_suggestions": ["created_at"],
}


def upgrade() -> None:
    bind = op.get_bind()

    # 1. verified_at, if an earlier dev database does not already have it from
    #    the create_all-era stopgap.
    existing = {c["name"] for c in sa.inspect(bind).get_columns("opportunities")}
    if "verified_at" not in existing:
        with op.batch_alter_table("opportunities") as batch_op:
            batch_op.add_column(
                sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True)
            )

    # 2. Timezone-aware timestamps. SQLite ignores the flag, so only PostgreSQL
    #    needs the rebuild; skipping it there keeps batch mode from copying
    #    every table for no benefit.
    if bind.dialect.name != "postgresql":
        return

    for table, columns in TIMESTAMP_COLUMNS.items():
        for column in columns:
            op.alter_column(
                table,
                column,
                type_=sa.DateTime(timezone=True),
                existing_type=sa.DateTime(),
                existing_nullable=True,
                postgresql_using=f"{column} AT TIME ZONE 'UTC'",
            )


def downgrade() -> None:
    bind = op.get_bind()

    if bind.dialect.name == "postgresql":
        for table, columns in TIMESTAMP_COLUMNS.items():
            for column in columns:
                op.alter_column(
                    table,
                    column,
                    type_=sa.DateTime(),
                    existing_type=sa.DateTime(timezone=True),
                    existing_nullable=True,
                    postgresql_using=f"{column} AT TIME ZONE 'UTC'",
                )

    with op.batch_alter_table("opportunities") as batch_op:
        batch_op.drop_column("verified_at")
