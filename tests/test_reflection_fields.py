"""시도한 것 / 재발 방지 / 배운 점 / 내 역할 칸."""

import json

from app.mcp_server import YeonseoApi, add_solution_impl, create_entry_impl, get_entry_impl
from app.services.markdown_io import entry_to_markdown, parse_markdown

NEW = {
    "attempts": "포트 문제? → netstat 확인, 아님 → 컨테이너 꺼짐? → docker ps, 맞음",
    "prevention": "엔티티를 바꿀 때 ALTER SQL을 같이 공유하기로 함",
    "lessons": "프레임워크 기본 동작을 알아야 원인이 보인다",
    "my_role": "원인 특정은 내가, axios 수정은 팀원이",
}


def _create(client, **kw):
    res = client.post("/api/entries", json={"title": "회고 테스트", **kw})
    assert res.status_code == 201, res.text
    return res.json()


def test_api_round_trip_and_defaults(auth_client):
    e = _create(auth_client, **NEW)
    for k, v in NEW.items():
        assert e[k] == v
    empty = _create(auth_client)
    assert all(empty[k] == "" for k in NEW)


def test_new_fields_are_searchable(auth_client):
    _create(auth_client, **NEW)
    for q in ("netstat", "ALTER SQL", "기본 동작", "axios 수정"):
        items = auth_client.get("/api/entries", params={"q": q}).json()["items"]
        assert [i["entry"]["title"] for i in items] == ["회고 테스트"], q
    snippet = auth_client.get("/api/entries", params={"q": "netstat"}).json()["items"][0]["snippet_html"]
    assert "<mark>netstat</mark>" in snippet


def test_form_saves_and_detail_shows_sections(auth_client):
    res = auth_client.post("/entries/new", data={"title": "폼 회고", **NEW}, follow_redirects=False)
    url = res.headers["location"]
    page = auth_client.get(url).text
    for label in ("시도한 것", "재발 방지", "배운 점", "내 역할"):
        assert f"<h2>{label}</h2>" in page
    assert 'class="reflect-view"' in page
    edit = auth_client.get(url + "/edit").text
    assert '<details class="reflect" open>' in edit and NEW["lessons"] in edit


def test_form_reflect_group_closed_when_empty(auth_client):
    page = auth_client.get("/entries/new").text
    assert '<details class="reflect" >' in page or '<details class="reflect">' in page
    assert 'name="attempts"' in page and 'name="my_role"' in page


def test_detail_hides_empty_sections(auth_client):
    e = _create(auth_client, symptom="증상만")
    page = auth_client.get(f"/entries/{e['id']}").text
    assert "<h2>시도한 것</h2>" not in page and 'class="reflect-view"' not in page


def test_preview_includes_new_fields(auth_client):
    html = auth_client.post("/entries/preview", data={"title": "x", **NEW}).text
    assert "<h2>시도한 것</h2>" in html and "<h2>내 역할</h2>" in html


def test_markdown_export_import_round_trip(auth_client, db):
    from app.services.entries import get_entry

    e = _create(auth_client, solution="재시작", **NEW)
    md = entry_to_markdown(get_entry(db, e["id"]))
    order = [md.index(f"## {h}") for h in ("시도한 것", "원인", "해결", "재발 방지", "배운 점", "내 역할") if f"## {h}" in md]
    assert order == sorted(order)
    parsed = parse_markdown(md, fallback_title="x")
    for k, v in NEW.items():
        assert getattr(parsed, k) == v
    assert parsed.unmatched_sections == []


def test_import_recognizes_alias_headings():
    md = "# t\n\n## 가설\nA일까?\n\n## Prevention\nCI 추가\n\n## 느낀 점\n기본 동작\n\n## 담당\n서버 설정"
    p = parse_markdown(md, fallback_title="x")
    assert (p.attempts, p.prevention, p.lessons, p.my_role) == ("A일까?", "CI 추가", "기본 동작", "서버 설정")


def test_mcp_create_get_and_add_solution_keeps_fields(auth_client):
    api = YeonseoApi(auth_client, "http://127.0.0.1:8000")
    create_entry_impl(api, title="MCP 회고", **NEW)
    text = get_entry_impl(api, 1)
    for label in ("## 시도한 것", "## 재발 방지", "## 배운 점", "## 내 역할"):
        assert label in text
    add_solution_impl(api, 1, "해결 추가")
    e = auth_client.get("/api/entries/1").json()
    assert e["solution"] == "해결 추가"
    for k, v in NEW.items():
        assert e[k] == v, k  # PUT 으로 다시 저장해도 새 칸이 지워지지 않는다


def test_debunny_draft_fills_new_fields(auth_client, monkeypatch):
    from tests.test_agent import FakeClient, reply, text, tool

    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "anthropic_api_key", "test")
    client = FakeClient(reply(tool("d", "draft_entry", {"title": "초안", **NEW})), reply(text("초안을 만들었어요.")))
    monkeypatch.setattr("app.routers.agent.make_client", lambda s: client)
    res = auth_client.post("/api/agent/chat", json={"message": "기록해줘"})
    events = [json.loads(p[6:]) for p in res.text.split("\n\n") if p.startswith("data: ")]
    draft = next(e for e in events if e["type"] == "draft")["draft"]
    assert draft["attempts"] == NEW["attempts"]
    draft_tool = next(t for t in client.calls[0]["tools"] if t["name"] == "draft_entry")
    assert {"attempts", "prevention", "lessons", "my_role"} <= set(draft_tool["input_schema"]["properties"])
    saved = auth_client.post(f"/api/agent/drafts/{draft['id']}/save").json()
    entry = auth_client.get(f"/api/entries/{saved['entry_id']}").json()
    assert entry["prevention"] == NEW["prevention"] and entry["my_role"] == NEW["my_role"]
