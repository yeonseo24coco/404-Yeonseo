"""디버니 모의 면접(4-B): 면접관 모드, 대표 사례 도구, 피드백 저장, 면접 노트 화면."""

from sqlalchemy import select

from app.agent.models import AgentConversation
from app.models import InterviewCard, InterviewPractice
from tests.test_agent import chat, fake, reply, settings, text, tool  # noqa: F401  (fixtures)

RATINGS = {"evidence": "good", "specificity": "good", "role": "improve", "result": "improve"}


def make_case(client, title="관리자 요청 403", project="ticketOn", star=True, **fields):
    eid = client.post("/api/entries", json={
        "title": title, "project": project, "status": "resolved",
        "cause": "CSRF 쿠키가 지워짐", "solution": "세션 전략 변경", **fields}).json()["id"]
    if star:
        client.post(f"/entries/{eid}/star", data={"next": "/interview"})
    return eid


def test_interview_mode_uses_interviewer_prompt_and_tools(auth_client, fake, db):
    eid = make_case(auth_client)
    client = fake(reply(text("질문 1/3 ...")))
    chat(auth_client, "모의 면접 시작할게요.", mode="interview", interview_project="ticketOn")
    params = client.calls[0]
    assert "면접관" in params["system"]
    assert {t["name"] for t in params["tools"]} == {"list_interview_cases", "get_interview_case", "save_practice"}
    first = params["messages"][0]["content"][-1]["text"]
    assert "(면접 연습 범위: 프로젝트 'ticketOn'의 대표 사례)" in first

    conv = db.scalar(select(AgentConversation))
    assert conv.mode == "interview" and conv.scope == {"project": "ticketOn"} and conv.title == "모의 면접"
    # 화면에는 범위 안내가 보이지 않음
    item = auth_client.get("/api/agent/conversations/latest").json()
    assert item["conversation"]["mode"] == "interview"
    assert item["items"][0]["text"] == "모의 면접 시작할게요."
    assert eid


def test_single_case_scope(auth_client, fake):
    eid = make_case(auth_client)
    client = fake(reply(text("질문 1/3")))
    chat(auth_client, "모의 면접 시작할게요.", mode="interview", interview_entry_id=eid)
    assert f"대표 사례 {eid}번 하나로 질문 3개" in client.calls[0]["messages"][0]["content"][-1]["text"]


def test_chat_mode_is_unchanged(auth_client, fake):
    client = fake(reply(text("네")))
    chat(auth_client, "안녕")
    names = {t["name"] for t in client.calls[0]["tools"]}
    assert "save_practice" not in names and "search_entries" in names
    assert "면접관" not in client.calls[0]["system"]


def test_full_round_saves_feedback_and_counts_practice(auth_client, fake, db):
    eid = make_case(auth_client, my_role="관리자 기능 담당")
    make_case(auth_client, title="별 안 단 기록", star=False)
    fake(
        reply(tool("t1", "list_interview_cases", {"project": "ticketOn"})),
        reply(tool("t2", "get_interview_case", {"entry_id": eid})),
        reply(text("질문 1/3 가장 기억에 남는 트러블슈팅은?")),
    )
    events = chat(auth_client, "모의 면접 시작할게요.", mode="interview", interview_project="ticketOn")
    labels = [e["label"] for e in events if e["type"] == "tool"]
    assert labels[0] == "대표 사례 1건 불러옴 · ticketOn" and labels[1] == f"사례 읽는 중: No.{eid:03d}"
    conv_id = events[0]["id"]

    client = fake(
        reply(tool("t3", "save_practice", {
            "entry_id": eid, "question_no": 1, "question": "가장 기억에 남는 트러블슈팅은?",
            "ratings": RATINGS, "strengths": ["원인을 정확히 말함"], "improvements": ["'저는 ~을 맡았고'로 시작해 보세요"]})),
        reply(text("좋아요. 질문 2/3 ...")),
    )
    events = chat(auth_client, "쿠키가 지워져서 403이 났고...", conversation_id=conv_id)
    card = next(e for e in events if e["type"] == "practice")["practice"]
    assert card["question_no"] == 1 and card["total"] == 3
    assert [r["value"] for r in card["ratings"]] == ["good", "good", "improve", "improve"]
    assert card["improvements"] == ["'저는 ~을 맡았고'로 시작해 보세요"]
    # 도구 결과는 이 대화의 기록 내용을 다시 보내지 않음(사례 내용은 get_interview_case에서)
    assert client.calls[0]["system"].startswith("당신은 '디버니'입니다. 지금은")

    row = db.scalar(select(InterviewPractice))
    assert row.entry_id == eid and row.conversation_id == conv_id and row.ratings == RATINGS
    db.expire_all()
    assert db.get(InterviewCard, eid).practice_count == 1

    latest = auth_client.get("/api/agent/conversations/latest").json()
    assert latest["practices"][0]["question"] == "가장 기억에 남는 트러블슈팅은?"

    page = auth_client.get("/interview").text
    assert "지난 모의 면접" in page and "본인 역할 보완" in page and "결과 보완" in page


def test_case_tools_only_accept_starred_entries(auth_client, fake):
    other = make_case(auth_client, title="별 없음", star=False)
    fake(reply(tool("t1", "get_interview_case", {"entry_id": other})), reply(text("죄송해요")))
    events = chat(auth_client, "시작", mode="interview")
    assert events[-1]["type"] == "done"

    from app.agent.tools import run_tool
    from app.db import SessionLocal
    with SessionLocal() as s:
        out = run_tool(s, "save_practice", {"entry_id": other, "question_no": 1, "question": "q",
                                            "ratings": RATINGS}, 1, "interview")
        assert out.is_error
        out = run_tool(s, "search_entries", {"query": "x"}, 1, "interview")
        assert out.is_error and "알 수 없는 도구" in out.content
        out = run_tool(s, "save_practice", {"entry_id": 1}, 1, "chat")
        assert out.is_error


def test_no_starred_cases_message(auth_client, fake):
    from app.agent.tools import run_tool
    from app.db import SessionLocal
    with SessionLocal() as s:
        out = run_tool(s, "list_interview_cases", {}, 1, "interview")
    assert "대표 사례가 없습니다" in out.content


def test_interview_page_has_start_buttons(auth_client):
    eid = make_case(auth_client)
    page = auth_client.get(f"/interview?project=ticketOn&entry={eid}").text
    assert 'data-interview-start' in page and 'data-project="ticketOn"' in page
    assert f'data-entry-id="{eid}"' in page
    assert "면접 연습" in auth_client.get("/").text  # 채팅 빠른 버튼
