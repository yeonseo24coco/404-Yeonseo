from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_JWT_SECRET = "change-me"


class Settings(BaseSettings):
    """환경변수(또는 .env)에서 읽는 설정. 환경변수가 .env보다 우선한다."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+psycopg://yeonseo:yeonseo@127.0.0.1:5433/yeonseo"
    jwt_secret: str = DEFAULT_JWT_SECRET
    jwt_expire_minutes: int = 60 * 24 * 7
    cookie_secure: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
