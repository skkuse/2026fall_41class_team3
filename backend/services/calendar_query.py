"""캘린더 공개 조회의 입력 검증과 응답 구성."""
import re
from datetime import datetime, timedelta, timezone

from api.errors import ApiError
from db import schedules


KST = timezone(timedelta(hours=9))


def get_departments(excluded_names: tuple[str, ...]) -> dict:
    faculties = []
    for faculty in schedules.get_all_faculties_with_departments():
        faculties.append({
            "facultyId": faculty["id"],
            "facultyName": faculty["name"],
            "departments": [
                {"departmentId": department["id"], "departmentName": department["name"]}
                for department in faculty["departments"]
                if department["name"] not in excluded_names
            ],
        })
    return {"faculties": faculties}


def get_calendar(department_id: str, month: str | None) -> dict:
    if not re.fullmatch(r"[0-9]+", department_id):
        raise ApiError(400, "INVALID_DEPARTMENT_ID", "학과 ID는 양의 정수여야 합니다.")
    try:
        department_number = int(department_id)
    except ValueError:
        raise ApiError(400, "INVALID_DEPARTMENT_ID", "학과 ID가 올바르지 않습니다.") from None
    if not 0 < department_number <= 2**63 - 1:
        raise ApiError(400, "INVALID_DEPARTMENT_ID", "학과 ID가 올바르지 않습니다.")
    try:
        range_start, range_end = schedules.month_window(month)
    except (ValueError, OverflowError):
        raise ApiError(400, "INVALID_MONTH", "month는 조회 가능한 YYYY-MM 형식이어야 합니다.") from None
    calendar = schedules.get_department_calendar(
        department_number, range_start=range_start, range_end=range_end,
    )
    if calendar is None:
        raise ApiError(404, "DEPARTMENT_NOT_FOUND", "학과를 찾을 수 없습니다.")
    return calendar


def serialize_event(event: dict, image_url: str | None) -> dict:
    start, end = event["start_at"], event["end_at"]
    if event["is_all_day"]:
        start = datetime.fromisoformat(start).astimezone(KST).date().isoformat()
        if end is not None:
            end = datetime.fromisoformat(end).astimezone(KST).date().isoformat()
    return {
        "eventId": event["event_id"],
        "eventTitle": event["event_title"],
        "noticeTitle": event["notice_title"],
        "summary": event["summary"],
        "kind": event["kind"],
        "startAt": start,
        "endAt": end,
        "isAllDay": event["is_all_day"],
        "location": event["location"],
        "organizer": event["organizer"],
        "targetAudience": event["target_audience"],
        "sourceUrl": event["source_url"],
        "imageUrl": image_url,
    }
