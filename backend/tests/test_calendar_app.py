"""로컬 실행 진입점과 별도 Worker 프로세스의 DB·이미지 공유를 검증한다."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture
def prepared_db(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(BACKEND))
    from db.engine import configure, init_db, make_engine
    from db.seed_data import load_reference

    path = tmp_path / "shared.db"
    engine = make_engine(str(path))
    init_db(engine)
    configure(engine)
    load_reference()
    engine.dispose()
    return path


def test_calendar_app_starts_without_chat_or_auth_dependencies(prepared_db, tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "agent", None)
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.setenv("DB_PATH", str(prepared_db))
    monkeypatch.setenv("CALENDAR_IMAGE_DIR", str(tmp_path / "images"))
    from calendar_app import create_app

    app = create_app({"TESTING": True})
    try:
        client = app.test_client()
        assert client.get("/api/calendar/departments").status_code == 200
        assert client.get("/api/departments/1/events?month=2026-11").json["events"] == []
        assert client.get("/api/chat").status_code == 404
        assert client.get("/api/departments").status_code == 404
        invalid = client.get("/api/departments/1/events")
        assert invalid.status_code == 400 and invalid.json["code"] == "INVALID_MONTH"
        assert Path(app.config["DB_PATH"]) == prepared_db
        assert Path(app.config["CALENDAR_IMAGE_DIR"]) == tmp_path / "images"
    finally:
        app.extensions["calendar_db_engine"].dispose()


@pytest.mark.parametrize("missing", ["DB_PATH", "CALENDAR_IMAGE_DIR"])
def test_app_requires_explicit_shared_paths(prepared_db, tmp_path, monkeypatch, missing):
    from calendar_app import create_app

    config = {"DB_PATH": str(prepared_db), "CALENDAR_IMAGE_DIR": str(tmp_path / "images"), missing: None}
    with pytest.raises(RuntimeError, match=missing):
        create_app(config)


def test_missing_db_is_not_silently_created(prepared_db, tmp_path):
    from calendar_app import create_app

    missing = tmp_path / "not-initialized" / "app.db"
    with pytest.raises(RuntimeError, match="DB 파일이 없습니다"):
        create_app({"DB_PATH": str(missing), "CALENDAR_IMAGE_DIR": str(tmp_path / "images")})
    assert not missing.parent.exists()


# 테스트 자식 프로세스에서만 HTTP 응답을 대체한다. 제품에 가짜 Agent 실행 옵션은 추가하지 않는다.
CHILD_WORKER = r'''
import json
from io import BytesIO
from calendar_processing import openai_agent, worker

calls = []
def fake_urlopen(request, timeout):
    payload = json.loads(request.data)
    name = payload["text"]["format"]["name"]
    calls.append(name)
    inputs = json.loads(payload["input"])
    assert inputs["departmentName"] == "학부대학 소속 전체 계열(인문과학·사회과학·자연과학·공학·자유전공)"
    assert inputs["title"] == "테스트 원본 공지"
    if name == "calendar_extraction":
        result = {"decision": "INCLUDE", "decisionReason": "날짜가 있는 참여 일정", "events": [{
            "event_title": "진로 특강", "start_at": "2026-12-01", "end_at": None,
            "isAllDay": True, "summary": "학생 참여 특강", "kind": "학과 행사",
            "evidence": ["2026년 12월 1일 진로 특강"],
            "location": None, "organizer": None, "target_audience": None,
        }]}
    else:
        assert name == "calendar_verification"
        assert inputs["candidates"][0]["event_title"] == "진로 특강"
        result = {"results": [{"candidateIndex": 0, "passed": True, "reason": "일치", "duplicateOf": None}]}
    return BytesIO(json.dumps({"status": "completed", "output": [{
        "type": "message", "role": "assistant", "status": "completed",
        "content": [{"type": "output_text", "text": json.dumps(result)}],
    }]}).encode("utf-8"))

openai_agent.urlopen = fake_urlopen
status = worker.main()
print(json.dumps({"exit": status, "calls": calls}))
raise SystemExit(status)
'''


@pytest.mark.parametrize("mode", ["stdin", "json", "jsonl"])
def test_separate_worker_process_writes_visible_calendar_and_image(prepared_db, tmp_path, monkeypatch, mode):
    from calendar_app import create_app

    # API와 Worker가 실제로 서로 다른 프로세스·DB 연결을 사용한다.
    image_dir = tmp_path / "images"
    monkeypatch.setenv("DB_PATH", str(prepared_db))
    monkeypatch.setenv("CALENDAR_IMAGE_DIR", str(image_dir))
    app = create_app({"TESTING": True})
    poster = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aNR0AAAAASUVORK5CYII="
    )
    message = {"boardId": 3, "noticeId": "0001", "title": "테스트 원본 공지",
               "content": "2026년 12월 1일 진로 특강", "sourceUrl": "https://example.edu/0001",
               "images": [{"contentType": "image/png", "dataBase64": base64.b64encode(poster).decode()}]}
    client = app.test_client()
    try:
        assert client.get("/api/departments/1/events?month=2026-12").json["events"] == []
        env = {**os.environ, "OPENAI_API_KEY": "local-test-dummy", "PYTHONIOENCODING": "utf-8"}
        # 검증 실패 입력, 정상 공지, 동일 공지 재전달을 한 번에 받는다.
        text = "invalid json\n" + (json.dumps(message, ensure_ascii=False) + "\n") * 2
        if mode == "stdin":
            arguments, stdin = ["--stdin"], text
        else:
            path = tmp_path / f"posts.{mode}"
            path.write_text(json.dumps(["invalid json", message, message], ensure_ascii=False)
                            if mode == "json" else text, encoding="utf-8")
            arguments, stdin = ["--input", str(path)], None
        completed = subprocess.run(
            [sys.executable, "-c", CHILD_WORKER, *arguments], input=stdin,
            cwd=BACKEND, env=env, encoding="utf-8", capture_output=True, timeout=25,
        )
        assert completed.returncode == 0, completed.stderr
        output = [json.loads(line) for line in completed.stdout.splitlines()]
        assert output[0]["processedCount"] == 3
        assert output[-1] == {"exit": 0, "calls": ["calendar_extraction", "calendar_verification"]}
        logs = [json.loads(line) for line in completed.stderr.splitlines() if line.strip()]
        assert [row["status"] for row in logs] == ["EXCLUDED", "COMPLETED", "EXCLUDED"]
        assert logs[-1]["reason"] == "ALREADY_SAVED_NOTICE"
        event_ids = []
        for department in range(1, 6):
            response = client.get(f"/api/departments/{department}/events?month=2026-12")
            assert response.status_code == 200
            event, = response.json["events"]
            assert event["eventTitle"] == "진로 특강" and event["noticeTitle"] == "테스트 원본 공지"
            assert event["startAt"] == "2026-12-01" and event["endAt"] == "2026-12-02"
            assert event["isAllDay"] is True and "종료 정보가 없어" in event["summary"]
            event_ids.append(event["eventId"])
        assert len(set(event_ids)) == 1
        image = client.get(event["imageUrl"])
        try:
            assert image.status_code == 200 and image.data == poster and image.mimetype == "image/png"
        finally:
            image.close()
        assert len(list(image_dir.rglob("*.png"))) == 1
    finally:
        app.extensions["calendar_db_engine"].dispose()
