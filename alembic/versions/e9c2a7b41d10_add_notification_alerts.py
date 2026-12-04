"""Add notification alerts.

Revision ID: e9c2a7b41d10
Revises: d7f1a4c92b30
"""
from alembic import op
import sqlalchemy as sa


revision = "e9c2a7b41d10"
down_revision = "d7f1a4c92b30"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notification_alerts",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("watcher_id", sa.Integer(),
                  sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("publisher_id", sa.Integer(),
                  sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        # One row per pair: pressing the button twice unsubscribes rather than
        # adding a second row. Enforced here, not only in the handler.
        sa.UniqueConstraint("watcher_id", "publisher_id",
                            name="uq_notification_alerts_pair"),
    )
    op.create_index("ix_notification_alerts_watcher_id",
                    "notification_alerts", ["watcher_id"])
    op.create_index("ix_notification_alerts_publisher_id",
                    "notification_alerts", ["publisher_id"])


def downgrade() -> None:
    op.drop_index("ix_notification_alerts_publisher_id", table_name="notification_alerts")
    op.drop_index("ix_notification_alerts_watcher_id", table_name="notification_alerts")
    op.drop_table("notification_alerts")
