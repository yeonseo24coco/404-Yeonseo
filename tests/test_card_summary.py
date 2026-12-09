"""목록 카드 요약: 메타 줄·코드 표시를 걷어 낸 원인·해결 한 줄씩. 검색할 때는 검색어 주변 발췌."""

from app.services.summary import first_sentence

SYMPTOM = """- 이슈: ISS-2026-007 · TC: SE-AU001
- 도메인: 보안 · 심각도: 상
- 재현: 비로그인으로 /api/kopis/arts-center/sync 접속

로그인하지 않은 상태에서 `/api/kopis/arts-center/sync`로 접속하면 데이터 수집이 실행됐다. 다음 문장."""


def test_first_sentence_skips_meta_and_markup():
    assert first_sentence(SYMPTOM) == "로그인하지 않은 상태에서 /api/kopis/arts-center/sync로 접속하면 데이터 수집이 실행됐다"
    assert first_sentence("- `A` 매핑을 **제거**했다.\n- 다음") == "A 매핑을 제거했다"
    assert first_sentence("| 쪽 | 글자 |\n| --- | --- |\n```\ncode\n```\n출처: x\n표 뒤 문장이다.") == "표 뒤 문장이다"
    assert first_sentence("가" * 100).endswith("…") and len(first_sentence("가" * 100)) == 70
    assert first_sentence("") == ""


def test_cards_show_summary_and_search_shows_snippet(auth_client):
    auth_client.post("/api/entries", json={
        "title": "KOPIS 무인증", "symptom": SYMPTOM, "status": "resolved",
        "cause": "`SecurityConfig` 공개 목록에 들어 있었다. 자세히는 …",
        "solution": "- 매핑 컨트롤러를 제거했다.\n- 관리자만 실행되게 했다.",
    })
    auth_client.post("/api/entries", json={"title": "원인 모름", "symptom": "화면이 하얗게 나온다.", "status": "unresolved"})

    page = auth_client.get("/entries").text
    assert '<dt>원인</dt><dd>SecurityConfig 공개 목록에 들어 있었다</dd>' in page
    assert '<dt>해결</dt><dd>매핑 컨트롤러를 제거했다</dd>' in page
    assert '<dt>증상</dt><dd>화면이 하얗게 나온다</dd>' in page and "아직 못 찾음" in page
    assert "ISS-2026-007" not in page  # 메타 줄은 카드에 안 보임

    found = auth_client.get("/entries", params={"q": "ISS-2026"}).text
    assert 'class="snippet"' in found and "<mark>" in found
