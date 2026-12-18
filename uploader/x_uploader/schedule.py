"""X 定时发布时间的本地校验（按 Asia/Shanghai 解释）。"""
from __future__ import annotations

from datetime import datetime, timedelta

from uploader.x_uploader.result import X_TZ, XError

X_SCHEDULE_MIN_LEAD = timedelta(minutes=10)
X_SCHEDULE_MAX_AHEAD = timedelta(days=365)


def validate_x_schedule(schedule: datetime | int | None) -> datetime | None:
    if schedule is None or schedule == 0:
        return None
    if not isinstance(schedule, datetime):
        raise XError("schedule_invalid", "定时时间格式无效，应为 YYYY-MM-DD HH:MM")
    if schedule.tzinfo is not None:
        local = schedule.astimezone(X_TZ).replace(tzinfo=None)
    else:
        local = schedule
    now = datetime.now(X_TZ).replace(tzinfo=None)
    if local < now + X_SCHEDULE_MIN_LEAD or local > now + X_SCHEDULE_MAX_AHEAD:
        raise XError(
            "schedule_invalid",
            f"定时时间 {local:%Y-%m-%d %H:%M}（Asia/Shanghai）需在当前时间 10 分钟后至 365 天内",
        )
    return local


def scheduled_at_iso(schedule: datetime | None) -> str | None:
    if schedule is None:
        return None
    return schedule.replace(tzinfo=X_TZ).isoformat()
