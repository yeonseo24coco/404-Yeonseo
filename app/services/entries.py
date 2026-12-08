from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import Entry, ReferenceLink, Tag, entry_tag
from app.schemas import AttachmentOut, EntryIn, EntryOut, LinkIn, LinkOut
from app.services.attachments import file_path

MAX_TAG_LENGTH = 50
MAX_TAGS = 20


def normalize_tags(raw: list[str] | str) -> list[str]:
    """태그를 소문자·공백 제거·중복 제거한다. 문자열이면 쉼표로 나눈다."""
    if isinstance(raw, str):
        raw = raw.split(",")
    seen: dict[str, None] = {}
    for t in raw:
        name = " ".join(t.strip().lower().lstrip("#").split())
        if name:
            seen.setdefault(name[:MAX_TAG_LENGTH], None)
    return list(seen)[:MAX_TAGS]


def _resolve_tags(db: Session, names: list[str]) -> list[Tag]:
    if not names:
        return []
    existing = {t.name: t for t in db.scalars(select(Tag).where(Tag.name.in_(names)))}
    tags = []
    for name in names:
        tag = existing.get(name)
        if tag is None:
            tag = Tag(name=name)
            db.add(tag)
        tags.append(tag)
    return tags


def _delete_orphan_tags(db: Session) -> None:
    used = select(entry_tag.c.tag_id)
    db.execute(delete(Tag).where(Tag.id.not_in(used)))


def _build_links(links: list[LinkIn]) -> list[ReferenceLink]:
    seen: set[str] = set()
    result = []
    for link in links:
        if link.url in seen:
            continue
        seen.add(link.url)
        result.append(ReferenceLink(url=link.url, title=link.title, position=len(result)))
    return result


def to_out(entry: Entry) -> EntryOut:
    return EntryOut(
        id=entry.id,
        title=entry.title,
        project=entry.project,
        symptom=entry.symptom,
        error_message=entry.error_message,
        environment=entry.environment,
        cause=entry.cause,
        solution=entry.solution,
        attempts=entry.attempts,
        prevention=entry.prevention,
        lessons=entry.lessons,
        my_role=entry.my_role,
        starred=entry.starred,
        status=entry.status,
        visibility=entry.visibility,
        tags=entry.tag_names,
        links=[LinkOut(url=link.url, title=link.title) for link in entry.links],
        attachments=[
            AttachmentOut(
                id=a.id, url=f"/attachments/{a.id}", original_name=a.original_name,
                content_type=a.content_type, size=a.size,
            )
            for a in entry.attachments
        ],
        created_at=entry.created_at,
        updated_at=entry.updated_at,
    )


def get_entry(db: Session, entry_id: int) -> Entry | None:
    return db.get(Entry, entry_id)


def create_entry(db: Session, data: EntryIn) -> Entry:
    fields = data.model_dump(exclude={"tags", "links", "created_at"})
    entry = Entry(**fields)
    if data.created_at is not None:
        # 기존 메모를 옮길 때 원래 작성일을 유지한다.
        entry.created_at = data.created_at
        entry.updated_at = data.created_at
    entry.tags = _resolve_tags(db, normalize_tags(data.tags))
    entry.links = _build_links(data.links)
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def update_entry(db: Session, entry: Entry, data: EntryIn) -> Entry:
    for key, value in data.model_dump(exclude={"tags", "links", "created_at"}).items():
        setattr(entry, key, value)
    entry.tags = _resolve_tags(db, normalize_tags(data.tags))
    entry.links = _build_links(data.links)
    # 칸 내용이 그대로여도 수정 시각은 갱신한다(태그만 바꾼 경우 등).
    entry.updated_at = func.now()
    db.flush()
    _delete_orphan_tags(db)
    db.commit()
    db.refresh(entry)
    return entry


def delete_entry(db: Session, entry: Entry) -> None:
    files = [file_path(a) for a in entry.attachments]
    db.delete(entry)
    db.flush()
    _delete_orphan_tags(db)
    db.commit()
    for path in files:  # DB에서 지운 뒤 이미지 파일도 정리
        path.unlink(missing_ok=True)


def list_projects(db: Session) -> list[tuple[str, int]]:
    """쓰인 프로젝트 이름과 기록 수(많은 순). 빈 이름은 빼고."""
    rows = db.execute(
        select(Entry.project, func.count())
        .where(Entry.project != "")
        .group_by(Entry.project)
        .order_by(func.count().desc(), Entry.project)
    )
    return [(name, count) for name, count in rows]


def list_tags(db: Session) -> list[tuple[str, int]]:
    rows = db.execute(
        select(Tag.name, func.count(entry_tag.c.entry_id))
        .join(entry_tag, entry_tag.c.tag_id == Tag.id)
        .group_by(Tag.name)
        .order_by(func.count(entry_tag.c.entry_id).desc(), Tag.name)
    )
    return [(name, count) for name, count in rows]
