import re


def _seed(client, n, **extra):
    for i in range(n):
        res = client.post("/api/entries", json={"title": f"기록 {i + 1:02d}", **extra})
        assert res.status_code == 201


def _cards(html):
    return re.findall(r'<a class="title" href="/entries/(\d+)">', html)


def test_home_shows_latest_9_with_link_to_all(auth_client):
    _seed(auth_client, 13)
    html = auth_client.get("/").text
    assert len(_cards(html)) == 9
    assert "최근 기록" in html and "13건" in html
    assert 'href="/entries"' in html and "전체 기록 13건 보기" in html
    assert _cards(html)[0] == "13"  # 최근 수정순


def test_home_without_overflow_has_no_see_all(auth_client):
    _seed(auth_client, 3)
    html = auth_client.get("/").text
    assert len(_cards(html)) == 3 and "전체 기록 3건 보기" not in html


def test_home_search_links_to_full_results_with_same_filters(auth_client):
    _seed(auth_client, 12, project="ticketOn")
    html = auth_client.get("/", params={"q": "기록", "project": "ticketOn"}).text
    assert len(_cards(html)) == 9 and "결과 12건 모두 보기" in html
    assert 'href="/entries?q=%EA%B8%B0%EB%A1%9D&amp;project=ticketOn"' in html


def test_all_entries_paginates_by_21(auth_client):
    _seed(auth_client, 45)
    p1 = auth_client.get("/entries").text
    assert len(_cards(p1)) == 21 and "전체 기록" in p1 and "45건" in p1
    assert 'aria-current="page">1<' in p1 and 'href="/entries?page=3"' in p1
    p3 = auth_client.get("/entries", params={"page": 3}).text
    assert len(_cards(p3)) == 3
    assert not set(_cards(p1)) & set(_cards(p3))
    # 없는 페이지는 마지막 페이지로
    res = auth_client.get("/entries", params={"page": 99}, follow_redirects=False)
    assert res.status_code == 303 and res.headers["location"] == "/entries?page=3"


def test_all_entries_keeps_filters_in_page_links(auth_client):
    _seed(auth_client, 25, tags=["docker"])  # 21 + 4 → 2페이지
    html = auth_client.get("/entries", params={"tag": "docker"}).text
    assert "필터 결과" in html and 'href="/entries?tag=docker&amp;page=2"' in html


def test_htmx_search_on_all_page_returns_partial(auth_client):
    _seed(auth_client, 2)
    part = auth_client.get("/entries", params={"q": "01"}, headers={"HX-Request": "true"}).text
    assert "<html" not in part and _cards(part) == ["1"]
    full = auth_client.get("/entries").text
    assert 'hx-get="/entries"' in full and 'action="/entries"' in full


def test_debunny_peeks_on_home_and_reacts_to_search(auth_client):
    assert "첫 기록을 남겨 볼까?" in auth_client.get("/").text  # 기록이 없을 때
    _seed(auth_client, 2)
    home = auth_client.get("/").text
    assert 'id="peek"' in home and "오늘은 어떤 오류야?" in home
    part = auth_client.get("/", params={"q": "01"}, headers={"HX-Request": "true"}).text
    assert 'id="peek" hx-swap-oob="true"' in part and "찾았다! 1건이야" in part
    none = auth_client.get("/", params={"q": "없는말"}, headers={"HX-Request": "true"}).text
    assert "음… 기록이 없어" in none
    assert 'id="peek"' not in auth_client.get("/entries").text  # 전체 기록 페이지에는 없음
    assert 'id="peek"' not in auth_client.get("/entries", headers={"HX-Request": "true"}).text


def test_tag_and_project_links_go_to_full_list(auth_client):
    auth_client.post("/api/entries", json={"title": "a", "tags": ["docker"], "project": "Blog"})
    html = auth_client.get("/").text
    assert 'href="/entries?tag=docker"' in html and 'href="/entries?project=Blog"' in html
    assert 'href="/entries">기록</a>' in html
