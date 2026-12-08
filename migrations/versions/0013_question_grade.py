"""question notes grading: interview_question.grade / graded_at / graded_answer

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-08
"""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE interview_question ADD COLUMN grade jsonb")
    op.execute("ALTER TABLE interview_question ADD COLUMN graded_at timestamptz")
    op.execute("ALTER TABLE interview_question ADD COLUMN graded_answer text NOT NULL DEFAULT ''")


def downgrade() -> None:
    op.execute("ALTER TABLE interview_question DROP COLUMN graded_answer")
    op.execute("ALTER TABLE interview_question DROP COLUMN graded_at")
    op.execute("ALTER TABLE interview_question DROP COLUMN grade")
