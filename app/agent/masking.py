"""외부 LLM API로 보내기 전에 민감정보를 가린다(계획서: "외부 LLM API 전에 마스킹 단계 필수").

규칙 기반이라 완벽하지 않다. 흔한 형태(API 키, 토큰, 비밀번호 대입, 개인 키, 이메일, 사용자 폴더 경로)를 가린다.
"""

import re
from dataclasses import dataclass

# (이름, 정규식, 바꿀 문자열 또는 함수)
_RULES: list[tuple[str, re.Pattern, str]] = [
    ("개인 키", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
     "-----BEGIN PRIVATE KEY-----***-----END PRIVATE KEY-----"),
    ("Anthropic 키", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{10,}"), "sk-ant-***"),
    ("API 키", re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), "sk-***"),
    ("404 Yeonseo 토큰", re.compile(r"\by404_[A-Za-z0-9_\-]{10,}"), "y404_***"),
    ("GitHub 토큰", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}"), "gh_***"),
    ("AWS 키", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"), "AKIA***"),
    ("Slack 토큰", re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"), "xox***"),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"), "eyJ***.***.***"),
    ("Bearer 토큰", re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._\-~+/]{16,}=*"), r"\1 ***"),
    # password=..., "password": "...", DB_PASSWORD: ..., secret / api_key / token 대입
    ("비밀번호·시크릿", re.compile(
        r"(?i)(\b[\w.\-]*(?:password|passwd|pwd|secret|api[_-]?key|access[_-]?key|token)[\w\-]*\b\"?\s*[:=]\s*\"?)"
        r"([^\s\"',;]{3,})"), r"\1***"),
    # 접속 주소 안의 비밀번호: scheme://user:pass@host
    ("접속 주소 비밀번호", re.compile(r"\b([a-z][a-z0-9+.\-]*://[^\s:/@]+:)[^\s@/]+@"), r"\1***@"),
    ("이메일", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), "***@***"),
    # C:\Users\<이름>\  /Users/<이름>/  /home/<이름>/
    ("사용자 폴더", re.compile(r"(?i)\b([A-Z]:[\\/]+Users[\\/]+)[^\\/\s\"']+"), r"\1***"),
    ("사용자 폴더", re.compile(r"(/(?:home|Users)/)[^/\s\"']+"), r"\1***"),
]


@dataclass
class MaskResult:
    text: str
    found: dict[str, int]

    @property
    def count(self) -> int:
        return sum(self.found.values())

    def summary(self) -> str:
        return ", ".join(f"{name} {n}개" for name, n in self.found.items())


def mask_secrets(text: str) -> MaskResult:
    found: dict[str, int] = {}
    for name, pattern, repl in _RULES:
        text, n = pattern.subn(repl, text)
        if n:
            found[name] = found.get(name, 0) + n
    return MaskResult(text=text, found=found)
