"""수동 파일 입력·DB 매핑·배치 실패 격리를 실제 임시 DB로 검증한다."""
import json
import logging
import re
import sys
from io import StringIO
from pathlib import Path
from unittest.mock import Mock

import pytest


@pytest.fixture
def worker():
    from calendar_processing import worker
    return worker


@pytest.fixture
def prepared_database(tmp_path):
    from db.engine import configure, init_db, make_engine
    from db.seed_data import load_reference

    path = tmp_path / "worker.db"
    engine = make_engine(str(path))
    init_db(engine)
    configure(engine)
    load_reference()
    engine.dispose()
    return path


def fake_agent(worker, monkeypatch):
    from tests.test_calendar_processing import candidate, checked, extracted

    agent = Mock()
    agent.extract.return_value = extracted(candidate())
    agent.verify.return_value = {"results": [checked()]}
    monkeypatch.setattr(worker, "OpenAIAgent", lambda **kw: agent)
    return agent


def test_stdin_invalid_json_is_returned_to_processor_and_eof_stops(worker):
    source = worker.StdinSource(StringIO('\n{"boardId":58}\ninvalid json\n'))
    processor = Mock()
    processor.process.return_value = {"status": "EXCLUDED"}
    summary = worker.run_worker(source, processor)
    assert processor.process.call_count == 2
    assert processor.process.call_args_list[1].args == ("invalid json\n",)
    assert summary["processedCount"] == 2 and summary["statuses"]["EXCLUDED"] == 2


@pytest.mark.parametrize("suffix,single", [(".json", False), (".json", True), (".jsonl", False), (".ndjson", False)])
def test_file_source_reads_utf8_bom_and_supported_formats(worker, tmp_path, suffix, single):
    from tests.test_calendar_processing import notice

    posts = [notice(boardId=58), notice(boardId=60)]
    path = tmp_path / ("posts" + suffix)
    if suffix == ".json":
        content = json.dumps(posts[0] if single else posts, ensure_ascii=False, indent=2)
    else:
        content = '\n' + '\n\n'.join(json.dumps(post, ensure_ascii=False) for post in posts) + '\n'
    path.write_text(content, encoding="utf-8-sig")
    source = worker.FileSource(str(path))
    try:
        received = []
        while True:
            try:
                row = source.receive()
                received.append(json.loads(row) if isinstance(row, str) else row)
            except StopIteration:
                break
        assert received == (posts[:1] if single else posts)
    finally:
        source.close()
    if source.stream is not None:
        assert source.stream.closed


def test_receive_failure_is_not_retried(worker):
    source = Mock()
    source.receive.side_effect = RuntimeError("disconnected")
    with pytest.raises(RuntimeError):
        worker.run_worker(source, Mock())
    source.receive.assert_called_once()


def test_json_batch_uses_fixed_mapping_without_metadata_queries(worker, prepared_database, tmp_path, monkeypatch, capsys):
    from sqlalchemy import event
    from sqlalchemy.engine import Engine
    from db import schedules
    from db.engine import configure, make_engine
    from tests.test_calendar_processing import notice

    agent = fake_agent(worker, monkeypatch)
    posts = [notice(boardId=58), notice(boardId=58), notice(boardId=3, noticeId="0002")]
    path = tmp_path / "posts.json"
    path.write_text(json.dumps(posts, ensure_ascii=False), encoding="utf-8")
    statements = []
    def record_sql(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)
    event.listen(Engine, 'before_cursor_execute', record_sql)
    try:
        assert worker.main(["--input", str(path), "--db-path", str(prepared_database),
                            "--image-dir", str(tmp_path / "images")]) == 0
    finally:
        event.remove(Engine, 'before_cursor_execute', record_sql)
    assert statements  # 중복 공지 확인·일정 저장은 여전히 DB를 사용한다.
    assert not any(re.search(r'\b(?:FROM|JOIN)\s+(?:board|department|faculty)\b', sql, re.I) for sql in statements)
    summary = json.loads(capsys.readouterr().out)
    assert summary["processedCount"] == 3
    assert summary["statuses"] == {"COMPLETED": 2, "PARTIAL": 0, "EXCLUDED": 1, "FAILED": 0}
    assert agent.extract.call_count == 2
    inputs = [call.args[0] for call in agent.extract.call_args_list]
    assert inputs[0]["departmentName"] == "소프트웨어학과"
    assert inputs[1]["departmentName"].startswith("학부대학 소속 전체 계열")
    engine = make_engine(str(prepared_database))
    configure(engine)
    try:
        assert schedules.has_saved_notice(58, "0001")
        assert len(schedules.get_department_events(50, "2026-12")) == 1
        ids = [schedules.get_department_events(dept, "2026-12")[0]["event_id"] for dept in range(1, 6)]
        assert len(set(ids)) == 1
        assert len(schedules.find_events_by_notice(3, "0002")) == 1
    finally:
        engine.dispose()


def test_jsonl_bad_row_does_not_stop_following_post(worker, prepared_database, tmp_path, monkeypatch, caplog):
    from tests.test_calendar_processing import notice

    agent = fake_agent(worker, monkeypatch)
    path = tmp_path / "posts.jsonl"
    path.write_text("invalid json\n" + json.dumps(notice(boardId=58)) + "\n", encoding="utf-8")
    with caplog.at_level(logging.INFO):
        status = worker.main(["--input", str(path), "--db-path", str(prepared_database),
                              "--image-dir", str(tmp_path / "images")])
    assert status == 0
    assert [json.loads(record.message)["status"] for record in caplog.records
            if record.name == "calendar.processing"] == ["EXCLUDED", "COMPLETED"]
    agent.extract.assert_called_once()


def test_failed_post_is_logged_and_following_post_saved(worker, prepared_database, tmp_path, monkeypatch, capsys):
    from tests.test_calendar_processing import candidate, extracted, notice

    agent = fake_agent(worker, monkeypatch)
    agent.extract.side_effect = [TimeoutError("private"), extracted(candidate())]
    path = tmp_path / "posts.json"
    path.write_text(json.dumps([notice(boardId=58), notice(boardId=58, noticeId="0002")]), encoding="utf-8")
    assert worker.main(["--input", str(path), "--db-path", str(prepared_database),
                        "--image-dir", str(tmp_path / "images")]) == 1
    assert agent.extract.call_count == 2
    summary = json.loads(capsys.readouterr().out)
    assert summary["statuses"]["FAILED"] == summary["statuses"]["COMPLETED"] == 1


def test_board_preview_needs_no_database_or_model_key(worker, monkeypatch, capsys):
    from db import engine

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("DB_PATH", raising=False)
    monkeypatch.delenv("CALENDAR_IMAGE_DIR", raising=False)
    monkeypatch.setattr(worker, 'load_dotenv', lambda: None)
    factory = Mock()
    monkeypatch.setattr(worker, "OpenAIAgent", factory)
    engine_factory = Mock(side_effect=AssertionError('매핑 확인에서 DB에 연결하면 안 됩니다.'))
    monkeypatch.setattr(engine, 'make_engine', engine_factory)
    assert worker.main(["--list-boards"]) == 0
    mappings = {row["board_id"]: row for row in json.loads(capsys.readouterr().out)["boards"]}
    assert mappings[58]["department_ids"] == [50]
    assert mappings[60]["department_ids"] == [73]
    assert mappings[3]["department_ids"] == [1, 2, 3, 4, 5]
    assert {1, 2, 4, 59}.isdisjoint(mappings)
    factory.assert_not_called()
    engine_factory.assert_not_called()


@pytest.mark.parametrize("content", ['invalid JSON', '"not a post"'])
def test_invalid_json_file_stops_before_agent(worker, prepared_database, tmp_path, monkeypatch, content):
    factory = Mock()
    monkeypatch.setattr(worker, "OpenAIAgent", factory)
    path = tmp_path / "bad.json"
    path.write_text(content, encoding="utf-8")
    assert worker.main(["--input", str(path), "--db-path", str(prepared_database),
                        "--image-dir", str(tmp_path / "images")]) == 1
    factory.assert_not_called()


def test_missing_database_is_not_created(worker, tmp_path, monkeypatch):
    factory = Mock()
    monkeypatch.setattr(worker, "OpenAIAgent", factory)
    missing = tmp_path / "missing" / "app.db"
    assert worker.main(["--input", str(tmp_path / 'posts.json'), "--db-path", str(missing),
                        "--image-dir", str(tmp_path / 'images')]) == 1
    assert not missing.parent.exists()
    factory.assert_not_called()
