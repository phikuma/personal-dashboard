"""Knowledge layer and library runs."""

import sqlalchemy as sa

from alembic import op
from app.core.types import UTCDateTime

revision = "e6a10b3c942f"
down_revision = "c71d92e4af08"
branch_labels = None
depends_on = None


def entity_columns():
    return [
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    ]


def link(name, target):
    return sa.Column(name, sa.String(), sa.ForeignKey(target, ondelete="CASCADE"), primary_key=True)


def run_table():
    table = sa.Table("agent_runs", sa.MetaData(), autoload_with=op.get_bind())
    for check in list(table.constraints):
        if isinstance(check, sa.CheckConstraint) and str(check.sqltext).startswith("kind IN"):
            table.constraints.remove(check)
    return table


def upgrade():
    op.add_column(
        "lists",
        sa.Column(
            "knowledge_scope",
            sa.String(),
            sa.CheckConstraint("knowledge_scope IN ('work','personal','excluded')"),
            nullable=False,
            server_default="work",
        ),
    )
    op.execute("UPDATE lists SET knowledge_scope = 'personal' WHERE is_inbox = 1")
    op.add_column("tasks", sa.Column("knowledge_at", UTCDateTime()))
    for kind in ("personal", "work"):
        op.add_column("settings", sa.Column(f"report_template_{kind}", sa.Text()))
    with op.batch_alter_table("agent_runs", copy_from=run_table(), recreate="always") as batch:
        batch.alter_column("task_id", existing_type=sa.String(), nullable=True)
        batch.add_column(sa.Column("progress", sa.JSON()))
        batch.create_check_constraint(
            "ck_agent_runs_kind",
            "kind IN ('triage','execute','followup','scheduled','knowledge','report')",
        )
        batch.create_index(
            "uq_agent_runs_active_knowledge",
            ["kind"],
            unique=True,
            sqlite_where=sa.text(
                "kind = 'knowledge' AND status IN ('queued','running','waiting_auth')"
            ),
        )
        batch.create_index(
            "uq_agent_runs_active_report",
            ["message", "occurrence"],
            unique=True,
            sqlite_where=sa.text(
                "kind = 'report' AND status IN ('queued','running','waiting_auth')"
            ),
        )
    op.create_table(
        "entities",
        *entity_columns(),
        sa.Column("name", sa.String(), unique=True, nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("aliases", sa.JSON(), nullable=False),
        sa.CheckConstraint("kind IN ('project','system','org','person','topic')"),
    )
    op.create_table(
        "topics",
        *entity_columns(),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("status", sa.String()),
        sa.Column("open_items", sa.JSON(), nullable=False),
        sa.Column("archived_at", UTCDateTime()),
        sa.Column("summarized_at", UTCDateTime()),
        sa.Column("membership_changed_at", UTCDateTime()),
    )
    op.create_table(
        "task_entities",
        link("task_id", "tasks.id"),
        link("entity_id", "entities.id"),
        sa.Column("source", sa.String(), nullable=False),
        sa.CheckConstraint("source IN ('llm','manual')"),
    )
    op.create_table(
        "topic_entities", link("topic_id", "topics.id"), link("entity_id", "entities.id")
    )
    op.create_table(
        "task_topics",
        link("task_id", "tasks.id"),
        link("topic_id", "topics.id"),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("rejected", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("verified_at", UTCDateTime()),
        sa.CheckConstraint("source IN ('llm','manual')"),
    )
    op.create_table(
        "reports",
        *entity_columns(),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("start", sa.Date(), nullable=False),
        sa.Column("markdown", sa.Text(), nullable=False),
        sa.Column(
            "run_id", sa.String(), sa.ForeignKey("agent_runs.id", ondelete="SET NULL"), unique=True
        ),
        sa.CheckConstraint("kind IN ('personal','work')"),
        sa.CheckConstraint("strftime('%w', start) = '1'"),
    )
    op.create_index("ix_reports_start", "reports", ["start"])


def downgrade():
    for table in (
        "reports",
        "task_topics",
        "topic_entities",
        "task_entities",
        "topics",
        "entities",
    ):
        op.drop_table(table)
    op.execute("DELETE FROM agent_runs WHERE task_id IS NULL")
    with op.batch_alter_table("agent_runs", copy_from=run_table(), recreate="always") as batch:
        batch.drop_index("uq_agent_runs_active_report")
        batch.drop_index("uq_agent_runs_active_knowledge")
        batch.drop_column("progress")
        batch.alter_column("task_id", existing_type=sa.String(), nullable=False)
        batch.create_check_constraint(
            "ck_agent_runs_kind", "kind IN ('triage','execute','followup','scheduled')"
        )
    for kind in ("personal", "work"):
        op.drop_column("settings", f"report_template_{kind}")
    op.drop_column("tasks", "knowledge_at")
    op.drop_column("lists", "knowledge_scope")
