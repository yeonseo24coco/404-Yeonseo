"""참고 링크 텍스트 파싱. 작성 폼(한 줄에 하나)과 Markdown import에서 같이 쓴다.

한 줄에서 알아보는 형식:
    https://example.com
    제목 | https://example.com
    [제목](https://example.com)
    - [제목](https://example.com) 설명   (목록 기호와 뒤쪽 설명은 무시)
"""

import re

_MD_LINK = re.compile(r"\[([^\]]*)\]\((https?://[^\s)]+)\)")
_BARE_URL = re.compile(r"https?://[^\s<>()\[\]]+")


def parse_link_line(line: str) -> tuple[str, str] | None:
    """(title, url) 또는 링크가 없으면 None."""
    text = line.strip().lstrip("-*+").strip()
    if not text:
        return None
    m = _MD_LINK.search(text)
    if m:
        return m.group(1).strip(), m.group(2)
    if "|" in text:
        title, _, rest = text.partition("|")
        m = _BARE_URL.search(rest)
        if m:
            return title.strip(), m.group().rstrip(".,")
    m = _BARE_URL.search(text)
    if m:
        url = m.group().rstrip(".,")
        title = text.replace(m.group(), "").strip(" :-–")
        return title, url
    return None


def parse_links_text(text: str) -> tuple[list[dict], list[str]]:
    """여러 줄을 파싱해 (링크 목록, 링크로 못 읽은 줄 목록)을 돌려준다."""
    links, bad = [], []
    for line in text.splitlines():
        if not line.strip():
            continue
        parsed = parse_link_line(line)
        if parsed is None:
            bad.append(line.strip())
        else:
            links.append({"title": parsed[0], "url": parsed[1]})
    return links, bad


def links_to_text(links) -> str:
    return "\n".join(f"{link.title} | {link.url}" if link.title else link.url for link in links)
