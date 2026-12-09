"""Problem-solving approaches: approach, approach_entry, entry.discovery

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-09
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 이 문제를 누가 찾았나: '' 모름 / self 내가 먼저 / requested 요청받음 / incident 장애로 드러남
    op.execute("ALTER TABLE entry ADD COLUMN discovery varchar(20) NOT NULL DEFAULT ''")
    op.execute(
        "ALTER TABLE entry ADD CONSTRAINT entry_discovery_check "
        "CHECK (discovery IN ('', 'self', 'requested', 'incident'))"
    )
    op.execute(
        """
        CREATE TABLE approach (
            id serial PRIMARY KEY,
            title varchar(200) NOT NULL,
            category varchar(20) NOT NULL DEFAULT 'build',
            definition text NOT NULL DEFAULT '',
            when_to_use text NOT NULL DEFAULT '',
            steps text NOT NULL DEFAULT '',
            result text NOT NULL DEFAULT '',
            not_fit text NOT NULL DEFAULT '',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE approach_entry (
            approach_id integer NOT NULL REFERENCES approach(id) ON DELETE CASCADE,
            entry_id integer NOT NULL REFERENCES entry(id) ON DELETE CASCADE,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (approach_id, entry_id)
        )
        """
    )
    op.execute("CREATE INDEX approach_entry_entry_idx ON approach_entry (entry_id)")


def downgrade() -> None:
    op.execute("DROP TABLE approach_entry")
    op.execute("DROP TABLE approach")
    op.execute("ALTER TABLE entry DROP CONSTRAINT entry_discovery_check")
    op.execute("ALTER TABLE entry DROP COLUMN discovery")
