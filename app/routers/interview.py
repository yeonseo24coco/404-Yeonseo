"""면접 노트(4-A) 화면.

GET  /interview                      준비 현황, 키워드 지도, 프로젝트별 대표 사례, 선택한 STAR 카드
GET  /interview/cards/{id}/edit      STAR 카드 고치기(빈 칸은 자동 초안으로 채워 보여 줌)
POST /interview/cards/{id}/edit      저장
POST /interview/cards/{id}/practice  연습 1회 기록
POST /entries/{id}/star              ⭐ 대표 사례 표시 켜기/끄기
GET  /interview/summary              한 장 요약(인쇄용)
GET  /interview/summary.md           한 장 요약 Markdown 내려받기

질문 답변 노트(HTMX로 화면 일부만 바꾼다)
GET    /interview/questions                  목록(필터·검색은 목록 부분만 다시 그림)
POST   /interview/questions                  질문 추가 → 새 카드를 목록 맨 위에 끼움
POST   /interview/questions/{id}/answer      답 자동 저장 → '저장됨' 표시·상태·진행률만 바꿈
POST   /interview/questions/{id}/status      작성 중 / 완료 → 카드 다시 그림
POST   /interview/questions/{id}/grade       디버니 채점 → 카드 안 채점 칸과 점수 배지만 바꿈
POST   /interview/questions/{id}/edit        질문·주제·메모 고치기 → 카드 다시 그림
DELETE /interview/questions/{id}             삭제 → 카드 없앰
GET    /interview/questions.md               Markdown 내려받기
"""

from datetime import UTC, datetime

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.agent.grading import GradeError, grade_answer
from app.agent.interview_tools import RUBRIC, recent_practices
from app.config import get_settings
from app.routers import agent as agent_router
from app.db import get_db
from app.markdown_render import render_markdown
from app.security import require_page_user, safe_next_url
from app.services import entries as svc
from app.models import InterviewQuestion
from app.services import interview as iv
from app.services import questions as qs_svc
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
        "practices": recent_practices(db), "RUBRIC": RUBRIC,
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


# ---------- 질문 답변 노트 ----------


def _question_or_404(db: Session, qid: int) -> InterviewQuestion:
    row = db.get(InterviewQuestion, qid)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "질문을 찾을 수 없습니다")
    return row


def _numbers(db: Session) -> dict[int, int]:
    """카테고리 안에서의 번호(필터해도 번호가 바뀌지 않게)."""
    out = {}
    for cat in qs_svc.CATEGORIES:
        for i, r in enumerate(qs_svc.list_questions(db, category=cat), 1):
            out[r.id] = i
    return out


def _q_context(db: Session, **extra) -> dict:
    return {
        "CATEGORIES": qs_svc.CATEGORIES, "STATES": qs_svc.STATES, "seconds": qs_svc.seconds,
        "progress": qs_svc.progress(db), "numbers": _numbers(db), **extra,
    }


def _card(request: Request, db: Session, row: InterviewQuestion, *, open_card=True, error=None, oob_progress=True):
    return templates.TemplateResponse(request, "_q_card_response.html", _q_context(
        db, q=row, open_card=open_card, error=error, oob_progress=oob_progress))


@router.get("/interview/questions", response_class=HTMLResponse)
def questions_page(request: Request, cat: str | None = None, state: str | None = None, q: str | None = None,
                   db: Session = Depends(get_db)):
    rows = qs_svc.list_questions(db, cat, state, q)
    ctx = _q_context(db, rows=rows, cat=cat if cat in qs_svc.CATEGORIES else None,
                     state=state if state in qs_svc.STATES else None, q=q or "")
    template = "_q_list.html" if request.headers.get("hx-request") and request.headers.get("hx-target") == "q-list" \
        else "interview_questions.html"
    return templates.TemplateResponse(request, template, ctx)


@router.post("/interview/questions", response_class=HTMLResponse)
def question_create(request: Request, question: str = Form(""), category: str = Form("tech"),
                    topic: str = Form(""), note: str = Form(""), db: Session = Depends(get_db)):
    try:
        row = qs_svc.create(db, category, question, topic, note, source="직접 추가", sort_order=0)
    except ValueError as exc:
        return HTMLResponse(f'<p class="error" id="q-add-error" hx-swap-oob="true">{exc}</p>')
    return templates.TemplateResponse(request, "_q_created.html", _q_context(db, q=row, open_card=True))


@router.post("/interview/questions/{qid}/answer", response_class=HTMLResponse)
def question_answer(request: Request, qid: int, answer: str = Form(""), db: Session = Depends(get_db)):
    row = qs_svc.save_answer(db, _question_or_404(db, qid), answer)
    return templates.TemplateResponse(request, "_q_saved.html", _q_context(
        db, q=row, saved_at=datetime.now(UTC)))


@router.post("/interview/questions/{qid}/status", response_class=HTMLResponse)
def question_status(request: Request, qid: int, state: str = Form(...), answer: str | None = Form(None),
                    db: Session = Depends(get_db)):
    row = _question_or_404(db, qid)
    if answer is not None and answer != row.answer:
        qs_svc.save_answer(db, row, answer)  # 자동 저장 직전에 누른 경우에도 마지막 글을 먼저 저장
    try:
        qs_svc.set_status(db, row, state)
    except ValueError as exc:
        return _card(request, db, row, error=str(exc))
    return _card(request, db, row, open_card=state != "done")


@router.post("/interview/questions/{qid}/edit", response_class=HTMLResponse)
def question_edit(request: Request, qid: int, question: str = Form(""), topic: str = Form(""),
                  note: str = Form(""), category: str = Form("tech"), db: Session = Depends(get_db)):
    row = _question_or_404(db, qid)
    try:
        qs_svc.update_question(db, row, question, topic, note, category)
    except ValueError as exc:
        return _card(request, db, row, error=str(exc))
    return _card(request, db, row)


@router.delete("/interview/questions/{qid}", response_class=HTMLResponse)
def question_delete(request: Request, qid: int, db: Session = Depends(get_db)):
    row = _question_or_404(db, qid)
    db.delete(row)
    db.commit()
    return templates.TemplateResponse(request, "_q_progress.html", _q_context(db, oob=True))


@router.get("/interview/questions.md")
def questions_md(db: Session = Depends(get_db)):
    return PlainTextResponse(
        qs_svc.to_markdown(db),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="interview-questions.md"'},
    )

@router.post("/interview/questions/{qid}/grade", response_class=HTMLResponse)
def question_grade(request: Request, qid: int, answer: str | None = Form(None), db: Session = Depends(get_db)):
    row = _question_or_404(db, qid)
    if answer is not None and answer != row.answer:
        qs_svc.save_answer(db, row, answer)  # 채점 직전에 쓴 글까지 저장
    settings = get_settings()
    error = None
    try:
        result = grade_answer(db, agent_router.make_client(settings), settings, question=row.question,
                              category=row.category, note=row.note, answer=row.answer)
        row.grade = result.grade.model_dump()
        row.graded_at = datetime.now(UTC)
        row.graded_answer = row.answer
        db.commit()
    except GradeError as exc:
        error = str(exc)
    return templates.TemplateResponse(request, "_q_grade_response.html", _q_context(db, q=row, grade_error=error))