"""Store the selected generation mode on each job."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "generation_jobs",
        sa.Column("generation_mode", sa.String(6), nullable=False, server_default="normal"),
    )


def downgrade():
    op.drop_column("generation_jobs", "generation_mode")
