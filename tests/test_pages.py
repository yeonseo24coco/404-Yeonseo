from datetime import UTC, datetime

from app.markdown_render import render_markdown
from app.templating import format_kst


def test_times_shown_in_kst():
    assert format_kst(datetime(2026, 12, 8, 16, 30, tzinfo=UTC)) == "2026-12-09 01:30"


def test_login_page_renders(client):
    res = client.get("/login")
    assert res.status_code == 200
    assert 'name="password"' in res.text


def test_create_view_edit_delete_via_forms(auth_client):
    res = auth_client.post(
        "/entries/new",
        data={
            "title": "폼으로 만든 기록",
            "symptom": "",
            "error_message": "TypeError: x is undefined",
            "environment": "",
            "cause": "",
            "solution": "```python\nprint('hi')\n```",
            "tags": "js, 런타임",
            "status": "unresolved",
            "visibility": "private",
        },
        follow_redirects=False,
    )
    assert res.status_code == 303
    detail_url = res.headers["location"]

    page = auth_client.get(detail_url)
    assert page.status_code == 200
    assert "폼으로 만든 기록" in page.text
    assert "TypeError: x is undefined" in page.text
    assert '>런타임</a>' in page.text
    assert '<span class="nb">print</span>' in page.text  # 코드 하이라이트

    edit = auth_client.get(detail_url + "/edit")
    assert 'name="tag_selected" value="런타임" checked' in edit.text
    assert 'name="tag_selected" value="js" checked' in edit.text

    res = auth_client.post(
        detail_url + "/edit",
        data={"title": "수정된 제목", "status": "resolved", "visibility": "private", "tags": "js"},
        follow_redirects=False,
    )
    assert res.status_code == 303
    page = auth_client.get(detail_url)
    assert "수정된 제목" in page.text and "해결" in page.text

    res = auth_client.post(detail_url + "/delete", follow_redirects=False)
    assert res.status_code == 303
    assert auth_client.get(detail_url).status_code == 404


def test_tag_dropdown_lists_existing_tags_and_accepts_new(auth_client):
    auth_client.post("/api/entries", json={"title": "a", "tags": ["docker", "postgres"]})
    auth_client.post("/api/entries", json={"title": "b", "tags": ["docker"]})
    page = auth_client.get("/entries/new").text
    # 많이 쓴 태그가 먼저, 체크 안 된 상태
    assert page.index('value="docker"') < page.index('value="postgres"')
    assert 'value="docker" >' in page or 'value="docker">' in page

    res = auth_client.post(
        "/entries/new",
        data={
            "title": "드롭다운 태그",
            "tag_selected": ["docker", "postgres"],
            "tag_new": "  New Tag, #윈도우 ",
        },
        follow_redirects=False,
    )
    assert res.status_code == 303
    entry_id = res.headers["location"].rsplit("/", 1)[1]
    assert auth_client.get(f"/api/entries/{entry_id}").json()["tags"] == ["docker", "new tag", "postgres", "윈도우"]


def test_form_error_keeps_new_tags_in_dropdown(auth_client):
    res = auth_client.post("/entries/new", data={"title": " ", "tag_new": "brand-new"})
    assert res.status_code == 400
    assert 'name="tag_selected" value="brand-new" checked' in res.text


def test_form_requires_title(auth_client):
    res = auth_client.post("/entries/new", data={"title": "  ", "error_message": "남겨둘 내용"})
    assert res.status_code == 400
    assert "제목을 입력하세요" in res.text
    assert "남겨둘 내용" in res.text  # 입력한 내용이 사라지지 않는다


def test_list_and_htmx_partial(auth_client):
    auth_client.post("/api/entries", json={"title": "Connection refused 오류", "tags": ["postgres"]})
    full = auth_client.get("/entries", params={"q": "refused"})
    assert full.status_code == 200
    assert "<html" in full.text and "<mark>refused</mark>" in full.text

    partial = auth_client.get("/entries", params={"q": "refused"}, headers={"HX-Request": "true"})
    assert "<html" not in partial.text
    assert "<mark>refused</mark>" in partial.text

    empty = auth_client.get("/entries", params={"q": "없는검색어"}, headers={"HX-Request": "true"})
    assert "기록이 없습니다" in empty.text


def test_markdown_preview_renders_without_saving(auth_client):
    res = auth_client.post(
        "/entries/preview",
        data={
            "title": "미리보기 제목",
            "solution": "**굵게**\n\n```python\nprint('hi')\n```",
            "error_message": "<b>raw</b> error",
            "links": "문서 | https://docs.example.com\njavascript:alert(1)",
        },
        headers={"HX-Request": "true"},
    )
    assert res.status_code == 200
    html = res.text
    assert "<html" not in html and "아직 저장 안 됨" in html
    assert "<strong>굵게</strong>" in html
    assert '<span class="nb">print</span>' in html
    assert "&lt;b&gt;raw&lt;/b&gt; error" in html  # 오류 메시지는 글자 그대로
    assert 'href="https://docs.example.com"' in html
    assert "javascript:" not in html.split("링크로 읽을 수 없는 줄")[0]
    assert auth_client.get("/api/entries").json()["total"] == 0


def test_markdown_preview_empty_and_requires_login(auth_client, client):
    assert "아직 내용이 없어요" in auth_client.post("/entries/preview", data={"title": "x"}).text
    auth_client.cookies.clear()
    assert auth_client.post("/entries/preview", data={}, follow_redirects=False).status_code == 303


def test_form_has_preview_button(auth_client):
    assert 'hx-post="/entries/preview"' in auth_client.get("/entries/new").text


def test_htmx_request_without_login_gets_hx_redirect(client):
    res = client.get("/", headers={"HX-Request": "true"}, follow_redirects=False)
    assert res.headers.get("HX-Redirect", "").startswith("/login")


def test_markdown_blocks_raw_html_and_js_links():
    html = render_markdown('<script>alert(1)</script>\n\n[click](javascript:alert(1))\n\n<img src=x onerror=alert(1)>')
    assert "<script>" not in html
    assert "&lt;script&gt;" in html  # 원시 HTML은 글자로만 보인다
    assert "href=" not in html  # javascript: 링크는 링크로 만들어지지 않는다
    assert "<img" not in html


def test_markdown_keeps_normal_links():
    html = render_markdown("[문서](https://example.com/a)")
    assert 'href="https://example.com/a"' in html
    assert 'rel="noopener noreferrer"' in html
