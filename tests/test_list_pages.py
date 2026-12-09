import re


def _seed(client, n, **extra):
    for i in range(n):
        res = client.post("/api/entries", json={"title": f"기록 {i + 1:02d}", **extra})
        assert res.status_code == 201


def _cards(html):
    return re.findall(r'<a class="title" href="/entries/(\d+)">', html)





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



def test_tag_and_project_links_go_to_full_list(auth_client):
    auth_client.post("/api/entries", json={"title": "a", "tags": ["docker"], "project": "Blog"})
    html = auth_client.get("/entries").text
    assert 'href="/entries?tag=docker"' in html and 'href="/entries?project=Blog"' in html
    assert 'href="/entries">기록</a>' in html
