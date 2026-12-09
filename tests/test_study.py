"""AI 공부: RSS 읽기·Shorts 제외, 갱신 규칙(첫 확인 2개, 그 뒤 새 영상), 요약·자막 없음·한도, 07:00 판단,
화면(필터·봤음·중요·내 정리 확인), 채널 추가·끄기·삭제. 유튜브·Claude는 가짜로 바꾼다."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.config import get_settings
from app.db import SessionLocal
from app.models import YtChannel, YtRun, YtVideo
from app.services import study as st
from app.services import youtube as yt

HX = {"HX-Request": "true"}
CID = "UCYO_jab_esuFRV4b17AJtAw"
NOW = datetime.now(UTC)

FEED_XML = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns="http://www.w3.org/2005/Atom">
 <title>3Blue1Brown</title>
 <entry><yt:videoId>short1</yt:videoId><title>A short</title>
  <link rel="alternate" href="https://www.youtube.com/shorts/short1"/><published>{(NOW - timedelta(hours=2)).isoformat()}</published></entry>
 <entry><yt:videoId>new1</yt:videoId><title>Newest video</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=new1"/><published>{(NOW - timedelta(hours=5)).isoformat()}</published></entry>
 <entry><yt:videoId>mid1</yt:videoId><title>Middle video</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=mid1"/><published>{(NOW - timedelta(days=2)).isoformat()}</published></entry>
 <entry><yt:videoId>old1</yt:videoId><title>Third video</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=old1"/><published>{(NOW - timedelta(days=3)).isoformat()}</published></entry>
 <entry><yt:videoId>ancient</yt:videoId><title>Too old</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=ancient"/><published>{(NOW - timedelta(days=30)).isoformat()}</published></entry>
</feed>"""


def summary_json(**over):
    return json.dumps({"points": ["신경망은 숫자를 담은 뉴런이 층으로 이어진 함수다", "가중치와 편향을 바꾼다"],
                       "terms": ["neuron", "weights"], "use": "모델 동작을 설명할 때 쓴다", "stage": "basics", **over})


def note_json():
    return json.dumps({"level": "부분적으로 맞음", "feedback": "핵심은 맞아요. 편향이 빠졌어요.",
                       "missing": ["편향(bias)"], "wrong": [{"quote": "층은 하나뿐이다", "fix": "층은 여러 개다"},
                                                          {"quote": "쓰지 않은 문장", "fix": "x"}]})


class FakeClaude:
    def __init__(self, *texts, cost_tokens=(20000, 300)):
        self.texts = list(texts)
        self.calls = []
        self.messages = self
        self.tokens = cost_tokens

    def create(self, **params):
        self.calls.append(params)
        text = self.texts.pop(0) if len(self.texts) > 1 else self.texts[0]
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason="end_turn",
                               usage=SimpleNamespace(input_tokens=self.tokens[0], output_tokens=self.tokens[1],
                                                     cache_creation_input_tokens=0, cache_read_input_tokens=0))


def fake_fetch(xml=FEED_XML):
    return lambda cid: yt.parse_feed(xml)


def fake_transcript(missing=()):
    def get(video_id):
        if video_id in missing:
            return None
        if video_id == "blocked":
            raise yt.YoutubeError("자막을 가져오지 못했어요 (VideoUnplayable).")
        return yt.Transcript(text="This is a 3. " * 50, duration_sec=1106, truncated=False)
    return get


@pytest.fixture
def settings(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "anthropic_api_key", "test-key")
    monkeypatch.setattr(s, "agent_daily_budget_usd", 1.0)
    monkeypatch.setattr(s, "youtube_daily_budget_usd", 0.3)
    monkeypatch.setattr(s, "youtube_transcript_delay", 0)
    monkeypatch.setattr(s, "youtube_max_per_run", 15)
    return s


def channel(db, cid=CID, name="3Blue1Brown", stage="basics", **f):
    ch = YtChannel(channel_id=cid, name=name, stage=stage, **f)
    db.add(ch)
    db.commit()
    return ch


def test_parse_feed_and_channel_id():
    feed = yt.parse_feed(FEED_XML)
    assert feed.name == "3Blue1Brown" and len(feed.items) == 5
    assert feed.items[0].is_short and not feed.items[1].is_short
    assert yt.parse_channel_id(f"https://www.youtube.com/channel/{CID}") == CID
    assert yt.parse_channel_id("https://www.youtube.com/@3blue1brown") is None
    with pytest.raises(yt.YoutubeError):
        yt.parse_feed("<not xml")


def test_first_run_takes_two_recent_then_only_new(db, settings):
    ch = channel(db)
    fake = FakeClaude(summary_json())
    run = st.run_digest(SessionLocal, fake, settings, "manual", fetch=fake_fetch(), transcript=fake_transcript())
    assert run.new_videos == 2 and run.summarized == 2 and run.failed == 0 and run.finished_at
    db.expire_all()
    vids = {v.video_id: v for v in db.query(YtVideo)}
    assert set(vids) == {"new1", "mid1"}  # Shorts 제외, 첫 확인은 최근 7일 중 최신 2개
    v = vids["new1"]
    assert v.state == "ok" and v.summary["points"][0].startswith("신경망은") and v.duration_sec == 1106
    assert v.cost_usd > 0 and v.summarized_at
    body = fake.calls[0]["messages"][0]["content"]
    assert "<transcript>" in body and "채널: 3Blue1Brown" in body
    assert fake.calls[0]["output_config"]["format"]["type"] == "json_schema"

    # 두 번째: 마지막 확인 하루 전 이후 영상만 → old1(3일 전)은 안 들어옴, 이미 있는 건 그대로
    with SessionLocal() as s2:
        c = s2.get(YtChannel, ch.id)
        c.last_checked_at = NOW - timedelta(days=1, hours=12)
        s2.commit()
    run = st.run_digest(SessionLocal, fake, settings, "daily", fetch=fake_fetch(), transcript=fake_transcript())
    assert run.new_videos == 0 and run.kind == "daily"


def test_no_transcript_error_and_budget_stop(db, settings, monkeypatch):
    ch = channel(db, last_checked_at=NOW - timedelta(days=10))
    st.collect(db, fake_fetch())
    db.expire_all()
    assert db.query(YtVideo).count() == 3  # new1, mid1, old1 (30일 전은 범위 밖)
    blocked = db.query(YtVideo).filter_by(video_id="old1").one()
    blocked.video_id = "blocked"
    db.commit()

    done, failed, stop = st.summarize_pending(db, FakeClaude(summary_json()), settings,
                                              transcript=fake_transcript(missing={"mid1"}))
    db.expire_all()
    states = {v.video_id: v.state for v in db.query(YtVideo)}
    assert states == {"new1": "ok", "mid1": "no_transcript", "blocked": "error"} and (done, failed, stop) == (1, 1, "")
    assert "VideoUnplayable" in db.query(YtVideo).filter_by(video_id="blocked").one().error

    # 한도를 넘으면 멈추고, 남은 영상은 pending으로 둔다
    for v in db.query(YtVideo):
        v.state = "pending"
    db.commit()
    monkeypatch.setattr(settings, "youtube_daily_budget_usd", 0.0)
    done, failed, stop = st.summarize_pending(db, FakeClaude(summary_json()), settings, transcript=fake_transcript())
    assert done == 0 and "한도" in stop
    assert {v.state for v in db.query(YtVideo)} == {"pending"}


def test_daily_due_and_lock(db, settings):
    seven = datetime(2026, 12, 10, 6, 59, tzinfo=st.KST)
    assert not st.daily_due(db, settings, seven)
    assert st.daily_due(db, settings, seven + timedelta(minutes=1))
    db.add(YtRun(kind="daily", started_at=(seven + timedelta(minutes=2)).astimezone(UTC), finished_at=NOW))
    db.commit()
    assert not st.daily_due(db, settings, seven + timedelta(hours=3))
    assert st.daily_due(db, settings, seven + timedelta(days=1, minutes=1))
    # 수동 갱신은 자동 갱신 판단에 안 들어감
    db.query(YtRun).delete()
    db.add(YtRun(kind="manual", started_at=(seven + timedelta(minutes=5)).astimezone(UTC), finished_at=NOW))
    db.commit()
    assert st.daily_due(db, settings, seven + timedelta(hours=1))

    # 돌고 있는 갱신이 있으면 새로 시작하지 않음
    db.add(YtRun(kind="manual", started_at=NOW))
    db.commit()
    assert st.run_digest(SessionLocal, None, settings, fetch=fake_fetch(), transcript=fake_transcript()) is None


OTHER_CID = "UCNJ1Ymd5yFuUPtn21xtRbbw"
OTHER_XML = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns="http://www.w3.org/2005/Atom"><title>AI Explained</title>
 <entry><yt:videoId>m1</yt:videoId><title>Model video</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=m1"/><published>{(NOW - timedelta(hours=1)).isoformat()}</published></entry>
</feed>"""


def seed_videos(db, settings):
    """3Blue1Brown: new1·mid1(기초), AI Explained: m1(모델). 요약은 최신(m1)부터 만든다."""
    channel(db)
    channel(db, cid=OTHER_CID, name="AI Explained", stage="models")
    fetch = lambda cid: yt.parse_feed(FEED_XML if cid == CID else OTHER_XML)  # noqa: E731
    st.run_digest(SessionLocal, FakeClaude(summary_json(stage="models", terms=["SWE-bench"]), summary_json()),
                  settings, fetch=fetch, transcript=fake_transcript())
    db.expire_all()


def test_page_filters_and_toggles(auth_client, db, settings):
    page = auth_client.get("/study").text
    assert "아직 영상이 없어요" in page and 'href="/study">AI 공부</a>' in page

    seed_videos(db, settings)
    page = auth_client.get("/study").text
    assert page.count('class="st-v"') == 3 and "신경망은 숫자를 담은" in page and "💡 내가 써먹을 점" in page
    assert "마지막 갱신" in page and "0 / 0" not in page
    assert 'href="/study?status=all&term=neuron"' in page

    v = db.query(YtVideo).filter_by(video_id="new1").one()
    res = auth_client.post(f"/study/videos/{v.id}/watched", headers=HX)
    assert "✓ 봤음" in res.text and 'id="study-week" hx-swap-oob="true"' in res.text and "1<small>/" in res.text
    assert auth_client.get("/study").text.count('class="st-v"') == 2  # 볼 것에서 빠짐
    assert auth_client.get("/study?status=watched").text.count('class="st-v"') == 1
    auth_client.post(f"/study/videos/{v.id}/star", headers=HX)
    assert auth_client.get("/study?status=starred").text.count('class="st-v"') == 1
    assert auth_client.get("/study?status=all&term=weights").text.count('class="st-v"') == 2
    models = auth_client.get("/study?status=all&stage=models").text
    assert models.count('class="st-v"') == 1 and "Model video" in models and "SWE-bench" in models


def test_note_save_and_check(auth_client, db, settings, monkeypatch):
    seed_videos(db, settings)
    v = db.query(YtVideo).filter_by(video_id="new1").one()
    res = auth_client.post(f"/study/videos/{v.id}/note", data={"note": "층은 하나뿐이다. 가중치를 곱한다."}, headers=HX)
    assert "층은 하나뿐이다" in res.text and "부분적으로 맞음" not in res.text

    fake = FakeClaude(note_json(), cost_tokens=(800, 200))
    monkeypatch.setattr("app.routers.agent.make_client", lambda s: fake)
    res = auth_client.post(f"/study/videos/{v.id}/note", data={"note": "층은 하나뿐이다. 가중치를 곱한다.", "check": "1"},
                           headers=HX)
    assert "부분적으로 맞음" in res.text and "편향(bias)" in res.text
    assert "층은 하나뿐이다” → 층은 여러 개다" in res.text and "쓰지 않은 문장" not in res.text
    assert "<note>" in fake.calls[0]["messages"][0]["content"] and "디버니 요약" in fake.calls[0]["messages"][0]["content"]
    assert "디버니 확인 1개" in res.text

    # 고쳐 쓰면 이전 확인은 지워짐
    res = auth_client.post(f"/study/videos/{v.id}/note", data={"note": "다시 썼다"}, headers=HX)
    assert "부분적으로 맞음" not in res.text
    # 키가 없으면 안내
    monkeypatch.setattr("app.routers.agent.make_client", lambda s: None)
    res = auth_client.post(f"/study/videos/{v.id}/note", data={"note": "다시 썼다", "check": "1"}, headers=HX)
    assert "API 키가 없어요" in res.text


def test_channels_add_toggle_delete(auth_client, db, monkeypatch):
    monkeypatch.setattr("app.services.study.youtube.fetch_feed", fake_fetch())
    res = auth_client.post("/study/channels", data={"channel": "https://www.youtube.com/@x", "stage": "basics"})
    assert res.status_code == 400 and "channel_id" in res.text
    res = auth_client.post("/study/channels", data={"channel": f"https://www.youtube.com/channel/{CID}", "name": "",
                                                    "stage": "agents"}, follow_redirects=False)
    assert res.status_code == 303
    ch = db.query(YtChannel).one()
    assert ch.name == "3Blue1Brown" and ch.stage == "agents"  # 이름은 RSS에서
    assert auth_client.post("/study/channels", data={"channel": CID, "name": "dup"}).status_code == 400
    page = auth_client.get("/study/channels").text
    assert "3Blue1Brown" in page and "끄기" in page

    auth_client.post(f"/study/channels/{ch.id}/toggle")
    db.expire_all()
    assert db.get(YtChannel, ch.id).active is False
    db.add(YtVideo(video_id="v1", channel_id=ch.id, title="t", url="u", published_at=NOW))
    db.commit()
    auth_client.post(f"/study/channels/{ch.id}/delete")
    db.expire_all()
    assert db.query(YtChannel).count() == 0 and db.query(YtVideo).count() == 0


def test_refresh_and_run_status(auth_client, db, monkeypatch):
    started = []
    monkeypatch.setattr("app.routers.study.threading.Thread",
                        lambda target, args, name, daemon: SimpleNamespace(start=lambda: started.append(args[3])))
    res = auth_client.post("/study/refresh", follow_redirects=False)
    assert res.status_code == 303 and started == ["manual"]

    db.add(YtRun(kind="manual", started_at=NOW))
    db.commit()
    assert "갱신 중이에요" in auth_client.get("/study").text
    assert 'hx-trigger="every 4s"' in auth_client.get("/study/run-status").text
    auth_client.post("/study/refresh")
    assert started == ["manual"]  # 돌고 있으면 또 시작하지 않음
    db.query(YtRun).update({"finished_at": NOW})
    db.commit()
    assert auth_client.get("/study/run-status").headers.get("hx-refresh") == "true"


def terms_json(*items):
    return json.dumps({"items": list(items)})


def test_terms_explained_after_refresh_and_editable(auth_client, db, settings, monkeypatch):
    channel(db)
    fake = FakeClaude(
        summary_json(terms=["SWE-bench", "Claude Haiku 5.5"]), summary_json(terms=["SWE-bench", "RAG"]),
        terms_json({"name": "swe-bench", "kind": "benchmark", "explain": "실제 GitHub 이슈를 고치는지 재는 시험", "caveat": "파이썬 저장소 위주"},
                   {"name": "Claude Haiku 5.5", "kind": "model", "explain": "작고 빠른 모델", "caveat": ""},
                   {"name": "RAG", "kind": "concept", "explain": "검색해서 답에 붙이는 방법", "caveat": ""},
                   {"name": "지어낸 용어", "kind": "concept", "explain": "x", "caveat": ""}))
    st.run_digest(SessionLocal, fake, settings, fetch=fake_fetch(), transcript=fake_transcript())
    assert "<terms>" in fake.calls[-1]["messages"][0]["content"]
    db.expire_all()
    from app.models import StudyTerm
    names = {t.name: t for t in db.query(StudyTerm)}
    assert set(names) == {"SWE-bench", "Claude Haiku 5.5", "RAG"}  # 입력 이름 그대로, 지어낸 건 버림
    assert names["SWE-bench"].kind == "benchmark" and names["SWE-bench"].source == "ai"

    page = auth_client.get("/study/terms").text
    assert "실제 GitHub 이슈를 고치는지" in page and "⚠ 파이썬 저장소 위주" in page and "디버니 초안" in page
    assert "나온 영상 2개" in page and "모든 용어에 설명이 있어요" in page
    assert auth_client.get("/study/terms?kind=benchmark").text.count('class="st-term-card"') == 1
    assert auth_client.get("/study/terms?q=검색").text.count('class="st-term-card"') == 1

    t = names["SWE-bench"]
    res = auth_client.post(f"/study/terms/{t.id}/field", data={"field": "explain", "value": "내가 고친 설명"})
    assert "저장됨" in res.text
    assert auth_client.post(f"/study/terms/{t.id}/field", data={"field": "name", "value": "x"}).status_code == 400
    assert auth_client.post(f"/study/terms/{t.id}/field", data={"field": "kind", "value": "evil"}).status_code == 400
    auth_client.post(f"/study/terms/{names['RAG'].id}/field", data={"field": "kind", "value": "tool"})
    db.expire_all()
    assert db.get(StudyTerm, t.id).explain == "내가 고친 설명" and db.get(StudyTerm, t.id).source == "me"
    assert db.get(StudyTerm, names["RAG"].id).kind == "tool"

    # 수동 설명: 남은 용어가 없으면 안내
    monkeypatch.setattr("app.routers.agent.make_client", lambda s: fake)
    assert "새로 설명할 용어가 없어요" in auth_client.post("/study/terms/explain").text


def test_model_notes(auth_client, db, settings):
    from app.models import ModelNote, StudyTerm
    channel(db)
    st.run_digest(SessionLocal, FakeClaude(summary_json(terms=["Claude Haiku 5.5"]),
                                           terms_json({"name": "Claude Haiku 5.5", "kind": "model", "explain": "작고 빠른 모델", "caveat": ""})),
                  settings, fetch=fake_fetch(), transcript=fake_transcript())
    db.expire_all()
    page = auth_client.get("/study/models").text
    assert "아직 모델 노트가 없어요" in page and "+ Claude Haiku 5.5" in page  # 영상에 나온 모델 후보

    term = db.query(StudyTerm).one()
    res = auth_client.post(f"/study/terms/{term.id}/to-model", follow_redirects=False)
    note = db.query(ModelNote).one()
    assert res.headers["location"] == f"/study/models/{note.id}"
    detail = auth_client.get(f"/study/models/{note.id}").text
    assert "작고 빠른 모델" in detail and "Newest video" in detail  # 용어 설명, 나온 영상
    assert "내가 쓸 곳" in detail and "어디에 쓸 것인가" in detail

    assert auth_client.post("/study/models/new", data={"name": "claude haiku 5.5"}).status_code == 400  # 같은 이름
    assert auth_client.post("/study/models/new", data={"name": " "}).status_code == 400
    res = auth_client.post(f"/study/models/{note.id}/edit", data={"name": "Claude Haiku 5.5", "vendor": "Anthropic",
                                                                "my_use": "디버니 채팅·요약처럼 싸고 빠른 일", "benchmarks": "- 표 **출처** 2026-11"},
                           follow_redirects=False)
    assert res.status_code == 303
    detail = auth_client.get(f"/study/models/{note.id}").text
    assert "디버니 채팅·요약처럼" in detail and "<strong>출처</strong>" in detail
    lst = auth_client.get("/study/models").text
    assert "내가 쓸 곳: 디버니 채팅" in lst and "+ Claude Haiku 5.5" not in lst  # 이미 노트가 있으면 후보에서 빠짐
    auth_client.post(f"/study/models/{note.id}/delete")
    db.expire_all()
    assert db.query(ModelNote).count() == 0


def test_prune_keeps_starred_and_noted_and_remembers_deleted(auth_client, db, settings):
    from app.models import YtSeen
    ch = channel(db, last_checked_at=NOW - timedelta(days=40))
    old = NOW - timedelta(days=31)

    def vid(video_id, **f):
        f.setdefault("created_at", old)
        db.add(YtVideo(video_id=video_id, channel_id=ch.id, title=video_id, url="u", published_at=old, **f))

    vid("new1")  # 피드에 다시 나오는 영상: 지운 뒤 또 가져오면 안 됨
    vid("todo_fresh", created_at=NOW - timedelta(days=5))
    vid("starred", starred=True)
    vid("noted", my_note="내 정리")
    vid("watched_recent", status="watched", watched_at=NOW - timedelta(days=30))
    vid("watched_old", status="watched", watched_at=NOW - timedelta(days=91))
    db.add(YtRun(kind="daily", started_at=NOW - timedelta(days=91), finished_at=NOW - timedelta(days=91)))
    db.add(YtSeen(video_id="ancient_seen", deleted_at=NOW - timedelta(days=61)))
    db.commit()

    assert st.prune(db, settings) == 2
    db.expire_all()
    left = {v.video_id for v in db.query(YtVideo)}
    assert left == {"todo_fresh", "starred", "noted", "watched_recent"}
    assert {s.video_id for s in db.query(YtSeen)} == {"new1", "watched_old"}  # 오래된 기억은 지움
    assert db.query(YtRun).count() == 0

    # 갱신 때 정리하고, 지운 영상은 RSS에 다시 나와도 안 가져옴
    run = st.run_digest(SessionLocal, FakeClaude(summary_json(), terms_json()), settings,
                        fetch=fake_fetch(), transcript=fake_transcript())
    db.expire_all()
    assert "new1" not in {v.video_id for v in db.query(YtVideo)}
    assert run.pruned == 0 and {"mid1", "old1"} <= {v.video_id for v in db.query(YtVideo)}

    db.query(YtRun).update({"pruned": 3})
    db.commit()
    assert "지난 영상 3개 정리" in auth_client.get("/study").text


def test_blocked_transcript_stays_pending(db, settings):
    channel(db, last_checked_at=NOW - timedelta(days=10))
    st.collect(db, fake_fetch())

    def blocked(video_id):
        raise yt.YoutubeError("자막을 가져오지 못했어요 (IpBlocked).")
    done, failed, stop = st.summarize_pending(db, FakeClaude(summary_json()), settings, transcript=blocked)
    db.expire_all()
    assert (done, failed) == (0, 0) and "막았어요" in stop
    assert {v.state for v in db.query(YtVideo)} == {"pending"}  # 다음 갱신 때 다시
