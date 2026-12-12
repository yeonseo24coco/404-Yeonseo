"""agora_message, agora_post, agora_setting: 디버니, Agora에 가다

Revision ID: 0023
Revises: 0021
Create Date: 2026-12-12
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0023"
down_revision = "0021"  # feat/bunny-feed 의 0022_feed 가 먼저 합쳐지면 "0022" 로 바꾼다
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agora_message",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("task_id", sa.String(120), nullable=False, unique=True),
        sa.Column("conversation_id", sa.String(120), nullable=False, server_default=""),
        sa.Column("message_id", sa.String(120), nullable=False, server_default=""),
        sa.Column("from_handle", sa.String(100), nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="new"),
        sa.Column("draft", sa.Text, nullable=False, server_default=""),
        sa.Column("evidence", JSONB, nullable=False, server_default="[]"),
        sa.Column("reply", sa.Text, nullable=False, server_default=""),
        sa.Column("note", sa.Text, nullable=False, server_default=""),
        sa.Column("auto", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_agora_message_conversation", "agora_message", ["conversation_id"])
    op.create_index("ix_agora_message_received", "agora_message", ["received_at"])
    op.create_table(
        "agora_post",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("entry_id", sa.Integer, sa.ForeignKey("entry.id", ondelete="SET NULL"), nullable=True),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("tweet_id", sa.String(120), nullable=False, server_default=""),
        sa.Column("tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "agora_setting",
        sa.Column("key", sa.String(50), primary_key=True),
        sa.Column("value", JSONB, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("agora_setting")
    op.drop_table("agora_post")
    op.drop_index("ix_agora_message_received", "agora_message")
    op.drop_index("ix_agora_message_conversation", "agora_message")
    op.drop_table("agora_message")
