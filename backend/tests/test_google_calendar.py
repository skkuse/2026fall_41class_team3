"""실제 Google·비밀 환경 설정 없이 OAuth와 등록 실패 경계를 검증한다."""
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Event
from urllib.parse import parse_qs, urlsplit

import pytest
from flask import Flask

from api import register_api
from db import configure, init_db, make_engine, schedules, seed_data, user
from db.engine import session_scope
from db.errors import DbError
from db.models import GoogleConnection
from google_calendar.client import GoogleClient, GoogleError, Settings, UNCERTAIN
from google_calendar.service import CalendarService
from google_calendar.state import StateStore


class FakeGoogle(GoogleClient):
    def __init__(self):
        super().__init__(Settings("client", "secret", "http://127.0.0.1:5000/api/auth/google-calendar/callback", "http://127.0.0.1:5173/"))
        self.inserted = []
        self.exchanges = []
        self.refreshes = []
        self.sub = "google-sub-1"
        self.errors = []
        self.refresh_error = None
        self.block = None

    def exchange(self, code, pending):
        self.exchanges.append(code)
        return {"access_token": "access-SECRET", "refresh_token": "refresh-SECRET", "expires_in": 3600, "sub": self.sub}

    def refresh(self, token):
        self.refreshes.append(token)
        if self.refresh_error:
            raise GoogleError(self.refresh_error)
        return {"access_token": "renewed-SECRET", "expires_in": 3600}

    def insert(self, token, event):
        self.inserted.append((token, event))
        if self.block:
            started, release = self.block
            started.set()
            assert release.wait(5)
        if self.errors:
            error = self.errors.pop(0)
            if error:
                raise GoogleError(error)
        return {"id": "google-" + str(len(self.inserted)), "htmlLink": "https://calendar.google.com/calendar/event?eid=test"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_SECRET_KEY", base64.b64encode(b"k" * 32).decode())
    engine = make_engine(str(tmp_path / "google.db"))
    configure(engine)
    init_db(engine)
    seed_data.load_reference()
    uid = user.create_user("google-test@skku.edu")["id"]
    ids = schedules.save_event_changes([{
        "board_id": 58, "notice_id": "g-1", "notice_title": "원본 제목", "event_title": "학과 행사",
        "kind": "학과 행사", "start_at": "2026-12-08T05:00:00Z", "end_at": "2026-12-08T06:00:00Z",
        "summary": "행사 요약", "source_url": "https://example.com/notice/1", "location": "강당",
    }, {
        "board_id": 58, "notice_id": "g-1", "notice_title": "원본 제목", "event_title": "종일 행사",
        "kind": "학사일정", "start_at": "2026-12-08", "end_at": "2026-12-10", "is_all_day": True,
    }], 50)
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="test-session", SESSION_COOKIE_SECURE=False)
    register_api(app)
    app.config["SESSION_COOKIE_SECURE"] = False
    fake = FakeGoogle()
    svc = CalendarService(fake)
    app.extensions["google_calendar"] = svc
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = uid
    yield app, client, fake, svc, uid, ids, engine
    engine.dispose()


def connect(uid, expired=False):
    schedules.save_google_tokens(uid, "access-SECRET", datetime.now(timezone.utc) + timedelta(seconds=-10 if expired else 3600),
                                refresh_token="refresh-SECRET", google_account_id="google-sub-1")


def post(client, ids):
    return client.post("/api/events/google-calendar", json={"eventIds": ids})


def begin(client, ids):
    response = post(client, ids)
    assert response.status_code == 200 and set(response.json) == {"status", "authorizationUrl"}
    return parse_qs(urlsplit(response.json["authorizationUrl"]).query)


def callback(client, state, **kw):
    response = client.get("/api/auth/google-calendar/callback", query_string={"state": state, **kw})
    assert response.status_code == 303
    return parse_qs(urlsplit(response.location).query)["google_calendar"][0]


@pytest.mark.parametrize("body", [None, [], {}, {"eventIds": []}, {"eventIds": [True]}, {"eventIds": [0]},
                                  {"eventIds": [1.1]}, {"eventIds": ["1"]}, {"eventIds": [1] * 11}])
def test_input_contract(env, body):
    _, client, fake, _, _, _, _ = env
    response = client.post("/api/events/google-calendar", json=body)
    assert response.status_code == 400 and response.json["code"] == "INVALID_REQUEST"
    assert not fake.inserted


def test_guest_cannot_start_connection(env):
    app, _, fake, _, _, ids, _ = env
    response = post(app.test_client(), ids)
    assert response.status_code == 401 and response.json["code"] == "UNAUTHORIZED"
    assert not fake.inserted


def test_oauth_connects_only_then_repeated_selection_registers(env):
    _, client, fake, _, uid, ids, engine = env
    params = begin(client, ids)
    assert set(params["scope"][0].split()) == {"openid", "https://www.googleapis.com/auth/calendar.events.owned"}
    assert params["access_type"] == ["offline"] and params["code_challenge_method"] == ["S256"]
    assert callback(client, params["state"][0], code="approval") == "connected"
    assert not fake.inserted and not schedules.get_export_records(uid, ids)
    tokens = schedules.get_google_tokens(uid)
    assert tokens["google_account_id"] == "google-sub-1"
    with session_scope(engine) as s:
        connection = s.get(GoogleConnection, uid)
        assert b"access-SECRET" not in connection.access_token_enc
        assert b"refresh-SECRET" not in connection.refresh_token_enc
    result = post(client, [ids[0], ids[0], ids[1]]).json
    assert result["status"] == "success" and len(result["results"]) == 2
    assert all(not r["alreadyAdded"] for r in result["results"])
    timed, all_day = [p for _, p in fake.inserted]
    assert timed["summary"] == "학과 행사" and timed["start"]["dateTime"] == "2026-12-08T05:00:00+00:00"
    assert timed["description"] == "행사 요약\n\nhttps://example.com/notice/1" and timed["location"] == "강당"
    assert all_day["start"] == {"date": "2026-12-08"} and all_day["end"] == {"date": "2026-12-10"}
    again = post(client, ids).json
    assert all(r["alreadyAdded"] for r in again["results"]) and len(fake.inserted) == 2
    assert schedules.get_export_records(uid, ids)[ids[0]]["html_link"] == again["results"][0]["htmlLink"]
    assert "SECRET" not in str(again)


def test_latest_state_only_and_replay_is_rejected(env):
    _, client, fake, _, _, ids, _ = env
    first = begin(client, ids)["state"][0]
    second = begin(client, ids)["state"][0]
    assert callback(client, first, code="x") == "expired"
    assert callback(client, second, code="x") == "connected"
    assert callback(client, second, code="x") == "expired" and len(fake.exchanges) == 1


@pytest.mark.parametrize("outcome,query", [("denied", {"error": "access_denied"}), ("failed", {}),
                                         ("failed", {"error": "server_error"})])
def test_denied_and_missing_code_do_not_register(env, outcome, query):
    _, client, fake, _, uid, ids, _ = env
    state = begin(client, ids)["state"][0]
    assert callback(client, state, **query) == outcome
    assert not fake.exchanges and schedules.get_google_tokens(uid) is None
    assert callback(client, state, code="x") == "expired"


def test_session_and_user_binding(env):
    app, client, fake, _, uid, ids, _ = env
    state = begin(client, ids)["state"][0]
    other = app.test_client()
    with other.session_transaction() as sess:
        sess["user_id"] = uid
    assert callback(other, state, code="x") == "expired"
    with client.session_transaction() as sess:
        sess.pop("user_id")
    assert callback(client, state, code="x") == "session_expired" and not fake.exchanges


def test_account_switch_is_rejected_and_previous_tokens_remain(env):
    _, client, fake, _, uid, ids, _ = env
    connect(uid)
    schedules.invalidate_google_tokens(uid)
    fake.sub = "another-account"
    state = begin(client, ids)["state"][0]
    assert callback(client, state, code="x") == "account_mismatch"
    stored = schedules.get_google_tokens(uid)
    assert stored["google_account_id"] == "google-sub-1" and stored["access_token"] == ""


def test_expired_token_refresh_preserves_refresh_token(env):
    _, client, fake, _, uid, ids, _ = env
    connect(uid, expired=True)
    assert post(client, ids).json["status"] == "success"
    assert fake.refreshes == ["refresh-SECRET"]
    assert schedules.get_google_tokens(uid)["refresh_token"] == "refresh-SECRET"
    assert fake.inserted[0][0] == "renewed-SECRET"


def test_invalid_refresh_reconnects_without_erasing_identity(env):
    _, client, fake, _, uid, ids, _ = env
    connect(uid, expired=True)
    fake.refresh_error = "GOOGLE_AUTH_REQUIRED"
    begin(client, ids)
    assert not fake.inserted and schedules.get_google_tokens(uid)["google_account_id"] == "google-sub-1"


def test_partial_results_and_unauthorized_after_success(env):
    _, client, fake, _, uid, ids, _ = env
    connect(uid)
    fake.errors = [None, "GOOGLE_AUTH_REQUIRED"]
    fake.refresh_error = "GOOGLE_AUTH_REQUIRED"
    result = post(client, ids + [99999]).json
    assert result["status"] == "partial_success"
    assert [r["error"]["code"] if r["error"] else None for r in result["results"]] == [None, "GOOGLE_AUTH_REQUIRED", "EVENT_NOT_FOUND"]
    assert set(schedules.get_export_records(uid, ids)) == {ids[0]}


@pytest.mark.parametrize("error", ["GOOGLE_RATE_LIMITED", "GOOGLE_API_ERROR", "GOOGLE_RESULT_UNKNOWN"])
def test_failure_is_not_retried_or_recorded(env, error):
    _, client, fake, _, uid, ids, _ = env
    connect(uid)
    fake.errors = [error]
    result = post(client, ids[:1]).json
    assert result["status"] == "failed" and result["results"][0]["error"]["code"] == error
    assert len(fake.inserted) == 1 and not schedules.get_export_records(uid, ids)
    if error == "GOOGLE_RESULT_UNKNOWN":
        assert result["results"][0]["error"]["message"] == UNCERTAIN


@pytest.mark.parametrize("always_fail", [False, True])
def test_retry_only_export_record_and_keep_google_success(env, monkeypatch, always_fail):
    _, client, fake, _, uid, ids, _ = env
    connect(uid)
    original = schedules.record_export
    attempts = []
    def flaky(*args):
        attempts.append(args)
        if len(attempts) == 1 or always_fail:
            raise DbError("test")
        return original(*args)
    monkeypatch.setattr(schedules, "record_export", flaky)
    result = post(client, ids[:1]).json
    assert result["status"] == "success" and len(attempts) == 2 and len(fake.inserted) == 1
    assert bool(schedules.get_export_records(uid, ids)) is not always_fail


def test_missing_ids_do_not_start_oauth_and_db_failure_uses_common_error(env, monkeypatch):
    _, client, _, _, _, _, _ = env
    response = post(client, [9999])
    assert response.json["results"][0]["error"]["code"] == "EVENT_NOT_FOUND"
    def fail(_):
        raise DbError("private DB detail")
    monkeypatch.setattr(schedules, "get_events_by_ids", fail)
    response = post(client, [1])
    assert response.status_code == 503 and response.json["code"] == "DB_ERROR"
    assert "private" not in str(response.json)


def test_concurrent_clicks_create_once(env):
    app, _, fake, _, uid, ids, _ = env
    connect(uid)
    started, release = Event(), Event()
    fake.block = started, release
    def click():
        with app.test_client() as client:
            with client.session_transaction() as sess:
                sess["user_id"] = uid
            return post(client, ids[:1]).json
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(click)
        assert started.wait(5)
        second = pool.submit(click)
        release.set()
        results = [first.result(), second.result()]
    assert len(fake.inserted) == 1
    assert sorted(r["results"][0]["alreadyAdded"] for r in results) == [False, True]


def test_state_expiry_consumption_and_cleanup():
    clock = [0]
    states = StateStore(lambda: clock[0])
    p = states.issue(1, "s")
    clock[0] = 600
    assert states.consume(1, "s", p.value) is None
    p = states.issue(1, "s")
    assert states.consume(1, "s", "한글") is None
    p = states.issue(1, "s")
    states.forget_user(1)
    assert states.consume(1, "s", p.value) is None


def test_missing_google_settings_does_not_break_public_api(env):
    app, client, _, svc, _, ids, _ = env
    svc.client = GoogleClient(Settings("", "", "http://127.0.0.1:5000/api/auth/google-calendar/callback", "http://127.0.0.1:5173/"))
    assert client.get("/api/calendar/departments").status_code == 200
    response = post(client, ids)
    assert response.status_code == 503 and response.json["code"] == "GOOGLE_NOT_CONFIGURED"
