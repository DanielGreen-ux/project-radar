"""add tool_suggestions table

Revision ID: 11bc218386c0
Revises: aa2f0850a833
Create Date: 2026-10-18

Idempotent: safe to run even if the table was created by a prior
partial run. Uses CREATE TABLE IF NOT EXISTS.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '11bc218386c0'
down_revision: Union[str, None] = 'aa2f0850a833'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS tool_suggestions (
            id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
            tool_name VARCHAR(100),
            category VARCHAR(40) NOT NULL,
            description VARCHAR NOT NULL,
            reason VARCHAR,
            reference_url VARCHAR(500),
            email VARCHAR(200),
            status VARCHAR(40) NOT NULL,
            ip_hash VARCHAR,
            user_agent VARCHAR(500),
            created_at DATETIME NOT NULL
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_tool_suggestions_status ON tool_suggestions (status)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_tool_suggestions_created_at ON tool_suggestions (created_at)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_tool_suggestions_ip_hash ON tool_suggestions (ip_hash)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS tool_suggestions")