"""목록 카드용 짧은 요약: 원인 한 줄 + 해결 한 줄(없으면 증상).

기록 본문에는 '- 이슈: ISS-…', '- 재현: …' 같은 메타 줄, 표, 코드 표시(`)가 섞여 있어
그대로 자르면 읽기 어렵다. 여기서는 그런 것을 걷어 내고 첫 문장만 꺼낸다. 전체 내용은 상세 화면에서 본다.
"""

import re

from app.models import Entry

# '- 이슈: …', '- TC: …', '- 도메인: …', '- 재현: …', '출처: …' 처럼 '이름: 값' 형태의 메타 줄
_META = re.compile(r"^(이슈|TC|도메인|심각도|재현|출처|환경|버전|관련|참고)\s*[:：]")
_LIST_MARK = re.compile(r"^(?:[-*+]\s+|\d+[.)]\s+)")
_SENTENCE_END = re.compile(r"(?<=[다요음함됨임])\.(?=\s|$)|(?<=[.!?])\s")
WIDTH = 70


def _clean_line(line: str) -> str:
    line = line.strip()
    line = _LIST_MARK.sub("", line)
    line = line.replace("`", "")  # 코드 표시
    line = re.sub(r"\*\*(.+?)\*\*", lambda m: m.group(1), line)  # **굵게**
    line = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)  # [글](주소) → 글
    return " ".join(line.split())


def first_sentence(text: str, width: int = WIDTH) -> str:
    """메타 줄·표·제목·코드 블록을 건너뛰고 첫 문장을 돌려준다."""
    in_code = False
    for raw in (text or "").splitlines():
        s = raw.strip()
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not s or s.startswith(("|", "#", ">")):
            continue
        line = _clean_line(s)
        if not line or _META.match(line):
            continue
        m = _SENTENCE_END.search(line)
        if m:
            line = line[: m.start() + (1 if line[m.start()] == "." else 0)].strip()
        line = line.rstrip(" .:")
        if len(line) > width:
            line = line[: width - 1].rstrip() + "…"
        return line
    return ""


def card_summary(e: Entry) -> list[tuple[str, str]]:
    """카드에 보일 (이름, 한 줄) 목록. 원인·해결이 있으면 그 둘, 없으면 증상으로 채운다."""
    out: list[tuple[str, str]] = []
    cause = first_sentence(e.cause)
    if cause:
        out.append(("원인", cause))
    else:
        symptom = first_sentence(e.symptom) or first_sentence(e.error_message)
        if symptom:
            out.append(("증상", symptom))
    solution = first_sentence(e.solution)
    if solution:
        out.append(("해결", solution))
    elif e.status == "unresolved":
        out.append(("해결", "아직 못 찾음"))
    return out
