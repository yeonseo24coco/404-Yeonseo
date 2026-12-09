"""문제해결 방식: 만들기·고치기·삭제, 근거 기록 붙이기/떼기, '누가 찾았나', 기록 화면 연결, 내려받기."""

from app.models import Approach, Entry

HX = {"HX-Request": "true"}


def entry(client, title, project="ticketOn"):
    return client.post("/api/entries", json={"title": title, "project": project, "status": "resolved"}).json()["id"]


def make(client, title="막는 건 서버에서 한 번 더", **f):
    data = {"title": title, "category": "guard", "definition": "화면에서 막은 것도 서버에서 다시 검사한다.",
            "steps": "API를 직접 호출해 본다\n\n뚫리면 서버에 검사를 넣는다\n", "result": "", **f}
    res = client.post("/approaches/new", data=data, follow_redirects=False)
    assert res.status_code == 303, res.text
    return int(res.headers["location"].split("=")[1])


def test_empty_page_and_nav(auth_client):
    page = auth_client.get("/approaches").text
    assert "아직 정리한 방식이 없어요" in page
    assert 'href="/approaches">문제해결 방식</a>' in page


def test_create_validates_and_shows_detail(auth_client, db):
    res = auth_client.post("/approaches/new", data={"title": "  ", "category": "guard"})
    assert res.status_code == 400 and "방식 이름을 적어 주세요" in res.text

    aid = make(auth_client)
    a = db.get(Approach, aid)
    assert a.category == "guard" and a.step_list == ["API를 직접 호출해 본다", "뚫리면 서버에 검사를 넣는다"]
    page = auth_client.get(f"/approaches?id={aid}").text
    assert "막는 건 서버에서 한 번 더" in page and "보안 · 데이터" in page
    assert "<li>뚫리면 서버에 검사를 넣는다</li>" in page
    assert "숫자로 말할 수 있는 결과를 적어 보세요" in page  # 결과 칸이 비어 있음

    # 잘못된 분류는 기본값으로
    bid = make(auth_client, "다른 방식", category="evil")
    assert db.get(Approach, bid).category == "build"


def test_link_discovery_kpi_and_unlink(auth_client, db):
    e1, e2, e3 = entry(auth_client, "KOPIS 수집 API 무인증"), entry(auth_client, "인증번호 횟수 제한 없음"), entry(auth_client, "입력란 문자")
    aid = make(auth_client)

    found = auth_client.get(f"/approaches/{aid}/find", params={"q": f"No.{e2}"}).text
    assert "인증번호 횟수 제한 없음" in found and "KOPIS" not in found
    found = auth_client.get(f"/approaches/{aid}/find", params={"q": "KOPIS"}).text
    assert "KOPIS 수집 API 무인증" in found

    for e in (e1, e2, e3):
        res = auth_client.post(f"/approaches/{aid}/entries", data={"entry_id": e}, headers=HX)
        assert res.status_code == 200 and 'class="ap-page"' in res.text
    # 두 번 붙여도 하나
    auth_client.post(f"/approaches/{aid}/entries", data={"entry_id": e1})
    db.expire_all()
    assert [x.id for x in db.get(Approach, aid).entries] == [e1, e2, e3]
    # 이미 붙인 기록은 찾기에서 빠짐
    assert "KOPIS" not in auth_client.get(f"/approaches/{aid}/find", params={"q": "KOPIS"}).text
    assert auth_client.post(f"/approaches/{aid}/entries", data={"entry_id": 9999}).status_code == 400

    auth_client.post(f"/entries/{e1}/discovery", data={"value": "self", "approach_id": aid}, headers=HX)
    auth_client.post(f"/entries/{e2}/discovery", data={"value": "self", "approach_id": aid}, headers=HX)
    res = auth_client.post(f"/entries/{e3}/discovery", data={"value": "requested", "approach_id": aid}, headers=HX)
    assert "67%" in res.text and "근거 기록 3건 중 2건" in res.text
    assert "<b>2</b> / 3건" in res.text
    assert auth_client.post(f"/entries/{e3}/discovery", data={"value": "evil"}).status_code == 400

    # STAR 답변은 '내가 먼저 발견'한 첫 근거로
    assert f'href="/interview/cards/{e1}/edit"' in res.text

    res = auth_client.post(f"/approaches/{aid}/entries/{e1}/delete", headers=HX)
    assert "50%" in res.text and "근거 기록 2건 중 1건" in res.text
    db.expire_all()
    assert db.get(Entry, e1) is not None  # 기록 자체는 그대로


def test_entry_page_box(auth_client, db):
    e = entry(auth_client, "회차 없는 공연 노출")
    aid = make(auth_client)
    page = auth_client.get(f"/entries/{e}").text
    assert 'id="entry-approaches"' in page and "+ 방식 연결" in page

    res = auth_client.post(f"/entries/{e}/approaches", data={"approach_id": aid}, headers=HX)
    assert f'href="/approaches?id={aid}"' in res.text and "+ 방식 연결" not in res.text

    res = auth_client.post(f"/entries/{e}/discovery", data={"value": "incident"}, headers=HX)
    assert 'class="on"' in res.text and res.text.lstrip().startswith('<section class="entry-approaches"')
    db.expire_all()
    assert db.get(Entry, e).discovery == "incident"

    auth_client.post(f"/entries/{e}/approaches/{aid}/delete", headers=HX)
    db.expire_all()
    assert db.get(Approach, aid).entries == []


def test_new_from_entry_links_it(auth_client, db):
    e = entry(auth_client, "스키마 불일치")
    form = auth_client.get(f"/approaches/new?entry={e}").text
    assert f'name="entry" value="{e}"' in form
    aid = make(auth_client, "엔티티와 DB 스키마부터 맞춰 본다", category="build", entry=str(e))
    assert [x.id for x in db.get(Approach, aid).entries] == [e]


def test_edit_delete_and_markdown(auth_client, db):
    e = entry(auth_client, "수집 API 무인증")
    aid = make(auth_client, entry=str(e))
    auth_client.post(f"/entries/{e}/discovery", data={"value": "self"})
    res = auth_client.post(f"/approaches/{aid}/edit", data={"title": "서버에서 한 번 더", "category": "define",
                                                          "result": "열린 API 1곳 차단"}, follow_redirects=False)
    assert res.status_code == 303
    md = auth_client.get("/approaches.md")
    assert md.headers["content-type"].startswith("text/markdown")
    assert "## 문제 정의 · 소통" in md.text and "### 서버에서 한 번 더" in md.text
    assert "- 결과: 열린 API 1곳 차단" in md.text and f"No.{e:03d} 수집 API 무인증 (내가 먼저 발견)" in md.text
    assert "100%" in md.text

    auth_client.post(f"/approaches/{aid}/delete")
    db.expire_all()
    assert db.get(Approach, aid) is None and db.get(Entry, e) is not None


def test_deleting_entry_removes_link(auth_client, db):
    e = entry(auth_client, "지울 기록")
    aid = make(auth_client, entry=str(e))
    assert auth_client.delete(f"/api/entries/{e}").status_code in (200, 204)
    db.expire_all()
    assert db.get(Approach, aid).entries == []


def test_overview_shows_summary_cards(auth_client):
    e = entry(auth_client, "수집 API 무인증")
    aid = make(auth_client, entry=str(e), result="열린 API 1곳 차단")
    make(auth_client, "엔티티와 DB 스키마부터 맞춰 본다", category="build")
    auth_client.post(f"/entries/{e}/discovery", data={"value": "self"})
    page = auth_client.get("/approaches").text
    assert page.count('class="ap-card"') == 2 and "자세히 →" in page
    assert f'href="/approaches?id={aid}"' in page and "열린 API 1곳 차단" in page
    assert "<b>내가 먼저 1</b>" in page and "100%" in page
    assert "어떻게" not in page  # 단계·근거 표는 상세에서만
    detail = auth_client.get(f"/approaches?id={aid}").text
    assert "← 요약으로" in detail and "근거 기록" in detail

