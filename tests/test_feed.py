"""버니 광장: 아침 브리핑(언제 만드나, 내용, 한 번만), 할 일(만들기·저절로 끝남·개수 제한), 비용 알림,
화면(새 글 표시, 끝냄/되돌리기, 역할 거르기), 7시 갱신 뒤 브리핑."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.agent.models import AgentUsage
from app.config import get_settings
from app.db import SessionLocal
from app.models import ApproachSuggestion, Entry, FeedPost, NewsItem, NewsSource, YtRun, YtVideo, YtChannel
from app.services import feed
from app.services import study as st
from app.templating import KST

HX = {"HX-Request": "true"}


def kst(hour: int, days_ago: int = 0) -> datetime:
    d = datetime.now(UTC).astimezone(KST) - timedelta(days=days_ago)
    return d.replace(hour=hour, minute=0, second=0, microsecond=0)


@pytest.fixture
def settings(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "agent_daily_budget_usd", 1.0)
    monkeypatch.setattr(s, "youtube_digest", False)
    return s


def entry(db, title="포트 충돌", days_ago=5, **f):
    e = Entry(title=title, **f)
    db.add(e)
    db.commit()
    e.updated_at = datetime.now(UTC) - timedelta(days=days_ago)
    db.commit()
    return e


def news_item(db, impact="high", status="todo"):
    src = NewsSource(name="Anthropic", company="Anthropic", kind="release_notes", url="https://ex.com/feed")
    db.add(src)
    db.flush()
    n = NewsItem(source_id=src.id, guid="g1", title="모델 지원 종료 안내", url="https://ex.com/1", state="ok", status=status,
                 published_at=datetime.now(UTC) - timedelta(hours=2),
                 summary={"impact_level": impact, "impact": "예전 모델 이름을 바꿔야 해요"})
    db.add(n)
    db.commit()
    return n


def posts(db, **where):
    db.expire_all()
    return db.query(FeedPost).filter_by(**where).all()


# ---------- 아침 브리핑 ----------


def test_brief_waits_for_seven_and_for_the_daily_run(db, settings, monkeypatch):
    assert not feed.brief_due(db, settings, kst(6))
    assert feed.brief_due(db, settings, kst(10))

    monkeypatch.setattr(settings, "youtube_digest", True)
    assert not feed.brief_due(db, settings, kst(7))  # 7시 갱신이 아직 안 돌았으면 기다린다
    assert feed.brief_due(db, settings, kst(9))  # 9시가 넘으면 갱신이 없어도 만든다
    db.add(YtRun(kind="daily", started_at=kst(7), finished_at=kst(7) + timedelta(minutes=3)))
    db.commit()
    assert feed.brief_due(db, settings, kst(7) + timedelta(minutes=5))


def test_brief_content_and_only_once(db, settings):
    old = entry(db, "Redis 연결 끊김", days_ago=12)
    entry(db, "해결한 것", days_ago=1, status="resolved", cause="설정 누락")
    db.add(YtRun(kind="daily", started_at=kst(7), finished_at=kst(7), summarized=4, message="채널 하나 실패"))
    db.add(ApproachSuggestion(data={"title": "x"}))
    db.add(AgentUsage(model="claude-haiku-5-5", cost_usd=Decimal("0.012"), created_at=kst(15, days_ago=1)))
    db.commit()

    feed.refresh(db, settings, kst(10))
    [b] = posts(db, kind="brief")
    assert b.role == "main" and b.key.startswith("brief:")
    texts = {it["tag"]: it["text"] for it in b.items}
    assert texts["공부"] == "새 영상 4개 요약 · 볼 영상 0개"
    days = (kst(10) - db.get(Entry, old.id).updated_at).days
    assert texts["기록"] == f"못 푼 기록 1개 · 가장 오래된 No.{old.id:03d} ({days}일째)"
    assert texts["방식"] == "방식 제안 1개 대기"
    assert texts["비용"] == "어제 디버니 비용 $0.012"
    assert "채널 하나 실패" in texts["갱신"]
    assert "오늘 할 일은 2개예요" in b.body  # 못 푼 기록 + 방식 제안

    feed.refresh(db, settings, kst(11))
    assert len(posts(db, kind="brief")) == 1


def test_no_brief_before_seven(db, settings):
    feed.refresh(db, settings, kst(6))
    assert posts(db, kind="brief") == []


# ---------- 할 일 ----------


def test_stuck_entry_todo_resolves_itself(db, settings):
    e = entry(db, days_ago=5)
    fresh = entry(db, "어제 만든 기록", days_ago=1)
    feed.refresh(db, settings, kst(6))
    [t] = posts(db, kind="todo")
    assert t.ref_kind == "entry-stuck" and t.ref_id == e.id and t.actions[0]["href"] == f"/entries/{e.id}"
    assert fresh.id != t.ref_id

    e = db.get(Entry, e.id)
    e.status = "resolved"
    e.cause = "포트를 다른 앱이 쓰고 있었음"
    db.commit()
    feed.refresh(db, settings, kst(6))
    [t] = posts(db, kind="todo")
    assert t.done_at and t.done_by == "auto"


def test_resolved_entry_without_cause(db, settings):
    e = entry(db, days_ago=0, status="resolved")
    feed.refresh(db, settings, kst(6))
    [t] = posts(db, ref_kind="entry-cause")
    assert "원인 칸" in t.title and t.actions[0]["href"] == f"/entries/{e.id}/edit"
    db.get(Entry, e.id).cause = "캐시"
    db.commit()
    feed.refresh(db, settings, kst(6))
    assert posts(db, ref_kind="entry-cause")[0].done_by == "auto"


def test_entry_todos_are_capped(db, settings):
    for i in range(5):
        entry(db, f"못 푼 기록 {i}", days_ago=4 + i)
    feed.refresh(db, settings, kst(6))
    assert len(posts(db, kind="todo")) == feed.MAX_ENTRY_TODOS
    # 하나 끝내면 다음 것이 열린다
    first = posts(db, kind="todo")[0]
    feed.toggle_done(db, first)
    feed.refresh(db, settings, kst(6))
    assert len([p for p in posts(db, kind="todo") if p.done_at is None]) == feed.MAX_ENTRY_TODOS
    assert len(posts(db, kind="todo")) == 4


def test_news_and_suggestion_and_video_todos(db, settings):
    n = news_item(db)
    news_item_low = NewsItem(source_id=n.source_id, guid="g2", title="작은 소식", state="ok",
                             published_at=datetime.now(UTC), summary={"impact_level": "low"})
    db.add(news_item_low)
    sug = ApproachSuggestion(data={"title": "x"})
    db.add(sug)
    ch = YtChannel(channel_id="UCx", name="ch", stage="basics")
    db.add(ch)
    db.flush()
    db.add(YtVideo(video_id="v1", channel_id=ch.id, title="영상", url="https://y/1", published_at=datetime.now(UTC),
                   stage="basics", state="ok", summarized_at=datetime.now(UTC)))
    db.commit()

    feed.refresh(db, settings, datetime.now(UTC))
    todos = {p.ref_kind: p for p in posts(db, kind="todo")}
    assert set(todos) == {"news", "suggest", "videos"}
    assert todos["news"].title == "영향 큰 소식: 모델 지원 종료 안내"
    assert todos["news"].body == "예전 모델 이름을 바꿔야 해요"
    assert todos["news"].actions[0]["href"] == "https://ex.com/1"
    assert todos["suggest"].title == "방식 제안 1개를 봐 주세요"

    db.get(NewsItem, n.id).status = "read"
    db.get(ApproachSuggestion, sug.id).status = "dismissed"
    db.query(YtVideo).update({"status": "watched"})
    db.commit()
    feed.refresh(db, settings, datetime.now(UTC))
    assert all(p.done_by == "auto" for p in posts(db, kind="todo"))


def test_budget_notice(db, settings):
    db.add(AgentUsage(model="claude-haiku-5-5", cost_usd=Decimal("0.5")))
    db.commit()
    feed.refresh(db, settings, datetime.now(UTC))
    assert posts(db, kind="notice") == []
    db.add(AgentUsage(model="claude-haiku-5-5", cost_usd=Decimal("0.35")))
    db.commit()
    feed.refresh(db, settings, datetime.now(UTC))
    [n] = posts(db, kind="notice")
    assert n.role == "money" and n.title == "오늘 디버니 비용이 한도의 85%예요"


def test_old_posts_are_pruned(db, settings):
    db.add(FeedPost(role="main", kind="brief", key="brief:old", created_at=datetime.now(UTC) - timedelta(days=61)))
    db.commit()
    feed.refresh(db, settings, datetime.now(UTC))
    assert posts(db, key="brief:old") == []


# ---------- 화면 ----------


def test_feed_page_unread_done_and_filter(auth_client, db, settings):
    e = entry(db, "Redis 연결 끊김", days_ago=6)
    r = auth_client.get("/feed")
    assert r.status_code == 200
    html = r.text
    assert "버니 광장" in html and "아직 못 풀었어요" in html and "fd-post unread" in html
    assert 'href="/feed"' in auth_client.get("/entries").text  # 메뉴에 피드

    r = auth_client.get("/feed")
    assert "fd-post unread" not in r.text  # 두 번째로 열면 읽은 글

    [t] = posts(db, kind="todo")
    r = auth_client.post(f"/feed/{t.id}/done", data={"who": ""}, headers=HX)
    assert r.status_code == 200 and "↩ 되돌리기" in r.text and "내가 끝냄" in r.text
    assert posts(db, kind="todo")[0].done_by == "me"
    auth_client.post(f"/feed/{t.id}/done", data={"who": ""}, headers=HX)
    assert posts(db, kind="todo")[0].done_at is None

    r = auth_client.get("/feed?who=news")
    assert "아직 보고가 없어요" in r.text  # 소식 버니 글만 (오른쪽 할 일 목록은 그대로)
    assert auth_client.post("/feed/9999/done", headers=HX).status_code == 404
    assert e.id


def test_feed_requires_login(client):
    r = client.get("/feed", follow_redirects=False)
    assert r.status_code in (303, 307) or "login" in r.headers.get("location", "")


def test_daily_run_publishes_brief(db, settings, monkeypatch):
    monkeypatch.setattr(feed, "brief_due", lambda *a, **k: True)
    run = st.run_digest(SessionLocal, None, settings, "daily", fetch=lambda cid: [], transcript=None,
                        news_fetch=lambda url: [])
    assert run.kind == "daily" and run.finished_at
    assert len(posts(db, kind="brief")) == 1
    st.run_digest(SessionLocal, None, settings, "manual", fetch=lambda cid: [], transcript=None, news_fetch=lambda url: [])
    assert len(posts(db, kind="brief")) == 1
