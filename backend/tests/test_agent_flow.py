"""에이전트 흐름 테스트: 가짜 모델이 정한 순서대로 도구를 부르게 해서 도구 선택, 기록, 상한, 시간 초과를 본다.

OpenAI 를 부르지 않는다. LangChain 과 SQLAlchemy 가 없으면 건너뛴다.
확인할 것: 모델 호출 상한 도달 시 'end' 로 끝나는 동작은 LangChain 버전에 따라 다를 수 있다 (test_model_call_limit)
"""
import base64
import itertools
import os
import pathlib
import sys
import time

import pytest

os.environ.setdefault("DB_SECRET_KEY", base64.b64encode(b"k" * 32).decode())
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

pytest.importorskip("langchain")
pytest.importorskip("sqlalchemy")

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel  # noqa: E402
from langchain_core.messages import AIMessage  # noqa: E402
from pydantic import Field  # noqa: E402

from agent import runner  # noqa: E402
from agent.context import NOTICE_TIMEOUT, NOTICE_TOOL_ERROR, NOTICE_TOOL_LIMIT  # noqa: E402
from agent.limits import RateGate  # noqa: E402
from tools import chat_tools, doc_tools, map_tools, places, regulation_search  # noqa: E402

ARTIFACT = {"type": "map", "center": {"label": "c", "lat": 37.29, "lng": 126.97},
            "places": [{"place_id": "1", "name": "장소1"}]}


class FakeToolModel(GenericFakeChatModel):
    """정해 둔 AIMessage 를 차례로 돌려주고, 모델이 받은 메시지를 기록한다 (도구 바인딩은 무시)"""
    seen: list = Field(default_factory=list)

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, *args, **kwargs):
        self.seen.append(list(messages))
        return super()._generate(messages, *args, **kwargs)


def ai(text="", *calls):
    return AIMessage(content=text, tool_calls=[{"name": n, "args": a, "id": f"c{i}"} for i, (n, a) in enumerate(calls)])


@pytest.fixture(autouse=True)
def fresh_gate(monkeypatch):
    monkeypatch.setattr(runner, "_gate", RateGate(max_calls=1000))


@pytest.fixture
def search(monkeypatch):
    """places.search_places 가짜: 받은 인자를 calls 에 쌓는다"""
    calls = []

    def fake(mode, query, context):
        calls.append((mode, query, dict(context)))
        return f"{mode}:{query} 결과", ARTIFACT
    monkeypatch.setattr(places, "search_places", fake)
    return calls


def run(monkeypatch, messages, context=None, message="김밥집 알려줘"):
    model = FakeToolModel(messages=iter(messages))
    monkeypatch.setattr(runner, "build_model", lambda: model)
    trace = []
    ctx = {"user_id": 7, "campus": "자연과학", "location": None, **(context or {})}
    reply, artifacts = runner.run_agent(message, ctx, "시스템 프롬프트", trace=trace)
    return reply, artifacts, trace, model


def test_tool_schemas_hide_server_values():
    assert set(map_tools.search_by_keyword.args) == {"query"}
    assert set(map_tools.search_by_category.args) == {"category_code"}
    assert set(map_tools.list_my_likes.args) == {"all_campuses"}
    assert set(chat_tools.recall_conversation.args) == {"query", "last_n"}
    assert set(doc_tools.search_regulations.args) == {"query", "doc_type"}
    assert "CE7" in map_tools.search_by_category.description


def test_keyword_search_then_answer(monkeypatch, search):
    reply, artifacts, trace, model = run(monkeypatch, [
        ai("", ("search_by_keyword", {"query": "김밥"})), ai("장소1을 추천합니다.")])
    assert reply == "장소1을 추천합니다." and artifacts == [ARTIFACT]
    assert search == [("keyword", "김밥", {"user_id": 7, "campus": "자연과학", "location": None})]
    assert [(t["tool_name"], t["tool_input"], t["success"]) for t in trace] == [
        ("search_by_keyword", {"query": "김밥"}, True)]
    assert "user_id" not in str(model.seen)                # 모델이 받은 메시지에 서버 값 없음
    assert "자연과학" not in str(model.seen)


def test_no_results_returns_empty_map_artifact(monkeypatch):
    empty = {"type": "map", "center": {"label": "c", "lat": 1, "lng": 2}, "places": []}
    monkeypatch.setattr(places, "search_places", lambda *a: ("결과 없음", empty))
    reply, artifacts, trace, _ = run(monkeypatch, [
        ai("", ("search_by_keyword", {"query": "없는가게"})), ai("결과가 없습니다.")])
    assert reply == "결과가 없습니다." and artifacts == [empty] and len(trace) == 1


def test_empty_result_after_found_does_not_erase(monkeypatch):
    empty = {"type": "map", "center": {"label": "c", "lat": 1, "lng": 2}, "places": []}
    outputs = iter([("있음", ARTIFACT), ("없음", empty)])
    monkeypatch.setattr(places, "search_places", lambda *a: next(outputs))
    _, artifacts, _, _ = run(monkeypatch, [
        ai("", ("search_by_keyword", {"query": "김밥"})), ai("", ("search_by_keyword", {"query": "없는가게"})), ai("끝")])
    assert artifacts == [ARTIFACT]


@pytest.fixture
def regs(monkeypatch):
    """규정 검색 가짜: 받은 인자를 calls 에 쌓고 검색 기록도 돌려준다"""
    calls = []

    def fake(query, doc_type, context):
        calls.append((query, doc_type, dict(context)))
        return "규정 검색 결과 1건: 학칙 제25조(휴학)", {"query": query, "filters": {"doc_type": ["조문", "별표"]},
                                                  "index_id": None, "hits": [{"chunk_id": 1, "score": 0.8}]}
    monkeypatch.setattr(regulation_search, "search_regulations", fake)
    return calls


def test_regulation_search_uses_server_department(monkeypatch, regs):
    reply, artifacts, trace, model = run(monkeypatch, [
        ai("", ("search_regulations", {"query": "휴학 신청 기간"})), ai("학칙 제25조에 따릅니다.")],
        context={"department_id": 12}, message="휴학 언제까지야?")
    assert reply == "학칙 제25조에 따릅니다." and artifacts == []
    assert regs == [("휴학 신청 기간", None, {"department_id": 12})]
    assert trace[0]["tool_name"] == "search_regulations" and trace[0]["tool_input"] == {"query": "휴학 신청 기간", "doc_type": None}
    assert trace[0]["retrieval"]["hits"] == [{"chunk_id": 1, "score": 0.8}]
    assert "department_id" not in str(model.seen)                             # 모델은 학과 값을 받지 않는다


def test_regulation_and_place_search_in_one_request(monkeypatch, regs, search):
    reply, artifacts, trace, _ = run(monkeypatch, [
        ai("", ("search_regulations", {"query": "휴학", "doc_type": "조문"}), ("search_by_keyword", {"query": "김밥"})),
        ai("정리")])
    assert reply == "정리" and artifacts == [ARTIFACT] and len(trace) == 2
    assert [t["tool_name"] for t in trace if "retrieval" in t] == ["search_regulations"]


def test_two_searches_keep_order(monkeypatch, search):
    reply, artifacts, trace, _ = run(monkeypatch, [
        ai("", ("search_by_keyword", {"query": "김밥"})),
        ai("", ("search_by_category", {"category_code": "CE7"})),
        ai("끝")])
    assert reply == "끝" and len(artifacts) == 2
    assert [t["tool_name"] for t in trace] == ["search_by_keyword", "search_by_category"]
    assert [c[:2] for c in search] == [("keyword", "김밥"), ("category", "CE7")]


def test_my_likes_uses_campus_from_context(monkeypatch):
    seen = []
    monkeypatch.setattr(places, "my_likes_content", lambda campus, ctx: seen.append((campus, ctx["user_id"])) or "목록")
    run(monkeypatch, [ai("", ("list_my_likes", {})), ai("a"), ])
    run(monkeypatch, [ai("", ("list_my_likes", {"all_campuses": True})), ai("b")])
    assert seen == [("자연과학", 7), (None, 7)]


def test_tool_failure_still_answers(monkeypatch):
    def boom(*args):
        raise RuntimeError("kakao down")
    monkeypatch.setattr(places, "search_places", boom)
    reply, artifacts, trace, model = run(monkeypatch, [
        ai("", ("search_by_keyword", {"query": "김밥"})), ai("지금은 검색이 어렵습니다.")])
    assert reply == "지금은 검색이 어렵습니다." and artifacts == []
    assert trace[0]["success"] is False and NOTICE_TOOL_ERROR in str(model.seen[1])


def test_tool_call_limit(monkeypatch, search):
    nine = [("search_by_keyword", {"query": f"q{i}"}) for i in range(9)]
    reply, _, trace, model = run(monkeypatch, [ai("", *nine), ai("정리")])
    assert reply == "정리" and len(trace) == 8 and len(search) == 8
    assert NOTICE_TOOL_LIMIT in str(model.seen[1])


def test_model_call_limit_ends_without_error(monkeypatch, search):
    """모델이 끝없이 도구만 부르면 모델 호출 6회에서 멈추고, 예외 없이 문자열을 돌려준다"""
    forever = itertools.cycle([ai("", ("search_by_keyword", {"query": "김밥"}))])
    reply, _, trace, model = run(monkeypatch, forever)
    assert isinstance(reply, str) and reply
    assert len(model.seen) <= 6 and len(trace) <= 8


def test_deadline_returns_timeout_reply(monkeypatch):
    monkeypatch.setattr(places, "search_places", lambda *a: time.sleep(1.5) or ("x", ARTIFACT))
    reply, artifacts, trace, _ = run(monkeypatch, [
        ai("", ("search_by_keyword", {"query": "김밥"})), ai("답")],
        context={"deadline": time.monotonic() + 0.3})
    assert reply == runner.NOTICE_TIMEOUT_REPLY


def test_expired_deadline_does_not_call_model(monkeypatch):
    reply, artifacts, trace, model = run(monkeypatch, [ai("답")], context={"deadline": time.monotonic() - 1})
    assert reply in (runner.NOTICE_TIMEOUT_REPLY, runner.NOTICE_BUSY) and model.seen == []


def test_rate_gate_full_gives_busy_notice(monkeypatch):
    monkeypatch.setattr(runner, "_gate", RateGate(max_calls=1))
    run(monkeypatch, [ai("첫 요청")])
    reply, _, _, model = run(monkeypatch, [ai("둘째")], context={"deadline": time.monotonic() + 1})
    assert reply == runner.NOTICE_BUSY and model.seen == []


def test_model_error_becomes_notice(monkeypatch):
    reply, artifacts, _, _ = run(monkeypatch, [])          # 가짜 모델이 바로 소진되어 예외
    assert reply == runner.NOTICE_FAILED and artifacts == []


def test_history_and_summary_reach_model(monkeypatch):
    from agent.history import History
    model = FakeToolModel(messages=iter([ai("답")]))
    monkeypatch.setattr(runner, "build_model", lambda: model)
    h = History("앞부분 요약", [{"role": "user", "content": "이전 질문"}, {"role": "assistant", "content": "이전 답"}])
    runner.run_agent("새 질문", {"user_id": None}, "시스템", history=h)
    text = str(model.seen[0])
    assert "앞부분 요약" in text and "이전 질문" in text and "새 질문" in text
