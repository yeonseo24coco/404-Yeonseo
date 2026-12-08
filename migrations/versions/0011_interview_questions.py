"""interview question notes: frequently asked questions with my own written answers

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-08
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE interview_question (
            id serial PRIMARY KEY,
            category varchar(16) NOT NULL DEFAULT 'tech',
            topic varchar(40) NOT NULL DEFAULT '',
            question text NOT NULL,
            note text NOT NULL DEFAULT '',
            answer text NOT NULL DEFAULT '',
            status varchar(16) NOT NULL DEFAULT 'todo',
            source varchar(100) NOT NULL DEFAULT '',
            sort_order integer NOT NULL DEFAULT 0,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX interview_question_order_idx ON interview_question (category, sort_order, id)")


def downgrade() -> None:
    op.execute("DROP TABLE interview_question")
