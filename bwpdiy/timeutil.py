"""运行与构建时间的时区换算。"""

from datetime import datetime, timedelta, timezone

BEIJING_TZ = timezone(timedelta(hours=8))


def beijing_build_time(timestamp: str) -> str:
    parsed = datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return parsed.astimezone(BEIJING_TZ).isoformat(timespec="seconds")


def beijing_localtime(timestamp: float):
    return datetime.fromtimestamp(timestamp, BEIJING_TZ).timetuple()
