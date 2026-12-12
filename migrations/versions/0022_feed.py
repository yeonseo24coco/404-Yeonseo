"""feed_post: bunny square, where Debunny's roles report to me

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-12
"""

from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # role: main(디버니) study(공부) news(소식) note(기록) money(살림)
    # kind: brief(아침 브리핑) todo(확인 필요) notice(알림)
    # key: 같은 보고를 두 번 만들지 않게 (예: brief:2026-12-12, news:31)
    # ref_kind/ref_id: 할 일이 가리키는 대상. 대상이 해결되면 할 일도 저절로 끝난다(done_by='auto')
    op.execute("""
        CREATE TABLE feed_post (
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
    op.execute("CREATE INDEX feed_post_created_idx ON feed_post (created_at DESC)")


def downgrade() -> None:
    op.execute("DROP TABLE feed_post")
