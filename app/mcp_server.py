"""404 Yeonseo MCP 서버 (stdio). Claude Code에서 내 트러블슈팅 기록을 검색·조회·저장한다.

계획서 원칙대로 DB에 직접 접근하지 않고, 실행 중인 앱의 API를 개인 API 토큰으로 호출한다.

    설정: 프로젝트 .env 의 YEONSEO_API_TOKEN (python -m app.cli create-token <아이디> --write-env)
          YEONSEO_API_URL (기본 http://127.0.0.1:8000)
    실행: Claude Code가 .mcp.json 을 보고 자동으로 띄운다. 직접 실행할 일은 거의 없다.
"""

import html
import logging
import re
from pathlib import Path
from typing import Literal

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.models import FIELD_LABELS, TEXT_FIELDS

PROJECT_DIR = Path(__file__).resolve().parent.parent
logging.getLogger("httpx").setLevel(logging.WARNING)  # 요청마다 찍히는 INFO 로그는 끈다
FIELD_TITLES = dict(FIELD_LABELS)  # 증상 → 오류 메시지 → 환경 → 시도한 것 → 원인 → 해결 → 재발 방지 → 배운 점 → 내 역할
STATUS_LABELS = {"resolved": "해결", "unresolved": "미해결"}


class McpSettings(BaseSettings):
    # Claude Code가 어느 폴더에서 띄우든 프로젝트의 .env를 읽도록 절대 경로를 쓴다.
    model_config = SettingsConfigDict(
        env_file=PROJECT_DIR / ".env", env_file_encoding="utf-8", env_prefix="YEONSEO_", extra="ignore"
    )

    api_url: str = "http://127.0.0.1:8000"
    api_token: str = ""


class ApiError(Exception):
    pass


class YeonseoApi:
    """앱 API 호출. 테스트에서는 FastAPI TestClient를 넣어 쓴다."""

    def __init__(self, client: httpx.Client, web_url: str):
        self.client = client
        self.web_url = web_url.rstrip("/")

    @classmethod
    def from_settings(cls, settings: McpSettings) -> "YeonseoApi":
        if not settings.api_token:
            raise ApiError(
                "API 토큰이 없습니다. 프로젝트 폴더에서 "
                "`.\\.venv\\Scripts\\python.exe -m app.cli create-token <아이디> --write-env` 를 실행하세요."
            )
        client = httpx.Client(
            base_url=settings.api_url,
            headers={"Authorization": f"Bearer {settings.api_token}"},
            timeout=15,
        )
        return cls(client, settings.api_url)

    def request(self, method: str, path: str, **kwargs) -> dict | list | None:
        try:
            res = self.client.request(method, path, **kwargs)
        except httpx.TransportError as exc:  # 연결 거부·시간 초과 등
            raise ApiError(
                f"404 Yeonseo 앱({self.web_url})에 연결할 수 없습니다. "
                "Docker Desktop을 켜고 프로젝트 폴더에서 `docker compose up -d` 를 실행하세요."
            ) from exc
        if res.status_code == 401:
            raise ApiError("API 토큰이 잘못됐거나 폐기됐습니다. `python -m app.cli create-token` 으로 다시 발급하세요.")
        if res.status_code == 404:
            raise ApiError("해당 기록을 찾을 수 없습니다.")
        if res.status_code >= 400:
            try:
                detail = res.json().get("detail")
            except ValueError:
                detail = res.text
            raise ApiError(f"API 오류({res.status_code}): {detail}")
        return res.json() if res.content else None

    def entry_url(self, entry_id: int) -> str:
        return f"{self.web_url}/entries/{entry_id}"


# ---------- 도구 구현 (테스트하기 쉽게 api를 인자로 받는다) ----------


def _plain(snippet_html: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", snippet_html))


def _entry_markdown(api: YeonseoApi, e: dict) -> str:
    lines = [
        f"# {e['title']}",
        f"- 번호: {e['id']} · 프로젝트: {e.get('project') or '-'} · 상태: {STATUS_LABELS[e['status']]}"
        f" · 태그: {', '.join(e['tags']) or '-'}",
        f"- 작성: {e['created_at'][:10]} · 수정: {e['updated_at'][:10]} · 웹에서 보기: {api.entry_url(e['id'])}",
    ]
    for key, title in FIELD_TITLES.items():
        value = (e.get(key) or "").strip()
        if not value:
            continue
        lines += ["", f"## {title}"]
        lines += ["```", value, "```"] if key == "error_message" else [value]
    if e.get("links"):
        lines += ["", "## 참고 링크"]
        lines += [f"- [{l['title'] or l['url']}]({l['url']})" for l in e["links"]]
    return "\n".join(lines)


def search_entries_impl(
    api: YeonseoApi,
    query: str,
    tag: str | None = None,
    status: str | None = None,
    limit: int = 5,
    project: str | None = None,
) -> str:
    params: dict = {"q": query, "limit": max(1, min(limit, 20))}
    if project:
        params["project"] = project
    if tag:
        params["tag"] = tag
    if status:
        params["status"] = status
    data = api.request("GET", "/api/entries", params=params)
    if not data["items"] and not query.strip():
        return "아직 저장된 기록이 없습니다."
    if not data["items"]:
        return (
            f"'{query}'에 해당하는 내 기록이 없습니다. 검색어를 줄이거나(오류 메시지의 핵심 단어만) "
            "다른 표현으로 다시 찾아보세요. 그래도 없으면 기록 없음으로 판단하세요."
        )
    out = [f"내 기록 {data['total']}건 중 상위 {len(data['items'])}건:"]
    for item in data["items"]:
        e = item["entry"]
        out.append(
            f"\n[{e['id']}] {e['title']} ({STATUS_LABELS[e['status']]},"
            + (f" 프로젝트: {e['project']}," if e.get("project") else "")
            + f" 태그: {', '.join(e['tags']) or '-'})"
        )
        snippet = _plain(item["snippet_html"])
        if snippet:
            out.append(f"    {snippet}")
        if e["solution"]:
            first = e["solution"].strip().splitlines()[0][:150]
            out.append(f"    해결 요약: {first}")
    out.append("\n자세한 내용은 get_entry(entry_id)로 확인하세요.")
    return "\n".join(out)


def get_entry_impl(api: YeonseoApi, entry_id: int) -> str:
    text = _entry_markdown(api, api.request("GET", f"/api/entries/{entry_id}"))
    related = api.request("GET", f"/api/entries/{entry_id}/related", params={"limit": 3})
    if related:
        text += "\n\n## 비슷한 기록\n" + "\n".join(
            f"- [{r['id']}] {r['title']} ({STATUS_LABELS[r['status']]}, {r['reason']})" for r in related
        )
    return text


def create_entry_impl(
    api: YeonseoApi,
    title: str,
    symptom: str = "",
    error_message: str = "",
    environment: str = "",
    cause: str = "",
    solution: str = "",
    tags: list[str] | None = None,
    links: list[dict] | None = None,
    status: str | None = None,
    project: str = "",
    attempts: str = "",
    prevention: str = "",
    lessons: str = "",
    my_role: str = "",
) -> str:
    payload = {
        "title": title,
        "project": project,
        "symptom": symptom,
        "error_message": error_message,
        "environment": environment,
        "cause": cause,
        "solution": solution,
        "attempts": attempts,
        "prevention": prevention,
        "lessons": lessons,
        "my_role": my_role,
        "tags": tags or [],
        "links": links or [],
        "status": status or ("resolved" if solution.strip() else "unresolved"),
    }
    e = api.request("POST", "/api/entries", json=payload)
    return f"기록을 저장했습니다: [{e['id']}] {e['title']} ({STATUS_LABELS[e['status']]})\n{api.entry_url(e['id'])}"


def add_solution_impl(
    api: YeonseoApi, entry_id: int, solution: str, cause: str = "", mark_resolved: bool = True
) -> str:
    e = api.request("GET", f"/api/entries/{entry_id}")

    def merged(old: str, new: str) -> str:
        old, new = (old or "").strip(), new.strip()
        if not new:
            return old
        return f"{old}\n\n{new}" if old else new

    payload = {
        key: e.get(key, "") for key in ("title", "project", "visibility", *TEXT_FIELDS)
    } | {
        "cause": merged(e["cause"], cause),
        "solution": merged(e["solution"], solution),
        "status": "resolved" if mark_resolved else e["status"],
        "tags": e["tags"],
        "links": e["links"],
    }
    updated = api.request("PUT", f"/api/entries/{entry_id}", json=payload)
    return (
        f"[{updated['id']}] {updated['title']} 에 해결 내용을 추가했습니다 "
        f"(상태: {STATUS_LABELS[updated['status']]}).\n{api.entry_url(updated['id'])}"
    )


# ---------- MCP 서버 ----------

server = MCPServer(
    name="404-yeonseo",
    instructions=(
        "사용자의 개인 트러블슈팅 기록(404 Yeonseo)입니다. 사용자가 오류를 만나면 먼저 search_entries로 "
        "오류 메시지의 핵심 단어(예외 이름, 'Connection refused', 한국어 키워드)를 검색하고, 찾은 기록은 "
        "get_entry로 읽어 근거(기록 번호와 링크)와 함께 답하세요. 기록이 없으면 없다고 말하세요. "
        "기록에는 오류가 난 프로젝트(project)가 있습니다. 저장할 때는 지금 작업 중인 저장소·폴더 이름을 "
        "프로젝트로 제안하세요. "
        "기록을 저장·수정하는 도구는 반드시 사용자에게 초안을 보여 주고 확인을 받은 뒤 호출하세요."
    ),
)
_api: YeonseoApi | None = None


def _get_api() -> YeonseoApi:
    global _api
    if _api is None:
        _api = YeonseoApi.from_settings(McpSettings())
    return _api


def _run(fn, *args, **kwargs) -> str:
    try:
        return fn(_get_api(), *args, **kwargs)
    except ApiError as exc:
        return f"오류: {exc}"


@server.tool(
    title="내 트러블슈팅 기록 검색",
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
def search_entries(
    query: str,
    tag: str | None = None,
    status: Literal["resolved", "unresolved"] | None = None,
    limit: int = 5,
    project: str | None = None,
) -> str:
    """내 트러블슈팅 기록을 키워드로 검색한다. 공백으로 나눈 모든 단어가 제목·프로젝트·본문·태그 어딘가에 있어야 일치한다.
    긴 스택트레이스 전체 대신 예외 이름이나 핵심 문구(예: 'NullPointerException', 'address already in use', '포트 충돌')를 넣는다.
    tag: 태그 이름으로 거르기, status: resolved(해결) / unresolved(미해결), limit: 최대 결과 수(1~20),
    project: 프로젝트 이름으로 거르기(정확히 같은 이름). 다른 프로젝트의 같은 오류도 도움이 되니 보통은 비워 둔다."""
    return _run(search_entries_impl, query, tag=tag, status=status, limit=limit, project=project)


@server.tool(
    title="기록 상세 보기",
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
def get_entry(entry_id: int) -> str:
    """기록 하나의 전체 내용(증상·오류 메시지·환경·원인·해결·참고 링크)을 Markdown으로 가져온다."""
    return _run(get_entry_impl, entry_id)


@server.tool(
    title="새 기록 저장",
    annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False),
)
def create_entry(
    title: str,
    symptom: str = "",
    error_message: str = "",
    environment: str = "",
    cause: str = "",
    solution: str = "",
    tags: list[str] | None = None,
    links: list[dict] | None = None,
    status: Literal["resolved", "unresolved"] | None = None,
    project: str = "",
    attempts: str = "",
    prevention: str = "",
    lessons: str = "",
    my_role: str = "",
) -> str:
    """새 트러블슈팅 기록을 저장한다. 호출 전에 반드시 사용자에게 저장할 초안 전체를 보여 주고 명시적인 확인을 받는다.
    오류 메시지·환경에서 비밀번호, API 키, 토큰, 개인 경로 같은 민감정보는 지우거나 '***'로 가린다.
    title만 필수. project: 오류가 난 프로젝트 이름(보통 지금 작업 중인 저장소·폴더 이름, 예: '404-yeonseo').
    attempts: 세운 가설과 확인한 순서(실패한 시도 포함), prevention: 재발을 막으려고 바꾼 것,
    lessons: 배운 점, my_role: 팀 작업이면 사용자가 맡은 부분. 대화에 없는 내용은 지어내지 말고 비워 둔다.
    tags: 소문자 짧은 단어(예: ['docker', 'postgres']). links: [{'url': 'https://…', 'title': '…'}].
    status를 생략하면 solution이 있으면 resolved, 없으면 unresolved."""
    return _run(
        create_entry_impl, title, symptom=symptom, error_message=error_message, environment=environment,
        cause=cause, solution=solution, tags=tags, links=links, status=status, project=project,
        attempts=attempts, prevention=prevention, lessons=lessons, my_role=my_role,
    )


@server.tool(
    title="기록에 해결 내용 추가",
    annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False),
)
def add_solution(entry_id: int, solution: str, cause: str = "", mark_resolved: bool = True) -> str:
    """기존 기록(주로 미해결)에 해결 방법(과 원인)을 덧붙인다. 기존 내용은 지우지 않고 뒤에 이어 붙인다.
    호출 전에 반드시 추가할 내용을 사용자에게 보여 주고 확인을 받는다. mark_resolved=True면 상태를 해결로 바꾼다."""
    return _run(add_solution_impl, entry_id, solution, cause=cause, mark_resolved=mark_resolved)


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
