"""질문 답변 노트: 질문 목록, 답 자동 저장(HTMX 부분 응답), 상태, 추가·수정·삭제, 내려받기."""

from app.models import InterviewQuestion
from app.services import questions as qs

HX = {"HX-Request": "true"}


def add(db, question="트랜잭션에 대해 설명해주세요.", category="tech", **kw):
    return qs.create(db, category, question, **kw)


def test_page_lists_questions_tech_first(auth_client, db):
    add(db, "왜 백엔드를 선택했나요?", "personal", sort_order=1)
    add(db, "객체지향에 대해서 설명해보세요.", "tech", topic="Java", note="꼬리질문: SOLID", sort_order=2)
    page = auth_client.get("/interview/questions").text
    assert page.index("객체지향") < page.index("왜 백엔드를")
    assert "💡 꼬리질문: SOLID" in page and "질문 답변 노트" in page
    assert "0</b> / 2 완료" in page


def test_filter_returns_only_the_list_for_htmx(auth_client, db):
    add(db, "객체지향?", "tech")
    add(db, "장단점은?", "personal")
    res = auth_client.get("/interview/questions?cat=personal", headers={**HX, "HX-Target": "q-list"})
    assert "장단점은?" in res.text and "객체지향?" not in res.text
    assert "<html" not in res.text  # 목록 조각만
    full = auth_client.get("/interview/questions?cat=personal").text
    assert "<html" in full


def test_autosave_updates_status_preview_and_progress(auth_client, db):
    q = add(db)
    res = auth_client.post(f"/interview/questions/{q.id}/answer", data={"answer": "쪼갤 수 없는 작업 단위입니다."}, headers=HX)
    assert res.status_code == 200
    body = res.text
    assert body.lstrip().startswith("저장됨")
    assert f'id="q-{q.id}-pill" hx-swap-oob="true">작성 중' in body
    assert "쪼갤 수 없는 작업 단위입니다." in body  # 접힌 카드의 미리보기
    assert 'id="q-progress" hx-swap-oob="true"' in body
    db.refresh(q)
    assert q.status == "draft" and q.answer == "쪼갤 수 없는 작업 단위입니다."

    auth_client.post(f"/interview/questions/{q.id}/answer", data={"answer": "  "}, headers=HX)
    db.refresh(q)
    assert q.status == "todo"


def test_done_needs_an_answer_and_saves_pending_text(auth_client, db):
    q = add(db)
    res = auth_client.post(f"/interview/questions/{q.id}/status", data={"state": "done"}, headers=HX)
    assert "답을 쓴 뒤에 완료로 표시할 수 있어요." in res.text
    db.refresh(q)
    assert q.status == "todo"

    # 자동 저장 전에 바로 '완료'를 눌러도 마지막 글이 함께 저장됨
    res = auth_client.post(f"/interview/questions/{q.id}/status", data={"state": "done", "answer": "ACID를 보장"}, headers=HX)
    db.refresh(q)
    assert q.status == "done" and q.answer == "ACID를 보장"
    assert f'id="q-{q.id}"' in res.text and "다시 다듬기" in res.text
    assert "1</b> / 1 완료" in res.text

    auth_client.post(f"/interview/questions/{q.id}/status", data={"state": "draft"}, headers=HX)
    db.refresh(q)
    assert q.status == "draft"


def test_add_edit_delete(auth_client, db):
    res = auth_client.post("/interview/questions", data={"question": "  ", "category": "tech"}, headers=HX)
    assert "질문을 입력해 주세요." in res.text

    res = auth_client.post("/interview/questions", data={"question": "Spring Security 필터 체인?", "category": "tech",
                                                         "topic": "Spring", "note": "인증·인가 순서"}, headers=HX)
    assert "Spring Security 필터 체인?" in res.text and 'hx-swap-oob="delete"' in res.text
    q = db.query(InterviewQuestion).one()
    assert q.source == "직접 추가" and q.topic == "Spring"

    res = auth_client.post(f"/interview/questions/{q.id}/edit",
                           data={"question": "필터 체인 순서는?", "topic": "Security", "note": "", "category": "tech"}, headers=HX)
    db.refresh(q)
    assert q.question == "필터 체인 순서는?" and "필터 체인 순서는?" in res.text

    res = auth_client.delete(f"/interview/questions/{q.id}", headers=HX)
    assert res.status_code == 200 and 'id="q-progress"' in res.text
    assert db.query(InterviewQuestion).count() == 0
    assert auth_client.delete(f"/interview/questions/{q.id}").status_code == 404


def test_search_and_markdown_download(auth_client, db):
    q = add(db, "인덱스란?", topic="DB", note="부작용도 말하기")
    qs.save_answer(db, q, "조회를 빠르게 하는 자료구조")
    add(db, "5년 후 모습은?", "personal")
    res = auth_client.get("/interview/questions?q=자료구조", headers={**HX, "HX-Target": "q-list"})
    assert "인덱스란?" in res.text and "5년 후" not in res.text

    md = auth_client.get("/interview/questions.md")
    assert md.headers["content-type"].startswith("text/markdown")
    text = md.text
    assert "## 기술 질문" in text and "### Q1. 인덱스란? `DB` (작성 중)" in text
    assert "> 메모: 부작용도 말하기" in text and "조회를 빠르게 하는 자료구조" in text
    assert "_(아직 답을 쓰지 않았어요)_" in text


def test_requires_login(client):
    assert client.get("/interview/questions", follow_redirects=False).status_code in (303, 307, 401)
    assert client.post("/interview/questions/1/answer", data={"answer": "x"}, follow_redirects=False).status_code in (303, 307, 401)
