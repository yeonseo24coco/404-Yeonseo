from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Status = Literal["unresolved", "resolved"]
Visibility = Literal["private", "public"]

MAX_LINKS = 20


class LinkIn(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    title: str = Field(default="", max_length=200)

    @field_validator("url")
    @classmethod
    def http_only(cls, v: str) -> str:
        v = v.strip()
        # javascript: 같은 위험한 주소를 막기 위해 http(s)만 허용한다.
        if not v.lower().startswith(("http://", "https://")) or any(c.isspace() for c in v):
            raise ValueError("링크는 http:// 또는 https:// 로 시작해야 합니다")
        return v

    @field_validator("title")
    @classmethod
    def strip_title(cls, v: str) -> str:
        return v.strip()


class EntryIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    project: str = Field(default="", max_length=100)
    symptom: str = ""
    error_message: str = ""
    environment: str = ""
    cause: str = ""
    solution: str = ""
    attempts: str = ""
    prevention: str = ""
    lessons: str = ""
    my_role: str = ""
    status: Status = "unresolved"
    visibility: Visibility = "private"
    tags: list[str] = Field(default_factory=list)
    links: list[LinkIn] = Field(default_factory=list, max_length=MAX_LINKS)
    # 새로 만들 때만 쓴다(기존 메모 import 시 원래 작성일 유지). 수정할 때는 무시한다.
    created_at: datetime | None = None

    @field_validator("title")
    @classmethod
    def strip_title(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("제목은 비워 둘 수 없습니다")
        return v

    @field_validator("project")
    @classmethod
    def normalize_project(cls, v: str) -> str:
        return " ".join(v.split())  # 앞뒤·중복 공백 정리(대소문자는 그대로)


class LinkOut(BaseModel):
    url: str
    title: str


class AttachmentOut(BaseModel):
    id: int
    url: str
    original_name: str
    content_type: str
    size: int


class EntryOut(BaseModel):
    id: int
    title: str
    project: str = ""
    symptom: str
    error_message: str
    environment: str
    cause: str
    solution: str
    attempts: str = ""
    prevention: str = ""
    lessons: str = ""
    my_role: str = ""
    starred: bool = False
    status: Status
    visibility: Visibility
    tags: list[str]
    links: list[LinkOut]
    attachments: list[AttachmentOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class SearchHitOut(BaseModel):
    entry: EntryOut
    title_html: str
    snippet_html: str


class EntryListOut(BaseModel):
    total: int
    items: list[SearchHitOut]


class RelatedOut(BaseModel):
    id: int
    title: str
    status: Status
    tags: list[str]
    score: float
    reason: str


class TagOut(BaseModel):
    name: str
    count: int


class ProjectOut(BaseModel):
    name: str
    count: int


class LoginIn(BaseModel):
    username: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
