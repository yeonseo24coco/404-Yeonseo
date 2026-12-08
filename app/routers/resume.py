"""이력서 초안(4-A) 화면. HTMX로 블록·불릿 단위만 다시 그린다.

GET    /interview/resume                          화면(처음 열면 기록에서 초안을 만듦)
POST   /interview/resume/projects/{id}/field      소개·기간·인원·기술·역할 자동 저장
POST   /interview/resume/projects/{id}/include    이력서에 넣기 켜기/끄기
POST   /interview/resume/projects/{id}/move       프로젝트 순서(위/아래)
POST   /interview/resume/projects/{id}/refresh    아직 없는 근거 기록을 불릿으로 더하기
POST   /interview/resume/projects/{id}/items      불릿 추가(직접 작성 또는 근거 기록)
POST   /interview/resume/items/{id}/text          불릿 자동 저장
POST   /interview/resume/items/{id}/move          불릿 순서
POST   /interview/resume/items/{id}/hide          숨기기/보이기(숨긴 불릿은 인쇄·내려받기에서 빠짐)
DELETE /interview/resume/items/{id}               불릿 삭제
GET    /interview/resume.md                       Markdown 내려받기
"""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, PlainTextResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Entry, ResumeItem, ResumeProject
from app.security import require_page_user
from app.services import resume as rs
from app.templating import templates

router = APIRouter(dependencies=[Depends(require_page_user)])

FIELDS = {"intro": 200, "period": 60, "team": 60, "tech": 300, "role": 300}


def _project(db: Session, pid: int) -> ResumeProject:
    p = db.get(ResumeProject, pid)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "프로젝트를 찾을 수 없습니다")
    return p


def _item(db: Session, iid: int) -> ResumeItem:
    it = db.get(ResumeItem, iid)
    if it is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "불릿을 찾을 수 없습니다")
    return it


def _stats(db: Session, version) -> dict:
    bl = rs.blocks(db, version)
    inc = [b for b in bl if b.p.included]
    return {
        "projects": len(inc),
        "bullets": sum(len(b.visible) for b in inc),
        "grounded": sum(1 for b in inc for i in b.visible if i.entry_id),
        "gaps": sum(len(b.gaps) for b in inc),
    }


def _block(request: Request, db: Session, p: ResumeProject, notice: str | None = None):
    db.refresh(p)
    b = rs.Block(p=p, gaps=rs.gaps(db, p), unused=rs.unused_candidates(db, p))
    version = rs.default_version(db)
    return templates.TemplateResponse(request, "_resume_block_response.html", {
        "b": b, "notice": notice, "stats": _stats(db, version), "entries": _entry_titles(db, [b]),
    })


def _entry_titles(db: Session, bl) -> dict[int, str]:
    ids = {i.entry_id for b in bl for i in b.p.items if i.entry_id}
    return {e.id: e.title for e in db.query(Entry).filter(Entry.id.in_(ids))} if ids else {}


@router.get("/interview/resume", response_class=HTMLResponse)
def resume_page(request: Request, db: Session = Depends(get_db)):
    version = rs.default_version(db)
    rs.sync(db, version)
    bl = rs.blocks(db, version)
    return templates.TemplateResponse(request, "resume.html", {
        "version": version, "blocks": bl, "stats": _stats(db, version), "entries": _entry_titles(db, bl),
    })


@router.post("/interview/resume/projects/{pid}/field", response_class=HTMLResponse)
def project_field(request: Request, pid: int, name: str = Form(...), value: str = Form(""),
                  db: Session = Depends(get_db)):
    p = _project(db, pid)
    if name not in FIELDS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "고칠 수 없는 칸입니다")
    setattr(p, name, value.strip()[: FIELDS[name]])
    db.commit()
    return _saved(request, db, p)


def _saved(request: Request, db: Session, p: ResumeProject):
    version = rs.default_version(db)
    return templates.TemplateResponse(request, "_resume_saved.html", {
        "p": p, "gaps": rs.gaps(db, p), "saved_at": datetime.now(UTC), "stats": _stats(db, version),
    })


@router.post("/interview/resume/projects/{pid}/include", response_class=HTMLResponse)
def project_include(request: Request, pid: int, db: Session = Depends(get_db)):
    p = _project(db, pid)
    p.included = not p.included
    db.commit()
    return _list(request, db)


def _list(request: Request, db: Session):
    version = rs.default_version(db)
    bl = rs.blocks(db, version)
    return templates.TemplateResponse(request, "_resume_list_response.html", {
        "blocks": bl, "entries": _entry_titles(db, bl), "stats": _stats(db, version)})


@router.post("/interview/resume/projects/{pid}/move", response_class=HTMLResponse)
def project_move(request: Request, pid: int, direction: int = Form(...), db: Session = Depends(get_db)):
    p = _project(db, pid)
    rs.move_project(db, p, 1 if direction > 0 else -1)
    return _list(request, db)


@router.post("/interview/resume/projects/{pid}/refresh", response_class=HTMLResponse)
def project_refresh(request: Request, pid: int, db: Session = Depends(get_db)):
    p = _project(db, pid)
    n = rs.add_missing_candidates(db, p)
    return _block(request, db, p, f"근거 기록 {n}개를 불릿으로 더했어요." if n else "더할 근거 기록이 없어요.")


@router.post("/interview/resume/projects/{pid}/items", response_class=HTMLResponse)
def item_add(request: Request, pid: int, text: str = Form(""), entry_id: int | None = Form(None),
             db: Session = Depends(get_db)):
    p = _project(db, pid)
    last = max((i.sort_order for i in p.items), default=0)
    if entry_id:
        e = db.get(Entry, entry_id)
        if e is None or e.project != p.project:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "이 프로젝트의 기록이 아닙니다")
        p.items.append(ResumeItem(entry_id=e.id, text=rs.auto_bullet(e)[: rs.MAX_BULLET], sort_order=last + 1))
    else:
        text = text.strip()[: rs.MAX_BULLET]
        if not text:
            return _block(request, db, p, "불릿 내용을 적어 주세요.")
        p.items.append(ResumeItem(text=text, sort_order=last + 1))
    db.commit()
    return _block(request, db, p)


@router.post("/interview/resume/items/{iid}/text", response_class=HTMLResponse)
def item_text(request: Request, iid: int, text: str = Form(""), db: Session = Depends(get_db)):
    it = _item(db, iid)
    it.text = text.strip()[: rs.MAX_BULLET]
    it.polished = False
    db.commit()
    return _saved(request, db, db.get(ResumeProject, it.project_id))


@router.post("/interview/resume/items/{iid}/move", response_class=HTMLResponse)
def item_move(request: Request, iid: int, direction: int = Form(...), db: Session = Depends(get_db)):
    it = _item(db, iid)
    rs.move(db, it, 1 if direction > 0 else -1)
    return _block(request, db, db.get(ResumeProject, it.project_id))


@router.post("/interview/resume/items/{iid}/hide", response_class=HTMLResponse)
def item_hide(request: Request, iid: int, db: Session = Depends(get_db)):
    it = _item(db, iid)
    it.hidden = not it.hidden
    db.commit()
    return _block(request, db, db.get(ResumeProject, it.project_id))


@router.delete("/interview/resume/items/{iid}", response_class=HTMLResponse)
def item_delete(request: Request, iid: int, db: Session = Depends(get_db)):
    it = _item(db, iid)
    p = db.get(ResumeProject, it.project_id)
    db.delete(it)
    db.commit()
    return _block(request, db, p)


@router.get("/interview/resume.md")
def resume_md(db: Session = Depends(get_db)):
    return PlainTextResponse(
        rs.to_markdown(db, rs.default_version(db)),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="resume-projects.md"'},
    )
