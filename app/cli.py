"""관리 명령.

    python -m app.cli create-user <아이디>                  # 비밀번호를 두 번 묻는다
    python -m app.cli create-user <아이디> --password-stdin # 표준입력에서 비밀번호 한 줄
    python -m app.cli export-md <폴더>                     # 모든 기록을 Markdown 파일로 저장
    python -m app.cli import-md <파일|폴더>... --username <아이디> [--apply]

create-user: 같은 아이디가 있으면 비밀번호만 바꾼다(비밀번호 재설정 용도).
import-md: 기본은 미리보기. 실행 중인 앱(--url)의 API로 등록한다.
"""

import argparse
import getpass
import sys
from pathlib import Path

from sqlalchemy import select

from app.db import SessionLocal
from app.models import User
from app.security import hash_password

MIN_PASSWORD_LENGTH = 8


def _read_password(from_stdin: bool, confirm: bool = True) -> str:
    if from_stdin:
        # Windows PowerShell은 파이프로 넘길 때 맨 앞에 BOM(﻿)을 붙이므로 지운다.
        return sys.stdin.readline().lstrip("﻿").rstrip("\r\n")
    first = getpass.getpass("비밀번호: ")
    if not confirm:
        return first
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


def export_markdown(out_dir: Path) -> int:
    from app.services.markdown_io import export_all

    out_dir.mkdir(parents=True, exist_ok=True)
    with SessionLocal() as db:
        files = export_all(db)
    for name, content in files:
        (out_dir / name).write_text(content, encoding="utf-8", newline="\n")
    return len(files)


def import_markdown(args: argparse.Namespace) -> None:
    import httpx

    from app.importer import apply_import, collect_files, format_report, plan_import

    files = collect_files([Path(p) for p in args.paths])
    if not files:
        sys.exit("가져올 .md 파일이 없습니다.")
    password = _read_password(args.password_stdin, confirm=False)
    with httpx.Client(base_url=args.url, timeout=30) as client:
        try:
            res = client.post("/api/auth/login", json={"username": args.username, "password": password})
        except httpx.ConnectError:
            sys.exit(f"앱에 연결할 수 없습니다: {args.url} (앱이 켜져 있는지 확인하세요)")
        if res.status_code != 200:
            sys.exit("로그인 실패: 아이디 또는 비밀번호를 확인하세요.")
        client.headers["Authorization"] = f"Bearer {res.json()['access_token']}"
        report = plan_import(
            client,
            files,
            extra_tags=args.tag or [],
            skip_existing=not args.allow_duplicates,
            use_mtime=not args.no_mtime,
        )
        if args.apply:
            apply_import(client, report)
    print(format_report(report, applied=args.apply))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("create-user", help="로그인 계정을 만들거나 비밀번호를 바꾼다")
    p.add_argument("username")
    p.add_argument("--password-stdin", action="store_true")

    p = sub.add_parser("export-md", help="모든 기록을 Markdown 파일로 저장한다")
    p.add_argument("out_dir", type=Path)

    p = sub.add_parser("import-md", help="Markdown 메모를 API로 일괄 등록한다(기본: 미리보기)")
    p.add_argument("paths", nargs="+", help=".md 파일 또는 폴더(하위 폴더 포함)")
    p.add_argument("--username", required=True)
    p.add_argument("--password-stdin", action="store_true")
    p.add_argument("--url", default="http://127.0.0.1:8000", help="앱 주소")
    p.add_argument("--apply", action="store_true", help="미리보기 대신 실제로 등록")
    p.add_argument("--tag", action="append", help="모든 기록에 붙일 태그(여러 번 사용 가능)")
    p.add_argument("--allow-duplicates", action="store_true", help="같은 제목이 있어도 등록")
    p.add_argument("--no-mtime", action="store_true", help="작성일이 없을 때 파일 수정 시각을 쓰지 않음")

    args = parser.parse_args(argv)

    if args.command == "create-user":
        try:
            action = create_user(args.username, _read_password(args.password_stdin))
        except ValueError as exc:
            sys.exit(str(exc))
        print(f"계정 '{args.username}' {action} 완료")
    elif args.command == "export-md":
        count = export_markdown(args.out_dir)
        print(f"{count}건을 {args.out_dir} 에 저장했습니다.")
    elif args.command == "import-md":
        import_markdown(args)


if __name__ == "__main__":
    main()
