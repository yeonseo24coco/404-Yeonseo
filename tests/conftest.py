"""테스트는 항상 TEST_DATABASE_URL(기본: yeonseo_test) DB만 쓴다. 개발 DB는 건드리지 않는다."""

import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class _TestSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
    test_database_url: str = "postgresql+psycopg://yeonseo:yeonseo@127.0.0.1:5433/yeonseo_test"


TEST_DATABASE_URL = _TestSettings().test_database_url
# app 모듈을 import하기 전에 DB 주소를 테스트 DB로 바꿔야 한다.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["YOUTUBE_DIGEST"] = "false"  # 테스트 중 자동 갱신 스레드를 띄우지 않는다
os.environ["AGORA_LISTEN"] = "false"  # 테스트 중 Agora 수신(SSE)을 시작하지 않는다
os.environ["AGORA_TOKEN"] = ""  # .env의 진짜 키로 Agora에 접속하지 않게
os.environ["AGORA_LLM_BASE_URL"] = ""
os.environ["JWT_SECRET"] = "test-secret-key-that-is-long-enough-for-hs256"
# 테스트 이미지는 임시 폴더에 저장한다(실제 uploads 폴더는 건드리지 않음)
import tempfile  # noqa: E402

os.environ["UPLOAD_DIR"] = tempfile.mkdtemp(prefix="yeonseo-test-uploads-")

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from app.cli import create_user  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
USERNAME = "tester"
PASSWORD = "correct-horse-battery"


@pytest.fixture(scope="session", autouse=True)
def _migrated_db():
    """테스트 DB의 스키마를 지우고 Alembic 마이그레이션으로 새로 만든다."""
    engine = create_engine(TEST_DATABASE_URL)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", TEST_DATABASE_URL)
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")
    # 마이그레이션이 넣는 기본 채널·소식처는 지운다(테스트는 각자 필요한 것만 만든다)
    engine = create_engine(TEST_DATABASE_URL)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE yt_channel, news_source RESTART IDENTITY CASCADE"))
    engine.dispose()
    yield


@pytest.fixture(autouse=True)
def _clean_tables():
    yield
    with SessionLocal() as db:
        db.execute(text("TRUNCATE feed_post, agora_message, agora_post, agora_setting, approach_suggestion, news_seen, news_item, news_source, yt_seen, model_note, study_term, yt_run, yt_video, yt_channel, approach_entry, approach, project_review, resume_item, resume_project, resume_version, interview_question, interview_practice, interview_card, agent_image, agent_draft, agent_usage, agent_message, agent_conversation, attachment, api_token, reference_link, entry_tag, entry, tag, app_user RESTART IDENTITY CASCADE"))
        db.commit()


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def user():
    create_user(USERNAME, PASSWORD)
    return USERNAME


@pytest.fixture
def auth_client(client, user):
    res = client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert res.status_code == 200, res.text
    return client
