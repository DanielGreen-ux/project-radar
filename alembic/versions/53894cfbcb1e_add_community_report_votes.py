"""add private community report usefulness votes

Revision ID: 53894cfbcb1e
Revises: b5e21c9a4d73
Create Date: 2026-10-26

Vote rows contain only user_id, report_id, and created_at. Suppression state is
stored separately and its reasoned history remains in the shared audit stream.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "53894cfbcb1e"
down_revision: Union[str, None] = "b5e21c9a4d73"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


VOTES_TABLE = "community_report_votes"
SUPPRESSIONS_TABLE = "community_report_vote_suppressions"


def _create_or_validate_table(
    table_name: str,
    *,
    columns: tuple[sa.Column, ...],
    foreign_keys: tuple[sa.ForeignKeyConstraint, ...],
    primary_key: sa.PrimaryKeyConstraint,
    expected_columns: set[str],
    expected_primary_key: list[str],
    expected_foreign_keys: set[tuple[str, str, str]],
) -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(table_name):
        op.create_table(
            table_name,
            *columns,
            *foreign_keys,
            primary_key,
        )

    inspector = sa.inspect(op.get_bind())
    actual_columns = {column["name"] for column in inspector.get_columns(table_name)}
    missing = expected_columns - actual_columns
    unexpected = actual_columns - expected_columns
    if missing or unexpected:
        details = []
        if missing:
            details.append(f"missing columns: {', '.join(sorted(missing))}")
        if unexpected:
            details.append(f"unexpected columns: {', '.join(sorted(unexpected))}")
        raise RuntimeError(
            f"Existing {table_name} table does not match the privacy schema ({'; '.join(details)}). "
            "No rows were removed. Back up and inspect the database."
        )

    actual_primary_key = inspector.get_pk_constraint(table_name).get(
        "constrained_columns", []
    )
    if actual_primary_key != expected_primary_key:
        raise RuntimeError(
            f"Existing {table_name} table has an unexpected primary key. "
            "No rows were changed; back up and inspect the database."
        )

    actual_foreign_keys = {
        (
            tuple(fk.get("constrained_columns", []))[0],
            fk.get("referred_table", ""),
            (fk.get("options") or {}).get("ondelete", "").upper(),
        )
        for fk in inspector.get_foreign_keys(table_name)
        if len(fk.get("constrained_columns", [])) == 1
    }
    if not expected_foreign_keys.issubset(actual_foreign_keys):
        raise RuntimeError(
            f"Existing {table_name} table is missing a required foreign key. "
            "No rows were changed; back up and inspect the database."
        )


def upgrade() -> None:
    _create_or_validate_table(
        VOTES_TABLE,
        columns=(
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("report_id", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        ),
        foreign_keys=(
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(
                ["report_id"], ["community_reports.id"], ondelete="CASCADE"
            ),
        ),
        primary_key=sa.PrimaryKeyConstraint("user_id", "report_id"),
        expected_columns={"user_id", "report_id", "created_at"},
        expected_primary_key=["user_id", "report_id"],
        expected_foreign_keys={
            ("user_id", "users", "CASCADE"),
            ("report_id", "community_reports", "CASCADE"),
        },
    )

    _create_or_validate_table(
        SUPPRESSIONS_TABLE,
        columns=(
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("suppressed_at", sa.DateTime(timezone=True), nullable=False),
        ),
        foreign_keys=(
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        ),
        primary_key=sa.PrimaryKeyConstraint("user_id"),
        expected_columns={"user_id", "suppressed_at"},
        expected_primary_key=["user_id"],
        expected_foreign_keys={("user_id", "users", "CASCADE")},

    )

    inspector = sa.inspect(op.get_bind())
    indexes = {index["name"] for index in inspector.get_indexes(VOTES_TABLE)}
    if "ix_community_report_votes_report_id" not in indexes:
        op.create_index(
            "ix_community_report_votes_report_id",
            VOTES_TABLE,
            ["report_id"],
            unique=False,
        )


def downgrade() -> None:
    raise RuntimeError(
        "Refusing to drop community report votes or suppression history. "
        "Back up and explicitly preserve/export these records before rollback."
    )
