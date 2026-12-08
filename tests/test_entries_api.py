def test_create_with_only_title(auth_client):
    res = auth_client.post("/api/entries", json={"title": "  빠르게 저장  "})
    assert res.status_code == 201
    body = res.json()
    assert body["title"] == "빠르게 저장"
    assert body["status"] == "unresolved"
    assert body["visibility"] == "private"
    assert body["symptom"] == "" and body["solution"] == ""
    assert body["tags"] == []


def test_empty_title_rejected(auth_client):
    assert auth_client.post("/api/entries", json={"title": "   "}).status_code == 422
    assert auth_client.post("/api/entries", json={"title": "x", "status": "done"}).status_code == 422


def test_crud_flow(auth_client):
    created = auth_client.post(
        "/api/entries",
        json={
            "title": "CORS 오류",
            "error_message": "blocked by CORS policy",
            "tags": ["React", " cors ", "react", "#설정"],
        },
    ).json()
    entry_id = created["id"]
    assert created["tags"] == ["cors", "react", "설정"]

    got = auth_client.get(f"/api/entries/{entry_id}").json()
    assert got["error_message"] == "blocked by CORS policy"

    updated = auth_client.put(
        f"/api/entries/{entry_id}",
        json={
            "title": "CORS 오류",
            "error_message": "blocked by CORS policy",
            "solution": "백엔드에 CORSMiddleware 추가",
            "status": "resolved",
            "tags": ["react", "fastapi"],
        },
    ).json()
    assert updated["status"] == "resolved"
    assert updated["tags"] == ["fastapi", "react"]
    assert updated["updated_at"] >= created["updated_at"]

    # 더 이상 쓰이지 않는 태그는 정리된다
    tags = {t["name"]: t["count"] for t in auth_client.get("/api/tags").json()}
    assert tags == {"fastapi": 1, "react": 1}

    assert auth_client.delete(f"/api/entries/{entry_id}").status_code == 204
    assert auth_client.get(f"/api/entries/{entry_id}").status_code == 404
    assert auth_client.get("/api/tags").json() == []


def test_missing_entry_404(auth_client):
    assert auth_client.get("/api/entries/999").status_code == 404
    assert auth_client.put("/api/entries/999", json={"title": "x"}).status_code == 404
    assert auth_client.delete("/api/entries/999").status_code == 404


def test_tag_counts(auth_client):
    auth_client.post("/api/entries", json={"title": "a", "tags": ["docker", "postgres"]})
    auth_client.post("/api/entries", json={"title": "b", "tags": ["docker"]})
    tags = auth_client.get("/api/tags").json()
    assert tags == [{"name": "docker", "count": 2}, {"name": "postgres", "count": 1}]
