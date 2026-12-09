"""첫 화면(검색 + 한눈에)과 한 번에 찾기, 오늘 디버니 사용량(기능별)."""

from datetime import UTC, datetime

from app.agent.models import AgentUsage
from app.agent.usage import TokenUsage, record_usage, today_usage
from app.models import Approach, ApproachSuggestion, InterviewQuestion, NewsItem, NewsSource, StudyTerm, YtChannel, YtVideo


def seed(client, db):
    e = client.post("/api/entries", json={"title": "Connection refused on port 5433", "tags": ["docker", "postgres"],
                                          "status": "unresolved", "cause": "컨테이너가 안 떠 있었다."}).json()["id"]
    client.post("/api/entries", json={"title": "403 CSRF 토큰", "tags": ["docker"], "status": "resolved"})
    ch = YtChannel(channel_id="UCYO_jab_esuFRV4b17AJtAw", name="3Blue1Brown")
    db.add(ch)
    db.flush()
    db.add(YtVideo(video_id="v1", channel_id=ch.id, title="Transformers explained", url="https://youtu.be/v1",
                   published_at=datetime.now(UTC), state="ok", summarized_at=datetime.now(UTC),
                   summary={"points": ["attention이 핵심이다"], "terms": ["attention"]}))
    src = NewsSource(name="Anthropic", company="Anthropic", url="https://ex.com/f")
    db.add(src)
    db.flush()
    db.add(NewsItem(source_id=src.id, guid="g", title="New attention API", url="https://ex.com/n", state="ok",
                    summary={"points": ["attention 옵션 추가"]}))
    db.add(StudyTerm(name="attention", explain="어디에 집중할지 정하는 방법"))
    db.add(Approach(title="포트부터 확인한다", definition="Connection refused면 포트와 컨테이너부터 본다"))
    db.add(ApproachSuggestion(data={"title": "x", "entry_ids": []}))
    db.add(InterviewQuestion(question="격리 수준?", category="tech", answer="Read committed는…"))
    db.add(InterviewQuestion(question="자기소개", category="personal"))
    db.commit()
    return e


def test_home_stats_recent_and_usage(auth_client, db):
    seed(auth_client, db)
    record_usage(db, None, "claude-haiku-5-5", TokenUsage(input_tokens=20000, output_tokens=300), "study")
    record_usage(db, None, "claude-haiku-5-5", TokenUsage(input_tokens=1000, output_tokens=500), "grade")
    record_usage(db, None, "claude-haiku-5-5", TokenUsage(input_tokens=10, output_tokens=10))
    page = auth_client.get("/").text
    assert "무엇이 막혔나요?" in page and 'action="/search"' in page and "data-ask-debunny" in page
    assert "data-buddy" in page and 'class="m-lids"' in page and "m-ear-l" in page  # 움직이는 디버니
    import html, json, re
    lines = json.loads(html.unescape(re.search(r"data-lines='([^']*)'", page).group(1)))
    assert lines[0].startswith("오늘은 어떤 오류야?")
    assert "볼 영상이 1개 있어 📺" in lines and "내가 찾은 방식 1개, 봐 줄래?" in lines
    assert any(x.startswith("오늘 나는 3번 일했어") for x in lines)
    assert 'href="/entries?tag=docker"' in page  # 많이 쓴 태그
    assert '<div class="big">2</div>' in page and "미해결 1" in page  # 기록
    assert "안 읽은 소식 1" in page and "1<small>/2</small>" in page  # 볼 영상·면접 답
    assert "저장 대기 · 방식 1개" in page
    assert "Transformers explained" in page and "포트부터 확인한다" in page  # 최근 활동
    assert "호출 3번" in page and "입력 21,010 토큰" in page
    assert "영상 요약" in page and "답 채점" in page and "이전 기록(구분 없음)" in page

    u = today_usage(db)
    assert u.calls == 3 and u.by_feature[0][0] == "영상 요약"
    # 채팅은 기능을 안 넘겨도 대화 번호로 채팅으로 기록
    assert db.query(AgentUsage).filter_by(feature="study").count() == 1


def test_unified_search(auth_client, db):
    e = seed(auth_client, db)
    page = auth_client.get("/search", params={"q": "attention"}).text
    assert "찾은 결과 <b>3</b>건" in page  # 영상(요약)·소식·용어. 기록·방식에는 없음
    assert "AI 공부 영상" in page and "AI 소식" in page and "벤치마크 사전" in page
    assert "<mark>" in page and 'target="_blank"' in page

    page = auth_client.get("/search", params={"q": "Connection refused"}).text
    assert f'href="/entries/{e}"' in page and "문제해결 방식" in page and "포트부터 확인한다" in page
    assert "AI 소식" not in page  # 결과 없는 묶음은 안 보임

    none = auth_client.get("/search", params={"q": "없는말xyz"}).text
    assert "해당하는 게 없어요" in none and "/entries/new?title=" in none
    assert "찾을 말을 입력해 주세요" in auth_client.get("/search").text


def test_home_requires_login(client):
    res = client.get("/", follow_redirects=False)
    assert res.status_code == 303 and res.headers["location"].startswith("/login")
