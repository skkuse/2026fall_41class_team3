"""공통 Flask 앱에서 Worker 이미지 폴더와 기존 Blueprint가 함께 동작하는지 확인한다."""
import importlib
from pathlib import Path


def test_common_app_serves_worker_images_from_configured_directory(tmp_path, monkeypatch):
    from db import schedules
    from db.engine import configure, init_db, make_engine
    from db.seed_data import load_reference

    path = tmp_path / "shared.db"
    engine = make_engine(str(path))
    init_db(engine)
    configure(engine)
    load_reference()
    image_dir = tmp_path / "shared-images"
    (image_dir / "events").mkdir(parents=True)
    (image_dir / "events/poster.png").write_bytes(b"poster")
    monkeypatch.setenv("DB_PATH", str(path))
    monkeypatch.setenv("SECRET_KEY", "calendar-integration-test")
    monkeypatch.setenv("CALENDAR_IMAGE_DIR", str(image_dir))
    try:
        schedules.save_event_changes([{
            "board_id": 58, "notice_id": "0001", "notice_title": "원본 공지", "event_title": "특강",
            "kind": "학과 행사", "start_at": "2026-12-01T05:00:00Z", "end_at": "2026-12-01T07:00:00Z",
            "image_path": "events/poster.png",
        }], 50)
        module = importlib.import_module("app")
        application = module.create_app()
        assert Path(application.config["CALENDAR_IMAGE_DIR"]) == image_dir
        assert {"auth", "chat", "map_places", "calendar"} <= set(application.blueprints)
        client = application.test_client()
        event, = client.get("/api/departments/50/events?month=2026-12").json["events"]
        image = client.get(event["imageUrl"])
        try:
            assert image.status_code == 200 and image.data == b"poster"
        finally:
            image.close()
    finally:
        engine.dispose()


def test_common_app_upgrades_legacy_export_schema_without_losing_events(tmp_path, monkeypatch):
    """공통 앱 시작 시 기존 일정·등록 기록을 보존하면서 새 링크 열을 추가한다."""
    import base64
    import re

    from db import schedules, user
    from db.engine import SCHEMA_PATH, configure, init_db, make_engine
    from db.seed_data import load_reference

    monkeypatch.setenv("DB_SECRET_KEY", base64.b64encode(b"k" * 32).decode())
    monkeypatch.setenv("SECRET_KEY", "calendar-legacy-schema-test")
    monkeypatch.setenv("CALENDAR_IMAGE_DIR", str(tmp_path / "images"))
    engine = make_engine(str(tmp_path / "legacy.db"))
    raw = engine.raw_connection()
    try:
        old_schema = re.sub(r"^\s*html_link\s+TEXT[^\n]*\n", "", SCHEMA_PATH.read_text(encoding="utf-8"), flags=re.MULTILINE)
        assert old_schema != SCHEMA_PATH.read_text(encoding="utf-8")
        raw.executescript(old_schema)
        raw.commit()
    finally:
        raw.close()
    configure(engine)
    try:
        load_reference()
        uid = user.create_user("calendar-migration@skku.edu")["id"]
        eid, = schedules.save_event_changes([{
            "board_id": 58, "notice_id": "legacy-1", "notice_title": "기존 원본 공지",
            "event_title": "기존 행사", "kind": "학과 행사",
            "start_at": "2026-12-08T05:00:00Z", "end_at": "2026-12-08T07:00:00Z",
        }], 50)
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO calendar_export (user_id, schedule_id, google_event_id, exported_at) VALUES (?, ?, ?, ?)",
                (uid, eid, "existing-google-event", "2026-12-01T00:00:00Z"),
            )
        with engine.connect() as conn:
            assert "html_link" not in {c[1] for c in conn.exec_driver_sql("PRAGMA table_info(calendar_export)")}
        application = importlib.import_module("app").create_app()
        init_db(engine)  # 이미 적용된 열은 다시 추가하지 않는다.
        assert {"auth", "chat", "map_places", "conversations", "calendar"} <= set(application.blueprints)
        with engine.connect() as conn:
            column = next(c for c in conn.exec_driver_sql("PRAGMA table_info(calendar_export)") if c[1] == "html_link")
            assert column[2] == "TEXT" and column[3] == 0
            row = conn.exec_driver_sql("SELECT user_id, schedule_id, google_event_id, html_link FROM calendar_export").one()
            assert tuple(row) == (uid, eid, "existing-google-event", None)
            assert conn.exec_driver_sql("PRAGMA integrity_check").scalar() == "ok"
            assert not conn.exec_driver_sql("PRAGMA foreign_key_check").all()
        response = application.test_client().get("/api/departments/50/events?month=2026-12")
        assert response.status_code == 200
        event, = response.json["events"]
        assert event["eventId"] == eid and event["eventTitle"] == "기존 행사"
        assert schedules.get_exported_events(uid, [eid]) == {eid: "existing-google-event"}
    finally:
        engine.dispose()
