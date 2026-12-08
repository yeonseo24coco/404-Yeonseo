"""디버니 채팅에 올린 캡처: 저장, Claude에 보낼 이미지 블록, 기록 첨부로 옮기기.

- 형식 검사는 기록 첨부와 같다(png·jpg·gif·webp, 매직 바이트로 확인).
- Claude API는 이미지 한 장을 base64로 보내므로, 원본은 3.75MB까지만 받는다(base64로 약 5MB).
- 대화 기록(agent_message)에는 base64 대신 {"type": "image", "source": {"type": "agent_image", "id": N}}만 저장하고,
  API로 보낼 때마다 같은 내용으로 펼친다(같은 바이트라 프롬프트 캐시도 그대로 맞는다).
"""

import base64
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.models import AgentImage
from app.models import Entry
from app.services.attachments import (
    MAX_PER_ENTRY,
    TYPES,
    AttachmentError,
    UploadData,
    add_attachments,
    upload_dir,
    validate,
)

MAX_IMAGE_BYTES = 3_750_000
MAX_PER_MESSAGE = 3
SOURCE_TYPE = "agent_image"


def image_path(img: AgentImage) -> Path:
    return upload_dir() / img.stored_name


def save_image(db: Session, user_id: int, upload: UploadData) -> AgentImage:
    name = Path(upload.filename).name if upload.filename else "캡처"
    if len(upload.data) > MAX_IMAGE_BYTES:
        raise AttachmentError(f"{name}: 채팅 캡처는 3.7MB까지 올릴 수 있어요({len(upload.data) / 1024 / 1024:.1f}MB).")
    content_type = validate(upload)
    folder = upload_dir() / "agent"
    folder.mkdir(parents=True, exist_ok=True)
    stored = f"agent/{uuid.uuid4().hex}.{TYPES[content_type]}"
    (upload_dir() / stored).write_bytes(upload.data)
    img = AgentImage(
        user_id=user_id, original_name=name[:255], stored_name=stored,
        content_type=content_type, size=len(upload.data),
    )
    db.add(img)
    db.commit()
    db.refresh(img)
    return img


def placeholder(img: AgentImage) -> dict:
    return {"type": "image", "source": {"type": SOURCE_TYPE, "id": img.id}}


def expand_content(db: Session, content):
    """DB에 저장된 메시지 내용 → API로 보낼 내용(캡처 자리표시를 base64 이미지로)."""
    if not isinstance(content, list):
        return content
    out = []
    for block in content:
        src = block.get("source") if isinstance(block, dict) and block.get("type") == "image" else None
        if src and src.get("type") == SOURCE_TYPE:
            img = db.get(AgentImage, src.get("id"))
            if img is None or not image_path(img).exists():
                out.append({"type": "text", "text": "(지워진 캡처)"})
                continue
            data = base64.standard_b64encode(image_path(img).read_bytes()).decode("ascii")
            out.append({"type": "image", "source": {"type": "base64", "media_type": img.content_type, "data": data}})
        else:
            out.append(block)
    return out


def image_ids_in(content) -> list[int]:
    if not isinstance(content, list):
        return []
    return [
        b["source"]["id"] for b in content
        if isinstance(b, dict) and b.get("type") == "image" and (b.get("source") or {}).get("type") == SOURCE_TYPE
    ]


def conversation_images(db: Session, conversation_id: int) -> list[AgentImage]:
    return list(db.scalars(
        select(AgentImage).where(AgentImage.conversation_id == conversation_id).order_by(AgentImage.id)
    ))


def attach_to_entry(db: Session, entry: Entry, image_ids: list[int]) -> int:
    """초안에 딸린 캡처를 기록 첨부로 복사한다(기록당 최대 장수까지). 붙인 장수를 돌려준다."""
    room = MAX_PER_ENTRY - len(entry.attachments)
    uploads = []
    for img_id in image_ids[: max(room, 0)]:
        img = db.get(AgentImage, img_id)
        if img is not None and image_path(img).exists():
            uploads.append(UploadData(filename=img.original_name or Path(img.stored_name).name,
                                      data=image_path(img).read_bytes()))
    return len(add_attachments(db, entry, uploads))
