"""mock interview (4-B): agent_conversation.mode/scope + interview_practice log

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-08
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE agent_conversation ADD COLUMN mode varchar(16) NOT NULL DEFAULT 'chat'")
    op.execute("ALTER TABLE agent_conversation ADD COLUMN scope jsonb NOT NULL DEFAULT '{}'")
    op.execute(
        """
        CREATE TABLE interview_practice (
            id serial PRIMARY KEY,
            entry_id integer NOT NULL REFERENCES entry(id) ON DELETE CASCADE,
            conversation_id integer REFERENCES agent_conversation(id) ON DELETE SET NULL,
            question_no integer NOT NULL DEFAULT 1,
            question text NOT NULL DEFAULT '',
            ratings jsonb NOT NULL DEFAULT '{}',
            strengths jsonb NOT NULL DEFAULT '[]',
            improvements jsonb NOT NULL DEFAULT '[]',
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX interview_practice_created_idx ON interview_practice (created_at DESC)")


def downgrade() -> None:
    op.execute("DROP TABLE interview_practice")
    op.execute("ALTER TABLE agent_conversation DROP COLUMN scope")
    op.execute("ALTER TABLE agent_conversation DROP COLUMN mode")
