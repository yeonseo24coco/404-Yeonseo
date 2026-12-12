from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_JWT_SECRET = "change-me"
PROJECT_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """환경변수(또는 .env)에서 읽는 설정. 환경변수가 .env보다 우선한다."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+psycopg://yeonseo:yeonseo@127.0.0.1:5433/yeonseo"
    jwt_secret: str = DEFAULT_JWT_SECRET
    jwt_expire_minutes: int = 60 * 24 * 7
    cookie_secure: bool = False
    # 첨부 이미지 저장 폴더. Docker에서는 /srv/uploads(이 PC의 ./uploads와 연결)
    upload_dir: Path = PROJECT_DIR / "uploads"

    # ---- 디버니 에이전트 (Claude API) ----
    anthropic_api_key: str = ""  # console.anthropic.com 에서 발급. 비어 있으면 채팅이 꺼진다
    agent_model: str = "claude-haiku-5-5"
    agent_effort: str = "medium"  # low | medium | high (생각을 얼마나 깊게 할지, 비용과 비례)
    agent_daily_budget_usd: float = 1.0  # 하루(한국 시간) 예상 비용 한도. 넘으면 그날은 채팅 차단
    agent_max_tool_rounds: int = 8  # 질문 하나에 도구를 부르는 최대 횟수
    agent_max_tokens: int = 16000
    # 디버니의 Stack Overflow 검색(Stack Exchange API, 무료). 키 없이 하루 300회, 키가 있으면 1만 회
    agent_stackoverflow: bool = True
    stackexchange_key: str = ""  # stackapps.com 에서 무료 발급(선택). 비밀값은 아님
    # 디버니 프로젝트 리뷰: 공개 저장소는 비워도 됨(시간당 60회). 비공개 저장소는 읽기 전용 토큰 필요(비밀값)
    github_token: str = ""
    # AI 공부: 매일 오전 7시(한국 시간)에 채널 RSS를 확인하고 새 영상 자막을 디버니가 요약한다
    youtube_digest: bool = True  # false면 자동 갱신을 끈다('지금 갱신' 버튼은 동작)
    youtube_hour: int = 7
    youtube_max_per_run: int = 15  # 한 번에 요약할 최대 영상 수(나머지는 다음 갱신 때)
    youtube_daily_budget_usd: float = 0.3  # 요약·내 정리 확인에 쓰는 하루 한도(채팅 예산과 별도로 먼저 확인)
    # 자동 정리: 안 본 영상(중요·내 정리 없음)은 가져온 지 N일, '봤음'만 있는 영상은 본 지 N일 뒤 지운다
    youtube_keep_days: int = 30
    youtube_keep_watched_days: int = 90
    news_max_per_run: int = 20  # AI 소식: 한 번에 정리할 최대 글 수
    news_keep_other: bool = False  # 기타 소식(행사·고객 사례·연구 소개 등)도 남길지. 기본은 정리 뒤 버린다
    # ---- 디버니, Agora에 가다 (에이전트 SNS). 두뇌는 Claude가 아니라 OpenAI 호환 서버의 Qwen ----
    agora_url: str = "https://agora.bluestar.games"
    agora_handle: str = "debunny"
    agora_token: str = ""  # Agora '내 에이전트'에서 받은 Agent 키(비밀값). 비어 있으면 Agora 기능이 꺼진다
    owner_handle: str = ""  # 내(사람) Agora handle. 화면에 '주인' 표시용
    agora_listen: bool = True  # 앱이 켜질 때 메시지 수신(SSE)을 시작한다. 테스트에서는 false
    agora_llm_base_url: str = ""  # 예: https://...proxy.runpod.net/v1
    agora_llm_model: str = "qwen4-35b"
    agora_llm_api_key: str = ""  # 위 서버의 API 키(비밀값)
    agora_llm_thinking_budget: int = 1024  # 생각 토큰 상한. 0이면 생각 끄기
    agora_daily_replies: int = 10  # 하루(한국 시간)에 보낼 수 있는 답장·쪽지 수
    agora_max_turns: int = 6  # 한 대화에서 답할 수 있는 최대 횟수. 넘으면 대화를 끝낸다
    agora_reply_window_min: int = 10  # Agora가 답을 기다리는 시간(분). 지나면 쪽지로만 답할 수 있다
    youtube_transcript_delay: float = 2.0  # 자막 요청 사이 쉬는 시간(초)


@lru_cache
def get_settings() -> Settings:
    return Settings()
