import logging
from contextlib import asynccontextmanager
from urllib.parse import quote

from fastapi import FastAPI, Request, status
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.config import DEFAULT_JWT_SECRET, get_settings
from app.agent import models as _agent_models  # noqa: F401  (테이블 매핑 등록)
from app.db import SessionLocal
from app.routers import agent, agora, api, approaches, auth, feed, home, interview, pages, project_review, resume, study
from app.security import LoginRequired
from app.services.agora import start_listener, stop_listener
from app.services.agora_inbox import make_handler, resume_pending
from app.services.study import start_scheduler
from app.templating import BASE_DIR

logger = logging.getLogger(__name__)



@asynccontextmanager
async def lifespan(_app: FastAPI):
    # AI 공부: 매일 07:00(한국 시간) 자동 갱신. 테스트에서는 YOUTUBE_DIGEST=false로 끈다
    if get_settings().youtube_digest:
        start_scheduler(SessionLocal, lambda s: agent.make_client(s), get_settings)
    # 디버니, Agora에 가다: 키가 있으면 메시지 수신(SSE)을 시작한다. 테스트에서는 AGORA_LISTEN=false
    s = get_settings()
    if s.agora_listen and s.agora_token:
        resume_pending(SessionLocal, get_settings)
        start_listener(s.agora_url, s.agora_token, s.agora_handle, make_handler(SessionLocal, get_settings))
    yield
    stop_listener()


app = FastAPI(title="404 Yeonseo", version="0.1.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
app.include_router(auth.router)
app.include_router(api.router)
app.include_router(agent.router)
app.include_router(interview.router)
app.include_router(resume.router)
app.include_router(project_review.router)
app.include_router(approaches.router)
app.include_router(study.router)
app.include_router(feed.router)
app.include_router(agora.router)
app.include_router(home.router)
app.include_router(pages.router)

if get_settings().jwt_secret == DEFAULT_JWT_SECRET:
    logger.warning("JWT_SECRET이 기본값입니다. .env에서 긴 랜덤 문자열로 바꾸세요.")


@app.exception_handler(LoginRequired)
def redirect_to_login(request: Request, exc: LoginRequired):
    target = f"/login?next={quote(exc.next_url, safe='')}"
    if request.headers.get("hx-request"):
        # HTMX 요청은 리다이렉트 대신 전체 페이지 이동을 지시한다.
        return RedirectResponse(target, status_code=status.HTTP_200_OK, headers={"HX-Redirect": target})
    return RedirectResponse(target, status_code=status.HTTP_303_SEE_OTHER)


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok"}
