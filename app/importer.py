"""기존 Markdown 메모를 API를 통해 일괄 등록한다.

계획서 원칙대로 DB에 직접 쓰지 않고 FastAPI 앱의 API(/api/entries)를 거친다.
기본은 미리보기(dry-run)이고, --apply를 줘야 실제로 등록한다.
"""

from dataclasses import dataclass, field
from pathlib import Path

import httpx

from app.services.markdown_io import ParsedEntry, parse_markdown_file
from app.templating import KST

PAGE_SIZE = 200


@dataclass
class ImportItem:
    path: Path
    parsed: ParsedEntry | None = None
    action: str = "create"  # create | skip | error
    reason: str = ""
    entry_id: int | None = None


@dataclass
class ImportReport:
    items: list[ImportItem] = field(default_factory=list)

    def count(self, action: str) -> int:
        return sum(1 for i in self.items if i.action == action)


def collect_files(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for p in paths:
        if p.is_dir():
            files += sorted(f for f in p.rglob("*") if f.suffix.lower() in (".md", ".markdown"))
        elif p.is_file():
            files.append(p)
    return files


def existing_titles(client: httpx.Client) -> set[str]:
    titles: set[str] = set()
    offset = 0
    while True:
        res = client.get("/api/entries", params={"sort": "created", "limit": PAGE_SIZE, "offset": offset})
        res.raise_for_status()
        body = res.json()
        titles.update(item["entry"]["title"] for item in body["items"])
        offset += PAGE_SIZE
        if offset >= body["total"]:
            return titles


def plan_import(
    client: httpx.Client,
    files: list[Path],
    extra_tags: list[str] = (),
    skip_existing: bool = True,
    use_mtime: bool = True,
    default_project: str = "",
) -> ImportReport:
    report = ImportReport()
    seen = existing_titles(client) if skip_existing else set()
    for path in files:
        item = ImportItem(path=path)
        report.items.append(item)
        try:
            item.parsed = parse_markdown_file(path, use_mtime=use_mtime)
        except OSError as exc:
            item.action, item.reason = "error", f"파일을 읽을 수 없음: {exc}"
            continue
        item.parsed.tags = list(dict.fromkeys([*item.parsed.tags, *extra_tags]))
        if default_project and not item.parsed.project:
            item.parsed.project = default_project
        if skip_existing and item.parsed.title in seen:
            item.action, item.reason = "skip", "같은 제목의 기록이 이미 있음"
            continue
        seen.add(item.parsed.title)
    return report


def apply_import(client: httpx.Client, report: ImportReport) -> None:
    for item in report.items:
        if item.action != "create" or item.parsed is None:
            continue
        res = client.post("/api/entries", json=item.parsed.to_payload())
        if res.status_code == 201:
            item.entry_id = res.json()["id"]
        else:
            item.action = "error"
            try:
                detail = res.json().get("detail")
            except ValueError:
                detail = res.text
            item.reason = f"등록 실패({res.status_code}): {detail}"


def format_report(report: ImportReport, applied: bool) -> str:
    lines = []
    for item in report.items:
        p = item.parsed
        if item.action == "error":
            lines.append(f"[오류] {item.path.name}: {item.reason}")
            continue
        if item.action == "skip":
            lines.append(f"[건너뜀] {item.path.name}: {item.reason} ({p.title})")
            continue
        payload = p.to_payload()
        mark = f"[등록 #{item.entry_id}]" if applied else "[등록 예정]"
        filled = [k for k in ("symptom", "error_message", "environment", "cause", "solution") if payload[k]]
        created = p.created_at.astimezone(KST).strftime("%Y-%m-%d") if p.created_at else "-"
        lines.append(f"{mark} {item.path.name} → {p.title}")
        lines.append(
            f"    프로젝트={payload['project'] or '-'} 상태={payload['status']} 작성일={created} 태그={payload['tags'] or '-'}"
            f" 링크={len(payload['links'])}개 채운 칸={filled or '-'}"
        )
        if p.unmatched_sections:
            lines.append(f"    알아보지 못한 섹션(증상 칸에 넣음): {p.unmatched_sections}")
    verb = "등록" if applied else "등록 예정"
    lines.append(
        f"\n합계: {verb} {report.count('create')}건, 건너뜀 {report.count('skip')}건, 오류 {report.count('error')}건"
    )
    if not applied:
        lines.append("미리보기입니다. 실제로 등록하려면 같은 명령에 --apply 를 붙이세요.")
    return "\n".join(lines)
