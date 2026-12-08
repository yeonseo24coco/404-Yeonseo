"""모의 면접(4-B) 도구: 대표 사례 목록, 사례 하나(STAR + 원본 기록), 피드백 저장.

면접관 모드에서는 이 세 도구만 쓴다. 피드백은 원본 기록과 비교한 결과만 저장하고,
답변 원문은 대화 기록(agent_message)에만 남긴다.
"""

from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Entry, InterviewPractice
from app.services import interview as iv

RUBRIC = {
    "evidence": "원인·근거",
    "specificity": "구체성",
    "role": "본인 역할",
    "result": "결과",
}
QUESTIONS_PER_SESSION = 3


def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "name": name,
        "description": description,
        "eager_input_streaming": True,
        "input_schema": {"type": "object", "properties": properties, "required": required,
                         "additionalProperties": False},
    }


INTERVIEW_TOOLS: list[dict] = [
    _tool(
        "list_interview_cases",
        "⭐ 대표 사례 목록(번호, 프로젝트, 제목, STAR 완성 상태, 연습 횟수, 마지막 연습일)을 본다. 면접을 시작할 때 한 번 부른다.",
        {"project": {"type": "string", "description": "이 프로젝트의 사례만(정확히 같은 이름). 범위가 없으면 비운다"}},
        [],
    ),
    _tool(
        "get_interview_case",
        "대표 사례 하나의 STAR 카드와 원본 기록 전체를 읽는다. 질문을 만들기 전, 그리고 답변을 평가하기 전에 이 내용을 근거로 쓴다.",
        {"entry_id": {"type": "integer"}},
        ["entry_id"],
    ),
    _tool(
        "save_practice",
        "사용자 답변 하나에 대한 피드백을 저장하고 화면에 피드백 카드로 보여 준다. 사용자가 질문에 답할 때마다 한 번씩 부른다. "
        "ratings는 원본 기록과 비교한 판정: good(기록 내용이 답에 잘 드러남) 또는 improve(빠졌거나 모호함).",
        {
            "entry_id": {"type": "integer", "description": "질문의 근거가 된 사례 번호"},
            "question_no": {"type": "integer", "minimum": 1, "maximum": QUESTIONS_PER_SESSION},
            "question": {"type": "string", "description": "사용자가 답한 질문"},
            "ratings": {
                "type": "object",
                "properties": {k: {"type": "string", "enum": ["good", "improve"]} for k in RUBRIC},
                "required": list(RUBRIC),
                "additionalProperties": False,
            },
            "strengths": {"type": "array", "items": {"type": "string"}, "description": "잘한 점 1~2개(짧게)"},
            "improvements": {"type": "array", "items": {"type": "string"},
                             "description": "보완할 점 1~3개. '저는 ~을 맡았고'처럼 바로 말해 볼 수 있는 문장으로"},
        },
        ["entry_id", "question_no", "question", "ratings"],
    ),
]
INTERVIEW_TOOL_NAMES = {t["name"] for t in INTERVIEW_TOOLS}


class _ListIn(BaseModel):
    project: str | None = None


class _CaseIn(BaseModel):
    entry_id: int


class _PracticeIn(BaseModel):
    entry_id: int
    question_no: int = Field(ge=1, le=QUESTIONS_PER_SESSION)
    question: str = Field(min_length=1, max_length=500)
    ratings: dict[Literal["evidence", "specificity", "role", "result"], Literal["good", "improve"]]
    strengths: list[str] = Field(default_factory=list, max_length=3)
    improvements: list[str] = Field(default_factory=list, max_length=4)


def _starred(db: Session, entry_id: int) -> Entry | None:
    e = db.get(Entry, entry_id)
    return e if e is not None and e.starred else None


def list_cases(db: Session, args: dict) -> tuple[str, dict]:
    p = _ListIn(**args)
    q = select(Entry).where(Entry.starred).order_by(Entry.project, Entry.id)
    if p.project and p.project.strip():
        q = q.where(Entry.project == p.project.strip())
    cases = [iv.card_view(db, e) for e in db.scalars(q)]
    label = f"대표 사례 {len(cases)}건 불러옴" + (f" · {p.project}" if p.project else "")
    if not cases:
        return ("⭐ 대표 사례가 없습니다. 사용자에게 면접 노트나 기록 상세 화면에서 ⭐를 먼저 눌러 달라고 안내하세요.",
                {"kind": "tool", "label": label})
    lines = []
    for c in cases:
        e = c.entry
        last = c.last_practiced_at.strftime("%Y-%m-%d") if c.last_practiced_at else "연습 전"
        lines.append(f"- [{e.id}] {e.title} (프로젝트: {e.project or '-'}, STAR: {c.state}, "
                     f"연습 {c.practice_count}회, 마지막 {last})")
    return "\n".join(lines), {"kind": "tool", "label": label}


def get_case(db: Session, args: dict) -> tuple[str, dict, bool]:
    p = _CaseIn(**args)
    e = _starred(db, p.entry_id)
    if e is None:
        return f"{p.entry_id}번은 ⭐ 대표 사례가 아닙니다. list_interview_cases의 번호만 쓰세요.", {}, True
    v = iv.card_view(db, e)
    lines = [f"[{e.id}] {e.title} (프로젝트: {e.project or '-'})", "## STAR 카드"]
    for k in iv.STAR_KEYS:
        lines.append(f"- {iv.STAR_LABELS[k]} {iv.STAR_NAMES[k]}: {v.star[k] or '(비어 있음)'}")
    lines.append(f"- 내 역할: {e.my_role.strip() or '(비어 있음)'}")
    lines.append(f"- 결과(수치): {v.impact or '(비어 있음)'}")
    if v.gaps:
        lines.append("## 기록의 빈칸")
        lines += [f"- {g}" for g in v.gaps]
    lines.append("## 원본 기록")
    for key, label in (("symptom", "증상"), ("error_message", "오류 메시지"), ("environment", "환경"),
                       ("attempts", "시도한 것"), ("cause", "원인"), ("solution", "해결"),
                       ("prevention", "재발 방지"), ("lessons", "배운 점")):
        value = (getattr(e, key) or "").strip()
        if value:
            lines += [f"### {label}", value]
    return "\n".join(lines), {"kind": "tool", "label": f"사례 읽는 중: No.{e.id:03d}"}, False


def save_practice(db: Session, args: dict, conversation_id: int) -> tuple[str, dict, bool]:
    p = _PracticeIn(**args)
    e = _starred(db, p.entry_id)
    if e is None:
        return f"{p.entry_id}번은 ⭐ 대표 사례가 아닙니다.", {}, True
    missing = [k for k in RUBRIC if k not in p.ratings]
    if missing:
        return f"ratings에 {', '.join(missing)} 판정이 빠졌습니다.", {}, True
    strengths = [s.strip()[:200] for s in p.strengths if s.strip()]
    improvements = [s.strip()[:200] for s in p.improvements if s.strip()]
    row = InterviewPractice(
        entry_id=e.id, conversation_id=conversation_id, question_no=p.question_no, question=p.question.strip(),
        ratings=dict(p.ratings), strengths=strengths, improvements=improvements,
    )
    db.add(row)
    db.commit()
    iv.record_practice(db, e)  # 면접 노트의 연습 횟수·마지막 연습일도 함께
    return (
        f"피드백 카드를 보여 주고 저장했습니다(질문 {p.question_no}/{QUESTIONS_PER_SESSION}).",
        {"kind": "practice", "practice": practice_view(row, e)},
        False,
    )


def practice_view(row: InterviewPractice, e: Entry | None = None) -> dict:
    return {
        "id": row.id, "entry_id": row.entry_id, "entry_title": e.title if e else "",
        "question_no": row.question_no, "total": QUESTIONS_PER_SESSION, "question": row.question,
        "ratings": [{"key": k, "label": label, "value": row.ratings.get(k, "improve")} for k, label in RUBRIC.items()],
        "strengths": list(row.strengths or []), "improvements": list(row.improvements or []),
    }


def recent_practices(db: Session, limit: int = 8) -> list[tuple[InterviewPractice, Entry]]:
    rows = db.execute(
        select(InterviewPractice, Entry).join(Entry, Entry.id == InterviewPractice.entry_id)
        .order_by(InterviewPractice.created_at.desc(), InterviewPractice.id.desc()).limit(limit)
    )
    return [(r, e) for r, e in rows]
