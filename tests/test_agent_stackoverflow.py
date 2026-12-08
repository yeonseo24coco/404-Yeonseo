"""디버니의 Stack Overflow 검색(Stack Exchange API). 실제 네트워크 대신 가짜 응답으로 시험한다."""

import pytest

from app.agent import stackoverflow as so
from app.agent.tools import run_tool, tools_for
from app.config import get_settings
from tests.test_agent import chat, fake, reply, settings, text, tool  # noqa: F401  (fixtures)


class FakeResponse:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status
        self.headers = {"content-type": "application/json; charset=utf-8"}

    def json(self):
        return self.data


SEARCH = {
    "items": [{
        "question_id": 41391392, "title": "BindingException: Invalid bound statement (not found) &amp; mapper",
        "link": "https://stackoverflow.com/questions/41391392/x", "score": 3, "answer_count": 2,
        "accepted_answer_id": 41441077, "tags": ["java", "mybatis"], "owner": {"display_name": "A.P"},
    }],
    "quota_remaining": 299,
}
QUESTION = {"items": [{"title": "BindingException", "link": "https://stackoverflow.com/questions/41391392/x",
                       "content_license": "CC BY-SA 3.0", "body": "<p>Mapper XML not found</p>"}]}
ANSWERS = {"items": [
    {"answer_id": 2, "score": 10, "is_accepted": False, "owner": {"display_name": "Popular"}, "body": "<p>other</p>"},
    {"answer_id": 1, "score": 0, "is_accepted": True, "owner": {"display_name": "Girish"},
     "body": "<p>Set <code>mybatis.mapper-locations</code>:</p><pre><code>mybatis.mapper-locations=classpath:mapper/*.xml\n</code></pre>"},
]}


@pytest.fixture
def api(monkeypatch):
    """httpx.get 을 가짜로 바꾸고, 부른 기록을 남긴다. 캐시·backoff 도 매번 비운다."""
    calls = []
    so._cache.clear()
    monkeypatch.setattr(so, "_backoff_until", 0.0)

    def fake_get(url, params=None, **kw):
        calls.append((url, dict(params or {})))
        if url.endswith("/search/advanced"):
            return FakeResponse(SEARCH)
        if url.endswith("/answers"):
            return FakeResponse(ANSWERS)
        return FakeResponse(QUESTION)

    monkeypatch.setattr(so.httpx, "get", fake_get)
    return calls


def test_search_tool_lists_questions_and_masks_query(api):
    out = run_tool(None, "search_stackoverflow", {"query": "Invalid bound statement password=hunter2"}, 1)
    assert not out.is_error
    assert "[SO 41391392] BindingException: Invalid bound statement (not found) & mapper" in out.content
    assert "채택 답변 있음" in out.content and "https://stackoverflow.com/questions/41391392/x" in out.content
    url, params = api[0]
    assert params["site"] == "stackoverflow" and "hunter2" not in params["q"]
    assert out.ui["label"].startswith("Stack Overflow 검색:")


def test_search_is_cached(api):
    run_tool(None, "search_stackoverflow", {"query": "mybatis mapper"}, 1)
    run_tool(None, "search_stackoverflow", {"query": "mybatis mapper"}, 1)
    assert len(api) == 1


def test_answers_put_accepted_first_with_author_and_license(api):
    out = run_tool(None, "get_stackoverflow_answers", {"question_id": 41391392}, 1)
    body = out.content
    assert "CC BY-SA 3.0" in body
    assert body.index("채택된 답변") < body.index("Popular")
    assert "작성자 Girish" in body and "https://stackoverflow.com/a/1" in body
    assert "```\nmybatis.mapper-locations=classpath:mapper/*.xml\n```" in body
    assert "`mybatis.mapper-locations`" in body


def test_throttle_and_backoff_are_reported(monkeypatch, api):
    monkeypatch.setattr(so.httpx, "get", lambda *a, **k: FakeResponse(
        {"error_id": 502, "error_name": "throttle_violation", "error_message": "too many"}, 400))
    out = run_tool(None, "search_stackoverflow", {"query": "abc def"}, 1)
    assert out.is_error and "300회" in out.content

    monkeypatch.setattr(so.httpx, "get", lambda *a, **k: FakeResponse({"items": [], "backoff": 30}))
    run_tool(None, "search_stackoverflow", {"query": "first query"}, 1)
    out = run_tool(None, "search_stackoverflow", {"query": "second query"}, 1)
    assert out.is_error and "조금 뒤" in out.content


def test_network_error_is_a_tool_error(monkeypatch, api):
    def boom(*a, **k):
        raise so.httpx.ConnectError("down")

    monkeypatch.setattr(so.httpx, "get", boom)
    out = run_tool(None, "search_stackoverflow", {"query": "abc def"}, 1)
    assert out.is_error and "연결하지 못했어요" in out.content


def test_api_key_is_sent_when_configured(monkeypatch, api):
    monkeypatch.setattr(get_settings(), "stackexchange_key", "app-key-123")
    run_tool(None, "search_stackoverflow", {"query": "abc def"}, 1)
    assert api[0][1]["key"] == "app-key-123"


def test_tools_can_be_turned_off(monkeypatch):
    s = get_settings()
    assert {"search_stackoverflow", "get_stackoverflow_answers"} <= {t["name"] for t in tools_for(s)}
    monkeypatch.setattr(s, "agent_stackoverflow", False)
    assert not {"search_stackoverflow", "get_stackoverflow_answers"} & {t["name"] for t in tools_for(s)}


def test_chat_flow_falls_back_to_stackoverflow(auth_client, fake, api):
    client = fake(
        reply(tool("t1", "search_entries", {"query": "Invalid bound statement"})),
        reply(text("내 기록에는 없어요. "), tool("t2", "search_stackoverflow", {"query": "Invalid bound statement mybatis"})),
        reply(tool("t3", "get_stackoverflow_answers", {"question_id": 41391392})),
        reply(text("[BindingException](https://stackoverflow.com/questions/41391392/x) · 작성자 Girish")),
    )
    events = chat(auth_client, "Invalid bound statement 나요")
    labels = [e["label"] for e in events if e["type"] == "tool"]
    assert labels[1].startswith("Stack Overflow 검색") and labels[2].startswith("Stack Overflow 답변")
    assert events[-1]["type"] == "done" and "Girish" in events[-1]["html"]
    assert len(client.calls) == 4
