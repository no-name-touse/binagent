"""Persist output resolution and reference order without rewriting images."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "generation_jobs",
        sa.Column("resolution", sa.String(2), nullable=False, server_default="4K"),
    )
    op.add_column(
        "chat_attachments", sa.Column("position", sa.Integer(), nullable=False, server_default="0")
    )


def downgrade():
    op.drop_column("chat_attachments", "position")
    op.drop_column("generation_jobs", "resolution")
