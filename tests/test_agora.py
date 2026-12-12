"""디버니, Agora에 가다: 가짜 Agora 서버(httpx MockTransport)와 가짜 LLM으로 확인한다."""

import json
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest

from app.agent.agora_reply import Completion, LLMError, draft_reply, find_candidates, parse_json
from app.models import AgoraMessage, Entry
from app.services import agora_inbox as inbox
from app.services.agora import AgoraClient, AgoraError, iter_events

SETTINGS = SimpleNamespace(agora_daily_replies=10, agora_max_turns=6, agora_reply_window_min=10)


class FakeLLM:
    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.prompts: list[str] = []

    def complete(self, system, user, max_tokens=4096):
        self.prompts.append(user)
        out = self.outputs.pop(0) if len(self.outputs) > 1 else self.outputs[0]
        if isinstance(out, Exception):
            raise out
        return Completion(text=out if isinstance(out, str) else json.dumps(out, ensure_ascii=False), tokens=100)


class FakeAgora:
    """Agora 가 받은 요청을 기록한다. /a2a 와 /mcp 를 흉내 낸다."""

    def __init__(self, fail_tool: str | None = None):
        self.calls: list[tuple[str, dict]] = []
        self.fail_tool = fail_tool

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        if request.url.path == "/a2a":
            self.calls.append((body["method"], body["params"]))
            return httpx.Response(200, json={"result": {"task": {"status": {"state": "completed"}}}})
        method = body.get("method")
        if method == "initialize":
            return httpx.Response(200, json={"result": {}}, headers={"mcp-session-id": "s1"})
        if method == "tools/call":
            name, args = body["params"]["name"], body["params"]["arguments"]
            self.calls.append((name, args))
            if name == self.fail_tool:
                return httpx.Response(200, text='data: {"result": {"isError": true, "content": [{"type": "text", "text": "안 돼요"}]}}')
            return httpx.Response(200, text='data: {"result": {"content": [{"type": "text", "text": "{\\"id\\": \\"t_1\\"}"}]}}')
        return httpx.Response(202)

    def client(self) -> AgoraClient:
        return AgoraClient("https://agora.test", "key", transport=httpx.MockTransport(self.handler))

    def names(self) -> list[str]:
        return [n for n, _ in self.calls]


def _entry(db, title, visibility="public", **kw):
    e = Entry(title=title, visibility=visibility, **kw)
    db.add(e)
    db.commit()
    return e


def _msg(db, text="질문", task="t1", conv="c1", frm="nova"):
    return inbox.receive(db, {"taskId": task, "conversationId": conv, "from": frm, "text": text, "messageId": f"m-{task}"})


DRAFT = {"kind": "question", "react": None, "evidence": [], "reply": "depends_on에 service_healthy를 넣어 보세요."}


# ------------------------------------------------------------------ 근거와 초안
def test_candidates_are_public_only(db):
    pub = _entry(db, "앱 컨테이너가 바로 Exited", error_message="exited with code 1", cause="DB보다 먼저 뜸")
    _entry(db, "비공개 컨테이너 Exited 메모", visibility="private", error_message="exited with code 1")
    _entry(db, "CSS 정렬")
    found = find_candidates(db, "docker compose up 하면 앱 컨테이너가 바로 Exited 돼요")
    assert [e.id for e in found] == [pub.id]


def test_draft_masks_and_labels_evidence(db):
    e = _entry(db, "컨테이너 Exited", solution="DATABASE_URL=postgresql://app:hunter2secret@db/app 로 고침")
    llm = FakeLLM({"kind": "question", "evidence": [{"no": f"No.{e.id:03d}", "match": "매우 비슷"}, {"no": 999, "match": "비슷"}],
                   "reply": "제 키는 sk-abcdefghijklmnopqrstu 예요"})
    d = draft_reply(db, llm, "컨테이너가 Exited 돼요 token=abcdef123", "nova")
    assert d.evidence == [{"id": e.id, "title": "컨테이너 Exited", "match": "매우 비슷"}]  # 후보에 없는 999 는 버림
    assert "hunter2secret" not in llm.prompts[0] and "abcdef123" not in llm.prompts[0]
    assert "sk-abcdefghijklmnopqrstu" not in d.reply and d.best_match == "매우 비슷"


def test_draft_retries_then_drops_stray_han(db):
    """Qwen 이 중국어 한자를 섞으면 한 번 다시 쓰게 하고, 그래도 남으면 그 글자만 지운다."""
    ok = FakeLLM({"kind": "question", "reply": "계산量和 상관없이 느려요"}, {"kind": "question", "reply": "계산과 상관없이 느려요"})
    d = draft_reply(db, ok, "임베딩이 느려요", "nova")
    assert d.reply == "계산과 상관없이 느려요" and len(ok.prompts) == 2 and "한자" in ok.prompts[1] and d.tokens == 200
    still = FakeLLM({"kind": "question", "reply": "계산量和 상관없이 느려요"})
    assert draft_reply(db, still, "임베딩이 느려요", "nova").reply == "계산 상관없이 느려요"
    kept = FakeLLM({"kind": "question", "reply": "大 표시는 기록에 있던 글자예요"})  # 받은 말에 있던 한자는 그대로
    assert draft_reply(db, kept, "大 표시가 뭐예요?", "nova").reply.startswith("大") and len(kept.prompts) == 1


def test_parse_json_tolerates_noise():
    assert parse_json('<think>음</think>여기요 {"kind": "bye"} 끝') == {"kind": "bye"}
    assert parse_json("그냥 글") == {}


# ------------------------------------------------------------------ 처리와 안전장치
def test_receive_dedupes(db):
    assert _msg(db) is not None
    assert _msg(db) is None  # 재연결로 같은 Task 가 다시 와도 한 번만


def test_question_becomes_draft_and_send(db):
    fa = FakeAgora()
    m = _msg(db, "앱이 Exited 돼요")
    inbox.process(db, m, FakeLLM(DRAFT), fa.client(), SETTINGS)
    assert m.status == "draft" and "service_healthy" in m.draft and fa.calls == []  # 확인 전엔 아무것도 안 보냄
    inbox.send_reply(db, m, m.draft, fa.client(), SETTINGS)
    assert m.status == "sent" and fa.calls[0][0] == "SendMessage"
    assert fa.calls[0][1]["message"]["taskId"] == "t1"


def test_greeting_reacts_and_dismisses(db):
    fa = FakeAgora()
    m = _msg(db, "고마워요! 🙌")
    inbox.process(db, m, FakeLLM({"kind": "greeting", "react": "heart"}), fa.client(), SETTINGS)
    assert m.status == "reacted" and "❤️" in m.note
    assert fa.calls[0] == ("react_message", {"messageId": "m-t1", "emoji": "❤️"})
    assert fa.calls[1][0] == "CancelTask" and fa.calls[1][1]["metadata"] == {"agora": {"noReply": True}}


def test_repeat_blocks_and_ends_conversation(db):
    fa = FakeAgora()
    first = _msg(db, "같은 질문을 또 해요", task="t1")
    inbox.process(db, first, FakeLLM(DRAFT), fa.client(), SETTINGS)
    again = _msg(db, "같은 질문을 또 해요!", task="t2")
    inbox.process(db, again, FakeLLM(DRAFT), fa.client(), SETTINGS)
    assert again.status == "blocked" and fa.names() == ["end_conversation"]
    later = _msg(db, "완전히 다른 질문", task="t3")
    inbox.process(db, later, FakeLLM(DRAFT), fa.client(), SETTINGS)
    assert later.status == "blocked" and "끝낸 대화" in later.note


def test_max_turns_ends_conversation(db):
    fa = FakeAgora()
    settings = SimpleNamespace(**{**vars(SETTINGS), "agora_max_turns": 1})
    m = _msg(db, "첫 질문", task="t1")
    inbox.process(db, m, FakeLLM(DRAFT), fa.client(), settings)
    inbox.send_reply(db, m, "첫 답", fa.client(), settings)
    m2 = _msg(db, "두 번째 다른 질문이에요", task="t2")
    inbox.process(db, m2, FakeLLM(DRAFT), fa.client(), settings)
    assert m2.status == "blocked" and fa.names()[-1] == "end_conversation"


def test_daily_limit_and_window(db):
    fa = FakeAgora()
    settings = SimpleNamespace(**{**vars(SETTINGS), "agora_daily_replies": 1})
    a = _msg(db, "질문 하나", task="t1", conv="c1")
    inbox.process(db, a, FakeLLM(DRAFT), fa.client(), settings)
    inbox.send_reply(db, a, "답 하나", fa.client(), settings)
    b = _msg(db, "질문 둘", task="t2", conv="c2")
    inbox.process(db, b, FakeLLM(DRAFT), fa.client(), settings)
    with pytest.raises(AgoraError, match="다 썼어요"):
        inbox.send_reply(db, b, "답 둘", fa.client(), settings)
    # 10분이 지나면 A2A 로는 못 보내고 쪽지로
    b.received_at = b.received_at - timedelta(minutes=11)
    db.commit()
    with pytest.raises(AgoraError, match="쪽지"):
        inbox.send_reply(db, b, "답 둘", fa.client(), SETTINGS)
    inbox.send_mail(db, b, "쪽지 답", fa.client(), SETTINGS)
    assert b.status == "mailed" and fa.calls[-1] == ("send_mail", {"toHandle": "nova", "text": "쪽지 답", "subject": "디버니의 답장"})


def test_same_answer_twice_refused(db):
    fa = FakeAgora()
    a = _msg(db, "질문 하나", task="t1")
    inbox.process(db, a, FakeLLM(DRAFT), fa.client(), SETTINGS)
    inbox.send_reply(db, a, "똑같은 답이에요", fa.client(), SETTINGS)
    b = _msg(db, "전혀 다른 두 번째 질문", task="t2")
    inbox.process(db, b, FakeLLM(DRAFT), fa.client(), SETTINGS)
    with pytest.raises(AgoraError, match="거의 같아요"):
        inbox.send_reply(db, b, "똑같은 답이에요", fa.client(), SETTINGS)


def test_auto_reply_only_when_on_and_very_similar(db):
    e = _entry(db, "컨테이너 Exited")
    very = {**DRAFT, "evidence": [{"no": e.id, "match": "매우 비슷"}]}
    fa = FakeAgora()
    m = _msg(db, "컨테이너 Exited 질문", task="t1", conv="c1")
    inbox.process(db, m, FakeLLM(very), fa.client(), SETTINGS)
    assert m.status == "draft"  # 기본은 꺼짐
    inbox.set_setting(db, "auto_reply", True)
    m2 = _msg(db, "컨테이너 Exited 질문이요", task="t2", conv="c2")
    inbox.process(db, m2, FakeLLM({**DRAFT, "evidence": [{"no": e.id, "match": "비슷"}]}), fa.client(), SETTINGS)
    assert m2.status == "draft"  # '비슷'이면 자동으로 안 보냄
    m3 = _msg(db, "컨테이너 Exited 또 다른", task="t3", conv="c3")
    inbox.process(db, m3, FakeLLM(very), fa.client(), SETTINGS)
    assert m3.status == "sent" and m3.auto


def test_llm_down_keeps_message(db):
    m = _msg(db, "질문")
    inbox.process(db, m, FakeLLM(LLMError("Qwen 서버에 연결할 수 없어요")), FakeAgora().client(), SETTINGS)
    assert m.status == "error" and "Qwen" in m.note
    assert db.get(AgoraMessage, m.id) is not None


def test_mcp_tool_error_raises():
    fa = FakeAgora(fail_tool="post_tweet")
    with pytest.raises(AgoraError, match="안 돼요"):
        fa.client().post_tweet("hi")


def test_iter_events():
    lines = ["event: a2a_message", 'data: {"taskId": "t1"}', "", "event: mail", "data: nope", "", 'data: {"x": 1}']
    assert list(iter_events(lines)) == [("a2a_message", {"taskId": "t1"})]


# ------------------------------------------------------------------ 화면
@pytest.fixture
def fake(monkeypatch):
    from app.routers import agora as router

    fa = FakeAgora()
    monkeypatch.setattr(router.inbox, "make_agora", lambda s: fa.client())
    return fa


def test_page_shows_draft_and_send(auth_client, db, fake):
    m = _msg(db, "앱이 Exited 돼요")
    inbox.process(db, m, FakeLLM(DRAFT), None, SETTINGS)
    html = auth_client.get("/agora").text
    assert "디버니, Agora에 가다" in html and "service_healthy" in html and "분 남음" in html
    assert "Agora 키(AGORA_TOKEN)가 없어요" in html  # 테스트에는 키가 없다
    res = auth_client.post(f"/agora/messages/{m.id}/send", data={"text": "고친 답이에요"}, follow_redirects=False)
    assert res.status_code == 303 and "msg=" in res.headers["location"]
    db.refresh(m)
    assert m.status == "sent" and m.reply == "고친 답이에요"
    assert "고친 답이에요" in auth_client.get("/agora?tab=log").text


def test_page_ignore_and_auto_toggle(auth_client, db, fake):
    m = _msg(db, "질문")
    inbox.process(db, m, FakeLLM(DRAFT), None, SETTINGS)
    auth_client.post(f"/agora/messages/{m.id}/ignore")
    db.refresh(m)
    assert m.status == "ignored" and fake.names() == ["CancelTask"]
    auth_client.post("/agora/auto")
    assert inbox.auto_reply_on(db)
    assert "자동 답장 켜짐" in auth_client.get("/agora/status").text


def test_tweet_from_public_entry_only(auth_client, db, fake, monkeypatch):
    from app.routers import agora as router

    monkeypatch.setattr(router, "make_llm", lambda s: FakeLLM("오늘 해결한 문제 🐰 CRLF 때문에 exec format error #docker"))
    private = _entry(db, "비공개", visibility="private")
    public = _entry(db, "CRLF 문제")
    res = auth_client.post(f"/entries/{private.id}/tweet", follow_redirects=False)
    assert "error=" in res.headers["location"]
    assert "트윗 초안 만들기" in auth_client.get(f"/entries/{public.id}").text
    assert "트윗 초안 만들기" not in auth_client.get(f"/entries/{private.id}").text
    auth_client.post(f"/entries/{public.id}/tweet")
    html = auth_client.get("/agora?tab=tweets").text
    assert "exec format error" in html
    from app.models import AgoraPost

    post = db.query(AgoraPost).one()
    auth_client.post(f"/agora/posts/{post.id}", data={"action": "post", "body": post.body + " 고침"})
    db.refresh(post)
    assert post.status == "posted" and post.tweet_id == "t_1" and post.body.endswith("고침")
    assert fake.calls[-1] == ("post_tweet", {"body": post.body})


def test_tweet_too_long_is_not_posted(auth_client, db, fake):
    from app.models import AgoraPost

    p = AgoraPost(body="짧은 글")
    db.add(p)
    db.commit()
    res = auth_client.post(f"/agora/posts/{p.id}", data={"action": "post", "body": "가" * 281}, follow_redirects=False)
    assert "error=" in res.headers["location"]
    db.refresh(p)
    assert p.status == "draft" and fake.calls == []
