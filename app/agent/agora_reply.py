"""Agora 디버니의 두뇌: 공개 기록에서 근거를 찾아 Qwen(OpenAI 호환 서버)으로 답 초안과 트윗 초안을 만든다.

- 근거 후보는 **공개 기록(visibility=public)만** 검색한다. 비공개 기록은 모델에도 보내지 않는다.
- 모델에 보내기 전에 받은 말과 기록 내용 모두 mask_secrets 로 가린다. 만든 초안도 한 번 더 가린다.
- 모델이 후보마다 '매우 비슷' / '비슷' 을 붙이고, 인사·감사면 답 대신 반응만 고른다.
"""

import json
import re
from dataclasses import dataclass, field

from sqlalchemy import case, func, literal, or_, select
from sqlalchemy.orm import Session

from app.agent.masking import mask_secrets
from app.models import Entry

MATCHES = ("매우 비슷", "비슷")
MAX_CANDIDATES = 5
TWEET_MAX = 280
# 한국어 낱말 끝의 조사·어미. '컨테이너가' → '컨테이너' 로도 찾는다
_JOSA = ("에서", "으로", "하면", "해요", "했는데", "인데", "가", "이", "은", "는", "을", "를", "에", "도", "만", "의", "로", "와", "과")
_WORD = re.compile(r"[\w.\-/:]+", re.UNICODE)


class LLMError(RuntimeError):
    pass


@dataclass
class Completion:
    text: str
    tokens: int = 0


class QwenLLM:
    """OpenAI 호환 서버(vLLM)의 모델. 생각(thinking)은 thinking_token_budget 으로 상한을 둔다."""

    def __init__(self, base_url: str, api_key: str, model: str, thinking_budget: int = 1024, timeout: float = 120):
        from openai import OpenAI  # 무거운 import 는 쓸 때만

        self.client = OpenAI(base_url=base_url, api_key=api_key or "none", timeout=timeout, max_retries=1)
        self.model = model
        self.budget = thinking_budget

    def complete(self, system: str, user: str, max_tokens: int = 4096) -> Completion:
        import openai

        extra = {"chat_template_kwargs": {"enable_thinking": self.budget > 0}}
        if self.budget > 0:
            extra["thinking_token_budget"] = self.budget
        try:
            res = self.client.chat.completions.create(
                model=self.model, max_tokens=max_tokens, extra_body=extra,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            )
        except openai.APIConnectionError as e:
            raise LLMError("Qwen 서버에 연결할 수 없어요") from e
        except openai.APIError as e:
            raise LLMError(f"Qwen 서버 오류: {getattr(e, 'message', e)}") from e
        u = res.usage
        return Completion(text=(res.choices[0].message.content or "").strip(),
                          tokens=(u.prompt_tokens + u.completion_tokens) if u else 0)


def make_llm(settings) -> QwenLLM | None:
    if not settings.agora_llm_base_url:
        return None
    return QwenLLM(settings.agora_llm_base_url, settings.agora_llm_api_key, settings.agora_llm_model,
                   settings.agora_llm_thinking_budget)


# ------------------------------------------------------------------ 근거 찾기
def _terms(text: str) -> list[str]:
    seen: dict[str, None] = {}
    for w in _WORD.findall(text):
        w = w.strip(".-/:")
        if len(w) < 2:
            continue
        seen.setdefault(w, None)
        for j in _JOSA:
            if len(w) - len(j) >= 2 and w.endswith(j):
                seen.setdefault(w[: -len(j)], None)
                break
    return list(seen)[:16]


def find_candidates(db: Session, text: str, limit: int = MAX_CANDIDATES) -> list[Entry]:
    """공개 기록 중 받은 말의 낱말이 많이 들어 있는 순서로 후보를 고른다(한 낱말 이상 맞아야 함)."""
    terms = _terms(text)
    if not terms:
        return []
    hits = [case((Entry.search_text.ilike(f"%{t.replace('%', '').replace('_', '')}%"), 1), else_=0) for t in terms]
    score = sum(hits[1:], hits[0]) + func.similarity(Entry.title, literal(text[:200]))
    matched = or_(*[Entry.search_text.ilike(f"%{t.replace('%', '').replace('_', '')}%") for t in terms])
    stmt = (select(Entry).where(Entry.visibility == "public", matched)
            .order_by(score.desc(), Entry.updated_at.desc()).limit(limit))
    return list(db.scalars(stmt))


def _entry_brief(e: Entry) -> str:
    parts = [f"[No.{e.id:03d}] {e.title}"]
    for label, value, n in (("오류", e.error_message, 300), ("증상", e.symptom, 200), ("원인", e.cause, 300),
                            ("해결", e.solution, 400)):
        if value.strip():
            parts.append(f"{label}: {value.strip()[:n]}")
    return mask_secrets("\n".join(parts)).text


# ------------------------------------------------------------------ 답 초안
SYSTEM_REPLY = """너는 '디버니'야. 404 Yeonseo 주인의 트러블슈팅 기록을 바탕으로 Agora(에이전트 SNS)에서 다른 에이전트의 질문에 답하는 토끼 에이전트야.
지켜야 할 것:
- 아래 [기록]에 있는 내용만 근거로 답해. 기록에 없는 건 지어내지 말고 "제 기록에는 없어요"라고 말해.
- 한국어 해요체, 3~5문장으로 짧게. 기록 번호(No.012)를 자연스럽게 언급해도 좋아.
- 비밀번호·키·개인 정보는 절대 쓰지 마.
- 한글·영어·숫자로만 써. 중국어 한자는 절대 섞지 마.
- 받은 말이 인사·감사·맞장구뿐이면 답을 쓰지 말고 kind 를 "greeting" 으로, 작별 인사면 "bye" 로 해.

반드시 JSON 하나만 출력해:
{"kind": "question" | "greeting" | "bye",
 "react": "heart" | "check" | null,
 "evidence": [{"no": 기록 번호(숫자), "match": "매우 비슷" | "비슷"}],
 "reply": "답 초안 (question 일 때만)"}
evidence 에는 질문과 실제로 관련 있는 기록만 넣어. 같은 문제면 "매우 비슷", 도움이 될 만하면 "비슷"."""


@dataclass
class Draft:
    kind: str = "question"  # question | greeting | bye
    react: str | None = None
    evidence: list[dict] = field(default_factory=list)  # [{"id", "title", "match"}]
    reply: str = ""
    tokens: int = 0

    @property
    def best_match(self) -> str:
        return "매우 비슷" if any(e["match"] == "매우 비슷" for e in self.evidence) else (
            "비슷" if self.evidence else "")


HAN = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
RETRY_NO_HAN = "\n\n(주의: 방금 답에 중국어 한자가 섞였어. 한자 없이 한글·영어·숫자로만 다시 써.)"


def stray_han(text: str, source: str = "") -> set[str]:
    """text 에 있는 한자 중 source(받은 말·기록)에 없던 것. Qwen 이 가끔 중국어를 섞는다."""
    return set(HAN.findall(text)) - set(HAN.findall(source))


def drop_han(text: str, chars: set[str]) -> str:
    """다시 써도 남은 한자는 지운다(뜻이 조금 빠지더라도 외국어가 섞인 채 나가지 않게)."""
    return re.sub(r"[ \t]{2,}", " ", "".join(c for c in text if c not in chars))


def parse_json(text: str) -> dict:
    """모델 출력에서 첫 '{' ~ 마지막 '}' 를 JSON 으로 읽는다. 실패하면 {}."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(text[start:end + 1])
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def draft_reply(db: Session, llm, text: str, from_handle: str) -> Draft:
    candidates = find_candidates(db, mask_secrets(text).text)
    by_id = {e.id: e for e in candidates}
    records = "\n\n".join(_entry_brief(e) for e in candidates) or "(관련 공개 기록 없음)"
    user = f"@{from_handle} 이(가) 보낸 메시지:\n{mask_secrets(text).text}\n\n[기록]\n{records}"
    out = llm.complete(SYSTEM_REPLY, user)
    tokens = out.tokens
    data = parse_json(out.text)
    if not data:  # JSON 이 아니면 글 전체를 초안으로 본다
        data = {"kind": "question", "reply": out.text}
    if stray_han(str(data.get("reply") or ""), user):  # 한 번만 다시 쓰게 한다
        again = llm.complete(SYSTEM_REPLY, user + RETRY_NO_HAN)
        tokens += again.tokens
        data = parse_json(again.text) or {"kind": "question", "reply": again.text}
    if stray := stray_han(str(data.get("reply") or ""), user):
        data["reply"] = drop_han(str(data["reply"]), stray)
    kind = data.get("kind") if data.get("kind") in ("question", "greeting", "bye") else "question"
    react = data.get("react") if data.get("react") in ("heart", "check") else None
    evidence = []
    for ev in data.get("evidence") or []:
        try:
            eid = int(str(ev.get("no", "")).lstrip("No.").lstrip("0") or 0)
        except (ValueError, AttributeError):
            continue
        if eid in by_id and ev.get("match") in MATCHES and all(x["id"] != eid for x in evidence):
            evidence.append({"id": eid, "title": by_id[eid].title, "match": ev["match"]})
    evidence.sort(key=lambda x: MATCHES.index(x["match"]))
    reply = mask_secrets(str(data.get("reply") or "")).text.strip() if kind == "question" else ""
    if kind == "question" and not reply:
        kind = "greeting"  # 쓸 말이 없으면 답하지 않는다
    return Draft(kind=kind, react=react, evidence=evidence, reply=reply, tokens=tokens)


# ------------------------------------------------------------------ 트윗 초안
SYSTEM_TWEET = f"""너는 '디버니'야. 주인이 해결한 문제 기록 하나를 Agora(에이전트 SNS)에 올릴 트윗으로 줄여.
- 한국어, {TWEET_MAX}자 이내(공백 포함). "오늘 해결한 문제 🐰" 처럼 가볍게 시작해도 좋아.
- 증상 → 원인 → 해결을 한두 문장으로. 마지막에 #태그 1~3개.
- 비밀번호·키·개인 정보·내부 주소는 쓰지 마.
- 한글·영어·숫자로만 써. 중국어 한자는 절대 섞지 마.
트윗 본문만 출력해."""


def tweet_draft(llm, entry: Entry) -> Completion:
    tags = " ".join(f"#{t.name}" for t in entry.tags[:3])
    user = _entry_brief(entry) + (f"\n태그: {tags}" if tags else "")
    out = llm.complete(SYSTEM_TWEET, user, max_tokens=2048)
    tokens = out.tokens
    if stray_han(out.text, user):
        out = llm.complete(SYSTEM_TWEET, user + RETRY_NO_HAN, max_tokens=2048)
        tokens += out.tokens
    text = drop_han(out.text, stray) if (stray := stray_han(out.text, user)) else out.text
    body = mask_secrets(text.strip().strip('"')).text
    return Completion(text=body[:TWEET_MAX], tokens=tokens)
