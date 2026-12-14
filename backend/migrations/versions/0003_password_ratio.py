"""Add password registration and requested image aspect ratios."""

from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("password_hash", sa.String(255), nullable=True))
    op.add_column(
        "generation_jobs",
        sa.Column(
            "aspect_ratio",
            sa.String(8),
            sa.CheckConstraint(
                "aspect_ratio IN ('1:1','16:9','9:16','4:3','3:4')", name="ck_job_aspect_ratio"
            ),
            nullable=False,
            server_default="1:1",
        ),
    )


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.drop_constraint("ck_job_aspect_ratio", "generation_jobs", type_="check")
    op.drop_column("generation_jobs", "aspect_ratio")
    op.drop_column("users", "password_hash")
