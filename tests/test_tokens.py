from sqlalchemy import select

from app.cli import write_env_value
from app.models import ApiToken, User
from app.services.tokens import create_token, hash_token, list_tokens, revoke_token


def _user(db, username):
    return db.scalar(select(User).where(User.username == username))


def test_token_authenticates_api_and_is_stored_hashed(client, user, db):
    row, raw = create_token(db, _user(db, user), "claude-code")
    assert raw.startswith("y404_") and len(raw) > 40
    stored = db.get(ApiToken, row.id)
    assert stored.token_hash == hash_token(raw) and raw not in stored.token_hash
    assert stored.prefix == raw[:12]

    res = client.get("/api/entries", headers={"Authorization": f"Bearer {raw}"})
    assert res.status_code == 200
    db.refresh(stored)
    assert stored.last_used_at is not None


def test_revoked_or_unknown_token_rejected(client, user, db):
    u = _user(db, user)
    row, raw = create_token(db, u, "old")
    assert revoke_token(db, u, row.id) is True
    assert revoke_token(db, u, row.id) is False  # 이미 폐기됨
    assert client.get("/api/entries", headers={"Authorization": f"Bearer {raw}"}).status_code == 401
    fake = "y404_" + "x" * 43
    assert client.get("/api/entries", headers={"Authorization": f"Bearer {fake}"}).status_code == 401


def test_api_token_does_not_open_web_pages_via_cookie_confusion(client, user, db):
    # 토큰은 Authorization 헤더로만 쓴다. 쿠키 값으로 넣어도 같은 검증을 거친다.
    _, raw = create_token(db, _user(db, user), "t")
    client.cookies.set("access_token", raw)
    assert client.get("/entries/new", follow_redirects=False).status_code == 200
    client.cookies.set("access_token", "y404_wrong")
    assert client.get("/entries/new", follow_redirects=False).status_code == 303


def test_list_tokens(user, db):
    u = _user(db, user)
    create_token(db, u, "a")
    create_token(db, u, "b")
    assert [t.name for t in list_tokens(db, u)] == ["a", "b"]


def test_write_env_value_replaces_or_appends(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# 주석\nDATABASE_URL=x\nYEONSEO_API_TOKEN=old\n", encoding="utf-8")
    write_env_value(env, "YEONSEO_API_TOKEN", "new")
    assert env.read_text(encoding="utf-8") == "# 주석\nDATABASE_URL=x\nYEONSEO_API_TOKEN=new\n"

    env2 = tmp_path / "other.env"
    env2.write_text("DATABASE_URL=x\n", encoding="utf-8")
    write_env_value(env2, "YEONSEO_API_TOKEN", "t")
    text = env2.read_text(encoding="utf-8")
    assert text.startswith("DATABASE_URL=x\n") and text.endswith("YEONSEO_API_TOKEN=t\n")
