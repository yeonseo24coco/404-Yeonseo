"""feed_post again if missing: DBs that got 0023_agora before 0022_feed was chained in skip 0022

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-12
"""

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 0023_agora 가 0021 바로 다음이던 때 배포된 DB 는 0022_feed 를 건너뛴다. 그런 DB 에만 만든다
    op.execute("""
        CREATE TABLE IF NOT EXISTS feed_post (
            id serial PRIMARY KEY,
            role varchar(10) NOT NULL CHECK (role IN ('main', 'study', 'news', 'note', 'money')),
            kind varchar(10) NOT NULL CHECK (kind IN ('brief', 'todo', 'notice')),
            key varchar(80) NOT NULL UNIQUE,
            title varchar(300) NOT NULL DEFAULT '',
            body text NOT NULL DEFAULT '',
            items jsonb NOT NULL DEFAULT '[]',
            actions jsonb NOT NULL DEFAULT '[]',
            ref_kind varchar(20) NOT NULL DEFAULT '',
            ref_id integer,
            created_at timestamptz NOT NULL DEFAULT now(),
            read_at timestamptz,
            done_at timestamptz,
            done_by varchar(10) NOT NULL DEFAULT '' CHECK (done_by IN ('', 'me', 'auto'))
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS feed_post_created_idx ON feed_post (created_at DESC)")


def downgrade() -> None:
    pass  # 0022_feed 가 만든 테이블일 수 있어서 여기서는 지우지 않는다
