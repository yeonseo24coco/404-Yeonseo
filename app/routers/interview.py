"""면접 노트(4-A) 화면.

GET  /interview                      준비 현황, 키워드 지도, 프로젝트별 대표 사례, 선택한 STAR 카드
GET  /interview/cards/{id}/edit      STAR 카드 고치기(빈 칸은 자동 초안으로 채워 보여 줌)
POST /interview/cards/{id}/edit      저장
POST /interview/cards/{id}/practice  연습 1회 기록
POST /entries/{id}/star              ⭐ 대표 사례 표시 켜기/끄기
GET  /interview/summary              한 장 요약(인쇄용)
GET  /interview/summary.md           한 장 요약 Markdown 내려받기
"""

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.markdown_render import render_markdown
from app.security import require_page_user, safe_next_url
from app.services import entries as svc
from app.services import interview as iv
from app.templating import templates

router = APIRouter(dependencies=[Depends(require_page_user)])


def _entry_or_404(db: Session, entry_id: int):
    e = svc.get_entry(db, entry_id)
    if e is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "기록을 찾을 수 없습니다")
    return e


@router.get("/interview", response_class=HTMLResponse)
def interview_home(request: Request, project: str | None = None, entry: int | None = None,
                   db: Session = Depends(get_db)):
    b = iv.board(db, project)
    current_project = project or (b.projects[0][0] if b.projects else None)
    selected = None
    if entry is not None:
        selected = next((c for c in b.all_cards if c.entry.id == entry), None)
    if selected is None and b.cards:
        selected = b.cards[0]
    return templates.TemplateResponse(request, "interview.html", {
        "b": b, "current_project": current_project, "selected": selected,
        "STAR_KEYS": iv.STAR_KEYS, "STAR_LABELS": iv.STAR_LABELS, "STAR_NAMES": iv.STAR_NAMES,
        "qs": lambda **kw: urlencode({k: v for k, v in kw.items() if v is not None}),
    })


@router.get("/interview/cards/{entry_id}/edit", response_class=HTMLResponse)
def card_edit_page(request: Request, entry_id: int, db: Session = Depends(get_db)):
    e = _entry_or_404(db, entry_id)
    v = iv.card_view(db, e)
    return templates.TemplateResponse(request, "interview_edit.html", {
        "v": v, "STAR_KEYS": iv.STAR_KEYS, "STAR_LABELS": iv.STAR_LABELS, "STAR_NAMES": iv.STAR_NAMES,
    })


@router.post("/interview/cards/{entry_id}/edit")
def card_edit_submit(
    entry_id: int,
    situation: str = Form(""),
    task: str = Form(""),
    action: str = Form(""),
    result: str = Form(""),
    impact: str = Form(""),
    my_role: str = Form(""),
    db: Session = Depends(get_db),
):
    e = _entry_or_404(db, entry_id)
    iv.save_card(db, e, {"situation": situation, "task": task, "action": action, "result": result,
                         "impact": impact}, my_role)
    return RedirectResponse(f"/interview?{urlencode({'project': e.project or None, 'entry': e.id} if e.project else {'entry': e.id})}",
                            status_code=status.HTTP_303_SEE_OTHER)


@router.post("/interview/cards/{entry_id}/practice")
def card_practice(entry_id: int, next: str = Form("/interview"), db: Session = Depends(get_db)):
    iv.record_practice(db, _entry_or_404(db, entry_id))
    return RedirectResponse(safe_next_url(next), status_code=status.HTTP_303_SEE_OTHER)


@router.post("/entries/{entry_id}/star")
def toggle_star(entry_id: int, next: str = Form(""), db: Session = Depends(get_db)):
    e = _entry_or_404(db, entry_id)
    iv.toggle_star(db, e)
    return RedirectResponse(safe_next_url(next or f"/entries/{e.id}"), status_code=status.HTTP_303_SEE_OTHER)


@router.get("/interview/summary", response_class=HTMLResponse)
def summary_page(request: Request, db: Session = Depends(get_db)):
    md = iv.summary_markdown(db)
    return templates.TemplateResponse(request, "interview_summary.html", {"html": render_markdown(md)})


@router.get("/interview/summary.md")
def summary_md(db: Session = Depends(get_db)):
    return PlainTextResponse(
        iv.summary_markdown(db),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="interview-notes.md"'},
    )
