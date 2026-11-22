"""공개 캘린더 조회와 기존 온보딩 API의 공존 검증."""
import pathlib

import pytest


BACKEND = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture
def calendar_client(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(BACKEND))
    from flask import Flask
    from api import chat, register_api
    from db import schedules
    from db.engine import configure, init_db, make_engine
    from db.seed_data import load_reference

    engine = make_engine(str(tmp_path / "calendar.db"))
    init_db(engine)
    configure(engine)
    load_reference()
    # 공개 캘린더 조회가 채팅 Agent를 호출하지 않는지 확인한다.
    def unused_chat_agent(*args, **kwargs):
        raise AssertionError("캘린더 조회에서 채팅 agent를 호출하면 안 됩니다.")
    monkeypatch.setattr(chat, "run_agent", unused_chat_agent)
    app = Flask(__name__)
    app.config.update(
        TESTING=True, SECRET_KEY="calendar-test-secret",
        CALENDAR_IMAGE_DIR=str(tmp_path / "images"))
    register_api(app)
    yield app.test_client(), schedules
    engine.dispose()


def event(start, end, title="행사", **fields):
    return {
        "board_id": 1, "notice_id": "0001", "notice_title": "원본 공지",
        "event_title": title, "kind": "학과 행사", "summary": "요약",
        "source_url": "https://example.edu/notices/1", "is_all_day": False,
        "start_at": start, "end_at": end, **fields,
    }


def test_public_department_list_preserves_existing_onboarding_response(calendar_client):
    client, _ = calendar_client
    old = client.get("/api/departments")
    assert old.status_code == 200 and set(old.json) == {"items"}
    # 중간 학부 대신 세부 전공을 선택 대상으로 제공하는 최신 소속 정책.
    onboarding_ids = {d["id"] for d in old.json["items"]}
    assert {51, 70}.isdisjoint(onboarding_ids)
    assert {73, 74, 75, 76, 77, 78} <= onboarding_ids
    response = client.get("/api/calendar/departments")
    assert response.status_code == 200 and set(response.json) == {"faculties"}
    faculties = response.json["faculties"]
    assert [f["facultyName"] for f in faculties] == sorted(f["facultyName"] for f in faculties)
    departments = [d for f in faculties for d in f["departments"]]
    assert not any(d["departmentName"] in {"글로벌융합학부", "응용AI융합학부"} for d in departments)
    old_ids = {d["id"] for d in old.json["items"]}
    assert all(d["departmentId"] in old_ids for d in departments)


def test_register_api_keeps_existing_blueprints(calendar_client):
    client, _ = calendar_client
    assert {"auth", "me", "catalog", "chat", "map_places", "calendar"} <= set(client.application.blueprints)
    assert client.get("/api/me").json["user"] is None
    assert client.get("/api/me/place-likes").status_code == 401


def test_calendar_month_boundaries_titles_and_null_fields(calendar_client):
    client, schedules = calendar_client
    ids = schedules.save_event_changes([
        event("2026-08-31T14:00:00Z", "2026-08-31T15:00:00Z", "범위 전에 종료"),
        event("2026-08-31T15:00:00Z", "2026-09-01T15:00:00Z", "종일", is_all_day=True),
        event("2026-11-20T14:00:00+09:00", "2026-11-20T16:00:00+09:00", "시간제"),
        event("2027-01-31T15:00:00Z", "2027-01-31T16:00:00Z", "범위 후에 시작"),
    ], 1)
    response = client.get("/api/departments/1/events?month=2026-11")
    assert response.status_code == 200
    assert set(response.json) == {"departmentId", "departmentName", "events"}
    events = response.json["events"]
    assert [e["eventId"] for e in events] == ids[1:3]
    assert events[0]["startAt"] == "2026-09-01" and events[0]["endAt"] == "2026-09-02"
    assert events[1]["startAt"] == "2026-11-20T05:00:00Z"
    assert events[1]["endAt"] == "2026-11-20T07:00:00Z"
    assert events[1]["eventTitle"] == "시간제" and events[1]["noticeTitle"] == "원본 공지"
    for name in ("location", "organizer", "targetAudience", "imageUrl"):
        assert events[1][name] is None


def test_shared_calendar_empty_department_and_inactive_events(calendar_client):
    client, schedules = calendar_client
    ids = schedules.save_event_changes([
        event("2026-11-20T00:00:00Z", "2026-11-20T01:00:00Z"),
    ], [1, 2, 3, 4, 5])
    for dept_id in range(1, 6):
        result = client.get(f"/api/departments/{dept_id}/events?month=2026-11")
        assert [e["eventId"] for e in result.json["events"]] == ids
    assert client.get("/api/departments/6/events?month=2026-11").json["events"] == []
    schedules.deactivate_event(ids[0])
    assert client.get("/api/departments/1/events?month=2026-11").json["events"] == []


@pytest.mark.parametrize("department_id", ["abc", "-1", "0", "1.5", "9223372036854775808"])
def test_invalid_department_id(calendar_client, department_id):
    client, _ = calendar_client
    result = client.get(f"/api/departments/{department_id}/events?month=2026-11")
    assert result.status_code == 400 and result.json["code"] == "INVALID_DEPARTMENT_ID"


@pytest.mark.parametrize("query", ["", "?month=", "?month=2026-1", "?month=2026-13", "?month=0001-01", "?month=9999-12"])
def test_invalid_or_missing_month(calendar_client, query):
    client, _ = calendar_client
    result = client.get(f"/api/departments/1/events{query}")
    assert result.status_code == 400 and result.json["code"] == "INVALID_MONTH"


def test_department_not_found(calendar_client):
    client, _ = calendar_client
    result = client.get("/api/departments/99999/events?month=2026-11")
    assert result.status_code == 404 and result.json["code"] == "DEPARTMENT_NOT_FOUND"


def test_image_url_serving_and_traversal_protection(calendar_client):
    client, schedules = calendar_client
    root = pathlib.Path(client.application.config["CALENDAR_IMAGE_DIR"])
    (root / "events").mkdir(parents=True)
    (root / "events/poster.png").write_bytes(b"poster")
    (root.parent / "private.txt").write_text("private", encoding="utf-8")
    schedules.save_event_changes([
        event("2026-11-20T00:00:00Z", "2026-11-20T01:00:00Z", image_path="events/poster.png"),
    ], 1)
    image_url = client.get("/api/departments/1/events?month=2026-11").json["events"][0]["imageUrl"]
    response = client.get(image_url)
    assert response.status_code == 200 and response.data == b"poster"
    response.close()
    assert client.get("/api/calendar/images/%2e%2e/private.txt").status_code == 404


def test_common_db_and_unexpected_errors(calendar_client, monkeypatch):
    client, schedules = calendar_client
    from db.errors import DbError

    def database_error(*args, **kwargs):
        raise DbError("busy")

    monkeypatch.setattr(schedules, "get_department_calendar", database_error)
    response = client.get("/api/departments/1/events?month=2026-11")
    assert response.status_code == 503 and response.json["code"] == "DB_ERROR"

    def unexpected_error(*args, **kwargs):
        raise RuntimeError("private error details")

    monkeypatch.setattr(schedules, "get_department_calendar", unexpected_error)
    response = client.get("/api/departments/1/events?month=2026-11")
    assert response.status_code == 500 and response.json["code"] == "INTERNAL_ERROR"
    assert "private error details" not in response.get_data(as_text=True)
