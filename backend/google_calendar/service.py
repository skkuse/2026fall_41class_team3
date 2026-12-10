"""확정 계약에 따른 등록 서비스. Google 조회·자동 재등록·보류 요청은 하지 않는다."""
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import SQLAlchemyError

from api.errors import ApiError
from db import schedules
from db.errors import DbError
from db.util import from_dt
from google_calendar.client import GoogleError, MESSAGES
from google_calendar.state import StateStore, UserLocks

log = logging.getLogger(__name__)
KST = timezone(timedelta(hours=9))
DB_ERRORS = (DbError, SQLAlchemyError)


def event_payload(event):
    start = datetime.fromisoformat(event["start_at"].replace("Z", "+00:00"))
    end = datetime.fromisoformat(event["end_at"].replace("Z", "+00:00")) if event["end_at"] else (
        start.astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    )
    if end <= start:
        raise ValueError("일정 종료 시각 오류")
    body = {"summary": event["event_title"] or event["notice_title"]}
    if event["is_all_day"]:
        body.update(start={"date": start.astimezone(KST).date().isoformat()},
                    end={"date": end.astimezone(KST).date().isoformat()})
    else:
        body.update(start={"dateTime": start.isoformat(), "timeZone": "Asia/Seoul"},
                    end={"dateTime": end.isoformat(), "timeZone": "Asia/Seoul"})
    description = "\n\n".join(v for v in (event["summary"], event["source_url"]) if v)
    if description:
        body["description"] = description
    if event["location"]:
        body["location"] = event["location"]
    return body


def success(eid, link, added):
    return {"eventId": eid, "status": "success", "htmlLink": link,
            "alreadyAdded": added, "error": None}


def failure(eid, code):
    return {"eventId": eid, "status": "failed", "htmlLink": None, "alreadyAdded": None,
            "error": {"code": code, "message": "일정을 찾을 수 없습니다." if code == "EVENT_NOT_FOUND" else MESSAGES[code]}}


def result_body(results):
    count = sum(r["status"] == "success" for r in results)
    return {"status": "success" if count == len(results) else "partial_success" if count else "failed",
            "results": results}


class CalendarService:
    def __init__(self, client, repository=schedules, clock=None):
        self.client = client
        self.repository = repository
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.states = StateStore()
        self.locks = UserLocks()

    def authorize(self, uid, sid):
        pending = self.states.issue(uid, sid)
        return {"status": "authorization_required", "authorizationUrl": self.client.authorization_url(pending)}

    def _check_identity(self, connection):
        if connection and not connection.get("google_account_id"):
            raise ApiError(503, "GOOGLE_DATA_MIGRATION_REQUIRED", "기존 Google 연결 데이터 확인이 필요합니다.")

    def _save_tokens(self, uid, response, sub=None):
        self.repository.save_google_tokens(
            uid, response["access_token"], from_dt(self.clock() + timedelta(seconds=response["expires_in"])),
            refresh_token=response.get("refresh_token"), google_account_id=sub,
        )

    def callback(self, uid, sid, state, code, error):
        pending = self.states.consume(uid, sid, state)
        if pending is None:
            return "expired"
        if error:
            return "denied" if error == "access_denied" else "failed"
        if not code:
            return "failed"
        with self.locks.hold(uid):
            existing = self.repository.get_google_tokens(uid)
            self._check_identity(existing)
            tokens = self.client.exchange(code, pending)
            if existing and existing["google_account_id"] != tokens["sub"]:
                return "account_mismatch"
            self._save_tokens(uid, tokens, tokens["sub"])
        return "connected"

    def _refresh(self, uid, connection):
        if not connection.get("refresh_token"):
            raise GoogleError("GOOGLE_AUTH_REQUIRED")
        tokens = self.client.refresh(connection["refresh_token"])
        self._save_tokens(uid, tokens, connection["google_account_id"])
        return {**connection, "access_token": tokens["access_token"],
                "refresh_token": tokens.get("refresh_token", connection["refresh_token"]),
                "expires_at": from_dt(self.clock() + timedelta(seconds=tokens["expires_in"]))}

    def export(self, uid, sid, ids):
        with self.locks.hold(uid):
            return self._export(uid, sid, ids)

    def _export(self, uid, sid, ids):
        repo = self.repository
        events = {e["event_id"]: e for e in repo.get_events_by_ids(ids)}
        records = repo.get_export_records(uid, ids)
        if any(not r["html_link"] for r in records.values()):
            raise ApiError(503, "GOOGLE_DATA_MIGRATION_REQUIRED", "기존 Google 등록 링크 데이터 확인이 필요합니다.")
        todo = [eid for eid in ids if eid in events and eid not in records]
        connection = repo.get_google_tokens(uid) if todo else None
        self._check_identity(connection)
        refreshed = False
        if todo:
            if not connection:
                return self.authorize(uid, sid)
            expired = datetime.fromisoformat(connection["expires_at"].replace("Z", "+00:00")) <= self.clock()
            if expired or not connection["access_token"]:
                try:
                    connection = self._refresh(uid, connection)
                    refreshed = True
                except GoogleError as error:
                    if error.code != "GOOGLE_AUTH_REQUIRED":
                        return result_body([success(eid, records[eid]["html_link"], True) if eid in records else
                                            failure(eid, "EVENT_NOT_FOUND" if eid not in events else error.code) for eid in ids])
                    repo.invalidate_google_tokens(uid)
                    return self.authorize(uid, sid)
        results = []
        auth_failed = False
        for eid in ids:
            if eid in records:
                results.append(success(eid, records[eid]["html_link"], True))
                continue
            if eid not in events:
                results.append(failure(eid, "EVENT_NOT_FOUND"))
                continue
            if auth_failed:
                results.append(failure(eid, "GOOGLE_AUTH_REQUIRED"))
                continue
            try:
                payload = event_payload(events[eid])
                try:
                    created = self.client.insert(connection["access_token"], payload)
                except GoogleError as error:
                    if error.code != "GOOGLE_AUTH_REQUIRED" or refreshed:
                        raise
                    refreshed = True
                    connection = self._refresh(uid, connection)
                    created = self.client.insert(connection["access_token"], payload)
            except GoogleError as error:
                if error.code == "GOOGLE_AUTH_REQUIRED":
                    auth_failed = True
                    repo.invalidate_google_tokens(uid)
                results.append(failure(eid, error.code))
                continue
            except ValueError:
                results.append(failure(eid, "GOOGLE_API_ERROR"))
                continue
            for attempt in range(2):
                try:
                    repo.record_export(uid, eid, created["id"], created["htmlLink"])
                    break
                except DB_ERRORS:
                    if attempt:
                        # Google 성공은 유지한다. 본문·토큰·외부 오류 원문은 기록하지 않는다.
                        log.warning("Google export record unavailable user_id=%s event_id=%s", uid, eid)
            results.append(success(eid, created["htmlLink"], False))
        return result_body(results)
