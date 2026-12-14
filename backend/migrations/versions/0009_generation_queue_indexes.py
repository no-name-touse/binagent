"""Index the active generation queue."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    queued = sa.text("status = 'queued'")
    op.create_index(
        "ix_generation_jobs_queued_order",
        "generation_jobs",
        ["created_at", "id"],
        postgresql_where=queued,
        sqlite_where=queued,
    )
    processing = sa.text("status = 'processing'")
    op.create_index(
        "ix_generation_jobs_processing",
        "generation_jobs",
        ["status"],
        postgresql_where=processing,
        sqlite_where=processing,
    )


def downgrade():
    op.drop_index("ix_generation_jobs_processing", table_name="generation_jobs")
    op.drop_index("ix_generation_jobs_queued_order", table_name="generation_jobs")
