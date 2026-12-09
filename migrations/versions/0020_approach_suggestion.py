"""Debunny approach suggestions: approach_suggestion

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-09
"""

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 디버니가 기록을 읽고 제안한 방식 초안. 저장(saved)하거나 버릴(dismissed) 때까지 남는다
    op.execute(
        """
        CREATE TABLE approach_suggestion (
            id serial PRIMARY KEY,
            data jsonb NOT NULL DEFAULT '{}',
            status varchar(20) NOT NULL DEFAULT 'pending',
            approach_id integer REFERENCES approach(id) ON DELETE SET NULL,
            cost_usd double precision NOT NULL DEFAULT 0,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE approach_suggestion")
