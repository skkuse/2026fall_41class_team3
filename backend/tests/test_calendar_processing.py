"""원문 수신부터 저장·조회까지의 정책 검증. 실제 GPT·작업 큐는 호출하지 않는다."""
import base64
import json
import logging
from datetime import datetime, timezone
from unittest.mock import Mock

import pytest


@pytest.fixture
def modules(monkeypatch):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from calendar_processing import contracts, dates, images, processor
    return contracts, dates, images, processor


def candidate(**overrides):
    return {"event_title": "진로 특강", "start_at": "2026-12-01T14:00:00+09:00",
            "end_at": "2026-12-01T16:00:00+09:00", "isAllDay": False, "summary": "특강 요약",
            "kind": "학과 행사", "evidence": ["12월 1일 오후 2시"],
            "location": None, "organizer": None, "target_audience": None, **overrides}


def extracted(*events):
    return {"decision": "INCLUDE" if events else "EXCLUDE", "decisionReason": "판정", "events": list(events)}


def checked(index=0, passed=True, duplicate=None):
    return {"candidateIndex": index, "passed": passed, "reason": "검증", "duplicateOf": duplicate}


def notice(**overrides):
    return {"boardId": 3, "noticeId": "0001", "title": " 원본 공지 ",
            "content": "12월 1일 오후 2시\n학과 진로 특강", "sourceUrl": "https://example.edu/0001",
            "images": [], **overrides}


@pytest.fixture
def pipeline(modules, tmp_path):
    contracts, _, images, processor = modules
    agent = Mock()
    agent.extract.return_value = extracted(candidate())
    agent.verify.return_value = {"results": [checked()]}
    repository = Mock()
    repository.has_saved_notice.return_value = False
    repository.save_event_changes.return_value = [123]
    run = processor.Processor(agent, repository, {3: contracts.Board((1,), "학과")},
                              images.ImageStore(tmp_path / "images"),
                              clock=lambda: datetime(2026, 11, 30, 16, tzinfo=timezone.utc))
    return run, agent, repository


def test_exact_agent_inputs_and_saved_fields_without_evidence(pipeline, caplog):
    run, agent, repository = pipeline
    with caplog.at_level(logging.INFO, logger="calendar.processing"):
        result = run.process(notice(postedAt="ignored", updatedAt="ignored", attachments=["ignored"]))
    assert result["status"] == "COMPLETED" and result["savedCount"] == 1
    inputs = agent.extract.call_args.args[0]
    assert inputs == {"title": "원본 공지", "content": notice()["content"],
                      "departmentName": "학과", "referenceMonth": "2026-12"}
    assert agent.verify.call_args.args == (inputs, [candidate()])
    events, ids = repository.save_event_changes.call_args.args
    assert ids == [1] and events[0]["notice_id"] == "0001" and events[0]["board_id"] == 3
    assert events[0]["notice_title"] == "원본 공지" and events[0]["event_title"] == "진로 특강"
    assert events[0]["start_at"] == "2026-12-01T05:00:00Z"
    assert "evidence" not in events[0] and "content" not in events[0]
    assert "evidence" not in caplog.text and "특강 요약" not in caplog.text
    assert json.loads(caplog.records[-1].message)["completedAt"]


@pytest.mark.parametrize("patch", [{"boardId": "3"}, {"boardId": True}, {"boardId": 0}, {"boardId": -1},
                                  {"boardId": 3.5}, {"boardId": 2**63}, {"boardId": []},
                                  {"noticeId": " "}, {"title": " "}, {"content": ""},
                                  {"sourceUrl": "ftp://example.edu"}, {"sourceUrl": "https://"},
                                  {"sourceUrl": "https://example.edu:bad/x"}])
def test_bad_input_never_calls_agent_or_db(pipeline, patch):
    run, agent, repository = pipeline
    assert run.process(notice(**patch))["status"] == "EXCLUDED"
    agent.extract.assert_not_called()
    repository.has_saved_notice.assert_not_called()


def test_invalid_content_still_logs_known_identifiers(pipeline, caplog):
    run, agent, repository = pipeline
    with caplog.at_level(logging.INFO, logger="calendar.processing"):
        result = run.process(json.dumps(notice(content=" ")))
    assert result["boardId"] == 3 and result["noticeId"] == "0001"
    assert result["departmentIds"] == [1]
    assert json.loads(caplog.records[-1].message)["reason"] == "INVALID_content"
    agent.extract.assert_not_called()
    repository.has_saved_notice.assert_not_called()


def test_unknown_board_and_previously_saved_notice(pipeline):
    run, agent, repository = pipeline
    assert run.process(notice(boardId=99999))["reason"] == "UNKNOWN_BOARD"
    repository.has_saved_notice.assert_not_called()
    repository.has_saved_notice.return_value = True
    assert run.process(notice())["reason"] == "ALREADY_SAVED_NOTICE"
    repository.has_saved_notice.assert_called_once_with(3, "0001")
    agent.extract.assert_not_called()


def test_no_candidates_skips_verification_and_images(pipeline):
    run, agent, repository = pipeline
    agent.extract.return_value = extracted()
    assert run.process(notice(images="invalid"))["reason"] == "NO_EVENTS"
    agent.verify.assert_not_called()
    repository.save_event_changes.assert_not_called()


def test_program_representative_preserves_only_main_period_and_other_deadlines(pipeline):
    run, agent, repository = pipeline
    body = "2026년 URP 신청은 11/25~12/2, 교수 승인은 12/5까지, 납부는 12/9~12/11, 운영은 12/21~1/30이다."
    summary = "URP 학생 신청 안내. 지도교수 승인 12/5까지, 수강료 납부 12/9~12/11, 실제 운영 12/21~1/30."
    representative = candidate(event_title="URP 학생 신청", kind="학사일정", start_at="2026-11-25",
                               end_at="2026-12-02", isAllDay=True, summary=summary)
    agent.extract.return_value = extracted(representative)
    result = run.process(notice(title="2026년 동계 연구학점제 신청 안내", content=body))
    assert result["savedCount"] == 1
    agent.verify.assert_called_once_with(agent.extract.call_args.args[0], [representative])
    saved, = repository.save_event_changes.call_args.args[0]
    assert saved["start_at"] == "2026-11-24T15:00:00Z"
    assert saved["end_at"] == "2026-12-02T15:00:00Z"
    assert saved["summary"] == summary  # 부수 절차 때문에 기간을 늘리거나 후보를 다시 만들지 않는다.


def test_representative_can_follow_rejected_stage_and_independent_programs_remain(pipeline):
    run, agent, repository = pipeline
    repository.save_event_changes.return_value = [123, 124]
    approval = candidate(event_title="URP 지도교수 승인", kind="학사일정")
    main = candidate(event_title="URP 학생 신청", kind="학사일정", summary="신청 안내. 지도교수 승인 12/5까지.")
    independent = candidate(event_title="학과 진로 설명회", start_at="2026-12-04T14:00:00+09:00",
                            end_at="2026-12-04T16:00:00+09:00")
    agent.extract.return_value = extracted(approval, main, independent)
    agent.verify.return_value = {"results": [checked(0, False), checked(1), checked(2)]}
    result = run.process(notice(content="2026년 URP 신청 안내 및 별개 프로그램인 학과 진로 설명회 일정"))
    assert result["savedCount"] == 2 and result["excludedCount"] == 1
    saved = repository.save_event_changes.call_args.args[0]
    assert [e["event_title"] for e in saved] == ["URP 학생 신청", "학과 진로 설명회"]


def test_partial_candidates_and_duplicates(pipeline):
    run, agent, repository = pipeline
    agent.extract.return_value = extracted(candidate(), candidate(), candidate(), candidate(start_at="invalid"))
    agent.verify.return_value = {"results": [checked(2, False), checked(3), checked(1, duplicate=0), checked(0)]}
    result = run.process(notice())
    assert (result["status"], result["excludedCount"], result["duplicateCount"], result["savedCount"]) == (
        "PARTIAL", 2, 1, 1)
    assert len(repository.save_event_changes.call_args.args[0]) == 1


def test_all_candidates_rejected_is_failure_not_no_events(pipeline):
    run, agent, repository = pipeline
    agent.extract.return_value = extracted(candidate(), candidate())
    agent.verify.return_value = {"results": [checked(0, False), checked(1, False)]}
    result = run.process(notice())
    assert result["status"] == "FAILED" and result["error"] == "ALL_CANDIDATES_REJECTED"
    assert result["excludedCount"] == 2 and result["savedCount"] == 0
    agent.verify.assert_called_once()
    repository.save_event_changes.assert_not_called()


@pytest.mark.parametrize("checks", [[], [checked(), checked()], [checked(1)], [checked(0, duplicate=0)]])
def test_invalid_verification_fails_entire_notice(pipeline, checks):
    run, agent, repository = pipeline
    agent.verify.return_value = {"results": checks}
    result = run.process(notice())
    assert result["status"] == "FAILED" and result["error"] == "VERIFICATION_INVALID_RESPONSE"
    repository.save_event_changes.assert_not_called()


def test_invalid_extraction_fails_entire_notice(pipeline):
    run, agent, repository = pipeline
    bad = candidate()
    del bad["evidence"]
    agent.extract.return_value = extracted(candidate(), bad)
    assert run.process(notice())["error"] == "EXTRACTION_INVALID_RESPONSE"
    agent.verify.assert_not_called()
    repository.save_event_changes.assert_not_called()


@pytest.mark.parametrize("stage", ["extract", "verify"])
def test_agent_failure_no_retry_no_raw_error_log(pipeline, caplog, stage):
    run, agent, repository = pipeline
    getattr(agent, stage).side_effect = TimeoutError("원문과 evidence가 포함된 비공개 오류")
    result = run.process(notice())
    assert result["status"] == "FAILED" and getattr(agent, stage).call_count == 1
    repository.save_event_changes.assert_not_called()
    assert "비공개 오류" not in caplog.text


@pytest.mark.parametrize("fields,start,end,note", [
    ({"start_at": "2026-12-01", "end_at": "2026-12-02", "isAllDay": True},
     "2026-11-30T15:00:00Z", "2026-12-02T15:00:00Z", False),
    ({"end_at": "2026-12-01"}, "2026-12-01T05:00:00Z", "2026-12-01T15:00:00Z", False),
    ({"end_at": None}, "2026-12-01T05:00:00Z", "2026-12-01T15:00:00Z", True),
    ({"start_at": "2026-12-31", "end_at": None, "isAllDay": True},
     "2026-12-30T15:00:00Z", "2026-12-31T15:00:00Z", True),
    ({"start_at": "2026-12-01", "end_at": "2026-12-05T17:00:00+09:00", "isAllDay": False},
     "2026-11-30T15:00:00Z", "2026-12-05T08:00:00Z", False),
    ({"start_at": "2026-12-15", "end_at": "2026-12-15T16:30:00+09:00", "isAllDay": False},
     "2026-12-14T15:00:00Z", "2026-12-15T07:30:00Z", False),
    ({"start_at": "2026-12-01", "end_at": "2026-12-01T12:00:00Z", "isAllDay": False},
     "2026-11-30T15:00:00Z", "2026-12-01T12:00:00Z", False),
    ({"start_at": "2026-12-31", "end_at": "2027-01-02T17:00:00+09:00", "isAllDay": False},
     "2026-12-30T15:00:00Z", "2027-01-02T08:00:00Z", False),
])
def test_date_correction(modules, fields, start, end, note):
    _, dates, _, _ = modules
    saved = dates.normalize_event(candidate(**fields))
    assert saved["start_at"] == start and saved["end_at"] == end
    assert (dates.END_NOTE in saved["summary"]) == note


@pytest.mark.parametrize("fields", [{"start_at": "2026-02-30"}, {"start_at": "2026-12-01T14:00"},
                                    {"end_at": "2026-12-01T01:00:00Z"},
                                    {"start_at": "2026-12-01", "end_at": "2026-12-02"},
                                    {"start_at": "2026-12-01", "end_at": None},
                                    {"start_at": "2026-12-01", "end_at": "2026-12-01T00:00:00+09:00"},
                                    {"start_at": "2026-12-01", "isAllDay": True}, {"isAllDay": True}])
def test_invalid_dates_exclude_candidate(pipeline, fields):
    run, agent, repository = pipeline
    agent.extract.return_value = extracted(candidate(**fields))
    result = run.process(notice())
    assert result["status"] == "FAILED" and result["excludedCount"] == 1
    repository.save_event_changes.assert_not_called()


@pytest.mark.parametrize("fields,expected_start,expected_end", [
    ({"start_at": "2026-12-01", "end_at": "2026-12-05T17:00:00+09:00", "isAllDay": False},
     "2026-11-30T15:00:00Z", "2026-12-05T08:00:00Z"),
    ({"start_at": "2026-12-07T09:00:00+09:00", "end_at": "2026-12-10T17:00:00+09:00",
      "isAllDay": False, "summary": "학과 공통 교육 기간 중 매일 09~17시 운영"},
     "2026-12-07T00:00:00Z", "2026-12-10T08:00:00Z"),
    ({"start_at": "2026-12-07", "end_at": "2026-12-10", "isAllDay": True},
     "2026-12-06T15:00:00Z", "2026-12-10T15:00:00Z"),
])
def test_continuous_period_creates_one_schedule_and_one_calendar_event(
        modules, tmp_path, fields, expected_start, expected_end):
    contracts, _, images, processor = modules
    from flask import Flask
    from sqlalchemy import func, select
    from api.calendar import bp
    from db import schedules
    from db.engine import configure, init_db, make_engine, session_scope
    from db.models import Schedule
    from db.seed_data import load_reference

    engine = make_engine(str(tmp_path / "continuous.db"))
    init_db(engine)
    configure(engine)
    load_reference()
    event = candidate(**fields)
    agent = Mock()
    agent.extract.return_value = extracted(event)
    agent.verify.return_value = {"results": [checked()]}
    run = processor.Processor(agent, schedules, {58: contracts.Board((50,), "소프트웨어학과")},
                              images.ImageStore(tmp_path / "images"))
    try:
        result = run.process(notice(boardId=58))
        assert result["status"] == "COMPLETED" and result["savedCount"] == 1
        with session_scope() as session:
            assert session.scalar(select(func.count()).select_from(Schedule)) == 1
            row = session.scalar(select(Schedule))
            assert row.start_at == expected_start and row.end_at == expected_end
            assert row.description == event["summary"]
        app = Flask(__name__)
        app.register_blueprint(bp)
        response = app.test_client().get("/api/departments/50/events?month=2026-12")
        assert response.status_code == 200
        displayed, = response.json["events"]
        assert displayed["isAllDay"] == fields["isAllDay"]
        assert displayed["summary"] == event["summary"]
        if fields["isAllDay"]:
            assert displayed["startAt"] == "2026-12-07" and displayed["endAt"] == "2026-12-11"
        else:
            assert displayed["startAt"] == expected_start and displayed["endAt"] == expected_end
    finally:
        engine.dispose()


PNG = base64.b64encode(b"\x89PNG\r\n\x1a\nexample").decode()


def test_only_first_image_saved_once_and_removed_on_db_failure(pipeline):
    run, _, repository = pipeline
    message = notice(images=[{"contentType": "image/png", "dataBase64": PNG}, {"invalid": True}])
    assert run.process(message)["status"] == "COMPLETED"
    event = repository.save_event_changes.call_args.args[0][0]
    target = run.images.root / event["image_path"]
    assert target.read_bytes().startswith(b"\x89PNG")
    target.unlink()
    repository.save_event_changes.side_effect = RuntimeError("db failed")
    assert run.process(message)["error"] == "SAVE_FAILED"
    assert list(run.images.root.rglob("*.png")) == []


@pytest.mark.parametrize("images", [None, "bad", [{"contentType": "image/png", "dataBase64": "not-base64"}],
                                    [{"contentType": "image/png", "dataBase64": base64.b64encode(b"<html>").decode()}]])
def test_bad_first_image_does_not_prevent_schedule_save(pipeline, images):
    run, _, repository = pipeline
    result = run.process(notice(images=images))
    assert result["status"] == "COMPLETED"
    assert repository.save_event_changes.call_args.args[0][0]["image_path"] is None


def test_real_database_shared_departments_rollback_and_query(modules, tmp_path):
    contracts, _, images, processor = modules
    from flask import Flask
    from api.calendar import bp
    from db import schedules
    from db.engine import configure, init_db, make_engine
    from db.seed_data import load_reference

    engine = make_engine(str(tmp_path / "integration.db"))
    init_db(engine)
    configure(engine)
    load_reference()
    agent = Mock()
    agent.extract.return_value = extracted(candidate())
    agent.verify.return_value = {"results": [checked()]}
    run = processor.Processor(agent, schedules, {3: contracts.Board((1, 2, 3, 4, 5), "전체 계열")},
                              images.ImageStore(tmp_path / "images"))
    try:
        assert run.process(json.dumps(notice(), ensure_ascii=False))["status"] == "COMPLETED"
        assert run.process(notice())["reason"] == "ALREADY_SAVED_NOTICE"
        agent.extract.assert_called_once()
        app = Flask(__name__)
        app.register_blueprint(bp)
        client = app.test_client()
        ids = []
        for department in range(1, 6):
            response = client.get(f"/api/departments/{department}/events?month=2026-12")
            assert response.status_code == 200
            assert response.json["events"][0]["eventTitle"] == "진로 특강"
            ids.append(response.json["events"][0]["eventId"])
        assert len(set(ids)) == 1
        run.boards[3] = contracts.Board((1, 99999), "없는 학과 포함")
        failed = run.process(notice(noticeId="0002", images=[{"contentType": "image/png", "dataBase64": PNG}]))
        assert failed["error"] == "SAVE_FAILED"
        assert not schedules.has_saved_notice(3, "0002")
        assert list(run.images.root.rglob("*.png")) == []
    finally:
        engine.dispose()
