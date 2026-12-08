from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import STATUSES
from app.schemas import EntryIn
from app.security import require_page_user
from app.services import entries as svc
from app.services.links import links_to_text, parse_links_text
from app.services.markdown_io import export_zip_bytes
from app.services.search import SearchParams, search_entries
from app.templating import format_kst, templates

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


def _form_context(
    db: Session, form: dict, error: str | None = None, entry_id: int | None = None
) -> dict:
    # 태그 드롭다운 항목: 기존 태그(사용 수 포함) + 이 기록에서 새로 고른 태그
    counts = dict(svc.list_tags(db))
    choices = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    choices += [(t, 0) for t in form["tags_list"] if t not in counts]
    return {"form": form, "error": error, "entry_id": entry_id, "tag_choices": choices}


def _entry_to_form(entry) -> dict:
    form = {f: getattr(entry, f) for f in ENTRY_FIELDS}
    form.update(
        status=entry.status,
        visibility=entry.visibility,
        tags_list=entry.tag_names,
        links=links_to_text(entry.links),
    )
    return form


async def _read_form(request: Request) -> tuple[dict, EntryIn | None, str | None]:
    raw = await request.form()
    form = {f: str(raw.get(f, "")) for f in ENTRY_FIELDS}
    form["status"] = str(raw.get("status", "unresolved"))
    form["visibility"] = str(raw.get("visibility", "private"))
    # 태그: 드롭다운에서 체크한 것 + 입력칸에 남은 새 태그(쉼표 구분) + 예전 형식 "tags"
    form["tags_list"] = svc.normalize_tags(
        [str(t) for t in raw.getlist("tag_selected")]
        + str(raw.get("tag_new", "")).split(",")
        + str(raw.get("tags", "")).split(",")
    )
    form["links"] = str(raw.get("links", ""))
    links, bad_lines = parse_links_text(form["links"])
    if bad_lines:
        return form, None, f"참고 링크를 읽을 수 없는 줄이 있습니다: {bad_lines[0]}"
    try:
        data = EntryIn(**{**form, "tags": form["tags_list"], "links": links})
    except ValidationError as exc:
        first = exc.errors()[0]
        field = first["loc"][0] if first["loc"] else ""
        if field == "title":
            msg = "제목을 입력하세요."
        elif field == "links":
            msg = "참고 링크는 http:// 또는 https:// 주소여야 하고, 20개까지 넣을 수 있습니다."
        else:
            msg = f"입력값을 확인하세요: {field}"
        return form, None, msg
    return form, data, None


@router.get("/entries/new", response_class=HTMLResponse)
def new_entry_page(request: Request, db: Session = Depends(get_db)):
    empty = {f: "" for f in ENTRY_FIELDS} | {
        "status": "unresolved",
        "visibility": "private",
        "tags_list": [],
        "links": "",
    }
    return templates.TemplateResponse(request, "form.html", _form_context(db, empty))


@router.post("/entries/new", response_class=HTMLResponse)
async def new_entry_submit(request: Request, db: Session = Depends(get_db)):
    form, data, error = await _read_form(request)
    if data is None:
        return templates.TemplateResponse(
            request, "form.html", _form_context(db, form, error), status_code=status.HTTP_400_BAD_REQUEST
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
    return templates.TemplateResponse(
        request, "form.html", _form_context(db, _entry_to_form(entry), entry_id=entry.id)
    )


@router.post("/entries/{entry_id}/edit", response_class=HTMLResponse)
async def edit_entry_submit(request: Request, entry_id: int, db: Session = Depends(get_db)):
    entry = _get_or_404(db, entry_id)
    form, data, error = await _read_form(request)
    if data is None:
        return templates.TemplateResponse(
            request,
            "form.html",
            _form_context(db, form, error, entry_id=entry.id),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    svc.update_entry(db, entry, data)
    return RedirectResponse(f"/entries/{entry.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/export.zip")
def export_zip(db: Session = Depends(get_db)):
    """모든 기록을 Markdown 파일로 묶어 내려받는다."""
    filename = f"404-yeonseo-{format_kst(datetime.now(UTC), '%Y%m%d-%H%M')}.zip"
    return Response(
        content=export_zip_bytes(db),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/entries/{entry_id}/delete")
def delete_entry(entry_id: int, db: Session = Depends(get_db)):
    svc.delete_entry(db, _get_or_404(db, entry_id))
    return RedirectResponse("/", status_code=status.HTTP_303_SEE_OTHER)
