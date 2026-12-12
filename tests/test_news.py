"""AI 소식: RSS·Atom 읽기, 모으기 규칙(첫 확인 5개·날짜 없는 피드·중복), 디버니 정리, 영향 박스, 화면·필터,
읽음·중요, 모델 노트 바로 만들기, 소식처 추가·끄기·삭제, 정리. 피드와 Claude는 가짜로 바꾼다."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from app.config import get_settings
from app.db import SessionLocal
from app.models import ModelNote, NewsItem, NewsSeen, NewsSource
from app.services import news, newsfeed
from app.services import study as st
from tests.test_study import FakeClaude

HX = {"HX-Request": "true"}
NOW = datetime.now(UTC)


def rss(*items):
    body = "".join(
        f"<item><title>{t}</title><link>https://ex.com/{g}</link><guid>{g}</guid>"
        + (f"<pubDate>{d.strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate>" if d else "")
        + f"<description><![CDATA[<p>{t} 본문 <b>굵게</b></p>]]></description><category>Product</category></item>"
        for g, t, d in items)
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{body}</channel></rss>'


ATOM = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>releases</title>
 <entry><id>tag:github.com,2008:v2.18.0</id><title>v2.18.0</title><link rel="alternate" href="https://github.com/x/releases/v2.18.0"/>
  <updated>{(NOW - timedelta(hours=3)).isoformat()}</updated><content type="html">&lt;h2&gt;Features&lt;/h2&gt;&lt;ul&gt;&lt;li&gt;add effort param&lt;/li&gt;&lt;/ul&gt;</content></entry>
</feed>"""


def news_json(**over):
    return json.dumps({"ntype": "api", "points": ["새 파라미터가 추가됐다"], "impact_level": "high",
                       "impact": "디버니 호출에 바로 쓸 수 있다", "models": ["Claude Haiku 5.5"], "terms": ["effort"], **over})


@pytest.fixture
def settings(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "anthropic_api_key", "test-key")
    monkeypatch.setattr(s, "agent_daily_budget_usd", 1.0)
    monkeypatch.setattr(s, "youtube_daily_budget_usd", 0.3)
    monkeypatch.setattr(s, "youtube_transcript_delay", 0)
    monkeypatch.setattr(s, "news_max_per_run", 20)
    return s


def source(db, url="https://ex.com/feed", company="Anthropic", kind="release_notes", **f):
    s = NewsSource(name=f"{company} 피드", company=company, kind=kind, url=url, **f)
    db.add(s)
    db.commit()
    return s


def test_parse_rss_and_atom():
    es = newsfeed.parse(rss(("g1", "Hello &amp; world", NOW), ("g2", "No date", None)))
    assert es[0].title == "Hello & world" and es[0].published_at and es[0].categories == ["Product"]
    assert es[0].text == "Hello & world 본문 굵게" and es[1].published_at is None
    a = newsfeed.parse(ATOM)[0]
    assert a.guid.endswith("v2.18.0") and a.url.endswith("v2.18.0") and "add effort param" in a.text
    assert "Features" in a.text and "<" not in a.text
    with pytest.raises(newsfeed.FeedError):
        newsfeed.parse("<html>nope</html>")


def test_collect_rules(db):
    dated = source(db)
    undated = source(db, url="https://ex.com/undated", company="Google", kind="blog")
    items = [(f"g{i}", f"Post {i}", NOW - timedelta(days=i)) for i in range(9)] + [("g1", "dup", NOW)]
    feeds = {dated.url: rss(*items), undated.url: rss(*[(f"u{i}", f"U {i}", None) for i in range(12)])}
    new, errors = news.collect(db, lambda url: newsfeed.parse(feeds[url]))
    assert errors == []
    got = {n.guid for n in db.query(NewsItem).filter_by(source_id=dated.id)}
    assert got == {"g0", "g1", "g2", "g3", "g4"}  # 첫 확인: 7일 안 최신 5개, 피드 안 중복 무시
    assert db.query(NewsItem).filter_by(source_id=undated.id).count() == 5  # 날짜 없는 피드: 맨 앞 5개

    # 지운 글은 다시 안 가져오고, 다음 확인은 마지막 확인 하루 전 이후만
    db.add(NewsSeen(source_id=dated.id, guid="g9new"))
    dated.last_checked_at = NOW - timedelta(days=2)
    db.commit()
    feeds[dated.url] = rss(("g9new", "seen", NOW), ("g10", "fresh", NOW), ("g8", "old", NOW - timedelta(days=8)))
    news.collect(db, lambda url: newsfeed.parse(feeds[url]))
    got = {n.guid for n in db.query(NewsItem).filter_by(source_id=dated.id)}
    assert "g10" in got and "g9new" not in got and "g8" not in got

    _, errors = news.collect(db, lambda url: (_ for _ in ()).throw(newsfeed.FeedError("막힘")))
    assert len(errors) == 2


def test_refresh_summarizes_news_and_page(auth_client, db, settings):
    src = source(db, url="https://github.com/anthropics/x/releases.atom", kind="sdk")
    other = source(db, url="https://openai.com/news/rss.xml", company="OpenAI", kind="news")
    feeds = {src.url: ATOM, other.url: rss(("o1", "Customer story", NOW - timedelta(hours=1)))}
    # 최신 글부터 정리한다: OpenAI 고객 사례(1시간 전) → SDK 릴리스(3시간 전)
    fake = FakeClaude(news_json(ntype="other", points=[], impact_level="none", impact="", models=[], terms=[]), news_json(),
                      cost_tokens=(900, 200))
    run = st.run_digest(SessionLocal, fake, settings, fetch=lambda cid: None, transcript=lambda v: None,
                        news_fetch=lambda url: newsfeed.parse(feeds[url]))
    assert run.new_videos == 2 and run.summarized == 2
    body = fake.calls[1]["messages"][0]["content"]
    assert "<item>" in body and "add effort param" in body and "claude-haiku-5-5" in fake.calls[1]["system"]
    db.expire_all()
    sdk = db.query(NewsItem).filter_by(source_id=src.id).one()
    assert sdk.state == "ok" and sdk.ntype == "api" and sdk.summary["impact_level"] == "high" and sdk.cost_usd > 0

    # 기타 소식(고객 사례, 영향 없음)은 정리한 뒤 버리고, 다음에도 다시 가져오지 않는다
    assert db.query(NewsItem).filter_by(source_id=other.id).count() == 0
    assert db.get(NewsSeen, (other.id, "o1")) is not None

    page = auth_client.get("/study/news").text
    assert "⚡ 최근 7일, 내 프로젝트에 영향 있는 변화" in page and "디버니 호출에 바로 쓸 수 있다" in page
    assert page.count('class="nw ') + page.count('class="nw"') == 1
    assert "+ Claude Haiku 5.5" in page and 'href="/study/terms?q=effort"' in page
    assert auth_client.get("/study/news?company=OpenAI").text.count('id="n-') == 0
    assert auth_client.get("/study/news?ntype=api").text.count('id="n-') == 1

    res = auth_client.post(f"/study/news/{sdk.id}/read", headers=HX)
    assert "✓ 읽음" in res.text
    assert auth_client.get("/study/news").text.count('id="n-') == 0  # 안 읽은 소식만 보인다
    auth_client.post(f"/study/news/{sdk.id}/star", headers=HX)
    assert auth_client.get("/study/news?status=starred").text.count('id="n-') == 1

    res = auth_client.post("/study/models/quick", data={"name": "Claude Haiku 5.5"}, follow_redirects=False)
    note = db.query(ModelNote).one()
    assert res.headers["location"] == f"/study/models/{note.id}"
    auth_client.post("/study/models/quick", data={"name": "claude haiku 5.5"})
    assert db.query(ModelNote).count() == 1
    assert f'href="/study/models/{note.id}">Claude Haiku 5.5 노트' in auth_client.get("/study/news?status=all").text


def test_sources_and_prune(auth_client, db, settings, monkeypatch):
    monkeypatch.setattr("app.services.news.newsfeed.fetch", lambda url: newsfeed.parse(rss(("a", "A", NOW))))
    assert auth_client.post("/study/sources", data={"url": "ftp://x", "company": "A"}).status_code == 400
    assert auth_client.post("/study/sources", data={"url": "https://ex.com/f", "company": ""}).status_code == 400
    res = auth_client.post("/study/sources", data={"url": "https://ex.com/f", "company": "Meta", "kind": "blog"},
                           follow_redirects=False)
    assert res.status_code == 303
    src = db.query(NewsSource).one()
    assert src.name == "Meta 피드" and src.kind == "blog"
    assert auth_client.post("/study/sources", data={"url": "https://ex.com/f", "company": "Meta"}).status_code == 400
    page = auth_client.get("/study/channels").text
    assert "AI 회사 공식 소식처" in page and "Meta 피드" in page

    old = NOW - timedelta(days=31)
    db.add_all([NewsItem(source_id=src.id, guid="old", title="o", created_at=old),
                NewsItem(source_id=src.id, guid="star", title="s", created_at=old, starred=True),
                NewsItem(source_id=src.id, guid="new", title="n")])
    db.commit()
    assert news.prune(db, settings) == 1
    assert {n.guid for n in db.query(NewsItem)} == {"star", "new"}
    assert db.query(NewsSeen).one().guid == "old"

    auth_client.post(f"/study/sources/{src.id}/toggle")
    db.expire_all()
    assert db.get(NewsSource, src.id).active is False
    auth_client.post(f"/study/sources/{src.id}/delete")
    db.expire_all()
    assert db.query(NewsSource).count() == 0 and db.query(NewsItem).count() == 0


def test_duplicate_titles_and_impact_rule(db, settings):
    es = [newsfeed.Entry(guid="a", title="Release notes — Dec 8", url="", published_at=NOW,
                         text="Managed Agents is out of beta. More text."),
          newsfeed.Entry(guid="b", title="Release notes — Dec 8", url="", published_at=NOW, text="New effort param."),
          newsfeed.Entry(guid="c", title="Unique", url="", published_at=NOW, text="x")]
    news._distinct_titles(es)
    assert [e.title for e in es] == ["Release notes — Dec 8 · Managed Agents is out of beta.",
                                     "Release notes — Dec 8 · New effort param.", "Unique"]

    from app.agent import study_ai
    fake = FakeClaude(news_json(impact_level="high"))
    res = study_ai.summarize_news(db, fake, settings, company="OpenAI", source="s", kind="sdk", title="t", text="x",
                                  categories="", study_spent=0)
    assert res.data["impact_level"] == "low"  # 쓰지 않는 회사는 '직접 영향'으로 올리지 않음
    res = study_ai.summarize_news(db, fake, settings, company="Anthropic", source="s", kind="sdk", title="t", text="x",
                                  categories="", study_spent=0)
    assert res.data["impact_level"] == "high"


def test_delete_news_item(auth_client, db):
    src = source(db)
    feeds = {src.url: rss(("g1", "지울 소식", NOW), ("g2", "남길 소식", NOW))}
    news.collect(db, lambda url: newsfeed.parse(feeds[url]))
    gone = db.query(NewsItem).filter_by(guid="g1").one()
    gone.starred = True  # 중요 표시한 것도 내가 지우면 지운다
    db.commit()
    gid = gone.id

    page = auth_client.get("/study/news?status=all").text
    assert f'hx-post="/study/news/{gone.id}/delete"' in page and "hx-confirm" in page
    res = auth_client.post(f"/study/news/{gone.id}/delete", headers=HX)
    assert res.status_code == 200 and res.text == ""
    db.expire_all()
    assert {n.guid for n in db.query(NewsItem)} == {"g2"}
    assert db.get(NewsSeen, (src.id, "g1")) is not None
    assert auth_client.post(f"/study/news/{gid}/delete", headers=HX).status_code == 404

    # 다음 갱신 때 다시 가져오지 않는다
    src = db.get(NewsSource, src.id)
    src.last_checked_at = NOW - timedelta(days=2)
    db.commit()
    news.collect(db, lambda url: newsfeed.parse(feeds[url]))
    db.expire_all()
    assert {n.guid for n in db.query(NewsItem)} == {"g2"}


def test_minor_news_rule_and_keep_setting(auth_client, db, settings, monkeypatch):
    assert news.is_minor({"ntype": "other", "impact_level": "none"})
    assert news.is_minor({"ntype": "other", "impact_level": "low"})
    assert not news.is_minor({"ntype": "other", "impact_level": "high"})  # 내 프로젝트에 직접 영향이면 남긴다
    assert not news.is_minor({"ntype": "deprecation", "impact_level": "none"})

    # 설정으로 기타 소식도 남길 수 있다(짧은 카드로 보인다)
    monkeypatch.setattr(settings, "news_keep_other", True)
    src = source(db, url="https://openai.com/news/rss.xml", company="OpenAI", kind="news")
    feeds = {src.url: rss(("o1", "Customer story", NOW))}
    fake = FakeClaude(news_json(ntype="other", points=[], impact_level="none", impact="", models=[], terms=[]))
    st.run_digest(SessionLocal, fake, settings, fetch=lambda cid: None, transcript=lambda v: None,
                  news_fetch=lambda url: newsfeed.parse(feeds[url]))
    assert 'class="nw small"' in auth_client.get("/study/news").text
