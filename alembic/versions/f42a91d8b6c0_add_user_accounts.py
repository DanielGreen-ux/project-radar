"""Add ordinary user accounts and link new public contributions.

Revision ID: f42a91d8b6c0
Revises: d81b7f3c2a94
Create Date: 2026-10-23

Existing submissions, reports, and suggestions remain intact and unclaimed. New
contribution ownership is nullable for backwards-compatible legacy data.

Development databases may already contain some current-model tables or columns
because older app startup used SQLModel.metadata.create_all(). This migration
reuses compatible objects and adds only missing account links/indexes/keys.
"""
from typing import Sequence, Union
import warnings

from alembic import op
import sqlalchemy as sa
import sqlmodel


revision: str = "f42a91d8b6c0"
down_revision: Union[str, None] = "d81b7f3c2a94"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _inspector():
    return sa.inspect(op.get_bind())


def _ensure_columns(table: str, expected: set[str]) -> None:
    inspector = _inspector()
    if not inspector.has_table(table):
        raise RuntimeError(f"Expected table {table!r} is missing during migration {revision}.")
    existing = {column["name"] for column in inspector.get_columns(table)}
    missing = expected - existing
    if missing:
        raise RuntimeError(
            f"Existing table {table!r} is incomplete during migration {revision}; "
            f"missing columns: {', '.join(sorted(missing))}. No rows were removed."
        )


def _ensure_index(table: str, name: str, columns: list[str], *, unique: bool = False) -> None:
    inspector = _inspector()
    existing = {index["name"] for index in inspector.get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns, unique=unique)


def _has_foreign_key(table: str, column: str, referred_table: str) -> bool:
    for foreign_key in _inspector().get_foreign_keys(table):
        if (
            foreign_key.get("constrained_columns") == [column]
            and foreign_key.get("referred_table") == referred_table
        ):
            return True
    return False


def _orphan_count(table: str, column: str) -> int:
    result = op.get_bind().execute(sa.text(
        f'SELECT COUNT(*) FROM "{table}" '
        f'WHERE "{column}" IS NOT NULL '
        f'AND "{column}" NOT IN (SELECT "id" FROM "users")'
    ))
    return int(result.scalar_one())


def _ensure_contribution_link(table: str) -> None:
    inspector = _inspector()
    if not inspector.has_table(table):
        raise RuntimeError(f"Expected table {table!r} is missing during migration {revision}.")
    columns = {column["name"] for column in inspector.get_columns(table)}
    has_user_id = "user_id" in columns
    has_foreign_key = has_user_id and _has_foreign_key(table, "user_id", "users")
    indexes = {index["name"] for index in inspector.get_indexes(table)}
    index_name = f"ix_{table}_user_id"
    has_index = index_name in indexes
    add_foreign_key = not has_foreign_key

    if has_user_id and add_foreign_key:
        orphans = _orphan_count(table, "user_id")
        if orphans:
            # Some pre-account installations used this nullable field without
            # an accounts table. Preserve those legacy IDs and finish the
            # migration; new contribution writes still use valid account IDs.
            warnings.warn(
                f"Skipping the user foreign key on {table}.user_id because "
                f"{orphans} existing row(s) do not match users.id. Existing values "
                "were preserved; inspect them before adding the constraint later.",
                RuntimeWarning,
                stacklevel=2,
            )
            add_foreign_key = False

    if not has_user_id or add_foreign_key or not has_index:
        with op.batch_alter_table(table) as batch_op:
            if not has_user_id:
                batch_op.add_column(sa.Column("user_id", sa.Integer(), nullable=True))
            if add_foreign_key:
                batch_op.create_foreign_key(
                    f"fk_{table}_user_id_users",
                    "users",
                    ["user_id"],
                    ["id"],
                    ondelete="SET NULL",
                )
            if not has_index:
                batch_op.create_index(index_name, ["user_id"], unique=False)


def _ensure_users_table() -> None:
    if not _inspector().has_table("users"):
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("email", sqlmodel.sql.sqltypes.AutoString(length=254), nullable=False),
            sa.Column("password_hash", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("display_name", sqlmodel.sql.sqltypes.AutoString(length=40), nullable=True),
            sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
            sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("session_version", sa.Integer(), server_default="0", nullable=False),
            sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
    _ensure_columns("users", {
        "id", "email", "password_hash", "display_name", "is_active",
        "email_verified_at", "session_version", "last_login_at", "created_at", "updated_at",
    })
    _ensure_index("users", "ix_users_email", ["email"], unique=True)
    _ensure_index("users", "ix_users_is_active", ["is_active"])
    _ensure_index("users", "ix_users_created_at", ["created_at"])


def _ensure_tokens_table() -> None:
    if not _inspector().has_table("account_tokens"):
        op.create_table(
            "account_tokens",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("purpose", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
            sa.Column("token_hash", sqlmodel.sql.sqltypes.AutoString(length=64), nullable=False),
            sa.Column("pending_email", sqlmodel.sql.sqltypes.AutoString(length=254), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    _ensure_columns("account_tokens", {
        "id", "user_id", "purpose", "token_hash", "pending_email",
        "created_at", "expires_at", "consumed_at",
    })
    if not _has_foreign_key("account_tokens", "user_id", "users"):
        if _orphan_count("account_tokens", "user_id"):
            warnings.warn(
                "Skipping the account_tokens.user_id foreign key because existing "
                "token rows do not match users.id. Those rows were preserved; inspect "
                "them before adding the constraint later.",
                RuntimeWarning,
                stacklevel=2,
            )
        else:
            with op.batch_alter_table("account_tokens") as batch_op:
                batch_op.create_foreign_key(
                    "fk_account_tokens_user_id_users",
                    "users",
                    ["user_id"],
                    ["id"],
                    ondelete="CASCADE",
                )
    _ensure_index("account_tokens", "ix_account_tokens_user_id", ["user_id"])
    _ensure_index("account_tokens", "ix_account_tokens_purpose", ["purpose"])
    _ensure_index("account_tokens", "ix_account_tokens_token_hash", ["token_hash"], unique=True)
    _ensure_index("account_tokens", "ix_account_tokens_expires_at", ["expires_at"])


def upgrade() -> None:
    _ensure_users_table()
    _ensure_tokens_table()
    _ensure_contribution_link("submissions")
    _ensure_contribution_link("community_reports")
    _ensure_contribution_link("tool_suggestions")


def downgrade() -> None:
    with op.batch_alter_table("tool_suggestions") as batch_op:
        batch_op.drop_index("ix_tool_suggestions_user_id")
        batch_op.drop_constraint("fk_tool_suggestions_user_id_users", type_="foreignkey")
        batch_op.drop_column("user_id")

    with op.batch_alter_table("community_reports") as batch_op:
        batch_op.drop_constraint("fk_community_reports_user_id_users", type_="foreignkey")

    with op.batch_alter_table("submissions") as batch_op:
        batch_op.drop_index("ix_submissions_user_id")
        batch_op.drop_constraint("fk_submissions_user_id_users", type_="foreignkey")
        batch_op.drop_column("user_id")

    op.drop_index("ix_account_tokens_expires_at", table_name="account_tokens")
    op.drop_index("ix_account_tokens_token_hash", table_name="account_tokens")
    op.drop_index("ix_account_tokens_purpose", table_name="account_tokens")
    op.drop_index("ix_account_tokens_user_id", table_name="account_tokens")
    op.drop_table("account_tokens")

    op.drop_index("ix_users_created_at", table_name="users")
    op.drop_index("ix_users_is_active", table_name="users")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")
