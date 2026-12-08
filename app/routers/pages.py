from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import STATUSES
from app.schemas import EntryIn
from app.security import require_page_user
from app.services import entries as svc
from app.services.search import SearchParams, search_entries
from app.templating import templates

router = APIRouter(dependencies=[Depends(require_page_user)])

ENTRY_FIELDS = ("title", "symptom", "error_message", "environment", "cause", "solution")


def _parse_date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _get_or_404(db: Session, entry_id: int):
    entry = svc.get_entry(db, entry_id)
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "기록을 찾을 수 없습니다")
    return entry


@router.get("/", response_class=HTMLResponse)
def index(request: Request, db: Session = Depends(get_db)):
    qp = request.query_params
    status_value = qp.get("status") if qp.get("status") in STATUSES else None
    sort = qp.get("sort") if qp.get("sort") in ("relevance", "updated", "created") else "relevance"
    params = SearchParams(
        q=qp.get("q", "").strip(),
        tags=tuple(svc.normalize_tags(qp.getlist("tag"))),
        status=status_value,
        date_from=_parse_date(qp.get("date_from")),
        date_to=_parse_date(qp.get("date_to")),
        sort=sort,
        limit=100,
    )
    result = search_entries(db, params)
    context = {
        "params": params,
        "result": result,
        "all_tags": svc.list_tags(db),
    }
    # HTMX 요청이면 결과 목록 조각만 돌려준다(실시간 검색).
    template = "_results.html" if request.headers.get("hx-request") else "list.html"
    return templates.TemplateResponse(request, template, context)


def _form_context(form: dict, error: str | None = None, entry_id: int | None = None) -> dict:
    return {"form": form, "error": error, "entry_id": entry_id}


def _entry_to_form(entry) -> dict:
    form = {f: getattr(entry, f) for f in ENTRY_FIELDS}
    form.update(status=entry.status, visibility=entry.visibility, tags=", ".join(entry.tag_names))
    return form


async def _read_form(request: Request) -> tuple[dict, EntryIn | None, str | None]:
    raw = await request.form()
    form = {f: str(raw.get(f, "")) for f in ENTRY_FIELDS}
    form["status"] = str(raw.get("status", "unresolved"))
    form["visibility"] = str(raw.get("visibility", "private"))
    form["tags"] = str(raw.get("tags", ""))
    try:
        data = EntryIn(**{**form, "tags": svc.normalize_tags(form["tags"])})
    except ValidationError as exc:
        first = exc.errors()[0]
        field = first["loc"][0] if first["loc"] else ""
        msg = "제목을 입력하세요." if field == "title" else f"입력값을 확인하세요: {field}"
        return form, None, msg
    return form, data, None


@router.get("/entries/new", response_class=HTMLResponse)
def new_entry_page(request: Request):
    empty = {f: "" for f in ENTRY_FIELDS} | {"status": "unresolved", "visibility": "private", "tags": ""}
    return templates.TemplateResponse(request, "form.html", _form_context(empty))


@router.post("/entries/new", response_class=HTMLResponse)
async def new_entry_submit(request: Request, db: Session = Depends(get_db)):
    form, data, error = await _read_form(request)
    if data is None:
        return templates.TemplateResponse(
            request, "form.html", _form_context(form, error), status_code=status.HTTP_400_BAD_REQUEST
        )
    entry = svc.create_entry(db, data)
    return RedirectResponse(f"/entries/{entry.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/entries/{entry_id}", response_class=HTMLResponse)
def entry_detail(request: Request, entry_id: int, db: Session = Depends(get_db)):
    entry = _get_or_404(db, entry_id)
    return templates.TemplateResponse(request, "detail.html", {"entry": entry})


@router.get("/entries/{entry_id}/edit", response_class=HTMLResponse)
def edit_entry_page(request: Request, entry_id: int, db: Session = Depends(get_db)):
    entry = _get_or_404(db, entry_id)
    return templates.TemplateResponse(request, "form.html", _form_context(_entry_to_form(entry), entry_id=entry.id))


@router.post("/entries/{entry_id}/edit", response_class=HTMLResponse)
async def edit_entry_submit(request: Request, entry_id: int, db: Session = Depends(get_db)):
    entry = _get_or_404(db, entry_id)
    form, data, error = await _read_form(request)
    if data is None:
        return templates.TemplateResponse(
            request,
            "form.html",
            _form_context(form, error, entry_id=entry.id),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    svc.update_entry(db, entry, data)
    return RedirectResponse(f"/entries/{entry.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/entries/{entry_id}/delete")
def delete_entry(entry_id: int, db: Session = Depends(get_db)):
    svc.delete_entry(db, _get_or_404(db, entry_id))
    return RedirectResponse("/", status_code=status.HTTP_303_SEE_OTHER)
