# 404 Yeonseo

개인 트러블슈팅 기록 웹앱. 오류를 빠르게 기록하고, 오류 메시지 일부나 키워드로 다시 찾는다.
계획은 [docs/plan.md](docs/plan.md) 참고. LLM 없음.
- **1단계(MVP)**: 기록 CRUD, 템플릿, 태그, 전문 검색, 로그인(JWT)
- **2-1단계**: 참고 링크, Markdown 내보내기, 기존 메모 가져오기(import), 자동 DB 백업
- **2-2b단계**: Claude Code용 MCP 서버(내 기록 검색·저장), API 토큰, 태그 이름 검색, Stack Overflow MCP 연결
- **2-2a단계**: 관련 기록 추천(pg_trgm 유사도 + 태그), 에러 화면 이미지 첨부(붙여넣기·끌어다 놓기)
- **3-1단계**: 디버니 웹 채팅 에이전트(Claude API + 서버 도구 + 저장 확인 게이트 + 마스킹 + 하루 예산)

- 스택: FastAPI + Jinja2/HTMX + SQLAlchemy/Alembic + PostgreSQL 18(pg_trgm)
- 필요: Docker Desktop, Python 3.12 이상(로컬 실행·테스트용)

## 실행 방법 A: Docker로 전부 실행 (가장 간단)

```powershell
Copy-Item .env.example .env          # 처음 한 번. JWT_SECRET을 긴 랜덤 문자열로 바꾸기
docker compose up -d --build         # DB + 앱 실행 (마이그레이션 자동 적용)
docker compose exec app python -m app.cli create-user 아이디   # 처음 한 번, 비밀번호 두 번 입력
```

브라우저에서 http://127.0.0.1:8000 접속 → 로그인.

`docker compose up -d`는 DB, 앱, 자동 백업(backup) 세 컨테이너를 띄운다.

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

## 백업

`backup` 컨테이너가 앱이 켜진 뒤 약 1분 후, 그리고 24시간마다 DB를 `backups/` 폴더에 저장한다(최근 14개 보관).
폴더·주기·보관 개수는 `.env`의 `BACKUP_DIR`, `BACKUP_INTERVAL_HOURS`, `BACKUP_KEEP`으로 바꾼다.
PC 고장에 대비하려면 `BACKUP_DIR`을 OneDrive 같은 동기화 폴더로 지정한다(예: `C:/Users/me/OneDrive/404-yeonseo-backup`).
백업은 Docker가 켜져 있을 때만 돈다.

```powershell
docker compose logs backup   # 백업 기록 보기
```

### 백업에서 복구

현재 DB를 백업 시점으로 되돌린다(지금 DB 내용은 사라진다). 이미지는 같은 시각의 `uploads-….tar.gz`를 `uploads/` 폴더에 풀면 된다.

```powershell
docker compose stop app backup
docker compose exec db dropdb -U yeonseo yeonseo
docker compose exec db createdb -U yeonseo yeonseo
docker compose run --rm --entrypoint pg_restore backup -d yeonseo --no-owner /backups/yeonseo-YYYYMMDD-HHMMSS.dump
docker compose start app backup
```

## Markdown 내보내기·가져오기

**내보내기**: 웹 화면 위쪽 **내보내기** 버튼 → 모든 기록이 Markdown 파일(zip)로 내려받아진다.
명령으로는 `.\.venv\Scripts\python.exe -m app.cli export-md 폴더경로`.

**가져오기(기존 메모 이관)**: 앱이 켜져 있어야 한다(API로 등록). 기본은 미리보기이고 `--apply`를 붙여야 실제로 등록한다.

```powershell
.\.venv\Scripts\python.exe -m app.cli import-md C:\메모폴더 --username 아이디            # 미리보기
.\.venv\Scripts\python.exe -m app.cli import-md C:\메모폴더 --username 아이디 --apply    # 실제 등록
```

- 폴더를 주면 하위 폴더의 `.md` 파일까지 모두 읽는다. UTF-8과 옛날 cp949 파일 모두 읽는다.
- 제목: 앞머리(`---` 사이 YAML)의 `title` → 첫 `# 제목` → 파일 이름 순.
- `## 증상/문제`, `## 오류/에러/로그/Error`, `## 환경`, `## 원인`, `## 해결/해결 방법/Fix`, `## 참고/링크` 같은 제목을 알아본다.
  모르는 제목의 섹션과 제목 없는 본문은 증상 칸에 넣는다(미리보기에 표시됨).
- 태그: 앞머리 `tags` 또는 `태그: a, b` 줄. `--tag imported`로 모든 기록에 태그를 더 붙일 수 있다.
- 작성일: 앞머리 `created`/`date` → 없으면 파일 수정 시각(`--no-mtime`으로 끔).
- 상태: 앞머리 `status` → 없으면 해결 칸이 있으면 해결, 없으면 미해결.
- 같은 제목의 기록이 이미 있으면 건너뛴다(다시 실행해도 중복 등록되지 않음). `--allow-duplicates`로 끈다.
- 이 앱에서 내보낸 파일은 그대로 다시 가져올 수 있다.

## 프로젝트

기록마다 오류가 난 **프로젝트 이름**(예: `404-yeonseo`)을 하나 적을 수 있다(선택).

- 작성 화면에서 전에 쓴 이름이 자동완성된다. 목록에서 **프로젝트 필터**로 모아 보고, 검색어로도 찾을 수 있다.
- 태그는 여러 개(기술·유형), 프로젝트는 하나(어디서 났는지)로 구분한다.
- 가져오기: 메모 앞머리의 `project:`를 읽고, 없으면 `--project 이름`으로 한꺼번에 넣을 수 있다.
- Claude Code(MCP)로 저장할 때는 지금 작업 중인 폴더 이름을 프로젝트로 제안한다.
- API: `GET /api/entries?project=이름`, `GET /api/projects`.

## 이미지 첨부

작성·수정 화면의 "에러 화면 이미지" 칸에서 파일을 고르거나, 끌어다 놓거나, 캡처를 **Ctrl+V**로 붙여넣는다.

- png·jpg·gif·webp, 장당 5MB, 기록 하나에 10장까지. 확장자가 아니라 파일 내용으로 진짜 이미지인지 확인한다.
- 파일은 `uploads/` 폴더(Docker에서는 `/srv/uploads`)에 무작위 이름으로 저장되고, 로그인해야만 볼 수 있다.
- 자동 백업이 `backups/uploads-날짜.tar.gz`로 함께 저장하고, 내보내기(zip)에도 `attachments/` 폴더로 들어간다.
- 가져오기(import)는 이미지를 옮기지 않는다. 이미지는 웹 화면에서 다시 첨부한다.

## 관련 기록 추천

상세 화면 아래 "비슷한 기록"에 최대 5건을 보여 준다(LLM 없음).
점수 = 오류 메시지 유사도(pg_trgm) × 2 + 제목 유사도 + 겹치는 태그 수 × 0.3, 0.3 미만은 숨긴다.
API: `GET /api/entries/{id}/related`. MCP `get_entry` 결과에도 비슷한 기록 3건이 붙는다.

## Claude Code에서 내 기록 쓰기 (MCP)

`.mcp.json`에 MCP 서버 두 개가 등록돼 있다. 이 폴더에서 Claude Code를 열면 처음에 사용 승인을 묻는다.

| 서버 | 하는 일 |
| --- | --- |
| `yeonseo` | 내 기록 도구: `search_entries`(검색), `get_entry`(상세), `create_entry`(새 기록), `add_solution`(해결 추가). 앱 API를 거친다 |
| `stackoverflow` | Stack Overflow 공식 MCP(beta). 처음 쓸 때 브라우저에서 Stack Exchange 로그인. 하루 100회 제한 |

처음 한 번 설정:

```powershell
docker compose up -d                                                   # 앱이 켜져 있어야 한다
.\.venv\Scripts\python.exe -m app.cli create-token 아이디 --write-env    # 토큰을 .env의 YEONSEO_API_TOKEN에 저장
```

그다음 Claude Code를 이 폴더에서 다시 열고 `/mcp`로 연결 상태를 확인한다.
예: "Connection refused 내 기록에서 찾아줘", "방금 해결한 거 기록으로 저장해줘"(저장 전에 초안을 보여 주고 확인을 받는다).

토큰 관리:

```powershell
.\.venv\Scripts\python.exe -m app.cli list-tokens 아이디
.\.venv\Scripts\python.exe -m app.cli revoke-token 아이디 토큰번호
```

- 토큰은 DB에 해시로만 저장되고, 원문은 발급할 때 한 번만 보인다(`--write-env`면 화면에도 안 나옴).
- `.env`는 git에 올라가지 않는다. 토큰이 새어 나갔다면 `revoke-token`으로 폐기하고 새로 발급한다.
- `yeonseo` 서버의 Python 경로는 Windows용(`.venv/Scripts/python.exe`)이다.

## 디버니 에이전트 (웹 채팅, 3단계)

모든 화면 오른쪽 아래 **디버니에게 묻기** 버튼 → 오른쪽 채팅 패널. 백엔드(FastAPI)가 Claude API(기본 `claude-haiku-5-5`)를
부르고, 우리가 정의한 도구를 서버가 실행한다.

| 도구 | 하는 일 |
| --- | --- |
| `search_entries` | 키워드 검색(없으면 표현을 바꿔 다시 검색) |
| `get_entry`, `find_related` | 기록 읽기, 비슷한 기록 찾기 |
| `list_tags_projects` | 기존 태그·프로젝트 이름 확인 |
| `draft_entry` | **초안만** 만든다. 저장은 사용자가 카드의 [저장]을 눌러야 된다(서버 확인 게이트) |

설정(`.env`, 바꾼 뒤 `docker compose up -d`로 다시 시작):

```
ANTHROPIC_API_KEY=sk-ant-...      # console.anthropic.com 에서 발급(claude.ai 구독과 별도 과금)
AGENT_MODEL=claude-haiku-5-5
AGENT_EFFORT=medium               # low | medium | high
AGENT_DAILY_BUDGET_USD=1          # 하루 예상 비용 한도, 넘으면 채팅 차단
```

- 보내기 전에 서버가 비밀번호·토큰·API 키·이메일·사용자 폴더 경로를 `***`로 가린다(`app/agent/masking.py`).
- 대화는 Messages API 형식 그대로 DB에 덧붙이기만 한다(`agent_message`). 시스템 프롬프트·도구는 프롬프트 캐시로 재사용한다.
- 요청마다 토큰과 예상 비용을 `agent_usage`에 기록한다. 패널 위쪽에 오늘 예상 비용이 보인다(실제 청구는 Claude Console 기준).
- Claude Console에서도 월 사용 한도를 걸어 두는 것을 권장한다.
- 테스트는 가짜 Claude로 돌아가서 API 키 없이, 비용 없이 실행된다(`tests/test_agent.py`).

## 캐릭터

도트 토끼 **디버니**(debug + bunny): `app/static/mascot.svg`(16×16 픽셀). 탭 아이콘, 로그인, 빈 목록 화면에 쓴다.
에이전트 채팅 화면 목업: `docs/mockups/agent-chat.png`.

## API (로그인 필요: 쿠키 또는 `Authorization: Bearer <토큰>`)

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| POST | `/api/auth/login` | `{"username","password"}` → 토큰 + httpOnly 쿠키 |
| GET | `/api/entries?q=&tag=&status=&date_from=&date_to=&sort=&limit=&offset=` | 검색·목록 |
| POST | `/api/entries` | 기록 생성 (제목만 필수, `links`·`created_at` 선택) |
| GET·PUT·DELETE | `/api/entries/{id}` | 조회·수정·삭제 |
| GET | `/api/tags` | 태그와 기록 수 |

자동 문서: http://127.0.0.1:8000/docs

## 검색 방식

- 검색어를 공백으로 나눈 **모든 단어**가 기록 어딘가(본문 또는 태그 이름)에 부분 일치해야 한다(대소문자 무시).
  pg_trgm GIN 인덱스로 한글("포트 충돌")·영어("NullPointer") 모두 처리한다.
- 랭킹: 제목 일치 > 오류 메시지 일치 > 본문 일치, 보조로 tsvector(`simple`) 점수, 동점이면 최근 수정순.
- 태그 필터를 여러 개 주면 모두 가진 기록만 나온다.

## 주의

- DB 주소는 `localhost` 대신 `127.0.0.1`을 쓴다. Windows에서 `localhost`는 IPv6(::1)를 먼저 시도해 연결이 2분 넘게 걸릴 수 있다.
- `alembic.ini`에는 한글을 넣지 않는다(Windows 기본 인코딩 cp949로 읽혀 오류가 난다).
- 오류 메시지를 붙여넣을 때 비밀번호·토큰은 지우고 저장한다.
