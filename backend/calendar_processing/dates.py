"""Agent의 날짜·시각을 한국 날짜 경계에 맞춰 UTC로 변환한다."""
import re
from datetime import date, datetime, time, timedelta, timezone


KST = timezone(timedelta(hours=9))
END_NOTE = "종료 정보가 없어 시작일 다음 날 00:00(한국 시간)으로 종료를 보정했습니다."
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_DATETIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def _parse(value: str) -> tuple[datetime, bool]:
    if _DATE.fullmatch(value):
        return datetime.combine(date.fromisoformat(value), time(), KST), True
    if not _DATETIME.fullmatch(value):
        raise ValueError("INVALID_DATE_FORMAT")
    return datetime.fromisoformat(value.replace("Z", "+00:00")), False


def normalize_event(candidate: dict) -> dict:
    start, date_only = _parse(candidate["start_at"])
    all_day = candidate["isAllDay"]
    raw_end = candidate["end_at"]
    if raw_end is None:
        end, end_date_only = None, False
    else:
        end, end_date_only = _parse(raw_end)
    if all_day:
        if not date_only:
            raise ValueError("INCONSISTENT_ALL_DAY")
        if end is not None and not end_date_only:
            raise ValueError("INCONSISTENT_ALL_DAY_END")
    elif date_only and (end is None or end_date_only):
        # 종료 시각이 명시된 혼합 기간만 날짜 시작을 KST 00시 경계로 허용한다.
        # 양쪽이 날짜뿐이거나 종료 정보가 없으면 종일 여부 불일치는 여전히 오류다.
        raise ValueError("INCONSISTENT_ALL_DAY")
    summary = candidate["summary"]
    if end is None:
        end = datetime.combine(start.astimezone(KST).date() + timedelta(days=1), time(), KST)
        summary = f"{summary}\n{END_NOTE}"
    elif end_date_only:
        end += timedelta(days=1)
    if end <= start:
        raise ValueError("INVALID_DATE_ORDER")
    return {
        "event_title": candidate["event_title"],
        "start_at": start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "end_at": end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "is_all_day": all_day, "summary": summary, "kind": candidate["kind"],
        "location": candidate["location"], "organizer": candidate["organizer"],
        "target_audience": candidate["target_audience"],
    }
