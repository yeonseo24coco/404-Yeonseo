"""질문 답변 노트 채점: 구조화 출력 요청, 결과 저장·표시, 인용 검증, 예산·오류, 고친 뒤 '예전 점수'."""

import json
from types import SimpleNamespace

import anthropic
import pytest

from app.agent.models import AgentUsage
from app.config import get_settings
from app.services import questions as qs

HX = {"HX-Request": "true"}
ANSWER = "트랜잭션은 쪼갤 수 없는 작업 단위입니다. 저는 어릴 때부터 컴퓨터를 좋아했습니다. 격리성은 데이터를 암호화하는 것입니다."


def grade_json(**over):
    g = {
        "score": 72, "level": "보통", "summary": "핵심은 맞지만 격리성 설명이 틀렸어요.",
        "wrong": [{"quote": "격리성은 데이터를 암호화하는 것입니다", "fix": "동시에 실행되는 트랜잭션이 서로 간섭하지 않게 하는 성질"},
                  {"quote": "답에 없는 문장", "fix": "무시돼야 함"}],
        "missing": ["ACID 네 가지", "커밋·롤백"],
        "unnecessary": [{"quote": "저는 어릴 때부터 컴퓨터를 좋아했습니다", "why": "질문과 관계없음"}],
        "tips": ["ACID를 한 줄씩 말해 보세요"],
        "better": "트랜잭션은 더 쪼갤 수 없는 작업 단위로, ACID를 보장합니다.",
    }
    g.update(over)
    return json.dumps(g, ensure_ascii=False)


class FakeGrader:
    def __init__(self, text=None, stop="end_turn", exc=None):
        self.text, self.stop, self.exc = text or grade_json(), stop, exc
        self.calls = []
        self.messages = self

    def create(self, **params):
        self.calls.append(params)
        if self.exc:
            raise self.exc
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=self.text)], stop_reason=self.stop,
            usage=SimpleNamespace(input_tokens=900, output_tokens=400, cache_creation_input_tokens=0, cache_read_input_tokens=0),
        )


@pytest.fixture
def grader(monkeypatch):
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "test-key")
    monkeypatch.setattr(get_settings(), "agent_daily_budget_usd", 1.0)

    def install(fake):
        monkeypatch.setattr("app.routers.agent.make_client", lambda s: fake)
        return fake
    return install


def test_grade_saves_and_renders(auth_client, db, grader):
    q = qs.create(db, "tech", "트랜잭션에 대해 설명해 주세요.", "DB", note="ACID")
    fake = grader(FakeGrader())
    res = auth_client.post(f"/interview/questions/{q.id}/grade", data={"answer": ANSWER}, headers=HX)
    assert res.status_code == 200

    params = fake.calls[0]
    assert params["output_config"]["format"]["type"] == "json_schema"
    assert "<answer>" in params["messages"][0]["content"] and "category: tech" in params["messages"][0]["content"]
    assert "temperature" not in params

    body = res.text
    assert "72<small>점</small>" in body and "보통" in body
    assert "격리성은 데이터를 암호화하는 것입니다" in body and "답에 없는 문장" not in body  # 답에 없는 인용은 버림
    assert "ACID 네 가지" in body and "저는 어릴 때부터 컴퓨터를 좋아했습니다" in body
    assert f'id="q-{q.id}-score" hx-swap-oob="true"' in body and "72점" in body

    db.refresh(q)
    assert q.answer == ANSWER and q.status == "draft"  # 채점 전에 답부터 저장
    assert q.grade["score"] == 72 and q.graded_answer == ANSWER
    assert db.query(AgentUsage).count() == 1

    # 카드를 다시 그려도 결과가 남아 있고, 답을 고치면 '예전 점수'로 표시
    page = auth_client.get("/interview/questions").text
    assert "72점" in page and "다시 채점" in page
    saved = auth_client.post(f"/interview/questions/{q.id}/answer", data={"answer": ANSWER + " 추가"}, headers=HX).text
    assert "stale" in saved


def test_personal_question_never_has_wrong(auth_client, db, grader):
    q = qs.create(db, "personal", "왜 백엔드를 선택했나요?")
    fake = grader(FakeGrader())
    auth_client.post(f"/interview/questions/{q.id}/grade", data={"answer": ANSWER}, headers=HX)
    db.refresh(q)
    assert q.grade["wrong"] == []  # 인성 질문은 사실 판정을 하지 않음
    assert "category: personal" in fake.calls[0]["messages"][0]["content"]


def test_errors_are_shown_in_the_panel(auth_client, db, grader, monkeypatch):
    q = qs.create(db, "tech", "인덱스란?")
    grader(FakeGrader())
    res = auth_client.post(f"/interview/questions/{q.id}/grade", data={"answer": "   "}, headers=HX)
    assert "먼저 답을 써 주세요." in res.text

    grader(FakeGrader(text="{not json"))
    res = auth_client.post(f"/interview/questions/{q.id}/grade", data={"answer": "B-Tree 자료구조"}, headers=HX)
    assert "채점 결과를 읽지 못했어요" in res.text

    grader(FakeGrader(exc=anthropic.APIConnectionError(request=None)))
    res = auth_client.post(f"/interview/questions/{q.id}/grade", data={"answer": "B-Tree 자료구조"}, headers=HX)
    assert "채점 요청이 실패했어요" in res.text

    monkeypatch.setattr(get_settings(), "agent_daily_budget_usd", 0.0)
    grader(FakeGrader())
    res = auth_client.post(f"/interview/questions/{q.id}/grade", data={"answer": "B-Tree 자료구조"}, headers=HX)
    assert "오늘 예산" in res.text
    db.refresh(q)
    assert q.grade is None


def test_no_api_key(auth_client, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    q = qs.create(db, "tech", "인덱스란?")
    res = auth_client.post(f"/interview/questions/{q.id}/grade", data={"answer": "B-Tree"}, headers=HX)
    assert "ANTHROPIC_API_KEY" in res.text


def test_secret_in_answer_is_masked(auth_client, db, grader):
    q = qs.create(db, "tech", "DB 접속 설정은?")
    fake = grader(FakeGrader(text=grade_json(wrong=[], unnecessary=[])))
    auth_client.post(f"/interview/questions/{q.id}/grade", data={"answer": "spring.datasource.password=hunter2 로 설정"}, headers=HX)
    assert "hunter2" not in fake.calls[0]["messages"][0]["content"]
