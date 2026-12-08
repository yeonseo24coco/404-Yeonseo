"""면접 노트(4-A, LLM 없음): 기록 → STAR 카드, 빈칸 알림, 1분 스크립트, 기술 키워드 지도.

원칙: 기록에 없는 경험은 만들지 않는다. 자동 초안은 기록 칸의 문장을 옮겨 붙이기만 하고,
비어 있는 부분은 '빈칸'으로 알려 준다.
"""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Entry, InterviewCard
from app.services import entries as svc

STAR_KEYS = ("situation", "task", "action", "result")
STAR_LABELS = {"situation": "S", "task": "T", "action": "A", "result": "R"}
STAR_NAMES = {"situation": "상황", "task": "과제", "action": "행동", "result": "결과"}
CHARS_PER_SECOND = 5.0  # 한국어 발표 속도(공백 제외 약 300자/분)
TARGET_PER_PROJECT = 2
STALE_DAYS = 7

# 면접에서 자주 묻는 주제. 태그·본문에 이 단어들이 하나도 없으면 '비어 있음'으로 보여 준다.
TOPICS: dict[str, tuple[str, ...]] = {
    "테스트 코드": ("test", "테스트", "junit", "pytest"),
    "배포·CI": ("배포", "deploy", "ci", "github actions", "nginx", "aws"),
    "성능": ("성능", "performance", "느림", "지연", "slow", "캐시", "cache", "n+1"),
    "보안": ("보안", "security", "csrf", "xss", "권한", "rate-limit"),
    "동시성": ("동시성", "동시", "concurrency", "race", "lock", "경합"),
    "트랜잭션·DB": ("트랜잭션", "transaction", "jpa", "sql", "db"),
    "외부 API": ("외부api", "api", "kopis", "portone", "timeout"),
}


def _clean(md: str) -> str:
    """Markdown 기호·코드 블록·출처 줄을 지우고 말하기 좋은 한 덩어리 문장으로."""
    lines = []
    in_code = False
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("```") or s.startswith("~~~"):
            in_code = not in_code  # 코드 블록 안 내용은 말로 하기 어려워 뺀다
            continue
        if in_code or not s or s.startswith("출처:"):
            continue
        s = re.sub(r"^[-*+]\s+|^\d+\.\s+", "", s)
        s = s.replace("**", "").replace("`", "")
        lines.append(s)
    return " ".join(lines).strip()


def _first_line(text: str) -> str:
    return next((l.strip() for l in text.splitlines() if l.strip()), "")


def auto_star(e: Entry) -> dict[str, str]:
    """기록 칸으로 만든 STAR 초안(지어내지 않고 옮겨 붙이기만)."""
    symptom = _clean(e.symptom.split("\n\n", 1)[-1] if e.symptom.startswith("- 이슈:") else e.symptom)
    where = f"{e.project} 프로젝트에서 " if e.project else ""
    situation = f"{where}{symptom or e.title}".strip()

    err = _first_line(e.error_message)
    task = f"'{err}' 오류의 원인을 찾아 해결해야 했습니다." if err else f"'{e.title}' 문제를 해결해야 했습니다."

    parts = []
    if e.attempts.strip():
        parts.append(_clean(e.attempts))
    if e.cause.strip():
        parts.append("원인은 " + _clean(e.cause))
    if e.solution.strip():
        parts.append(_clean(e.solution))
    action = " ".join(parts)

    rparts = []
    if e.status == "resolved":
        rparts.append("문제를 해결했습니다.")
    if e.prevention.strip():
        rparts.append("재발을 막기 위해 " + _clean(e.prevention))
    if e.lessons.strip():
        rparts.append("이 경험으로 " + _clean(e.lessons))
    result = " ".join(rparts)
    return {"situation": situation, "task": task, "action": action, "result": result}


@dataclass
class CardView:
    entry: Entry
    card: InterviewCard | None
    star: dict[str, str]  # 실제로 보여 줄 S/T/A/R(직접 쓴 것이 우선)
    edited: dict[str, bool]  # 칸별로 직접 쓴 것인지
    impact: str
    gaps: list[str] = field(default_factory=list)

    @property
    def state(self) -> str:
        """미작성 / 작성 중 / 완료"""
        n = sum(self.edited.values())
        if n == 4 and self.entry.my_role.strip():
            return "done"
        return "wip" if n or (self.card and self.card.impact) else "none"

    @property
    def script(self) -> str:
        r = self.star["result"]
        if self.impact:
            r = f"{r} 결과적으로 {self.impact}.".strip()
        role = f"제 역할은 이랬습니다. {_clean(self.entry.my_role)}" if self.entry.my_role.strip() else ""
        parts = [self.star["situation"], self.star["task"], role, self.star["action"], r]
        return " ".join(p.strip() for p in parts if p.strip())

    @property
    def seconds(self) -> int:
        return round(len(re.sub(r"\s", "", self.script)) / CHARS_PER_SECOND)

    @property
    def practice_count(self) -> int:
        return self.card.practice_count if self.card else 0

    @property
    def last_practiced_at(self) -> datetime | None:
        return self.card.last_practiced_at if self.card else None

    @property
    def stale(self) -> bool:
        last = self.last_practiced_at
        return last is None or datetime.now(UTC) - last > timedelta(days=STALE_DAYS)


def card_view(db: Session, e: Entry) -> CardView:
    card = db.get(InterviewCard, e.id)
    auto = auto_star(e)
    star, edited = {}, {}
    for k in STAR_KEYS:
        mine = (getattr(card, k) or "").strip() if card else ""
        star[k] = mine or auto[k]
        edited[k] = bool(mine)
    impact = (card.impact or "").strip() if card else ""
    gaps = []
    if not e.my_role.strip():
        gaps.append("내 역할이 비어 있어요 — 팀에서 내가 맡은 부분을 적어 주세요")
    if not impact:
        gaps.append("결과에 숫자가 없어요 — 예: 오류 0건, 응답 시간, 걸린 시간")
    if not e.attempts.strip():
        gaps.append("시도한 것이 비어 있어요 — 어떤 가설을 세우고 어떻게 확인했는지가 면접의 핵심이에요")
    if not e.lessons.strip():
        gaps.append("배운 점이 비어 있어요")
    return CardView(entry=e, card=card, star=star, edited=edited, impact=impact, gaps=gaps)


def save_card(db: Session, e: Entry, values: dict[str, str], my_role: str) -> None:
    card = db.get(InterviewCard, e.id) or InterviewCard(entry_id=e.id)
    auto = auto_star(e)
    for k in STAR_KEYS:
        v = (values.get(k) or "").strip()
        # 자동 초안을 그대로 둔 칸은 '직접 씀'으로 저장하지 않는다(기록이 바뀌면 초안도 따라 바뀌게)
        setattr(card, k, "" if v == auto[k].strip() else v)
    card.impact = (values.get("impact") or "").strip()
    card.updated_at = datetime.now(UTC)
    e.my_role = my_role.strip()
    db.add(card)
    db.commit()


def record_practice(db: Session, e: Entry) -> InterviewCard:
    card = db.get(InterviewCard, e.id) or InterviewCard(entry_id=e.id, practice_count=0)
    card.practice_count = (card.practice_count or 0) + 1
    card.last_practiced_at = datetime.now(UTC)
    db.add(card)
    db.commit()
    return card


def toggle_star(db: Session, e: Entry) -> bool:
    e.starred = not e.starred
    db.commit()
    return e.starred


@dataclass
class InterviewBoard:
    projects: list[tuple[str, int]]  # (프로젝트, 대표 사례 수)
    cards: list[CardView]  # 선택한 프로젝트의 대표 사례
    all_cards: list[CardView]
    candidates: list[Entry]
    keywords: list[tuple[str, int]]
    missing_topics: list[str]
    target: int

    @property
    def done(self) -> int:
        return sum(1 for c in self.all_cards if c.state == "done")

    @property
    def practice_total(self) -> int:
        return sum(c.practice_count for c in self.all_cards)

    @property
    def stale(self) -> list[CardView]:
        return [c for c in self.all_cards if c.stale]


def board(db: Session, project: str | None) -> InterviewBoard:
    starred = list(db.scalars(select(Entry).where(Entry.starred).order_by(Entry.project, Entry.id)))
    all_cards = [card_view(db, e) for e in starred]
    counts: dict[str, int] = {}
    for e in starred:
        counts[e.project or "(프로젝트 없음)"] = counts.get(e.project or "(프로젝트 없음)", 0) + 1
    project_names = [name for name, _ in svc.list_projects(db)]
    projects = [(p, counts.get(p, 0)) for p in project_names] + [
        (p, n) for p, n in counts.items() if p not in project_names
    ]
    current = project or (projects[0][0] if projects else None)
    cards = [c for c in all_cards if (c.entry.project or "(프로젝트 없음)") == current]

    # 추천 후보: 아직 ⭐ 안 했고, 회고·과정이 채워진 기록부터
    rest = db.scalars(select(Entry).where(~Entry.starred))
    def richness(e: Entry) -> int:
        return sum(bool(getattr(e, f).strip()) for f in ("attempts", "lessons", "prevention", "cause", "error_message"))
    candidates = sorted(rest, key=lambda e: (-richness(e), -e.id))[:6]

    keywords = svc.list_tags(db)[:14]
    haystack = " ".join(f"{n} " for n, _ in svc.list_tags(db)).lower()
    text_blob = " ".join(
        f"{e.title} {e.symptom} {e.cause} {e.solution}".lower()
        for e in db.scalars(select(Entry))
    )
    blob = haystack + " " + text_blob

    def mentions(word: str) -> bool:
        if len(word) <= 3 and word.isascii():  # ci, db, sql 같은 짧은 단어는 단어 단위로만
            return re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", blob) is not None
        return word in blob

    missing = [t for t, words in TOPICS.items() if not any(mentions(w) for w in words)]
    target = max(1, len([p for p in projects if p[0] != "(프로젝트 없음)"])) * TARGET_PER_PROJECT
    return InterviewBoard(
        projects=projects, cards=cards, all_cards=all_cards, candidates=candidates,
        keywords=keywords, missing_topics=missing, target=target,
    )


def summary_markdown(db: Session) -> str:
    """면접 전날 볼 한 장 요약(프로젝트별 대표 사례)."""
    starred = list(db.scalars(select(Entry).where(Entry.starred).order_by(Entry.project, Entry.id)))
    out = ["# 면접 노트 한 장 요약", ""]
    current = None
    for e in starred:
        v = card_view(db, e)
        proj = e.project or "(프로젝트 없음)"
        if proj != current:
            out += [f"## {proj}", ""]
            current = proj
        out += [f"### No.{e.id:03d} {e.title}", ""]
        for k in STAR_KEYS:
            out.append(f"- **{STAR_LABELS[k]} {STAR_NAMES[k]}**: {v.star[k] or '(비어 있음)'}")
        out.append(f"- **내 역할**: {e.my_role.strip() or '(비어 있음)'}")
        out.append(f"- **결과(수치)**: {v.impact or '(비어 있음)'}")
        if e.lessons.strip():
            out.append(f"- **배운 점**: {_clean(e.lessons)}")
        out += ["", f"> 1분 스크립트(약 {v.seconds}초): {v.script}", ""]
    if not starred:
        out.append("아직 ⭐ 대표 사례가 없습니다. 기록 상세 화면에서 ⭐를 눌러 골라 주세요.")
    return "\n".join(out).rstrip() + "\n"
