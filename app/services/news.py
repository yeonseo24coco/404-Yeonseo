"""AI 소식: 공식 피드 모으기, 디버니 정리, 목록·필터, 정리(오래된 것 지우기), 소식처 관리.

모으기 규칙 (피드는 오래된 글까지 수백 개를 준다)
- 처음 확인하는 소식처: 최근 7일 안의 글 중 최신 5개만(날짜가 없는 피드는 맨 앞 5개).
- 그 뒤: 마지막 확인 하루 전 이후의 글. 날짜가 없는 피드는 아직 모르는 글 중 맨 앞 10개까지.
- 이미 있거나, 정리로 지운(news_seen) 글은 다시 가져오지 않는다.
정리는 영상과 같다: 안 읽고 ★도 없는 소식은 가져온 지 youtube_keep_days일, 읽음만 있는 소식은 읽은 지
youtube_keep_watched_days일 뒤 지운다.
"""

import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.agent import study_ai
from app.models import NewsItem, NewsSeen, NewsSource
from app.services import newsfeed

NTYPES: list[tuple[str, str]] = [
    ("model", "새 모델"), ("api", "API · 가격 변경"), ("deprecation", "지원 종료"), ("other", "기타 소식"),
]
NTYPE_LABELS = dict(NTYPES)
KINDS: list[tuple[str, str]] = [
    ("release_notes", "개발자 출시 노트"), ("news", "뉴스"), ("blog", "블로그"), ("sdk", "SDK 릴리스"),
]
KIND_LABELS = dict(KINDS)
FIRST_DAYS, FIRST_LIMIT, UNDATED_LIMIT = 7, 5, 10
SEEN_DAYS = 400  # 뉴스 피드는 1년 넘은 글도 주므로 오래 기억한다


def collect(db: Session, fetch=newsfeed.fetch) -> tuple[int, list[str]]:
    now = datetime.now(UTC)
    new, errors = 0, []
    for src in db.scalars(select(NewsSource).where(NewsSource.active.is_(True)).order_by(NewsSource.id)):
        try:
            entries = fetch(src.url)
        except newsfeed.FeedError as exc:
            errors.append(f"{src.name}: {exc}")
            continue
        _distinct_titles(entries)
        known = set(db.scalars(select(NewsItem.guid).where(NewsItem.source_id == src.id)))
        known |= set(db.scalars(select(NewsSeen.guid).where(NewsSeen.source_id == src.id)))
        fresh, seen_now = [], set()
        for e in entries:
            g = e.guid[:500]
            if g in known or g in seen_now:
                continue
            seen_now.add(g)
            fresh.append(e)
        dated = [e for e in fresh if e.published_at]
        undated = [e for e in fresh if not e.published_at]
        if src.last_checked_at is None:
            pick = sorted([e for e in dated if e.published_at >= now - timedelta(days=FIRST_DAYS)],
                          key=lambda e: e.published_at, reverse=True)[:FIRST_LIMIT]
            pick += undated[: max(0, FIRST_LIMIT - len(pick))] if not dated else []
        else:
            since = src.last_checked_at - timedelta(days=1)
            pick = [e for e in dated if e.published_at >= since] + undated[:UNDATED_LIMIT]
        for e in pick:
            db.add(NewsItem(source_id=src.id, guid=e.guid[:500], title=e.title[:500], url=e.url[:1000],
                            published_at=e.published_at, excerpt=e.text, categories=", ".join(e.categories)[:300]))
            new += 1
        src.last_checked_at = now
        db.commit()
    return new, errors


def _distinct_titles(entries: list[newsfeed.Entry]) -> None:
    """같은 피드 안에서 제목이 겹치면(예: 날짜만 있는 출시 노트) 본문 첫 문장을 붙여 구분한다."""
    seen: dict[str, int] = {}
    for e in entries:
        seen[e.title] = seen.get(e.title, 0) + 1
    for e in entries:
        if seen[e.title] > 1 and e.text:
            first = re.split(r"(?<=[.!?。])\s", " ".join(e.text.split()), maxsplit=1)[0]
            e.title = f"{e.title} · {first[:90].rstrip()}{'…' if len(first) > 90 else ''}"


def is_minor(summary: dict) -> bool:
    """기타 소식(행사·고객 사례·연구 소개 등). 다만 내 프로젝트에 직접 영향(high)이 있으면 남긴다."""
    return summary.get("ntype") == "other" and summary.get("impact_level") != "high"


def summarize_pending(db: Session, client, settings, study_spent) -> tuple[int, int, str]:
    """study_spent: 오늘 AI 공부에 쓴 돈을 돌려주는 함수(영상 요약과 한도를 같이 쓴다)."""
    done = failed = 0
    stop = ""
    pending = list(db.scalars(select(NewsItem).where(NewsItem.state == "pending")
                              .order_by(func.coalesce(NewsItem.published_at, NewsItem.created_at).desc())
                              .limit(settings.news_max_per_run)))
    for n in pending:
        try:
            res = study_ai.summarize_news(db, client, settings, company=n.source.company, source=n.source.name,
                                          kind=n.source.kind, title=n.title, text=n.excerpt,
                                          categories=n.categories, study_spent=study_spent(db))
        except study_ai.StudyAIError as exc:
            db.commit()
            if "한도" in str(exc) or "예산" in str(exc) or "API 키" in str(exc):
                stop = str(exc)
                break
            n.state, n.error = "error", str(exc)
            failed += 1
            db.commit()
            continue
        done += 1
        if is_minor(res.data) and not settings.news_keep_other:
            # 중요한 소식만 남긴다. 종류는 정리해 봐야 알 수 있어서, 정리한 뒤 버리고 다시 가져오지 않게 한다
            db.add(NewsSeen(source_id=n.source_id, guid=n.guid, deleted_at=datetime.now(UTC)))
            db.delete(n)
            db.commit()
            continue
        n.summary, n.ntype = res.data, res.data["ntype"]
        n.state, n.error = "ok", ""
        n.cost_usd = (n.cost_usd or 0) + res.cost_usd
        n.summarized_at = datetime.now(UTC)
        db.commit()
    return done, failed, stop


def spent_today(db: Session, start: datetime) -> float:
    return float(db.scalar(select(func.coalesce(func.sum(NewsItem.cost_usd), 0))
                           .where(NewsItem.summarized_at >= start)) or 0)


def prune(db: Session, settings, now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    stale = select(NewsItem.id, NewsItem.source_id, NewsItem.guid).where(NewsItem.starred.is_(False), or_(
        (NewsItem.status == "todo") & (NewsItem.created_at < now - timedelta(days=settings.youtube_keep_days)),
        (NewsItem.status == "read") & (NewsItem.read_at < now - timedelta(days=settings.youtube_keep_watched_days)),
    ))
    rows = db.execute(stale).all()
    if rows:
        db.add_all(NewsSeen(source_id=r.source_id, guid=r.guid, deleted_at=now) for r in rows)
        db.execute(delete(NewsItem).where(NewsItem.id.in_([r.id for r in rows])))
    db.execute(delete(NewsSeen).where(NewsSeen.deleted_at < now - timedelta(days=SEEN_DAYS)))
    db.commit()
    return len(rows)


# ---------- 목록 ----------


def list_items(db: Session, company: str | None = None, ntype: str | None = None, status: str = "todo",
               limit: int = 80) -> list[NewsItem]:
    q = select(NewsItem).join(NewsSource)
    if company:
        q = q.where(NewsSource.company == company)
    if ntype in NTYPE_LABELS:
        q = q.where(NewsItem.ntype == ntype)
    if status == "starred":
        q = q.where(NewsItem.starred.is_(True))
    elif status in ("todo", "read"):
        q = q.where(NewsItem.status == status)
    return list(db.scalars(q.order_by(func.coalesce(NewsItem.published_at, NewsItem.created_at).desc()).limit(limit)))


def counts(db: Session) -> dict:
    by_company = dict(db.execute(select(NewsSource.company, func.count(NewsItem.id))
                                 .join(NewsItem, NewsItem.source_id == NewsSource.id).group_by(NewsSource.company)).all())
    by_type = dict(db.execute(select(NewsItem.ntype, func.count()).group_by(NewsItem.ntype)).all())
    by_status = dict(db.execute(select(NewsItem.status, func.count()).group_by(NewsItem.status)).all())
    return {"company": by_company, "type": by_type, "all": sum(by_type.values()),
            "todo": by_status.get("todo", 0), "read": by_status.get("read", 0),
            "starred": db.scalar(select(func.count()).where(NewsItem.starred.is_(True))) or 0}


def impact_items(db: Session, days: int = 7) -> list[NewsItem]:
    """최근 N일, 내 프로젝트에 직접 영향(high)이 있는 소식."""
    since = datetime.now(UTC) - timedelta(days=days)
    rows = db.scalars(select(NewsItem).where(NewsItem.state == "ok",
                                             func.coalesce(NewsItem.published_at, NewsItem.created_at) >= since)
                      .order_by(func.coalesce(NewsItem.published_at, NewsItem.created_at).desc()))
    return [n for n in rows if (n.summary or {}).get("impact_level") == "high"][:5]


def toggle_read(db: Session, n: NewsItem) -> None:
    if n.status == "read":
        n.status, n.read_at = "todo", None
    else:
        n.status, n.read_at = "read", datetime.now(UTC)
    db.commit()


def delete_item(db: Session, n: NewsItem, now: datetime | None = None) -> None:
    """소식 하나를 지운다. 다음 갱신 때 같은 글을 다시 가져오지 않도록 '본 적 있음'에 남긴다."""
    if db.get(NewsSeen, (n.source_id, n.guid)) is None:
        db.add(NewsSeen(source_id=n.source_id, guid=n.guid, deleted_at=now or datetime.now(UTC)))
    db.delete(n)
    db.commit()


def toggle_star(db: Session, n: NewsItem) -> None:
    n.starred = not n.starred
    db.commit()


# ---------- 소식처 ----------


class SourceError(ValueError):
    pass


def add_source(db: Session, url: str, name: str, company: str, kind: str, fetch=None) -> NewsSource:
    fetch = fetch or newsfeed.fetch  # 실행할 때 찾는다(테스트에서 바꿀 수 있게)
    url = url.strip()
    if not url.startswith(("https://", "http://")):
        raise SourceError("http(s)로 시작하는 RSS/Atom 피드 주소를 넣어 주세요.")
    if db.scalar(select(NewsSource).where(NewsSource.url == url)):
        raise SourceError("이미 등록된 피드예요.")
    if not company.strip():
        raise SourceError("회사 이름을 적어 주세요.")
    try:
        entries = fetch(url)
    except newsfeed.FeedError as exc:
        raise SourceError(f"피드를 확인하지 못했어요: {exc}") from exc
    if not entries:
        raise SourceError("피드에 글이 없어요. 주소를 확인해 주세요.")
    src = NewsSource(url=url[:500], name=(name.strip() or f"{company.strip()} 피드")[:200],
                     company=company.strip()[:80], kind=kind if kind in KIND_LABELS else "news")
    db.add(src)
    db.commit()
    return src
