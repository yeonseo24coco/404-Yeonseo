"""기록 ↔ Markdown 파일 변환.

내보내기 형식(기록 1건 = 파일 1개):

    ---
    title: docker compose up 시 5432 포트 충돌
    status: resolved
    visibility: private
    tags: [docker, postgres]
    created: 2026-12-08T11:01:00+09:00
    updated: 2026-12-08T11:01:00+09:00
    ---

    # docker compose up 시 5432 포트 충돌

    ## 증상
    ...
    ## 오류 메시지
    ```text
    ...
    ```
    ## 환경 / ## 원인 / ## 해결 / ## 참고 링크

가져오기(parse_markdown)는 이 형식은 물론, 앞머리(front matter)가 없거나
제목 이름이 조금 다른 일반 메모도 최대한 읽는다.
"""

import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path

import yaml
from sqlalchemy import select

from app.models import FIELD_LABELS, TEXT_FIELDS, Entry
from app.services.attachments import file_path as attachment_file_path
from app.services.links import parse_link_line
from app.templating import KST

# 내보낼 때 쓰는 섹션 제목(순서대로)
SECTION_TITLES = {f: FIELD_LABELS[f] for f in TEXT_FIELDS}
LINKS_TITLE = "참고 링크"
IMAGES_TITLE = "에러 화면"

# 가져올 때 알아보는 섹션 제목(소문자, 공백·기호 제거 후 비교)
SECTION_ALIASES = {
    "symptom": ["증상", "문제", "현상", "상황", "symptom", "symptoms", "problem", "issue"],
    "error_message": [
        "오류메시지", "오류", "에러", "에러메시지", "에러로그", "오류로그", "로그",
        "error", "errormessage", "errors", "log", "logs", "stacktrace", "traceback",
    ],
    "environment": ["환경", "버전", "실행환경", "개발환경", "environment", "env", "versions"],
    "cause": ["원인", "이유", "cause", "rootcause", "reason"],
    "solution": ["해결", "해결방법", "해결책", "조치", "방법", "solution", "fix", "resolution", "howtofix"],
    "attempts": [
        "시도한것", "시도", "시도한방법", "가설", "가설과검증", "확인한것", "디버깅", "해결과정", "과정", "트러블슈팅과정",
        "attempts", "tried", "whatitried", "hypothesis", "investigation", "debugging",
    ],
    "prevention": ["재발방지", "재발방지대책", "예방", "방지책", "후속조치", "prevention", "followup", "actionitems"],
    "lessons": [
        "배운점", "배운것", "교훈", "느낀점", "회고", "알게된점", "learned", "lessons", "lessonslearned", "takeaways",
    ],
    "my_role": ["내역할", "역할", "담당", "기여", "myrole", "role", "contribution"],
    "links": ["참고링크", "참고", "링크", "출처", "참고자료", "references", "reference", "links", "refs", "sources"],
    # 이미지 섹션은 가져오지 않는다(파일은 웹 화면에서 다시 첨부)
    "images": ["에러화면", "첨부", "첨부이미지", "이미지", "스크린샷", "images", "screenshots", "attachments"],
}
_ALIAS_TO_FIELD = {alias: f for f, aliases in SECTION_ALIASES.items() for alias in aliases}

_FRONT_MATTER = re.compile(r"\A﻿?---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_TAGS_LINE = re.compile(r"^\s*(?:태그|tags?)\s*[:：]\s*(.+)$", re.IGNORECASE)
_INVALID_FILENAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


# ---------- 내보내기 ----------


def _fence_for(text: str) -> str:
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def entry_to_markdown(entry: Entry) -> str:
    meta = {
        "title": entry.title,
        **({"project": entry.project} if entry.project else {}),
        "status": entry.status,
        "visibility": entry.visibility,
        "tags": entry.tag_names,
        "created": entry.created_at.astimezone(KST).isoformat(timespec="seconds"),
        "updated": entry.updated_at.astimezone(KST).isoformat(timespec="seconds"),
    }
    parts = [
        "---",
        yaml.safe_dump(meta, allow_unicode=True, sort_keys=False, default_flow_style=None).strip(),
        "---",
        "",
        f"# {entry.title}",
    ]
    for field_name, heading in SECTION_TITLES.items():
        value = getattr(entry, field_name).strip()
        if not value:
            continue
        parts += ["", f"## {heading}", ""]
        if field_name == "error_message":
            fence = _fence_for(value)
            parts += [f"{fence}text", value, fence]
        else:
            parts.append(value)
    if entry.attachments:
        parts += ["", f"## {IMAGES_TITLE}", ""]
        parts += [f"![{_md_alt(a.original_name)}]({attachment_export_path(entry, a)})" for a in entry.attachments]
    if entry.links:
        parts += ["", f"## {LINKS_TITLE}", ""]
        parts += [f"- [{link.title or link.url}]({link.url})" for link in entry.links]
    return "\n".join(parts) + "\n"


def _md_alt(text: str) -> str:
    return re.sub(r"[\[\]]", "", text)


def attachment_export_path(entry: Entry, att) -> str:
    """내보낸 Markdown 파일 기준 상대 경로."""
    return f"attachments/{entry.id:04d}/{att.stored_name}"


def export_filename(entry: Entry) -> str:
    slug = _INVALID_FILENAME.sub("", entry.title)
    slug = re.sub(r"\s+", "-", slug).strip("-.")[:60] or "entry"
    return f"{entry.id:04d}-{slug}.md"


def export_all(db) -> list[tuple[str, bytes]]:
    """모든 기록을 (상대 경로, 내용) 목록으로. Markdown 파일과 첨부 이미지 파일을 함께 돌려준다."""
    files: list[tuple[str, bytes]] = []
    for e in db.scalars(select(Entry).order_by(Entry.id)).all():
        files.append((export_filename(e), entry_to_markdown(e).encode("utf-8")))
        for a in e.attachments:
            path = attachment_file_path(a)
            if path.exists():
                files.append((attachment_export_path(e, a), path.read_bytes()))
    return files


def export_zip_bytes(db) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in export_all(db):
            zf.writestr(f"404-yeonseo/{name}", content)
    return buf.getvalue()


# ---------- 가져오기 ----------


@dataclass
class ParsedEntry:
    """Markdown 파일 하나를 읽은 결과. to_payload()가 API에 보낼 JSON."""

    title: str
    project: str = ""
    symptom: str = ""
    error_message: str = ""
    environment: str = ""
    cause: str = ""
    solution: str = ""
    attempts: str = ""
    prevention: str = ""
    lessons: str = ""
    my_role: str = ""
    status: str | None = None
    visibility: str = "private"
    tags: list[str] = field(default_factory=list)
    links: list[dict] = field(default_factory=list)
    created_at: datetime | None = None
    matched_sections: list[str] = field(default_factory=list)
    unmatched_sections: list[str] = field(default_factory=list)

    def to_payload(self) -> dict:
        status = self.status if self.status in ("resolved", "unresolved") else None
        if status is None:
            status = "resolved" if self.solution.strip() else "unresolved"
        payload = {
            "title": self.title[:200],
            "project": self.project.strip()[:100],
            **{f: getattr(self, f).strip() for f in TEXT_FIELDS},
            "status": status,
            "visibility": self.visibility if self.visibility in ("private", "public") else "private",
            "tags": self.tags,
            # http(s) 링크만 보낸다(그 외 주소는 API가 거절해서 기록 전체가 실패하므로).
            "links": [
                l for l in self.links if l["url"].lower().startswith(("http://", "https://"))
            ][:20],
        }
        if self.created_at is not None:
            payload["created_at"] = self.created_at.isoformat()
        return payload


def _normalize_heading(text: str) -> str:
    text = re.sub(r"[\s_\-:：.()\[\]/·]+", "", text.lower())
    return re.sub(r"^[^\w가-힣]+", "", text)  # 앞쪽 이모지·기호 제거


def _to_datetime(value) -> datetime | None:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, date):
        dt = datetime.combine(value, time(0, 0))
    elif isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
    else:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=KST)


def _as_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [str(value)]


def _links_from_meta(value) -> list[dict]:
    links = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, dict) and item.get("url"):
            links.append({"title": str(item.get("title", "")), "url": str(item["url"])})
        elif isinstance(item, str):
            parsed = parse_link_line(item)
            if parsed:
                links.append({"title": parsed[0], "url": parsed[1]})
    return links


def _strip_single_fence(text: str) -> str:
    """오류 메시지 칸이 코드 블록 하나로만 되어 있으면 펜스를 벗긴다."""
    lines = text.strip().splitlines()
    if len(lines) >= 2:
        m = _FENCE.match(lines[0])
        if m and lines[-1].strip() == m.group(1) and not any(
            l.strip().startswith(m.group(1)) for l in lines[1:-1]
        ):
            return "\n".join(lines[1:-1])
    return text.strip()


def parse_markdown(text: str, fallback_title: str, fallback_created: datetime | None = None) -> ParsedEntry:
    text = text.replace("\r\n", "\n").lstrip("﻿")
    meta: dict = {}
    m = _FRONT_MATTER.match(text)
    if m:
        try:
            loaded = yaml.safe_load(m.group(1))
            meta = loaded if isinstance(loaded, dict) else {}
        except yaml.YAMLError:
            meta = {}
        text = text[m.end():]

    title = str(meta.get("title") or "").strip()
    sections: dict[str, list[str]] = {k: [] for k in SECTION_ALIASES}
    loose: list[str] = []  # 알아보지 못한 내용 → 증상 칸으로
    matched: list[str] = []
    unmatched: list[str] = []
    tags = _as_list(meta.get("tags") or meta.get("태그"))

    current: str | None = None
    in_fence: str | None = None  # 코드 블록 안에서는 '#' 줄을 제목으로 보지 않는다

    def append(line: str) -> None:
        (sections[current] if current else loose).append(line)

    for line in text.split("\n"):
        stripped = line.strip()
        if in_fence:
            if stripped.startswith(in_fence) and set(stripped) == {in_fence[0]}:
                in_fence = None
            append(line)
            continue
        fence = _FENCE.match(line)
        if fence:
            in_fence = fence.group(1)
            append(line)
            continue
        heading = _HEADING.match(line)
        if heading:
            level, heading_text = len(heading.group(1)), heading.group(2).strip()
            if level == 1 and not title:
                title = heading_text
                current = None
                continue
            if level == 1 and heading_text == title:
                continue
            field_name = _ALIAS_TO_FIELD.get(_normalize_heading(heading_text))
            if field_name:
                current = field_name
                matched.append(heading_text)
                continue
            if current is None or level <= 2:
                # 모르는 섹션: 제목을 남긴 채 증상 칸에 넣는다
                current = None
                unmatched.append(heading_text)
                loose.append(f"**{heading_text}**")
                continue
        tag_line = _TAGS_LINE.match(line)  # "태그: a, b" 줄은 어느 섹션에 있든 태그로
        if tag_line:
            tags += [t for t in re.split(r"[,\s#]+", tag_line.group(1)) if t]
            continue
        append(line)

    sections.pop("images")
    links = _links_from_meta(meta.get("links"))
    for line in sections.pop("links"):
        parsed = parse_link_line(line)
        if parsed:
            links.append({"title": parsed[0], "url": parsed[1]})

    def joined(lines: list[str]) -> str:
        return "\n".join(lines).strip()

    symptom = "\n\n".join(p for p in (joined(sections["symptom"]), joined(loose)) if p)
    created = _to_datetime(meta.get("created") or meta.get("date") or meta.get("작성일")) or fallback_created

    return ParsedEntry(
        title=title or fallback_title,
        project=str(meta.get("project") or meta.get("프로젝트") or "").strip(),
        symptom=symptom,
        error_message=_strip_single_fence(joined(sections["error_message"])),
        environment=joined(sections["environment"]),
        cause=joined(sections["cause"]),
        solution=joined(sections["solution"]),
        attempts=joined(sections["attempts"]),
        prevention=joined(sections["prevention"]),
        lessons=joined(sections["lessons"]),
        my_role=joined(sections["my_role"]),
        status=str(meta.get("status")) if meta.get("status") else None,
        visibility=str(meta.get("visibility") or "private"),
        tags=tags,
        links=links,
        created_at=created,
        matched_sections=matched,
        unmatched_sections=unmatched,
    )


def parse_markdown_file(path: Path, use_mtime: bool = True) -> ParsedEntry:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("cp949", errors="replace")  # 옛날 Windows 메모장 파일
    fallback_created = (
        datetime.fromtimestamp(path.stat().st_mtime, tz=KST) if use_mtime else None
    )
    return parse_markdown(text, fallback_title=path.stem, fallback_created=fallback_created)
