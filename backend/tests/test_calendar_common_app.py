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
