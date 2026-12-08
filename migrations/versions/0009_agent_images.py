"""Debunny screenshots: agent_image + agent_draft.image_ids / attach_images

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-08
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE agent_image (
            id serial PRIMARY KEY,
            user_id integer NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
            conversation_id integer REFERENCES agent_conversation(id) ON DELETE CASCADE,
            original_name varchar(255) NOT NULL DEFAULT '',
            stored_name varchar(255) NOT NULL,
            content_type varchar(64) NOT NULL,
            size integer NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX agent_image_conversation_idx ON agent_image (conversation_id)")
    op.execute("ALTER TABLE agent_draft ADD COLUMN image_ids jsonb NOT NULL DEFAULT '[]'")
    op.execute("ALTER TABLE agent_draft ADD COLUMN attach_images boolean NOT NULL DEFAULT false")


def downgrade() -> None:
    op.execute("ALTER TABLE agent_draft DROP COLUMN attach_images")
    op.execute("ALTER TABLE agent_draft DROP COLUMN image_ids")
    op.execute("DROP TABLE agent_image")
