"""이력서 초안(4-A, LLM 없음): 트러블슈팅 기록 → 프로젝트 경험 블록과 불릿.

원칙
- 기록에 없는 성과는 만들지 않는다. 자동 불릿은 기록의 제목·내 역할·해결 문장을 옮겨 붙이기만 한다.
- 팀 프로젝트에서 다른 사람이 한 일이 섞이지 않게, 불릿 후보는 '내 역할'이 채워졌거나 ⭐ 대표 사례인 기록만.
- 사용자가 고친 글은 덮어쓰지 않는다. '근거 기록 다시 불러오기'는 아직 없는 기록만 더한다.
- 개인정보(학력·연락처 등) 칸은 두지 않는다.
"""

import re
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Entry, ResumeItem, ResumeProject, ResumeVersion, Tag, entry_tag
from app.services.interview import _clean

DEFAULT_VERSION = "기본"
MAX_BULLET = 300
TECH_TAGS = 6


def default_version(db: Session) -> ResumeVersion:
    v = db.scalar(select(ResumeVersion).order_by(ResumeVersion.id).limit(1))
    if v is None:
        v = ResumeVersion(name=DEFAULT_VERSION)
        db.add(v)
        db.commit()
        db.refresh(v)
    return v


def _project_entries(db: Session, project: str) -> list[Entry]:
    return list(db.scalars(select(Entry).where(Entry.project == project).order_by(Entry.id)))


def candidates(db: Session, project: str) -> list[Entry]:
    """불릿 후보: 내 역할이 채워졌거나 ⭐ 대표 사례인 기록."""
    return [e for e in _project_entries(db, project) if e.my_role.strip() or e.starred]


def _first_sentence(text: str) -> str:
    s = _clean(text)
    s = re.split(r"(?<=[.다음함])\s|(?<=\.)\s", s, maxsplit=1)[0] if s else ""
    return s.strip()


def auto_bullet(e: Entry) -> str:
    """'문제 → 내가 한 것' 한 줄. 기록 문장만 쓴다."""
    problem = re.sub(r"\s*\([^)]*\)\s*$", "", e.title).strip()
    role = _clean(e.my_role)
    action = ""
    m = re.search(r".*\)\s*[.:]?\s*(.+)$", role)  # 마지막 괄호 뒤: '이슈 작성·처리 (ISS-…): 한 일' → '한 일'
    if m and len(m.group(1)) > 8:
        action = m.group(1)
    elif role:
        # 괄호 뒤에 한 일이 없으면 역할 문장 자체(괄호 속 이슈 번호는 뺌)
        action = re.sub(r"\s*\([^)]*\)", "", role).strip()
    if not action and e.solution.strip():
        action = _first_sentence(e.solution)
    action = re.sub(r"\s*\([^)]*\)\s*$", "", action).strip()  # 끝의 (파일명 목록) 같은 괄호 제거
    text = f"{problem} → {action}" if action else problem
    text = text.rstrip(". ")
    return text if len(text) <= 160 else text[:157].rstrip() + "…"


def _tech(db: Session, project: str) -> str:
    rows = db.execute(
        select(Tag.name, func.count()).join(entry_tag, entry_tag.c.tag_id == Tag.id)
        .join(Entry, Entry.id == entry_tag.c.entry_id).where(Entry.project == project)
        .group_by(Tag.name).order_by(func.count().desc(), Tag.name)
    ).all()
    names = [n for n, _ in rows if re.search(r"[A-Za-z]", n)]  # 기술 이름(영문)만
    return ", ".join(names[:TECH_TAGS])


def sync(db: Session, version: ResumeVersion) -> None:
    """기록에 있는데 이력서에 없는 프로젝트 블록을 만든다(처음 만들 때만 불릿도 채움)."""
    have = {p.project for p in db.scalars(select(ResumeProject).where(ResumeProject.version_id == version.id))}
    rows = db.execute(
        select(Entry.project, func.count()).where(Entry.project != "").group_by(Entry.project)
        .order_by(func.count().desc(), Entry.project)
    ).all()
    order = (db.scalar(select(func.max(ResumeProject.sort_order)).where(ResumeProject.version_id == version.id)) or 0)
    changed = False
    for project, _count in rows:
        if project in have:
            continue
        cands = candidates(db, project)
        order += 1
        p = ResumeProject(
            version_id=version.id, project=project, sort_order=order, tech=_tech(db, project),
            # 내 역할이 적힌 기록이 있는 프로젝트만 처음부터 넣는다(나머지는 사용자가 켬)
            included=any(e.my_role.strip() for e in cands),
        )
        db.add(p)
        db.flush()
        for i, e in enumerate(cands, 1):
            db.add(ResumeItem(project_id=p.id, entry_id=e.id, text=auto_bullet(e)[:MAX_BULLET], sort_order=i))
        changed = True
    if changed:
        db.commit()


def add_missing_candidates(db: Session, p: ResumeProject) -> int:
    used = {i.entry_id for i in p.items if i.entry_id}
    new = [e for e in candidates(db, p.project) if e.id not in used]
    last = max((i.sort_order for i in p.items), default=0)
    for k, e in enumerate(new, 1):
        p.items.append(ResumeItem(entry_id=e.id, text=auto_bullet(e)[:MAX_BULLET], sort_order=last + k))
    db.commit()
    return len(new)


def unused_candidates(db: Session, p: ResumeProject) -> list[Entry]:
    used = {i.entry_id for i in p.items if i.entry_id}
    return [e for e in candidates(db, p.project) if e.id not in used]


def move(db: Session, item: ResumeItem, direction: int) -> None:
    p = db.get(ResumeProject, item.project_id)
    items = list(p.items)
    i = items.index(item)
    j = i + direction
    if 0 <= j < len(items):
        items[i], items[j] = items[j], items[i]
        for k, it in enumerate(items, 1):
            it.sort_order = k
        db.commit()


def move_project(db: Session, p: ResumeProject, direction: int) -> None:
    projects = list(db.scalars(select(ResumeProject).where(ResumeProject.version_id == p.version_id)
                               .order_by(ResumeProject.sort_order, ResumeProject.id)))
    i = projects.index(p)
    j = i + direction
    if 0 <= j < len(projects):
        projects[i], projects[j] = projects[j], projects[i]
        for k, it in enumerate(projects, 1):
            it.sort_order = k
        db.commit()


@dataclass
class Block:
    p: ResumeProject
    gaps: list[str]
    unused: list[Entry]

    @property
    def visible(self) -> list[ResumeItem]:
        return [i for i in self.p.items if not i.hidden and i.text.strip()]


def gaps(db: Session, p: ResumeProject) -> list[str]:
    out = []
    if not (p.intro.strip() and p.period.strip()):
        out.append("한 줄 소개와 기간·인원을 적어 주세요 — 예: 공연 티켓 예매 플랫폼 · 2026.10–11 · 5명")
    if not p.role.strip():
        out.append("역할 한 줄이 비어 있어요 — 팀에서 내가 맡은 영역을 적어 주세요")
    visible = [i for i in p.items if not i.hidden and i.text.strip()]
    if len(visible) < 3:
        out.append(f"불릿이 {len(visible)}개예요 — 3~5개가 읽기 좋아요")
    elif len(visible) > 6:
        out.append(f"불릿이 {len(visible)}개예요 — 5개 안팎으로 줄이면 A4 한 장에 들어가요")
    if visible and not any(re.search(r"\d", i.text) for i in visible):
        out.append("결과 수치가 없어요 — 예: 오류 0건, 응답 31초 → 3초처럼 숫자를 하나 넣어 보세요")
    if not candidates(db, p.project):
        out.append("불릿 후보가 없어요 — 이 프로젝트 기록에 '내 역할'을 적거나 ⭐ 대표 사례로 표시해 주세요")
    return out


def blocks(db: Session, version: ResumeVersion) -> list[Block]:
    projects = db.scalars(select(ResumeProject).where(ResumeProject.version_id == version.id)
                          .order_by(ResumeProject.sort_order, ResumeProject.id))
    return [Block(p=p, gaps=gaps(db, p), unused=unused_candidates(db, p)) for p in projects]


def to_markdown(db: Session, version: ResumeVersion) -> str:
    out = ["## 프로젝트 경험", ""]
    for b in blocks(db, version):
        p = b.p
        if not p.included:
            continue
        head = " · ".join(x for x in (p.intro.strip(), p.period.strip(), p.team.strip()) if x)
        out.append(f"### {p.project}" + (f" — {head}" if head else ""))
        out.append("")
        if p.tech.strip():
            out.append(f"- **기술**: {p.tech.strip()}")
        if p.role.strip():
            out.append(f"- **역할**: {p.role.strip()}")
        out += [f"- {i.text.strip()}" for i in b.visible]
        out.append("")
    if len(out) == 2:
        out.append("_(이력서에 넣은 프로젝트가 없어요)_")
    return "\n".join(out).rstrip() + "\n"
