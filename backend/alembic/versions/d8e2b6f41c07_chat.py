"""Chat on the web page: conversations, and `chat` runs that belong to one (§9.12)."""

import sqlalchemy as sa

from alembic import op
from app.core.types import UTCDateTime

revision = "d8e2b6f41c07"
down_revision = "c3d8f0a6e5b1"
branch_labels = None
depends_on = None

KINDS = [
    "refine",
    "triage",
    "execute",
    "followup",
    "scheduled",
    "deliver",
    "knowledge",
    "report",
]
ACTIVE = "status IN ('queued', 'running', 'waiting_auth')"


def run_table():
    table = sa.Table("agent_runs", sa.MetaData(), autoload_with=op.get_bind())
    for check in list(table.constraints):
        if isinstance(check, sa.CheckConstraint) and str(check.sqltext).startswith("kind IN"):
            table.constraints.remove(check)
    return table


def kinds(values):
    return "kind IN (" + ",".join(f"'{k}'" for k in values) + ")"


def upgrade():
    op.create_table(
        "conversations",
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("task_id", sa.String(), nullable=True),
        sa.Column("thread_id", sa.String(), nullable=True),
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    # agent_runs has no children, so rebuilding it is safe.
    with op.batch_alter_table("agent_runs", copy_from=run_table(), recreate="always") as batch:
        batch.add_column(sa.Column("conversation_id", sa.String(), nullable=True))
        batch.create_foreign_key(
            "fk_agent_runs_conversation_id",
            "conversations",
            ["conversation_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_check_constraint("ck_agent_runs_kind", kinds([*KINDS, "chat"]))
        batch.create_index("ix_agent_runs_conversation_id", ["conversation_id"])
    op.create_index(
        "uq_agent_runs_active_conversation",
        "agent_runs",
        ["conversation_id"],
        unique=True,
        sqlite_where=sa.text(ACTIVE),
    )


def downgrade():
    op.execute("DELETE FROM agent_runs WHERE kind = 'chat'")
    op.drop_index("uq_agent_runs_active_conversation", table_name="agent_runs")
    table = run_table()
    for fk in list(table.foreign_key_constraints):
        if fk.column_keys == ["conversation_id"]:
            table.constraints.remove(fk)
    for index in list(table.indexes):
        if index.name == "ix_agent_runs_conversation_id":
            table.indexes.remove(index)
    with op.batch_alter_table("agent_runs", copy_from=table, recreate="always") as batch:
        batch.drop_column("conversation_id")
        batch.create_check_constraint("ck_agent_runs_kind", kinds(KINDS))
    op.drop_table("conversations")
