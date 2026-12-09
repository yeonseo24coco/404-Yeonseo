"""LLM 없이 PostgreSQL만으로 하는 검색.

- 일치 조건: 검색어를 공백으로 나눈 모든 단어가 기록 어딘가(본문 또는 태그 이름)에 부분 일치(ILIKE)해야 한다.
  search_text 컬럼에 pg_trgm GIN 인덱스가 있어 한글("포트 충돌")·영어("NullPointer") 모두 인덱스를 탄다.
  (3글자 미만 단어는 trigram 인덱스를 못 써서 전체 스캔이 되지만, 수천 건 규모에선 문제없다.)
- 랭킹: 제목 일치(3) > 오류 메시지 일치(2) > 본문 일치(1) 점수에, tsvector('simple') ts_rank를
  보조 점수로 더한다. 동점이면 최근 수정순.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from markupsafe import Markup, escape
from sqlalchemy import and_, case, func, literal_column, or_, select
from sqlalchemy.orm import Session

from app.models import Entry, Tag
from app.services.summary import card_summary

Sort = Literal["relevance", "updated", "created"]
MAX_TERMS = 10
SNIPPET_FIELDS = (
    "error_message", "symptom", "attempts", "cause", "solution", "prevention", "lessons", "environment", "my_role",
)


@dataclass
class SearchParams:
    q: str = ""
    tags: tuple[str, ...] = ()
    project: str | None = None
    status: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    sort: Sort = "relevance"
    limit: int = 50
    offset: int = 0


@dataclass
class SearchHit:
    entry: Entry
    title_html: Markup
    snippet_html: Markup
    summary: list[tuple[str, str]]


@dataclass
class SearchResult:
    total: int
    hits: list[SearchHit]


def parse_terms(q: str) -> list[str]:
    seen: dict[str, None] = {}
    for t in q.split():
        seen.setdefault(t, None)
    return list(seen)[:MAX_TERMS]


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _all_terms_match(column, patterns: list[str]):
    return and_(*[column.ilike(p, escape="\\") for p in patterns])


def search_entries(db: Session, params: SearchParams) -> SearchResult:
    terms = parse_terms(params.q)
    patterns = [_like(t) for t in terms]

    conditions = []
    for p in patterns:
        # 단어마다 본문(search_text) 또는 태그 이름 중 하나에 있으면 된다.
        conditions.append(
            or_(Entry.search_text.ilike(p, escape="\\"), Entry.tags.any(Tag.name.ilike(p, escape="\\")))
        )
    for tag in params.tags:
        conditions.append(Entry.tags.any(Tag.name == tag))
    if params.project:
        conditions.append(Entry.project == params.project)
    if params.status:
        conditions.append(Entry.status == params.status)
    if params.date_from:
        conditions.append(Entry.created_at >= params.date_from)
    if params.date_to:
        conditions.append(Entry.created_at < params.date_to + timedelta(days=1))

    total = db.scalar(select(func.count()).select_from(Entry).where(*conditions)) or 0

    stmt = select(Entry).where(*conditions)
    if patterns and params.sort == "relevance":
        tsquery = func.plainto_tsquery(literal_column("'simple'::regconfig"), " ".join(terms))
        score = (
            case((_all_terms_match(Entry.title, patterns), 3), else_=0)
            + case((_all_terms_match(Entry.error_message, patterns), 2), else_=0)
            + 1
            + func.ts_rank(Entry.search_tsv, tsquery)
        )
        stmt = stmt.order_by(score.desc(), Entry.updated_at.desc(), Entry.id.desc())
    elif params.sort == "created":
        stmt = stmt.order_by(Entry.created_at.desc(), Entry.id.desc())
    else:
        stmt = stmt.order_by(Entry.updated_at.desc(), Entry.id.desc())

    entries = db.scalars(stmt.limit(params.limit).offset(params.offset)).all()
    hits = [
        SearchHit(entry=e, title_html=highlight(e.title, terms), snippet_html=make_snippet(e, terms),
                  summary=card_summary(e))
        for e in entries
    ]
    return SearchResult(total=total, hits=hits)


def _term_regex(terms: list[str]) -> re.Pattern | None:
    if not terms:
        return None
    alts = sorted((re.escape(t) for t in terms), key=len, reverse=True)
    return re.compile("|".join(alts), re.IGNORECASE)


def highlight(text: str, terms: list[str]) -> Markup:
    """HTML 이스케이프한 뒤 일치 부분만 <mark>로 감싼다."""
    regex = _term_regex(terms)
    if regex is None:
        return escape(text)
    parts: list[str] = []
    last = 0
    for m in regex.finditer(text):
        parts.append(str(escape(text[last : m.start()])))
        parts.append(f"<mark>{escape(m.group())}</mark>")
        last = m.end()
    parts.append(str(escape(text[last:])))
    return Markup("".join(parts))


def _one_line(text: str) -> str:
    return " ".join(text.split())


def make_snippet(entry: Entry, terms: list[str], width: int = 160) -> Markup:
    """검색어가 처음 나오는 칸에서 앞뒤 일부를 잘라 하이라이트한다."""
    regex = _term_regex(terms)
    if regex is not None:
        for field in SNIPPET_FIELDS:
            text = _one_line(getattr(entry, field))
            m = regex.search(text)
            if m:
                start = max(0, m.start() - width // 3)
                end = min(len(text), start + width)
                piece = text[start:end]
                prefix = "…" if start > 0 else ""
                suffix = "…" if end < len(text) else ""
                return Markup(prefix) + highlight(piece, terms) + Markup(suffix)
    for field in SNIPPET_FIELDS:
        text = _one_line(getattr(entry, field))
        if text:
            return escape(text[:width] + ("…" if len(text) > width else ""))
    return Markup("")
