"""entry: attempts / prevention / lessons / my_role (process and reflection fields), searchable

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-08

Uses ALTER COLUMN ... SET EXPRESSION (PostgreSQL 17+) to include the new fields in the generated search columns.
The expressions must match app/models.py SEARCH_TEXT_SQL / SEARCH_TSV_SQL.
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

NEW_COLUMNS = ("attempts", "prevention", "lessons", "my_role")

OLD_TEXT = (
    "title || ' ' || project || ' ' || symptom || ' ' || error_message || ' ' || environment"
    " || ' ' || cause || ' ' || solution"
)
NEW_TEXT = (
    "title || ' ' || project || ' ' || symptom || ' ' || error_message || ' ' || environment"
    " || ' ' || attempts || ' ' || cause || ' ' || solution || ' ' || prevention"
    " || ' ' || lessons || ' ' || my_role"
)
OLD_TSV = (
    "setweight(to_tsvector('simple'::regconfig, title), 'A')"
    " || setweight(to_tsvector('simple'::regconfig, error_message), 'B')"
    " || setweight(to_tsvector('simple'::regconfig, symptom || ' ' || environment"
    " || ' ' || cause || ' ' || solution), 'C')"
)
NEW_TSV = (
    "setweight(to_tsvector('simple'::regconfig, title), 'A')"
    " || setweight(to_tsvector('simple'::regconfig, error_message), 'B')"
    " || setweight(to_tsvector('simple'::regconfig, symptom || ' ' || environment"
    " || ' ' || attempts || ' ' || cause || ' ' || solution || ' ' || prevention || ' ' || lessons), 'C')"
)


def upgrade() -> None:
    for col in NEW_COLUMNS:
        op.execute(f"ALTER TABLE entry ADD COLUMN {col} text NOT NULL DEFAULT ''")
    op.execute(f"ALTER TABLE entry ALTER COLUMN search_text SET EXPRESSION AS ({NEW_TEXT})")
    op.execute(f"ALTER TABLE entry ALTER COLUMN search_tsv SET EXPRESSION AS ({NEW_TSV})")


def downgrade() -> None:
    op.execute(f"ALTER TABLE entry ALTER COLUMN search_tsv SET EXPRESSION AS ({OLD_TSV})")
    op.execute(f"ALTER TABLE entry ALTER COLUMN search_text SET EXPRESSION AS ({OLD_TEXT})")
    for col in NEW_COLUMNS:
        op.execute(f"ALTER TABLE entry DROP COLUMN {col}")
