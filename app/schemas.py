from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Status = Literal["unresolved", "resolved"]
Visibility = Literal["private", "public"]


class EntryIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    symptom: str = ""
    error_message: str = ""
    environment: str = ""
    cause: str = ""
    solution: str = ""
    status: Status = "unresolved"
    visibility: Visibility = "private"
    tags: list[str] = Field(default_factory=list)

    @field_validator("title")
    @classmethod
    def strip_title(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("제목은 비워 둘 수 없습니다")
        return v


class EntryOut(BaseModel):
    id: int
    title: str
    symptom: str
    error_message: str
    environment: str
    cause: str
    solution: str
    status: Status
    visibility: Visibility
    tags: list[str]
    created_at: datetime
    updated_at: datetime


class SearchHitOut(BaseModel):
    entry: EntryOut
    title_html: str
    snippet_html: str


class EntryListOut(BaseModel):
    total: int
    items: list[SearchHitOut]


class TagOut(BaseModel):
    name: str
    count: int


class LoginIn(BaseModel):
    username: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
