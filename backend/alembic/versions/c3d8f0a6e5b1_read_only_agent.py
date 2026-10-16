"""The agent only refines tasks and keeps the knowledge layer: no hand-over, no scheduled runs.

Columns go with native DROP COLUMN: rebuilding `tasks` in batch mode would cascade deletes into
its children, since foreign keys are on. `tasks.assignee` sits in a CHECK constraint, which
DROP COLUMN refuses, so it stays and is always 'me'.
"""

import sqlalchemy as sa

from alembic import op

revision = "c3d8f0a6e5b1"
down_revision = "b9d1e4c7a3f2"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "UPDATE agent_runs SET status = 'cancelled', finished_at = CURRENT_TIMESTAMP "
        "WHERE kind IN ('execute', 'followup', 'scheduled') "
        "AND status IN ('queued', 'running', 'waiting_auth')"
    )
    op.execute("UPDATE tasks SET assignee = 'me' WHERE assignee <> 'me'")
    # Refine results stop carrying hand-over advice; ICS feeds lose the assignee filter.
    op.execute(
        "UPDATE agent_runs SET result = json_remove(result, '$.handoff') "
        "WHERE kind = 'refine' AND json_type(result, '$.handoff') IS NOT NULL"
    )
    op.execute(
        "UPDATE ics_feeds SET filters = json_remove(filters, '$.assignee') "
        "WHERE json_type(filters, '$.assignee') IS NOT NULL"
    )
    for table, column in (
        ("tasks", "agent_state"),
        ("tasks", "codex_thread_id"),
        ("agent_runs", "commit_before"),
        ("agent_runs", "commit_after"),
    ):
        op.execute(f"ALTER TABLE {table} DROP COLUMN {column}")


def downgrade():
    for table, column in (
        ("tasks", "agent_state"),
        ("tasks", "codex_thread_id"),
        ("agent_runs", "commit_before"),
        ("agent_runs", "commit_after"),
    ):
        op.add_column(table, sa.Column(column, sa.String(), nullable=True))
