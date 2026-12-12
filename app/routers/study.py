"""AI 공부 화면.

GET  /study?stage=&status=&term=        오늘의 요약(영상 카드), 왼쪽 이번 주 진행·단계·상태
POST /study/refresh                     지금 갱신(백그라운드) → /study
GET  /study/run-status                  갱신 중 표시(HTMX가 몇 초마다 확인, 끝나면 새로고침)
POST /study/videos/{id}/watched         봤음 켜기/끄기 → 카드 + 이번 주 진행
POST /study/videos/{id}/star            중요 켜기/끄기 → 카드
POST /study/videos/{id}/note            내 말로 정리 저장(+ 디버니 확인) → 카드
GET  /study/channels · POST             채널 목록·추가
POST /study/channels/{id}/toggle        켜기/끄기
POST /study/channels/{id}/delete        삭제(그 채널 영상도 지움)
"""

import threading

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.study_ai import StudyAIError
from app.config import get_settings
from app.db import SessionLocal, get_db
from app.models import ModelNote, NewsItem, NewsSource, StudyTerm, YtChannel, YtVideo
from app.routers import agent as agent_router
from app.security import require_page_user
from app.services import news as news_svc
from app.services import study as st
from app.templating import templates

router = APIRouter(dependencies=[Depends(require_page_user)])


def _video_or_404(db: Session, vid: int) -> YtVideo:
    v = db.get(YtVideo, vid)
    if v is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "영상을 찾을 수 없습니다")
    return v


def _ctx(**extra) -> dict:
    return {"STAGES": st.STAGES, "STAGE_LABELS": st.STAGE_LABELS, "STATUSES": st.STATUSES, **extra}


def _card(request: Request, db: Session, v: YtVideo, *, error: str | None = None, open_note: bool = False):
    return templates.TemplateResponse(request, "_study_card_response.html", _ctx(
        v=v, error=error, open_note=open_note, week=st.week(db)))


@router.get("/study", response_class=HTMLResponse)
def study_page(request: Request, stage: str | None = None, term: str | None = None,
               db: Session = Depends(get_db)):
    status_ = request.query_params.get("status", "todo")
    videos = st.list_videos(db, stage, status_, term)
    channels = db.scalar(select(func.count()).where(YtChannel.active.is_(True))) or 0
    settings = get_settings()
    return templates.TemplateResponse(request, "study.html", _ctx(
        days=st.group_by_day(videos), counts=st.counts(db), week=st.week(db), stage=stage, status=status_,
        term=term, channels=channels, last=st.last_run(db), running=st.running(db),
        hour=settings.youtube_hour, auto=settings.youtube_digest, tab="feed",
        has_key=bool(settings.anthropic_api_key),
    ))


@router.post("/study/refresh")
def refresh(db: Session = Depends(get_db)):
    if not st.running(db):
        settings = get_settings()
        client = agent_router.make_client(settings)
        threading.Thread(target=st.run_digest, args=(SessionLocal, client, settings, "manual"),
                         name="study-refresh", daemon=True).start()
    return RedirectResponse("/study", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/study/run-status", response_class=HTMLResponse)
def run_status(request: Request, db: Session = Depends(get_db)):
    if st.running(db):
        return templates.TemplateResponse(request, "_study_running.html", {"running": st.running(db)})
    return HTMLResponse("", headers={"HX-Refresh": "true"})


@router.post("/study/videos/{vid}/watched", response_class=HTMLResponse)
def watched(request: Request, vid: int, db: Session = Depends(get_db)):
    v = _video_or_404(db, vid)
    st.toggle_watched(db, v)
    return _card(request, db, v)


@router.post("/study/videos/{vid}/star", response_class=HTMLResponse)
def star(request: Request, vid: int, db: Session = Depends(get_db)):
    v = _video_or_404(db, vid)
    st.toggle_star(db, v)
    return _card(request, db, v)


@router.post("/study/videos/{vid}/note", response_class=HTMLResponse)
def note(request: Request, vid: int, note: str = Form(""), check: str = Form(""), db: Session = Depends(get_db)):
    v = _video_or_404(db, vid)
    st.save_note(db, v, note)
    error = None
    if check:
        settings = get_settings()
        try:
            st.check_note(db, v, agent_router.make_client(settings), settings)
        except StudyAIError as exc:
            error = str(exc)
    return _card(request, db, v, error=error, open_note=True)


# ---------- 채널 ----------


def _channels_page(request: Request, db: Session, error: str | None = None, form: dict | None = None,
                   status_code: int = 200, source_error: str | None = None, source_form: dict | None = None):
    rows = list(db.scalars(select(YtChannel).order_by(YtChannel.stage, YtChannel.name)))
    video_counts = dict(db.execute(select(YtVideo.channel_id, func.count()).group_by(YtVideo.channel_id)).all())
    sources = list(db.scalars(select(NewsSource).order_by(NewsSource.company, NewsSource.name)))
    item_counts = dict(db.execute(select(NewsItem.source_id, func.count()).group_by(NewsItem.source_id)).all())
    return templates.TemplateResponse(request, "study_channels.html", _ctx(
        rows=rows, video_counts=video_counts, error=error, form=form or {}, tab="channels",
        counts=st.counts(db), sources=sources, item_counts=item_counts, source_error=source_error,
        source_form=source_form or {}, KINDS=news_svc.KINDS, KIND_LABELS=news_svc.KIND_LABELS),
        status_code=status_code)


@router.get("/study/channels", response_class=HTMLResponse)
def channels(request: Request, db: Session = Depends(get_db)):
    return _channels_page(request, db)


@router.post("/study/channels", response_class=HTMLResponse)
def add_channel(request: Request, channel: str = Form(""), name: str = Form(""), stage: str = Form("basics"),
                db: Session = Depends(get_db)):
    try:
        st.add_channel(db, channel, name, stage)
    except st.ChannelError as exc:
        return _channels_page(request, db, str(exc), {"channel": channel, "name": name, "stage": stage},
                              status.HTTP_400_BAD_REQUEST)
    return RedirectResponse("/study/channels", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/study/channels/{cid}/toggle")
def toggle_channel(cid: int, db: Session = Depends(get_db)):
    ch = db.get(YtChannel, cid)
    if ch is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "채널을 찾을 수 없습니다")
    ch.active = not ch.active
    db.commit()
    return RedirectResponse("/study/channels", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/study/channels/{cid}/delete")
def delete_channel(cid: int, db: Session = Depends(get_db)):
    ch = db.get(YtChannel, cid)
    if ch is not None:
        db.delete(ch)
        db.commit()
    return RedirectResponse("/study/channels", status_code=status.HTTP_303_SEE_OTHER)


# ---------- 벤치마크 사전 ----------


def _terms_page(request: Request, db: Session, kind: str | None = None, q: str = "", message: str | None = None,
                error: str | None = None):
    tv = st.term_videos(db)
    return templates.TemplateResponse(request, "study_terms.html", _ctx(
        terms=st.list_terms(db, kind, q), tv=tv, kind=kind, q=q, tcounts=st.term_counts(db), counts=st.counts(db),
        TERM_KINDS=st.TERM_KINDS, TERM_KIND_LABELS=st.TERM_KIND_LABELS, tab="terms", message=message, error=error,
        models={m.lower() for m in db.scalars(select(ModelNote.name))},
    ))


@router.get("/study/terms", response_class=HTMLResponse)
def terms(request: Request, kind: str | None = None, q: str = "", db: Session = Depends(get_db)):
    return _terms_page(request, db, kind, q)


@router.post("/study/terms/explain", response_class=HTMLResponse)
def explain_terms(request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    try:
        n = st.explain_new_terms(db, agent_router.make_client(settings), settings)
    except StudyAIError as exc:
        return _terms_page(request, db, error=str(exc))
    return _terms_page(request, db, message=f"용어 {n}개를 설명했어요." if n else "새로 설명할 용어가 없어요.")


@router.post("/study/terms/{tid}/field", response_class=HTMLResponse)
def term_field(tid: int, field: str = Form(...), value: str = Form(""), db: Session = Depends(get_db)):
    t = db.get(StudyTerm, tid)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "용어를 찾을 수 없습니다")
    try:
        st.update_term(db, t, field, value)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "바꿀 수 없는 칸이에요") from exc
    return HTMLResponse('<span class="saved">저장됨</span>')


@router.post("/study/terms/{tid}/delete")
def term_delete(tid: int, db: Session = Depends(get_db)):
    t = db.get(StudyTerm, tid)
    if t is not None:
        db.delete(t)
        db.commit()
    return RedirectResponse("/study/terms", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/study/terms/{tid}/to-model")
def term_to_model(tid: int, db: Session = Depends(get_db)):
    t = db.get(StudyTerm, tid)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "용어를 찾을 수 없습니다")
    existing = db.scalar(select(ModelNote).where(func.lower(ModelNote.name) == t.name.lower()))
    note = existing or st.save_model(db, {"name": t.name})
    return RedirectResponse(f"/study/models/{note.id}", status_code=status.HTTP_303_SEE_OTHER)


# ---------- 모델 노트 ----------


def _model_or_404(db: Session, mid: int) -> ModelNote:
    m = db.get(ModelNote, mid)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "모델 노트를 찾을 수 없습니다")
    return m


@router.get("/study/models", response_class=HTMLResponse)
def models(request: Request, db: Session = Depends(get_db)):
    rows = list(db.scalars(select(ModelNote).order_by(ModelNote.updated_at.desc())))
    return templates.TemplateResponse(request, "study_models.html", _ctx(
        rows=rows, tab="models", counts=st.counts(db),
        candidates=[t for t in st.list_terms(db, "model") if t.name.lower() not in {r.name.lower() for r in rows}],
    ))


def _model_form(request: Request, v: dict, note: ModelNote | None = None, error: str | None = None,
                status_code: int = 200):
    return templates.TemplateResponse(request, "study_model_form.html", _ctx(
        v=v, note=note, error=error, tab="models"), status_code=status_code)


@router.get("/study/models/new", response_class=HTMLResponse)
def model_new(request: Request):
    return _model_form(request, {})


@router.post("/study/models/new", response_class=HTMLResponse)
async def model_create(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    v = {k: str(form.get(k, "")) for k in st.MODEL_FIELDS}
    try:
        note = st.save_model(db, v)
    except st.ModelNoteError as exc:
        return _model_form(request, v, error=str(exc), status_code=status.HTTP_400_BAD_REQUEST)
    return RedirectResponse(f"/study/models/{note.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/study/models/{mid}", response_class=HTMLResponse)
def model_detail(request: Request, mid: int, db: Session = Depends(get_db)):
    m = _model_or_404(db, mid)
    term = db.scalar(select(StudyTerm).where(func.lower(StudyTerm.name) == m.name.lower()))
    return templates.TemplateResponse(request, "study_model.html", _ctx(
        m=m, term=term, videos=st.model_videos(db, m), tab="models"))


@router.get("/study/models/{mid}/edit", response_class=HTMLResponse)
def model_edit(request: Request, mid: int, db: Session = Depends(get_db)):
    m = _model_or_404(db, mid)
    return _model_form(request, {k: getattr(m, k) for k in st.MODEL_FIELDS}, m)


@router.post("/study/models/{mid}/edit", response_class=HTMLResponse)
async def model_update(request: Request, mid: int, db: Session = Depends(get_db)):
    m = _model_or_404(db, mid)
    form = await request.form()
    v = {k: str(form.get(k, "")) for k in st.MODEL_FIELDS}
    try:
        st.save_model(db, v, m)
    except st.ModelNoteError as exc:
        return _model_form(request, v, m, error=str(exc), status_code=status.HTTP_400_BAD_REQUEST)
    return RedirectResponse(f"/study/models/{m.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/study/models/{mid}/delete")
def model_delete(mid: int, db: Session = Depends(get_db)):
    db.delete(_model_or_404(db, mid))
    db.commit()
    return RedirectResponse("/study/models", status_code=status.HTTP_303_SEE_OTHER)


# ---------- AI 소식 ----------


def _news_or_404(db: Session, nid: int) -> NewsItem:
    n = db.get(NewsItem, nid)
    if n is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "소식을 찾을 수 없습니다")
    return n


def _news_ctx(db: Session, **extra) -> dict:
    return _ctx(NTYPES=news_svc.NTYPES, NTYPE_LABELS=news_svc.NTYPE_LABELS, KIND_LABELS=news_svc.KIND_LABELS,
                models={m.lower(): mid for mid, m in db.execute(select(ModelNote.id, ModelNote.name)).all()}, **extra)


@router.get("/study/news", response_class=HTMLResponse)
def news_page(request: Request, company: str | None = None, ntype: str | None = None, db: Session = Depends(get_db)):
    status_ = request.query_params.get("status", "todo")
    items = news_svc.list_items(db, company, ntype, status_)
    companies = list(db.scalars(select(NewsSource.company).distinct().order_by(NewsSource.company)))
    return templates.TemplateResponse(request, "study_news.html", _news_ctx(
        db, items=items, ncounts=news_svc.counts(db), counts=st.counts(db), impact=news_svc.impact_items(db),
        companies=companies, company=company, ntype=ntype, status=status_, tab="news",
        last=st.last_run(db), running=st.running(db), hour=get_settings().youtube_hour))


@router.post("/study/news/{nid}/read", response_class=HTMLResponse)
def news_read(request: Request, nid: int, db: Session = Depends(get_db)):
    n = _news_or_404(db, nid)
    news_svc.toggle_read(db, n)
    return templates.TemplateResponse(request, "_news_card.html", _news_ctx(db, n=n))


@router.post("/study/news/{nid}/delete", response_class=HTMLResponse)
def news_delete(nid: int, db: Session = Depends(get_db)):
    news_svc.delete_item(db, _news_or_404(db, nid))
    return HTMLResponse("")  # HTMX가 카드를 빈 내용으로 바꿔 화면에서 없앤다


@router.post("/study/news/{nid}/star", response_class=HTMLResponse)
def news_star(request: Request, nid: int, db: Session = Depends(get_db)):
    n = _news_or_404(db, nid)
    news_svc.toggle_star(db, n)
    return templates.TemplateResponse(request, "_news_card.html", _news_ctx(db, n=n))


@router.post("/study/models/quick")
def model_quick(name: str = Form(...), db: Session = Depends(get_db)):
    """소식·사전에 나온 모델 이름으로 노트를 바로 만든다(있으면 그 노트로)."""
    existing = db.scalar(select(ModelNote).where(func.lower(ModelNote.name) == name.strip().lower()))
    try:
        note = existing or st.save_model(db, {"name": name})
    except st.ModelNoteError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    return RedirectResponse(f"/study/models/{note.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/study/sources", response_class=HTMLResponse)
def add_source(request: Request, url: str = Form(""), name: str = Form(""), company: str = Form(""),
               kind: str = Form("news"), db: Session = Depends(get_db)):
    try:
        news_svc.add_source(db, url, name, company, kind)
    except news_svc.SourceError as exc:
        return _channels_page(request, db, source_error=str(exc),
                              source_form={"url": url, "name": name, "company": company, "kind": kind},
                              status_code=status.HTTP_400_BAD_REQUEST)
    return RedirectResponse("/study/channels#sources", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/study/sources/{sid}/toggle")
def toggle_source(sid: int, db: Session = Depends(get_db)):
    src = db.get(NewsSource, sid)
    if src is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "소식처를 찾을 수 없습니다")
    src.active = not src.active
    db.commit()
    return RedirectResponse("/study/channels#sources", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/study/sources/{sid}/delete")
def delete_source(sid: int, db: Session = Depends(get_db)):
    src = db.get(NewsSource, sid)
    if src is not None:
        db.delete(src)
        db.commit()
    return RedirectResponse("/study/channels#sources", status_code=status.HTTP_303_SEE_OTHER)
