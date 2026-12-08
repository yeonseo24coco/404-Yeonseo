from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.templating import Jinja2Templates

from app.markdown_render import render_markdown

BASE_DIR = Path(__file__).resolve().parent

STATUS_LABELS = {"unresolved": "미해결", "resolved": "해결"}
VISIBILITY_LABELS = {"private": "비공개", "public": "공개"}

KST = timezone(timedelta(hours=9), "KST")


def format_kst(value: datetime, fmt: str = "%Y-%m-%d %H:%M") -> str:
    """DB에는 UTC로 저장되고, 화면에는 한국 시간으로 보여 준다."""
    return value.astimezone(KST).strftime(fmt)


templates = Jinja2Templates(directory=BASE_DIR / "templates")
templates.env.filters["markdown"] = render_markdown
templates.env.filters["kst"] = format_kst
templates.env.globals["STATUS_LABELS"] = STATUS_LABELS
templates.env.globals["VISIBILITY_LABELS"] = VISIBILITY_LABELS
