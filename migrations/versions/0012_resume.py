"""resume draft (4-A): resume_version, resume_project, resume_item

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-08
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE resume_version (
            id serial PRIMARY KEY,
            name varchar(100) NOT NULL,
            posting text NOT NULL DEFAULT '',
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE resume_project (
            id serial PRIMARY KEY,
            version_id integer NOT NULL REFERENCES resume_version(id) ON DELETE CASCADE,
            project varchar(100) NOT NULL,
            included boolean NOT NULL DEFAULT false,
            sort_order integer NOT NULL DEFAULT 0,
            intro varchar(200) NOT NULL DEFAULT '',
            period varchar(60) NOT NULL DEFAULT '',
            team varchar(60) NOT NULL DEFAULT '',
            tech varchar(300) NOT NULL DEFAULT '',
            role varchar(300) NOT NULL DEFAULT '',
            UNIQUE (version_id, project)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE resume_item (
            id serial PRIMARY KEY,
            project_id integer NOT NULL REFERENCES resume_project(id) ON DELETE CASCADE,
            entry_id integer REFERENCES entry(id) ON DELETE SET NULL,
            text varchar(300) NOT NULL DEFAULT '',
            sort_order integer NOT NULL DEFAULT 0,
            hidden boolean NOT NULL DEFAULT false,
            polished boolean NOT NULL DEFAULT false
        )
        """
    )
    op.execute("CREATE INDEX resume_item_project_idx ON resume_item (project_id, sort_order)")


def downgrade() -> None:
    op.execute("DROP TABLE resume_item")
    op.execute("DROP TABLE resume_project")
    op.execute("DROP TABLE resume_version")
