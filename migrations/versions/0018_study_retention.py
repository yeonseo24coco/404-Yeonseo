"""AI study retention: yt_run.pruned, yt_seen

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-09
"""

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE yt_run ADD COLUMN pruned integer NOT NULL DEFAULT 0")
    # 정리로 지운 영상 ID. RSS(최근 15개)에 다시 나와도 또 가져오지 않게 잠시 기억한다
    op.execute(
        """
        CREATE TABLE yt_seen (
            video_id varchar(20) PRIMARY KEY,
            deleted_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE yt_seen")
    op.execute("ALTER TABLE yt_run DROP COLUMN pruned")
