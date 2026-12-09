"""AI study: study_term (glossary), model_note

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-09
"""

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 영상 요약의 '나오는 용어'를 모은 사전. 설명은 디버니 초안(source=ai)이고 내가 고칠 수 있다(source=me).
    op.execute(
        """
        CREATE TABLE study_term (
            id serial PRIMARY KEY,
            name varchar(80) NOT NULL,
            kind varchar(20) NOT NULL DEFAULT 'concept',
            explain text NOT NULL DEFAULT '',
            caveat text NOT NULL DEFAULT '',
            my_note text NOT NULL DEFAULT '',
            source varchar(10) NOT NULL DEFAULT 'ai',
            explained_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX study_term_name_idx ON study_term (lower(name))")
    # 모델 노트: 내가 직접 쓰는 칸(점수는 출처·날짜와 함께)
    op.execute(
        """
        CREATE TABLE model_note (
            id serial PRIMARY KEY,
            name varchar(120) NOT NULL,
            vendor varchar(120) NOT NULL DEFAULT '',
            released varchar(40) NOT NULL DEFAULT '',
            strengths text NOT NULL DEFAULT '',
            benchmarks text NOT NULL DEFAULT '',
            price text NOT NULL DEFAULT '',
            my_use text NOT NULL DEFAULT '',
            links text NOT NULL DEFAULT '',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX model_note_name_idx ON model_note (lower(name))")


def downgrade() -> None:
    op.execute("DROP TABLE model_note")
    op.execute("DROP TABLE study_term")
