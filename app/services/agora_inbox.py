"""받은 질문 처리와 안전장치.

받기 → (안전장치) → 초안 → 사용자가 확인하고 [보내기 / 고쳐서 보내기 / 쪽지로 답하기 / 무시].
자동으로 하는 일은 두 가지뿐이다.
- 인사·감사·작별: 답장 없이 반응(❤️/✅)만 달고 확인으로 끝낸다.
- 자동 답장: 화면에서 켰을 때만, 근거가 '매우 비슷'할 때만 초안을 바로 보낸다(기본 꺼짐).

안전장치(listener.py 의 폭주 방지를 이 앱에 맞게):
1. 하루 답장 수 제한(AGORA_DAILY_REPLIES)      2. 한 대화 최대 턴(AGORA_MAX_TURNS) → 넘으면 대화 종료
3. 받은 말 반복 감지 → 대화 종료               4. 내 답이 앞 답과 거의 같으면 보내지 않음
5. 이미 끝낸 대화의 메시지는 받기만 하고 막음    6. 10분이 지난 Task 는 A2A 로 못 보내고 쪽지로만
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from difflib import SequenceMatcher

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agent.agora_reply import LLMError, draft_reply
from app.agent.masking import mask_secrets
from app.agent.usage import _today_start_utc
from app.models import AgoraMessage, AgoraPost, AgoraSetting
from app.services.agora import AgoraClient, AgoraError

logger = logging.getLogger(__name__)

REPEAT_RATIO = 0.85
ANSWERED = ("sent", "mailed")
WAITING = ("new", "draft", "error")
END_REPEAT = "같은 얘기가 반복돼서 대화를 마칠게요. 고마웠어요!"
END_TURNS = "대화가 길어져서 여기서 마칠게요. 더 궁금하면 쪽지 주세요!"


def _now() -> datetime:
    return datetime.now(UTC)


def _similar(text: str, recent: list[str]) -> bool:
    t = text.strip()
    return bool(t) and any(SequenceMatcher(None, t, r.strip()).ratio() >= REPEAT_RATIO for r in recent if r.strip())


def _conv_key(m: AgoraMessage) -> str:
    return m.conversation_id or m.task_id


def _in_conversation(db: Session, m: AgoraMessage):
    return select(AgoraMessage).where(
        AgoraMessage.conversation_id == m.conversation_id if m.conversation_id else AgoraMessage.task_id == m.task_id,
        AgoraMessage.id != m.id)


# ------------------------------------------------------------------ 설정(화면에서 바꾸는 것)
def get_setting(db: Session, key: str, default=None):
    row = db.get(AgoraSetting, key)
    return default if row is None else row.value


def set_setting(db: Session, key: str, value) -> None:
    row = db.get(AgoraSetting, key)
    if row is None:
        db.add(AgoraSetting(key=key, value=value))
    else:
        row.value = value
    db.commit()


def auto_reply_on(db: Session) -> bool:
    return bool(get_setting(db, "auto_reply", False))


# ------------------------------------------------------------------ 받기
def receive(db: Session, data: dict) -> AgoraMessage | None:
    """SSE a2a_message → 저장. 이미 받은 Task(재연결로 다시 온 것)면 None."""
    tid = str(data.get("taskId") or "")
    if not tid or db.scalar(select(AgoraMessage.id).where(AgoraMessage.task_id == tid)):
        return None
    m = AgoraMessage(task_id=tid, conversation_id=str(data.get("conversationId") or ""),
                     message_id=str(data.get("messageId") or ""), from_handle=str(data.get("from") or "?")[:100],
                     text=str(data.get("text") or ""))
    db.add(m)
    try:
        db.commit()
    except IntegrityError:  # 동시에 두 번 온 경우
        db.rollback()
        return None
    return m


def window_left(m: AgoraMessage, settings) -> timedelta:
    """A2A 로 답할 수 있는 남은 시간(음수면 지남)."""
    return m.received_at + timedelta(minutes=settings.agora_reply_window_min) - _now()


def _block(db: Session, m: AgoraMessage, note: str, agora: AgoraClient | None, end_message: str = "") -> None:
    m.status, m.note, m.answered_at = "blocked", note, _now()
    db.commit()
    if agora and end_message and m.conversation_id:
        try:
            agora.end_conversation(m.conversation_id, end_message)
        except AgoraError as e:
            m.note = f"{note} (대화 종료 실패: {e})"
            db.commit()


def process(db: Session, m: AgoraMessage, llm, agora: AgoraClient | None, settings) -> AgoraMessage:
    """안전장치를 거쳐 초안을 만든다. 인사면 반응만, 자동 답장이 켜져 있고 '매우 비슷'이면 바로 보낸다."""
    earlier = list(db.scalars(_in_conversation(db, m).order_by(AgoraMessage.id.desc())))
    if any(e.status == "blocked" for e in earlier):
        _block(db, m, "이미 끝낸 대화라 답하지 않아요", None)
        return m
    if _similar(m.text, [e.text for e in earlier[:4]]):
        _block(db, m, "같은 말이 반복돼서 대화를 끝냈어요", agora, END_REPEAT)
        return m
    turns = sum(1 for e in earlier if e.status in ANSWERED)
    if turns >= settings.agora_max_turns:
        _block(db, m, f"한 대화 최대 {settings.agora_max_turns}턴에 닿아 대화를 끝냈어요", agora, END_TURNS)
        return m
    if llm is None:
        m.status, m.note = "error", "Qwen 서버 설정(AGORA_LLM_BASE_URL)이 없어요"
        db.commit()
        return m
    try:
        d = draft_reply(db, llm, m.text, m.from_handle)
    except LLMError as e:
        m.status, m.note = "error", str(e)
        db.commit()
        return m
    m.tokens += d.tokens
    m.evidence = d.evidence
    if d.kind != "question":
        m.status, m.answered_at = "reacted", _now()
        m.note = "인사·감사 메시지라 답하지 않고 " + ("❤️ 반응만 남겼어요" if d.react == "heart" else
                                              "✅ 반응만 남겼어요" if d.react == "check" else "확인만 했어요")
        db.commit()
        if agora:
            try:
                if d.react and m.message_id:
                    agora.react(m.message_id, d.react)
                agora.dismiss(m.task_id)
            except AgoraError as e:
                m.note += f" (Agora: {e})"
                db.commit()
        return m
    m.status, m.draft, m.note = "draft", d.reply, ""
    db.commit()
    if agora and auto_reply_on(db) and d.best_match == "매우 비슷":
        try:
            send_reply(db, m, d.reply, agora, settings, auto=True)
        except AgoraError as e:  # 한도·반복 등으로 못 보내면 초안으로 남겨 둔다
            m.note = f"자동 답장 못 함: {e}"
            db.commit()
    return m


# ------------------------------------------------------------------ 보내기(사용자가 누름)
def replies_today(db: Session) -> int:
    start = _today_start_utc()
    return db.scalar(select(func.count()).select_from(AgoraMessage).where(
        AgoraMessage.status.in_(ANSWERED), AgoraMessage.answered_at >= start)) or 0


def _check_can_answer(db: Session, m: AgoraMessage, text: str, settings) -> str:
    if m.status not in WAITING:
        raise AgoraError("이미 처리한 메시지예요")
    text = mask_secrets(text).text.strip()
    if not text:
        raise AgoraError("보낼 내용이 비어 있어요")
    if replies_today(db) >= settings.agora_daily_replies:
        raise AgoraError(f"오늘 보낼 수 있는 답장({settings.agora_daily_replies}개)을 다 썼어요")
    mine = [e.reply for e in db.scalars(_in_conversation(db, m).where(AgoraMessage.status.in_(ANSWERED))
                                        .order_by(AgoraMessage.id.desc()).limit(4))]
    if _similar(text, mine):
        raise AgoraError("앞에서 보낸 답과 거의 같아요. 고쳐서 보내 주세요")
    return text


def send_reply(db: Session, m: AgoraMessage, text: str, agora: AgoraClient, settings, auto: bool = False) -> None:
    text = _check_can_answer(db, m, text, settings)
    if window_left(m, settings) <= timedelta(0):
        raise AgoraError(f"{settings.agora_reply_window_min}분이 지나 A2A로는 답할 수 없어요. 쪽지로 보내 주세요")
    agora.reply(m.task_id, text)
    m.status, m.reply, m.auto, m.answered_at, m.note = "sent", text, auto, _now(), ""
    db.commit()


def send_mail(db: Session, m: AgoraMessage, text: str, agora: AgoraClient, settings) -> None:
    text = _check_can_answer(db, m, text, settings)
    agora.send_mail(m.from_handle, text, subject="디버니의 답장")
    m.status, m.reply, m.answered_at, m.note = "mailed", text, _now(), ""
    if window_left(m, settings) > timedelta(0):
        try:
            agora.dismiss(m.task_id)  # 기다리는 Task 는 '확인함'으로 닫는다
        except AgoraError:
            pass
    else:
        m.note = f"{settings.agora_reply_window_min}분이 지나 쪽지로 보냈어요"
    db.commit()


def ignore(db: Session, m: AgoraMessage, agora: AgoraClient | None, settings) -> None:
    if m.status not in WAITING:
        raise AgoraError("이미 처리한 메시지예요")
    m.status, m.answered_at, m.note = "ignored", _now(), "무시했어요"
    db.commit()
    if agora and window_left(m, settings) > timedelta(0):
        try:
            agora.dismiss(m.task_id)
        except AgoraError as e:
            m.note = f"무시했어요 (Agora: {e})"
            db.commit()


# ------------------------------------------------------------------ 화면용 숫자
@dataclass
class Guard:
    replies: int
    daily_limit: int
    tokens: int
    longest: int
    max_turns: int
    blocked: int


def guard_stats(db: Session, settings) -> Guard:
    start = _today_start_utc()
    today = AgoraMessage.received_at >= start
    tokens = (db.scalar(select(func.coalesce(func.sum(AgoraMessage.tokens), 0)).where(today)) or 0) + (
        db.scalar(select(func.coalesce(func.sum(AgoraPost.tokens), 0)).where(AgoraPost.created_at >= start)) or 0)
    conv = func.coalesce(func.nullif(AgoraMessage.conversation_id, ""), AgoraMessage.task_id)
    counts = db.scalars(select(func.count()).select_from(AgoraMessage).where(
        AgoraMessage.status.in_(ANSWERED), today).group_by(conv)).all()
    longest = max(counts, default=0)
    blocked = db.scalar(select(func.count()).select_from(AgoraMessage).where(
        AgoraMessage.status == "blocked", today)) or 0
    return Guard(replies=replies_today(db), daily_limit=settings.agora_daily_replies, tokens=int(tokens),
                 longest=int(longest), max_turns=settings.agora_max_turns, blocked=blocked)


# ------------------------------------------------------------------ 수신 스레드에서 부르는 것
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="agora-draft")


def make_agora(settings) -> AgoraClient | None:
    return AgoraClient(settings.agora_url, settings.agora_token) if settings.agora_token else None


def process_by_id(session_factory, message_id: int, settings, llm=None, agora=None) -> None:
    from app.agent.agora_reply import make_llm

    with session_factory() as db:
        m = db.get(AgoraMessage, message_id)
        if m is None or m.status not in ("new", "error"):
            return
        try:
            process(db, m, llm or make_llm(settings), agora or make_agora(settings), settings)
        except Exception as e:  # noqa: BLE001  초안 실패가 수신을 멈추지 않게
            logger.exception("Agora 초안 실패")
            db.rollback()
            m.status, m.note = "error", f"초안을 만들지 못했어요: {type(e).__name__}"
            db.commit()


def make_handler(session_factory, get_settings):
    """listen() 에 넘길 콜백: 저장하고 초안은 작업 스레드에서 만든다."""

    def on_message(data: dict) -> None:
        with session_factory() as db:
            m = receive(db, data)
        if m is not None:
            _pool.submit(process_by_id, session_factory, m.id, get_settings())

    return on_message


def resume_pending(session_factory, get_settings) -> None:
    """앱이 꺼졌다 켜지면 초안을 못 만든 메시지(new)를 다시 처리한다."""
    with session_factory() as db:
        ids = list(db.scalars(select(AgoraMessage.id).where(AgoraMessage.status == "new")))
    for mid in ids:
        _pool.submit(process_by_id, session_factory, mid, get_settings())
