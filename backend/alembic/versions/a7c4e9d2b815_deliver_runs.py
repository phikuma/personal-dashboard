"""Deliveries handed back from the Codex client are recorded as `deliver` runs."""

import sqlalchemy as sa

from alembic import op

revision = "a7c4e9d2b815"
down_revision = "f3b8d21c7a90"
branch_labels = None
depends_on = None


def run_table():
    table = sa.Table("agent_runs", sa.MetaData(), autoload_with=op.get_bind())
    for check in list(table.constraints):
        if isinstance(check, sa.CheckConstraint) and str(check.sqltext).startswith("kind IN"):
            table.constraints.remove(check)
    return table


def set_kinds(kinds):
    with op.batch_alter_table("agent_runs", copy_from=run_table(), recreate="always") as batch:
        batch.create_check_constraint(
            "ck_agent_runs_kind", "kind IN (" + ",".join(f"'{k}'" for k in kinds) + ")"
        )


KINDS = ["refine", "triage", "execute", "followup", "scheduled", "knowledge", "report"]


def upgrade():
    set_kinds([*KINDS, "deliver"])


def downgrade():
    op.execute("DELETE FROM agent_runs WHERE kind = 'deliver'")
    set_kinds(KINDS)
