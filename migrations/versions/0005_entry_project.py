"""entry.project: which project the error happened in (also searchable)

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-08

Uses ALTER COLUMN ... SET EXPRESSION (PostgreSQL 17+) to add project to the generated search_text.
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

OLD_SEARCH_TEXT = (
    "title || ' ' || symptom || ' ' || error_message || ' ' || environment"
    " || ' ' || cause || ' ' || solution"
)
# app/models.py 의 SEARCH_TEXT_SQL 과 같아야 한다.
NEW_SEARCH_TEXT = (
    "title || ' ' || project || ' ' || symptom || ' ' || error_message || ' ' || environment"
    " || ' ' || cause || ' ' || solution"
)


def upgrade() -> None:
    op.execute("ALTER TABLE entry ADD COLUMN project varchar(100) NOT NULL DEFAULT ''")
    op.execute(f"ALTER TABLE entry ALTER COLUMN search_text SET EXPRESSION AS ({NEW_SEARCH_TEXT})")
    op.execute("CREATE INDEX entry_project_idx ON entry (project)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS entry_project_idx")
    op.execute(f"ALTER TABLE entry ALTER COLUMN search_text SET EXPRESSION AS ({OLD_SEARCH_TEXT})")
    op.execute("ALTER TABLE entry DROP COLUMN project")
