"""interview notes (4-A): entry.starred + interview_card (user-edited STAR, impact, practice log)

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-08
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE entry ADD COLUMN starred boolean NOT NULL DEFAULT false")
    op.execute("CREATE INDEX entry_starred_idx ON entry (starred) WHERE starred")
    op.execute(
        """
        CREATE TABLE interview_card (
            entry_id integer PRIMARY KEY REFERENCES entry(id) ON DELETE CASCADE,
            situation text NOT NULL DEFAULT '',
            task text NOT NULL DEFAULT '',
            action text NOT NULL DEFAULT '',
            result text NOT NULL DEFAULT '',
            impact text NOT NULL DEFAULT '',
            practice_count integer NOT NULL DEFAULT 0,
            last_practiced_at timestamptz,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS interview_card")
    op.execute("DROP INDEX IF EXISTS entry_starred_idx")
    op.execute("ALTER TABLE entry DROP COLUMN starred")
