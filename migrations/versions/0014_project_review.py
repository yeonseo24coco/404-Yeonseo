"""Debunny project review: project_review

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-08
"""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE project_review (
            id serial PRIMARY KEY,
            repo varchar(200) NOT NULL,
            repo_url varchar(300) NOT NULL DEFAULT '',
            head_sha varchar(40) NOT NULL DEFAULT '',
            focus varchar(300) NOT NULL DEFAULT '',
            checks jsonb NOT NULL DEFAULT '{}',
            result jsonb NOT NULL DEFAULT '{}',
            cost_usd double precision NOT NULL DEFAULT 0,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX project_review_repo_idx ON project_review (lower(repo), created_at DESC)")


def downgrade() -> None:
    op.execute("DROP TABLE project_review")
