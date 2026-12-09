"""디버니 대화 한 턴: Claude 호출 → 도구 실행 → 반복. 화면에 보낼 이벤트를 하나씩 내보낸다.

- 대화 기록은 Messages API 형식 그대로 DB에 덧붙이기만 한다(thinking 블록 포함, 수정 금지).
- 매 호출 전에 하루 예산을 확인하고, 호출 뒤 사용량·예상 비용을 기록한다.
- 도구 호출이 너무 많아지면 마지막 호출은 tool_choice none 으로 답만 받는다.
"""

from collections.abc import Iterator
from datetime import UTC, datetime

import anthropic
from sqlalchemy.orm import Session

from app.agent.images import expand_content, placeholder
from app.agent.masking import MaskResult, mask_secrets
from app.agent.models import AgentConversation, AgentImage, AgentMessage
from app.agent.prompts import INTERVIEW_PROMPT, SYSTEM_PROMPT
from app.agent.tools import run_tool, tools_for
from app.agent.usage import TokenUsage, record_usage, spent_today
from app.config import Settings
from app.markdown_render import render_markdown

MAX_JSON_RETRIES = 2


def _api_messages(db: Session, conv: AgentConversation) -> list[dict]:
    return [{"role": m.role, "content": expand_content(db, m.content)} for m in conv.messages]


def _append(db: Session, conv: AgentConversation, role: str, content) -> None:
    db.add(AgentMessage(conversation_id=conv.id, role=role, content=content))
    conv.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(conv)


DOC_PREFIX = "<document name="


def document_block(name: str, body: str) -> str:
    safe = name.replace('"', "'").replace("\n", " ")[:200]
    return f'{DOC_PREFIX}"{safe}">\n{body}\n</document>'


def document_name(text: str) -> str | None:
    """document_block 으로 만든 글이면 파일 이름, 아니면 None."""
    if not text.startswith(DOC_PREFIX):
        return None
    head = text.split("\n", 1)[0]
    return head[len(DOC_PREFIX) + 1:].rstrip('">')


def interview_scope_note(scope: dict) -> str:
    """모의 면접 첫 메시지에 붙이는 범위 안내(화면에는 보이지 않음)."""
    if scope.get("entry_id"):
        return f"(면접 연습 범위: 대표 사례 {int(scope['entry_id'])}번 하나로 질문 3개)"
    if scope.get("project"):
        return f"(면접 연습 범위: 프로젝트 '{scope['project']}'의 대표 사례)"
    return "(면접 연습 범위: 전체 대표 사례)"


def _budget_error(db: Session, settings: Settings) -> dict | None:
    spent = spent_today(db)
    if spent >= settings.agent_daily_budget_usd:
        return {
            "type": "error",
            "message": f"오늘 예산(${settings.agent_daily_budget_usd:.2f})을 다 썼어요(예상 ${spent:.4f}). "
            "내일 다시 쓰거나 .env의 AGENT_DAILY_BUDGET_USD를 늘려 주세요.",
        }
    return None


def _api_error_message(exc: Exception) -> str:
    if isinstance(exc, anthropic.AuthenticationError):
        return "Claude API 키가 올바르지 않아요. .env의 ANTHROPIC_API_KEY를 확인해 주세요."
    if isinstance(exc, anthropic.PermissionDeniedError):
        return "이 API 키로는 이 모델을 쓸 수 없어요. Claude Console에서 권한과 결제 설정을 확인해 주세요."
    if isinstance(exc, anthropic.RateLimitError):
        return "요청이 너무 많아서 잠시 막혔어요. 조금 뒤에 다시 시도해 주세요."
    if isinstance(exc, anthropic.APIConnectionError):
        return "Claude API에 연결하지 못했어요. 인터넷 연결을 확인해 주세요."
    if isinstance(exc, anthropic.APIStatusError):
        return f"Claude API 오류가 났어요({exc.status_code}). 잠시 뒤 다시 시도해 주세요."
    return "알 수 없는 오류가 났어요."


def run_turn(
    db: Session,
    client,
    settings: Settings,
    conv: AgentConversation,
    user_text: str,
    page_entry_id: int | None = None,
    images: list[AgentImage] | None = None,
    documents: list[tuple[str, str]] | None = None,
) -> Iterator[dict]:
    if (err := _budget_error(db, settings)) is not None:
        yield err
        return

    masked = mask_secrets(user_text.strip())
    # 첨부 문서(.md 등)도 보내기 전에 비밀값을 가린다
    doc_blocks, doc_found = [], dict(masked.found)
    for name, body in documents or []:
        m = mask_secrets(body)
        for k, v in m.found.items():
            doc_found[k] = doc_found.get(k, 0) + v
        doc_blocks.append({"type": "text", "text": document_block(name, m.text)})
    if sum(doc_found.values()):
        yield {"type": "masked", "summary": MaskResult(text="", found=doc_found).summary()}
    text = masked.text or ("(문서만 보냈어요)" if documents else "(캡처만 보냈어요)")
    if images:
        text += f"\n\n(캡처 {len(images)}장을 함께 보냈습니다)"
    if conv.mode == "interview" and not conv.messages:
        text += "\n\n" + interview_scope_note(conv.scope or {})
    elif page_entry_id and conv.mode != "interview":
        text += f"\n\n(사용자가 지금 보고 있는 기록: {page_entry_id}번)"
    if not conv.title:
        if masked.text.strip():
            conv.title = masked.text.strip().splitlines()[0][:60]
        else:
            conv.title = f"📄 {documents[0][0]}"[:60] if documents else "캡처로 시작한 대화"
    # 이미지·문서를 질문보다 앞에 둔다(긴 자료는 앞, 질문은 뒤). 이미지는 DB에 자리표시만 저장된다.
    _append(db, conv, "user",
            [placeholder(img) for img in images or []] + doc_blocks + [{"type": "text", "text": text}])

    turn_texts: list[str] = []
    for round_no in range(settings.agent_max_tool_rounds + 1):
        if (err := _budget_error(db, settings)) is not None:
            yield err
            return
        params = dict(
            model=settings.agent_model,
            max_tokens=settings.agent_max_tokens,
            system=INTERVIEW_PROMPT if conv.mode == "interview" else SYSTEM_PROMPT,
            tools=tools_for(settings, conv.mode),
            messages=_api_messages(db, conv),
            cache_control={"type": "ephemeral"},  # 시스템·도구·지난 대화를 캐시해 반복 비용을 줄인다
            output_config={"effort": settings.agent_effort},
        )
        if round_no == settings.agent_max_tool_rounds:
            params["tool_choice"] = {"type": "none"}  # 마지막 차례는 도구 없이 답만

        final = None
        for attempt in range(MAX_JSON_RETRIES + 1):
            texts: list[str] = []
            try:
                with client.messages.stream(**params) as stream:
                    for event in stream:
                        if event.type == "text":
                            texts.append(event.text)
                            yield {"type": "text", "text": event.text}
                    final = stream.get_final_message()
                break
            except ValueError:
                # 도구 입력 JSON을 끝까지 읽지 못함(드묾) → 같은 차례를 다시 요청
                if attempt == MAX_JSON_RETRIES:
                    yield {"type": "error", "message": "응답을 읽지 못했어요. 다시 시도해 주세요."}
                    return
                yield {"type": "retry"}
            except anthropic.APIError as exc:
                yield {"type": "error", "message": _api_error_message(exc)}
                return
        turn_texts.extend(texts)

        cost = record_usage(db, conv.id, settings.agent_model, TokenUsage.from_api(final.usage), "chat")
        yield {"type": "usage", "cost_usd": float(cost)}
        _append(db, conv, "assistant", [block.to_dict() for block in final.content])

        if final.stop_reason == "refusal":
            yield {"type": "error", "message": "이 요청에는 답할 수 없어요. 표현을 바꿔 다시 물어봐 주세요."}
            return

        tool_uses = [b for b in final.content if b.type == "tool_use"]
        if final.stop_reason == "max_tokens" and tool_uses:
            # 잘린 도구 입력은 실행하지 않는다. 대화가 깨지지 않도록 오류 결과를 붙여 둔다.
            _append(db, conv, "user", [
                {"type": "tool_result", "tool_use_id": b.id, "is_error": True, "content": "응답이 잘려 실행하지 않았습니다."}
                for b in tool_uses
            ])
            yield {"type": "error", "message": "답이 너무 길어 중간에 잘렸어요. 다시 시도해 주세요."}
            return
        if not tool_uses:
            yield {"type": "done", "html": str(render_markdown("".join(turn_texts)))}
            return

        results = []
        for block in tool_uses:
            outcome = run_tool(db, block.name, block.input, conv.id, conv.mode)
            if outcome.ui:
                yield {"type": outcome.ui.get("kind", "tool"), **{k: v for k, v in outcome.ui.items() if k != "kind"}}
            result = {"type": "tool_result", "tool_use_id": block.id, "content": outcome.content}
            if outcome.is_error:
                result["is_error"] = True
            results.append(result)
        # 한 번의 응답에 나온 도구 결과는 한 메시지에 모아서 돌려준다
        _append(db, conv, "user", results)
