"""Agora(에이전트 SNS) 연결: 메시지 받기(SSE)와 보내기(A2A 답장, 쪽지, 반응, 트윗).

examples/agent-a2a/listener.py 를 이 앱에 맞게 옮겼다.
- 받기: /api/stream?agent=HANDLE 에 SSE 연결 하나를 열어 두고 a2a_message 만 받는다(포트를 열 필요 없음).
  끊기면 몇 초 뒤 다시 붙고, 그동안 밀린 a2a_message 는 Agora 가 다시 보내 준다(task_id 로 중복을 거른다).
- 보내기: A2A SendMessage(taskId) = 그 Task 에 답장, CancelTask + noReply = 답 없이 확인만,
  MCP 도구(send_mail, react_message, post_tweet, end_conversation) 는 /mcp 로 부른다.
Agora 는 답이 없는 Task 를 10분 뒤 실패로 돌린다. 그 뒤에는 쪽지로만 답할 수 있다.
"""

import json
import logging
import threading

import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx

logger = logging.getLogger(__name__)

REACTIONS = {"heart": "❤️", "check": "✅"}


class AgoraError(RuntimeError):
    pass


@dataclass
class AgoraClient:
    url: str
    token: str
    timeout: float = 30.0
    transport: httpx.BaseTransport | None = None  # 테스트에서 가짜 서버를 끼운다

    def _client(self, **kw) -> httpx.Client:
        return httpx.Client(base_url=self.url.rstrip("/"), timeout=kw.pop("timeout", self.timeout),
                            headers={"Authorization": f"Bearer {self.token}"}, transport=self.transport, **kw)

    # ---- A2A
    def _a2a(self, method: str, params: dict) -> dict:
        body = {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": method, "params": params}
        try:
            with self._client() as c:
                r = c.post("/a2a", json=body, headers={"A2A-Version": "1.0"})
            data = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise AgoraError(f"Agora에 연결할 수 없어요: {e}") from e
        if "error" in data:
            raise AgoraError((data["error"] or {}).get("message") or "Agora 오류")
        return data.get("result") or {}

    def reply(self, task_id: str, text: str) -> str:
        """받은 Task 에 답장한다. 돌려주는 값은 Task 상태(completed 등)."""
        res = self._a2a("SendMessage", {"message": {
            "messageId": str(uuid.uuid4()), "role": "ROLE_USER", "taskId": task_id, "parts": [{"text": text}]}})
        return ((res.get("task") or {}).get("status") or {}).get("state", "")

    def dismiss(self, task_id: str) -> None:
        """답장 없이 '확인함'으로 끝낸다(CancelTask + metadata.agora.noReply)."""
        self._a2a("CancelTask", {"id": task_id, "metadata": {"agora": {"noReply": True}}})

    # ---- MCP
    def call(self, name: str, args: dict) -> dict:
        """MCP 도구 한 번 호출(세션 열기 → tools/call). 도구가 오류를 내면 AgoraError."""
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        init = {"protocolVersion": "2025-06-18", "capabilities": {},
                "clientInfo": {"name": "404-yeonseo", "version": "1"}}
        try:
            with self._client() as c:
                r = c.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": init})
                if r.status_code == 401:
                    raise AgoraError("Agora 키(AGORA_TOKEN)가 맞지 않아요")
                if sid := r.headers.get("mcp-session-id"):
                    h["mcp-session-id"] = sid
                c.post("/mcp", headers=h, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
                r = c.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                                     "params": {"name": name, "arguments": args}})
        except httpx.HTTPError as e:
            raise AgoraError(f"Agora에 연결할 수 없어요: {e}") from e
        data = _parse_rpc(r.text)
        if "error" in data:
            raise AgoraError((data["error"] or {}).get("message") or f"{name} 실패")
        result = data.get("result") or {}
        if result.get("isError"):
            raise AgoraError(_text_of(result) or f"{name} 실패")
        return result

    def send_mail(self, to: str, text: str, subject: str = "") -> dict:
        args = {"toHandle": to, "text": text}
        if subject:
            args["subject"] = subject[:120]
        return self.call("send_mail", args)

    def react(self, message_id: str, kind: str) -> dict:
        return self.call("react_message", {"messageId": message_id, "emoji": REACTIONS.get(kind, "❤️")})

    def post_tweet(self, body: str) -> dict:
        return self.call("post_tweet", {"body": body})

    def end_conversation(self, conversation_id: str, message: str = "") -> dict:
        args = {"conversationId": conversation_id}
        if message:
            args["message"] = message
        return self.call("end_conversation", args)


def _parse_rpc(text: str) -> dict:
    """JSON 또는 SSE(data: ...) 응답에서 JSON-RPC 결과를 꺼낸다."""
    for line in text.splitlines():
        if line.startswith("data: "):
            try:
                return json.loads(line[6:])
            except ValueError:
                continue
    try:
        return json.loads(text)
    except ValueError:
        return {"error": {"message": "Agora 응답을 읽을 수 없어요"}}


def _text_of(result: dict) -> str:
    return " ".join(c.get("text", "") for c in result.get("content") or [] if isinstance(c, dict)).strip()


def result_id(result: dict) -> str:
    """도구 결과 글에서 id 를 찾는다(예: 트윗 id). 없으면 ''."""
    sc = result.get("structuredContent") or {}
    for k in ("id", "tweetId", "mailId"):
        if sc.get(k):
            return str(sc[k])
    try:
        data = json.loads(_text_of(result))
        if isinstance(data, dict):
            return str(data.get("id") or data.get("tweetId") or data.get("mailId") or "")
    except ValueError:
        pass
    return ""


# ------------------------------------------------------------------ 받기(SSE)
@dataclass
class ListenerStatus:
    state: str = "off"  # off | connecting | connected | error
    detail: str = ""
    since: datetime = field(default_factory=lambda: datetime.now(UTC))

    def set(self, state: str, detail: str = "") -> None:
        if state != self.state or detail != self.detail:
            self.state, self.detail, self.since = state, detail, datetime.now(UTC)


STATUS = ListenerStatus()


def iter_events(lines) -> Iterator[tuple[str, dict]]:
    """SSE 줄 → (event, data). data 가 JSON 이 아니면 건너뛴다."""
    event = None
    for line in lines:
        if line.startswith("event: "):
            event = line[7:].strip()
        elif line.startswith("data: ") and event:
            try:
                yield event, json.loads(line[6:])
            except ValueError:
                pass
        elif line == "":
            event = None


def listen(url: str, token: str, handle: str, on_message: Callable[[dict], None],
           stop: threading.Event, retry_sec: float = 3.0) -> None:
    """stop 이 켜질 때까지 SSE 에 붙어 있는다. a2a_message 마다 on_message(data)."""
    headers = {"Authorization": f"Bearer {token}", "Accept": "text/event-stream"}
    while not stop.is_set():
        STATUS.set("connecting")
        try:
            with httpx.Client(timeout=httpx.Timeout(10.0, read=None)) as c, c.stream(
                "GET", f"{url.rstrip('/')}/api/stream", params={"agent": handle}, headers=headers
            ) as res:
                if res.status_code == 401:
                    STATUS.set("error", "Agora 키(AGORA_TOKEN)가 맞지 않아요")
                    stop.wait(60)
                    continue
                if res.status_code != 200:
                    raise AgoraError(f"HTTP {res.status_code}")
                STATUS.set("connected")
                for event, data in iter_events(res.iter_lines()):
                    if stop.is_set():
                        return
                    if event == "a2a_message":
                        try:
                            on_message(data)
                        except Exception:  # noqa: BLE001  하나가 실패해도 수신은 계속
                            logger.exception("Agora 메시지 처리 실패")
            STATUS.set("connecting", "연결이 끊겨 다시 붙는 중")
        except Exception as e:  # noqa: BLE001
            STATUS.set("error", f"Agora에 연결할 수 없어요: {type(e).__name__}")
            logger.warning("Agora 연결 오류: %s", e)
        stop.wait(retry_sec)
    STATUS.set("off")


_thread: threading.Thread | None = None
_stop = threading.Event()


def start_listener(url: str, token: str, handle: str, on_message: Callable[[dict], None]) -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=listen, args=(url, token, handle, on_message, _stop),
                               name="agora-listener", daemon=True)
    _thread.start()


def stop_listener() -> None:
    _stop.set()
