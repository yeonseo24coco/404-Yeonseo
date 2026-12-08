from app.security import COOKIE_NAME, create_access_token
from tests.conftest import PASSWORD, USERNAME


def test_api_requires_login(client):
    assert client.get("/api/entries").status_code == 401
    assert client.post("/api/entries", json={"title": "x"}).status_code == 401
    assert client.get("/api/tags").status_code == 401


def test_pages_redirect_to_login(client):
    res = client.get("/entries/new", follow_redirects=False)
    assert res.status_code == 303
    assert res.headers["location"] == "/login?next=%2Fentries%2Fnew"


def test_login_sets_httponly_cookie(client, user):
    res = client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert res.status_code == 200
    cookie = res.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE_NAME}=")
    assert "HttpOnly" in cookie
    assert "samesite=lax" in cookie.lower()
    assert client.get("/api/entries").status_code == 200


def test_wrong_password_rejected(client, user):
    res = client.post("/api/auth/login", json={"username": USERNAME, "password": "wrong-password"})
    assert res.status_code == 401
    res = client.post("/api/auth/login", json={"username": "nobody", "password": PASSWORD})
    assert res.status_code == 401


def test_bearer_token_works(client, user):
    token = create_access_token(USERNAME)
    res = client.get("/api/entries", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200


def test_tampered_token_rejected(client, user):
    token = create_access_token(USERNAME) + "x"
    res = client.get("/api/entries", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 401


def test_form_login_and_logout(client, user):
    res = client.post(
        "/login",
        data={"username": USERNAME, "password": PASSWORD, "next": "/entries/new"},
        follow_redirects=False,
    )
    assert res.status_code == 303
    assert res.headers["location"] == "/entries/new"
    assert client.get("/entries/new").status_code == 200

    client.post("/logout", follow_redirects=False)
    assert client.get("/entries/new", follow_redirects=False).status_code == 303


def test_login_blocks_open_redirect(client, user):
    res = client.post(
        "/login",
        data={"username": USERNAME, "password": PASSWORD, "next": "//evil.example.com"},
        follow_redirects=False,
    )
    assert res.headers["location"] == "/"
