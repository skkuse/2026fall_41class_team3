"""사이드바 대화 내역 API 통합 테스트: 진짜 DB(임시 SQLite)로 목록, 메시지, 제목 변경, 삭제와 사용자 분리를 확인한다.
SQLAlchemy 가 없으면 건너뛴다
"""
import base64
import os
import pathlib
import sys
from datetime import datetime, timedelta, timezone

import pytest
from flask import Flask

os.environ.setdefault("DB_SECRET_KEY", base64.b64encode(b"k" * 32).decode())
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

pytest.importorskip("sqlalchemy")

from api import conversations as conv_api, guards  # noqa: E402
from api.errors import register_error_handlers  # noqa: E402
from db import configure, conversations, init_db, make_engine  # noqa: E402
from db.user import create_user  # noqa: E402
from db.util import TIME_FMT  # noqa: E402


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """대화 시각을 호출마다 1초씩 늘린다. 시각이 초 단위라 같은 초에 만든 대화는 순서를 가릴 수 없기 때문"""
    t = [datetime(2026, 1, 1, tzinfo=timezone.utc)]

    def tick():
        t[0] += timedelta(seconds=1)
        return t[0].strftime(TIME_FMT)
    monkeypatch.setattr(conversations, "now", tick)


@pytest.fixture
def engine(tmp_path):
    engine = make_engine(str(tmp_path / "t.db"))
    init_db(engine)
    configure(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def users(engine):
    return create_user("a@skku.edu")["id"], create_user("b@skku.edu")["id"]


@pytest.fixture
def app(engine):
    app = Flask(__name__)
    app.config.update(SECRET_KEY="test", TESTING=True)
    register_error_handlers(app)
    app.register_blueprint(conv_api.bp)
    return app


def client_for(app, user_id=None):
    client = app.test_client()
    if user_id is not None:
        with client.session_transaction() as sess:
            sess[guards.SESSION_KEY] = user_id
    return client


def make_conv(user_id, *texts):
    """대화 하나를 만들고 메시지를 user, agent 번갈아 넣는다"""
    cid = conversations.create_conversation(user_id)
    for i, text in enumerate(texts):
        conversations.add_message(cid, "user" if i % 2 == 0 else "agent", text)
    return cid


# --- 인증 ----------------------------------------------------------------------
@pytest.mark.parametrize("method,path", [("get", "/api/conversations"), ("get", "/api/conversations/x/messages"),
                                         ("patch", "/api/conversations/x"), ("delete", "/api/conversations/x")])
def test_login_required(app, method, path):
    resp = getattr(client_for(app), method)(path)
    assert resp.status_code == 401 and resp.get_json()["code"] == "UNAUTHORIZED"


# --- 목록 ----------------------------------------------------------------------
def test_list_only_mine_latest_first(app, users):
    older = make_conv(users[0], "첫 대화")
    newer = make_conv(users[0], "두번째 대화")
    make_conv(users[1], "남의 대화")
    make_conv(None, "익명 대화")
    items = client_for(app, users[0]).get("/api/conversations").get_json()["items"]
    assert [i["id"] for i in items] == [newer, older]
    assert set(items[0]) == {"id", "title", "created_at", "updated_at"} and items[0]["title"] == "두번째 대화"


def test_list_updated_after_new_message(app, users):
    first = make_conv(users[0], "a")
    second = make_conv(users[0], "b")
    conversations.add_message(first, "user", "다시 이어서")
    ids = [i["id"] for i in client_for(app, users[0]).get("/api/conversations").get_json()["items"]]
    assert ids == [first, second]


def test_list_limit_offset(app, users):
    ids = [make_conv(users[0], f"대화{n}") for n in range(5)]          # 최신이 마지막
    client = client_for(app, users[0])
    page = client.get("/api/conversations?limit=2&offset=1").get_json()["items"]
    assert [i["id"] for i in page] == [ids[3], ids[2]]


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "limit=x", "offset=-1"])
def test_list_invalid_params(app, users, query):
    assert client_for(app, users[0]).get(f"/api/conversations?{query}").status_code == 422


def test_empty_list(app, users):
    assert client_for(app, users[0]).get("/api/conversations").get_json() == {"items": []}


# --- 메시지 --------------------------------------------------------------------
def test_messages_in_order_without_tool_rows(app, users):
    cid = make_conv(users[0], "질문", "답변")
    conversations.add_message(cid, "tool", "내부 기록")
    body = client_for(app, users[0]).get(f"/api/conversations/{cid}/messages").get_json()
    assert body["conversation_id"] == cid and body["title"] == "질문"
    assert [(m["seq"], m["role"], m["content"]) for m in body["messages"]] == [(1, "user", "질문"), (2, "agent", "답변")]
    assert set(body["messages"][0]) == {"id", "seq", "role", "content", "created_at"}


def test_messages_other_users_or_unknown_is_404(app, users):
    cid = make_conv(users[0], "질문")
    assert client_for(app, users[1]).get(f"/api/conversations/{cid}/messages").status_code == 404
    assert client_for(app, users[0]).get("/api/conversations/nope/messages").status_code == 404


def test_anonymous_conversation_not_readable_by_user(app, users):
    cid = make_conv(None, "익명")
    assert client_for(app, users[0]).get(f"/api/conversations/{cid}/messages").status_code == 404


# --- 제목 변경 -----------------------------------------------------------------
def test_rename_persists(app, users):
    cid = make_conv(users[0], "질문")
    client = client_for(app, users[0])
    resp = client.patch(f"/api/conversations/{cid}", json={"title": "  김밥집\n추천  "})
    assert resp.status_code == 200 and resp.get_json() == {"id": cid, "title": "김밥집 추천"}
    assert conversations.get_conversation(cid, users[0])["title"] == "김밥집 추천"
    assert client.get("/api/conversations").get_json()["items"][0]["title"] == "김밥집 추천"


def test_rename_survives_later_messages(app, users):
    cid = make_conv(users[0], "질문")
    client_for(app, users[0]).patch(f"/api/conversations/{cid}", json={"title": "내 제목"})
    conversations.add_message(cid, "user", "이어서 질문")
    assert conversations.get_conversation(cid, users[0])["title"] == "내 제목"


@pytest.mark.parametrize("body", [{}, {"title": ""}, {"title": "   "}, {"title": 5}, {"title": "가" * 101}])
def test_rename_invalid_title_422(app, users, body):
    cid = make_conv(users[0], "질문")
    assert client_for(app, users[0]).patch(f"/api/conversations/{cid}", json=body).status_code == 422
    assert conversations.get_conversation(cid, users[0])["title"] == "질문"


def test_rename_max_length_ok(app, users):
    cid = make_conv(users[0], "질문")
    assert client_for(app, users[0]).patch(f"/api/conversations/{cid}", json={"title": "가" * 100}).status_code == 200


def test_rename_other_users_is_404_and_unchanged(app, users):
    cid = make_conv(users[0], "질문")
    assert client_for(app, users[1]).patch(f"/api/conversations/{cid}", json={"title": "해킹"}).status_code == 404
    assert conversations.get_conversation(cid, users[0])["title"] == "질문"


# --- 삭제 ----------------------------------------------------------------------
def test_delete_removes_conversation_and_messages(app, users):
    cid = make_conv(users[0], "질문", "답변")
    keep = make_conv(users[0], "남길 대화")
    client = client_for(app, users[0])
    resp = client.delete(f"/api/conversations/{cid}")
    assert resp.status_code == 200 and resp.get_json() == {"deleted": True}
    assert [i["id"] for i in client.get("/api/conversations").get_json()["items"]] == [keep]
    assert client.get(f"/api/conversations/{cid}/messages").status_code == 404
    assert conversations.list_messages(cid, users[0]) is None


def test_delete_other_users_is_404_and_kept(app, users):
    cid = make_conv(users[0], "질문")
    assert client_for(app, users[1]).delete(f"/api/conversations/{cid}").status_code == 404
    assert conversations.get_conversation(cid, users[0]) is not None


def test_delete_twice_second_is_404(app, users):
    cid = make_conv(users[0], "질문")
    client = client_for(app, users[0])
    assert client.delete(f"/api/conversations/{cid}").status_code == 200
    assert client.delete(f"/api/conversations/{cid}").status_code == 404
