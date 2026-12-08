"""관련 기록 추천 (LLM 없이 pg_trgm 유사도 + 태그 겹침).

점수 = 오류 메시지 유사도 × 2 + 제목 유사도 + 겹치는 태그 수 × 0.3
- 오류 메시지가 비슷한 기록을 가장 중요하게 본다(같은 오류를 다시 만났을 가능성).
- MIN_SCORE 미만은 "관련 없음"으로 보고 보여 주지 않는다.
"""

from dataclasses import dataclass

from sqlalchemy import case, func, literal, select
from sqlalchemy.orm import Session

from app.models import Entry, entry_tag

MIN_SCORE = 0.3
TAG_WEIGHT = 0.3


@dataclass
class RelatedEntry:
    entry: Entry
    score: float
    error_similarity: float
    shared_tags: list[str]

    @property
    def reason(self) -> str:
        parts = []
        if self.error_similarity >= 0.2:
            parts.append(f"오류 메시지 {round(self.error_similarity * 100)}% 비슷")
        if self.shared_tags:
            parts.append(f"태그 {len(self.shared_tags)}개 겹침")
        return " · ".join(parts) or "제목이 비슷"


def related_entries(db: Session, entry: Entry, limit: int = 5) -> list[RelatedEntry]:
    tag_ids = [t.id for t in entry.tags]
    # 둘 다 오류 메시지가 있을 때만 비교한다(빈 칸끼리 "비슷함"이 되지 않게).
    error_sim = (
        case((Entry.error_message != "", func.similarity(Entry.error_message, entry.error_message)), else_=0.0)
        if entry.error_message.strip()
        else literal(0.0)
    )
    shared = (
        select(func.count())
        .select_from(entry_tag)
        .where(entry_tag.c.entry_id == Entry.id, entry_tag.c.tag_id.in_(tag_ids))
        .correlate(Entry)
        .scalar_subquery()
        if tag_ids
        else literal(0)
    )
    score = error_sim * 2 + func.similarity(Entry.title, entry.title) + shared * TAG_WEIGHT
    rows = db.execute(
        select(Entry, score.label("score"), error_sim.label("error_sim"))
        .where(Entry.id != entry.id)
        .order_by(score.desc(), Entry.updated_at.desc())
        .limit(limit)
    ).all()

    my_tags = set(entry.tag_names)
    result = []
    for other, s, e_sim in rows:
        if s < MIN_SCORE:
            continue
        result.append(
            RelatedEntry(
                entry=other,
                score=float(s),
                error_similarity=float(e_sim),
                shared_tags=sorted(my_tags & set(other.tag_names)),
            )
        )
    return result
