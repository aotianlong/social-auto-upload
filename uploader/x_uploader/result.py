"""X 上传结果的本地 JSON 记录、错误类型与状态语义。"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from uploader.x_uploader.constants import TIMEZONE

X_TZ = ZoneInfo(TIMEZONE)


class XError(Exception):
    """带机器可读错误码的 X 发布错误。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def results_dir(account_file: str | Path) -> Path:
    path = Path(account_file).expanduser().resolve().parent / "x_results"
    path.mkdir(parents=True, exist_ok=True)
    return path


def new_result_file(account_file: str | Path) -> Path:
    now = datetime.now(X_TZ)
    return results_dir(account_file) / f"{now:%Y%m%d-%H%M%S}-{uuid4().hex[:8]}.json"


def new_result(account_name: str, content_type: str) -> dict:
    return {
        "platform": "x",
        "content_type": content_type,
        "account": account_name,
        "handle": None,
        "status": "preparing",
        "url": None,
        "urls": [],
        "post_ids": [],
        "article_id": None,
        "title": None,
        "text": None,
        "media": [],
        "scheduled_at": None,
        "published_at": None,
        "error": None,
        "error_code": None,
        "screenshots": [],
    }


def media_entry(path: str | Path, alt: str | None = None, **extra) -> dict:
    resolved = Path(path)
    entry = {
        "path": str(resolved),
        "alt": alt,
        "bytes": resolved.stat().st_size if resolved.is_file() else None,
    }
    entry.update(extra)
    return entry


def record_error(result: dict, exc: Exception) -> None:
    code = getattr(exc, "code", None) or "platform_error"
    result["error_code"] = code
    result["error"] = getattr(exc, "message", None) or str(exc)


def fail_result(result: dict, exc: Exception, *, submitted: bool = False) -> None:
    """按状态语义落定失败结果；已发布/部分发布状态不被覆盖。"""
    record_error(result, exc)
    if result.get("status") in {"published", "partial_published"}:
        return
    if getattr(exc, "code", None) == "platform_rejected":
        result["status"] = "failed"
    else:
        result["status"] = "submission_unknown" if submitted else "failed"


def write_result(result_file: Path, result: dict) -> None:
    result_file.parent.mkdir(parents=True, exist_ok=True)
    result_file.write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


async def capture_debug_screenshot(page, result_file: Path) -> str | None:
    screenshot = Path(result_file).with_suffix(".png")
    try:
        await page.screenshot(path=str(screenshot), timeout=15000)
    except Exception:
        return None
    return str(screenshot)


def report_prepare_counts(entries: list[tuple[int, int]]) -> None:
    """--prepare-only 时打印每条推文的加权长度与图片数量。"""
    for index, (weighted, media_count) in enumerate(entries, 1):
        label = f"推文 #{index}" if len(entries) > 1 else "推文"
        print(
            f"{label} 加权长度 {weighted}/280，图片 {media_count} 张",
            file=sys.stderr,
        )
