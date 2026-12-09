"""agent_usage.feature: which feature used the tokens

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-09
"""

from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # chat, grade, review, study, news, terms, note, suggest. 이전 기록은 '' (채팅은 conversation_id로 알 수 있음)
    op.execute("ALTER TABLE agent_usage ADD COLUMN feature varchar(20) NOT NULL DEFAULT ''")


def downgrade() -> None:
    op.execute("ALTER TABLE agent_usage DROP COLUMN feature")
