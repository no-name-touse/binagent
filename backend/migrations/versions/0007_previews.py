"""Store small history previews without touching original image bytes."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("chat_attachments", sa.Column("preview_data", sa.LargeBinary(), nullable=True))


def downgrade():
    op.drop_column("chat_attachments", "preview_data")
