"""기록 본문 Markdown → 안전한 HTML.

1) markdown-it: 원시 HTML 입력을 허용하지 않는다(html=False).
2) Pygments: ```언어 코드 블록에 문법 하이라이트.
3) nh3: 혹시 남은 위험한 태그·속성을 한 번 더 걸러낸다(XSS 방지).
"""

import nh3
from markdown_it import MarkdownIt
from markupsafe import Markup
from pygments import highlight as pyg_highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.util import ClassNotFound

_formatter = HtmlFormatter(nowrap=True)


def _highlight_code(code: str, lang: str, _attrs) -> str:
    if not lang:
        return ""
    try:
        lexer = get_lexer_by_name(lang)
    except ClassNotFound:
        return ""  # 빈 문자열이면 markdown-it이 그냥 이스케이프해서 출력한다
    return pyg_highlight(code, lexer, _formatter)


_md = MarkdownIt("commonmark", {"html": False, "highlight": _highlight_code}).enable("table").enable(
    "strikethrough"
)

_ATTRIBUTES = {k: set(v) for k, v in nh3.ALLOWED_ATTRIBUTES.items()}
_ATTRIBUTES.setdefault("span", set()).add("class")
_ATTRIBUTES.setdefault("code", set()).add("class")


def render_markdown(text: str) -> Markup:
    if not text.strip():
        return Markup("")
    html = _md.render(text)
    return Markup(nh3.clean(html, attributes=_ATTRIBUTES))
