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


def record_usage(db: Session, conversation_id: int | None, model: str, u: TokenUsage) -> Decimal:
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
