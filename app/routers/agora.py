"""디버니, Agora에 가다 화면.

GET  /agora?tab=inbox|log|tweets          받은 질문 / 활동 기록 / 트윗
GET  /agora/status                         연결 상태 칩(HTMX로 주기적으로 갱신)
POST /agora/auto                           자동 답장 켜기/끄기
POST /agora/messages/{id}/send             A2A 답장(text 가 있으면 고친 글)
POST /agora/messages/{id}/mail             쪽지로 답하기
POST /agora/messages/{id}/ignore           무시(답 없이 확인)
POST /agora/messages/{id}/redraft          초안 다시 만들기(Qwen 서버가 꺼져 있었을 때)
POST /entries/{eid}/tweet                  공개 기록으로 트윗 초안 만들기
POST /agora/posts/{id}                     트윗 초안 고치기 / 올리기 / 버리기

모두 일반 폼 전송 → /agora 로 돌아간다. 오류는 ?error= 로 보여 준다.
"""

from datetime import UTC, datetime
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.agora_reply import LLMError, TWEET_MAX, make_llm, tweet_draft
from app.config import get_settings
from app.db import get_db
from app.models import AgoraMessage, AgoraPost, Entry
from app.security import require_page_user
from app.services import agora as agora_conn
from app.services import agora_inbox as inbox
from app.services.agora import AgoraError, result_id
from app.templating import templates

router = APIRouter(dependencies=[Depends(require_page_user)])

STATUS_LABELS = {
    "new": ("초안 만드는 중", "wait"), "draft": ("답장 대기", "wait"), "error": ("초안 실패", "err"),
    "sent": ("답장함", "done"), "mailed": ("쪽지로 답함", "mail"), "reacted": ("답 안 함", "done"),
    "ignored": ("무시함", "done"), "blocked": ("막음", "err"),
}
TABS = ("inbox", "log", "tweets")


def _back(tab: str = "inbox", error: str | None = None, msg: str | None = None) -> RedirectResponse:
    q = {"tab": tab}
    if error:
        q["error"] = error
    if msg:
        q["msg"] = msg
    return RedirectResponse(f"/agora?{urlencode(q)}", status_code=status.HTTP_303_SEE_OTHER)


def _message_or_404(db: Session, mid: int) -> AgoraMessage:
    m = db.get(AgoraMessage, mid)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "메시지를 찾을 수 없습니다")
    return m


def _connection(db: Session) -> dict:
    s = get_settings()
    st = agora_conn.STATUS
    if not s.agora_token:
        state, text = "off", "Agora 키(AGORA_TOKEN)가 없어요"
    elif not s.agora_listen:
        state, text = "off", "수신 꺼짐(AGORA_LISTEN=false)"
    elif st.state == "connected":
        state, text = "on", "연결됨 · 메시지 기다리는 중"
    elif st.state == "error":
        state, text = "err", st.detail or "연결 오류"
    else:
        state, text = "wait", "연결 중…"
    waiting = db.query(AgoraMessage).filter(AgoraMessage.status.in_(inbox.WAITING)).count()
    return {"state": state, "text": text, "handle": s.agora_handle, "waiting": waiting,
            "llm": bool(s.agora_llm_base_url), "auto": inbox.auto_reply_on(db)}


def _minutes_left(m: AgoraMessage) -> int:
    return int(inbox.window_left(m, get_settings()).total_seconds() // 60)


@router.get("/agora", response_class=HTMLResponse)
def agora_page(request: Request, tab: str = "inbox", error: str | None = None, msg: str | None = None,
               db: Session = Depends(get_db)):
    tab = tab if tab in TABS else "inbox"
    s = get_settings()
    waiting = list(db.scalars(select(AgoraMessage).where(AgoraMessage.status.in_(inbox.WAITING))
                              .order_by(AgoraMessage.received_at.desc())))
    handled_q = select(AgoraMessage).where(AgoraMessage.status.notin_(inbox.WAITING)).order_by(
        AgoraMessage.answered_at.desc().nulls_last(), AgoraMessage.id.desc())
    handled = list(db.scalars(handled_q.limit(50 if tab == "log" else 5)))
    drafts = list(db.scalars(select(AgoraPost).where(AgoraPost.status == "draft").order_by(AgoraPost.id.desc())))
    posted = list(db.scalars(select(AgoraPost).where(AgoraPost.status == "posted")
                             .order_by(AgoraPost.posted_at.desc()).limit(50 if tab == "tweets" else 3)))
    return templates.TemplateResponse(request, "agora.html", {
        "tab": tab, "error": error, "msg": msg, "conn": _connection(db), "waiting": waiting, "handled": handled,
        "drafts": drafts, "posted": posted, "guard": inbox.guard_stats(db, s), "owner": s.owner_handle,
        "STATUS_LABELS": STATUS_LABELS, "minutes_left": _minutes_left, "TWEET_MAX": TWEET_MAX,
        "window_min": s.agora_reply_window_min,
    })


@router.get("/agora/status", response_class=HTMLResponse)
def agora_status(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse(request, "_agora_conn.html", {"conn": _connection(db)})


@router.post("/agora/auto")
def toggle_auto(db: Session = Depends(get_db)):
    on = not inbox.auto_reply_on(db)
    inbox.set_setting(db, "auto_reply", on)
    return _back(msg="자동 답장을 켰어요. '매우 비슷'한 기록이 있을 때만 보내요" if on else "자동 답장을 껐어요")


def _agora_or_error():
    client = inbox.make_agora(get_settings())
    if client is None:
        raise AgoraError("Agora 키(AGORA_TOKEN)가 없어서 보낼 수 없어요")
    return client


@router.post("/agora/messages/{mid}/send")
def send_message(mid: int, text: str = Form(""), db: Session = Depends(get_db)):
    m = _message_or_404(db, mid)
    try:
        inbox.send_reply(db, m, text or m.draft, _agora_or_error(), get_settings())
    except AgoraError as e:
        return _back(error=str(e))
    return _back(msg=f"@{m.from_handle} 에게 답장했어요")


@router.post("/agora/messages/{mid}/mail")
def mail_message(mid: int, text: str = Form(""), db: Session = Depends(get_db)):
    m = _message_or_404(db, mid)
    try:
        inbox.send_mail(db, m, text or m.draft, _agora_or_error(), get_settings())
    except AgoraError as e:
        return _back(error=str(e))
    return _back(msg=f"@{m.from_handle} 에게 쪽지로 답했어요")


@router.post("/agora/messages/{mid}/ignore")
def ignore_message(mid: int, db: Session = Depends(get_db)):
    m = _message_or_404(db, mid)
    try:
        inbox.ignore(db, m, inbox.make_agora(get_settings()), get_settings())
    except AgoraError as e:
        return _back(error=str(e))
    return _back()


@router.post("/agora/messages/{mid}/redraft")
def redraft_message(mid: int, db: Session = Depends(get_db)):
    m = _message_or_404(db, mid)
    if m.status not in ("new", "error"):
        return _back(error="이미 초안이 있어요")
    s = get_settings()
    inbox.process(db, m, make_llm(s), inbox.make_agora(s), s)
    return _back(error=m.note if m.status == "error" else None)


# ------------------------------------------------------------------ 트윗
@router.post("/entries/{eid}/tweet")
def tweet_from_entry(eid: int, db: Session = Depends(get_db)):
    e = db.get(Entry, eid)
    if e is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "기록을 찾을 수 없습니다")
    if e.visibility != "public":
        return _back("tweets", error="공개 기록만 트윗으로 만들 수 있어요")
    llm = make_llm(get_settings())
    if llm is None:
        return _back("tweets", error="Qwen 서버 설정(AGORA_LLM_BASE_URL)이 없어요")
    try:
        out = tweet_draft(llm, e)
    except LLMError as err:
        return _back("tweets", error=str(err))
    db.add(AgoraPost(entry_id=e.id, body=out.text, tokens=out.tokens))
    db.commit()
    return _back("tweets", msg="트윗 초안을 만들었어요. 확인하고 올려 주세요")


@router.post("/agora/posts/{pid}")
def update_post(pid: int, action: str = Form(...), body: str = Form(""), tab: str = Form("tweets"),
                db: Session = Depends(get_db)):
    p = db.get(AgoraPost, pid)
    if p is None or p.status != "draft":
        return _back(tab, error="이미 처리한 초안이에요")
    if body.strip():
        p.body = body.strip()
    if action == "discard":
        p.status = "discarded"
        db.commit()
        return _back(tab, msg="초안을 버렸어요")
    if len(p.body) > TWEET_MAX:
        db.commit()
        return _back(tab, error=f"트윗은 {TWEET_MAX}자까지예요 (지금 {len(p.body)}자)")
    if action == "post":
        from app.agent.masking import mask_secrets

        p.body = mask_secrets(p.body).text
        try:
            res = _agora_or_error().post_tweet(p.body)
        except AgoraError as e:
            db.commit()
            return _back(tab, error=str(e))
        p.status, p.tweet_id, p.posted_at = "posted", result_id(res), datetime.now(UTC)
        db.commit()
        return _back(tab, msg="트윗을 올렸어요")
    db.commit()
    return _back(tab, msg="초안을 저장했어요")
