"""첫 화면(검색 + 한눈에)과 한 번에 찾기.

GET /          큰 검색창, 숫자 4개(기록·볼 영상·면접 답·방식 제안), 최근 활동, 오늘 디버니 사용량
GET /search    기록·영상·AI 소식·용어·문제해결 방식을 한 번에 찾기
"""

from datetime import datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.usage import today_usage
from app.config import get_settings
from app.db import get_db
from app.models import Approach, ApproachSuggestion, Entry, InterviewQuestion, NewsItem, YtVideo
from app.security import require_page_user
from app.services import entries as svc
from app.services.unified_search import search_all
from app.templating import templates

router = APIRouter(dependencies=[Depends(require_page_user)])


def _count(db: Session, *where) -> int:
    return db.scalar(select(func.count()).where(*where)) or 0


def _stats(db: Session) -> dict:
    return {
        "entries": _count(db, Entry.id.isnot(None)),
        "unresolved": _count(db, Entry.status == "unresolved"),
        "videos_todo": _count(db, YtVideo.status == "todo", YtVideo.state == "ok"),
        "news_todo": _count(db, NewsItem.status == "todo"),
        "questions": _count(db, InterviewQuestion.id.isnot(None)),
        "answered": _count(db, InterviewQuestion.answer != ""),
        "starred": _count(db, Entry.starred.is_(True)),
        "suggestions": _count(db, ApproachSuggestion.status == "pending"),
        "approaches": _count(db, Approach.id.isnot(None)),
    }


def _recent(db: Session, limit: int = 6) -> list[dict]:
    """최근 활동: 고친 기록, 요약된 영상, 고친 방식을 시간순으로 섞는다."""
    out: list[tuple[datetime, dict]] = []
    for e in db.scalars(select(Entry).order_by(Entry.updated_at.desc()).limit(limit)):
        out.append((e.updated_at, {"kind": "기록", "cls": "", "title": e.title, "url": f"/entries/{e.id}", "at": e.updated_at}))
    for v in db.scalars(select(YtVideo).where(YtVideo.summarized_at.isnot(None))
                        .order_by(YtVideo.summarized_at.desc()).limit(3)):
        out.append((v.summarized_at, {"kind": "영상", "cls": "v", "title": v.title, "url": "/study", "at": v.summarized_at}))
    for a in db.scalars(select(Approach).order_by(Approach.updated_at.desc()).limit(3)):
        out.append((a.updated_at, {"kind": "방식", "cls": "r", "title": a.title, "url": f"/approaches?id={a.id}", "at": a.updated_at}))
    out.sort(key=lambda x: x[0], reverse=True)
    return [d for _, d in out[:limit]]


def _lines(s: dict, usage) -> list[str]:
    """첫 화면 디버니 말풍선. 지금 상황에 맞는 말만 골라 돌아가며 보여 준다."""
    lines = ["오늘은 어떤 오류야? 메시지를 붙여 넣어 봐"]
    if s["videos_todo"]:
        lines.append(f"볼 영상이 {s['videos_todo']}개 있어 📺")
    if s["suggestions"]:
        lines.append(f"내가 찾은 방식 {s['suggestions']}개, 봐 줄래?")
    if s["questions"] and s["answered"] < s["questions"]:
        lines.append(f"면접 답 {s['answered']}/{s['questions']}개! 하나만 더 써 볼까?")
    if s["unresolved"]:
        lines.append(f"아직 못 푼 기록이 {s['unresolved']}개 있어")
    if usage.calls:
        lines.append(f"오늘 나는 {usage.calls}번 일했어 (${float(usage.cost):.3f})")
    return lines


@router.get("/", response_class=HTMLResponse)
def home(request: Request, db: Session = Depends(get_db)):
    tags = sorted(svc.list_tags(db), key=lambda kv: (-kv[1], kv[0]))[:6]
    usage = today_usage(db)
    budget = float(get_settings().agent_daily_budget_usd)
    pct = min(100.0, float(usage.cost) / budget * 100) if budget else 0.0
    stats = _stats(db)
    return templates.TemplateResponse(request, "home.html", {
        "s": stats, "recent": _recent(db), "usage": usage, "budget": budget, "lines": _lines(stats, usage),
        "pct": max(pct, 1.0) if usage.cost else 0.0, "tags": [t for t, _ in tags],
    })


@router.get("/search", response_class=HTMLResponse)
def search(request: Request, q: str = "", db: Session = Depends(get_db)):
    groups = search_all(db, q)
    return templates.TemplateResponse(request, "search.html", {
        "q": q.strip(), "groups": groups, "total": sum(g.total for g in groups),
    })
