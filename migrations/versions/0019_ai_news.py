"""AI news: news_source, news_item, news_seen (+ 8 seed feeds)

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-09
"""

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

# 2026-12-09 조사: 주소마다 실제로 받아 RSS/Atom과 최근 항목을 확인한 공식 피드
SEED = [
    ("Anthropic 개발자 출시 노트", "Anthropic", "release_notes", "https://platform.claude.com/docs/en/release-notes/feed.xml"),
    ("OpenAI 뉴스", "OpenAI", "news", "https://openai.com/news/rss.xml"),
    ("OpenAI Python SDK", "OpenAI", "sdk", "https://github.com/openai/openai-python/releases.atom"),
    ("Google DeepMind 블로그", "Google", "blog", "https://deepmind.google/blog/rss.xml"),
    ("Google Gemini SDK (python-genai)", "Google", "sdk", "https://github.com/googleapis/python-genai/releases.atom"),
    ("Google 개발자 블로그", "Google", "blog", "https://developers.googleblog.com/rss/"),
    ("Mistral 뉴스", "Mistral", "news", "https://mistral.ai/news/rss"),
    ("Mistral Python SDK", "Mistral", "sdk", "https://github.com/mistralai/client-python/releases.atom"),
]


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE news_source (
            id serial PRIMARY KEY,
            name varchar(200) NOT NULL,
            company varchar(80) NOT NULL,
            kind varchar(20) NOT NULL DEFAULT 'news',
            url varchar(500) NOT NULL UNIQUE,
            active boolean NOT NULL DEFAULT true,
            last_checked_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE news_item (
            id serial PRIMARY KEY,
            source_id integer NOT NULL REFERENCES news_source(id) ON DELETE CASCADE,
            guid varchar(500) NOT NULL,
            title varchar(500) NOT NULL,
            url varchar(1000) NOT NULL DEFAULT '',
            published_at timestamptz,
            excerpt text NOT NULL DEFAULT '',
            categories varchar(300) NOT NULL DEFAULT '',
            ntype varchar(20) NOT NULL DEFAULT 'other',
            state varchar(20) NOT NULL DEFAULT 'pending',
            error text NOT NULL DEFAULT '',
            summary jsonb NOT NULL DEFAULT '{}',
            cost_usd double precision NOT NULL DEFAULT 0,
            status varchar(10) NOT NULL DEFAULT 'todo',
            starred boolean NOT NULL DEFAULT false,
            read_at timestamptz,
            summarized_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (source_id, guid)
        )
        """
    )
    op.execute("CREATE INDEX news_item_sort_idx ON news_item (coalesce(published_at, created_at) DESC)")
    # 정리로 지운 항목. 뉴스 피드는 오래된 글까지 수백 개를 주므로 다시 가져오지 않게 기억한다
    op.execute(
        """
        CREATE TABLE news_seen (
            source_id integer NOT NULL REFERENCES news_source(id) ON DELETE CASCADE,
            guid varchar(500) NOT NULL,
            deleted_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (source_id, guid)
        )
        """
    )
    values = ", ".join(f"('{n}', '{c}', '{k}', '{u}')" for n, c, k, u in SEED)
    op.execute(f"INSERT INTO news_source (name, company, kind, url) VALUES {values}")


def downgrade() -> None:
    op.execute("DROP TABLE news_seen")
    op.execute("DROP TABLE news_item")
    op.execute("DROP TABLE news_source")
