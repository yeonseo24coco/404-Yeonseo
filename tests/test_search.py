"""1단계 완료 기준: 실제 오류 10건을 기록하고 검색으로 모두 찾을 수 있음.
실제와 비슷한 10건(한국어 설명 + 영어 오류 메시지 혼합)으로 확인한다."""

import pytest

SAMPLES = [
    {
        "title": "docker compose up 시 5432 포트 충돌",
        "symptom": "DB 컨테이너가 바로 종료됨",
        "error_message": "Error response from daemon: Ports are not available: listening on tcp 0.0.0.0:5432: bind: address already in use",
        "cause": "로컬에 설치한 PostgreSQL이 이미 5432 포트를 사용 중",
        "solution": "compose 포트를 5433:5432로 변경",
        "status": "resolved",
        "tags": ["docker", "postgres"],
    },
    {
        "title": "Spring Boot 시작 시 NullPointerException",
        "error_message": 'java.lang.NullPointerException: Cannot invoke "UserRepository.findById()" because "this.repo" is null',
        "cause": "생성자 주입 대신 필드에 @Autowired 누락",
        "status": "resolved",
        "tags": ["spring", "런타임"],
    },
    {
        "title": "React 개발 서버에서 API 호출 CORS 오류",
        "error_message": "Access to fetch at 'http://localhost:8000/api' from origin 'http://localhost:5173' has been blocked by CORS policy",
        "solution": "FastAPI에 CORSMiddleware 추가",
        "status": "resolved",
        "tags": ["react", "fastapi"],
    },
    {
        "title": "DB 연결 안 됨",
        "error_message": 'psycopg.OperationalError: connection failed: Connection refused\n\tIs the server running on host "localhost" and accepting TCP/IP connections on port 5432?',
        "symptom": "앱 시작하자마자 종료",
        "status": "unresolved",
        "tags": ["postgres"],
    },
    {
        "title": "npm install 의존성 충돌",
        "error_message": "npm ERR! ERESOLVE unable to resolve dependency tree",
        "solution": "npm install --legacy-peer-deps 로 우회",
        "status": "resolved",
        "tags": ["node", "빌드"],
    },
    {
        "title": "Gradle 빌드 실패: 자바 버전 불일치",
        "error_message": "Unsupported class file major version 65",
        "environment": "JDK 21, Gradle 7.6",
        "solution": "Gradle 8.5로 업그레이드",
        "status": "resolved",
        "tags": ["gradle", "빌드"],
    },
    {
        "title": "git push 거부됨",
        "error_message": "! [rejected] main -> main (fetch first)\nerror: failed to push some refs",
        "solution": "git pull --rebase 후 다시 push",
        "status": "resolved",
        "tags": ["git"],
    },
    {
        "title": "파이썬 모듈을 찾을 수 없음",
        "error_message": "ModuleNotFoundError: No module named 'fastapi'",
        "cause": "가상환경을 활성화하지 않고 실행",
        "status": "resolved",
        "tags": ["python", "설정"],
    },
    {
        "title": "한글 파일 인코딩 깨짐",
        "error_message": "UnicodeDecodeError: 'cp949' codec can't decode byte 0xec in position 12",
        "solution": "open(..., encoding='utf-8') 지정",
        "status": "resolved",
        "tags": ["python", "windows"],
    },
    {
        "title": "WSL2 가상화 오류로 Docker Desktop 실행 안 됨",
        "error_message": "가상화가 활성화되지 않은 이 컴퓨터에서는 WSL2를 시작할 수 없습니다.",
        "solution": "관리자 PowerShell에서 wsl.exe --install --no-distribution 후 재부팅",
        "status": "resolved",
        "tags": ["docker", "windows", "설정"],
    },
]


@pytest.fixture
def seeded(auth_client):
    ids = {}
    for s in SAMPLES:
        res = auth_client.post("/api/entries", json=s)
        assert res.status_code == 201
        ids[s["title"]] = res.json()["id"]
    return ids


def search(client, **params):
    res = client.get("/api/entries", params=params)
    assert res.status_code == 200, res.text
    return res.json()


def titles(result):
    return [item["entry"]["title"] for item in result["items"]]


@pytest.mark.parametrize(
    "query, expected_title",
    [
        ("address already in use", "docker compose up 시 5432 포트 충돌"),
        ("포트 충돌", "docker compose up 시 5432 포트 충돌"),
        ("NullPointer", "Spring Boot 시작 시 NullPointerException"),
        ("CORS policy", "React 개발 서버에서 API 호출 CORS 오류"),
        ("Connection refused", "DB 연결 안 됨"),
        ("ERESOLVE", "npm install 의존성 충돌"),
        ("class file major version", "Gradle 빌드 실패: 자바 버전 불일치"),
        ("failed to push", "git push 거부됨"),
        ("ModuleNotFoundError", "파이썬 모듈을 찾을 수 없음"),
        ("cp949", "한글 파일 인코딩 깨짐"),
        ("가상화", "WSL2 가상화 오류로 Docker Desktop 실행 안 됨"),
        ("인코딩", "한글 파일 인코딩 깨짐"),  # 2글자 한글
        ("필드에 @Autowired", "Spring Boot 시작 시 NullPointerException"),  # 원인 칸 검색
        ("legacy-peer-deps", "npm install 의존성 충돌"),  # 해결 칸 검색
    ],
)
def test_every_sample_is_findable(auth_client, seeded, query, expected_title):
    result = search(auth_client, q=query)
    assert expected_title in titles(result), f"{query!r} → {titles(result)}"
    assert titles(result)[0] == expected_title


def test_case_insensitive(auth_client, seeded):
    assert "DB 연결 안 됨" in titles(search(auth_client, q="CONNECTION REFUSED"))


def test_all_terms_must_match(auth_client, seeded):
    result = search(auth_client, q="docker 가상화")
    assert titles(result) == ["WSL2 가상화 오류로 Docker Desktop 실행 안 됨"]


def test_title_match_ranks_above_body_match(auth_client, seeded):
    # "5432"는 포트 충돌 기록의 제목과 DB 연결 기록의 오류 메시지에 모두 있다
    result = search(auth_client, q="5432")
    assert titles(result)[:2] == ["docker compose up 시 5432 포트 충돌", "DB 연결 안 됨"]


def test_tag_names_are_searchable(auth_client):
    auth_client.post("/api/entries", json={"title": "태그로만 찾는 기록", "tags": ["kubernetes"]})
    auth_client.post("/api/entries", json={"title": "본문에 kubernetes 있음"})
    auth_client.post("/api/entries", json={"title": "관계없는 기록", "tags": ["docker"]})
    result = search(auth_client, q="kube")
    assert set(titles(result)) == {"태그로만 찾는 기록", "본문에 kubernetes 있음"}
    # 여러 단어: 한 단어는 태그, 다른 단어는 본문이어도 된다
    assert titles(search(auth_client, q="kubernetes 태그로만")) == ["태그로만 찾는 기록"]


def test_like_wildcards_are_literal(auth_client, seeded):
    assert search(auth_client, q="%")["total"] == 0
    assert search(auth_client, q="_")["total"] == 0


def test_filters(auth_client, seeded):
    assert search(auth_client, status="unresolved")["total"] == 1
    assert set(titles(search(auth_client, tag="docker"))) == {
        "docker compose up 시 5432 포트 충돌",
        "WSL2 가상화 오류로 Docker Desktop 실행 안 됨",
    }
    # 태그 여러 개는 모두 가진 기록만
    assert titles(search(auth_client, tag=["docker", "windows"])) == [
        "WSL2 가상화 오류로 Docker Desktop 실행 안 됨"
    ]
    assert search(auth_client, q="postgres", status="resolved")["total"] == 1
    assert search(auth_client, date_from="2000-01-01")["total"] == len(SAMPLES)
    assert search(auth_client, date_to="2000-01-01")["total"] == 0


def test_highlight_is_escaped(auth_client):
    auth_client.post(
        "/api/entries",
        json={"title": "<script>alert(1)</script> XSS 테스트", "error_message": "<b>bold</b> 오류"},
    )
    item = search(auth_client, q="XSS")["items"][0]
    assert "<script>" not in item["title_html"]
    assert "&lt;script&gt;" in item["title_html"]
    assert "<mark>XSS</mark>" in item["title_html"]
    item = search(auth_client, q="오류")["items"][0]
    assert "&lt;b&gt;bold&lt;/b&gt; <mark>오류</mark>" in item["snippet_html"]


def test_pagination(auth_client, seeded):
    first = search(auth_client, sort="created", limit=3)
    second = search(auth_client, sort="created", limit=3, offset=3)
    assert first["total"] == second["total"] == len(SAMPLES)
    assert len(first["items"]) == 3
    assert not set(titles(first)) & set(titles(second))
