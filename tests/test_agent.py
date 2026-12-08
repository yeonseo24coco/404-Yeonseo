"""디버니 에이전트 테스트. 실제 Claude API 대신 가짜 클라이언트를 써서 비용 0으로 시험한다."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import anthropic
import pytest
from sqlalchemy import func, select

from app.agent.masking import mask_secrets
from app.agent.models import AgentConversation, AgentDraft, AgentMessage, AgentUsage
from app.agent.usage import TokenUsage, estimate_cost, spent_today
from app.config import get_settings
from app.models import Entry


# ---------- 가짜 Claude ----------


class Block(SimpleNamespace):
    def to_dict(self):
        return dict(vars(self))


def text(t):
    return Block(type="text", text=t)


def tool(tool_id, name, inp):
    return Block(type="tool_use", id=tool_id, name=name, input=inp)


def reply(*blocks, stop=None, usage=(1000, 200, 0, 0)):
    stop = stop or ("tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn")
    return SimpleNamespace(
        content=list(blocks),
        stop_reason=stop,
        usage=SimpleNamespace(
            input_tokens=usage[0], output_tokens=usage[1],
            cache_creation_input_tokens=usage[2], cache_read_input_tokens=usage[3],
        ),
    )


class FakeStream:
    def __init__(self, message, raise_value_error=False):
        self.message, self.raise_value_error = message, raise_value_error

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        if self.raise_value_error:
            raise ValueError("bad tool json")
        for b in self.message.content:
            if b.type == "text":
                yield SimpleNamespace(type="text", text=b.text)

    def get_final_message(self):
        return self.message


class FakeClient:
    def __init__(self, *script):
        self.script = list(script)
        self.calls: list[dict] = []
        self.messages = self

    def stream(self, **params):
        self.calls.append(json.loads(json.dumps(params, default=lambda o: o.to_dict())))
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        if item == "VALUE_ERROR":
            return FakeStream(None, raise_value_error=True)
        return FakeStream(item)


@pytest.fixture
def settings(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "anthropic_api_key", "test-key")
    monkeypatch.setattr(s, "agent_daily_budget_usd", 1.0)
    monkeypatch.setattr(s, "agent_max_tool_rounds", 8)
    return s


@pytest.fixture
def fake(monkeypatch, settings):
    holder = {}

    def install(*script):
        client = FakeClient(*script)
        monkeypatch.setattr("app.routers.agent.make_client", lambda s: client)
        holder["client"] = client
        return client

    return install


def chat(client, message, **extra):
    res = client.post("/api/agent/chat", json={"message": message, **extra})
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("text/event-stream")
    return [json.loads(p[6:]) for p in res.text.split("\n\n") if p.startswith("data: ")]


def kinds(events):
    return [e["type"] for e in events]


# ---------- 설정·상태 ----------


def test_chat_disabled_without_api_key(auth_client, monkeypatch):
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    assert auth_client.get("/api/agent/status").json()["enabled"] is False
    res = auth_client.post("/api/agent/chat", json={"message": "hi"})
    assert res.status_code == 503 and "ANTHROPIC_API_KEY" in res.json()["detail"]


def test_chat_requires_login(client):
    assert client.post("/api/agent/chat", json={"message": "hi"}).status_code == 401


def test_status_reports_model_and_budget(auth_client, settings):
    s = auth_client.get("/api/agent/status").json()
    assert s == {"enabled": True, "model": "claude-haiku-5-5", "daily_budget_usd": 1.0, "spent_today_usd": 0.0}


# ---------- 대화 흐름 ----------


def test_search_then_answer(auth_client, fake, db):
    auth_client.post("/api/entries", json={"title": "DB 연결 안 됨", "error_message": "Connection refused", "solution": "DB 켜기"})
    client = fake(
        reply(text("기록을 찾아볼게요. "), tool("t1", "search_entries", {"query": "Connection refused"})),
        reply(text("**No.001**에 같은 오류가 있어요. DB를 먼저 켜 보세요.")),
    )
    events = chat(auth_client, "Connection refused 나요")
    assert kinds(events) == ["conversation", "text", "usage", "tool", "text", "usage", "done"]
    assert events[3]["label"] == "내 기록 검색: “Connection refused” · 1건"
    assert "<strong>No.001</strong>" in events[-1]["html"]

    # 요청 형식: Haiku 5.5, 캐시, effort, 샘플링 값 없음, 도구 결과는 한 메시지로
    first, second = client.calls
    assert first["model"] == "claude-haiku-5-5"
    assert first["cache_control"] == {"type": "ephemeral"}
    assert first["output_config"] == {"effort": "medium"}
    assert "temperature" not in first and "top_p" not in first
    assert {t["name"] for t in first["tools"]} == {
        "search_entries", "get_entry", "find_related", "list_tags_projects", "draft_entry",
        "search_stackoverflow", "get_stackoverflow_answers",
    }
    assert all(t["eager_input_streaming"] for t in first["tools"])
    last = second["messages"][-1]
    assert last["role"] == "user" and last["content"][0]["type"] == "tool_result"
    assert "[1] DB 연결 안 됨" in last["content"][0]["content"]

    # DB: 대화는 덧붙이기만(사용자, 도구 요청, 도구 결과, 답) + 사용량 2건
    conv = db.scalar(select(AgentConversation))
    assert [m.role for m in conv.messages] == ["user", "assistant", "user", "assistant"]
    assert conv.title == "Connection refused 나요"
    assert db.scalar(select(func.count()).select_from(AgentUsage)) == 2


def test_conversation_continues_and_history_is_append_only(auth_client, fake, db):
    client = fake(reply(text("첫 답")), reply(text("두 번째 답")))
    conv_id = chat(auth_client, "첫 질문")[0]["id"]
    chat(auth_client, "두 번째 질문", conversation_id=conv_id)
    msgs = client.calls[1]["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "user"]
    assert msgs[1]["content"] == [{"type": "text", "text": "첫 답"}]  # 이전 응답 블록을 그대로 다시 보냄


def test_page_context_is_added(auth_client, fake):
    client = fake(reply(text("네")))
    chat(auth_client, "이거 비슷한 거 있어?", page_entry_id=7)
    assert "(사용자가 지금 보고 있는 기록: 7번)" in client.calls[0]["messages"][0]["content"][0]["text"]


# ---------- 민감정보 가리기 ----------


def test_secrets_are_masked_before_sending_and_storing(auth_client, fake, db):
    client = fake(reply(text("확인했어요")))
    events = chat(auth_client, "DB_PASSWORD=hunter2 이고 키는 sk-ant-api03-abcdefghijklmnopqrst 이에요")
    assert events[1]["type"] == "masked" and "비밀번호·시크릿" in events[1]["summary"]
    sent = client.calls[0]["messages"][0]["content"][0]["text"]
    assert "hunter2" not in sent and "abcdefghijklmnop" not in sent
    stored = json.dumps(db.scalar(select(AgentMessage)).content, ensure_ascii=False)
    assert "hunter2" not in stored and "DB_PASSWORD=***" in stored


@pytest.mark.parametrize(
    "raw, must_hide",
    [
        ("Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456", "abcdefghijklmnop"),
        ("postgresql://yeonseo:s3cretpass@127.0.0.1:5433/db", "s3cretpass"),
        ('{"api_key": "AIzaSyD-1234567890abcdef"}', "AIzaSyD-1234567890abcdef"),
        ("token y404_abcdefghijklmnop1234", "abcdefghijklmnop1234"),
        ("ghp_abcdefghijklmnopqrstuvwxyz0123456789", "abcdefghijklmnopqrstuvwx"),
        ("AKIAIOSFODNN7EXAMPLE", "IOSFODNN7EXAMPLE"),
        ("메일 me@example.com 로", "me@example.com"),
        (r"C:\Users\yeonseo\project\app.py", "yeonseo"),
        ("/home/alice/app/main.py", "alice"),
        ("-----BEGIN RSA PRIVATE KEY-----\nMIIEow\n-----END RSA PRIVATE KEY-----", "MIIEow"),
    ],
)
def test_mask_secrets_patterns(raw, must_hide):
    result = mask_secrets(raw)
    assert must_hide not in result.text and result.count >= 1


def test_mask_keeps_normal_error_text():
    text = "psycopg.OperationalError: connection failed: Connection refused (127.0.0.1:5433)"
    assert mask_secrets(text).text == text and mask_secrets(text).count == 0


# ---------- 초안과 확인 게이트 ----------

DRAFT = {
    "title": "WSL2 가상화 오류",
    "project": "404-yeonseo",
    "error_message": "가상화가 활성화되지 않은 이 컴퓨터에서는 WSL2를 시작할 수 없습니다.",
    "solution": "wsl.exe --install --no-distribution 후 재부팅",
    "tags": ["WSL", "windows", "wsl"],
    "status": "resolved",
}


def _make_draft(auth_client, fake):
    fake(reply(tool("d1", "draft_entry", DRAFT)), reply(text("초안을 만들었어요. 확인 후 저장해 주세요.")))
    events = chat(auth_client, "방금 해결한 거 기록해줘")
    return next(e for e in events if e["type"] == "draft")["draft"]


def test_draft_is_not_saved_until_user_confirms(auth_client, fake, db):
    draft = _make_draft(auth_client, fake)
    assert draft["state"] == "pending" and draft["status"] == "resolved"
    assert draft["tags"] == ["wsl", "windows"]  # 소문자·중복 정리
    assert db.scalar(select(func.count()).select_from(Entry)) == 0  # 아직 기록 없음

    res = auth_client.post(f"/api/agent/drafts/{draft['id']}/save")
    assert res.status_code == 200
    entry = auth_client.get(f"/api/entries/{res.json()['entry_id']}").json()
    assert entry["title"] == "WSL2 가상화 오류" and entry["project"] == "404-yeonseo"
    assert auth_client.post(f"/api/agent/drafts/{draft['id']}/save").status_code == 409  # 두 번 저장 안 됨

    latest = auth_client.get("/api/agent/conversations/latest").json()
    assert latest["drafts"][0]["state"] == "saved" and latest["drafts"][0]["entry_id"] == entry["id"]


def test_discard_draft_and_ownership(auth_client, fake, db, client):
    draft = _make_draft(auth_client, fake)
    assert auth_client.post(f"/api/agent/drafts/{draft['id']}/discard").json() == {"status": "discarded"}
    assert auth_client.post(f"/api/agent/drafts/{draft['id']}/save").status_code == 409
    assert db.scalar(select(func.count()).select_from(Entry)) == 0


def test_other_users_cannot_touch_drafts(auth_client, fake, db):
    from app.cli import create_user
    from fastapi.testclient import TestClient

    from app.main import app

    draft = _make_draft(auth_client, fake)
    create_user("other", "other-password-123")
    with TestClient(app) as other:
        other.post("/api/auth/login", json={"username": "other", "password": "other-password-123"})
        assert other.post(f"/api/agent/drafts/{draft['id']}/save").status_code == 404
        assert other.get("/api/agent/conversations/latest").json() == {"conversation": None}
        res = other.post("/api/agent/chat", json={"message": "x", "conversation_id": 1})
        assert "대화를 찾을 수 없어요" in res.text


def test_edit_draft_in_form_then_save(auth_client, fake, db):
    draft = _make_draft(auth_client, fake)
    page = auth_client.get(f"/entries/new?draft={draft['id']}").text
    assert "디버니가 만든 초안" in page and 'value="WSL2 가상화 오류"' in page
    assert f'name="draft_id" value="{draft["id"]}"' in page
    res = auth_client.post(
        "/entries/new",
        data={"title": "WSL2 가상화 오류 (고침)", "draft_id": str(draft["id"]), "tag_selected": ["wsl"]},
        follow_redirects=False,
    )
    assert res.status_code == 303
    d = db.get(AgentDraft, draft["id"])
    db.refresh(d)
    assert d.status == "saved" and d.entry_id == int(res.headers["location"].rsplit("/", 1)[1])


def test_invalid_tool_input_returns_error_result(auth_client, fake, db):
    client = fake(reply(tool("d1", "draft_entry", {"project": "x"})), reply(text("제목이 필요하네요.")))
    chat(auth_client, "초안 만들어줘")
    result = client.calls[1]["messages"][-1]["content"][0]
    assert result["is_error"] is True and "title" in result["content"]
    assert db.scalar(select(func.count()).select_from(AgentDraft)) == 0


# ---------- 비용·제한·오류 ----------


def test_cost_estimate_for_haiku():
    cost = estimate_cost("claude-haiku-5-5", TokenUsage(input_tokens=1_000_000, output_tokens=1_000_000))
    assert cost == Decimal("0.6")
    cached = estimate_cost("claude-haiku-5-5", TokenUsage(cache_read_tokens=1_000_000, cache_write_tokens=1_000_000))
    assert cached == Decimal("0.135")


def test_daily_budget_blocks_chat(auth_client, fake, db):
    db.add(AgentUsage(model="claude-haiku-5-5", cost_usd=Decimal("1.5"), created_at=datetime.now(UTC)))
    db.commit()
    assert spent_today(db) == Decimal("1.5")
    client = fake()
    events = chat(auth_client, "안녕")
    assert kinds(events) == ["conversation", "error"] and "예산" in events[1]["message"]
    assert client.calls == []


def test_tool_rounds_are_capped(auth_client, fake, settings, monkeypatch):
    monkeypatch.setattr(settings, "agent_max_tool_rounds", 2)
    client = fake(
        reply(tool("a", "list_tags_projects", {})),
        reply(tool("b", "list_tags_projects", {})),
        reply(text("여기까지 찾았어요.")),
    )
    events = chat(auth_client, "계속 찾아줘")
    assert events[-1]["type"] == "done"
    assert "tool_choice" not in client.calls[0] and client.calls[2]["tool_choice"] == {"type": "none"}


def test_refusal_is_reported(auth_client, fake):
    fake(reply(text(""), stop="refusal"))
    events = chat(auth_client, "x")
    assert events[-1]["type"] == "error" and "답할 수 없어요" in events[-1]["message"]


def test_truncated_tool_call_keeps_history_valid(auth_client, fake, db):
    fake(reply(tool("t1", "draft_entry", {"title": "잘"}), stop="max_tokens"))
    events = chat(auth_client, "x")
    assert events[-1]["type"] == "error"
    last = db.scalars(select(AgentMessage).order_by(AgentMessage.id.desc())).first()
    assert last.role == "user" and last.content[0]["type"] == "tool_result" and last.content[0]["is_error"]
    assert db.scalar(select(func.count()).select_from(AgentDraft)) == 0


def test_unparseable_tool_json_is_retried(auth_client, fake):
    client = fake("VALUE_ERROR", reply(text("다시 해 봤어요")))
    events = chat(auth_client, "x")
    assert "retry" in kinds(events) and events[-1]["type"] == "done"
    assert len(client.calls) == 2


def test_api_error_message(auth_client, fake):
    err = anthropic.APIConnectionError.__new__(anthropic.APIConnectionError)
    fake(err)
    events = chat(auth_client, "x")
    assert events[-1] == {"type": "error", "message": "Claude API에 연결하지 못했어요. 인터넷 연결을 확인해 주세요."}


def test_latest_conversation_display(auth_client, fake):
    fake(reply(text("찾아볼게요"), tool("t", "list_tags_projects", {})), reply(text("**끝**")))
    chat(auth_client, "질문", page_entry_id=3)
    data = auth_client.get("/api/agent/conversations/latest").json()
    assert data["items"][0] == {"role": "user", "text": "질문", "image_ids": []}  # 화면용 문맥 줄은 숨김
    assert data["items"][1]["role"] == "assistant" and "<strong>끝</strong>" in data["items"][1]["html"]
    assert len(data["items"]) == 2  # 도구 결과는 보이지 않음


def test_chat_panel_on_pages_not_on_login(auth_client):
    page = auth_client.get("/").text
    assert "data-chat-panel" in page and "agent.js" in page
    auth_client.post("/api/entries", json={"title": "a"})
    assert 'data-entry-id="1"' in auth_client.get("/entries/1").text
    auth_client.cookies.clear()  # 로그아웃 상태의 로그인 화면에는 패널이 없다
    login = auth_client.get("/login").text
    assert "data-chat-panel" not in login and "agent.js" not in login
