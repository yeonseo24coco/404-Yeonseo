"""GitHub 저장소 훑어보기(읽기만, LLM 없음): README, 언어, 폴더 구조, 주요 설정 파일, 최근 커밋 + 규칙 점검.

- 공개 저장소는 토큰 없이(IP당 시간당 60회). 비공개는 .env 의 GITHUB_TOKEN(읽기 전용)으로.
- 디버니에게 보낼 글은 약 40KB 로 자르고, 비밀값처럼 보이는 것은 가린다.
- 같은 저장소는 10분 동안 메모리에 캐시한다(호출 횟수 절약).
"""

import base64
import re
import time
from dataclasses import dataclass, field

import httpx

from app.agent.masking import mask_secrets
from app.config import get_settings

API = "https://api.github.com"
CACHE_SECONDS = 600
MAX_README = 12_000
MAX_FILE = 3_000
MAX_TOTAL = 40_000
MAX_TREE_LINES = 400
# 기술 스택·실행 방식이 드러나는 파일(있으면 일부를 읽음)
KEY_FILES = re.compile(
    r"(^|/)(build\.gradle(\.kts)?|pom\.xml|package\.json|requirements\.txt|pyproject\.toml|Dockerfile|"
    r"docker-compose\.ya?ml|application(-\w+)?\.(properties|ya?ml)|vite\.config\.\w+|\.env\.example)$"
)
SKIP_DIRS = re.compile(r"(^|/)(node_modules|\.git|build|dist|out|target|\.idea|\.gradle|venv|\.venv|__pycache__)(/|$)")

_cache: dict[str, tuple[float, "RepoSnapshot"]] = {}


class RepoError(RuntimeError):
    pass


@dataclass
class RepoSnapshot:
    full_name: str
    url: str
    private: bool
    description: str
    default_branch: str
    head_sha: str
    languages: dict[str, int]
    readme: str
    paths: list[str]
    files: dict[str, str]
    commits: list[str]
    checks: dict[str, bool | str] = field(default_factory=dict)

    @property
    def path_set(self) -> set[str]:
        return set(self.paths)


def parse_repo(text: str) -> str:
    """'https://github.com/owner/repo(.git)', 'github.com/owner/repo', 'owner/repo' → 'owner/repo'."""
    t = text.strip().removesuffix("/").removesuffix(".git")
    m = re.search(r"(?:github\.com[/:])?([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$", t)
    if not m:
        raise RepoError("GitHub 저장소 주소를 알아볼 수 없어요. 예: github.com/owner/repo")
    return f"{m.group(1)}/{m.group(2)}"


def _client() -> httpx.Client:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "404-yeonseo-review",
               "X-GitHub-Api-Version": "2022-11-28"}
    if token := get_settings().github_token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx.Client(base_url=API, headers=headers, timeout=20.0)


def _get(c: httpx.Client, path: str, **params):
    try:
        r = c.get(path, params=params or None)
    except httpx.HTTPError as exc:
        raise RepoError("GitHub에 연결하지 못했어요.") from exc
    if r.status_code == 404:
        raise RepoError("저장소를 찾지 못했어요. 주소를 확인하거나, 비공개 저장소면 .env에 GITHUB_TOKEN(읽기 전용)을 넣어 주세요.")
    if r.status_code in (403, 429):
        raise RepoError("GitHub 호출 한도에 걸렸어요(토큰 없이 시간당 60회). 잠시 뒤 다시 하거나 GITHUB_TOKEN을 넣어 주세요.")
    if r.status_code >= 400:
        raise RepoError(f"GitHub 오류({r.status_code}).")
    return r.json()


def _decode(content: dict) -> str:
    try:
        return base64.b64decode(content.get("content", "")).decode("utf-8", errors="replace")
    except (ValueError, TypeError):
        return ""


def fetch(repo_text: str) -> RepoSnapshot:
    full = parse_repo(repo_text)
    hit = _cache.get(full.lower())
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    with _client() as c:
        info = _get(c, f"/repos/{full}")
        branch = info.get("default_branch") or "main"
        languages = _get(c, f"/repos/{full}/languages")
        try:
            readme = _decode(_get(c, f"/repos/{full}/readme"))
        except RepoError:
            readme = ""
        tree = _get(c, f"/repos/{full}/git/trees/{branch}", recursive=1)
        paths = sorted(t["path"] for t in tree.get("tree", []) if t.get("type") == "blob"
                       and not SKIP_DIRS.search(t["path"]))
        commits_raw = _get(c, f"/repos/{full}/commits", per_page=50)
        commits = [cm["commit"]["message"].splitlines()[0][:120] for cm in commits_raw if cm.get("commit")]
        head_sha = commits_raw[0]["sha"][:12] if commits_raw else ""
        files: dict[str, str] = {}
        for p in [p for p in paths if KEY_FILES.search(p)][:8]:
            try:
                files[p] = _decode(_get(c, f"/repos/{full}/contents/{p}", ref=branch))[:MAX_FILE]
            except RepoError:
                continue
    snap = RepoSnapshot(
        full_name=info.get("full_name", full), url=info.get("html_url", f"https://github.com/{full}"),
        private=bool(info.get("private")), description=info.get("description") or "", default_branch=branch,
        head_sha=head_sha, languages=languages, readme=readme[:MAX_README], paths=paths, files=files, commits=commits,
    )
    snap.checks = rule_checks(snap)
    _cache[full.lower()] = (time.monotonic(), snap)
    return snap


def rule_checks(s: RepoSnapshot) -> dict[str, bool | str]:
    """LLM 없이 보는 기본 점검. 화면에 그대로 보여 주고, 디버니에게도 근거로 준다."""
    paths = s.paths
    lower = [p.lower() for p in paths]
    tests = [p for p in paths if re.search(r"(^|/)(test|tests|__tests__)/|Test\.(java|kt)$|\.test\.[jt]sx?$|(^|/)test_\w+\.py$", p)]
    readme = s.readme.lower()
    conv = [m for m in s.commits if re.match(r"^(feat|fix|docs|refactor|test|chore|style|perf|build|ci)(\(.+\))?!?:", m)]
    return {
        "테스트 코드": f"{len(tests)}개 파일" if tests else False,
        "CI(GitHub Actions)": any(p.startswith(".github/workflows/") for p in paths),
        "Docker": any(re.search(r"(^|/)(dockerfile|docker-compose\.ya?ml)$", p) for p in lower),
        ".env.example": any(p.endswith(".env.example") for p in lower),
        "README 실행 방법": bool(re.search(r"실행|시작하기|설치|run|getting started|install", readme)),
        "README 기술 스택": bool(re.search(r"기술|stack|tech|사용 기술", readme)),
        "커밋 메시지 규칙": f"{len(conv)}/{len(s.commits)}" if conv else False,  # feat:·fix: 같은 형식을 하나도 안 쓰면 없음
        "라이선스": any(re.match(r"license(\.|$)", p) for p in lower),
    }


ASSET = re.compile(r"\.(png|jpe?g|gif|svg|ico|webp|woff2?|ttf|eot|mp4|mp3|pdf|zip|lock)$", re.I)


def tree_text(paths: list[str]) -> str:
    """파일 경로 목록(그림·글꼴 같은 자산은 빼고, 최대 MAX_TREE_LINES 줄). 디버니가 근거로 인용한다."""
    code = [p for p in paths if not ASSET.search(p)]
    lines = code[:MAX_TREE_LINES]
    if len(code) > MAX_TREE_LINES:
        lines.append(f"(외 {len(code) - MAX_TREE_LINES}개 파일)")
    skipped = len(paths) - len(code)
    if skipped:
        lines.append(f"(그림·글꼴 등 자산 파일 {skipped}개 생략)")
    return "\n".join(lines)


def to_prompt_text(s: RepoSnapshot) -> str:
    """디버니에게 보낼 저장소 요약(약 40KB 이내, 비밀값 가림)."""
    total = sum(s.languages.values()) or 1
    langs = ", ".join(f"{k} {v * 100 // total}%" for k, v in sorted(s.languages.items(), key=lambda x: -x[1])[:8])
    checks = "\n".join(f"- {k}: {'있음' if v is True else ('없음' if v is False else v)}" for k, v in s.checks.items())
    parts = [
        f"# 저장소: {s.full_name} ({'비공개' if s.private else '공개'})",
        f"설명: {s.description or '-'}",
        f"언어: {langs or '-'}",
        f"파일 수: {len(s.paths)}",
        "## 규칙 점검(서버가 확인)",
        checks,
        "## README",
        s.readme or "(README 없음)",
        "## 파일 목록",
        tree_text(s.paths),
        "## 최근 커밋 메시지",
        "\n".join(f"- {m}" for m in s.commits[:50]) or "-",
    ]
    for p, body in s.files.items():
        parts += [f"## 파일: {p}", body]
    text = "\n\n".join(parts)
    return mask_secrets(text[:MAX_TOTAL]).text
