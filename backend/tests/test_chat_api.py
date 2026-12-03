"""채팅 API 통합 테스트: 진짜 DB(임시 SQLite)에 대화가 저장되는지 본다. 에이전트(run_agent)만 가짜.

- 새 대화 생성, 메시지와 도구 호출 기록 저장, 대화 이어가기
- 남의 대화 접근 차단, 익명 대화를 로그인 후 이어가기
- 긴 대화 요약 저장
SQLAlchemy 가 없으면 건너뛴다
"""
import base64
import os
import pathlib
import sys

import pytest
from flask import Flask

os.environ.setdefault("DB_SECRET_KEY", base64.b64encode(b"k" * 32).decode())
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

pytest.importorskip("sqlalchemy")

from sqlalchemy import select  # noqa: E402

from agent import history as hist  # noqa: E402
from api import chat, guards  # noqa: E402
from api.errors import register_error_handlers  # noqa: E402
from db import configure, conversations, init_db, make_engine, session_scope  # noqa: E402
from db.models import ToolCall  # noqa: E402
from db.user import create_user  # noqa: E402

ARTIFACT = {"type": "map", "center": {"label": "c", "lat": 1, "lng": 2}, "places": [{"place_id": "1"}]}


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
def agent(monkeypatch):
    """가짜 run_agent. 받은 인자를 calls 에 쌓고 reply 를 '답N' 으로 돌려준다. 도구 기록 한 건을 trace 에 넣는다"""
    calls = []

    def fake(message, context, system_prompt, history=None, trace=None):
        calls.append({"message": message, "context": dict(context), "prompt": system_prompt, "history": history})
        if trace is not None:
            trace.append({"tool_name": "search_by_keyword", "tool_input": {"query": "김밥"}, "success": True,
                          "result_summary": "요약", "duration_ms": 5})
        return f"답{len(calls)}", [ARTIFACT]
    monkeypatch.setattr(chat, "run_agent", fake)
    return calls


@pytest.fixture
def app(engine):
    app = Flask(__name__)
    app.config.update(SECRET_KEY="test", TESTING=True)
    register_error_handlers(app)
    app.register_blueprint(chat.bp)
    return app


def client_for(app, user_id=None):
    client = app.test_client()
    if user_id is not None:
        with client.session_transaction() as sess:
            sess[guards.SESSION_KEY] = user_id
    return client


def post(client, **body):
    return client.post("/api/chat", json=body)


def stored(cid, user_id):
    return [(m["role"], m["content"]) for m in conversations.list_messages(cid, user_id)]


# --- 저장 ----------------------------------------------------------------------
def test_new_conversation_saves_both_messages(app, users, agent):
    resp = post(client_for(app, users[0]), message="김밥집 알려줘")
    body = resp.get_json()
    assert resp.status_code == 200 and body["reply"] == "답1" and body["artifacts"] == [ARTIFACT]
    cid = body["conversation_id"]
    assert stored(cid, users[0]) == [("user", "김밥집 알려줘"), ("agent", "답1")]
    assert conversations.get_conversation(cid, users[0])["title"] == "김밥집 알려줘"
    assert [c["id"] for c in conversations.list_conversations(users[0])] == [cid]


def test_tool_calls_saved_on_agent_message(app, users, agent):
    cid = post(client_for(app, users[0]), message="김밥").get_json()["conversation_id"]
    agent_msg = [m for m in conversations.list_messages(cid, users[0]) if m["role"] == "agent"][0]
    with session_scope() as s:
        rows = s.scalars(select(ToolCall)).all()
        assert [(r.message_id, r.tool_name, r.success) for r in rows] == [(agent_msg["id"], "search_by_keyword", 1)]
        assert "user_id" not in rows[0].input_json


def test_context_has_server_values(app, users, agent):
    post(client_for(app, users[0]), message="a", campus="자연과학", location={"lat": 37.3, "lng": 126.97})
    ctx = agent[0]["context"]
    assert (ctx["user_id"], ctx["campus"], ctx["location"]) == (users[0], "자연과학", {"lat": 37.3, "lng": 126.97})
    assert ctx["conversation_id"] and ctx["deadline"] > 0


def test_continue_conversation_passes_history(app, users, agent):
    client = client_for(app, users[0])
    cid = post(client, message="첫 질문").get_json()["conversation_id"]
    body = post(client, message="둘째 질문", conversation_id=cid).get_json()
    assert body["conversation_id"] == cid
    history = agent[1]["history"].messages
    assert history == [{"role": "user", "content": "첫 질문"}, {"role": "assistant", "content": "답1"}]
    assert len(stored(cid, users[0])) == 4


# --- 접근 ----------------------------------------------------------------------
def test_other_users_conversation_is_404(app, users, agent):
    cid = post(client_for(app, users[0]), message="a").get_json()["conversation_id"]
    resp = post(client_for(app, users[1]), message="b", conversation_id=cid)
    assert resp.status_code == 404 and len(agent) == 1
    assert post(client_for(app), message="b", conversation_id=cid).status_code == 404       # 비로그인도 막힘


def test_unknown_conversation_is_404(app, users, agent):
    assert post(client_for(app, users[0]), message="a", conversation_id="nope").status_code == 404


def test_anonymous_conversation_then_login_claims_it(app, users, agent):
    cid = post(client_for(app), message="익명 질문").get_json()["conversation_id"]
    assert agent[0]["context"]["user_id"] is None
    resp = post(client_for(app, users[0]), message="이어서", conversation_id=cid)
    assert resp.status_code == 200
    assert [c["id"] for c in conversations.list_conversations(users[0])] == [cid]
    assert len(stored(cid, users[0])) == 4
    assert post(client_for(app, users[1]), message="x", conversation_id=cid).status_code == 404


# --- 입력 ----------------------------------------------------------------------
@pytest.mark.parametrize("body", [{}, {"message": "  "}, {"message": "a" * (chat.MAX_MESSAGE_LEN+1)}, {"message": "a", "conversation_id": 5},
                                  {"message": "a", "location": {"lat": "x"}}, {"message": "a", "campus": 3}])
def test_invalid_input_422_saves_nothing(app, users, agent, body):
    resp = post(client_for(app, users[0]), **body)
    assert resp.status_code == 422 and agent == []
    assert conversations.list_conversations(users[0]) == []


# --- 요약 ----------------------------------------------------------------------
def test_long_conversation_saves_summary(app, users, agent, monkeypatch):
    monkeypatch.setattr(hist, "MAX_CONTEXT_CHARS", 60)
    monkeypatch.setattr(hist, "_llm_summarize", lambda prev, old: f"요약({len(old)}건)")
    client = client_for(app, users[0])
    cid = None
    for i in range(6):
        cid = post(client, message=f"질문 {i} " + "가" * 20, **({"conversation_id": cid} if cid else {})).get_json()["conversation_id"]
    conv = conversations.get_conversation(cid, users[0])
    assert conv["summary"].startswith("요약(") and conv["summary_upto_seq"] > 0
    last = agent[-1]["history"]
    assert last.summary == conv["summary"] and len(last.messages) <= hist.KEEP_RAW
    assert len(stored(cid, users[0])) == 12                       # 원문은 요약 후에도 모두 남는다


def test_summary_failure_does_not_break_chat(app, users, agent, monkeypatch):
    monkeypatch.setattr(hist, "MAX_CONTEXT_CHARS", 60)

    def boom(prev, old):
        raise RuntimeError("model down")
    monkeypatch.setattr(hist, "_llm_summarize", boom)
    client = client_for(app, users[0])
    cid = None
    for i in range(6):
        resp = post(client, message=f"질문 {i} " + "가" * 20, **({"conversation_id": cid} if cid else {}))
        assert resp.status_code == 200
        cid = resp.get_json()["conversation_id"]
    assert conversations.get_conversation(cid, users[0])["summary"] is None
