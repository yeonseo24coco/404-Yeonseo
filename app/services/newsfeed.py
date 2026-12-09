"""AI 회사 공식 피드 읽기: RSS 2.0과 Atom 둘 다. 키 없이 GET 한 번.

- 압축(gzip) 응답은 httpx가 풀어 준다. content-type이 text/plain이어도 XML이면 읽는다.
- 글마다 guid(없으면 링크)를 고유값으로 쓴다. 날짜가 없는 피드도 있어 published_at은 비울 수 있다.
- 본문은 HTML을 걷어 내고 앞부분만(EXCERPT_CHARS) 남긴다. 원문 페이지는 따로 가져오지 않는다.
"""

import html
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx
from defusedxml import ElementTree as ET

ATOM = "{http://www.w3.org/2005/Atom}"
CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"
EXCERPT_CHARS = 4000
USER_AGENT = "Mozilla/5.0 (compatible; personal-study-reader/1.0)"


class FeedError(RuntimeError):
    pass


@dataclass
class Entry:
    guid: str
    title: str
    url: str
    published_at: datetime | None
    text: str
    categories: list[str] = field(default_factory=list)


def strip_html(value: str) -> str:
    value = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", value or "")
    value = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>", "\n", value)
    value = re.sub(r"<[^>]+>", " ", value)
    value = html.unescape(value)
    lines = [" ".join(line.split()) for line in value.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _date(value: str | None) -> datetime | None:
    if not value:
        return None
    value = value.strip()
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            d = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _text(el) -> str:
    return (el.text or "").strip() if el is not None else ""


def parse(xml: str) -> list[Entry]:
    try:
        root = ET.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)
    except ET.ParseError as exc:
        raise FeedError("피드를 읽지 못했어요(XML 아님).") from exc
    out: list[Entry] = []
    if root.tag == f"{ATOM}feed":
        for e in root.findall(f"{ATOM}entry"):
            link = ""
            for ln in e.findall(f"{ATOM}link"):
                if ln.get("rel", "alternate") == "alternate":
                    link = ln.get("href", "")
                    break
            body = _text(e.find(f"{ATOM}content")) or _text(e.find(f"{ATOM}summary"))
            out.append(Entry(
                guid=_text(e.find(f"{ATOM}id")) or link,
                title=strip_html(_text(e.find(f"{ATOM}title"))),
                url=link,
                published_at=_date(_text(e.find(f"{ATOM}published")) or _text(e.find(f"{ATOM}updated"))),
                text=strip_html(body)[:EXCERPT_CHARS],
                categories=[c.get("term", "") for c in e.findall(f"{ATOM}category") if c.get("term")],
            ))
    else:
        channel = root.find("channel")
        if channel is None:
            raise FeedError("RSS도 Atom도 아니에요.")
        for it in channel.findall("item"):
            link = _text(it.find("link"))
            body = _text(it.find(CONTENT)) or _text(it.find("description"))
            out.append(Entry(
                guid=_text(it.find("guid")) or link,
                title=strip_html(_text(it.find("title"))),
                url=link,
                published_at=_date(_text(it.find("pubDate"))),
                text=strip_html(body)[:EXCERPT_CHARS],
                categories=[_text(c) for c in it.findall("category") if _text(c)],
            ))
    return [e for e in out if e.guid and e.title]


def fetch(url: str) -> list[Entry]:
    try:
        r = httpx.get(url, timeout=20.0, follow_redirects=True, headers={"User-Agent": USER_AGENT})
    except httpx.HTTPError as exc:
        raise FeedError("피드에 연결하지 못했어요.") from exc
    if r.status_code != 200:
        raise FeedError(f"피드 요청이 실패했어요 (HTTP {r.status_code}).")
    return parse(r.text)
