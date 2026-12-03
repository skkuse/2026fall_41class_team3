"""UTC 경계, 공지 식별과 다중 소속 저장의 회귀 검증."""
import base64
import os
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, insert, select
from sqlalchemy.exc import IntegrityError

os.environ.setdefault("DB_SECRET_KEY", base64.b64encode(b"k" * 32).decode())

from db import configure, init_db, make_engine, seed_data, user  # noqa: E402
from db import schedules as sc  # noqa: E402
from db.engine import session_scope  # noqa: E402
from db.models import Board, Department, Schedule, t_schedule_department  # noqa: E402

BOARD = 1          # seed 게시판 id (board.board_id)


@pytest.fixture(autouse=True)
def db(tmp_path):
    engine = make_engine(str(tmp_path / "t.db"))
    init_db(engine)
    configure(engine)
    seed_data.load_reference()
    yield engine
    engine.dispose()


def ev(start, end=None, title=None, notice="100", **kw):
    return {"board_id": BOARD, "notice_id": notice, "notice_title": "2026 SW 행사 안내", "source_url": "https://x",
            "start_at": start, "end_at": end, "event_title": title or "일정", "is_all_day": "T" not in start,
            "kind": "학과 행사",
            "organizer": "소프트웨어학과", "summary": "요약", "location": None, **kw}


def test_faculties_grouped():
    fs = sc.get_all_faculties_with_departments()
    assert len(fs) == 17 and sum(len(f["departments"]) for f in fs) == 78
    assert set(fs[0]) == {"id", "name", "departments"}
    assert [f["name"] for f in fs] == sorted(f["name"] for f in fs)
    for faculty in fs:
        names = [d["name"] for d in faculty["departments"]]
        assert names == sorted(names)


def test_save_multiple_candidates_and_shared_departments():
    r = sc.save_event_changes([ev("2026-11-20T14:00", "2026-11-21", "특강"), ev("2026-12-01")], 1)
    assert len(r) == 2 and all(isinstance(i, int) for i in r)
    assert sc.has_saved_notice(BOARD, "100")
    shared = sc.save_event_changes([ev("2026-11-21", title="공통 행사", notice="200")], [1, 2, 3, 4, 5])
    assert len(shared) == 1
    assert [e["event_id"] for e in sc.get_department_events(5)] == shared
    again = sc.save_event_changes([ev("2026-11-20T14:00", "2026-11-21", "특강")], [1, 2])
    assert again[0] not in r  # 중복 확인은 agent 호출 전 Service에서 수행한다.
    assert [e["title"] for e in sc.get_department_events(2)] == ["특강", "공통 행사"]
    assert len(sc.find_events_by_notice(BOARD, 100)) == 3
    with pytest.raises(ValueError):
        sc.save_event_changes([ev("2026/11/20")], 1)


def test_month_window_and_calendar():
    sc.save_event_changes([ev("2026-08-31"), ev("2026-09-01"), ev("2027-01-31T10:00"), ev("2027-02-01"),
                           ev("2026-08-20", "2026-09-02", "걸친 일정")], 1)
    got = [e["start_at"] for e in sc.get_department_events(1, month="2026-11")]
    assert got == ["2026-08-19T15:00:00Z", "2026-08-31T15:00:00Z", "2027-01-31T01:00:00Z"]
    cal = sc.get_department_calendar(1, "2026-11")
    assert cal["department_id"] == 1 and len(cal["events"]) == 3
    assert "last_successful_sync_at" not in cal
    assert sc.get_department_calendar(9999) is None
    eid = cal["events"][0]["event_id"]
    assert sc.deactivate_event(eid) and len(sc.get_department_events(1, "2026-11")) == 2


def test_processing_result():
    assert sc.get_processing_result(BOARD, "7") is None
    sc.record_processing_result(BOARD, 7, "FAILED", error="schema")
    sc.record_processing_result(BOARD, 7, "COMPLETED", reason="행사", event_count=2)
    assert sc.get_processing_result(BOARD, "7")["status"] == "COMPLETED"



def test_board_fk():
    """board_id는 board 테이블을 가리킨다: 없는 게시판 거부, 게시판 삭제 시 일정은 남고 처리 기록은 지워짐."""
    with pytest.raises(IntegrityError):
        sc.save_event_changes([ev("2026-11-20"), ev("2026-11-21", board_id=9999)], 1)
    assert not sc.has_saved_notice(BOARD, "100")
    with pytest.raises(IntegrityError):
        sc.record_processing_result(9999, 1, "FAILED")
    eid = sc.save_event_changes([ev("2026-11-20")], 1)[0]
    sc.record_processing_result(BOARD, 1, "COMPLETED", event_count=1)
    with session_scope() as s:
        s.execute(delete(Board).where(Board.board_id == BOARD))
    with session_scope() as s:
        assert s.scalar(select(Schedule.board_id).where(Schedule.schedule_id == eid)) is None
    assert sc.get_processing_result(BOARD, 1) is None
    assert not sc.has_saved_notice(BOARD, "100")


def test_notice_lookup_distinguishes_integer_board_ids():
    first = sc.save_event_changes([ev("2026-11-20")], 1)[0]
    other = sc.save_event_changes([ev("2026-11-20", board_id=2)], 1)[0]
    assert sc.has_saved_notice(BOARD, "100")
    assert sc.has_saved_notice(2, "100")
    assert not sc.has_saved_notice(BOARD, "101")
    assert not sc.has_saved_notice(9999, "100")
    assert [e["event_id"] for e in sc.find_events_by_notice(BOARD, "100")] == [first]
    assert [e["event_id"] for e in sc.find_events_by_notice(2, "100")] == [other]
    with session_scope() as s:
        saved_board = s.scalar(select(Schedule.board_id).where(Schedule.schedule_id == first))
    assert isinstance(saved_board, int) and saved_board == BOARD

def test_google_tokens_and_export():
    u = user.create_user("g@skku.edu")["id"]
    eid = sc.save_event_changes([ev("2026-11-20")], 1)[0]
    assert sc.get_google_tokens(u) is None
    sc.save_google_tokens(u, "at1", datetime(2026, 11, 22, 12, tzinfo=timezone.utc), refresh_token="rt1")
    sc.save_google_tokens(u, "at2", "2026-11-22T13:00:00Z")                  # refresh 없음 -> 기존 유지
    t = sc.get_google_tokens(u)
    assert (t["access_token"], t["refresh_token"], t["expires_at"]) == ("at2", "rt1", "2026-11-22T13:00:00Z")
    assert sc.get_events_by_ids([eid, 999])[0]["event_id"] == eid
    sc.record_export(u, eid, "gid1")
    assert sc.get_exported_events(u, [eid]) == {eid: "gid1"}
    assert sc.delete_google_connection(u) and sc.get_google_tokens(u) is None


def test_utc_window_excludes_end_equal_to_start_and_start_equal_to_end():
    assert sc.month_window("2026-11") == ("2026-08-31T15:00:00Z", "2027-01-31T15:00:00Z")
    saved = sc.save_event_changes([
        ev("2026-08-30T00:00:00Z", "2026-08-31T15:00:00Z", "종료 경계"),
        ev("2026-08-31T15:00:00Z", "2026-09-01T00:00:00Z", "시작 경계"),
        ev("2027-01-31T15:00:00Z", "2027-01-31T16:00:00Z", "조회 범위 밖"),
    ], 1)
    assert [e["event_id"] for e in sc.get_department_events(1, "2026-11")] == [saved[1]]


def test_legacy_kst_records_remain_visible_at_the_correct_boundary():
    with session_scope() as s:
        event = Schedule(notice_title="기존 공지", event_title="기존 종일", kind="학과 행사",
                         start_at="2026-09-01", end_at="2026-09-02", all_day=1)
        s.add(event)
        s.flush()
        s.execute(insert(t_schedule_department), {"schedule_id": event.schedule_id, "dept_id": 1})
    got = sc.get_department_events(1, "2026-11")
    assert got[0]["start_at"] == "2026-08-31T15:00:00Z"


def test_one_bad_candidate_or_department_rolls_back_all_rows():
    with pytest.raises(ValueError):
        sc.save_event_changes([ev("2026-11-20"), ev("2026-02-30")], 1)
    assert not sc.has_saved_notice(BOARD, "100")
    with pytest.raises(IntegrityError):
        sc.save_event_changes([ev("2026-11-20")], [1, 99999])
    assert not sc.has_saved_notice(BOARD, "100")


def test_board_mapping_uses_database_relationships_and_undergraduate_exception():
    mappings = {row["board_id"]: row for row in sc.get_calendar_board_mappings()}
    assert mappings[58]["department_ids"] == [50]
    assert mappings[58]["department_name"] == "소프트웨어학과"
    assert mappings[60]["department_ids"] == [73]
    assert mappings[3]["department_ids"] == [1, 2, 3, 4, 5]
    assert {1, 2, 4, 59}.isdisjoint(mappings)  # 학교·단과대학 및 선택 제외 학부 게시판
    with session_scope() as s:
        s.get(Board, 58).dept_id = 73
        s.get(Department, 73).name = "변경된 전공명"
        s.get(Board, 60).is_active = 0
    changed = {row["board_id"]: row for row in sc.get_calendar_board_mappings()}
    assert changed[58]["department_ids"] == [73]
    assert changed[58]["department_name"] == "변경된 전공명"
    assert 60 not in changed


def test_board_mapping_excludes_unselectable_departments():
    with session_scope() as s:
        s.get(Department, 50).is_selectable = 0
    assert 58 not in {row["board_id"] for row in sc.get_calendar_board_mappings()}


def test_undergraduate_mapping_requires_all_five_departments():
    with session_scope() as s:
        s.get(Department, 5).is_selectable = 0
    with pytest.raises(ValueError, match="UNDERGRADUATE_DEPARTMENT_MAPPING_INCOMPLETE"):
        sc.get_calendar_board_mappings()
