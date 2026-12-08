"""관리 명령.

    python -m app.cli create-user <아이디>                  # 비밀번호를 두 번 묻는다
    python -m app.cli create-user <아이디> --password-stdin # 표준입력에서 비밀번호 한 줄
    python -m app.cli export-md <폴더>                     # 모든 기록을 Markdown 파일로 저장
    python -m app.cli import-md <파일|폴더>... --username <아이디> [--apply]
    python -m app.cli create-token <아이디> --name claude-code [--write-env]
    python -m app.cli list-tokens <아이디>
    python -m app.cli revoke-token <아이디> <토큰 번호>

create-user: 같은 아이디가 있으면 비밀번호만 바꾼다(비밀번호 재설정 용도).
import-md: 기본은 미리보기. 실행 중인 앱(--url)의 API로 등록한다.
create-token: MCP 서버용 API 토큰. 원문은 한 번만 보여 준다. --write-env면 .env의 YEONSEO_API_TOKEN에 저장.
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
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
ENV_TOKEN_KEY = "YEONSEO_API_TOKEN"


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


def _get_user(db, username: str) -> User:
    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        sys.exit(f"계정 '{username}'이 없습니다.")
    return user


def write_env_value(env_file: Path, key: str, value: str) -> None:
    """.env에서 key 줄을 바꾸거나, 없으면 끝에 추가한다(다른 줄은 그대로)."""
    lines = env_file.read_text(encoding="utf-8").splitlines() if env_file.exists() else []
    new_line = f"{key}={value}"
    for i, line in enumerate(lines):
        if line.split("=", 1)[0].strip() == key:
            lines[i] = new_line
            break
    else:
        lines += ["", "# MCP 서버가 API를 부를 때 쓰는 개인 토큰 (python -m app.cli create-token 으로 발급)", new_line]
    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def create_token_cmd(username: str, name: str, write_env: bool) -> None:
    from app.services.tokens import create_token

    with SessionLocal() as db:
        row, raw = create_token(db, _get_user(db, username), name)
    print(f"토큰 #{row.id} '{row.name}' 발급 완료.")
    if write_env:
        write_env_value(ENV_FILE, ENV_TOKEN_KEY, raw)
        print(f"{ENV_FILE} 의 {ENV_TOKEN_KEY} 에 저장했습니다. (화면에는 표시하지 않음)")
    else:
        print("아래 토큰은 지금 한 번만 보입니다. 안전한 곳에 보관하세요:")
        print(raw)


def list_tokens_cmd(username: str) -> None:
    from app.services.tokens import list_tokens
    from app.templating import format_kst

    with SessionLocal() as db:
        rows = list_tokens(db, _get_user(db, username))
    if not rows:
        print("발급한 토큰이 없습니다.")
    for r in rows:
        state = f"폐기됨 {format_kst(r.revoked_at)}" if r.revoked_at else "사용 가능"
        used = format_kst(r.last_used_at) if r.last_used_at else "-"
        print(f"#{r.id} {r.name} ({r.prefix}…) 발급 {format_kst(r.created_at)} · 마지막 사용 {used} · {state}")


def revoke_token_cmd(username: str, token_id: int) -> None:
    from app.services.tokens import revoke_token

    with SessionLocal() as db:
        ok = revoke_token(db, _get_user(db, username), token_id)
    print(f"토큰 #{token_id} 폐기 완료." if ok else f"토큰 #{token_id}을 찾을 수 없거나 이미 폐기됐습니다.")


def export_markdown(out_dir: Path) -> int:
    from app.services.markdown_io import export_all

    out_dir.mkdir(parents=True, exist_ok=True)
    with SessionLocal() as db:
        files = export_all(db)
    for name, content in files:
        target = out_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)  # attachments/0001/ 같은 하위 폴더
        target.write_bytes(content)
    return sum(1 for name, _ in files if name.endswith(".md"))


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
            default_project=(args.project or "").strip(),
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
    p.add_argument("--project", help="메모에 프로젝트가 없을 때 넣을 프로젝트 이름")
    p.add_argument("--allow-duplicates", action="store_true", help="같은 제목이 있어도 등록")
    p.add_argument("--no-mtime", action="store_true", help="작성일이 없을 때 파일 수정 시각을 쓰지 않음")

    p = sub.add_parser("create-token", help="MCP 서버용 API 토큰을 발급한다")
    p.add_argument("username")
    p.add_argument("--name", default="claude-code", help="토큰 이름(용도)")
    p.add_argument("--write-env", action="store_true", help="화면에 출력하지 않고 .env에 저장")

    p = sub.add_parser("list-tokens", help="발급한 API 토큰 목록")
    p.add_argument("username")

    p = sub.add_parser("revoke-token", help="API 토큰을 폐기한다")
    p.add_argument("username")
    p.add_argument("token_id", type=int)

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
    elif args.command == "create-token":
        create_token_cmd(args.username, args.name, args.write_env)
    elif args.command == "list-tokens":
        list_tokens_cmd(args.username)
    elif args.command == "revoke-token":
        revoke_token_cmd(args.username, args.token_id)


if __name__ == "__main__":
    main()
