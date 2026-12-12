"""버니 광장: 디버니가 역할별로 나에게 보고하는 피드.

LLM을 부르지 않는다. 이미 DB에 있는 갱신 결과·기록 상태·사용량을 모아 글로 만든다.

- 아침 브리핑(brief): 7시 갱신이 끝나면 하루 한 번. "오늘 할 일 N개"와 숫자 몇 줄.
- 확인 필요(todo): 영향 큰 AI 소식, 오래 못 푼 기록, 원인 칸이 빈 기록, 방식 제안, 오늘 요약된 영상.
  가리키는 대상이 해결되면(소식 읽음, 기록 해결 …) 할 일도 저절로 끝난다(done_by='auto').
- 알림(notice): 디버니 비용이 하루 한도의 80%를 넘었을 때.
같은 보고는 key로 한 번만 만든다. 60일 지난 글은 지운다.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.agent.usage import spent_today
from app.models import ApproachSuggestion, Entry, FeedPost, NewsItem, YtRun, YtVideo
from app.services import news
from app.templating import KST

ROLES: dict[str, tuple[str, str]] = {
    "main": ("디버니", "🐰"),
    "study": ("공부 버니", "📺"),
    "news": ("소식 버니", "📰"),
    "note": ("기록 버니", "🔧"),
    "money": ("살림 버니", "🪙"),
}
ROLE_HINTS = {"main": "브리핑", "study": "영상", "news": "AI 소식", "note": "기록·방식", "money": "비용"}
KIND_LABELS = {"brief": "아침 브리핑", "todo": "확인 필요", "notice": "알림"}

BRIEF_HOUR = 7
STUCK_DAYS = 3  # 못 푼 기록을 며칠 안 건드리면 알려 줄지
MAX_ENTRY_TODOS = 3  # 기록 관련 할 일은 한 번에 이만큼만 열어 둔다
BUDGET_ALERT = 0.8
KEEP_DAYS = 60


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(UTC)


def _day_start(now: datetime) -> datetime:
    return now.astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0)


def _day_key(now: datetime) -> str:
    return now.astimezone(KST).date().isoformat()


def _add(db: Session, **kw) -> FeedPost | None:
    if db.scalar(select(FeedPost.id).where(FeedPost.key == kw["key"])):
        return None
    post = FeedPost(**kw)
    db.add(post)
    db.flush()
    return post


# ---------- 할 일 ----------


def _resolved(db: Session, p: FeedPost) -> bool:
    """할 일이 가리키는 대상이 이미 해결됐는지."""
    if p.ref_kind == "news":
        n = db.get(NewsItem, p.ref_id)
        return n is None or n.status == "read"
    if p.ref_kind == "entry-stuck":
        e = db.get(Entry, p.ref_id)
        return e is None or e.status != "unresolved"
    if p.ref_kind == "entry-cause":
        e = db.get(Entry, p.ref_id)
        return e is None or bool(e.cause.strip())
    if p.ref_kind == "suggest":
        return not db.scalar(select(func.count()).where(ApproachSuggestion.status == "pending"))
    if p.ref_kind == "videos":
        start = _day_start(p.created_at)
        return not db.scalar(select(func.count()).where(
            YtVideo.summarized_at >= start, YtVideo.summarized_at < start + timedelta(days=1), YtVideo.status == "todo"))
    return False


def _entry_todos(db: Session, now: datetime) -> None:
    open_n = db.scalar(select(func.count()).where(
        FeedPost.kind == "todo", FeedPost.done_at.is_(None), FeedPost.ref_kind.in_(("entry-stuck", "entry-cause")))) or 0
    room = MAX_ENTRY_TODOS - open_n
    if room <= 0:
        return
    seen = set(db.scalars(select(FeedPost.key).where(FeedPost.key.like("entry-%"))))
    stuck = db.scalars(select(Entry).where(Entry.status == "unresolved",
                                           Entry.updated_at < now - timedelta(days=STUCK_DAYS))
                       .order_by(Entry.updated_at.desc()))
    for e in stuck:
        if room <= 0:
            return
        if f"entry-stuck:{e.id}" in seen:
            continue
        days = (now - e.updated_at).days
        _add(db, role="note", kind="todo", key=f"entry-stuck:{e.id}", ref_kind="entry-stuck", ref_id=e.id,
             title=f"No.{e.id:03d} 아직 못 풀었어요",
             body=f"「{e.title}」을 마지막으로 고친 지 {days}일 지났어요. 새로 알게 된 게 있으면 시도한 것에 적어 두세요.",
             actions=[{"label": f"No.{e.id:03d} 열기", "href": f"/entries/{e.id}"}])
        room -= 1
    no_cause = db.scalars(select(Entry).where(Entry.status == "resolved", Entry.cause == "")
                          .order_by(Entry.updated_at.desc()))
    for e in no_cause:
        if room <= 0:
            return
        if f"entry-cause:{e.id}" in seen:
            continue
        _add(db, role="note", kind="todo", key=f"entry-cause:{e.id}", ref_kind="entry-cause", ref_id=e.id,
             title=f"No.{e.id:03d} 원인 칸이 비어 있어요",
             body=f"「{e.title}」은 해결됐는데 원인이 없어요. 원인이 있어야 면접에서 설명하기 쉬워요.",
             actions=[{"label": "원인 채우기", "href": f"/entries/{e.id}/edit"}])
        room -= 1


def sync_todos(db: Session, settings, now: datetime | None = None) -> None:
    now = _now(now)
    # 1) 이미 해결된 할 일은 저절로 끝낸다
    for p in db.scalars(select(FeedPost).where(FeedPost.done_at.is_(None), FeedPost.ref_kind != "")):
        if _resolved(db, p):
            p.done_at, p.done_by = now, "auto"

    # 2) 새 할 일
    for n in news.impact_items(db, days=3):
        if n.status == "read":
            continue
        _add(db, role="news", kind="todo", key=f"news:{n.id}", ref_kind="news", ref_id=n.id,
             title=f"영향 큰 소식: {n.title}"[:300],
             body=(n.summary or {}).get("impact", "") or "내 프로젝트가 쓰는 서비스에 변화가 있어요.",
             actions=[a for a in [{"label": "원문 보기", "href": n.url} if n.url else None,
                                  {"label": "AI 소식", "href": "/study/news"}] if a])

    _entry_todos(db, now)

    pending = list(db.scalars(select(ApproachSuggestion.id).where(ApproachSuggestion.status == "pending")
                              .order_by(ApproachSuggestion.id)))
    if pending:
        _add(db, role="note", kind="todo", key=f"suggest:{pending[0]}", ref_kind="suggest", ref_id=pending[0],
             title=f"방식 제안 {len(pending)}개를 봐 주세요",
             body="기록을 읽고 반복해서 쓴 방식을 찾아 왔어요. 맞는 것만 저장해 주세요.",
             actions=[{"label": "제안 보기", "href": "/approaches"}])

    start = _day_start(now)
    today_videos = db.scalar(select(func.count()).where(YtVideo.summarized_at >= start, YtVideo.status == "todo")) or 0
    if today_videos:
        _add(db, role="study", kind="todo", key=f"videos:{_day_key(now)}", ref_kind="videos",
             title=f"오늘 요약된 영상 {today_videos}개",
             body="요약만 먼저 읽고, 끌리는 것만 영상으로 보세요.",
             actions=[{"label": "영상 보기", "href": "/study"}])

    budget = float(settings.agent_daily_budget_usd)
    spent = float(spent_today(db, now))
    if budget and spent >= budget * BUDGET_ALERT:
        _add(db, role="money", kind="notice", key=f"budget:{_day_key(now)}",
             title=f"오늘 디버니 비용이 한도의 {round(spent / budget * 100)}%예요",
             body=f"${spent:.3f} / ${budget:.2f}. 한도를 넘으면 오늘은 채팅이 멈춰요.",
             actions=[{"label": "사용량 보기", "href": "/"}])


# ---------- 아침 브리핑 ----------


def _today_run(db: Session, now: datetime) -> YtRun | None:
    start = _day_start(now)
    return db.scalar(select(YtRun).where(YtRun.started_at >= start, YtRun.finished_at.isnot(None))
                     .order_by((YtRun.kind == "daily").desc(), YtRun.started_at.desc()).limit(1))


def brief_due(db: Session, settings, now: datetime | None = None) -> bool:
    """브리핑을 만들 때가 됐는지. 7시 갱신이 켜져 있으면 갱신이 끝난 뒤(늦어도 9시)에 만든다."""
    from app.services import study  # study가 갱신 끝에 이 모듈을 부르므로 늦게 가져온다

    now = _now(now)
    hour = now.astimezone(KST).hour
    if hour < BRIEF_HOUR or db.scalar(select(FeedPost.id).where(FeedPost.key == f"brief:{_day_key(now)}")):
        return False
    if settings.youtube_digest and hour < 9 and (study.running(db) or study.daily_due(db, settings, now)):
        return False
    return True


def make_brief(db: Session, settings, now: datetime | None = None) -> FeedPost | None:
    now = _now(now)
    if not brief_due(db, settings, now):
        return None
    items: list[dict] = []
    run = _today_run(db, now)
    videos_todo = db.scalar(select(func.count()).where(YtVideo.status == "todo", YtVideo.state == "ok")) or 0
    study_text = f"볼 영상 {videos_todo}개"
    if run:
        study_text = f"새 영상 {run.summarized}개 요약 · " + study_text
    items.append({"tag": "공부", "text": study_text, "href": "/study"})

    news_todo = db.scalar(select(func.count()).where(NewsItem.status == "todo")) or 0
    high = sum(1 for n in news.impact_items(db, days=1) if n.status != "read")
    items.append({"tag": "소식", "text": f"안 읽은 소식 {news_todo}건" + (f" · 영향 큰 소식 {high}건" if high else ""),
                  "href": "/study/news"})

    unresolved = db.scalar(select(func.count()).where(Entry.status == "unresolved")) or 0
    if unresolved:
        oldest = db.scalar(select(Entry).where(Entry.status == "unresolved").order_by(Entry.updated_at).limit(1))
        days = (now - oldest.updated_at).days
        items.append({"tag": "기록", "text": f"못 푼 기록 {unresolved}개 · 가장 오래된 No.{oldest.id:03d} ({days}일째)",
                      "href": "/entries?status=unresolved"})
    else:
        items.append({"tag": "기록", "text": "못 푼 기록이 없어요 👏", "href": "/entries"})

    pending = db.scalar(select(func.count()).where(ApproachSuggestion.status == "pending")) or 0
    if pending:
        items.append({"tag": "방식", "text": f"방식 제안 {pending}개 대기", "href": "/approaches"})

    yesterday = float(spent_today(db, now - timedelta(days=1)))
    items.append({"tag": "비용", "text": f"어제 디버니 비용 ${yesterday:.3f}", "href": "/"})

    if run and run.message:
        items.append({"tag": "갱신", "text": f"갱신 중 문제가 있었어요: {run.message[:80]}", "href": "/study"})

    open_n = db.scalar(select(func.count()).where(FeedPost.kind == "todo", FeedPost.done_at.is_(None))) or 0
    body = "좋은 아침이에요! 밤사이 다녀온 결과예요. " + (
        f"오늘 할 일은 {open_n}개예요." if open_n else "오늘은 급한 일이 없어요 🎉")
    return _add(db, role="main", kind="brief", key=f"brief:{_day_key(now)}", title="아침 브리핑", body=body, items=items)


# ---------- 화면 ----------


def refresh(db: Session, settings, now: datetime | None = None) -> None:
    """지울 것 지우고, 할 일을 맞추고, 때가 됐으면 브리핑을 만든다. 피드를 열 때와 7시 갱신 뒤에 부른다."""
    now = _now(now)
    db.execute(delete(FeedPost).where(FeedPost.created_at < now - timedelta(days=KEEP_DAYS)))
    sync_todos(db, settings, now)
    make_brief(db, settings, now)
    db.commit()


def list_posts(db: Session, role: str | None = None, limit: int = 50) -> list[FeedPost]:
    q = select(FeedPost)
    if role in ROLES:
        q = q.where(FeedPost.role == role)
    return list(db.scalars(q.order_by(FeedPost.created_at.desc(), FeedPost.id.desc()).limit(limit)))


def open_todos(db: Session) -> list[FeedPost]:
    return list(db.scalars(select(FeedPost).where(FeedPost.kind == "todo", FeedPost.done_at.is_(None))
                           .order_by(FeedPost.created_at, FeedPost.id)))


def done_today(db: Session, now: datetime | None = None) -> list[FeedPost]:
    start = _day_start(_now(now))
    return list(db.scalars(select(FeedPost).where(FeedPost.kind == "todo", FeedPost.done_at >= start)
                           .order_by(FeedPost.done_at.desc())))


def role_counts(db: Session) -> dict[str, int]:
    """역할별 안 읽은 글 수."""
    return dict(db.execute(select(FeedPost.role, func.count()).where(FeedPost.read_at.is_(None))
                           .group_by(FeedPost.role)).all())


def mark_read(db: Session, posts: list[FeedPost], now: datetime | None = None) -> None:
    now = _now(now)
    for p in posts:
        if p.read_at is None:
            p.read_at = now
    db.commit()


def toggle_done(db: Session, p: FeedPost, now: datetime | None = None) -> None:
    if p.done_at:
        p.done_at, p.done_by = None, ""
    else:
        p.done_at, p.done_by = _now(now), "me"
    db.commit()


@dataclass
class Numbers:
    today: float
    week: float
    budget: float
    videos_todo: int
    news_todo: int


def numbers(db: Session, settings, now: datetime | None = None) -> Numbers:
    now = _now(now)
    start = _day_start(now)
    week = sum(float(spent_today(db, start + timedelta(days=-i, hours=12))) for i in range(start.weekday() + 1))
    return Numbers(
        today=float(spent_today(db, now)), week=week, budget=float(settings.agent_daily_budget_usd),
        videos_todo=db.scalar(select(func.count()).where(YtVideo.status == "todo", YtVideo.state == "ok")) or 0,
        news_todo=db.scalar(select(func.count()).where(NewsItem.status == "todo")) or 0,
    )
