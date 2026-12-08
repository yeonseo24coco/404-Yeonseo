from datetime import datetime

from app.services.markdown_io import parse_markdown, parse_markdown_file
from app.templating import KST

GENERIC_MEMO = """# CORS 에러 해결

React에서 API 부를 때 막힘

## Error
```
Access to fetch at 'http://localhost:8000' has been blocked by CORS policy
```

## 원인:
백엔드에 CORS 설정이 없었음

### 해결 방법
- FastAPI에 CORSMiddleware 추가
```python
# 이 줄은 코드 블록 안의 주석이라 제목이 아니다
app.add_middleware(CORSMiddleware)
```

## 메모
나중에 운영 도메인도 추가할 것

## 참고
- [FastAPI CORS 문서](https://fastapi.tiangolo.com/tutorial/cors/)
- https://developer.mozilla.org/ko/docs/Web/HTTP/CORS

태그: react, fastapi
"""


def test_parse_generic_memo():
    p = parse_markdown(GENERIC_MEMO, fallback_title="file-name")
    assert p.title == "CORS 에러 해결"
    assert p.error_message == "Access to fetch at 'http://localhost:8000' has been blocked by CORS policy"
    assert p.cause == "백엔드에 CORS 설정이 없었음"
    assert "app.add_middleware(CORSMiddleware)" in p.solution
    assert "# 이 줄은 코드 블록 안의 주석" in p.solution  # 코드 블록 안 '#'은 제목이 아님
    # 제목 위 본문과 모르는 섹션(메모)은 증상 칸으로
    assert "React에서 API 부를 때 막힘" in p.symptom
    assert "**메모**" in p.symptom and "운영 도메인" in p.symptom
    assert p.unmatched_sections == ["메모"]
    assert p.links == [
        {"title": "FastAPI CORS 문서", "url": "https://fastapi.tiangolo.com/tutorial/cors/"},
        {"title": "", "url": "https://developer.mozilla.org/ko/docs/Web/HTTP/CORS"},
    ]
    assert p.tags == ["react", "fastapi"]
    assert p.to_payload()["status"] == "resolved"  # 해결 칸이 있으면 해결


def test_parse_front_matter_and_fallbacks():
    text = """---
title: 앞머리 제목
status: unresolved
tags: [docker, "윈도우"]
date: 2025-03-01
links:
  - {title: 문서, url: "https://docs.example.com"}
  - "javascript:alert(1)"
---
그냥 본문만 있는 메모
"""
    p = parse_markdown(text, fallback_title="x")
    assert p.title == "앞머리 제목"
    assert p.tags == ["docker", "윈도우"]
    assert p.created_at == datetime(2025, 3, 1, tzinfo=KST)
    payload = p.to_payload()
    assert payload["status"] == "unresolved"
    assert payload["symptom"] == "그냥 본문만 있는 메모"
    assert payload["links"] == [{"title": "문서", "url": "https://docs.example.com"}]


def test_title_falls_back_to_filename_and_mtime(tmp_path):
    f = tmp_path / "포트 충돌 메모.md"
    f.write_text("5432 포트가 이미 사용 중\n", encoding="utf-8")
    p = parse_markdown_file(f)
    assert p.title == "포트 충돌 메모"
    assert p.created_at is not None
    assert parse_markdown_file(f, use_mtime=False).created_at is None


def test_reads_cp949_file(tmp_path):
    f = tmp_path / "old.md"
    f.write_bytes("# 옛날 메모\n\n## 해결\n재부팅".encode("cp949"))
    p = parse_markdown_file(f)
    assert p.title == "옛날 메모"
    assert p.solution == "재부팅"


def test_english_headings_and_crlf():
    text = "# Title\r\n\r\n## Problem\r\nit broke\r\n\r\n## Fix\r\nrestart\r\n\r\n## Environment\r\nUbuntu 24.04\r\n"
    p = parse_markdown(text, fallback_title="x")
    assert (p.symptom, p.solution, p.environment) == ("it broke", "restart", "Ubuntu 24.04")
