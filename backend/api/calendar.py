"""로그인 없이 사용하는 캘린더 조회 API."""
from pathlib import Path

from flask import Blueprint, current_app, jsonify, request, send_from_directory, url_for

from services import calendar_query


bp = Blueprint("calendar", __name__, url_prefix="/api")
DEFAULT_EXCLUDED_DEPARTMENTS = ("글로벌융합학부", "응용AI융합학부")


@bp.get("/calendar/departments")
def get_departments():
    excluded = current_app.config.get("CALENDAR_EXCLUDED_DEPARTMENTS", DEFAULT_EXCLUDED_DEPARTMENTS)
    return jsonify(calendar_query.get_departments(excluded))


@bp.get("/departments/<department_id>/events")
def get_events(department_id: str):
    calendar = calendar_query.get_calendar(department_id, request.args.get("month"))
    events = []
    for event in calendar["events"]:
        image_url = None
        if event["image_path"]:
            image_url = url_for("calendar.get_image", filename=event["image_path"])
        events.append(calendar_query.serialize_event(event, image_url))
    return jsonify({
        "departmentId": calendar["department_id"],
        "departmentName": calendar["department_name"],
        "events": events,
    })


@bp.get("/calendar/images/<path:filename>")
def get_image(filename: str):
    directory = current_app.config.get(
        "CALENDAR_IMAGE_DIR", str(Path(current_app.instance_path) / "calendar-images"),
    )
    return send_from_directory(str(Path(directory).resolve()), filename)
