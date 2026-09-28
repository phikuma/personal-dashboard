"""Add agent dispatch messages and scheduled occurrences."""

import sqlalchemy as sa

from alembic import op

revision = "8a742b6f913c"
down_revision = "1f3411aa1eb2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("message", sa.Text(), nullable=True))
    op.add_column("agent_runs", sa.Column("occurrence", sa.String(), nullable=True))
    op.create_index(
        "uq_agent_runs_task_occurrence",
        "agent_runs",
        ["task_id", "occurrence"],
        unique=True,
        sqlite_where=sa.text("occurrence IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_agent_runs_task_occurrence", table_name="agent_runs")
    op.drop_column("agent_runs", "occurrence")
    op.drop_column("agent_runs", "message")
