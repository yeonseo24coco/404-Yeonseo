"""디버니 프로젝트 리뷰: 저장소 수집(가짜 GitHub), 규칙 점검, 리뷰 요청·근거 확인·저장, 이전 리뷰 비교, 질문 보내기."""

import base64
import json
from types import SimpleNamespace

import pytest

from app.config import get_settings
from app.models import InterviewQuestion, ProjectReview
from app.services import github_repo as gh

HX = {"HX-Request": "true"}
README = "# ticketOn\n공연 예매 플랫폼\n## 기술 스택\nSpring Boot\n## 실행 방법\n./gradlew bootRun\npassword=hunter2"
PATHS = [
    "README.md", "build.gradle", ".env.example", "src/main/resources/application.properties",
    "src/main/java/kr/co/ticketon/payment/PaymentService.java",
    "src/main/java/kr/co/ticketon/booking/SeatHoldService.java",
    "src/test/java/kr/co/ticketon/BookingTest.java", "frontend/src/assets/logo.png",
]


def b64(text):
    return {"content": base64.b64encode(text.encode()).decode()}


class FakeResp:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status

    def json(self):
        return self.data


class FakeGitHub:
    def __init__(self, missing=False, commits=None):
        self.missing, self.calls = missing, []
        self.commits = commits or ["feat: 좌석 선점", "fix: 결제 검증", "수정"]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, path, params=None):
        self.calls.append(path)
        if self.missing:
            return FakeResp({}, 404)
        if path == "/repos/me/ticketon":
            return FakeResp({"full_name": "me/ticketon", "html_url": "https://github.com/me/ticketon",
                             "private": False, "default_branch": "main", "description": "공연 예매"})
        if path.endswith("/languages"):
            return FakeResp({"Java": 7000, "JavaScript": 3000})
        if path.endswith("/readme"):
            return FakeResp(b64(README))
        if "/git/trees/" in path:
            return FakeResp({"tree": [{"type": "blob", "path": p} for p in PATHS + ["node_modules/x.js"]]})
        if path.endswith("/commits"):
            return FakeResp([{"sha": f"{i:040d}", "commit": {"message": m}} for i, m in enumerate(self.commits)])
        if "/contents/" in path:
            return FakeResp(b64("spring.datasource.password=secret123\nserver.port=8080"))
        return FakeResp({}, 404)


def review_json(**over):
    r = {
        "summary": "예매 흐름이 잘 나뉘어 있지만 테스트가 적어요.",
        "strengths": [{"title": "결제 서버 검증", "detail": "결제 서비스가 분리됨", "evidence": "src/main/java/kr/co/ticketon/payment/PaymentService.java", "mine": False},
                      {"title": "README 실행 방법", "detail": "실행 방법이 있음", "evidence": "README", "mine": False},
                      {"title": "지어낸 근거", "detail": "없는 파일", "evidence": "src/Nope.java", "mine": True}],
        "weaknesses": [{"title": "테스트 부족", "detail": "테스트 1개", "evidence": "규칙 점검: 테스트 코드", "mine": False},
                       {"title": "CI 없음", "detail": "자동 테스트 없음", "evidence": "규칙 점검: CI", "mine": False}],
        "suggestions": [{"title": "좌석 선점 동시성 테스트", "detail": "SeatHoldService 테스트", "evidence": "SeatHoldService.java",
                         "mine": True, "difficulty": "중", "impact": "동시성 버그 예방", "interview_point": "동시성 테스트 경험"}],
        "questions": [{"question": "좌석 선점이 동시에 들어오면 어떻게 막았나요?", "why": "SeatHoldService가 있음"}],
        "readme": ["아키텍처 그림 추가"],
        "resolved_previous": [],
    }
    r.update(over)
    return json.dumps(r, ensure_ascii=False)


class FakeClaude:
    def __init__(self, text):
        self.text, self.calls, self.messages = text, [], self

    def create(self, **params):
        self.calls.append(params)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=self.text)], stop_reason="end_turn",
                               usage=SimpleNamespace(input_tokens=8000, output_tokens=1500,
                                                     cache_creation_input_tokens=0, cache_read_input_tokens=0))


@pytest.fixture
def env(monkeypatch):
    gh._cache.clear()
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "test-key")
    monkeypatch.setattr(get_settings(), "agent_daily_budget_usd", 1.0)
    state = {"gh": FakeGitHub(), "claude": FakeClaude(review_json())}
    monkeypatch.setattr(gh, "_client", lambda: state["gh"])
    monkeypatch.setattr("app.routers.agent.make_client", lambda s: state["claude"])
    return state


def test_parse_repo():
    for t in ("https://github.com/me/ticketon", "github.com/me/ticketon.git", "me/ticketon", "git@github.com:me/ticketon"):
        assert gh.parse_repo(t) == "me/ticketon"
    with pytest.raises(gh.RepoError):
        gh.parse_repo("그냥 글자")


def test_fetch_and_rule_checks(env):
    s = gh.fetch("github.com/me/ticketon")
    assert "node_modules/x.js" not in s.paths
    assert s.checks["테스트 코드"] == "1개 파일" and s.checks["CI(GitHub Actions)"] is False
    assert s.checks[".env.example"] is True and s.checks["README 실행 방법"] is True
    assert s.checks["커밋 메시지 규칙"] == "2/3"
    text = gh.to_prompt_text(s)
    assert "hunter2" not in text and "secret123" not in text  # 비밀값 가림
    assert "src/main/java/kr/co/ticketon/booking/SeatHoldService.java" in text
    assert "logo.png" not in text and "자산 파일 1개 생략" in text
    gh.fetch("me/ticketon")
    assert env["gh"].calls.count("/repos/me/ticketon") == 1  # 캐시


def test_review_saves_and_verifies_evidence(auth_client, db, env):
    res = auth_client.post("/interview/review", data={"repo": "github.com/me/ticketon", "focus": "관리자·운영"}, headers=HX)
    assert res.status_code == 200
    body = res.text
    assert "결제 서버 검증" in body and "테스트 부족" in body and "좌석 선점 동시성 테스트" in body
    assert 'href="https://github.com/me/ticketon/blob/main/src/main/java/kr/co/ticketon/payment/PaymentService.java"' in body
    assert "근거 확인 안 됨" in body  # 지어낸 근거
    assert "내 담당" in body and 'id="rv-history" hx-swap-oob="true"' in body

    params = env["claude"].calls[0]
    assert params["output_config"]["format"]["type"] == "json_schema"
    assert "내 담당 영역: 관리자·운영" in params["messages"][0]["content"]
    assert "secret123" not in params["messages"][0]["content"]

    row = db.query(ProjectReview).one()
    assert row.repo == "me/ticketon" and row.result["meta"]["branch"] == "main"
    items = {i["title"]: i["verified"] for i in row.result["strengths"] + row.result["suggestions"]}
    assert items == {"결제 서버 검증": True, "README 실행 방법": True, "지어낸 근거": False, "좌석 선점 동시성 테스트": True}

    page = auth_client.get("/interview/review").text
    assert "🔍 프로젝트 리뷰" in page and "ticketon" in page


def test_shortened_path_evidence_resolves_to_full_path(env):
    from app.agent.project_review import Item, Review, verify_evidence
    snap = gh.fetch("me/ticketon")
    r = Review(summary="s", strengths=[
        Item(title="a", evidence="booking/SeatHoldService.java, README"),
        Item(title="b", evidence="kr/co/ticketon/payment"),
        Item(title="c", evidence="그냥 느낌"),
    ])
    verify_evidence(r, snap)
    a, b, c = r.strengths
    assert a.verified and a.path == "src/main/java/kr/co/ticketon/booking/SeatHoldService.java"
    assert b.verified and b.path == ""  # 폴더는 확인만, 링크 없음
    assert not c.verified


def test_second_review_compares_with_previous(auth_client, db, env):
    auth_client.post("/interview/review", data={"repo": "me/ticketon"}, headers=HX)
    gh._cache.clear()
    env["claude"] = FakeClaude(review_json(resolved_previous=["CI 없음", "목록에 없던 것"]))
    res = auth_client.post("/interview/review", data={"repo": "me/ticketon"}, headers=HX)
    assert "이전 리뷰" in res.text and "아쉬운 점 1개 해결" in res.text and "✓ CI 없음" in res.text
    sent = env["claude"].calls[0]["messages"][0]["content"]
    assert "이전 리뷰의 아쉬운 점" in sent and "- 테스트 부족" in sent
    assert db.query(ProjectReview).count() == 2


def test_add_question_to_notes(auth_client, db, env):
    auth_client.post("/interview/review", data={"repo": "me/ticketon"}, headers=HX)
    row = db.query(ProjectReview).one()
    res = auth_client.post(f"/interview/review/{row.id}/question", data={"index": 0}, headers=HX)
    assert "질문 답변 노트에 추가됨" in res.text
    auth_client.post(f"/interview/review/{row.id}/question", data={"index": 0}, headers=HX)  # 두 번 눌러도 하나
    q = db.query(InterviewQuestion).one()
    assert q.question == "좌석 선점이 동시에 들어오면 어떻게 막았나요?" and q.source == "프로젝트 리뷰" and q.topic == "ticketon"
    assert auth_client.post(f"/interview/review/{row.id}/question", data={"index": 9}).status_code == 404
    assert "질문 답변 노트에 있음" in auth_client.get(f"/interview/review?id={row.id}").text


def test_errors(auth_client, db, env, monkeypatch):
    env["gh"] = FakeGitHub(missing=True)
    res = auth_client.post("/interview/review", data={"repo": "me/private"}, headers=HX)
    assert "GITHUB_TOKEN" in res.text
    res = auth_client.post("/interview/review", data={"repo": "아무말"}, headers=HX)
    assert "주소를 알아볼 수 없어요" in res.text

    env["gh"] = FakeGitHub()
    env["claude"] = FakeClaude("{broken")
    res = auth_client.post("/interview/review", data={"repo": "me/ticketon"}, headers=HX)
    assert "리뷰 결과를 읽지 못했어요" in res.text
    monkeypatch.setattr(get_settings(), "agent_daily_budget_usd", 0.0)
    res = auth_client.post("/interview/review", data={"repo": "me/ticketon"}, headers=HX)
    assert "오늘 예산" in res.text
    assert db.query(ProjectReview).count() == 0
