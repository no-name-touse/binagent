"""Track verified watermark provenance without changing historical image bytes."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    # Additive columns/indexes avoid rebuilding historical SQLite image tables
    # or reflecting an older column CHECK into a different constraint shape.
    op.add_column("generation_jobs", sa.Column("watermark_id", sa.String(20), nullable=True))
    op.create_index("uq_generation_watermark_id", "generation_jobs", ["watermark_id"], unique=True)
    op.add_column("chat_attachments", sa.Column("watermark_id", sa.String(20), nullable=True))
    op.add_column(
        "chat_attachments",
        sa.Column("watermark_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("chat_attachments", sa.Column("output_sha256", sa.String(64), nullable=True))
    op.create_index("uq_attachment_watermark_id", "chat_attachments", ["watermark_id"], unique=True)


def downgrade():
    op.drop_index("uq_attachment_watermark_id", table_name="chat_attachments")
    op.drop_column("chat_attachments", "output_sha256")
    op.drop_column("chat_attachments", "watermark_verified")
    op.drop_column("chat_attachments", "watermark_id")
    op.drop_index("uq_generation_watermark_id", table_name="generation_jobs")
    op.drop_column("generation_jobs", "watermark_id")
