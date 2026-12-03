"""캘린더 조회·저장. 일정은 UTC ISO 8601로 저장하고 종료값은 배타적이다.

기존 날짜·시간대 없는 KST 입력도 읽고 쓸 수 있다. 새 저장값은 UTC로 정규화한다.
후보 검증·종료값 보정과 공지 단위 중복 확인은 호출하는 Service가 담당한다.
"""
import re
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import case, delete, func, insert, select

from .engine import session_scope
from .models import (Board, CalendarExport, Department, Faculty, GoogleConnection, Schedule, ScheduleProcessing,
                     t_schedule_department)
from .util import decrypt_text, encrypt_text, from_dt, now

KST = timezone(timedelta(hours=9))
_TIME_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:\d{2})?)?"
)
KINDS = {"학사일정", "학과 행사", "공지 마감"}
UNDERGRADUATE_DEPARTMENTS = ("인문과학계열", "사회과학계열", "자연과학계열", "공학계열", "자유전공계열")


def _utc_time(value: str) -> str:
    if not isinstance(value, str) or not _TIME_RE.fullmatch(value):
        raise ValueError("일정 시각은 ISO 8601 형식이어야 합니다.")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=KST)
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _utc_julian(column):
    # 초기 DB의 날짜·KST 시각도 UTC 데이터와 같은 경계로 조회한다.
    naive = func.length(column).in_((10, 16, 19))
    return case((naive, func.julianday(column, "-9 hours")), else_=func.julianday(column))


# ---------- 조회 (명세 2.5, 6.1) ----------

def get_all_faculties_with_departments() -> list[dict]:
    """상위 분류·선택 단위를 이름순, 동명일 때 ID순으로 묶는다."""
    with session_scope() as s:
        rows = s.execute(select(Faculty.faculty_id, Faculty.name, Department.dept_id, Department.name)
                         .outerjoin(Department, Department.faculty_id == Faculty.faculty_id)
                         .order_by(Faculty.name, Faculty.faculty_id, Department.name, Department.dept_id)).all()
    out: dict[int, dict] = {}
    for fid, fname, did, dname in rows:
        f = out.setdefault(fid, {"id": fid, "name": fname, "departments": []})
        if did is not None:
            f["departments"].append({"id": did, "name": dname})
    return list(out.values())


def get_calendar_board_mappings() -> list[dict]:
    """활성 게시판과 선택 가능한 학과를 DB 관계로 연결한다. ID를 설정 파일에 복제하지 않는다."""
    with session_scope() as s:
        rows = s.execute(
            select(Board.board_id, Board.name, Department.dept_id, Department.name)
            .join(Department, Board.dept_id == Department.dept_id)
            .where(Board.is_active == 1, Board.scope == "DEPT", Department.is_selectable == 1)
            .order_by(Board.board_id)
        ).all()
        result = [{"board_id": bid, "board_name": name, "department_ids": [did], "department_name": dept}
                  for bid, name, did, dept in rows]
        # 제공 초기 데이터의 학부대학 공지는 SCHOOL이며 dept_id/faculty_id가 비어 있다.
        # 이 게시판만 기존 합의에 따라 학부대학의 다섯 계열에 연결한다.
        common_boards = s.execute(
            select(Board.board_id, Board.name)
            .where(Board.is_active == 1, Board.name == "학부대학 공지", Board.scope == "SCHOOL",
                   Board.dept_id.is_(None), Board.faculty_id.is_(None))
        ).all()
        if common_boards:
            departments = s.execute(
                select(Department.dept_id, Department.name)
                .join(Faculty, Faculty.faculty_id == Department.faculty_id)
                .where(Faculty.name == "학부대학", Department.is_selectable == 1,
                       Department.name.in_(UNDERGRADUATE_DEPARTMENTS))
                .order_by(Department.dept_id)
            ).all()
            if len(departments) != 5 or {name for _, name in departments} != set(UNDERGRADUATE_DEPARTMENTS):
                raise ValueError("UNDERGRADUATE_DEPARTMENT_MAPPING_INCOMPLETE")
            department_name = "학부대학 소속 전체 계열(" + "·".join(
                name.removesuffix("계열") for _, name in departments) + ")"
            result.extend({"board_id": bid, "board_name": name,
                           "department_ids": [did for did, _ in departments], "department_name": department_name}
                          for bid, name in common_boards)
    return sorted(result, key=lambda row: row["board_id"])


def _event(e: Schedule) -> dict:
    """DB 필드를 전달한다. 기존 ID별 조회 호출용 별칭도 유지한다."""
    return {"event_id": e.schedule_id,
            "image_urls": [e.image_path] if e.image_path else [],   # 경로 -> URL 변환은 API 쪽
            "title": e.event_title or e.notice_title,
            "event_title": e.event_title, "organizer": e.organizer, "image_path": e.image_path,
            "start_at": _utc_time(e.start_at),
            "end_at": _utc_time(e.end_at) if e.end_at else None, "is_all_day": bool(e.all_day),
            "location": e.place, "organization": e.organizer, "summary": e.description,
            "source_url": e.source_url,
            "created_at": None, "updated_at": None,                   # 11/18 요청으로 열 삭제 -> 필요하면 다시 추가
            "notice_title": e.notice_title, "kind": e.kind, "target_audience": e.target_audience}


def month_window(month: str, around: int = 2) -> tuple[str, str]:
    """한국 기준 월 범위의 UTC 시작·배타적 종료값."""
    if not isinstance(month, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}", month):
        raise ValueError("month는 YYYY-MM 형식이어야 합니다.")
    y, m = map(int, month.split("-"))
    date(y, m, 1)
    def add(k):
        t = y * 12 + (m - 1) + k
        return _utc_time(date(t // 12, t % 12 + 1, 1).isoformat())
    return add(-around), add(around + 1)


def get_department_events(department_id: int, month: str | None = None, months_around: int = 2,
                          *, range_start: str | None = None, range_end: str | None = None) -> list[dict]:
    """학과에 연결된 활성 일정, 시작 시각 순.

    month('YYYY-MM')를 주면 그 달 앞뒤 months_around개월과 기간이 겹치는 일정만 (명세 6.1).
    없으면 전체 (명세 1.3).
    """
    q = (select(Schedule).join(t_schedule_department, t_schedule_department.c.schedule_id == Schedule.schedule_id)
         .where(t_schedule_department.c.dept_id == department_id, Schedule.is_active == 1))
    if month is not None:
        if range_start is not None or range_end is not None:
            raise ValueError("month와 명시적인 조회 경계를 함께 사용할 수 없습니다.")
        range_start, range_end = month_window(month, months_around)
    if range_start is not None or range_end is not None:
        if range_start is None or range_end is None:
            raise ValueError("조회 시작·종료 경계가 모두 필요합니다.")
        lo, hi = _utc_time(range_start), _utc_time(range_end)
        if datetime.fromisoformat(lo) >= datetime.fromisoformat(hi):
            raise ValueError("조회 종료는 시작보다 뒤여야 합니다.")
        start, end = _utc_julian(Schedule.start_at), _utc_julian(Schedule.end_at)
        # 기존 DB의 종료값 없는 일정은 시작 시점이 범위 안일 때 조회한다.
        q = q.where(start < func.julianday(hi),
                    case((Schedule.end_at.is_(None), start >= func.julianday(lo)),
                         else_=end > func.julianday(lo)))
    with session_scope() as s:
        return [_event(e) for e in s.scalars(q.order_by(_utc_julian(Schedule.start_at), Schedule.schedule_id))]


def get_department_calendar(department_id: int, month: str | None = None,
                            *, range_start: str | None = None, range_end: str | None = None) -> dict | None:
    """GET /api/departments/{id}/events 응답 한 벌. 없는 학과면 None (API는 404)."""
    with session_scope() as s:
        d = s.get(Department, department_id)
        if d is None:
            return None
        name = d.name
    return {"department_id": department_id, "department_name": name,
            "events": get_department_events(department_id, month,
                                           range_start=range_start, range_end=range_end)}


def get_events_by_ids(event_ids: list[int]) -> list[dict]:
    """Google 캘린더 등록할 일정 (명세 1.5). 없는 id는 빠진다."""
    with session_scope() as s:
        return [_event(e) for e in s.scalars(select(Schedule).where(Schedule.schedule_id.in_(set(event_ids))))]


# ---------- 저장 (명세 3.7) ----------

def find_events_by_notice(board_id: int, notice_id: str) -> list[dict]:
    """같은 공지에서 이미 뽑은 일정 (기존 일정 비교용). board_id는 board 테이블의 id."""
    with session_scope() as s:
        return [_event(e) for e in s.scalars(select(Schedule).where(
            Schedule.board_id == int(board_id), Schedule.notice_id == str(notice_id)))]


def has_saved_notice(board_id: int, notice_id: str) -> bool:
    """단일 Worker의 agent 호출 전에 저장된 공지인지 확인한다."""
    with session_scope() as s:
        return s.scalar(select(Schedule.schedule_id).where(
            Schedule.board_id == int(board_id), Schedule.notice_id == str(notice_id)).limit(1)) is not None


def save_event_changes(events: list[dict], department_ids: int | list[int]) -> list[int]:
    """검증된 일정을 저장하고 학과에 연결한다. 한 트랜잭션, 실패하면 전부 롤백.

    events 항목 (LLM 출력 + 크롤러 원본을 합친 것, 명세 4.4.3):
        board_id, notice_id, notice_title, source_url        크롤러 원본 (필수: notice_title, board_id는 board 테이블의 id)
        start_at(필수), end_at, is_all_day, organizer, summary, location, event_title
        kind ('학사일정'|'학과 행사'|'공지 마감'), image_path, target_audience
    중복 판단과 종료값 보정은 Service에서 완료한다. 입력 순서대로 생성된 schedule_id를 반환한다.
    """
    dept_ids = [department_ids] if isinstance(department_ids, int) else list(dict.fromkeys(department_ids))
    if not dept_ids:
        raise ValueError("대상 학과 ID가 필요합니다.")
    out = []
    with session_scope() as s:
        for ev in events:
            start = _utc_time(ev["start_at"])
            end = _utc_time(ev["end_at"]) if ev.get("end_at") else None
            if end is not None and datetime.fromisoformat(end) <= datetime.fromisoformat(start):
                raise ValueError("종료 시각은 시작 시각보다 뒤여야 합니다.")
            if not ev.get("event_title") or ev.get("kind") not in KINDS:
                raise ValueError("일정 제목과 유효한 kind가 필요합니다.")
            e = Schedule(notice_title=ev["notice_title"], event_title=ev["event_title"],
                             description=ev.get("summary"), start_at=start, end_at=end,
                             all_day=int(bool(ev.get("is_all_day"))), place=ev.get("location"),
                             organizer=ev.get("organizer"), target_audience=ev.get("target_audience"),
                             kind=ev["kind"], source_url=ev.get("source_url"),
                             image_path=ev.get("image_path"), board_id=int(ev["board_id"]),
                             notice_id=str(ev["notice_id"]))
            s.add(e)
            s.flush()
            s.execute(insert(t_schedule_department),
                      [{"schedule_id": e.schedule_id, "dept_id": d} for d in dept_ids])
            out.append(e.schedule_id)
    return out


def deactivate_event(event_id: int) -> bool:
    """일정 취소 (추후 확장 DEACTIVATE). 조회에서 빠진다."""
    with session_scope() as s:
        e = s.get(Schedule, event_id)
        if e is None:
            return False
        e.is_active = 0
        return True


# ---------- 처리 결과 (명세 3.2.7) ----------

def record_processing_result(board_id: int, notice_id: str, status: str, reason: str | None = None,
                             error: str | None = None, event_count: int = 0) -> None:
    """status: COMPLETED | EXCLUDED | FAILED. 같은 공지는 마지막 결과로 덮어쓴다."""
    with session_scope() as s:
        key = (int(board_id), str(notice_id))
        r = s.get(ScheduleProcessing, key)
        if r is None:
            r = ScheduleProcessing(board_id=key[0], notice_id=key[1])
            s.add(r)
        r.status, r.reason, r.error, r.event_count, r.processed_at = status, reason, error, event_count, now()


def get_processing_result(board_id: int, notice_id: str) -> dict | None:
    """이미 처리한 공지인지 (같은 공지가 두 번 전달됐을 때 건너뛰기용)."""
    with session_scope() as s:
        r = s.get(ScheduleProcessing, (int(board_id), str(notice_id)))
        return None if r is None else {"status": r.status, "reason": r.reason, "error": r.error,
                                       "event_count": r.event_count, "processed_at": r.processed_at}


# ---------- Google 캘린더 연결 (명세 1.5·1.6, 6.2) ----------
# OAuth state와 보류 중인 등록 대상(eventId 목록)은 DB가 아니라 Flask 세션에 두는 것을 제안한다.

def save_google_tokens(user_id: int, access_token: str, expires_at: datetime | str,
                       refresh_token: str | None = None, google_account_id: str | None = None,
                       google_email: str | None = None) -> None:
    """토큰 저장 (암호화). refresh_token이 None이면 이미 있던 값을 유지한다."""
    exp = expires_at if isinstance(expires_at, str) else from_dt(expires_at)
    with session_scope() as s:
        g = s.get(GoogleConnection, user_id)
        if g is None:
            g = GoogleConnection(user_id=user_id, connected_at=now())
            s.add(g)
        g.access_token_enc, g.token_expires_at = encrypt_text(access_token), exp
        if refresh_token is not None:
            g.refresh_token_enc = encrypt_text(refresh_token)
        if google_account_id is not None:
            g.google_account_id = google_account_id
        if google_email is not None:
            g.google_email_enc = encrypt_text(google_email)


def get_google_tokens(user_id: int) -> dict | None:
    """{access_token, refresh_token, expires_at(UTC 문자열)}. 연결 안 했으면 None. 토큰은 FE로 보내지 않는다."""
    with session_scope() as s:
        g = s.get(GoogleConnection, user_id)
        if g is None:
            return None
        return {"access_token": decrypt_text(g.access_token_enc), "refresh_token": decrypt_text(g.refresh_token_enc),
                "expires_at": g.token_expires_at, "connected_at": g.connected_at}


def delete_google_connection(user_id: int) -> bool:
    """연결 해제 (토큰이 취소됐을 때 등)."""
    with session_scope() as s:
        return s.execute(delete(GoogleConnection).where(GoogleConnection.user_id == user_id)).rowcount > 0


def get_exported_events(user_id: int, event_ids: list[int] | None = None) -> dict[int, str]:
    """이미 Google에 넣은 일정 {event_id: google_event_id} (중복 등록 방지)."""
    q = select(CalendarExport.schedule_id, CalendarExport.google_event_id).where(CalendarExport.user_id == user_id)
    if event_ids is not None:
        q = q.where(CalendarExport.schedule_id.in_(set(event_ids)))
    with session_scope() as s:
        return dict(s.execute(q).all())


def record_export(user_id: int, event_id: int, google_event_id: str) -> None:
    """Google 등록 성공 기록. 다시 넣으면 google_event_id를 바꾼다."""
    with session_scope() as s:
        c = s.get(CalendarExport, (user_id, event_id))
        if c is None:
            s.add(CalendarExport(user_id=user_id, schedule_id=event_id, google_event_id=google_event_id,
                                 exported_at=now()))
        else:
            c.google_event_id, c.exported_at = google_event_id, now()
