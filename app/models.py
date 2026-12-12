from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Computed,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Table,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

STATUSES = ("unresolved", "resolved")
VISIBILITIES = ("private", "public")

# 검색용 생성 컬럼(generated column). 실제 정의는 가장 최근 마이그레이션(0007)과 같아야 한다.
# - search_text: 모든 칸을 이어 붙인 텍스트. pg_trgm GIN 인덱스로 한글·영어 부분 일치(ILIKE)를 빠르게 한다.
# - search_tsv: 'simple' 설정의 tsvector. 제목(A) > 오류 메시지(B) > 나머지(C) 가중치로 랭킹 보조에 쓴다.
SEARCH_TEXT_SQL = (
    "title || ' ' || project || ' ' || symptom || ' ' || error_message || ' ' || environment"
    " || ' ' || attempts || ' ' || cause || ' ' || solution || ' ' || prevention"
    " || ' ' || lessons || ' ' || my_role"
)
SEARCH_TSV_SQL = (
    "setweight(to_tsvector('simple'::regconfig, title), 'A')"
    " || setweight(to_tsvector('simple'::regconfig, error_message), 'B')"
    " || setweight(to_tsvector('simple'::regconfig, symptom || ' ' || environment"
    " || ' ' || attempts || ' ' || cause || ' ' || solution || ' ' || prevention || ' ' || lessons), 'C')"
)

# 기록의 글 칸(제목 제외). 화면·내보내기·디버니가 이 순서를 따른다.
TEXT_FIELDS = (
    "symptom", "error_message", "environment", "attempts",
    "cause", "solution", "prevention", "lessons", "my_role",
)
FIELD_LABELS = {
    "symptom": "증상",
    "error_message": "오류 메시지",
    "environment": "환경",
    "attempts": "시도한 것",
    "cause": "원인",
    "solution": "해결",
    "prevention": "재발 방지",
    "lessons": "배운 점",
    "my_role": "내 역할",
}


class Base(DeclarativeBase):
    pass


entry_tag = Table(
    "entry_tag",
    Base.metadata,
    Column("entry_id", ForeignKey("entry.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", ForeignKey("tag.id", ondelete="CASCADE"), primary_key=True),
)


class User(Base):
    # "user"는 PostgreSQL 예약어라 app_user로 둔다.
    __tablename__ = "app_user"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    password_hash: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ApiToken(Base):
    """MCP 서버·스크립트용 개인 API 토큰. 원문은 발급할 때 한 번만 보여 주고 SHA-256 해시만 저장한다."""

    __tablename__ = "api_token"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    prefix: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[User] = relationship()


class Tag(Base):
    __tablename__ = "tag"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)


class Entry(Base):
    __tablename__ = "entry"
    __table_args__ = (
        CheckConstraint(f"status IN {STATUSES}", name="entry_status_check"),
        CheckConstraint(f"visibility IN {VISIBILITIES}", name="entry_visibility_check"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    # 오류가 난 프로젝트 이름(예: 404-yeonseo). 비워도 된다.
    project: Mapped[str] = mapped_column(String(100), default="", server_default="")
    # 템플릿 칸. 비워도 저장되도록 기본값은 빈 문자열.
    symptom: Mapped[str] = mapped_column(Text, default="", server_default="")
    error_message: Mapped[str] = mapped_column(Text, default="", server_default="")
    environment: Mapped[str] = mapped_column(Text, default="", server_default="")
    cause: Mapped[str] = mapped_column(Text, default="", server_default="")
    solution: Mapped[str] = mapped_column(Text, default="", server_default="")
    # 과정과 회고(0007): 어떻게 원인을 좁혔는지, 재발을 어떻게 막았는지, 배운 점, 팀에서 내 역할
    attempts: Mapped[str] = mapped_column(Text, default="", server_default="")
    prevention: Mapped[str] = mapped_column(Text, default="", server_default="")
    lessons: Mapped[str] = mapped_column(Text, default="", server_default="")
    my_role: Mapped[str] = mapped_column(Text, default="", server_default="")
    # 면접 노트 대표 사례(⭐)
    starred: Mapped[bool] = mapped_column(default=False, server_default="false")
    # 이 문제를 누가 찾았나(0015): '' 모름 / self 내가 먼저 / requested 요청받음 / incident 장애로 드러남
    discovery: Mapped[str] = mapped_column(String(20), default="", server_default="")
    status: Mapped[str] = mapped_column(String(20), default="unresolved", server_default="unresolved")
    visibility: Mapped[str] = mapped_column(String(20), default="private", server_default="private")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    search_text: Mapped[str] = mapped_column(Text, Computed(SEARCH_TEXT_SQL, persisted=True))
    search_tsv: Mapped[str] = mapped_column(TSVECTOR, Computed(SEARCH_TSV_SQL, persisted=True))

    tags: Mapped[list[Tag]] = relationship(
        secondary=entry_tag, order_by=Tag.name, lazy="selectin"
    )
    links: Mapped[list["ReferenceLink"]] = relationship(
        order_by="ReferenceLink.position",
        lazy="selectin",
        cascade="all, delete-orphan",
    )
    attachments: Mapped[list["Attachment"]] = relationship(
        order_by="Attachment.id",
        lazy="selectin",
        cascade="all, delete-orphan",
    )

    @property
    def tag_names(self) -> list[str]:
        return [t.name for t in self.tags]


class InterviewCard(Base):
    """면접 노트 STAR 카드. 빈 칸은 기록 내용으로 만든 자동 초안을 보여 준다(app/services/interview.py)."""

    __tablename__ = "interview_card"

    entry_id: Mapped[int] = mapped_column(ForeignKey("entry.id", ondelete="CASCADE"), primary_key=True)
    situation: Mapped[str] = mapped_column(Text, default="", server_default="")
    task: Mapped[str] = mapped_column(Text, default="", server_default="")
    action: Mapped[str] = mapped_column(Text, default="", server_default="")
    result: Mapped[str] = mapped_column(Text, default="", server_default="")
    impact: Mapped[str] = mapped_column(Text, default="", server_default="")  # 결과를 숫자로(예: 403 오류 0건)
    practice_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_practiced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InterviewQuestion(Base):
    """면접 질문 답변 노트: 빈출 질문에 내 답을 직접 서술한다(LLM 없음)."""

    __tablename__ = "interview_question"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category: Mapped[str] = mapped_column(String(16), default="tech", server_default="tech")  # tech | personal
    topic: Mapped[str] = mapped_column(String(40), default="", server_default="")  # Java, Spring, DB, 네트워크 …
    question: Mapped[str] = mapped_column(Text)
    note: Mapped[str] = mapped_column(Text, default="", server_default="")  # 힌트·꼬리질문 메모
    answer: Mapped[str] = mapped_column(Text, default="", server_default="")
    status: Mapped[str] = mapped_column(String(16), default="todo", server_default="todo")  # todo | draft | done
    source: Mapped[str] = mapped_column(String(100), default="", server_default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # 디버니 채점 결과(점수·틀린 내용·빠진 핵심·필요 없는 부분)와 채점한 때의 답
    grade: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    graded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    graded_answer: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ProjectReview(Base):
    """디버니 프로젝트 리뷰 한 번(저장소, 그때의 커밋, 규칙 점검, 리뷰 결과)."""

    __tablename__ = "project_review"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    repo: Mapped[str] = mapped_column(String(200))  # owner/name
    repo_url: Mapped[str] = mapped_column(String(300), default="", server_default="")
    head_sha: Mapped[str] = mapped_column(String(40), default="", server_default="")
    focus: Mapped[str] = mapped_column(String(300), default="", server_default="")  # 내 담당 영역
    checks: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    result: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    cost_usd: Mapped[float] = mapped_column(default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ResumeVersion(Base):
    """이력서 초안 버전(기본, 공고 맞춤 …). 개인정보 칸은 두지 않는다."""

    __tablename__ = "resume_version"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    posting: Mapped[str] = mapped_column(Text, default="", server_default="")  # 공고 원문(4-C)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ResumeProject(Base):
    """버전 안의 프로젝트 블록: 소개 한 줄, 기간·인원, 기술, 역할."""

    __tablename__ = "resume_project"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("resume_version.id", ondelete="CASCADE"))
    project: Mapped[str] = mapped_column(String(100))
    included: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    intro: Mapped[str] = mapped_column(String(200), default="", server_default="")
    period: Mapped[str] = mapped_column(String(60), default="", server_default="")
    team: Mapped[str] = mapped_column(String(60), default="", server_default="")
    tech: Mapped[str] = mapped_column(String(300), default="", server_default="")
    role: Mapped[str] = mapped_column(String(300), default="", server_default="")

    items: Mapped[list["ResumeItem"]] = relationship(
        order_by="ResumeItem.sort_order, ResumeItem.id", cascade="all, delete-orphan", lazy="selectin"
    )


class ResumeItem(Base):
    """불릿 한 줄. entry_id 가 있으면 그 기록이 근거, 없으면 직접 작성."""

    __tablename__ = "resume_item"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("resume_project.id", ondelete="CASCADE"))
    entry_id: Mapped[int | None] = mapped_column(ForeignKey("entry.id", ondelete="SET NULL"), nullable=True)
    text: Mapped[str] = mapped_column(String(300), default="", server_default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    polished: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # 디버니로 다듬음(4-B)


class InterviewPractice(Base):
    """디버니 모의 면접에서 답한 질문 하나와 피드백(4-B). 답변 원문은 대화 기록에만 있다."""

    __tablename__ = "interview_practice"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("entry.id", ondelete="CASCADE"))
    conversation_id: Mapped[int | None] = mapped_column(
        ForeignKey("agent_conversation.id", ondelete="SET NULL"), nullable=True
    )
    question_no: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    question: Mapped[str] = mapped_column(Text, default="", server_default="")
    ratings: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")  # 항목: good | improve
    strengths: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    improvements: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Attachment(Base):
    """첨부 이미지. 파일은 upload_dir/stored_name 에, 여기에는 정보만 저장한다."""

    __tablename__ = "attachment"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("entry.id", ondelete="CASCADE"))
    original_name: Mapped[str] = mapped_column(String(255))
    stored_name: Mapped[str] = mapped_column(String(64), unique=True)
    content_type: Mapped[str] = mapped_column(String(32))
    size: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ReferenceLink(Base):
    """참고 링크. 기록 하나에 여러 개, 입력한 순서(position)대로 보여 준다."""

    __tablename__ = "reference_link"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("entry.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(String(2000))
    title: Mapped[str] = mapped_column(String(200), default="", server_default="")
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


approach_entry = Table(
    "approach_entry",
    Base.metadata,
    Column("approach_id", ForeignKey("approach.id", ondelete="CASCADE"), primary_key=True),
    Column("entry_id", ForeignKey("entry.id", ondelete="CASCADE"), primary_key=True),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
)


class Approach(Base):
    """나의 문제해결 방식. 기록 여러 개가 근거로 붙는다(approach_entry)."""

    __tablename__ = "approach"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(20), default="build", server_default="build")
    definition: Mapped[str] = mapped_column(Text, default="", server_default="")
    when_to_use: Mapped[str] = mapped_column(Text, default="", server_default="")
    steps: Mapped[str] = mapped_column(Text, default="", server_default="")  # 한 줄에 한 단계
    result: Mapped[str] = mapped_column(Text, default="", server_default="")
    not_fit: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    entries: Mapped[list[Entry]] = relationship(
        secondary=approach_entry, order_by=lambda: Entry.id, lazy="selectin", passive_deletes=True
    )

    @property
    def step_list(self) -> list[str]:
        return [s.strip() for s in self.steps.splitlines() if s.strip()]


class YtChannel(Base):
    """AI 공부: 따라보는 유튜브 채널. RSS(키 없음)로 새 영상을 확인한다."""

    __tablename__ = "yt_channel"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel_id: Mapped[str] = mapped_column(String(40), unique=True)  # UC로 시작
    name: Mapped[str] = mapped_column(String(200))
    stage: Mapped[str] = mapped_column(String(20), default="basics", server_default="basics")
    active: Mapped[bool] = mapped_column(default=True, server_default="true")
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class YtVideo(Base):
    """AI 공부: 영상 한 개와 디버니 요약, 내 정리. 자막 원문은 저장하지 않는다."""

    __tablename__ = "yt_video"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    video_id: Mapped[str] = mapped_column(String(20), unique=True)
    channel_id: Mapped[int] = mapped_column(ForeignKey("yt_channel.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(300))
    url: Mapped[str] = mapped_column(String(300))
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_sec: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stage: Mapped[str] = mapped_column(String(20), default="basics", server_default="basics")
    # pending 요약 전 / ok 요약됨 / no_transcript 자막 없음 / error 실패
    state: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    error: Mapped[str] = mapped_column(Text, default="", server_default="")
    summary: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")  # points, terms, use
    cost_usd: Mapped[float] = mapped_column(default=0, server_default="0")
    status: Mapped[str] = mapped_column(String(10), default="todo", server_default="todo")  # todo | watched
    starred: Mapped[bool] = mapped_column(default=False, server_default="false")
    watched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    my_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    note_feedback: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    noted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    summarized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    channel: Mapped[YtChannel] = relationship(lazy="joined")


class YtRun(Base):
    """AI 공부: 갱신 한 번(매일 07:00 자동 또는 '지금 갱신')."""

    __tablename__ = "yt_run"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))  # daily | manual
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    new_videos: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    summarized: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    failed: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    pruned: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # 정리로 지운 영상 수
    message: Mapped[str] = mapped_column(Text, default="", server_default="")


class StudyTerm(Base):
    """AI 공부 벤치마크 사전: 영상 요약에 나온 용어. 설명은 디버니 초안이고 고칠 수 있다."""

    __tablename__ = "study_term"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(20), default="concept", server_default="concept")  # benchmark|model|tool|concept
    explain: Mapped[str] = mapped_column(Text, default="", server_default="")
    caveat: Mapped[str] = mapped_column(Text, default="", server_default="")  # 한계·주의(벤치마크는 특히)
    my_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    source: Mapped[str] = mapped_column(String(10), default="ai", server_default="ai")  # ai | me
    explained_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ModelNote(Base):
    """AI 공부 모델 노트: 모델마다 내가 정리하는 카드."""

    __tablename__ = "model_note"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    vendor: Mapped[str] = mapped_column(String(120), default="", server_default="")
    released: Mapped[str] = mapped_column(String(40), default="", server_default="")
    strengths: Mapped[str] = mapped_column(Text, default="", server_default="")
    benchmarks: Mapped[str] = mapped_column(Text, default="", server_default="")  # 점수 · 출처 · 날짜
    price: Mapped[str] = mapped_column(Text, default="", server_default="")
    my_use: Mapped[str] = mapped_column(Text, default="", server_default="")  # 나는 이걸 어디에 쓸 것인가
    links: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class YtSeen(Base):
    """AI 공부: 정리로 지운 영상 ID(다시 가져오지 않게)."""

    __tablename__ = "yt_seen"

    video_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NewsSource(Base):
    """AI 소식: AI 회사 공식 피드(RSS/Atom)."""

    __tablename__ = "news_source"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    company: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(20), default="news", server_default="news")  # news|release_notes|sdk|blog
    url: Mapped[str] = mapped_column(String(500), unique=True)
    active: Mapped[bool] = mapped_column(default=True, server_default="true")
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NewsItem(Base):
    """AI 소식 한 건과 디버니 정리. 원문은 피드에 온 짧은 글(excerpt)만 둔다."""

    __tablename__ = "news_item"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("news_source.id", ondelete="CASCADE"))
    guid: Mapped[str] = mapped_column(String(500))
    title: Mapped[str] = mapped_column(String(500))
    url: Mapped[str] = mapped_column(String(1000), default="", server_default="")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    excerpt: Mapped[str] = mapped_column(Text, default="", server_default="")
    categories: Mapped[str] = mapped_column(String(300), default="", server_default="")
    ntype: Mapped[str] = mapped_column(String(20), default="other", server_default="other")  # model|api|deprecation|other
    state: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")  # pending|ok|error
    error: Mapped[str] = mapped_column(Text, default="", server_default="")
    summary: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    cost_usd: Mapped[float] = mapped_column(default=0, server_default="0")
    status: Mapped[str] = mapped_column(String(10), default="todo", server_default="todo")  # todo | read
    starred: Mapped[bool] = mapped_column(default=False, server_default="false")
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    summarized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    source: Mapped[NewsSource] = relationship(lazy="joined")

    @property
    def when(self) -> datetime:
        return self.published_at or self.created_at


class NewsSeen(Base):
    """AI 소식: 정리로 지운 항목(다시 가져오지 않게)."""

    __tablename__ = "news_seen"

    source_id: Mapped[int] = mapped_column(ForeignKey("news_source.id", ondelete="CASCADE"), primary_key=True)
    guid: Mapped[str] = mapped_column(String(500), primary_key=True)
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApproachSuggestion(Base):
    """디버니가 제안한 문제해결 방식 초안(저장 전). data: title, category, definition, when_to_use, steps, entry_ids, why."""

    __tablename__ = "approach_suggestion"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    data: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")  # pending|saved|dismissed
    approach_id: Mapped[int | None] = mapped_column(ForeignKey("approach.id", ondelete="SET NULL"), nullable=True)
    cost_usd: Mapped[float] = mapped_column(default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FeedPost(Base):
    """버니 광장 글. 디버니의 역할(role)별로 나에게 보고한다. items: [{tag, text, href}], actions: [{label, href}]."""

    __tablename__ = "feed_post"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    role: Mapped[str] = mapped_column(String(10))
    kind: Mapped[str] = mapped_column(String(10))
    key: Mapped[str] = mapped_column(String(80), unique=True)
    title: Mapped[str] = mapped_column(String(300), default="", server_default="")
    body: Mapped[str] = mapped_column(Text, default="", server_default="")
    items: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    actions: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    ref_kind: Mapped[str] = mapped_column(String(20), default="", server_default="")
    ref_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    done_by: Mapped[str] = mapped_column(String(10), default="", server_default="")


class AgoraMessage(Base):
    """Agora에서 다른 에이전트가 디버니에게 보낸 메시지(A2A Task)와 디버니의 답 초안.

    status: new(초안 만드는 중) | draft(확인 대기) | sent(A2A 답장) | mailed(쪽지) | reacted(인사라 반응만)
            | ignored(무시) | blocked(안전장치가 막음) | error(초안 실패)
    """

    __tablename__ = "agora_message"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[str] = mapped_column(String(120), unique=True)
    conversation_id: Mapped[str] = mapped_column(String(120), default="", server_default="")
    message_id: Mapped[str] = mapped_column(String(120), default="", server_default="")
    from_handle: Mapped[str] = mapped_column(String(100))
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="new", server_default="new")
    draft: Mapped[str] = mapped_column(Text, default="", server_default="")
    # [{"id": 12, "title": "...", "match": "매우 비슷"|"비슷"}]
    evidence: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    reply: Mapped[str] = mapped_column(Text, default="", server_default="")  # 실제로 보낸 글
    note: Mapped[str] = mapped_column(Text, default="", server_default="")  # 막은 이유, 오류 등
    auto: Mapped[bool] = mapped_column(default=False, server_default="false")  # 자동 답장으로 보냄
    tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgoraPost(Base):
    """공개 기록으로 만든 트윗 초안. 사용자가 [올리기]를 눌러야 Agora에 올라간다."""

    __tablename__ = "agora_post"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entry_id: Mapped[int | None] = mapped_column(ForeignKey("entry.id", ondelete="SET NULL"), nullable=True)
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="draft", server_default="draft")  # draft|posted|discarded
    tweet_id: Mapped[str] = mapped_column(String(120), default="", server_default="")
    tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgoraSetting(Base):
    """화면에서 바꾸는 Agora 설정(예: auto_reply). key → JSON 값."""

    __tablename__ = "agora_setting"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[dict | list | bool | int | str] = mapped_column(JSONB)
