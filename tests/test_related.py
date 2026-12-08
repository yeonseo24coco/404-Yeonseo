def _create(client, **kw):
    res = client.post("/api/entries", json=kw)
    assert res.status_code == 201, res.text
    return res.json()["id"]


def test_related_by_error_message_and_tags(auth_client):
    base = _create(
        auth_client,
        title="DB 연결 안 됨",
        error_message="psycopg.OperationalError: connection failed: Connection refused (127.0.0.1:5433)",
        tags=["postgres", "docker"],
    )
    similar_error = _create(
        auth_client,
        title="앱 시작 실패",
        error_message="psycopg.OperationalError: connection failed: Connection refused (127.0.0.1:5432)",
    )
    same_tags = _create(auth_client, title="볼륨 권한 문제", tags=["postgres", "docker"])
    _create(auth_client, title="CSS 정렬 깨짐", error_message="nothing alike", tags=["css"])

    related = auth_client.get(f"/api/entries/{base}/related").json()
    ids = [r["id"] for r in related]
    assert ids[0] == similar_error  # 오류 메시지가 비슷한 기록이 먼저
    assert same_tags in ids
    assert len(ids) == 2  # 관계없는 기록은 빠진다
    assert "오류 메시지" in related[0]["reason"] and "% 비슷" in related[0]["reason"]
    assert related[1]["reason"] == "태그 2개 겹침"


def test_related_excludes_self_and_handles_empty(auth_client):
    only = _create(auth_client, title="혼자 있는 기록")
    assert auth_client.get(f"/api/entries/{only}/related").json() == []
    assert auth_client.get("/api/entries/999/related").status_code == 404


def test_related_korean_titles(auth_client):
    a = _create(auth_client, title="도커 포트 충돌 해결")
    b = _create(auth_client, title="도커 포트 충돌 다시 발생")
    assert [r["id"] for r in auth_client.get(f"/api/entries/{a}/related").json()] == [b]


def test_detail_page_shows_related(auth_client):
    a = _create(auth_client, title="Redis 연결 끊김", error_message="redis.exceptions.ConnectionError: Error 111 connection refused")
    _create(auth_client, title="Redis 재연결 실패", error_message="redis.exceptions.ConnectionError: Error 111 connection refused")
    page = auth_client.get(f"/entries/{a}").text
    assert '<section class="related">' in page and "Redis 재연결 실패" in page
    lonely = _create(auth_client, title="완전히 다른 주제 zzz")
    assert '<section class="related">' not in auth_client.get(f"/entries/{lonely}").text
