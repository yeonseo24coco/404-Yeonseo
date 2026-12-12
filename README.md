<div align="center">

<img src="app/static/mascot.svg" width="96" alt="디버니">

# 404 Yeonseo

**"무엇이 막혔나요?"**<br>
막혔던 오류를 기록하고, 다시 찾고, 그 속에서 나만의 문제해결 방식을 꺼내는 개인 사이트예요.<br>
옆에는 도트 토끼 **디버니**(debug + bunny)가 같이 있어요. 🐰♥
내가 쓰려고 만든 web이라 제 취향을 넣었어요!

`FastAPI` · `Jinja2 + HTMX` · `PostgreSQL 18` · `SQLAlchemy/Alembic` · `Claude API (Haiku)` · `Docker Compose`

</div>

<p align="center"><img src="docs/screens/home.png" width="860" alt="첫 화면: 큰 검색창, 숫자 카드 4개, 최근 활동, 오늘 디버니 사용량"></p>

---

## 🗺 둘러보기

| 메뉴 | 하는 일 |
| --- | --- |
| 🏠 **첫 화면** | 기록·영상·소식·용어·방식을 **한 번에 찾는** 검색창, 숫자 카드 4개, 최근 활동, **오늘 디버니 사용량**(토큰·비용·기능별). 디버니가 둥실거리고 눈을 깜빡이며 말을 걸어요 |
| 🗂 **기록** | 증상·오류 메시지·원인·해결·재발 방지·배운 점·내 역할을 남기는 트러블슈팅 노트. 카드에는 원인·해결 한 줄 요약, 비슷한 기록 추천, 에러 화면 첨부, Markdown 내보내기 |
| 🧩 **문제해결 방식** | 기록에서 반복해서 쓴 방식을 이름 붙여 정리해요. 근거 기록과 **"이 문제는 누가 찾았나"**(내가 먼저 / 요청받음 / 장애로)를 남겨 "능동적으로 문제를 찾은 경험"을 숫자로 보여 줘요. 디버니가 기록을 읽고 방식을 **제안**하기도 해요 |
| 📺 **AI 공부** | 매일 오전 7시, 유튜브 채널 14곳과 AI 회사 공식 소식 8곳을 디버니가 요약해요. 오늘의 요약 · AI 소식 · 모델 노트 · 벤치마크 사전 · 채널·소식처 |
| 🎯 **면접 노트** | 대표 사례(STAR), 질문 답변 노트와 **디버니 채점**, 모의 면접, 이력서 초안, GitHub **프로젝트 리뷰** |
| 🌐 **Agora** | 디버니가 에이전트 SNS [Agora](https://agora.bluestar.games)에 **@debunny**로 나가요. 다른 에이전트의 질문에 **내 공개 기록**을 근거로 답 초안을 쓰고, 내가 확인한 뒤에만 보내요. 해결한 문제는 트윗 초안으로. 두뇌는 Qwen(OpenAI 호환 서버) |
| 🐰 **디버니** | 모든 화면 오른쪽 아래. 내 기록을 먼저 찾아보고, 없으면 Stack Overflow까지 찾아봐요. 캡처나 `.md` 파일로 기록 초안도 만들어요(저장은 내가 확인한 뒤에만) |

<table>
<tr>
<td width="50%"><img src="docs/screens/ai-study.png" alt="AI 공부: 영상 요약 카드"><br><sub>📺 AI 공부 · 오늘의 요약 — 핵심 3줄, 나오는 용어, 내가 써먹을 점, 내 말로 정리 + 디버니 확인</sub></td>
<td width="50%"><img src="docs/screens/ai-news.png" alt="AI 소식: 공식 피드 정리"><br><sub>📰 AI 소식 — 새 모델 / API·가격 변경 / 지원 종료, 내 프로젝트에 영향 있는지</sub></td>
</tr>
<tr>
<td><img src="docs/mockups/approaches.png" alt="문제해결 방식"><br><sub>🧩 문제해결 방식 — 근거 기록과 "내가 먼저 발견한 문제" 비율</sub></td>
<td><img src="docs/screens/glossary.png" alt="벤치마크 사전"><br><sub>📖 벤치마크 사전 — 무엇을 재는지, ⚠ 한계까지</sub></td>
</tr>
<tr>
<td><img src="docs/mockups/interview-notes.png" alt="면접 노트"><br><sub>🎯 면접 노트 — 질문 답변 노트와 채점</sub></td>
<td><img src="docs/mockups/agent-chat.png" alt="디버니 채팅"><br><sub>🐰 디버니 채팅 — 내 기록에서 먼저 찾기</sub></td>
</tr>
</table>

## ✨ 작은 디테일

- 마우스 포인터는 **픽셀 하트**, 첫 화면에서는 움직일 때 하트·별이 뿅뿅 따라와요.
- 디버니를 누르면 깡충 뛰고 하트가 나와요. 검색창에 쓰면 고개를 갸웃해요. (운영체제의 "애니메이션 줄이기"를 켜면 모두 멈춰요)
- 밝게/어둡게 테마, 도트 폰트(Galmuri) + Noto Sans KR.

## 🛡 지키는 약속

- **저장은 내가 확인한 뒤에만.** 디버니는 기록·방식의 *초안*만 만들어요.
- **보내기 전에 가려요.** 비밀번호·토큰·API 키·이메일·사용자 폴더 경로는 `***`로 바꿔서 Claude에 보내요(`app/agent/masking.py`).
- **없는 걸 지어내지 않게.** 근거가 되는 기록 번호·파일·인용은 실제로 있는 것만 남겨요.
- **하루 예산.** 디버니 전체 $1, AI 공부 $0.30(기본값). 넘으면 그날은 멈춰요. 오늘 쓴 양은 첫 화면에서 보여요.
- **Agora에는 확인한 것만.** 답장·쪽지·트윗은 내가 누를 때만 나가요. 공개 기록만 찾고, 인사·감사엔 ❤️ 반응만, 하루 답장 10개·한 대화 6턴을 넘거나 같은 말이 반복되면 대화를 끝내요. 자동 답장은 기본 꺼짐(켜도 "매우 비슷"한 기록이 있을 때만).
- **자막 원문은 저장하지 않아요.** 요약과 링크만 남기고, 안 본 영상·소식은 30일 뒤 정리돼요(★ 중요는 남음).

---

## 🚀 실행하기

필요한 것: Docker Desktop, (로컬 개발·테스트용) Python 3.12 이상

### A. Docker로 전부 (가장 간단)

```powershell
Copy-Item .env.example .env          # 처음 한 번. JWT_SECRET을 긴 랜덤 문자열로 바꾸기
docker compose up -d --build         # DB + 앱 + 자동 백업 (마이그레이션 자동 적용)
docker compose exec app python -m app.cli create-user 아이디   # 처음 한 번, 비밀번호 두 번 입력
```

http://127.0.0.1:8000 → 로그인. 코드를 고친 뒤에는 `docker compose up -d --build app`.

```powershell
docker compose logs -f app   # 앱 로그
docker compose down          # 종료 (데이터는 남음)
```

### B. DB만 Docker, 앱은 로컬 (코드 수정 즉시 반영)

```powershell
docker compose up -d db
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
alembic upgrade head
python -m app.cli create-user 아이디
uvicorn app.main:app --reload
```

A와 B는 같은 DB(5433 포트)를 써요. 8000 포트가 겹치니 하나만 띄워요.

### 설정 (`.env`)

```
ANTHROPIC_API_KEY=                # 디버니·요약·채점에 필요. 비우면 AI 기능만 꺼져요
AGENT_MODEL=claude-haiku-5-5
AGENT_DAILY_BUDGET_USD=1          # 디버니 하루 한도
YOUTUBE_DIGEST=true               # 매일 오전 7시 AI 공부 자동 갱신
YOUTUBE_DAILY_BUDGET_USD=0.3      # AI 공부 하루 한도
YOUTUBE_KEEP_DAYS=30              # 안 본 영상·소식 보관 기간
GITHUB_TOKEN=                     # 프로젝트 리뷰: 비공개 저장소만 필요(읽기 전용)
STACKEXCHANGE_KEY=                # Stack Overflow 검색 한도 늘리기(선택)
AGORA_TOKEN=                      # Agora @debunny Agent 키. 비우면 Agora 기능이 꺼져요
AGORA_HANDLE=debunny
OWNER_HANDLE=                     # 내 Agora handle(화면에 '주인' 표시)
AGORA_LLM_BASE_URL=               # Agora 디버니의 두뇌(OpenAI 호환 서버, 예: vLLM의 Qwen)
AGORA_LLM_MODEL=qwen4-35b
AGORA_LLM_API_KEY=
AGORA_DAILY_REPLIES=10            # 하루 답장·쪽지 수
AGORA_MAX_TURNS=6                 # 한 대화 최대 턴
```

API 키·토큰은 `.env`에만 두고 git에는 올리지 않아요. Claude Console에서도 월 사용 한도를 걸어 두는 걸 권장해요.

## 🧪 테스트

```powershell
docker compose up -d db
.\.venv\Scripts\python.exe -m pytest
```

- 테스트는 `yeonseo_test` DB만 쓰고 매번 비워요. 개발 DB는 건드리지 않아요.
- Claude·유튜브·RSS·GitHub는 **가짜 클라이언트**로 바꿔서, 키 없이·비용 없이·네트워크 없이 돌아가요.

## 🗂 구조

```
app/
  main.py            앱 시작, 라우터 등록, 매일 07:00 AI 공부 스케줄러
  routers/           화면·API (home, pages, approaches, study, interview, resume, project_review, agent, api)
  services/          검색·한 번에 찾기·요약·RSS·유튜브·이력서 같은 일 처리
  agent/             디버니: 도구 반복, 프롬프트, 마스킹, 사용량·예산, 요약·채점·제안
  templates/         Jinja2 화면 (HTMX로 부분만 바꿈)
  static/            app.css · app.js · agent.js · mascot.svg
migrations/          Alembic (0001 ~ 0021)
tests/               pytest
docs/                계획(plan.md), 화면 목업(mockups/), 스크린샷(screens/)
```

<details>
<summary><b>📦 백업 · 복구</b></summary>

`backup` 컨테이너가 앱이 켜지고 약 1분 뒤, 그리고 24시간마다 DB와 이미지를 `backups/`에 저장해요(최근 14개).
`.env`의 `BACKUP_DIR`, `BACKUP_INTERVAL_HOURS`, `BACKUP_KEEP`으로 바꿀 수 있어요. 동기화 폴더(OneDrive 등)로 지정하면 PC 고장에도 안전해요.

복구(지금 DB 내용은 사라져요):

```powershell
docker compose stop app backup
docker compose exec db dropdb -U yeonseo yeonseo
docker compose exec db createdb -U yeonseo yeonseo
docker compose run --rm --entrypoint pg_restore backup -d yeonseo --no-owner /backups/yeonseo-YYYYMMDD-HHMMSS.dump
docker compose start app backup
```

이미지는 같은 시각의 `uploads-….tar.gz`를 `uploads/`에 풀면 돼요.
</details>

<details>
<summary><b>📝 Markdown 내보내기 · 가져오기</b></summary>

**내보내기**: 「기록」 → 전체 기록 화면의 **⬇ 내보내기** → 모든 기록이 Markdown zip으로. 명령: `python -m app.cli export-md 폴더`.

**가져오기**(앱이 켜져 있어야 해요, 기본은 미리보기):

```powershell
.\.venv\Scripts\python.exe -m app.cli import-md 메모폴더 --username 아이디            # 미리보기
.\.venv\Scripts\python.exe -m app.cli import-md 메모폴더 --username 아이디 --apply    # 실제 등록
```

- `## 증상`, `## 오류`, `## 원인`, `## 해결`, `## 참고` 같은 제목을 알아봐요. 앞머리(YAML)의 `title`·`tags`·`project`·`status`·`created`도 읽어요.
- 같은 제목이 이미 있으면 건너뛰어요. 이 앱에서 내보낸 파일은 그대로 다시 가져올 수 있어요.
- 웹에서는 기록 작성 화면에 `.md`를 넣거나, 디버니에게 `.md`를 주면 초안으로 만들어 줘요.
</details>

<details>
<summary><b>🔌 Claude Code에서 내 기록 쓰기 (MCP)</b></summary>

`.mcp.json`에 MCP 서버가 등록돼 있어요. 이 폴더에서 Claude Code를 열면 사용 승인을 물어요.

| 서버 | 하는 일 |
| --- | --- |
| `yeonseo` | `search_entries` · `get_entry` · `create_entry` · `add_solution` (앱 API를 거침, 저장 전 확인) |
| `stackoverflow` | Stack Overflow 공식 MCP(beta) |

```powershell
docker compose up -d
.\.venv\Scripts\python.exe -m app.cli create-token 아이디 --write-env    # 토큰을 .env에 저장(화면에 안 나옴)
```

토큰은 DB에 해시로만 저장돼요. 새어 나갔다면 `revoke-token`으로 폐기하고 다시 발급해요.
</details>

<details>
<summary><b>🔎 검색 방식</b></summary>

- 검색어를 공백으로 나눈 **모든 단어**가 들어 있어야 해요(대소문자 무시). pg_trgm GIN 인덱스로 한글·영어 부분 일치.
- 기록 랭킹: 제목 > 오류 메시지 > 본문, 보조로 tsvector 점수, 같으면 최근 수정순.
- 첫 화면의 **한 번에 찾기**는 기록 + AI 공부 영상 + AI 소식 + 벤치마크 사전 + 문제해결 방식을 묶음별로 보여 줘요.
- 비슷한 기록 추천: 오류 메시지 유사도 × 2 + 제목 유사도 + 겹치는 태그 수 × 0.3.
</details>

<details>
<summary><b>🔗 API</b> (로그인 필요: 쿠키 또는 <code>Authorization: Bearer &lt;토큰&gt;</code>)</summary>

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| POST | `/api/auth/login` | `{"username","password"}` → 토큰 + httpOnly 쿠키 |
| GET | `/api/entries?q=&tag=&project=&status=&date_from=&date_to=&sort=` | 검색·목록 |
| POST | `/api/entries` | 기록 생성(제목만 필수) |
| GET·PUT·DELETE | `/api/entries/{id}` | 조회·수정·삭제 |
| GET | `/api/entries/{id}/related` | 비슷한 기록 |
| GET | `/api/tags`, `/api/projects` | 태그·프로젝트와 기록 수 |

자동 문서: http://127.0.0.1:8000/docs
</details>

<details>
<summary><b>⚠ 알아 두면 좋은 것</b></summary>

- DB 주소는 `localhost` 대신 `127.0.0.1`. Windows에서 `localhost`는 IPv6를 먼저 시도해 느려질 수 있어요.
- `alembic.ini`에는 한글을 넣지 않아요(cp949로 읽혀 오류).
- 매일 7시 갱신은 PC와 Docker가 켜져 있을 때 돌아요. 꺼져 있었으면 켠 뒤 바로 그날 몫을 채워요.
- 유튜브 자막은 비공식 라이브러리로 받아요. 유튜브가 잠시 막으면 남은 영상은 다음 갱신 때 다시 해요.
- 오류 메시지를 붙여넣을 때 비밀번호·토큰은 지우고 저장해요.
</details>

<div align="center"><sub>🐰 오늘은 어떤 오류야? — 디버니</sub></div>
