"""Pin image inputs and persist the edit context used by each job."""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "generation_job_inputs",
        sa.Column(
            "job_id",
            sa.String(36),
            sa.ForeignKey("generation_jobs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column(
            "attachment_id",
            sa.String(36),
            sa.ForeignKey("chat_attachments.id", deferrable=True, initially="DEFERRED"),
            nullable=False,
        ),
        sa.Column("role", sa.String(16), nullable=False),
        sa.CheckConstraint("position >= 0 AND position < 4"),
        sa.CheckConstraint("role IN ('base', 'reference') AND (role <> 'base' OR position = 0)"),
        sa.UniqueConstraint("job_id", "attachment_id"),
    )
    op.create_index(
        "ix_generation_job_inputs_attachment_id", "generation_job_inputs", ["attachment_id"]
    )
    op.create_index("ix_generation_jobs_output_message", "generation_jobs", ["output_message_id"])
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


def downgrade():
    op.drop_table("generation_job_contexts")
    op.drop_index("ix_generation_jobs_output_message", table_name="generation_jobs")
    op.drop_table("generation_job_inputs")
