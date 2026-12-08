"""이력서 초안(4-A): 기록 → 프로젝트 블록·불릿, 자동 저장, 순서·숨김·추가·삭제, 넣기/빼기, 내려받기."""

from app.models import ResumeItem, ResumeProject
from app.services import resume as rs

HX = {"HX-Request": "true"}


def entry(client, title, project="ticketOn", tags=("spring-boot", "jpa", "로그인"), **f):
    return client.post("/api/entries", json={"title": title, "project": project, "tags": list(tags),
                                             "status": "resolved", **f}).json()["id"]


def setup_records(client):
    a = entry(client, "취소한 회차가 계속 보임 (회차)", my_role="이슈 작성·처리 (ISS-2026-017). 취소 회차 제외·좌석 BLOCKED 적용",
              solution="사용자 회차 조회에서 취소 회차를 뺐다.")
    b = entry(client, "KOPIS API 무인증 실행", my_role="이슈 작성·처리 (ISS-2026-007). Admin 전용으로 매핑 변경")
    c = entry(client, "다른 팀원 문제", solution="팀원이 고침")  # 내 역할 없음 → 후보 아님
    d = entry(client, "RAG 깨진 글자", project="RAG 검색 대회", tags=("pdf",), solution="text_repair.py로 되돌렸다. 1,686곳 → 0")
    return a, b, c, d


def test_page_builds_draft_from_records(auth_client, db):
    a, b, c, d = setup_records(auth_client)
    page = auth_client.get("/interview/resume").text
    assert "📄 이력서 초안" in page and "프로젝트 경험" in page
    projects = {p.project: p for p in db.query(ResumeProject)}
    t, r = projects["ticketOn"], projects["RAG 검색 대회"]
    assert t.included and not r.included  # 내 역할이 적힌 기록이 있는 프로젝트만 처음부터 넣음
    assert [i.entry_id for i in t.items] == [a, b]  # 내 역할 없는 기록 c 는 제외
    assert t.items[0].text == "취소한 회차가 계속 보임 → 취소 회차 제외·좌석 BLOCKED 적용"
    assert t.tech == "jpa, spring-boot"  # 영문 기술 태그만
    assert f'href="/entries/{a}"' in page and "No." in page
    assert "이력서에 넣기" in page  # 넣지 않은 RAG 블록

    # 다시 열어도 중복으로 만들지 않음
    auth_client.get("/interview/resume")
    assert db.query(ResumeProject).count() == 2 and db.query(ResumeItem).count() == 2


def test_autosave_field_and_bullet_update_gaps(auth_client, db):
    setup_records(auth_client)
    auth_client.get("/interview/resume")
    p = db.query(ResumeProject).filter_by(project="ticketOn").one()
    res = auth_client.post(f"/interview/resume/projects/{p.id}/field", data={"name": "intro", "value": "공연 티켓 예매 플랫폼"}, headers=HX)
    assert res.text.lstrip().startswith("저장됨")
    assert f'id="rp-{p.id}-gaps" hx-swap-oob="true"' in res.text and 'id="resume-stats" hx-swap-oob="true"' in res.text
    assert auth_client.post(f"/interview/resume/projects/{p.id}/field", data={"name": "evil", "value": "x"}).status_code == 400

    it = p.items[0]
    res = auth_client.post(f"/interview/resume/items/{it.id}/text", data={"text": "취소 회차 노출 0건으로 차단"}, headers=HX)
    db.refresh(it)
    assert it.text == "취소 회차 노출 0건으로 차단"
    assert "결과 수치가 없어요" not in res.text  # 숫자가 생김


def test_move_hide_add_delete(auth_client, db):
    a, b, *_ = setup_records(auth_client)
    auth_client.get("/interview/resume")
    p = db.query(ResumeProject).filter_by(project="ticketOn").one()
    first, second = p.items

    res = auth_client.post(f"/interview/resume/items/{second.id}/move", data={"direction": -1}, headers=HX)
    assert res.text.index(f"/items/{second.id}/text") < res.text.index(f"/items/{first.id}/text")

    auth_client.post(f"/interview/resume/items/{first.id}/hide", headers=HX)
    db.refresh(first)
    assert first.hidden

    res = auth_client.post(f"/interview/resume/projects/{p.id}/items", data={"text": "직접 쓴 불릿"}, headers=HX)
    assert "직접 작성" in res.text
    own = db.query(ResumeItem).filter_by(text="직접 쓴 불릿").one()
    assert own.entry_id is None

    auth_client.delete(f"/interview/resume/items/{own.id}", headers=HX)
    assert db.query(ResumeItem).filter_by(text="직접 쓴 불릿").count() == 0

    md = auth_client.get("/interview/resume.md").text
    assert "### ticketOn" in md and "- **기술**: jpa, spring-boot" in md
    assert "KOPIS API 무인증 실행" in md and "취소한 회차" not in md  # 숨긴 불릿은 빠짐
    assert "RAG" not in md  # 넣지 않은 프로젝트는 빠짐


def test_include_toggle_and_refresh_candidates(auth_client, db):
    setup_records(auth_client)
    auth_client.get("/interview/resume")
    r = db.query(ResumeProject).filter_by(project="RAG 검색 대회").one()
    assert r.items == [] and "불릿 후보가 없어요" in " ".join(rs.gaps(db, r))

    res = auth_client.post(f"/interview/resume/projects/{r.id}/include", headers=HX)
    assert "이력서에서 빼기" in res.text and 'id="resume-stats" hx-swap-oob="true"' in res.text
    db.refresh(r)
    assert r.included

    # 새로 내 역할을 적은 기록은 '아직 안 넣은 근거 기록'으로 보이고, 불러오기로 더할 수 있음
    t = db.query(ResumeProject).filter_by(project="ticketOn").one()
    new_id = entry(auth_client, "1:1 문의 상세 이동 안 됨", my_role="고객센터 담당")
    page = auth_client.get("/interview/resume").text
    assert f"+ No.{new_id:03d}" in page
    res = auth_client.post(f"/interview/resume/projects/{t.id}/refresh", headers=HX)
    assert "근거 기록 1개를 불릿으로 더했어요." in res.text
    res = auth_client.post(f"/interview/resume/projects/{t.id}/refresh", headers=HX)
    assert "더할 근거 기록이 없어요." in res.text


def test_entry_from_other_project_rejected(auth_client, db):
    _, _, _, d = setup_records(auth_client)
    auth_client.get("/interview/resume")
    t = db.query(ResumeProject).filter_by(project="ticketOn").one()
    assert auth_client.post(f"/interview/resume/projects/{t.id}/items", data={"entry_id": d}).status_code == 400


def test_requires_login(client):
    assert client.get("/interview/resume", follow_redirects=False).status_code in (303, 307, 401)
