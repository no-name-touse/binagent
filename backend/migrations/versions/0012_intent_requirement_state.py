"""Replace context summary table with per-message analysis and per-job requirements."""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_table("generation_job_contexts")
    op.add_column("chat_messages", sa.Column("analysis", sa.JSON(), nullable=True))
    op.add_column("generation_jobs", sa.Column("requirements", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("generation_jobs", "requirements")
    op.drop_column("chat_messages", "analysis")
    op.create_table(
        "generation_job_contexts",
        sa.Column(
            "job_id",
            sa.String(36),
            sa.ForeignKey("generation_jobs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("constraint_updates", sa.JSON(), nullable=False),
        *(
            sa.Column(name, sa.JSON())
            for name in ("history_message_ids", "summary_source_ids", "omitted_message_ids")
        ),
        sa.Column("history_summary", sa.Text()),
        sa.Column("summary_model_id", sa.String(128)),
        sa.Column("final_prompt", sa.Text()),
        sa.Column("prompt_units", sa.Integer()),
        sa.Column("prompt_budget", sa.Integer()),
    )
