import pytest

from app.services.links import parse_link_line, parse_links_text


@pytest.mark.parametrize(
    "line, expected",
    [
        ("https://example.com/a", ("", "https://example.com/a")),
        ("SO 답변 | https://stackoverflow.com/a/1", ("SO 답변", "https://stackoverflow.com/a/1")),
        ("[공식 문서](https://docs.example.com/x)", ("공식 문서", "https://docs.example.com/x")),
        ("- [문서](https://d.example.com) 설명은 무시", ("문서", "https://d.example.com")),
        ("* 참고: https://example.com/b.", ("참고", "https://example.com/b")),
        ("링크 아님", None),
        ("javascript:alert(1)", None),
    ],
)
def test_parse_link_line(line, expected):
    assert parse_link_line(line) == expected


def test_parse_links_text_reports_bad_lines():
    links, bad = parse_links_text("https://a.example.com\n\n이건 링크가 아님\n")
    assert links == [{"title": "", "url": "https://a.example.com"}]
    assert bad == ["이건 링크가 아님"]


def test_api_links_create_update(auth_client):
    created = auth_client.post(
        "/api/entries",
        json={
            "title": "링크 테스트",
            "links": [
                {"url": "https://b.example.com", "title": "B"},
                {"url": "https://a.example.com"},
                {"url": "https://b.example.com", "title": "중복"},
            ],
        },
    ).json()
    assert created["links"] == [
        {"url": "https://b.example.com", "title": "B"},
        {"url": "https://a.example.com", "title": ""},
    ]
    updated = auth_client.put(
        f"/api/entries/{created['id']}",
        json={"title": "링크 테스트", "links": [{"url": "https://c.example.com", "title": "C"}]},
    ).json()
    assert updated["links"] == [{"url": "https://c.example.com", "title": "C"}]


@pytest.mark.parametrize("url", ["javascript:alert(1)", "ftp://x.example.com", "http://a b"])
def test_api_rejects_unsafe_links(auth_client, url):
    res = auth_client.post("/api/entries", json={"title": "x", "links": [{"url": url}]})
    assert res.status_code == 422


def test_form_links_round_trip(auth_client):
    res = auth_client.post(
        "/entries/new",
        data={"title": "폼 링크", "links": "문서 | https://docs.example.com\nhttps://so.example.com/q/1"},
        follow_redirects=False,
    )
    assert res.status_code == 303
    url = res.headers["location"]
    page = auth_client.get(url).text
    assert 'href="https://docs.example.com"' in page and ">문서</a>" in page
    assert 'rel="noopener noreferrer"' in page
    edit = auth_client.get(url + "/edit").text
    assert "문서 | https://docs.example.com\nhttps://so.example.com/q/1" in edit


def test_form_rejects_unreadable_link_line(auth_client):
    res = auth_client.post("/entries/new", data={"title": "x", "links": "그냥 글자"})
    assert res.status_code == 400
    assert "참고 링크를 읽을 수 없는 줄" in res.text
