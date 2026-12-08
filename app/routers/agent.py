"""디버니 채팅 API.

POST /api/agent/chat                 대화 한 턴(Server-Sent Events 스트림)
GET  /api/agent/status               사용 가능 여부, 모델, 오늘 예상 비용
GET  /api/agent/conversations/latest 마지막 대화(패널 다시 열 때)
POST /api/agent/images               채팅에 캡처 올리기(최대 3장) → id
GET  /api/agent/images/{id}          올린 캡처 보기(본인 것만)
POST /api/agent/drafts/{id}/save     초안 저장(확인 게이트: 여기서만 기록이 만들어진다)
POST /api/agent/drafts/{id}/discard  초안 버리기
"""

import json
import re
from collections.abc import Iterator

import anthropic
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from typing import Literal

from app.agent.interview_tools import practice_view
from app.agent.images import MAX_PER_MESSAGE, attach_to_entry, image_ids_in, image_path, save_image
from app.agent.loop import document_name, run_turn
from app.agent.models import AgentConversation, AgentDraft, AgentImage
from app.agent.tools import draft_view
from app.agent.usage import spent_today
from app.config import Settings, get_settings
from app.db import SessionLocal, get_db
from app.markdown_render import render_markdown
from app.models import Entry, InterviewPractice, User
from app.schemas import EntryIn
from app.security import require_api_user
from app.services import entries as svc
from app.services.attachments import AttachmentError, read_upload

router = APIRouter(prefix="/api/agent")

MAX_MESSAGE_CHARS = 20000


def make_client(settings: Settings):
    """Claude API 클라이언트. 테스트에서는 이 함수를 가짜로 바꾼다."""
    if not settings.anthropic_api_key:
        return None
    return anthropic.Anthropic(api_key=settings.anthropic_api_key, max_retries=2, timeout=120.0)


MAX_DOCUMENTS = 2
MAX_DOCUMENT_CHARS = 200_000  # 약 400KB(한글) · 트러블슈팅 문서 몇 개 분량


class DocumentIn(BaseModel):
    """채팅에 첨부한 글 문서(.md, .txt). 브라우저가 글자로 읽어 보낸다."""

    name: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=MAX_DOCUMENT_CHARS)


class ChatIn(BaseModel):
    message: str = Field(default="", max_length=MAX_MESSAGE_CHARS)
    conversation_id: int | None = None
    page_entry_id: int | None = None
    image_ids: list[int] = Field(default_factory=list, max_length=MAX_PER_MESSAGE)
    documents: list[DocumentIn] = Field(default_factory=list, max_length=MAX_DOCUMENTS)
    # 새 대화를 시작할 때만 쓰인다: 모의 면접 모드와 범위
    mode: Literal["chat", "interview"] = "chat"
    interview_project: str | None = Field(default=None, max_length=100)
    interview_entry_id: int | None = None

    @model_validator(mode="after")
    def _not_empty(self):
        if not self.message.strip() and not self.image_ids and not self.documents:
            raise ValueError("메시지나 캡처 중 하나는 있어야 해요")
        return self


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


@router.post("/images", status_code=status.HTTP_201_CREATED)
async def upload_images(
    files: list[UploadFile] = File(...), user: User = Depends(require_api_user), db: Session = Depends(get_db)
):
    if len(files) > MAX_PER_MESSAGE:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"캡처는 한 번에 {MAX_PER_MESSAGE}장까지 보낼 수 있어요.")
    uploads = [await read_upload(f) for f in files]
    saved = []
    try:
        for u in uploads:
            saved.append(save_image(db, user.id, u))
    except AttachmentError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    return [{"id": img.id, "url": f"/api/agent/images/{img.id}", "name": img.original_name} for img in saved]


@router.get("/images/{image_id}")
def get_image(image_id: int, user: User = Depends(require_api_user), db: Session = Depends(get_db)):
    img = db.get(AgentImage, image_id)
    if img is None or img.user_id != user.id or not image_path(img).exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "캡처를 찾을 수 없습니다")
    return FileResponse(image_path(img), media_type=img.content_type,
                        headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})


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
                scope = {}
                if body.mode == "interview":
                    if body.interview_entry_id:
                        scope["entry_id"] = body.interview_entry_id
                    elif body.interview_project and body.interview_project.strip():
                        scope["project"] = body.interview_project.strip()
                conv = AgentConversation(user_id=user_id, mode=body.mode, scope=scope,
                                         title="모의 면접" if body.mode == "interview" else "")
                db.add(conv)
                db.commit()
                db.refresh(conv)
            images = []
            for img_id in dict.fromkeys(body.image_ids):  # 같은 id 중복 제거, 순서 유지
                img = db.get(AgentImage, img_id)
                if img is None or img.user_id != user_id or img.conversation_id not in (None, conv.id):
                    yield _sse({"type": "error", "message": "캡처를 찾을 수 없어요. 다시 올려 주세요."})
                    return
                img.conversation_id = conv.id
                images.append(img)
            db.commit()
            yield _sse({"type": "conversation", "id": conv.id})
            docs = [(d.name, d.text) for d in body.documents]
            for event in run_turn(db, client, settings, conv, body.message, body.page_entry_id, images, docs):
                yield _sse(event)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# 서버가 붙인 안내(보고 있는 기록, 캡처 장수)는 화면에 다시 보이지 않게 뗀다
_HIDDEN_NOTES = re.compile(
    r"\n\n\((?:사용자가 지금 보고 있는 기록: \d+번|캡처 \d+장을 함께 보냈습니다|면접 연습 범위: [^\n]*)\)"
)


def _display_items(conv: AgentConversation) -> list[dict]:
    """API 형식 대화를 화면용으로 바꾼다(도구 결과·thinking 은 숨김)."""
    items: list[dict] = []
    for m in conv.messages:
        blocks = m.content if isinstance(m.content, list) else [{"type": "text", "text": m.content}]
        doc_names = [n for b in blocks if b.get("type") == "text" and (n := document_name(b.get("text", "")))]
        texts = [b.get("text", "") for b in blocks
                 if b.get("type") == "text" and document_name(b.get("text", "")) is None]
        if not texts:
            continue
        text = "".join(texts)
        if m.role == "user":
            shown = _HIDDEN_NOTES.sub("", text)
            if shown in ("(캡처만 보냈어요)", "(문서만 보냈어요)"):
                shown = ""
            item = {"role": "user", "text": shown, "image_ids": image_ids_in(blocks)}
            if doc_names:
                item["documents"] = doc_names
            items.append(item)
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
    practices = db.execute(
        select(InterviewPractice, Entry).join(Entry, Entry.id == InterviewPractice.entry_id)
        .where(InterviewPractice.conversation_id == conv.id).order_by(InterviewPractice.id)
    )
    return {
        "conversation": {"id": conv.id, "title": conv.title, "mode": conv.mode},
        "items": _display_items(conv),
        "drafts": [draft_view(d) for d in drafts],
        "practices": [practice_view(r, e) for r, e in practices],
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
def save_draft(
    draft_id: int,
    attach_images: bool | None = None,
    user: User = Depends(require_api_user),
    db: Session = Depends(get_db),
):
    """확인 게이트: 사용자가 [저장]을 눌렀을 때만 실제 기록을 만든다.

    attach_images: 카드의 '캡처 첨부' 체크 상태. 안 보내면 초안에 정해 둔 값을 따른다.
    """
    draft = _own_pending_draft(db, draft_id, user)
    try:
        data = EntryIn(**draft.payload)
    except ValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "초안 내용이 올바르지 않습니다") from exc
    entry = svc.create_entry(db, data)
    draft.status = "saved"
    draft.entry_id = entry.id
    db.commit()
    attached = 0
    if draft.image_ids and (draft.attach_images if attach_images is None else attach_images):
        attached = attach_to_entry(db, entry, list(draft.image_ids))
    return {"entry_id": entry.id, "url": f"/entries/{entry.id}", "attached": attached}


@router.post("/drafts/{draft_id}/discard")
def discard_draft(draft_id: int, user: User = Depends(require_api_user), db: Session = Depends(get_db)):
    draft = _own_pending_draft(db, draft_id, user)
    draft.status = "discarded"
    db.commit()
    return {"status": "discarded"}
