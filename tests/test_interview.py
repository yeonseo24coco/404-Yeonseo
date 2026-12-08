"""면접 노트 4-A (LLM 없음)."""

from app.models import Entry
from app.services.interview import auto_star, card_view, summary_markdown

CSRF = {
    "title": "403 CSRF_TOKEN_INVALID로 변경 요청 실패",
    "project": "ticketOn",
    "symptom": "로그인 후 공연 등록 같은 **변경 요청**이 모두 403으로 거절됐다.",
    "error_message": "403 Forbidden\nCSRF_TOKEN_INVALID",
    "cause": "기본 CSRF 전략이 응답마다 `XSRF-TOKEN` 쿠키를 지웠다.",
    "solution": "- `NullAuthenticatedSessionStrategy`로 바꿨다.\n\n출처: 발표 자료",
    "lessons": "프레임워크 기본 동작을 알아야 원인이 보인다.",
    "status": "resolved",
    "tags": ["spring-security", "csrf"],
}


def _create(client, **kw):
    res = client.post("/api/entries", json=kw)
    assert res.status_code == 201, res.text
    return res.json()["id"]


def _star(client, entry_id):
    res = client.post(f"/entries/{entry_id}/star", data={"next": "/interview"}, follow_redirects=False)
    assert res.status_code == 303


def test_auto_star_uses_only_record_content(auth_client, db):
    eid = _create(auth_client, **CSRF)
    star = auto_star(db.get(Entry, eid))
    assert star["situation"].startswith("ticketOn 프로젝트에서 로그인 후") and "**" not in star["situation"]
    assert star["task"] == "'403 Forbidden' 오류의 원인을 찾아 해결해야 했습니다."
    assert "원인은 기본 CSRF 전략이" in star["action"] and "NullAuthenticatedSessionStrategy" in star["action"]
    assert "출처" not in star["action"] and "`" not in star["action"]
    assert star["result"].startswith("문제를 해결했습니다.") and "기본 동작" in star["result"]


def test_code_blocks_are_left_out_of_spoken_draft(auth_client, db):
    eid = _create(auth_client, title="t", solution="포트를 바꿨다.\n\n```yaml\nports:\n  - \"5433:5432\"\n```")
    action = auto_star(db.get(Entry, eid))["action"]
    assert action == "포트를 바꿨다." and "ports" not in action


def test_issue_meta_lines_are_skipped_in_situation(auth_client, db):
    eid = _create(auth_client, title="t", symptom="- 이슈: ISS-1 · TC: x\n- 도메인: y\n\n서버가 안 뜬다.")
    assert auto_star(db.get(Entry, eid))["situation"] == "서버가 안 뜬다."


def test_gaps_and_state(auth_client, db):
    eid = _create(auth_client, **CSRF)
    v = card_view(db, db.get(Entry, eid))
    assert v.state == "none"
    assert any("내 역할" in g for g in v.gaps) and any("숫자" in g for g in v.gaps)
    assert any("시도한 것" in g for g in v.gaps) and not any("배운 점" in g for g in v.gaps)
    assert 5 < v.seconds < 90


def test_star_toggle_and_interview_page(auth_client):
    eid = _create(auth_client, **CSRF)
    page = auth_client.get(f"/entries/{eid}").text
    assert "☆ 면접용으로" in page
    _star(auth_client, eid)
    assert auth_client.get(f"/api/entries/{eid}").json()["starred"] is True
    assert "★ 대표 사례" in auth_client.get(f"/entries/{eid}").text

    iv = auth_client.get("/interview").text
    assert "면접 노트" in iv and "ticketOn 1" in iv
    assert "403 CSRF_TOKEN_INVALID로 변경 요청 실패" in iv and "자동 초안" in iv
    assert "내 역할이 비어 있어요" in iv and "1분 답변 스크립트" in iv
    _star(auth_client, eid)  # 다시 누르면 해제
    assert auth_client.get(f"/api/entries/{eid}").json()["starred"] is False


def test_edit_card_saves_only_changed_fields_and_role(auth_client, db):
    eid = _create(auth_client, **CSRF)
    _star(auth_client, eid)
    form = auth_client.get(f"/interview/cards/{eid}/edit").text
    auto = auto_star(db.get(Entry, eid))
    assert auto["action"] in form  # 자동 초안이 채워져 있음

    res = auth_client.post(f"/interview/cards/{eid}/edit", data={
        "situation": auto["situation"], "task": auto["task"], "action": "제가 쿠키 삭제를 직접 확인했습니다.",
        "result": auto["result"], "impact": "403 오류 0건", "my_role": "원인 특정과 서버 설정",
    }, follow_redirects=False)
    assert res.status_code == 303
    db.expire_all()
    v = card_view(db, db.get(Entry, eid))
    assert v.edited == {"situation": False, "task": False, "action": True, "result": False}
    assert v.star["action"] == "제가 쿠키 삭제를 직접 확인했습니다."
    assert v.impact == "403 오류 0건" and v.entry.my_role == "원인 특정과 서버 설정"
    assert v.state == "wip"
    assert "제 역할은 이랬습니다. 원인 특정과 서버 설정" in v.script and "결과적으로 403 오류 0건" in v.script


def test_card_done_when_all_written(auth_client, db):
    eid = _create(auth_client, **CSRF)
    auth_client.post(f"/interview/cards/{eid}/edit", data={
        "situation": "S", "task": "T", "action": "A", "result": "R", "impact": "0건", "my_role": "전부",
    })
    db.expire_all()
    assert card_view(db, db.get(Entry, eid)).state == "done"


def test_practice_count(auth_client, db):
    eid = _create(auth_client, **CSRF)
    _star(auth_client, eid)
    for _ in range(2):
        res = auth_client.post(f"/interview/cards/{eid}/practice", data={"next": f"/interview?entry={eid}"},
                               follow_redirects=False)
        assert res.headers["location"] == f"/interview?entry={eid}"
    db.expire_all()
    v = card_view(db, db.get(Entry, eid))
    assert v.practice_count == 2 and v.stale is False
    assert "연습 2회" in auth_client.get("/interview").text


def test_keyword_map_and_missing_topics(auth_client):
    _create(auth_client, **CSRF)
    iv = auth_client.get("/interview").text
    assert 'href="/entries?tag=csrf"' in iv
    assert "비어 있음: 테스트 코드" in iv and "비어 있음: 보안" not in iv  # csrf → 보안 있음


def test_candidates_prefer_rich_records(auth_client):
    _create(auth_client, title="빈약한 기록")
    rich = _create(auth_client, **CSRF, attempts="가설 A → 아님")
    iv = auth_client.get("/interview").text
    assert iv.index(f"No.{rich:03d}") < iv.index("빈약한 기록")
    assert "☆ 대표 사례로" in iv


def test_summary_markdown_and_pages(auth_client, db):
    eid = _create(auth_client, **CSRF)
    _star(auth_client, eid)
    md = summary_markdown(db)
    assert md.startswith("# 면접 노트 한 장 요약") and "## ticketOn" in md
    assert "- **내 역할**: (비어 있음)" in md and "1분 스크립트" in md
    html = auth_client.get("/interview/summary").text
    assert "인쇄 / PDF로 저장" in html and "data-chat-panel" not in html
    res = auth_client.get("/interview/summary.md")
    assert res.headers["content-type"].startswith("text/markdown") and "attachment" in res.headers["content-disposition"]


def test_empty_state_and_login_required(auth_client, client):
    page = auth_client.get("/interview").text
    assert "대표 사례를 고르면 여기에 STAR 카드가 나와요" in page
    auth_client.cookies.clear()
    assert auth_client.get("/interview", follow_redirects=False).status_code == 303
