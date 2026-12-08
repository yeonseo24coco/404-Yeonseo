"""디버니에 .md 문서 올리기: 문서 블록 전송, 비밀값 가림, 화면 표시, 여러 초안, 입력 제한."""

from sqlalchemy import select

from app.agent.loop import document_block, document_name
from app.agent.models import AgentConversation, AgentDraft
from tests.test_agent import chat, fake, reply, settings, text, tool  # noqa: F401  (fixtures)

DOC = """# event_review 트러블슈팅

## 1. API가 한글 tool 속성 키를 거부
- 증상: 한글 키를 쓰면 거부 (^[a-zA-Z0-9_.-]{1,64}$)
- 조치: KEY_MAP 으로 영문 키 변환

## 2. 가상환경
- 다른 폴더 venv 사용 (DB_PASSWORD=hunter2)
"""


def test_document_block_roundtrip():
    block = document_block('trouble"shooting.md', "본문")
    assert block.startswith('<document name="trouble\'shooting.md">\n본문')
    assert document_name(block) == "trouble'shooting.md"
    assert document_name("그냥 메시지") is None


def test_document_is_sent_before_question_and_masked(auth_client, fake, db):
    client = fake(reply(text("읽었어요")))
    events = chat(auth_client, "크리티컬한 것만 초안으로", documents=[{"name": "TROUBLESHOOTING.md", "text": DOC}])
    masked = next(e for e in events if e["type"] == "masked")
    assert "비밀번호" in masked["summary"]

    content = client.calls[0]["messages"][0]["content"]
    assert content[0]["text"].startswith('<document name="TROUBLESHOOTING.md">')
    assert "KEY_MAP" in content[0]["text"] and "hunter2" not in content[0]["text"]
    assert content[-1]["text"] == "크리티컬한 것만 초안으로"
    # 시스템 프롬프트에 문서 등록 규칙
    assert "크리티컬한 항목만" in client.calls[0]["system"]

    conv = db.scalar(select(AgentConversation))
    assert conv.title == "크리티컬한 것만 초안으로"
    item = auth_client.get("/api/agent/conversations/latest").json()["items"][0]
    assert item == {"role": "user", "text": "크리티컬한 것만 초안으로", "image_ids": [], "documents": ["TROUBLESHOOTING.md"]}


def test_document_only_message(auth_client, fake, db):
    client = fake(reply(text("어떤 걸 할까요?")))
    chat(auth_client, "", documents=[{"name": "a.md", "text": "# 내용"}])
    assert client.calls[0]["messages"][0]["content"][-1]["text"] == "(문서만 보냈어요)"
    assert db.scalar(select(AgentConversation)).title == "📄 a.md"
    item = auth_client.get("/api/agent/conversations/latest").json()["items"][0]
    assert item["text"] == "" and item["documents"] == ["a.md"]


def test_many_drafts_in_one_response(auth_client, fake, db):
    fake(
        reply(
            tool("d1", "draft_entry", {"title": "API가 한글 tool 속성 키를 거부", "project": "event_review",
                                       "error_message": "^[a-zA-Z0-9_.-]{1,64}$"}),
            tool("d2", "draft_entry", {"title": "두 번째 크리티컬", "project": "event_review"}),
        ),
        reply(text("2개 중 2개를 골랐어요.")),
    )
    events = chat(auth_client, "초안 만들어줘", documents=[{"name": "t.md", "text": DOC}])
    drafts = [e for e in events if e["type"] == "draft"]
    assert len(drafts) == 2
    assert db.query(AgentDraft).count() == 2


def test_document_limits(auth_client, fake):
    fake()
    too_many = [{"name": f"{i}.md", "text": "x"} for i in range(3)]
    assert auth_client.post("/api/agent/chat", json={"message": "hi", "documents": too_many}).status_code == 422
    big = [{"name": "big.md", "text": "가" * 200_001}]
    assert auth_client.post("/api/agent/chat", json={"message": "hi", "documents": big}).status_code == 422
    empty = [{"name": "e.md", "text": ""}]
    assert auth_client.post("/api/agent/chat", json={"message": "hi", "documents": empty}).status_code == 422


def test_entry_form_offers_md_import(auth_client):
    page = auth_client.get("/entries/new").text
    assert "data-md-import" in page and ".md 파일로 등록" in page
    assert ".md로 등록" in page  # 채팅 빠른 버튼
