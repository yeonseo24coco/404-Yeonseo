import io
import zipfile
from datetime import datetime

from app.cli import export_markdown
from app.importer import apply_import, collect_files, format_report, plan_import
from app.services.markdown_io import parse_markdown
from app.templating import KST

FULL_ENTRY = {
    "title": "docker compose up 시 5432 포트 충돌",
    "project": "404-yeonseo",
    "symptom": "DB 컨테이너가 **바로 종료**됨",
    "error_message": "bind: address already in use\n```\n백틱이 들어간 로그\n```",
    "environment": "Windows 11",
    "cause": "로컬 PostgreSQL이 5432 사용 중",
    "solution": "포트 변경\n\n```yaml\nports:\n  - \"5433:5432\"\n```",
    "status": "resolved",
    "tags": ["docker", "postgres"],
    "links": [{"url": "https://docs.docker.com/compose/", "title": "Compose 문서"}],
}

FIELDS = ("title", "project", "symptom", "error_message", "environment", "cause", "solution", "status", "tags", "links")


def test_created_at_kept_on_create_ignored_on_update(auth_client):
    created = auth_client.post(
        "/api/entries", json={"title": "옛 메모", "created_at": "2024-05-01T09:00:00+09:00"}
    ).json()
    assert created["created_at"].startswith("2024-05-01T00:00:00")  # UTC로 저장
    updated = auth_client.put(
        f"/api/entries/{created['id']}", json={"title": "옛 메모", "created_at": "2020-01-01T00:00:00Z"}
    ).json()
    assert updated["created_at"] == created["created_at"]


def test_export_then_reimport_round_trip(auth_client, tmp_path):
    original = auth_client.post("/api/entries", json=FULL_ENTRY).json()
    auth_client.post("/api/entries", json={"title": "제목만 있는 기록"})

    count = export_markdown(tmp_path)
    assert count == 2
    files = sorted(tmp_path.glob("*.md"))
    assert files[0].name == "0001-docker-compose-up-시-5432-포트-충돌.md"

    parsed = parse_markdown(files[0].read_text(encoding="utf-8"), fallback_title="x")
    payload = parsed.to_payload()
    for key in FIELDS:
        assert payload[key] == original[key], key
    assert parsed.created_at == datetime.fromisoformat(original["created_at"]).astimezone(KST).replace(microsecond=0)
    assert parsed.unmatched_sections == []


def test_import_dry_run_then_apply(auth_client, tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.md").write_text("# 첫 메모\n\n## 해결\n재시작", encoding="utf-8")
    (tmp_path / "sub" / "b.md").write_text("두 번째 메모 본문", encoding="utf-8")
    (tmp_path / "ignore.txt").write_text("무시", encoding="utf-8")
    auth_client.post("/api/entries", json={"title": "첫 메모"})  # 이미 있는 제목

    files = collect_files([tmp_path])
    assert [f.name for f in files] == ["a.md", "b.md"]

    report = plan_import(auth_client, files, extra_tags=["imported"])
    assert [i.action for i in report.items] == ["skip", "create"]
    assert auth_client.get("/api/entries").json()["total"] == 1  # 미리보기는 등록하지 않음
    text = format_report(report, applied=False)
    assert "등록 예정 1건, 건너뜀 1건" in text and "--apply" in text

    apply_import(auth_client, report)
    created = report.items[1]
    assert created.action == "create" and created.entry_id
    entry = auth_client.get(f"/api/entries/{created.entry_id}").json()
    assert entry["title"] == "b"
    assert entry["symptom"] == "두 번째 메모 본문"
    assert entry["tags"] == ["imported"]
    assert entry["status"] == "unresolved"

    # 다시 돌려도 중복 등록되지 않는다
    again = plan_import(auth_client, files)
    assert [i.action for i in again.items] == ["skip", "skip"]


def test_import_reports_api_errors(auth_client, tmp_path):
    (tmp_path / "bad.md").write_text("---\nstatus: resolved\nvisibility: public\n---\n# 정상\n", encoding="utf-8")
    report = plan_import(auth_client, collect_files([tmp_path]))
    report.items[0].parsed.title = ""  # API가 거절하도록 만든다
    apply_import(auth_client, report)
    assert report.items[0].action == "error"
    assert "등록 실패(422)" in report.items[0].reason


def test_export_zip_download(auth_client):
    auth_client.post("/api/entries", json=FULL_ENTRY)
    res = auth_client.get("/export.zip")
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/zip"
    assert "attachment" in res.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
        names = zf.namelist()
        assert names == ["404-yeonseo/0001-docker-compose-up-시-5432-포트-충돌.md"]
        assert "## 참고 링크" in zf.read(names[0]).decode("utf-8")


def test_export_zip_requires_login(client):
    assert client.get("/export.zip", follow_redirects=False).status_code == 303


def test_export_link_lives_on_records_page_not_header(auth_client):
    home = auth_client.get("/").text
    assert 'href="/export.zip"' not in home  # 헤더에서 잘못 누르지 않게 뺐다
    assert 'href="/export.zip"' in auth_client.get("/entries").text

