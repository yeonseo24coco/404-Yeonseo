# 404 Yeonseo

개인 트러블슈팅 기록 웹앱. 오류를 빠르게 기록하고, 오류 메시지 일부나 키워드로 다시 찾는다.
계획은 [docs/plan.md](docs/plan.md) 참고. 현재 **1단계(MVP)**: 기록 CRUD, 템플릿, 태그, 전문 검색, 로그인(JWT). LLM 없음.

- 스택: FastAPI + Jinja2/HTMX + SQLAlchemy/Alembic + PostgreSQL 18(pg_trgm)
- 필요: Docker Desktop, Python 3.12 이상(로컬 실행·테스트용)

## 실행 방법 A: Docker로 전부 실행 (가장 간단)

```powershell
Copy-Item .env.example .env          # 처음 한 번. JWT_SECRET을 긴 랜덤 문자열로 바꾸기
docker compose up -d --build         # DB + 앱 실행 (마이그레이션 자동 적용)
docker compose exec app python -m app.cli create-user 아이디   # 처음 한 번, 비밀번호 두 번 입력
```

브라우저에서 http://127.0.0.1:8000 접속 → 로그인.

```powershell
docker compose logs -f app   # 앱 로그 보기
docker compose down          # 종료 (데이터는 남음)
docker compose down -v       # 종료 + DB 데이터까지 삭제 (주의)
```

코드를 고친 뒤에는 `docker compose up -d --build app`으로 다시 빌드한다.

## 실행 방법 B: DB만 Docker, 앱은 로컬 실행 (개발용, 코드 수정 즉시 반영)

```powershell
docker compose up -d db
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Copy-Item .env.example .env          # 처음 한 번
alembic upgrade head                 # 스키마 생성·업데이트
python -m app.cli create-user 아이디  # 처음 한 번
uvicorn app.main:app --reload
```

A와 B는 같은 DB(5433 포트)를 쓰므로 계정·기록이 공유된다. 둘을 동시에 띄우면 8000 포트가 겹치니 하나만 실행한다.

## 테스트

```powershell
docker compose up -d db
.\.venv\Scripts\python.exe -m pytest
```

- 테스트는 `yeonseo_test` DB만 쓰고 매번 비운다. 개발 DB(`yeonseo`)는 건드리지 않는다.
- `tests/test_search.py`에 1단계 완료 기준(실제와 비슷한 오류 10건 기록 → 모두 검색으로 찾기)이 들어 있다.

## API (로그인 필요: 쿠키 또는 `Authorization: Bearer <토큰>`)

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| POST | `/api/auth/login` | `{"username","password"}` → 토큰 + httpOnly 쿠키 |
| GET | `/api/entries?q=&tag=&status=&date_from=&date_to=&sort=&limit=&offset=` | 검색·목록 |
| POST | `/api/entries` | 기록 생성 (제목만 필수) |
| GET·PUT·DELETE | `/api/entries/{id}` | 조회·수정·삭제 |
| GET | `/api/tags` | 태그와 기록 수 |

자동 문서: http://127.0.0.1:8000/docs

## 검색 방식

- 검색어를 공백으로 나눈 **모든 단어**가 기록 어딘가에 부분 일치해야 한다(대소문자 무시).
  pg_trgm GIN 인덱스로 한글("포트 충돌")·영어("NullPointer") 모두 처리한다.
- 랭킹: 제목 일치 > 오류 메시지 일치 > 본문 일치, 보조로 tsvector(`simple`) 점수, 동점이면 최근 수정순.
- 태그 필터를 여러 개 주면 모두 가진 기록만 나온다.

## 주의

- DB 주소는 `localhost` 대신 `127.0.0.1`을 쓴다. Windows에서 `localhost`는 IPv6(::1)를 먼저 시도해 연결이 2분 넘게 걸릴 수 있다.
- `alembic.ini`에는 한글을 넣지 않는다(Windows 기본 인코딩 cp949로 읽혀 오류가 난다).
- 오류 메시지를 붙여넣을 때 비밀번호·토큰은 지우고 저장한다.
