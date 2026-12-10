"""서비스 인증은 기존 데코레이터를 재사용하고 Google 연결은 별도로 처리한다."""
import secrets
from urllib.parse import urlencode

from flask import Blueprint, current_app, g, jsonify, redirect, request, session
from sqlalchemy.exc import SQLAlchemyError

from api.errors import ApiError
from api.guards import optional_user, require_user
from db.errors import DbError
from google_calendar.client import ConfigurationError, GoogleClient, GoogleError, Settings
from google_calendar.service import CalendarService

bp = Blueprint("google_calendar", __name__)
SESSION_ID = "google_calendar_session"


def init_google_calendar(app):
    app.extensions["google_calendar"] = CalendarService(GoogleClient(Settings.load()))


def service():
    return current_app.extensions["google_calendar"]


def session_id():
    if SESSION_ID not in session:
        session[SESSION_ID] = secrets.token_urlsafe(32)
    return session[SESSION_ID]


@bp.post("/api/events/google-calendar")
@require_user
def post_events():
    body = request.get_json(silent=True)
    ids = body.get("eventIds") if isinstance(body, dict) else None
    if not isinstance(ids, list) or not 1 <= len(ids) <= 10 or any(type(eid) is not int or eid <= 0 for eid in ids):
        raise ApiError(400, "INVALID_REQUEST", "eventIds는 최대 10개의 양의 정수 배열이어야 합니다.")
    try:
        result = service().export(g.user.id, session_id(), list(dict.fromkeys(ids)))
    except ConfigurationError:
        raise ApiError(503, "GOOGLE_NOT_CONFIGURED", "Google Calendar 연결 설정이 준비되지 않았습니다.") from None
    except (DbError, SQLAlchemyError):
        raise ApiError(503, "DB_ERROR", "일시적인 오류입니다. 잠시 후 다시 시도해 주세요.") from None
    return jsonify(result)


@bp.get("/api/auth/google-calendar/callback")
@optional_user
def callback():
    target = service().client.settings.frontend_url
    # 이 주소는 서버 설정에서만 얻으며 요청의 redirect/return URL을 사용하지 않는다.
    try:
        service().client.settings.validate()
    except ConfigurationError:
        raise ApiError(503, "GOOGLE_NOT_CONFIGURED", "Google Calendar 연결 설정이 준비되지 않았습니다.") from None
    sid = session.get(SESSION_ID, "")
    if g.user is None:
        service().states.forget_session(sid)
        status = "session_expired"
    else:
        try:
            status = service().callback(g.user.id, sid, request.args.get("state", ""),
                                        request.args.get("code", ""), request.args.get("error", ""))
        except (GoogleError, ConfigurationError, DbError, SQLAlchemyError, ApiError):
            status = "failed"
    return redirect(target + "?" + urlencode({"google_calendar": status}), code=303)
