"""AI study: yt_channel, yt_video, yt_run (+ 14 seed channels)

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-09
"""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

# 2026-12-09 조사: 채널마다 RSS 피드를 받아 이름·최근 업로드를 확인한 목록
SEED = [
    ("UCYO_jab_esuFRV4b17AJtAw", "3Blue1Brown", "basics"),
    ("UCtYLUTtgS3k1Fg4y5tAhLbw", "StatQuest with Josh Starmer", "basics"),
    ("UConVfxXodg78Tzh5nNu85Ew", "Welch Labs", "basics"),
    ("UCBa5G_ESCn8Yd4vw5U-gIcg", "Stanford Online", "basics"),
    ("UCNJ1Ymd5yFuUPtn21xtRbbw", "AI Explained", "models"),
    ("UCP7jMXSY2xbc3KCAE0MHQ-A", "Google DeepMind", "models"),
    ("UCrDwWp7EBBv4NwvScIpBDOA", "Anthropic", "models"),
    ("UCLKPca3kwwd-B59HNr-_lvA", "AI Engineer", "agents"),
    ("UC55ODQSvARtgSyc8ThfiepQ", "Sam Witteveen", "agents"),
    ("UCC-lyoTfSrcJzA1ab3APAgw", "LangChain", "agents"),
    ("UCxBcwypKK-W3GHd_RZ9FZrQ", "Latent Space", "industry"),
    ("UCXl4i9dYBrFOabk0xGmbkRA", "Dwarkesh Patel", "industry"),
    ("UCcefcZRL2oaA_uBNeo5UOWg", "Y Combinator", "industry"),
    ("UCjNRVMBVI30Sak_p6HRWhIA", "Cognitive Revolution", "industry"),
]


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE yt_channel (
            id serial PRIMARY KEY,
            channel_id varchar(40) NOT NULL UNIQUE,
            name varchar(200) NOT NULL,
            stage varchar(20) NOT NULL DEFAULT 'basics',
            active boolean NOT NULL DEFAULT true,
            last_checked_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE yt_video (
            id serial PRIMARY KEY,
            video_id varchar(20) NOT NULL UNIQUE,
            channel_id integer NOT NULL REFERENCES yt_channel(id) ON DELETE CASCADE,
            title varchar(300) NOT NULL,
            url varchar(300) NOT NULL,
            published_at timestamptz NOT NULL,
            duration_sec integer,
            stage varchar(20) NOT NULL DEFAULT 'basics',
            state varchar(20) NOT NULL DEFAULT 'pending',
            error text NOT NULL DEFAULT '',
            summary jsonb NOT NULL DEFAULT '{}',
            cost_usd double precision NOT NULL DEFAULT 0,
            status varchar(10) NOT NULL DEFAULT 'todo',
            starred boolean NOT NULL DEFAULT false,
            watched_at timestamptz,
            my_note text NOT NULL DEFAULT '',
            note_feedback jsonb NOT NULL DEFAULT '{}',
            noted_at timestamptz,
            summarized_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX yt_video_published_idx ON yt_video (published_at DESC)")
    op.execute(
        """
        CREATE TABLE yt_run (
            id serial PRIMARY KEY,
            kind varchar(10) NOT NULL,
            started_at timestamptz NOT NULL DEFAULT now(),
            finished_at timestamptz,
            new_videos integer NOT NULL DEFAULT 0,
            summarized integer NOT NULL DEFAULT 0,
            failed integer NOT NULL DEFAULT 0,
            message text NOT NULL DEFAULT ''
        )
        """
    )
    values = ", ".join(f"('{cid}', '{name}', '{stage}')" for cid, name, stage in SEED)
    op.execute(f"INSERT INTO yt_channel (channel_id, name, stage) VALUES {values}")


def downgrade() -> None:
    op.execute("DROP TABLE yt_run")
    op.execute("DROP TABLE yt_video")
    op.execute("DROP TABLE yt_channel")
