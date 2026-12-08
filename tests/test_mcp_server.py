"""MCP 도구 함수들을 실제 API(TestClient)와 API 토큰으로 시험한다."""

import asyncio

import pytest
from sqlalchemy import select

from app.mcp_server import (
    ApiError,
    McpSettings,
    YeonseoApi,
    add_solution_impl,
    create_entry_impl,
    get_entry_impl,
    search_entries_impl,
    server,
)
from app.models import User
from app.services.tokens import create_token


@pytest.fixture
def api(client, user, db):
    _, raw = create_token(db, db.scalar(select(User).where(User.username == user)), "test")
    client.headers["Authorization"] = f"Bearer {raw}"
    return YeonseoApi(client, "http://127.0.0.1:8000")


def test_tools_registered_with_read_only_hints():
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    assert set(tools) == {"search_entries", "get_entry", "create_entry", "add_solution"}
    assert tools["search_entries"].annotations.read_only_hint is True
    assert tools["get_entry"].annotations.read_only_hint is True
    assert tools["create_entry"].annotations.read_only_hint is False
    assert "확인" in tools["create_entry"].description  # 저장 전 확인 지시


def test_create_search_get_add_solution_flow(api):
    text = create_entry_impl(
        api,
        title="DB 연결 안 됨",
        error_message="psycopg.OperationalError: Connection refused",
        tags=["postgres"],
    )
    assert "기록을 저장했습니다: [1] DB 연결 안 됨 (미해결)" in text
    assert "http://127.0.0.1:8000/entries/1" in text

    found = search_entries_impl(api, "Connection refused")
    assert "[1] DB 연결 안 됨 (미해결, 태그: postgres)" in found
    assert "<mark>" not in found and "Connection refused" in found

    assert "에 해당하는 내 기록이 없습니다" in search_entries_impl(api, "없는오류문구")

    done = add_solution_impl(api, 1, "docker compose up -d 로 DB를 먼저 켠다", cause="DB 컨테이너가 꺼져 있었음")
    assert "상태: 해결" in done

    detail = get_entry_impl(api, 1)
    assert detail.startswith("# DB 연결 안 됨")
    assert "## 원인\nDB 컨테이너가 꺼져 있었음" in detail
    assert "## 해결\ndocker compose up -d 로 DB를 먼저 켠다" in detail
    assert "```\npsycopg.OperationalError: Connection refused\n```" in detail

    # 두 번째 추가는 기존 내용 뒤에 붙는다
    add_solution_impl(api, 1, "추가 메모")
    assert "## 해결\ndocker compose up -d 로 DB를 먼저 켠다\n\n추가 메모" in get_entry_impl(api, 1)

    # 검색 결과에 해결 요약이 나온다
    assert "해결 요약: docker compose up -d 로 DB를 먼저 켠다" in search_entries_impl(api, "refused", status="resolved")


def test_empty_store_message(api):
    assert search_entries_impl(api, "") == "아직 저장된 기록이 없습니다."


def test_search_by_tag_name(api):
    create_entry_impl(api, title="태그만 있는 기록", tags=["kubernetes"])
    assert "태그만 있는 기록" in search_entries_impl(api, "kubernetes")


def test_create_entry_with_links_and_auto_status(api):
    text = create_entry_impl(
        api, title="링크", solution="재시작", links=[{"url": "https://docs.example.com", "title": "문서"}]
    )
    assert "(해결)" in text
    assert "- [문서](https://docs.example.com)" in get_entry_impl(api, 1)


def test_errors_are_readable(api, client):
    with pytest.raises(ApiError, match="찾을 수 없습니다"):
        get_entry_impl(api, 999)
    client.headers["Authorization"] = "Bearer y404_revoked-or-wrong"
    with pytest.raises(ApiError, match="토큰이 잘못됐거나 폐기"):
        search_entries_impl(api, "x")


def test_missing_token_message(monkeypatch):
    monkeypatch.delenv("YEONSEO_API_TOKEN", raising=False)
    settings = McpSettings(_env_file=None)
    with pytest.raises(ApiError, match="create-token"):
        YeonseoApi.from_settings(settings)


def test_unreachable_app_message():
    import httpx

    api = YeonseoApi(httpx.Client(base_url="http://127.0.0.1:9", timeout=2), "http://127.0.0.1:9")
    with pytest.raises(ApiError, match="docker compose up -d"):
        search_entries_impl(api, "x")
