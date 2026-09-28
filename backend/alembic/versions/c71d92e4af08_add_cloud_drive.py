"""add cloud drive

Revision ID: c71d92e4af08
Revises: b23c5a8fece6
"""

import sqlalchemy as sa

from alembic import op
from app.core.types import UTCDateTime

revision = "c71d92e4af08"
down_revision = "b23c5a8fece6"
branch_labels = None
depends_on = None


def entity_columns():
    return (
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )


def upgrade():
    op.create_table(
        "files",
        sa.Column("path", sa.String(), nullable=False),
        sa.Column("is_dir", sa.Boolean(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=True),
        sa.Column("mime", sa.String(), nullable=True),
        sa.Column("mtime", UTCDateTime(), nullable=False),
        sa.Column("inode", sa.Integer(), nullable=False),
        sa.Column("deleted_at", UTCDateTime(), nullable=True),
        sa.Column("trash_key", sa.String(), nullable=True),
        *entity_columns(),
    )
    with op.batch_alter_table("files") as batch:
        batch.create_index(
            "uq_files_live_path", ["path"], unique=True, sqlite_where=sa.text("deleted_at IS NULL")
        )
        for column in ("inode", "deleted_at", "trash_key"):
            batch.create_index(f"ix_files_{column}", [column])
    op.create_table(
        "task_attachments",
        sa.Column("task_id", sa.String(), nullable=False),
        sa.Column("file_id", sa.String(), nullable=False),
        *entity_columns(),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["file_id"], ["files.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("task_id", "file_id"),
    )
    with op.batch_alter_table("task_attachments") as batch:
        for column in ("task_id", "file_id"):
            batch.create_index(f"ix_task_attachments_{column}", [column])
    op.create_table(
        "upload_sessions",
        sa.Column("dir", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("chunk_size", sa.Integer(), nullable=False),
        sa.Column("received", sa.JSON(), nullable=False),
        sa.Column("expires_at", UTCDateTime(), nullable=False),
        *entity_columns(),
    )


def downgrade():
    op.drop_table("upload_sessions")
    op.drop_table("task_attachments")
    op.drop_table("files")
