"""개인 API 토큰 발급·확인·폐기.

토큰 형식: "y404_" + 랜덤 43자. 충분히 길고 무작위라 SHA-256 해시만 저장해도 안전하다.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ApiToken, User

TOKEN_PREFIX = "y404_"
# last_used_at은 이 간격보다 자주 갱신하지 않는다(요청마다 DB 쓰기를 피함)
_TOUCH_INTERVAL = timedelta(minutes=5)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def is_api_token(token: str) -> bool:
    return token.startswith(TOKEN_PREFIX)


def create_token(db: Session, user: User, name: str) -> tuple[ApiToken, str]:
    """(저장된 토큰 행, 원문 토큰). 원문은 이때만 알 수 있다."""
    raw = TOKEN_PREFIX + secrets.token_urlsafe(32)
    row = ApiToken(user_id=user.id, name=name.strip()[:100] or "token", token_hash=hash_token(raw), prefix=raw[:12])
    db.add(row)
    db.commit()
    db.refresh(row)
    return row, raw


def user_for_token(db: Session, raw: str) -> User | None:
    row = db.scalar(select(ApiToken).where(ApiToken.token_hash == hash_token(raw)))
    if row is None or row.revoked_at is not None:
        return None
    now = datetime.now(UTC)
    if row.last_used_at is None or now - row.last_used_at > _TOUCH_INTERVAL:
        row.last_used_at = now
        db.commit()
    return row.user


def list_tokens(db: Session, user: User) -> list[ApiToken]:
    return list(db.scalars(select(ApiToken).where(ApiToken.user_id == user.id).order_by(ApiToken.id)))


def revoke_token(db: Session, user: User, token_id: int) -> bool:
    row = db.get(ApiToken, token_id)
    if row is None or row.user_id != user.id or row.revoked_at is not None:
        return False
    row.revoked_at = datetime.now(UTC)
    db.commit()
    return True
