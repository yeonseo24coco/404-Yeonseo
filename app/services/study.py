"""AI 공부: 영상 목록·이번 주 진행, 갱신(RSS → 자막 → 요약), 매일 07:00 자동 갱신.

갱신 규칙
- 처음 확인하는 채널: 최근 7일 안의 영상 중 최신 2개만(과거 영상이 한꺼번에 쌓이지 않게).
- 그 뒤: 마지막 확인 하루 전 이후에 올라온 영상(PC가 꺼져 있었어도 RSS 최근 15개 안이면 따라잡음).
- Shorts는 저장하지 않는다. 요약은 한 번에 youtube_max_per_run개까지, 최신 영상부터. 남은 건 다음 갱신 때.
- 자동 갱신은 앱 안의 백그라운드 스레드가 1분마다 확인한다. 07:00이 지났고 오늘(한국 시간) 자동 갱신을
  아직 안 했으면 실행한다. 그래서 7시에 PC가 꺼져 있었으면 켠 뒤 바로 그날 몫을 채운다.
"""

import logging
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.agent import study_ai
from app.models import ModelNote, StudyTerm, YtChannel, YtRun, YtSeen, YtVideo
from app.services import news, newsfeed, youtube
from app.templating import KST

logger = logging.getLogger(__name__)

STAGES: list[tuple[str, str]] = [
    ("basics", "① 기초"),
    ("models", "② 모델·벤치마크"),
    ("agents", "③ 에이전트·구현"),
    ("industry", "④ 현업·인터뷰"),
]
STAGE_LABELS = dict(STAGES)
STATUSES: list[tuple[str, str]] = [("todo", "볼 것"), ("watched", "봤음"), ("starred", "★ 중요")]
FIRST_DAYS, FIRST_LIMIT = 7, 2
STALE_RUN = timedelta(minutes=30)

_run_lock = threading.Lock()


# ---------- 목록·통계 ----------


def _kst_day_start(now: datetime | None = None) -> datetime:
    now = (now or datetime.now(UTC)).astimezone(KST)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def _week_start(now: datetime | None = None) -> datetime:
    d = _kst_day_start(now)
    return d - timedelta(days=d.weekday())  # 월요일


def list_videos(db: Session, stage: str | None = None, status: str = "todo", term: str | None = None,
                limit: int = 60) -> list[YtVideo]:
    q = select(YtVideo)
    if stage in STAGE_LABELS:
        q = q.where(YtVideo.stage == stage)
    if status == "starred":
        q = q.where(YtVideo.starred.is_(True))
    elif status in ("todo", "watched"):
        q = q.where(YtVideo.status == status)
    rows = list(db.scalars(q.order_by(YtVideo.published_at.desc()).limit(limit * 3 if term else limit)))
    if term:
        t = term.lower()
        rows = [v for v in rows if t in [x.lower() for x in (v.summary or {}).get("terms", [])]][:limit]
    return rows


def group_by_day(videos: list[YtVideo]) -> list[tuple[str, list[YtVideo]]]:
    today = _kst_day_start().date()
    out: list[tuple[str, list[YtVideo]]] = []
    for v in videos:
        d = v.published_at.astimezone(KST).date()
        label = "오늘" if d == today else "어제" if d == today - timedelta(days=1) else f"{d.month}월 {d.day}일"
        label += f" ({'월화수목금토일'[d.weekday()]})"
        if out and out[-1][0] == label:
            out[-1][1].append(v)
        else:
            out.append((label, [v]))
    return out


def counts(db: Session) -> dict:
    by_stage = dict(db.execute(select(YtVideo.stage, func.count()).group_by(YtVideo.stage)).all())
    by_status = dict(db.execute(select(YtVideo.status, func.count()).group_by(YtVideo.status)).all())
    starred = db.scalar(select(func.count()).where(YtVideo.starred.is_(True))) or 0
    return {"stage": by_stage, "all": sum(by_stage.values()), "todo": by_status.get("todo", 0),
            "watched": by_status.get("watched", 0), "starred": starred}


@dataclass
class Week:
    total: int  # 이번 주에 올라온 영상
    watched: int  # 이번 주에 '봤음' 표시한 영상
    noted: int
    checked: int

    @property
    def percent(self) -> int:
        return min(100, round(self.watched * 100 / self.total)) if self.total else 0


def week(db: Session) -> Week:
    ws = _week_start()
    return Week(
        total=db.scalar(select(func.count()).where(YtVideo.published_at >= ws)) or 0,
        watched=db.scalar(select(func.count()).where(YtVideo.watched_at >= ws)) or 0,
        noted=db.scalar(select(func.count()).where(YtVideo.noted_at >= ws, YtVideo.my_note != "")) or 0,
        checked=db.scalar(select(func.count()).where(YtVideo.noted_at >= ws, YtVideo.note_feedback != {})) or 0,
    )


def study_spent_today(db: Session) -> float:
    start = _kst_day_start()
    # 오늘 요약했거나 오늘 정리를 확인받은 영상의 비용(근사치). 전체 디버니 예산은 따로 정확히 확인한다
    total = db.scalar(select(func.coalesce(func.sum(YtVideo.cost_usd), 0)).where(
        or_(YtVideo.summarized_at >= start, YtVideo.noted_at >= start)))
    return float(total or 0) + news.spent_today(db, start)


def last_run(db: Session) -> YtRun | None:
    return db.scalar(select(YtRun).order_by(YtRun.started_at.desc()).limit(1))


def running(db: Session) -> YtRun | None:
    """끝나지 않은 갱신(30분 넘게 안 끝난 건 멈춘 것으로 보고 무시)."""
    return db.scalar(select(YtRun).where(YtRun.finished_at.is_(None),
                                         YtRun.started_at > datetime.now(UTC) - STALE_RUN)
                     .order_by(YtRun.started_at.desc()).limit(1))


# ---------- 상태 바꾸기 ----------


def toggle_watched(db: Session, v: YtVideo) -> None:
    if v.status == "watched":
        v.status, v.watched_at = "todo", None
    else:
        v.status, v.watched_at = "watched", datetime.now(UTC)
    db.commit()


def toggle_star(db: Session, v: YtVideo) -> None:
    v.starred = not v.starred
    db.commit()


def save_note(db: Session, v: YtVideo, note: str) -> None:
    note = note.strip()[:3000]
    if note != v.my_note:
        v.my_note = note
        v.note_feedback = {}  # 고쳐 쓰면 이전 확인은 지운다
    v.noted_at = datetime.now(UTC)
    db.commit()


def check_note(db: Session, v: YtVideo, client, settings) -> None:
    """디버니 확인. 실패하면 StudyAIError."""
    res = study_ai.check_note(db, client, settings, title=v.title, summary=v.summary, note=v.my_note,
                              study_spent=study_spent_today(db))
    v.note_feedback = res.data
    v.cost_usd = (v.cost_usd or 0) + res.cost_usd
    v.noted_at = datetime.now(UTC)
    db.commit()


# ---------- 채널 ----------


class ChannelError(ValueError):
    pass


def add_channel(db: Session, value: str, name: str, stage: str, fetch=None) -> YtChannel:
    fetch = fetch or youtube.fetch_feed  # 실행할 때 찾는다(테스트에서 바꿀 수 있게)
    cid = youtube.parse_channel_id(value)
    if not cid:
        raise ChannelError("channel_id(UC로 시작하는 24글자)나 그것이 들어 있는 채널 주소를 넣어 주세요.")
    if db.scalar(select(YtChannel).where(YtChannel.channel_id == cid)):
        raise ChannelError("이미 등록된 채널이에요.")
    if not name.strip():
        try:
            name = fetch(cid).name
        except youtube.YoutubeError as exc:
            raise ChannelError(str(exc)) from exc
    ch = YtChannel(channel_id=cid, name=(name.strip() or cid)[:200],
                   stage=stage if stage in STAGE_LABELS else "basics")
    db.add(ch)
    db.commit()
    return ch


# ---------- 갱신 ----------


def collect(db: Session, fetch=youtube.fetch_feed) -> tuple[int, list[str]]:
    """채널 RSS에서 새 영상을 저장한다. (새 영상 수, 실패한 채널 메시지)"""
    now = datetime.now(UTC)
    new, errors = 0, []
    known = set(db.scalars(select(YtVideo.video_id))) | set(db.scalars(select(YtSeen.video_id)))
    for ch in db.scalars(select(YtChannel).where(YtChannel.active.is_(True)).order_by(YtChannel.id)):
        try:
            feed = fetch(ch.channel_id)
        except youtube.YoutubeError as exc:
            errors.append(f"{ch.name}: {exc}")
            continue
        items = [i for i in feed.items if not i.is_short and i.video_id not in known]
        if ch.last_checked_at is None:
            items = [i for i in items if i.published_at >= now - timedelta(days=FIRST_DAYS)]
            items = sorted(items, key=lambda i: i.published_at, reverse=True)[:FIRST_LIMIT]
        else:
            items = [i for i in items if i.published_at >= ch.last_checked_at - timedelta(days=1)]
        for i in items:
            db.add(YtVideo(video_id=i.video_id, channel_id=ch.id, title=i.title or i.video_id, url=i.url,
                           published_at=i.published_at, stage=ch.stage))
            known.add(i.video_id)
            new += 1
        ch.last_checked_at = now
        db.commit()
    return new, errors


def summarize_pending(db: Session, client, settings, transcript=youtube.fetch_transcript) -> tuple[int, int, str]:
    """요약 안 된 영상을 최신부터 요약한다. (요약 수, 실패 수, 멈춘 이유)"""
    done = failed = 0
    stop = ""
    pending = list(db.scalars(select(YtVideo).where(YtVideo.state == "pending")
                              .order_by(YtVideo.published_at.desc()).limit(settings.youtube_max_per_run)))
    for i, v in enumerate(pending):
        if i and settings.youtube_transcript_delay:
            time.sleep(settings.youtube_transcript_delay)  # 자막 요청을 몰아서 보내면 유튜브가 막는다
        try:
            t = transcript(v.video_id)
        except youtube.YoutubeError as exc:
            if youtube.is_blocked(exc):
                stop = "유튜브가 잠시 자막 요청을 막았어요. 남은 영상은 다음 갱신 때 다시 해요."
                break
            v.state, v.error = "error", str(exc)
            failed += 1
            db.commit()
            continue
        if t is None:
            v.state, v.error = "no_transcript", "자막이 없어 요약하지 못했어요."
            db.commit()
            continue
        v.duration_sec = t.duration_sec
        try:
            res = study_ai.summarize(db, client, settings, title=v.title, channel=v.channel.name,
                                     stage_hint=v.stage, transcript=t.text, truncated=t.truncated,
                                     study_spent=study_spent_today(db))
        except study_ai.StudyAIError as exc:
            db.commit()
            if "한도" in str(exc) or "예산" in str(exc) or "API 키" in str(exc):
                stop = str(exc)  # 남은 영상은 다음 갱신 때
                break
            v.state, v.error = "error", str(exc)
            failed += 1
            db.commit()
            continue
        v.summary, v.stage = res.data, res.data.get("stage", v.stage)
        v.state, v.error = "ok", ""
        v.cost_usd = (v.cost_usd or 0) + res.cost_usd
        v.summarized_at = datetime.now(UTC)
        done += 1
        db.commit()
    return done, failed, stop


SEEN_DAYS, RUN_DAYS = 60, 90


def prune(db: Session, settings, now: datetime | None = None) -> int:
    """오래된 영상 정리. ★ 중요나 내 정리가 있는 영상은 지우지 않는다. 지운 수를 돌려준다."""
    now = now or datetime.now(UTC)
    keep = (YtVideo.starred.is_(False)) & (YtVideo.my_note == "")
    stale = select(YtVideo.video_id).where(keep, or_(
        (YtVideo.status == "todo") & (YtVideo.created_at < now - timedelta(days=settings.youtube_keep_days)),
        (YtVideo.status == "watched") & (YtVideo.watched_at < now - timedelta(days=settings.youtube_keep_watched_days)),
    ))
    ids = list(db.scalars(stale))
    if ids:
        known = set(db.scalars(select(YtSeen.video_id).where(YtSeen.video_id.in_(ids))))
        db.add_all(YtSeen(video_id=i, deleted_at=now) for i in ids if i not in known)
        db.execute(delete(YtVideo).where(YtVideo.video_id.in_(ids)))
    # RSS에는 최근 15개만 나오니 오래 기억할 필요가 없다
    db.execute(delete(YtSeen).where(YtSeen.deleted_at < now - timedelta(days=SEEN_DAYS)))
    db.execute(delete(YtRun).where(YtRun.started_at < now - timedelta(days=RUN_DAYS)))
    db.commit()
    return len(ids)


def run_digest(session_factory, client, settings, kind: str = "manual", fetch=youtube.fetch_feed,
               transcript=youtube.fetch_transcript, news_fetch=newsfeed.fetch) -> YtRun | None:
    """갱신 한 번. 이미 돌고 있으면 None."""
    if not _run_lock.acquire(blocking=False):
        return None
    try:
        with session_factory() as db:
            if running(db):
                return None
            run = YtRun(kind=kind)
            db.add(run)
            db.commit()
            try:
                run.pruned = prune(db, settings) + news.prune(db, settings)
                new, errors = collect(db, fetch)
                news_new, news_errors = news.collect(db, news_fetch)
                done, failed, stop = summarize_pending(db, client, settings, transcript)
                if not stop:
                    n_done, n_failed, stop = news.summarize_pending(db, client, settings, study_spent_today)
                    done, failed = done + n_done, failed + n_failed
                new += news_new
                errors += news_errors
                if not stop:
                    try:
                        explain_new_terms(db, client, settings)
                    except study_ai.StudyAIError as exc:
                        stop = f"용어 설명: {exc}"
                run.new_videos, run.summarized, run.failed = new, done, failed + len(errors)
                run.message = " / ".join([m for m in [stop, *errors[:3]] if m])[:1000]
            except Exception as exc:  # 갱신이 앱을 멈추지 않게
                logger.exception("AI 공부 갱신 실패")
                db.rollback()
                run.message = f"갱신 중 오류: {type(exc).__name__}"
            run.finished_at = datetime.now(UTC)
            db.commit()
            if kind == "daily":
                _publish_feed(db, settings)
            db.refresh(run)
            return run
    finally:
        _run_lock.release()


def _publish_feed(db: Session, settings) -> None:
    """7시 갱신이 끝나면 버니 광장에 아침 브리핑과 할 일을 올린다. 실패해도 갱신은 성공으로 둔다."""
    from app.services import feed  # feed가 이 모듈을 가져오므로 늦게 가져온다

    try:
        feed.refresh(db, settings)
    except Exception:
        logger.exception("버니 광장 브리핑 실패")
        db.rollback()


def daily_due(db: Session, settings, now: datetime | None = None) -> bool:
    now_kst = (now or datetime.now(UTC)).astimezone(KST)
    if now_kst.hour < settings.youtube_hour:
        return False
    today = _kst_day_start(now)
    done = db.scalar(select(func.count()).where(YtRun.kind == "daily", YtRun.started_at >= today))
    return not done


def start_scheduler(session_factory, make_client, get_settings) -> threading.Thread:
    def loop():
        time.sleep(20)  # 앱이 다 뜬 뒤에
        while True:
            try:
                settings = get_settings()
                if settings.youtube_digest:
                    with session_factory() as db:
                        due = daily_due(db, settings)
                    if due:
                        logger.info("AI 공부 자동 갱신 시작")
                        run_digest(session_factory, make_client(settings), settings, kind="daily")
            except Exception:
                logger.exception("AI 공부 스케줄러 오류")
            time.sleep(60)

    t = threading.Thread(target=loop, name="study-scheduler", daemon=True)
    t.start()
    return t


# ---------- 벤치마크 사전 ----------

TERM_KINDS: list[tuple[str, str]] = [
    ("benchmark", "벤치마크"), ("model", "모델"), ("tool", "도구·서비스"), ("concept", "개념"),
]
TERM_KIND_LABELS = dict(TERM_KINDS)
TERMS_PER_CALL = 25


def term_videos(db: Session) -> dict[str, list[YtVideo]]:
    """용어(소문자) → 그 용어가 나온 영상들(최신순)."""
    out: dict[str, list[YtVideo]] = {}
    for v in db.scalars(select(YtVideo).where(YtVideo.state == "ok").order_by(YtVideo.published_at.desc())):
        for t in (v.summary or {}).get("terms", []):
            out.setdefault(t.strip().lower(), []).append(v)
    return out


def term_candidates(db: Session, limit: int = TERMS_PER_CALL) -> list[dict]:
    """사전에 아직 없는 용어와, 처음 나온 영상의 제목·요약(설명 근거)."""
    known = {n.lower() for n in db.scalars(select(StudyTerm.name))}
    seen: dict[str, dict] = {}
    for v in db.scalars(select(YtVideo).where(YtVideo.state == "ok").order_by(YtVideo.published_at.desc())):
        for t in (v.summary or {}).get("terms", []):
            name = t.strip()[:80]
            key = name.lower()
            if name and key not in known and key not in seen:
                pts = " / ".join((v.summary or {}).get("points", [])[:3])
                seen[key] = {"name": name, "context": f"{v.title} — {pts}"[:500]}
    return list(seen.values())[:limit]


def explain_new_terms(db: Session, client, settings) -> int:
    items = term_candidates(db)
    if not items:
        return 0
    res = study_ai.explain_terms(db, client, settings, items=items, study_spent=study_spent_today(db))
    now = datetime.now(UTC)
    for t in res.data["items"]:
        db.add(StudyTerm(name=t["name"], kind=t["kind"], explain=t["explain"], caveat=t["caveat"],
                         source="ai", explained_at=now))
    db.commit()
    return len(res.data["items"])


def list_terms(db: Session, kind: str | None = None, q: str = "") -> list[StudyTerm]:
    stmt = select(StudyTerm)
    if kind in TERM_KIND_LABELS:
        stmt = stmt.where(StudyTerm.kind == kind)
    if q.strip():
        stmt = stmt.where(StudyTerm.name.ilike(f"%{q.strip()}%") | StudyTerm.explain.ilike(f"%{q.strip()}%"))
    return list(db.scalars(stmt.order_by(func.lower(StudyTerm.name))))


def term_counts(db: Session) -> dict:
    by = dict(db.execute(select(StudyTerm.kind, func.count()).group_by(StudyTerm.kind)).all())
    return {"kind": by, "all": sum(by.values()), "pending": len(term_candidates(db, limit=10_000))}


def update_term(db: Session, t: StudyTerm, field: str, value: str) -> None:
    if field not in ("explain", "caveat", "my_note", "kind"):
        raise ValueError(field)
    value = value.strip()[:2000]
    if field == "kind" and value not in TERM_KIND_LABELS:
        raise ValueError(value)
    setattr(t, field, value)
    if field in ("explain", "caveat"):
        t.source = "me"  # 내가 고친 설명
    db.commit()


# ---------- 모델 노트 ----------

MODEL_FIELDS = ("name", "vendor", "released", "strengths", "benchmarks", "price", "my_use", "links")


class ModelNoteError(ValueError):
    pass


def save_model(db: Session, values: dict, note: ModelNote | None = None) -> ModelNote:
    data = {k: (values.get(k) or "").strip() for k in MODEL_FIELDS}
    if not data["name"]:
        raise ModelNoteError("모델 이름을 적어 주세요.")
    data["name"], data["vendor"], data["released"] = data["name"][:120], data["vendor"][:120], data["released"][:40]
    clash = db.scalar(select(ModelNote).where(func.lower(ModelNote.name) == data["name"].lower()))
    if clash is not None and (note is None or clash.id != note.id):
        raise ModelNoteError("같은 이름의 모델 노트가 있어요.")
    note = note or ModelNote()
    for k, v in data.items():
        setattr(note, k, v)
    db.add(note)
    db.commit()
    return note


def model_videos(db: Session, note: ModelNote, limit: int = 8) -> list[YtVideo]:
    """이 모델 이름이 용어나 제목에 나온 영상."""
    key = note.name.strip().lower()
    out = []
    for v in db.scalars(select(YtVideo).where(YtVideo.state == "ok").order_by(YtVideo.published_at.desc())):
        terms = [t.lower() for t in (v.summary or {}).get("terms", [])]
        if key in terms or key in v.title.lower():
            out.append(v)
            if len(out) >= limit:
                break
    return out
