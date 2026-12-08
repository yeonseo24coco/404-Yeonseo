from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import User
from app.services.tokens import is_api_token, user_for_token

COOKIE_NAME = "access_token"
ALGORITHM = "HS256"
# 없는 사용자로 로그인할 때도 같은 시간이 걸리도록 비교에 쓰는 더미 해시
_DUMMY_HASH = bcrypt.hashpw(b"dummy-password", bcrypt.gensalt()).decode()


def hash_password(password: str) -> str:
    if len(password.encode()) > 72:
        raise ValueError("비밀번호는 72바이트 이하여야 합니다")
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), password_hash.encode())
    except ValueError:
        return False


def authenticate(db: Session, username: str, password: str) -> User | None:
    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        verify_password(password, _DUMMY_HASH)
        return None
    return user if verify_password(password, user.password_hash) else None


def create_access_token(username: str) -> str:
    settings = get_settings()
    expire = datetime.now(UTC) + timedelta(minutes=settings.jwt_expire_minutes)
    return jwt.encode({"sub": username, "exp": expire}, settings.jwt_secret, algorithm=ALGORITHM)


def decode_access_token(token: str) -> str | None:
    try:
        payload = jwt.decode(token, get_settings().jwt_secret, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        return None
    sub = payload.get("sub")
    return sub if isinstance(sub, str) else None


def set_auth_cookie(response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=settings.jwt_expire_minutes * 60,
        httponly=True,  # JS에서 읽을 수 없게 해 XSS로 토큰을 빼가지 못하게 한다
        secure=settings.cookie_secure,
        samesite="lax",  # 다른 사이트에서 보낸 POST에는 쿠키가 붙지 않는다
    )


def clear_auth_cookie(response) -> None:
    response.delete_cookie(COOKIE_NAME)


def _token_from_request(request: Request) -> str | None:
    # 화면은 httpOnly 쿠키, MCP 서버·스크립트(2단계)는 Authorization: Bearer 헤더를 쓴다.
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get(COOKIE_NAME)


def current_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    token = _token_from_request(request)
    if not token:
        return None
    if is_api_token(token):
        return user_for_token(db, token)
    username = decode_access_token(token)
    if username is None:
        return None
    return db.scalar(select(User).where(User.username == username))


def require_api_user(user: User | None = Depends(current_user)) -> User:
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="로그인이 필요합니다",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


class LoginRequired(Exception):
    """화면 요청에서 로그인이 안 됐을 때. main.py에서 /login으로 리다이렉트한다."""

    def __init__(self, next_url: str):
        self.next_url = next_url


def require_page_user(request: Request, user: User | None = Depends(current_user)) -> User:
    if user is None:
        next_url = request.url.path
        if request.url.query:
            next_url += "?" + request.url.query
        raise LoginRequired(next_url)
    return user


def safe_next_url(next_url: str | None) -> str:
    """오픈 리다이렉트 방지: 같은 사이트 안의 경로만 허용한다."""
    if next_url and next_url.startswith("/") and not next_url.startswith("//") and "\\" not in next_url:
        return next_url
    return "/"
