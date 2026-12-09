"""토큰 사용량 기록과 하루 예산 확인.

단가(USD / 100만 토큰)는 2026-11 기준 공개 가격을 옮긴 **추정치**다. 실제 청구액은 Claude Console에서 확인한다.
캐시 쓰기는 입력 단가의 1.25배, 캐시 읽기는 0.1배로 계산한다(5분 캐시 기준).
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.models import AgentUsage
from app.templating import KST

# model: (입력, 출력) USD per 1M tokens
PRICES: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}
_UNKNOWN = (4.00, 20.00)  # 모르는 모델은 비싼 쪽으로 잡아 예산을 넘기지 않게 한다


@dataclass
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0

    @classmethod
    def from_api(cls, usage) -> "TokenUsage":
        return cls(
            input_tokens=getattr(usage, "input_tokens", 0) or 0,
            output_tokens=getattr(usage, "output_tokens", 0) or 0,
            cache_write_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
            cache_read_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
        )


def estimate_cost(model: str, u: TokenUsage) -> Decimal:
    inp, out = PRICES.get(model, _UNKNOWN)
    usd = (
        u.input_tokens * inp
        + u.cache_write_tokens * inp * 1.25
        + u.cache_read_tokens * inp * 0.1
        + u.output_tokens * out
    ) / 1_000_000
    return Decimal(str(round(usd, 6)))


def record_usage(db: Session, conversation_id: int | None, model: str, u: TokenUsage, feature: str = "") -> Decimal:
    cost = estimate_cost(model, u)
    db.add(
        AgentUsage(
            conversation_id=conversation_id,
            model=model,
            input_tokens=u.input_tokens,
            output_tokens=u.output_tokens,
            cache_write_tokens=u.cache_write_tokens,
            cache_read_tokens=u.cache_read_tokens,
            cost_usd=cost,
            feature=feature or ("chat" if conversation_id else ""),
        )
    )
    db.commit()
    return cost


def _today_start_utc(now: datetime | None = None) -> datetime:
    now = (now or datetime.now(UTC)).astimezone(KST)
    return now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


def spent_today(db: Session, now: datetime | None = None) -> Decimal:
    start = _today_start_utc(now)
    total = db.scalar(
        select(func.coalesce(func.sum(AgentUsage.cost_usd), 0)).where(
            AgentUsage.created_at >= start, AgentUsage.created_at < start + timedelta(days=1)
        )
    )
    return Decimal(total or 0)


FEATURE_LABELS = {
    "chat": "채팅", "grade": "답 채점", "review": "프로젝트 리뷰", "study": "영상 요약", "news": "소식 정리",
    "terms": "용어 설명", "note": "내 정리 확인", "suggest": "방식 제안", "": "이전 기록(구분 없음)",
}


@dataclass
class DayUsage:
    calls: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cost: Decimal
    by_feature: list[tuple[str, Decimal, int]]  # (이름, 비용, 호출 수) 비용 큰 순


def today_usage(db: Session, now: datetime | None = None) -> DayUsage:
    """오늘(한국 시간) 디버니 사용량. 기능별 나눔은 0021 이후 기록부터 정확하다."""
    start = _today_start_utc(now)
    in_day = (AgentUsage.created_at >= start, AgentUsage.created_at < start + timedelta(days=1))
    row = db.execute(select(func.count(), func.coalesce(func.sum(AgentUsage.input_tokens), 0),
                            func.coalesce(func.sum(AgentUsage.output_tokens), 0),
                            func.coalesce(func.sum(AgentUsage.cache_read_tokens), 0),
                            func.coalesce(func.sum(AgentUsage.cost_usd), 0)).where(*in_day)).one()
    feats = db.execute(select(AgentUsage.feature, func.sum(AgentUsage.cost_usd), func.count())
                       .where(*in_day).group_by(AgentUsage.feature)).all()
    by = sorted(((FEATURE_LABELS.get(f, f), Decimal(c or 0), n) for f, c, n in feats), key=lambda x: -x[1])
    return DayUsage(calls=row[0], input_tokens=int(row[1]), output_tokens=int(row[2]),
                    cache_read_tokens=int(row[3]), cost=Decimal(row[4] or 0), by_feature=by)

