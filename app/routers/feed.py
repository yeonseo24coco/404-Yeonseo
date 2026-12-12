"""버니 광장: 디버니가 역할별로 보고하는 피드.

GET  /feed                 피드(열 때 할 일을 맞추고, 때가 됐으면 아침 브리핑을 만든다)
POST /feed/{id}/done       할 일 끝냄/되돌림 (HTMX, 피드 전체를 다시 그린다)
"""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import FeedPost
from app.security import require_page_user
from app.services import feed as svc
from app.templating import KST, templates

router = APIRouter(dependencies=[Depends(require_page_user)])


def _page(request: Request, db: Session, who: str | None):
    settings = get_settings()
    now = datetime.now(UTC).astimezone(KST)
    svc.refresh(db, settings)
    role = who if who in svc.ROLES else None
    posts = svc.list_posts(db, role)
    unread = {p.id for p in posts if p.read_at is None}
    ctx = {
        "posts": posts, "unread": unread, "who": role, "roles": svc.ROLES, "hints": svc.ROLE_HINTS,
        "kinds": svc.KIND_LABELS, "counts": svc.role_counts(db), "todos": svc.open_todos(db),
        "done": svc.done_today(db), "n": svc.numbers(db, settings), "stuck_days": svc.STUCK_DAYS,
        "today": now.date().isoformat(), "yesterday": (now - timedelta(days=1)).date().isoformat(),
    }
    svc.mark_read(db, posts)  # 화면에는 '새 글' 표시를 남기고, 다음에 열 때부터 읽은 글로 본다
    return templates.TemplateResponse(request, "feed.html", ctx)


@router.get("/feed", response_class=HTMLResponse)
def feed_page(request: Request, who: str | None = None, db: Session = Depends(get_db)):
    return _page(request, db, who)


@router.post("/feed/{pid}/done", response_class=HTMLResponse)
def feed_done(request: Request, pid: int, who: str = Form(""), db: Session = Depends(get_db)):
    p = db.get(FeedPost, pid)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "글을 찾을 수 없습니다")
    svc.toggle_done(db, p)
    return _page(request, db, who or None)
