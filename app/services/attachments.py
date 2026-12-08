"""첨부 이미지 저장·검사·삭제.

- 장당 최대 5MB, png·jpg·gif·webp만. 확장자나 브라우저가 보낸 형식이 아니라
  파일 앞부분(매직 바이트)으로 진짜 이미지인지 확인한다.
- 저장 이름은 무작위(uuid)로 만들어 원래 파일 이름으로 인한 경로 문제를 막는다.
"""

import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Attachment, Entry

MAX_BYTES = 5 * 1024 * 1024
MAX_PER_ENTRY = 10
TYPES = {  # content_type: 확장자
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/gif": "gif",
    "image/webp": "webp",
}


class AttachmentError(ValueError):
    pass


@dataclass
class UploadData:
    filename: str
    data: bytes


async def read_upload(f) -> UploadData:
    """Starlette UploadFile → UploadData. 5MB를 넘는 부분은 읽지 않는다(검사에서 걸러짐)."""
    data = await f.read(MAX_BYTES + 1)
    return UploadData(filename=f.filename or "", data=data)


def sniff_image_type(head: bytes) -> str | None:
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


def upload_dir() -> Path:
    path = Path(get_settings().upload_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path


def file_path(att: Attachment) -> Path:
    return upload_dir() / att.stored_name


def validate(upload: UploadData) -> str:
    """문제가 있으면 AttachmentError, 괜찮으면 content_type을 돌려준다."""
    name = upload.filename or "이미지"
    if not upload.data:
        raise AttachmentError(f"{name}: 빈 파일입니다.")
    if len(upload.data) > MAX_BYTES:
        raise AttachmentError(f"{name}: 5MB를 넘습니다({len(upload.data) / 1024 / 1024:.1f}MB).")
    content_type = sniff_image_type(upload.data[:16])
    if content_type is None:
        raise AttachmentError(f"{name}: png, jpg, gif, webp 이미지만 올릴 수 있습니다.")
    return content_type


def add_attachments(db: Session, entry: Entry, uploads: list[UploadData]) -> list[Attachment]:
    """모두 검사한 뒤에 저장한다(하나라도 잘못되면 아무것도 저장하지 않음)."""
    uploads = [u for u in uploads if u.data or u.filename]
    if not uploads:
        return []
    if len(entry.attachments) + len(uploads) > MAX_PER_ENTRY:
        raise AttachmentError(f"이미지는 기록 하나에 {MAX_PER_ENTRY}장까지 올릴 수 있습니다.")
    checked = [(u, validate(u)) for u in uploads]

    saved: list[Attachment] = []
    written: list[Path] = []
    try:
        for u, content_type in checked:
            stored = f"{uuid.uuid4().hex}.{TYPES[content_type]}"
            path = upload_dir() / stored
            path.write_bytes(u.data)
            written.append(path)
            att = Attachment(
                original_name=(Path(u.filename).name if u.filename else stored)[:255],
                stored_name=stored,
                content_type=content_type,
                size=len(u.data),
            )
            entry.attachments.append(att)
            saved.append(att)
        db.commit()
    except Exception:
        db.rollback()
        for p in written:
            p.unlink(missing_ok=True)
        raise
    return saved


def delete_attachment(db: Session, att: Attachment) -> None:
    path = file_path(att)
    db.delete(att)
    db.commit()
    path.unlink(missing_ok=True)


