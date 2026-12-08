"""면접 질문 답변 노트: 빈출 질문 목록과 내가 서술한 답(LLM 없음)."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import InterviewQuestion

CATEGORIES = {"tech": "기술", "personal": "인성"}
STATES = {"todo": "미작성", "draft": "작성 중", "done": "완료"}
CHARS_PER_SECOND = 5.0  # 면접 노트 1분 스크립트와 같은 기준(공백 제외 약 300자/분)
MAX_QUESTION = 500
MAX_ANSWER = 20000


def seconds(answer: str) -> int:
    return round(len(re.sub(r"\s", "", answer or "")) / CHARS_PER_SECOND)


@dataclass
class Progress:
    total: int
    done: int
    draft: int

    @property
    def todo(self) -> int:
        return self.total - self.done - self.draft

    @property
    def percent(self) -> int:
        return self.done * 100 // self.total if self.total else 0


def progress(db: Session) -> Progress:
    rows = dict(db.execute(select(InterviewQuestion.status, func.count()).group_by(InterviewQuestion.status)).all())
    return Progress(total=sum(rows.values()), done=rows.get("done", 0), draft=rows.get("draft", 0))


def list_questions(db: Session, category: str | None = None, state: str | None = None,
                   q: str | None = None) -> list[InterviewQuestion]:
    stmt = select(InterviewQuestion)
    if category in CATEGORIES:
        stmt = stmt.where(InterviewQuestion.category == category)
    if state in STATES:
        stmt = stmt.where(InterviewQuestion.status == state)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(InterviewQuestion.question.ilike(like), InterviewQuestion.answer.ilike(like),
                              InterviewQuestion.topic.ilike(like), InterviewQuestion.note.ilike(like)))
    order = [InterviewQuestion.category.desc(), InterviewQuestion.sort_order, InterviewQuestion.id]
    return list(db.scalars(stmt.order_by(*order)))  # 기술(tech) 먼저, 그다음 인성(personal)


def create(db: Session, category: str, question: str, topic: str = "", note: str = "",
           source: str = "", sort_order: int | None = None) -> InterviewQuestion:
    question = question.strip()[:MAX_QUESTION]
    if not question:
        raise ValueError("질문을 입력해 주세요.")
    if category not in CATEGORIES:
        category = "tech"
    if sort_order is None:
        sort_order = (db.scalar(select(func.max(InterviewQuestion.sort_order))) or 0) + 1
    row = InterviewQuestion(category=category, question=question, topic=topic.strip()[:40], note=note.strip(),
                            source=source.strip()[:100], sort_order=sort_order)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def save_answer(db: Session, row: InterviewQuestion, answer: str) -> InterviewQuestion:
    """답을 저장한다. 비우면 '미작성', 처음 쓰면 '작성 중'(완료는 사용자가 직접 누른다)."""
    row.answer = (answer or "")[:MAX_ANSWER]
    if not row.answer.strip():
        row.status = "todo"
    elif row.status == "todo":
        row.status = "draft"
    row.updated_at = datetime.now(UTC)
    db.commit()
    return row


def set_status(db: Session, row: InterviewQuestion, state: str) -> InterviewQuestion:
    if state not in STATES:
        raise ValueError("알 수 없는 상태입니다.")
    if state == "done" and not row.answer.strip():
        raise ValueError("답을 쓴 뒤에 완료로 표시할 수 있어요.")
    row.status = state
    row.updated_at = datetime.now(UTC)
    db.commit()
    return row


def update_question(db: Session, row: InterviewQuestion, question: str, topic: str, note: str,
                    category: str) -> InterviewQuestion:
    question = question.strip()[:MAX_QUESTION]
    if not question:
        raise ValueError("질문을 입력해 주세요.")
    row.question, row.topic, row.note = question, topic.strip()[:40], note.strip()
    if category in CATEGORIES:
        row.category = category
    row.updated_at = datetime.now(UTC)
    db.commit()
    return row


def to_markdown(db: Session) -> str:
    out = ["# 면접 질문 답변 노트", ""]
    for cat, label in CATEGORIES.items():
        rows = list_questions(db, category=cat)
        if not rows:
            continue
        out += [f"## {label} 질문", ""]
        for i, r in enumerate(rows, 1):
            topic = f" `{r.topic}`" if r.topic else ""
            out += [f"### Q{i}. {r.question}{topic} ({STATES[r.status]})", ""]
            if r.note.strip():
                out += [f"> 메모: {r.note.strip()}", ""]
            out += [r.answer.strip() or "_(아직 답을 쓰지 않았어요)_", ""]
    return "\n".join(out).rstrip() + "\n"
