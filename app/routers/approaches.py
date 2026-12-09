"""나의 문제해결 방식 화면.

GET  /approaches?id=                       왼쪽 방식 목록 + 오른쪽 상세(문서형)
GET  /approaches/new · POST                새 방식
GET  /approaches/{id}/edit · POST          고치기
POST /approaches/{id}/delete               삭제
GET  /approaches/{id}/find?q=              근거로 붙일 기록 찾기(HTMX 조각)
POST /approaches/{id}/entries              근거 기록 붙이기 → 화면 다시 그림
POST /approaches/{id}/entries/{eid}/delete 근거 기록 떼기 → 화면 다시 그림
POST /entries/{eid}/discovery              이 문제는 누가 찾았나
POST /entries/{eid}/approaches             기록 화면에서 방식 연결
POST /entries/{eid}/approaches/{aid}/delete
GET  /approaches.md                        Markdown 내려받기

HTMX 요청은 화면 전체를 돌려주고 브라우저가 .ap-page 부분만 바꾼다(hx-select).
"""

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.agent.approach_suggest import SuggestError
from app.config import get_settings
from app.models import Approach, ApproachSuggestion, Entry
from app.routers import agent as agent_router
from app.security import require_page_user
from app.services import approaches as ap
from app.templating import templates

router = APIRouter(dependencies=[Depends(require_page_user)])


def _approach_or_404(db: Session, aid: int) -> Approach:
    a = db.get(Approach, aid)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "방식을 찾을 수 없습니다")
    return a


def _entry_or_404(db: Session, eid: int) -> Entry:
    e = db.get(Entry, eid)
    if e is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "기록을 찾을 수 없습니다")
    return e


def _page(request: Request, db: Session, selected_id: int | None = None, error: str | None = None,
          status_code: int = 200):
    groups = ap.list_grouped(db)
    flat = [a for _k, _l, items in groups for a in items]
    selected = next((a for a in flat if a.id == selected_id), None) or (flat[0] if flat else None)
    return templates.TemplateResponse(request, "approaches.html", {
        "groups": groups, "selected": selected, "kpi": ap.kpi(db), "error": error,
        "overview": selected_id is None,  # id 없이 열면 요약본, 방식을 누르면 상세
        "self_found": ap.self_found, "star_target": ap.star_target(selected) if selected else None,
        "CATEGORY_LABELS": ap.CATEGORY_LABELS, "DISCOVERIES": ap.DISCOVERIES,
        "DISCOVERY_LABELS": ap.DISCOVERY_LABELS,
        "suggestions": ap.pending_suggestions(db), "entry_count": db.query(Entry).count(),
    }, status_code=status_code)


def _form(request: Request, values: dict, approach: Approach | None = None, error: str | None = None,
          status_code: int = 200):
    return templates.TemplateResponse(request, "approach_form.html", {
        "v": values, "approach": approach, "error": error, "CATEGORIES": ap.CATEGORIES,
    }, status_code=status_code)


def _entry_box(request: Request, db: Session, e: Entry):
    linked = ap.for_entry(db, e.id)
    linked_ids = {a.id for a in linked}
    return templates.TemplateResponse(request, "_entry_approaches.html", {
        "entry": e, "linked": linked,
        "choices": [a for a in ap.all_approaches(db) if a.id not in linked_ids],
        "DISCOVERIES": ap.DISCOVERIES,
    })


@router.get("/approaches", response_class=HTMLResponse)
def approaches_page(request: Request, id: int | None = None, db: Session = Depends(get_db)):
    return _page(request, db, id)


@router.get("/approaches.md")
def approaches_md(db: Session = Depends(get_db)):
    return PlainTextResponse(
        ap.to_markdown(db),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="approaches.md"'},
    )


@router.get("/approaches/new", response_class=HTMLResponse)
def new_page(request: Request, entry: int | None = None):
    return _form(request, {"category": "build", "entry": entry or ""})


async def _values(request: Request) -> dict[str, str]:
    form = await request.form()
    return {k: str(form.get(k, "")) for k in (*ap.FIELDS, "entry")}


@router.post("/approaches/new", response_class=HTMLResponse)
async def new_submit(request: Request, db: Session = Depends(get_db)):
    values = await _values(request)
    try:
        a = ap.create(db, values)
    except ap.ApproachError as exc:
        return _form(request, values, error=str(exc), status_code=status.HTTP_400_BAD_REQUEST)
    if values["entry"].isdigit():  # 기록 화면에서 "새 방식 만들기"로 온 경우 바로 근거로 붙임
        try:
            ap.link(db, a, int(values["entry"]))
        except ap.ApproachError:
            pass
    return RedirectResponse(f"/approaches?id={a.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/approaches/{aid}/edit", response_class=HTMLResponse)
def edit_page(request: Request, aid: int, db: Session = Depends(get_db)):
    a = _approach_or_404(db, aid)
    return _form(request, {k: getattr(a, k) for k in ap.FIELDS}, a)


@router.post("/approaches/{aid}/edit", response_class=HTMLResponse)
async def edit_submit(request: Request, aid: int, db: Session = Depends(get_db)):
    a = _approach_or_404(db, aid)
    values = await _values(request)
    try:
        ap.update(db, a, values)
    except ap.ApproachError as exc:
        return _form(request, values, a, error=str(exc), status_code=status.HTTP_400_BAD_REQUEST)
    return RedirectResponse(f"/approaches?id={a.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/approaches/{aid}/delete")
def delete_approach(aid: int, db: Session = Depends(get_db)):
    ap.remove(db, _approach_or_404(db, aid))
    return RedirectResponse("/approaches", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/approaches/{aid}/find", response_class=HTMLResponse)
def find_entries(request: Request, aid: int, q: str = "", db: Session = Depends(get_db)):
    a = _approach_or_404(db, aid)
    found = ap.find_entries(db, q, {e.id for e in a.entries})
    return templates.TemplateResponse(request, "_approach_find.html", {"a": a, "found": found, "q": q.strip()})


@router.post("/approaches/{aid}/entries", response_class=HTMLResponse)
def link_entry(request: Request, aid: int, entry_id: int = Form(...), db: Session = Depends(get_db)):
    a = _approach_or_404(db, aid)
    try:
        ap.link(db, a, entry_id)
    except ap.ApproachError as exc:
        return _page(request, db, aid, error=str(exc), status_code=status.HTTP_400_BAD_REQUEST)
    return _page(request, db, aid)


@router.post("/approaches/{aid}/entries/{eid}/delete", response_class=HTMLResponse)
def unlink_entry(request: Request, aid: int, eid: int, db: Session = Depends(get_db)):
    a = _approach_or_404(db, aid)
    ap.unlink(db, a, eid)
    return _page(request, db, aid)


@router.post("/entries/{eid}/discovery", response_class=HTMLResponse)
def set_discovery(request: Request, eid: int, value: str = Form(""), approach_id: int | None = Form(None),
                  db: Session = Depends(get_db)):
    e = _entry_or_404(db, eid)
    try:
        ap.set_discovery(db, e, value)
    except ap.ApproachError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    if approach_id is not None:
        return _page(request, db, approach_id)
    return _entry_box(request, db, e)


@router.post("/entries/{eid}/approaches", response_class=HTMLResponse)
def entry_link(request: Request, eid: int, approach_id: int = Form(...), db: Session = Depends(get_db)):
    e = _entry_or_404(db, eid)
    ap.link(db, _approach_or_404(db, approach_id), e.id)
    return _entry_box(request, db, e)


@router.post("/entries/{eid}/approaches/{aid}/delete", response_class=HTMLResponse)
def entry_unlink(request: Request, eid: int, aid: int, db: Session = Depends(get_db)):
    e = _entry_or_404(db, eid)
    ap.unlink(db, _approach_or_404(db, aid), e.id)
    return _entry_box(request, db, e)


# ---------- 디버니 제안 ----------


def _suggest_box(request: Request, db: Session, error: str | None = None, message: str | None = None):
    return templates.TemplateResponse(request, "_approach_suggest.html", {
        "suggestions": ap.pending_suggestions(db), "error": error, "message": message,
        "CATEGORY_LABELS": ap.CATEGORY_LABELS, "entry_count": db.query(Entry).count(),
    })


def _suggestion_or_404(db: Session, sid: int):
    row = db.get(ApproachSuggestion, sid)
    if row is None or row.status != "pending":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "제안을 찾을 수 없습니다")
    return row


@router.post("/approaches/suggest", response_class=HTMLResponse)
def suggest(request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    try:
        n = ap.run_suggest(db, agent_router.make_client(settings), settings)
    except SuggestError as exc:
        return _suggest_box(request, db, error=str(exc))
    msg = f"방식 {n}개를 찾았어요. 맞는 것만 저장하세요." if n else "새로 제안할 만한 방식을 찾지 못했어요. 기록이 더 쌓이면 다시 해 보세요."
    return _suggest_box(request, db, message=msg)


@router.post("/approaches/suggestions/{sid}/save")
def save_suggestion(sid: int, db: Session = Depends(get_db)):
    a = ap.save_suggestion(db, _suggestion_or_404(db, sid))
    return RedirectResponse(f"/approaches?id={a.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/approaches/suggestions/{sid}/dismiss", response_class=HTMLResponse)
def dismiss_suggestion(request: Request, sid: int, db: Session = Depends(get_db)):
    ap.dismiss_suggestion(db, _suggestion_or_404(db, sid))
    return _suggest_box(request, db)
