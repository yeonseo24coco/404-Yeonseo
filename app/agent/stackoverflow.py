"""Stack Overflow 검색(Stack Exchange API 2.3, 무료). 디버니가 내 기록에 없을 때만 쓴다.

- 키 없이 IP당 하루 300회. .env 에 STACKEXCHANGE_KEY(stackapps.com 에서 무료 발급)를 넣으면 하루 1만 회.
- 같은 요청은 1시간 동안 메모리에 캐시해서 할당량을 아낀다.
- API가 backoff(초)를 주면 그동안 요청하지 않는다(API 규칙).
- 가져온 글은 CC BY-SA 라이선스: 쓸 때 링크와 작성자를 남긴다.
"""

import html
import re
import time
from dataclasses import dataclass

import httpx

from app.config import get_settings

API = "https://api.stackexchange.com/2.3"
CACHE_SECONDS = 3600
MAX_BODY_CHARS = 1800

_cache: dict[tuple, tuple[float, dict]] = {}
_backoff_until = 0.0


class StackOverflowError(RuntimeError):
    pass


def _get(path: str, params: dict) -> dict:
    global _backoff_until
    params = {**params, "site": "stackoverflow"}
    if key := get_settings().stackexchange_key:
        params["key"] = key
    cache_key = (path, tuple(sorted((k, str(v)) for k, v in params.items() if k != "key")))
    hit = _cache.get(cache_key)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    if time.monotonic() < _backoff_until:
        raise StackOverflowError("Stack Overflow가 잠깐 쉬어 달라고 해서 조금 뒤에 다시 찾을 수 있어요.")
    try:
        res = httpx.get(API + path, params=params, timeout=10.0, headers={"User-Agent": "404-yeonseo"})
    except httpx.HTTPError as exc:
        raise StackOverflowError("Stack Overflow에 연결하지 못했어요.") from exc
    data = res.json() if res.headers.get("content-type", "").startswith("application/json") else {}
    if data.get("backoff"):
        _backoff_until = time.monotonic() + int(data["backoff"])
    if res.status_code != 200 or "error_id" in data:
        if data.get("error_name") == "throttle_violation" or res.status_code == 429:
            raise StackOverflowError("오늘 Stack Overflow 검색 횟수를 다 썼어요(키 없이 하루 300회).")
        raise StackOverflowError(f"Stack Overflow 검색 오류({res.status_code}).")
    _cache[cache_key] = (time.monotonic(), data)
    return data


def html_to_text(body: str, limit: int = MAX_BODY_CHARS) -> str:
    """답변 HTML → 짧은 Markdown 비슷한 글(코드 블록 유지)."""
    text = re.sub(r"<pre[^>]*><code[^>]*>(.*?)</code></pre>", lambda m: "\n```\n" + m.group(1).strip() + "\n```\n",
                  body, flags=re.S)
    text = re.sub(r"<code>(.*?)</code>", r"`\1`", text, flags=re.S)
    text = re.sub(r"<a [^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>", r"\2 (\1)", text, flags=re.S)
    text = re.sub(r"<li>", "- ", text)
    text = re.sub(r"<br\s*/?>|</p>|</li>|</h\d>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "\n…(생략)"


@dataclass
class Question:
    id: int
    title: str
    link: str
    score: int
    answer_count: int
    accepted: bool
    tags: list[str]
    author: str


def search(query: str, tagged: str | None = None, limit: int = 5) -> tuple[list[Question], int | None]:
    params = {"q": query, "order": "desc", "sort": "relevance", "pagesize": limit, "answers": 1}
    if tagged:
        params["tagged"] = tagged
    data = _get("/search/advanced", params)
    questions = [
        Question(
            id=it["question_id"], title=html.unescape(it["title"]), link=it["link"], score=it.get("score", 0),
            answer_count=it.get("answer_count", 0), accepted="accepted_answer_id" in it,
            tags=it.get("tags", []), author=html.unescape((it.get("owner") or {}).get("display_name", "")),
        )
        for it in data.get("items", [])
    ]
    return questions, data.get("quota_remaining")


def answers(question_id: int, limit: int = 2) -> dict:
    """질문 본문 일부 + 채택 답변을 먼저, 그다음 추천순 답변."""
    q = _get(f"/questions/{question_id}", {"filter": "withbody"}).get("items", [])
    if not q:
        raise StackOverflowError(f"{question_id}번 질문을 찾지 못했어요.")
    a = _get(f"/questions/{question_id}/answers",
             {"order": "desc", "sort": "votes", "filter": "withbody", "pagesize": 5}).get("items", [])
    a.sort(key=lambda x: (not x.get("is_accepted"), -x.get("score", 0)))
    return {
        "title": html.unescape(q[0]["title"]),
        "link": q[0]["link"],
        "license": q[0].get("content_license", "CC BY-SA"),
        "question": html_to_text(q[0].get("body", ""), 700),
        "answers": [
            {
                "accepted": bool(x.get("is_accepted")), "score": x.get("score", 0),
                "author": html.unescape((x.get("owner") or {}).get("display_name", "")),
                "link": f"https://stackoverflow.com/a/{x['answer_id']}",
                "text": html_to_text(x.get("body", "")),
            }
            for x in a[:limit]
        ],
    }
