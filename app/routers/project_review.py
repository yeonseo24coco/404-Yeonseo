"""디버니 프로젝트 리뷰 화면(면접 노트의 🔍 탭).

GET  /interview/review                     리뷰 받기 폼 + 지난 리뷰 목록 + 선택한 리뷰 카드
POST /interview/review                     저장소 훑기 → 디버니 리뷰 → 저장 → 카드만 다시 그림(HTMX)
POST /interview/review/{id}/question       면접 예상 질문 하나를 질문 답변 노트로 보내기
"""

import re

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.project_review import ReviewError, review_repo
from app.config import get_settings
from app.db import get_db
from app.models import InterviewQuestion, ProjectReview, ResumeProject
from app.routers import agent as agent_router
from app.security import require_page_user
from app.services import github_repo as gh
from app.services import questions as qs_svc
from app.templating import templates

router = APIRouter(dependencies=[Depends(require_page_user)])


def _history(db: Session) -> list[ProjectReview]:
    return list(db.scalars(select(ProjectReview).order_by(ProjectReview.created_at.desc(), ProjectReview.id.desc()).limit(20)))


def _previous(db: Session, repo: str, before_id: int | None = None) -> ProjectReview | None:
    q = select(ProjectReview).where(func.lower(ProjectReview.repo) == repo.lower())
    if before_id:
        q = q.where(ProjectReview.id < before_id)
    return db.scalar(q.order_by(ProjectReview.id.desc()).limit(1))


def _focus_hint(db: Session, repo: str) -> str:
    """이력서 초안에 같은 이름의 프로젝트가 있으면 그 '역할'을 담당 영역으로 제안한다."""
    name = repo.split("/")[-1].lower()
    for p in db.scalars(select(ResumeProject)):
        if re.sub(r"[^a-z0-9]", "", p.project.lower()) == re.sub(r"[^a-z0-9]", "", name) and p.role.strip():
            return p.role.strip()
    return ""


def _added_questions(db: Session) -> set[str]:
    return set(db.scalars(select(InterviewQuestion.question)))


def _card_ctx(db: Session, r: ProjectReview | None, error: str | None = None) -> dict:
    prev = _previous(db, r.repo, r.id) if r else None
    return {"r": r, "prev": prev, "error": error, "added": _added_questions(db), "history": _history(db)}


@router.get("/interview/review", response_class=HTMLResponse)
def review_page(request: Request, id: int | None = None, repo: str = "", db: Session = Depends(get_db)):
    history = _history(db)
    r = db.get(ProjectReview, id) if id else (history[0] if history else None)
    ctx = _card_ctx(db, r)
    ctx.update(repo_input=repo or (r.repo if r else ""), focus_input=_focus_hint(db, repo or (r.repo if r else "")))
    return templates.TemplateResponse(request, "project_review.html", ctx)


@router.post("/interview/review", response_class=HTMLResponse)
def review_run(request: Request, repo: str = Form(""), focus: str = Form(""), db: Session = Depends(get_db)):
    try:
        snap = gh.fetch(repo)
    except gh.RepoError as exc:
        return templates.TemplateResponse(request, "_review_card_response.html", _card_ctx(db, None, str(exc)))
    prev = _previous(db, snap.full_name)
    prev_weak = [w["title"] for w in (prev.result.get("weaknesses") or [])] if prev else []
    settings = get_settings()
    try:
        res = review_repo(db, agent_router.make_client(settings), settings, snap, focus=focus,
                          previous_weaknesses=prev_weak)
    except ReviewError as exc:
        return templates.TemplateResponse(request, "_review_card_response.html", _card_ctx(db, None, str(exc)))
    result = res.review.model_dump()
    result["meta"] = {"branch": snap.default_branch, "files": len(snap.paths), "private": snap.private,
                      "languages": snap.languages}
    row = ProjectReview(repo=snap.full_name, repo_url=snap.url, head_sha=snap.head_sha, focus=focus.strip()[:300],
                        checks=snap.checks, result=result, cost_usd=res.cost_usd)
    db.add(row)
    db.commit()
    db.refresh(row)
    return templates.TemplateResponse(request, "_review_card_response.html", _card_ctx(db, row))


@router.post("/interview/review/{rid}/question", response_class=HTMLResponse)
def review_question(rid: int, index: int = Form(...), db: Session = Depends(get_db)):
    r = db.get(ProjectReview, rid)
    qs_list = (r.result.get("questions") or []) if r else []
    if r is None or not (0 <= index < len(qs_list)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "질문을 찾을 수 없습니다")
    item = qs_list[index]
    if item["question"] not in _added_questions(db):
        qs_svc.create(db, "tech", item["question"], topic=r.repo.split("/")[-1][:40],
                      note=f"프로젝트 리뷰에서: {item.get('why', '')}".strip(), source="프로젝트 리뷰")
    return HTMLResponse('<a class="mini done" href="/interview/questions?q='
                        + _q(item["question"][:20]) + '">✓ 질문 답변 노트에 추가됨</a>')


def _q(text: str) -> str:
    from urllib.parse import quote
    return quote(text)
