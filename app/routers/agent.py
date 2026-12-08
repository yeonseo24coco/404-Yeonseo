"""디버니 채팅 API.

POST /api/agent/chat                 대화 한 턴(Server-Sent Events 스트림)
GET  /api/agent/status               사용 가능 여부, 모델, 오늘 예상 비용
GET  /api/agent/conversations/latest 마지막 대화(패널 다시 열 때)
POST /api/agent/drafts/{id}/save     초안 저장(확인 게이트: 여기서만 기록이 만들어진다)
POST /api/agent/drafts/{id}/discard  초안 버리기
"""

import json
from collections.abc import Iterator

import anthropic
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.loop import run_turn
from app.agent.models import AgentConversation, AgentDraft
from app.agent.usage import spent_today
from app.config import Settings, get_settings
from app.db import SessionLocal, get_db
from app.markdown_render import render_markdown
from app.models import User
from app.schemas import EntryIn
from app.security import require_api_user
from app.services import entries as svc

router = APIRouter(prefix="/api/agent")

MAX_MESSAGE_CHARS = 20000


def make_client(settings: Settings):
    """Claude API 클라이언트. 테스트에서는 이 함수를 가짜로 바꾼다."""
    if not settings.anthropic_api_key:
        return None
    return anthropic.Anthropic(api_key=settings.anthropic_api_key, max_retries=2, timeout=120.0)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    conversation_id: int | None = None
    page_entry_id: int | None = None


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def _own_conversation(db: Session, conv_id: int, user: User) -> AgentConversation:
    conv = db.get(AgentConversation, conv_id)
    if conv is None or conv.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "대화를 찾을 수 없습니다")
    return conv


@router.get("/status")
def agent_status(user: User = Depends(require_api_user), db: Session = Depends(get_db)):
    settings = get_settings()
    return {
        "enabled": bool(settings.anthropic_api_key),
        "model": settings.agent_model,
        "daily_budget_usd": settings.agent_daily_budget_usd,
        "spent_today_usd": float(spent_today(db)),
    }


@router.post("/chat")
def chat(body: ChatIn, user: User = Depends(require_api_user)):
    settings = get_settings()
    client = make_client(settings)
    if client is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Claude API 키가 없어요. .env에 ANTHROPIC_API_KEY를 넣고 앱을 다시 시작해 주세요.",
        )
    user_id = user.id

    def events() -> Iterator[str]:
        # 스트리밍 응답은 요청 의존성(get_db)이 먼저 닫힐 수 있어서, 여기서 세션을 직접 연다.
        with SessionLocal() as db:
            if body.conversation_id:
                conv = db.get(AgentConversation, body.conversation_id)
                if conv is None or conv.user_id != user_id:
                    yield _sse({"type": "error", "message": "대화를 찾을 수 없어요. 새 대화를 시작해 주세요."})
                    return
            else:
                conv = AgentConversation(user_id=user_id)
                db.add(conv)
                db.commit()
                db.refresh(conv)
            yield _sse({"type": "conversation", "id": conv.id})
            for event in run_turn(db, client, settings, conv, body.message, body.page_entry_id):
                yield _sse(event)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _display_items(conv: AgentConversation) -> list[dict]:
    """API 형식 대화를 화면용으로 바꾼다(도구 결과·thinking 은 숨김)."""
    items: list[dict] = []
    for m in conv.messages:
        blocks = m.content if isinstance(m.content, list) else [{"type": "text", "text": m.content}]
        texts = [b.get("text", "") for b in blocks if b.get("type") == "text"]
        if not texts:
            continue
        text = "".join(texts)
        if m.role == "user":
            items.append({"role": "user", "text": text.split("\n\n(사용자가 지금 보고 있는 기록:")[0]})
        else:
            if items and items[-1]["role"] == "assistant":
                items[-1]["text"] += text
            else:
                items.append({"role": "assistant", "text": text})
    for item in items:
        if item["role"] == "assistant":
            item["html"] = str(render_markdown(item.pop("text")))
    return items


@router.get("/conversations/latest")
def latest_conversation(user: User = Depends(require_api_user), db: Session = Depends(get_db)):
    conv = db.scalar(
        select(AgentConversation)
        .where(AgentConversation.user_id == user.id)
        .order_by(AgentConversation.updated_at.desc(), AgentConversation.id.desc())
        .limit(1)
    )
    if conv is None:
        return {"conversation": None}
    drafts = db.scalars(select(AgentDraft).where(AgentDraft.conversation_id == conv.id).order_by(AgentDraft.id))
    return {
        "conversation": {"id": conv.id, "title": conv.title},
        "items": _display_items(conv),
        "drafts": [
            {**d.payload, "id": d.id, "state": d.status, "entry_id": d.entry_id} for d in drafts
        ],
    }


def _own_pending_draft(db: Session, draft_id: int, user: User) -> AgentDraft:
    draft = db.get(AgentDraft, draft_id)
    if draft is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "초안을 찾을 수 없습니다")
    _own_conversation(db, draft.conversation_id, user)
    if draft.status != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, "이미 처리된 초안입니다")
    return draft


@router.post("/drafts/{draft_id}/save")
def save_draft(draft_id: int, user: User = Depends(require_api_user), db: Session = Depends(get_db)):
    """확인 게이트: 사용자가 [저장]을 눌렀을 때만 실제 기록을 만든다."""
    draft = _own_pending_draft(db, draft_id, user)
    try:
        data = EntryIn(**draft.payload)
    except ValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "초안 내용이 올바르지 않습니다") from exc
    entry = svc.create_entry(db, data)
    draft.status = "saved"
    draft.entry_id = entry.id
    db.commit()
    return {"entry_id": entry.id, "url": f"/entries/{entry.id}"}


@router.post("/drafts/{draft_id}/discard")
def discard_draft(draft_id: int, user: User = Depends(require_api_user), db: Session = Depends(get_db)):
    draft = _own_pending_draft(db, draft_id, user)
    draft.status = "discarded"
    db.commit()
    return {"status": "discarded"}
