"""나의 문제해결 방식: 기록에서 반복해서 쓴 방식을 이름 붙여 정리하고, 근거 기록을 붙인다.

방식 내용(이름·정의·단계·결과)은 사용자가 직접 쓴다. 자동으로 채우지 않는다.
'누가 찾았나(discovery)'는 기록 쪽 값이라, 한 기록을 여러 방식에 붙여도 같은 값으로 보인다.
"""

from dataclasses import dataclass

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from app.models import Approach, Entry, approach_entry

CATEGORIES: list[tuple[str, str]] = [
    ("define", "문제 정의 · 소통"),
    ("guard", "보안 · 데이터"),
    ("build", "개발 · 협업"),
]
CATEGORY_LABELS = dict(CATEGORIES)

DISCOVERIES: list[tuple[str, str]] = [
    ("self", "내가 먼저 발견"),
    ("requested", "요청받음"),
    ("incident", "장애로 드러남"),
    ("", "모름"),
]
DISCOVERY_LABELS = dict(DISCOVERIES)

FIELDS = ("title", "category", "definition", "when_to_use", "steps", "result", "not_fit")
LIMITS = {"title": 200}


class ApproachError(ValueError):
    pass


@dataclass
class Kpi:
    linked: int  # 방식에 근거로 붙은 기록 수(중복 없이)
    self_found: int  # 그중 '내가 먼저 발견'
    unknown: int  # 그중 아직 고르지 않은 것

    @property
    def percent(self) -> int | None:
        return round(self.self_found * 100 / self.linked) if self.linked else None


def list_grouped(db: Session) -> list[tuple[str, str, list[Approach]]]:
    """분류별 방식 목록. 각 분류 안에서는 근거가 많은 순."""
    rows = list(db.scalars(select(Approach)))
    rows.sort(key=lambda a: (-len(a.entries), a.id))
    return [(key, label, [a for a in rows if a.category == key]) for key, label in CATEGORIES]


def kpi(db: Session) -> Kpi:
    linked_ids = select(approach_entry.c.entry_id).distinct().scalar_subquery()
    q = select(Entry.discovery, func.count()).where(Entry.id.in_(linked_ids)).group_by(Entry.discovery)
    counts = dict(db.execute(q).all())
    return Kpi(linked=sum(counts.values()), self_found=counts.get("self", 0), unknown=counts.get("", 0))


def self_found(approach: Approach) -> int:
    return sum(1 for e in approach.entries if e.discovery == "self")


def clean(values: dict[str, str]) -> dict[str, str]:
    data = {k: (values.get(k) or "").strip() for k in FIELDS}
    if not data["title"]:
        raise ApproachError("방식 이름을 적어 주세요.")
    if len(data["title"]) > LIMITS["title"]:
        raise ApproachError("방식 이름은 200자까지예요.")
    if data["category"] not in CATEGORY_LABELS:
        data["category"] = "build"
    return data


def create(db: Session, values: dict[str, str]) -> Approach:
    a = Approach(**clean(values))
    db.add(a)
    db.commit()
    return a


def update(db: Session, a: Approach, values: dict[str, str]) -> Approach:
    for k, v in clean(values).items():
        setattr(a, k, v)
    db.commit()
    return a


def remove(db: Session, a: Approach) -> None:
    db.delete(a)
    db.commit()


def link(db: Session, a: Approach, entry_id: int) -> bool:
    """근거 기록 붙이기. 이미 붙어 있으면 False."""
    if db.get(Entry, entry_id) is None:
        raise ApproachError("그 번호의 기록이 없어요.")
    exists = db.execute(
        select(approach_entry).where(approach_entry.c.approach_id == a.id, approach_entry.c.entry_id == entry_id)
    ).first()
    if exists:
        return False
    db.execute(insert(approach_entry).values(approach_id=a.id, entry_id=entry_id))
    db.commit()
    db.expire(a, ["entries"])
    return True


def unlink(db: Session, a: Approach, entry_id: int) -> None:
    db.execute(
        delete(approach_entry).where(approach_entry.c.approach_id == a.id, approach_entry.c.entry_id == entry_id)
    )
    db.commit()
    db.expire(a, ["entries"])


def set_discovery(db: Session, e: Entry, value: str) -> None:
    if value not in DISCOVERY_LABELS:
        raise ApproachError("고를 수 없는 값이에요.")
    e.discovery = value
    db.commit()


def for_entry(db: Session, entry_id: int) -> list[Approach]:
    q = (
        select(Approach)
        .join(approach_entry, approach_entry.c.approach_id == Approach.id)
        .where(approach_entry.c.entry_id == entry_id)
        .order_by(Approach.title)
    )
    return list(db.scalars(q))


def all_approaches(db: Session) -> list[Approach]:
    return list(db.scalars(select(Approach).order_by(Approach.title)))


def find_entries(db: Session, q: str, exclude: set[int], limit: int = 8) -> list[Entry]:
    """근거로 붙일 기록 찾기: 'No.23', '23' 같은 번호나 제목 일부."""
    q = q.strip()
    if not q:
        return []
    digits = q.lower().removeprefix("no.").removeprefix("no").strip()
    stmt = select(Entry)
    if digits.isdigit():
        stmt = stmt.where(Entry.id == int(digits))
    else:
        stmt = stmt.where(Entry.title.ilike(f"%{q}%")).order_by(Entry.id.desc())
    return [e for e in db.scalars(stmt.limit(limit + len(exclude))) if e.id not in exclude][:limit]


def star_target(a: Approach) -> Entry | None:
    """STAR 답변을 만들 기록: '내가 먼저 발견'한 근거를 먼저, 없으면 첫 근거."""
    return next((e for e in a.entries if e.discovery == "self"), a.entries[0] if a.entries else None)


def to_markdown(db: Session) -> str:
    k = kpi(db)
    out = ["# 나의 문제해결 방식", ""]
    if k.linked:
        out += [f"내가 먼저 발견한 문제: {k.percent}% (근거 기록 {k.linked}건 중 {k.self_found}건)", ""]
    for _key, label, items in list_grouped(db):
        if not items:
            continue
        out += [f"## {label}", ""]
        for a in items:
            out += [f"### {a.title}", ""]
            if a.definition:
                out += [a.definition, ""]
            if a.result:
                out += [f"- 결과: {a.result}"]
            if a.when_to_use:
                out += [f"- 언제 쓰나: {a.when_to_use}"]
            if a.not_fit:
                out += [f"- 안 맞는 경우: {a.not_fit}"]
            if a.step_list:
                out += ["", "어떻게:"] + [f"{i}. {s}" for i, s in enumerate(a.step_list, 1)]
            if a.entries:
                out += ["", "근거 기록:"] + [
                    f"- No.{e.id:03d} {e.title}" + (f" ({DISCOVERY_LABELS[e.discovery]})" if e.discovery else "")
                    for e in a.entries
                ]
            out += [""]
    return "\n".join(out).rstrip() + "\n"
