from datetime import UTC, date, datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile as StarletteUploadFile

from app.db import get_db
from app.models import STATUSES, Attachment
from app.services.attachments import (
    MAX_PER_ENTRY,
    AttachmentError,
    UploadData,
    add_attachments,
    delete_attachment,
    file_path,
    read_upload,
    validate,
)
from app.schemas import EntryIn
from app.security import require_page_user
from app.services import entries as svc
from app.services.links import links_to_text, parse_links_text
from app.services.markdown_io import export_zip_bytes
from app.services.related import related_entries
from app.services.search import SearchParams, search_entries
from app.templating import format_kst, templates

router = APIRouter(dependencies=[Depends(require_page_user)])

ENTRY_FIELDS = ("title", "project", "symptom", "error_message", "environment", "cause", "solution")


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
        project=qp.get("project", "").strip() or None,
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
        "all_projects": svc.list_projects(db),
    }
    # HTMX 요청이면 결과 목록 조각만 돌려준다(실시간 검색).
    template = "_results.html" if request.headers.get("hx-request") else "list.html"
    return templates.TemplateResponse(request, template, context)


def _form_context(
    db: Session, form: dict, error: str | None = None, entry_id: int | None = None, attachments=()
) -> dict:
    # 태그 드롭다운 항목: 기존 태그(사용 수 포함) + 이 기록에서 새로 고른 태그
    counts = dict(svc.list_tags(db))
    choices = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    choices += [(t, 0) for t in form["tags_list"] if t not in counts]
    return {
        "form": form,
        "error": error,
        "entry_id": entry_id,
        "tag_choices": choices,
        "project_choices": [name for name, _ in svc.list_projects(db)],
        "attachments": list(attachments),
        "max_images": MAX_PER_ENTRY,
    }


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
        elif field == "project":
            msg = "프로젝트 이름은 100자 이하로 써 주세요."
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


async def _read_images(request: Request, existing: int) -> tuple[list[UploadData], list[int], str | None]:
    """폼의 새 이미지(images)와 지울 이미지 번호(remove_attachment). 저장 전에 모두 검사한다."""
    raw = await request.form()  # Starlette가 캐시하므로 _read_form과 함께 불러도 된다
    uploads = [
        await read_upload(f)
        for f in raw.getlist("images")
        if isinstance(f, StarletteUploadFile) and f.filename
    ]
    removes = [int(x) for x in raw.getlist("remove_attachment") if str(x).isdigit()]
    if existing - len(removes) + len(uploads) > MAX_PER_ENTRY:
        return uploads, removes, f"이미지는 기록 하나에 {MAX_PER_ENTRY}장까지 올릴 수 있습니다."
    for u in uploads:
        try:
            validate(u)
        except AttachmentError as exc:
            return uploads, removes, f"{exc} 이미지를 다시 골라 주세요."
    return uploads, removes, None


@router.post("/entries/new", response_class=HTMLResponse)
async def new_entry_submit(request: Request, db: Session = Depends(get_db)):
    form, data, error = await _read_form(request)
    uploads, _, image_error = await _read_images(request, existing=0)
    if data is None or image_error:
        return templates.TemplateResponse(
            request,
            "form.html",
            _form_context(db, form, error or image_error),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    entry = svc.create_entry(db, data)
    add_attachments(db, entry, uploads)
    return RedirectResponse(f"/entries/{entry.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/entries/{entry_id}", response_class=HTMLResponse)
def entry_detail(request: Request, entry_id: int, db: Session = Depends(get_db)):
    entry = _get_or_404(db, entry_id)
    return templates.TemplateResponse(
        request, "detail.html", {"entry": entry, "related": related_entries(db, entry)}
    )


@router.get("/entries/{entry_id}/edit", response_class=HTMLResponse)
def edit_entry_page(request: Request, entry_id: int, db: Session = Depends(get_db)):
    entry = _get_or_404(db, entry_id)
    return templates.TemplateResponse(
        request,
        "form.html",
        _form_context(db, _entry_to_form(entry), entry_id=entry.id, attachments=entry.attachments),
    )


@router.post("/entries/{entry_id}/edit", response_class=HTMLResponse)
async def edit_entry_submit(request: Request, entry_id: int, db: Session = Depends(get_db)):
    entry = _get_or_404(db, entry_id)
    form, data, error = await _read_form(request)
    uploads, removes, image_error = await _read_images(request, existing=len(entry.attachments))
    if data is None or image_error:
        return templates.TemplateResponse(
            request,
            "form.html",
            _form_context(db, form, error or image_error, entry_id=entry.id, attachments=entry.attachments),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    svc.update_entry(db, entry, data)
    for att in list(entry.attachments):
        if att.id in removes:
            delete_attachment(db, att)
    db.refresh(entry)
    add_attachments(db, entry, uploads)
    return RedirectResponse(f"/entries/{entry.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/entries/preview", response_class=HTMLResponse)
async def preview_entry(request: Request):
    """작성 폼 미리보기(HTMX). 저장하지 않고 상세 화면처럼 Markdown을 렌더링한다."""
    raw = await request.form()
    form = {f: str(raw.get(f, "")) for f in ENTRY_FIELDS}
    links, bad_links = parse_links_text(str(raw.get("links", "")))
    links = [l for l in links if l["url"].lower().startswith(("http://", "https://"))]
    return templates.TemplateResponse(
        request, "_preview.html", {"form": form, "links": links, "bad_links": bad_links}
    )


@router.get("/attachments/{attachment_id}")
def get_attachment(attachment_id: int, db: Session = Depends(get_db)):
    """첨부 이미지(로그인한 사람만). 저장할 때 검사한 형식으로만 내보낸다."""
    att = db.get(Attachment, attachment_id)
    if att is None or not file_path(att).exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "이미지를 찾을 수 없습니다")
    return FileResponse(
        file_path(att),
        media_type=att.content_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=86400",
            "Content-Disposition": f"inline; filename*=UTF-8''{quote(att.original_name)}",
        },
    )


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
