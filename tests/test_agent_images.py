"""디버니 캡처로 초안 만들기: 업로드 → Claude에 이미지 블록 → 초안 → 저장 시 첨부."""

import base64
import json

from sqlalchemy import select

from app.agent.models import AgentDraft, AgentImage, AgentMessage
from tests.test_agent import chat, fake, reply, settings, text, tool  # noqa: F401  (fixtures)

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 32


def upload(client, *files):
    res = client.post("/api/agent/images", files=[("files", f) for f in files])
    return res


def test_upload_validates_type_size_and_count(auth_client):
    assert upload(auth_client, ("a.txt", b"hello", "text/plain")).status_code == 400
    big = PNG + b"\x00" * 3_750_000
    res = upload(auth_client, ("big.png", big, "image/png"))
    assert res.status_code == 400 and "3.7MB" in res.json()["detail"]
    res = upload(auth_client, *[(f"{i}.png", PNG, "image/png") for i in range(4)])
    assert res.status_code == 400
    ok = upload(auth_client, ("에러.png", PNG, "image/png"), ("b.webp", WEBP, "image/webp"))
    assert ok.status_code == 201
    first = ok.json()[0]
    assert first["name"] == "에러.png"
    img = auth_client.get(first["url"])
    assert img.status_code == 200 and img.content == PNG and img.headers["content-type"] == "image/png"


def test_images_need_login(client):
    assert client.post("/api/agent/images", files=[("files", ("a.png", PNG, "image/png"))]).status_code == 401


def test_image_is_sent_to_claude_but_stored_as_reference(auth_client, fake, db):
    ids = [x["id"] for x in upload(auth_client, ("a.png", PNG, "image/png")).json()]
    client = fake(reply(text("캡처를 읽었어요.")))
    events = chat(auth_client, "", image_ids=ids)
    assert events[-1]["type"] == "done"

    sent = client.calls[0]["messages"][0]["content"]
    assert sent[0] == {"type": "image", "source": {
        "type": "base64", "media_type": "image/png", "data": base64.standard_b64encode(PNG).decode()}}
    assert sent[1]["type"] == "text" and "캡처 1장" in sent[1]["text"]

    stored = db.scalar(select(AgentMessage)).content
    assert stored[0] == {"type": "image", "source": {"type": "agent_image", "id": ids[0]}}
    assert "base64" not in json.dumps(stored)
    assert db.get(AgentImage, ids[0]).conversation_id is not None

    # 다음 턴에도 같은 이미지가 같은 모양으로 다시 간다(append-only, 캐시 유지)
    client2 = fake(reply(text("네")))
    chat(auth_client, "계속", conversation_id=events[0]["id"])
    assert client2.calls[0]["messages"][0]["content"][0] == sent[0]

    # 패널 다시 열기: 사용자 말풍선에 캡처 id, 서버 안내 문구는 숨김
    item = auth_client.get("/api/agent/conversations/latest").json()["items"][0]
    assert item == {"role": "user", "text": "", "image_ids": ids}


def test_empty_message_without_image_is_rejected(auth_client, fake):
    fake()
    assert auth_client.post("/api/agent/chat", json={"message": "  "}).status_code == 422


def test_image_from_another_conversation_or_unknown_id_is_refused(auth_client, fake):
    fake(reply(text("x")))
    events = chat(auth_client, "없는 캡처", image_ids=[123456])
    assert events[-1]["type"] == "error"

    ids = [x["id"] for x in upload(auth_client, ("a.png", PNG, "image/png")).json()]
    fake(reply(text("a")), reply(text("b")))
    chat(auth_client, "첫 대화", image_ids=ids)
    events = chat(auth_client, "새 대화에 같은 캡처")
    conv2 = events[0]["id"]
    fake(reply(text("c")))
    events = chat(auth_client, "다른 대화의 캡처", conversation_id=conv2, image_ids=ids)
    assert events[-1]["type"] == "error" and "캡처" in events[-1]["message"]


def _draft_flow(auth_client, fake, attach_flag):
    ids = [x["id"] for x in upload(auth_client, ("err.png", PNG, "image/png")).json()]
    args = {"title": "MyBatis 바인딩 오류", "error_message": "Invalid bound statement (not found)",
            "cause": "spring.datasource.password=1111 이 보임"}
    if attach_flag is not None:
        args["attach_screenshots"] = attach_flag
    fake(reply(tool("t1", "draft_entry", args)), reply(text("초안을 만들었어요.")))
    events = chat(auth_client, "이 캡처로 기록 초안 만들어줘", image_ids=ids)
    return ids, next(e for e in events if e["type"] == "draft")["draft"]


def test_draft_carries_screenshot_and_save_attaches_it(auth_client, fake, db):
    ids, draft = _draft_flow(auth_client, fake, None)
    assert draft["image_ids"] == ids and draft["attach_images"] is True
    assert "1111" not in draft["cause"] and "password=***" in draft["cause"]  # 옮겨 적은 비밀값도 가림
    res = auth_client.post(f"/api/agent/drafts/{draft['id']}/save").json()
    assert res["attached"] == 1
    entry = auth_client.get(f"/api/entries/{res['entry_id']}").json()
    assert [a["original_name"] for a in entry["attachments"]] == ["err.png"]
    assert auth_client.get(entry["attachments"][0]["url"]).content == PNG


def test_model_can_turn_attachment_off_and_user_can_override(auth_client, fake, db):
    _, draft = _draft_flow(auth_client, fake, False)
    assert draft["attach_images"] is False
    res = auth_client.post(f"/api/agent/drafts/{draft['id']}/save").json()
    assert res["attached"] == 0

    _, draft = _draft_flow(auth_client, fake, False)
    res = auth_client.post(f"/api/agent/drafts/{draft['id']}/save?attach_images=true").json()
    assert res["attached"] == 1


def test_edit_and_save_form_lists_and_attaches_checked_screenshots(auth_client, fake, db):
    ids, draft = _draft_flow(auth_client, fake, None)
    page = auth_client.get(f"/entries/new?draft={draft['id']}").text
    assert f'src="/api/agent/images/{ids[0]}"' in page and 'name="draft_image"' in page

    res = auth_client.post("/entries/new", data={
        "title": "고친 제목", "status": "resolved", "visibility": "private",
        "draft_id": str(draft["id"]), "draft_image": str(ids[0]),
    }, follow_redirects=False)
    assert res.status_code == 303
    entry_id = int(res.headers["location"].rsplit("/", 1)[1])
    assert len(auth_client.get(f"/api/entries/{entry_id}").json()["attachments"]) == 1
    assert db.get(AgentDraft, draft["id"]).status == "saved"
