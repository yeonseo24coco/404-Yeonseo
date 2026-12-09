"""유튜브에서 가져오기: 채널 RSS(키 없음)와 영상 자막.

- RSS: https://www.youtube.com/feeds/videos.xml?channel_id=UC… 최근 15개가 온다. Shorts(/shorts/ 링크)는 뺀다.
- 자막: youtube-transcript-api(비공식). 유튜브가 막으면 실패할 수 있어, 실패해도 영상은 제목·링크로 남긴다.
- 자막 원문은 요약에만 쓰고 저장하지 않는다.
"""

import re
from dataclasses import dataclass
from datetime import datetime

import httpx
from defusedxml import ElementTree as ET

RSS_URL = "https://www.youtube.com/feeds/videos.xml?channel_id={}"
CHANNEL_ID = re.compile(r"^UC[\w-]{22}$")
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
MAX_TRANSCRIPT_CHARS = 60_000  # 약 1시간 분량. 넘으면 앞부분만 요약하고 잘렸다고 알린다


class YoutubeError(RuntimeError):
    pass


@dataclass
class FeedItem:
    video_id: str
    title: str
    url: str
    published_at: datetime
    is_short: bool


@dataclass
class Feed:
    name: str
    items: list[FeedItem]


@dataclass
class Transcript:
    text: str
    duration_sec: int
    truncated: bool


def parse_channel_id(value: str) -> str | None:
    """'UC…' 또는 그것이 들어 있는 주소에서 channel_id를 꺼낸다."""
    m = re.search(r"UC[\w-]{22}", value or "")
    return m.group(0) if m and CHANNEL_ID.match(m.group(0)) else None


def parse_feed(xml: str) -> Feed:
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise YoutubeError("RSS를 읽지 못했어요.") from exc
    items = []
    for e in root.findall("a:entry", NS):
        vid = e.findtext("yt:videoId", namespaces=NS) or ""
        link = e.find("a:link", NS)
        url = link.get("href", "") if link is not None else ""
        published = e.findtext("a:published", namespaces=NS) or ""
        if not vid or not published:
            continue
        items.append(FeedItem(
            video_id=vid,
            title=(e.findtext("a:title", namespaces=NS) or "").strip()[:300],
            url=url or f"https://www.youtube.com/watch?v={vid}",
            published_at=datetime.fromisoformat(published),
            is_short="/shorts/" in url,
        ))
    return Feed(name=(root.findtext("a:title", namespaces=NS) or "").strip(), items=items)


def fetch_feed(channel_id: str) -> Feed:
    try:
        r = httpx.get(RSS_URL.format(channel_id), timeout=15.0, follow_redirects=True)
    except httpx.HTTPError as exc:
        raise YoutubeError("유튜브에 연결하지 못했어요.") from exc
    if r.status_code == 404:
        raise YoutubeError("그 채널을 찾지 못했어요. channel_id를 확인해 주세요.")
    if r.status_code != 200:
        raise YoutubeError(f"RSS 요청이 실패했어요 (HTTP {r.status_code}).")
    return parse_feed(r.text)


def fetch_transcript(video_id: str) -> Transcript | None:
    """영어 자막(자동 자막 포함). 자막이 없으면 None, 막히거나 실패하면 YoutubeError."""
    from youtube_transcript_api import (
        NoTranscriptFound,
        TranscriptsDisabled,
        VideoUnavailable,
        YouTubeTranscriptApi,
        YouTubeTranscriptApiException,
    )

    try:
        fetched = YouTubeTranscriptApi().fetch(video_id, languages=["en", "en-US", "en-GB"])
    except (NoTranscriptFound, TranscriptsDisabled, VideoUnavailable):
        return None
    except YouTubeTranscriptApiException as exc:
        raise YoutubeError(f"자막을 가져오지 못했어요 ({type(exc).__name__}).") from exc
    snippets = fetched.snippets
    if not snippets:
        return None
    text = " ".join(" ".join(s.text.split()) for s in snippets)
    last = snippets[-1]
    return Transcript(
        text=text[:MAX_TRANSCRIPT_CHARS],
        duration_sec=int(last.start + last.duration),
        truncated=len(text) > MAX_TRANSCRIPT_CHARS,
    )


BLOCKED = ("IpBlocked", "RequestBlocked", "PoTokenRequired", "TooManyRequests")


def is_blocked(exc: Exception) -> bool:
    """유튜브가 이 PC의 요청을 잠시 막은 경우(영상 문제가 아니라 다음에 다시 하면 됨)."""
    return any(b in str(exc) for b in BLOCKED)
