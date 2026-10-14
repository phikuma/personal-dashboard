"""Passport badge (§8.10): profile and status in settings, applied offline ops."""

import sqlalchemy as sa

from alembic import op
from app.core.types import UTCDateTime

revision = "b9d1e4c7a3f2"
down_revision = "a7c4e9d2b815"
branch_labels = None
depends_on = None

PROFILE = ("badge_name", "badge_title", "badge_org", "badge_url")


def upgrade():
    # Plain ADD COLUMN: no table rebuild, so the unnamed CHECK (id = 1) stays untouched.
    for name in PROFILE:
        op.add_column("settings", sa.Column(name, sa.String(), nullable=True))
    op.add_column(
        "settings",
        sa.Column("badge_status", sa.String(), nullable=False, server_default="available"),
    )
    op.create_table(
        "badge_ops",
        sa.Column("op_id", sa.String(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("op_id"),
    )


def downgrade():
    op.drop_table("badge_ops")
    # Dropping columns rebuilds the table; carry the unnamed singleton CHECK across explicitly.
    with op.batch_alter_table("settings", table_args=(sa.CheckConstraint("id = 1"),)) as batch:
        for name in (*PROFILE, "badge_status"):
            batch.drop_column(name)
