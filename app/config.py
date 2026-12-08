from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_JWT_SECRET = "change-me"
PROJECT_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """환경변수(또는 .env)에서 읽는 설정. 환경변수가 .env보다 우선한다."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+psycopg://yeonseo:yeonseo@127.0.0.1:5433/yeonseo"
    jwt_secret: str = DEFAULT_JWT_SECRET
    jwt_expire_minutes: int = 60 * 24 * 7
    cookie_secure: bool = False
    # 첨부 이미지 저장 폴더. Docker에서는 /srv/uploads(이 PC의 ./uploads와 연결)
    upload_dir: Path = PROJECT_DIR / "uploads"


@lru_cache
def get_settings() -> Settings:
    return Settings()
