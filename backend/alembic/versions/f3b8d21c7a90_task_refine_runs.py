"""Task-level agent refines tasks instead of triaging them for execution."""

import sqlalchemy as sa

from alembic import op

revision = "f3b8d21c7a90"
down_revision = "e6a10b3c942f"
branch_labels = None
depends_on = None


def run_table():
    table = sa.Table("agent_runs", sa.MetaData(), autoload_with=op.get_bind())
    for check in list(table.constraints):
        if isinstance(check, sa.CheckConstraint) and str(check.sqltext).startswith("kind IN"):
            table.constraints.remove(check)
    return table


def upgrade():
    with op.batch_alter_table("agent_runs", copy_from=run_table(), recreate="always") as batch:
        batch.create_check_constraint(
            "ck_agent_runs_kind",
            "kind IN ('refine','triage','execute','followup','scheduled','knowledge','report')",
        )
    op.execute(
        "UPDATE agent_runs SET status = 'cancelled', finished_at = CURRENT_TIMESTAMP "
        "WHERE kind = 'triage' AND status IN ('queued', 'running', 'waiting_auth')"
    )
    # Tasks that were only analysed go back to the user; executed or scheduled ones keep the agent.
    op.execute(
        "UPDATE tasks SET assignee = 'me' "
        "WHERE assignee = 'agent' AND repeat_rule IS NULL "
        "AND (agent_state IS NULL OR agent_state IN ('triaging', 'awaiting_decision')) "
        "AND NOT EXISTS "
        "(SELECT 1 FROM agent_runs r WHERE r.task_id = tasks.id AND r.kind <> 'triage')"
    )
    op.execute(
        "UPDATE tasks SET agent_state = NULL WHERE agent_state IN ('triaging', 'awaiting_decision')"
    )


def downgrade():
    op.execute("DELETE FROM agent_runs WHERE kind = 'refine'")
    with op.batch_alter_table("agent_runs", copy_from=run_table(), recreate="always") as batch:
        batch.create_check_constraint(
            "ck_agent_runs_kind",
            "kind IN ('triage','execute','followup','scheduled','knowledge','report')",
        )
