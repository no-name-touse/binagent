"""Store conversation pins and custom title preference."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    for name in ("pinned", "title_customized"):
        op.add_column(
            "conversations",
            sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.false()),
        )


def downgrade():
    op.drop_column("conversations", "title_customized")
    op.drop_column("conversations", "pinned")
