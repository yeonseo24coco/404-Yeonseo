"""한 번에 찾기: 기록 · 영상 · AI 소식 · 용어 · 문제해결 방식.

기록은 기존 검색(search_entries: 모든 단어 부분 일치 + 랭킹)을 그대로 쓰고,
나머지는 제목·요약에 모든 단어가 들어 있는지(ILIKE)로 찾는다. 묶음마다 최대 PER_GROUP개.
"""

from dataclasses import dataclass, field
from urllib.parse import quote

from sqlalchemy import String, and_, cast, func, or_, select
from sqlalchemy.orm import Session

from app.models import Approach, NewsItem, StudyTerm, YtVideo
from app.services.search import SearchParams, highlight, parse_terms, search_entries

PER_GROUP = 6


@dataclass
class Group:
    key: str
    label: str
    href: str  # 전체 보기
    total: int = 0
    items: list[dict] = field(default_factory=list)  # title_html, url, meta, snippet, external


def _all_words(columns, words):
    return and_(*[or_(*[c.ilike(f"%{w}%") for c in columns]) for w in words])


def search_all(db: Session, q: str) -> list[Group]:
    words = parse_terms(q)
    if not words:
        return []
    groups: list[Group] = []

    res = search_entries(db, SearchParams(q=q, limit=PER_GROUP))
    g = Group("entries", "기록", f"/entries?q={quote(q)}", res.total)
    for h in res.hits:
        g.items.append({"title_html": h.title_html, "url": f"/entries/{h.entry.id}",
                        "meta": f"No.{h.entry.id:03d}" + (f" · {h.entry.project}" if h.entry.project else ""),
                        "snippet": h.snippet_html})
    groups.append(g)

    cond = _all_words([YtVideo.title, cast(YtVideo.summary, String)], words)
    g = Group("videos", "AI 공부 영상", "/study?status=all", db.scalar(select(func.count()).where(cond)) or 0)
    for v in db.scalars(select(YtVideo).where(cond).order_by(YtVideo.published_at.desc()).limit(PER_GROUP)):
        pts = (v.summary or {}).get("points", [])
        g.items.append({"title_html": highlight(v.title, words), "url": v.url, "external": True,
                        "meta": v.channel.name, "snippet": highlight(pts[0], words) if pts else ""})
    groups.append(g)

    cond = _all_words([NewsItem.title, NewsItem.excerpt, cast(NewsItem.summary, String)], words)
    g = Group("news", "AI 소식", "/study/news?status=all", db.scalar(select(func.count()).where(cond)) or 0)
    for n in db.scalars(select(NewsItem).where(cond)
                        .order_by(func.coalesce(NewsItem.published_at, NewsItem.created_at).desc()).limit(PER_GROUP)):
        pts = (n.summary or {}).get("points", [])
        g.items.append({"title_html": highlight(n.title, words), "url": n.url or "/study/news", "external": bool(n.url),
                        "meta": n.source.company, "snippet": highlight(pts[0], words) if pts else ""})
    groups.append(g)

    cond = _all_words([StudyTerm.name, StudyTerm.explain, StudyTerm.my_note], words)
    g = Group("terms", "벤치마크 사전", f"/study/terms?q={quote(q)}", db.scalar(select(func.count()).where(cond)) or 0)
    for t in db.scalars(select(StudyTerm).where(cond).order_by(func.lower(StudyTerm.name)).limit(PER_GROUP)):
        g.items.append({"title_html": highlight(t.name, words), "url": f"/study/terms?q={quote(t.name)}",
                        "meta": "용어", "snippet": highlight(t.explain, words)})
    groups.append(g)

    cond = _all_words([Approach.title, Approach.definition, Approach.when_to_use, Approach.steps], words)
    g = Group("approaches", "문제해결 방식", "/approaches", db.scalar(select(func.count()).where(cond)) or 0)
    for a in db.scalars(select(Approach).where(cond).order_by(Approach.title).limit(PER_GROUP)):
        g.items.append({"title_html": highlight(a.title, words), "url": f"/approaches?id={a.id}",
                        "meta": f"근거 {len(a.entries)}", "snippet": highlight(a.definition, words)})
    groups.append(g)
    return groups
