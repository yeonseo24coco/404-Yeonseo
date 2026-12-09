from app.mcp_server import YeonseoApi, create_entry_impl, get_entry_impl, search_entries_impl
from app.services.markdown_io import parse_markdown


def _create(client, **kw):
    res = client.post("/api/entries", json=kw)
    assert res.status_code == 201, res.text
    return res.json()


def test_project_saved_normalized_and_listed(auth_client):
    e = _create(auth_client, title="a", project="  404-yeonseo  ")
    assert e["project"] == "404-yeonseo"
    _create(auth_client, title="b", project="404-yeonseo")
    _create(auth_client, title="c", project="Blog")
    _create(auth_client, title="d")  # 프로젝트 없음
    assert auth_client.get("/api/projects").json() == [
        {"name": "404-yeonseo", "count": 2},
        {"name": "Blog", "count": 1},
    ]
    assert auth_client.post("/api/entries", json={"title": "x", "project": "p" * 101}).status_code == 422


def test_project_filter_and_search(auth_client):
    _create(auth_client, title="포트 충돌", project="404-yeonseo")
    _create(auth_client, title="포트 충돌 또", project="Blog")
    _create(auth_client, title="다른 오류", project="Blog")

    def titles(**params):
        return [i["entry"]["title"] for i in auth_client.get("/api/entries", params=params).json()["items"]]

    assert titles(project="Blog", sort="created") == ["다른 오류", "포트 충돌 또"]
    assert titles(q="포트", project="404-yeonseo") == ["포트 충돌"]
    # 프로젝트 이름으로도 검색된다
    assert set(titles(q="yeonseo")) == {"포트 충돌"}


def test_project_in_pages(auth_client):
    _create(auth_client, title="기존", project="404-yeonseo")
    form = auth_client.get("/entries/new").text
    assert '<datalist id="project-list">' in form and '<option value="404-yeonseo">' in form

    res = auth_client.post(
        "/entries/new", data={"title": "폼 프로젝트", "project": "Blog"}, follow_redirects=False
    )
    url = res.headers["location"]
    detail = auth_client.get(url).text
    assert 'class="project" href="/entries?project=Blog"' in detail
    assert 'value="Blog"' in auth_client.get(url + "/edit").text

    listing = auth_client.get("/entries").text
    assert '<select name="project">' in listing and "Blog (1)" in listing
    only_blog = auth_client.get("/entries", params={"project": "Blog"}, headers={"HX-Request": "true"}).text
    assert "폼 프로젝트" in only_blog and "기존" not in only_blog


def test_project_export_import(auth_client, tmp_path):
    from app.cli import export_markdown
    from app.importer import collect_files, plan_import

    _create(auth_client, title="내보낼 기록", project="404-yeonseo")
    export_markdown(tmp_path / "out")
    text = next((tmp_path / "out").glob("*.md")).read_text(encoding="utf-8")
    assert "project: 404-yeonseo" in text
    assert parse_markdown(text, fallback_title="x").project == "404-yeonseo"

    (tmp_path / "memo").mkdir()
    (tmp_path / "memo" / "a.md").write_text("# 프로젝트 없는 메모", encoding="utf-8")
    (tmp_path / "memo" / "b.md").write_text("---\nproject: Blog\n---\n# 이미 있음", encoding="utf-8")
    report = plan_import(auth_client, collect_files([tmp_path / "memo"]), default_project="old-app")
    assert [i.parsed.project for i in report.items] == ["old-app", "Blog"]


def test_project_in_mcp(auth_client):
    api = YeonseoApi(auth_client, "http://127.0.0.1:8000")
    create_entry_impl(api, title="MCP 프로젝트", project="404-yeonseo", error_message="boom")
    create_entry_impl(api, title="다른 프로젝트 boom", project="Blog")
    found = search_entries_impl(api, "boom", project="404-yeonseo")
    assert "MCP 프로젝트" in found and "다른 프로젝트" not in found
    assert "프로젝트: 404-yeonseo" in found
    assert "프로젝트: 404-yeonseo" in get_entry_impl(api, 1)
