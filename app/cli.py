"""관리 명령.

    python -m app.cli create-user <아이디>          # 비밀번호를 두 번 묻는다
    python -m app.cli create-user <아이디> --password-stdin   # 표준입력에서 비밀번호 한 줄

같은 아이디가 있으면 비밀번호만 바꾼다(비밀번호 재설정 용도).
"""

import argparse
import getpass
import sys

from sqlalchemy import select

from app.db import SessionLocal
from app.models import User
from app.security import hash_password

MIN_PASSWORD_LENGTH = 8


def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        # Windows PowerShell은 파이프로 넘길 때 맨 앞에 BOM(﻿)을 붙이므로 지운다.
        return sys.stdin.readline().lstrip("﻿").rstrip("\r\n")
    first = getpass.getpass("비밀번호: ")
    second = getpass.getpass("비밀번호 확인: ")
    if first != second:
        sys.exit("두 비밀번호가 다릅니다.")
    return first


def create_user(username: str, password: str) -> str:
    username = username.strip()
    if not username:
        raise ValueError("아이디를 입력하세요")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"비밀번호는 {MIN_PASSWORD_LENGTH}자 이상이어야 합니다")
    password_hash = hash_password(password)
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == username))
        if user is None:
            db.add(User(username=username, password_hash=password_hash))
            action = "생성"
        else:
            user.password_hash = password_hash
            action = "비밀번호 변경"
        db.commit()
    return action


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("create-user", help="로그인 계정을 만들거나 비밀번호를 바꾼다")
    p.add_argument("username")
    p.add_argument("--password-stdin", action="store_true")
    args = parser.parse_args(argv)

    if args.command == "create-user":
        try:
            action = create_user(args.username, _read_password(args.password_stdin))
        except ValueError as exc:
            sys.exit(str(exc))
        print(f"계정 '{args.username}' {action} 완료")


if __name__ == "__main__":
    main()
