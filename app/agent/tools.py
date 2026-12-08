"""디버니가 쓰는 도구. 서버가 실행하고, 결과는 짧은 텍스트로 돌려준다.

- 읽기 도구: search_entries, get_entry, find_related, list_tags_projects
- 바깥 지식: search_stackoverflow, get_stackoverflow_answers (Stack Exchange API, 내 기록에 없을 때만)
- 쓰기 대신 초안: draft_entry 는 DB에 기록을 만들지 않고 '대기 중인 초안'만 만든다.
  실제 저장은 사용자가 패널의 [저장] 버튼을 눌렀을 때 서버가 한다(확인 게이트).
"""

import html
import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.agent.images import conversation_images
from app.agent.masking import mask_secrets
from app.agent import interview_tools as ivt
from app.agent import stackoverflow as so
from app.agent.models import AgentDraft
from app.models import FIELD_LABELS
from app.schemas import EntryIn
from app.services import entries as svc
from app.services.related import related_entries
from app.services.search import SearchParams, search_entries

STATUS_LABELS = {"resolved": "해결", "unresolved": "미해결"}
FIELD_TITLES = dict(FIELD_LABELS)


def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "name": name,
        "description": description,
        "eager_input_streaming": True,  # 스트리밍 중 입력도 바로 흘려받는다(서버가 아래에서 직접 검증)
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
    }


TOOLS: list[dict] = [
    _tool(
        "search_entries",
        "사용자의 트러블슈팅 기록을 키워드로 검색한다. 공백으로 나눈 모든 단어가 제목·프로젝트·본문·태그 어딘가에 "
        "있어야 일치한다. 긴 스택트레이스 대신 예외 이름이나 핵심 문구 1~3단어를 넣는다. "
        "결과가 없으면 동의어·영어/한국어·더 짧은 단어로 바꿔 2~3번까지 다시 검색한다.",
        {
            "query": {"type": "string", "description": "검색어(예: 'Connection refused', '포트 충돌')"},
            "project": {"type": "string", "description": "프로젝트 이름으로 거르기(정확히 같은 이름). 보통 비운다"},
            "tag": {"type": "string", "description": "태그 이름으로 거르기"},
            "status": {"type": "string", "enum": ["resolved", "unresolved"]},
            "limit": {"type": "integer", "minimum": 1, "maximum": 10},
        },
        ["query"],
    ),
    _tool(
        "get_entry",
        "기록 하나의 전체 내용(증상·오류 메시지·환경·원인·해결·참고 링크)을 읽는다. 답할 때 근거로 기록 번호를 함께 말한다.",
        {"entry_id": {"type": "integer"}},
        ["entry_id"],
    ),
    _tool(
        "find_related",
        "기록 하나와 비슷한 기록(오류 메시지 유사도·겹치는 태그)을 찾는다.",
        {"entry_id": {"type": "integer"}},
        ["entry_id"],
    ),
    _tool(
        "list_tags_projects",
        "이미 쓰고 있는 태그와 프로젝트 이름 목록을 본다. 초안을 만들 때 기존 이름과 맞추는 데 쓴다.",
        {},
        [],
    ),
    _tool(
        "search_stackoverflow",
        "Stack Overflow에서 비슷한 질문을 찾는다(외부 사이트). 내 기록(search_entries)에서 못 찾았을 때만 쓴다. "
        "query는 영어 예외 이름이나 오류 문구 핵심 3~8단어(예: 'Invalid bound statement not found mybatis'). "
        "프로젝트 이름·경로·사용자 이름·비밀값은 넣지 않는다. 결과가 없으면 더 짧게 바꿔 1번만 다시 찾는다.",
        {
            "query": {"type": "string", "description": "영어 검색어"},
            "tag": {"type": "string", "description": "Stack Overflow 태그 하나로 거르기(예: 'spring-boot', 'mybatis'). 보통 비운다"},
        },
        ["query"],
    ),
    _tool(
        "get_stackoverflow_answers",
        "Stack Overflow 질문 하나의 내용과 답변(채택 답변 먼저, 최대 2개)을 읽는다. 답할 때 링크와 작성자를 밝힌다.",
        {"question_id": {"type": "integer"}},
        ["question_id"],
    ),
    _tool(
        "draft_entry",
        "새 트러블슈팅 기록의 '초안'을 만들어 사용자 화면에 카드로 보여 준다. 이 도구는 저장하지 않는다. "
        "사용자가 카드의 [저장] 버튼을 눌러야 저장된다. 호출한 뒤에는 '초안을 만들었으니 확인 후 저장해 달라'고만 말하고, "
        "저장했다고 말하지 않는다. title만 필수. 비밀번호·토큰·개인 경로는 넣지 않는다. "
        "tags는 소문자 짧은 단어(기존 태그 우선), project는 오류가 난 프로젝트 이름.",
        {
            "title": {"type": "string", "description": "한 줄 제목(무엇이 어떻게 안 되는지)"},
            "project": {"type": "string"},
            "symptom": {"type": "string"},
            "error_message": {"type": "string", "description": "실제 오류 메시지 원문(없으면 비움, 지어내지 않음)"},
            "environment": {"type": "string"},
            "cause": {"type": "string"},
            "solution": {"type": "string", "description": "해결 방법. Markdown 가능"},
            "attempts": {"type": "string", "description": "세운 가설과 확인한 순서, 실패한 시도 포함(예: '처음엔 포트 문제인 줄 알고 netstat 확인 → 아님')"},
            "prevention": {"type": "string", "description": "다시 안 생기게 바꾼 것(규칙, 테스트, 설정, 모니터링)"},
            "lessons": {"type": "string", "description": "배운 점"},
            "my_role": {"type": "string", "description": "팀 작업일 때 사용자가 맡은 부분. 사용자가 말하지 않았으면 비움"},
            "tags": {"type": "array", "items": {"type": "string"}},
            "links": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"url": {"type": "string"}, "title": {"type": "string"}},
                    "required": ["url"],
                    "additionalProperties": False,
                },
            },
            "status": {"type": "string", "enum": ["resolved", "unresolved"]},
            "attach_screenshots": {
                "type": "boolean",
                "description": "대화에 올린 캡처를 기록에 첨부할지. 캡처에 비밀번호·키·토큰·DB 접속 정보·개인정보가 "
                "보이면 false(사용자에게 그 이유를 말한다). 캡처가 없으면 무시된다. 기본 true",
            },
        },
        ["title"],
    ),
]
TOOL_NAMES = {t["name"] for t in TOOLS}
STACKOVERFLOW_TOOLS = {"search_stackoverflow", "get_stackoverflow_answers"}


def tools_for(settings, mode: str = "chat") -> list[dict]:
    """대화 모드에 맞는 도구. 면접관 모드는 면접 도구만, 해결 도우미는 설정에 따라 Stack Overflow 포함."""
    if mode == "interview":
        return ivt.INTERVIEW_TOOLS
    if settings.agent_stackoverflow:
        return TOOLS
    return [t for t in TOOLS if t["name"] not in STACKOVERFLOW_TOOLS]


# ---------- 입력 검증 ----------


class _SearchIn(BaseModel):
    query: str = ""
    project: str | None = None
    tag: str | None = None
    status: Literal["resolved", "unresolved"] | None = None
    limit: int = Field(default=5, ge=1, le=10)


class _IdIn(BaseModel):
    entry_id: int


@dataclass
class ToolOutcome:
    content: str
    is_error: bool = False
    ui: dict = field(default_factory=dict)  # 패널에 보여 줄 정보(도구 진행 줄, 초안 카드 등)


def _plain(snippet_html: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", snippet_html))


def _entry_text(e) -> str:
    lines = [
        f"[{e.id}] {e.title}",
        f"상태: {STATUS_LABELS[e.status]} · 프로젝트: {e.project or '-'} · 태그: {', '.join(e.tag_names) or '-'}",
    ]
    for key, title in FIELD_TITLES.items():
        value = (getattr(e, key) or "").strip()
        if value:
            lines += [f"## {title}", value]
    if e.links:
        lines.append("## 참고 링크")
        lines += [f"- {l.title or l.url}: {l.url}" for l in e.links]
    return "\n".join(lines)


def _search(db: Session, args: dict) -> ToolOutcome:
    p = _SearchIn(**args)
    result = search_entries(
        db,
        SearchParams(
            q=p.query,
            project=(p.project or "").strip() or None,
            tags=tuple(svc.normalize_tags([p.tag] if p.tag else [])),
            status=p.status,
            limit=p.limit,
        ),
    )
    label = f"내 기록 검색: “{p.query}” · {result.total}건"
    if not result.hits:
        return ToolOutcome(f"'{p.query}'에 해당하는 기록이 없습니다.", ui={"kind": "tool", "label": label})
    lines = [f"{result.total}건 중 상위 {len(result.hits)}건:"]
    for h in result.hits:
        e = h.entry
        lines.append(f"- [{e.id}] {e.title} ({STATUS_LABELS[e.status]}, 프로젝트: {e.project or '-'})")
        snippet = _plain(h.snippet_html)
        if snippet:
            lines.append(f"  {snippet}")
    return ToolOutcome("\n".join(lines), ui={"kind": "tool", "label": label, "ids": [h.entry.id for h in result.hits]})


def _get(db: Session, args: dict) -> ToolOutcome:
    p = _IdIn(**args)
    e = svc.get_entry(db, p.entry_id)
    if e is None:
        return ToolOutcome(f"{p.entry_id}번 기록이 없습니다.", is_error=True)
    return ToolOutcome(_entry_text(e), ui={"kind": "tool", "label": f"기록 읽는 중: No.{e.id:03d}", "ids": [e.id]})


def _related(db: Session, args: dict) -> ToolOutcome:
    p = _IdIn(**args)
    e = svc.get_entry(db, p.entry_id)
    if e is None:
        return ToolOutcome(f"{p.entry_id}번 기록이 없습니다.", is_error=True)
    rel = related_entries(db, e, limit=5)
    label = f"비슷한 기록 찾기: No.{e.id:03d} · {len(rel)}건"
    if not rel:
        return ToolOutcome("비슷한 기록이 없습니다.", ui={"kind": "tool", "label": label})
    text = "\n".join(
        f"- [{r.entry.id}] {r.entry.title} ({STATUS_LABELS[r.entry.status]}, {r.reason})" for r in rel
    )
    return ToolOutcome(text, ui={"kind": "tool", "label": label, "ids": [r.entry.id for r in rel]})


def _tags_projects(db: Session, args: dict) -> ToolOutcome:
    tags = ", ".join(f"{n}({c})" for n, c in svc.list_tags(db)) or "-"
    projects = ", ".join(f"{n}({c})" for n, c in svc.list_projects(db)) or "-"
    return ToolOutcome(f"태그: {tags}\n프로젝트: {projects}", ui={"kind": "tool", "label": "태그·프로젝트 목록 확인"})


def _mask_strings(value):
    """캡처에서 옮겨 적은 글에도 비밀값이 섞일 수 있어서, 초안 글 전체를 한 번 더 가린다."""
    if isinstance(value, str):
        return mask_secrets(value).text
    if isinstance(value, list):
        return [_mask_strings(v) for v in value]
    if isinstance(value, dict):
        return {k: _mask_strings(v) for k, v in value.items()}
    return value


def draft_view(draft: AgentDraft) -> dict:
    """패널 초안 카드에 보낼 내용."""
    return {
        **draft.payload, "id": draft.id, "state": draft.status, "entry_id": draft.entry_id,
        "image_ids": list(draft.image_ids or []), "attach_images": bool(draft.attach_images),
    }


class _SoSearchIn(BaseModel):
    query: str = Field(min_length=2, max_length=200)
    tag: str | None = Field(default=None, max_length=35)


class _SoQuestionIn(BaseModel):
    question_id: int = Field(gt=0)


def _so_search(args: dict) -> ToolOutcome:
    p = _SoSearchIn(**args)
    query = mask_secrets(p.query).text  # 바깥으로 나가는 검색어도 한 번 더 가린다
    try:
        questions, quota = so.search(query, (p.tag or "").strip() or None)
    except so.StackOverflowError as exc:
        return ToolOutcome(str(exc), is_error=True, ui={"kind": "tool", "label": f"Stack Overflow 검색 실패: {exc}"})
    label = f"Stack Overflow 검색: “{query}” · {len(questions)}건"
    if not questions:
        return ToolOutcome(f"Stack Overflow에서 '{query}' 결과가 없습니다.", ui={"kind": "tool", "label": label})
    lines = [f"Stack Overflow 검색 결과 {len(questions)}건(답변 있는 질문만):"]
    for q in questions:
        mark = "채택 답변 있음" if q.accepted else f"답변 {q.answer_count}개"
        lines.append(f"- [SO {q.id}] {q.title} (점수 {q.score}, {mark}, 태그: {', '.join(q.tags[:5])}) {q.link}")
    if quota is not None and quota < 30:
        lines.append(f"(오늘 남은 Stack Overflow 검색 횟수: {quota})")
    return ToolOutcome("\n".join(lines), ui={"kind": "tool", "label": label})


def _so_answers(args: dict) -> ToolOutcome:
    p = _SoQuestionIn(**args)
    try:
        data = so.answers(p.question_id)
    except so.StackOverflowError as exc:
        return ToolOutcome(str(exc), is_error=True)
    lines = [
        f"# {data['title']}", f"링크: {data['link']} (라이선스: {data['license']}, 인용 시 링크·작성자 표기)",
        "## 질문(일부)", data["question"],
    ]
    if not data["answers"]:
        lines.append("(답변이 없습니다)")
    for a in data["answers"]:
        head = "채택된 답변" if a["accepted"] else "답변"
        lines += [f"## {head} · 점수 {a['score']} · 작성자 {a['author']} · {a['link']}", a["text"]]
    return ToolOutcome("\n".join(lines),
                       ui={"kind": "tool", "label": f"Stack Overflow 답변 읽는 중: {data['title'][:50]}"})


def _draft(db: Session, args: dict, conversation_id: int) -> ToolOutcome:
    args = dict(args)
    attach = args.pop("attach_screenshots", True)
    data = EntryIn(**{**_mask_strings(args), "tags": svc.normalize_tags(args.get("tags") or [])})
    payload = data.model_dump(mode="json", exclude={"created_at", "visibility"})
    image_ids = [img.id for img in conversation_images(db, conversation_id)]
    draft = AgentDraft(
        conversation_id=conversation_id, payload=payload,
        image_ids=image_ids, attach_images=bool(image_ids) and attach is not False,
    )
    db.add(draft)
    db.commit()
    note = ""
    if image_ids:
        note = (f" 캡처 {len(image_ids)}장은 저장할 때 함께 첨부됩니다." if draft.attach_images
                else f" 캡처 {len(image_ids)}장은 첨부하지 않도록 해 두었습니다(사용자가 카드에서 바꿀 수 있음).")
    return ToolOutcome(
        f"초안 #{draft.id}을 사용자 화면에 카드로 보여 줬습니다. 아직 저장되지 않았습니다. "
        "사용자가 [저장]을 누르면 저장됩니다." + note,
        ui={"kind": "draft", "draft": draft_view(draft)},
    )


def run_tool(db: Session, name: str, args, conversation_id: int, mode: str = "chat") -> ToolOutcome:
    """모델이 요청한 도구를 실행한다. 입력은 신뢰하지 않고 검증한다."""
    allowed = ivt.INTERVIEW_TOOL_NAMES if mode == "interview" else TOOL_NAMES
    if name not in allowed:
        return ToolOutcome(f"알 수 없는 도구입니다: {name}", is_error=True)
    if not isinstance(args, dict):
        return ToolOutcome("도구 입력이 올바른 JSON 객체가 아닙니다.", is_error=True)
    try:
        if name == "list_interview_cases":
            content, ui = ivt.list_cases(db, args)
            return ToolOutcome(content, ui=ui)
        if name == "get_interview_case":
            content, ui, err = ivt.get_case(db, args)
            return ToolOutcome(content, is_error=err, ui=ui)
        if name == "save_practice":
            content, ui, err = ivt.save_practice(db, args, conversation_id)
            return ToolOutcome(content, is_error=err, ui=ui)
        if name == "search_entries":
            return _search(db, args)
        if name == "get_entry":
            return _get(db, args)
        if name == "find_related":
            return _related(db, args)
        if name == "list_tags_projects":
            return _tags_projects(db, args)
        if name == "search_stackoverflow":
            return _so_search(args)
        if name == "get_stackoverflow_answers":
            return _so_answers(args)
        return _draft(db, args, conversation_id)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(x) for x in first["loc"]) or "입력"
        return ToolOutcome(f"입력값 오류({where}): {first['msg']}", is_error=True)
