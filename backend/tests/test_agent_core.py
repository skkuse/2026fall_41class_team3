"""에이전트 핵심 로직 단위 테스트 (LangChain, DB 불필요): 상한, 시간, 속도 제한, 대화 요약"""
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from agent import history as hist  # noqa: E402
from agent.context import (MAX_TOOL_CALLS, NOTICE_TIMEOUT, NOTICE_TOOL_ERROR, NOTICE_TOOL_LIMIT,  # noqa: E402
                           AgentContext)
from agent.limits import RateGate  # noqa: E402

MAP = {"type": "map", "center": {"label": "x", "lat": 1, "lng": 2}, "places": [{"place_id": "1"}]}
EMPTY_MAP = {"type": "map", "center": {"label": "x", "lat": 1, "lng": 2}, "places": []}


# --- run_tool ------------------------------------------------------------------
def test_run_tool_records_and_collects_artifact():
    ctx = AgentContext(user_id=7)
    assert ctx.run_tool("t", {"query": "김밥"}, lambda: ("내용", MAP)) == "내용"
    assert ctx.final_artifacts() == [MAP]
    entry = ctx.trace[0]
    assert (entry["tool_name"], entry["tool_input"], entry["success"]) == ("t", {"query": "김밥"}, True)
    assert "user_id" not in entry["tool_input"]


def test_empty_places_artifact_is_collected():
    ctx = AgentContext()
    ctx.run_tool("t", {}, lambda: ("결과 없음", EMPTY_MAP))
    assert ctx.final_artifacts() == [EMPTY_MAP] and len(ctx.trace) == 1


def test_final_artifacts_drops_empty_when_results_exist():
    ctx = AgentContext()
    ctx.run_tool("t", {}, lambda: ("a", MAP))
    ctx.run_tool("t", {}, lambda: ("b", EMPTY_MAP))          # 뒤의 빈 결과가 앞의 결과를 지우면 안 된다
    assert ctx.final_artifacts() == [MAP]


def test_final_artifacts_keeps_last_empty_only():
    ctx = AgentContext()
    first = {**EMPTY_MAP, "n": 1}
    last = {**EMPTY_MAP, "n": 2}
    ctx.run_tool("t", {}, lambda: ("a", first))
    ctx.run_tool("t", {}, lambda: ("b", last))
    assert ctx.final_artifacts() == [last]


def test_no_artifact_stays_empty():
    ctx = AgentContext()
    ctx.run_tool("t", {}, lambda: "텍스트만")
    assert ctx.final_artifacts() == []


def test_artifacts_keep_call_order():
    ctx = AgentContext()
    first, second = {**MAP, "n": 1}, {**MAP, "n": 2}
    ctx.run_tool("t", {}, lambda: ("a", first))
    ctx.run_tool("t", {}, lambda: ("b", second))
    assert [a["n"] for a in ctx.final_artifacts()] == [1, 2]


def test_retrieval_is_attached_to_trace_entry():
    ctx = AgentContext()
    record = {"query": "휴학", "filters": {}, "index_id": None, "hits": [{"chunk_id": 1, "score": 0.5}]}
    assert ctx.run_tool("search_regulations", {"query": "휴학"}, lambda: ("본문", None, record)) == "본문"
    assert ctx.trace[0]["retrieval"] == record and ctx.final_artifacts() == []


def test_trace_entry_without_retrieval_has_no_key():
    ctx = AgentContext()
    ctx.run_tool("t", {}, lambda: ("a", MAP))
    ctx.run_tool("t", {}, lambda: ("b", None, None))
    assert all("retrieval" not in e for e in ctx.trace)


def test_tool_exception_becomes_notice():
    ctx = AgentContext()

    def boom():
        raise RuntimeError("x")
    assert ctx.run_tool("t", {}, boom) == NOTICE_TOOL_ERROR
    assert ctx.trace[0]["success"] is False and ctx.final_artifacts() == []


def test_tool_call_limit():
    ctx = AgentContext()
    for _ in range(MAX_TOOL_CALLS):
        assert ctx.run_tool("t", {}, lambda: "ok") == "ok"
    ran = []
    assert ctx.run_tool("t", {}, lambda: ran.append(1)) == NOTICE_TOOL_LIMIT
    assert ran == [] and len(ctx.trace) == MAX_TOOL_CALLS       # 상한 뒤에는 실행도 기록도 없다


def test_deadline_stops_tools():
    ctx = AgentContext(deadline=time.monotonic() - 1)
    ran = []
    assert ctx.run_tool("t", {}, lambda: ran.append(1)) == NOTICE_TIMEOUT
    assert ran == [] and ctx.trace == []


# --- RateGate ------------------------------------------------------------------
class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, sec):
        self.now += sec


def test_gate_allows_up_to_max_then_waits():
    clock = Clock()
    gate = RateGate(max_calls=2, window_sec=60, clock=clock, sleep=clock.sleep)
    assert gate.acquire(deadline=1000) and gate.acquire(deadline=1000)
    assert gate.acquire(deadline=1000)               # 세 번째는 창이 비길 때까지 기다린 뒤 통과
    assert clock.now == 60


def test_gate_gives_up_when_deadline_too_close():
    clock = Clock()
    gate = RateGate(max_calls=1, window_sec=60, clock=clock, sleep=clock.sleep)
    assert gate.acquire(deadline=100)
    assert gate.acquire(deadline=30) is False
    assert clock.now == 0                            # 기다리지 않고 바로 포기


# --- 대화 요약 ------------------------------------------------------------------
def rows(n, size=10):
    return [{"seq": i, "role": "user" if i % 2 else "agent", "content": "가" * size} for i in range(1, n + 1)]


def test_short_history_not_summarized():
    h = hist.prepare_history(None, 0, rows(4), summarize=lambda *a: 1 / 0)
    assert h.new_summary is None and len(h.messages) == 4
    assert [m["role"] for m in h.messages] == ["user", "assistant", "user", "assistant"]


def test_long_history_summarizes_old_keeps_recent(monkeypatch):
    monkeypatch.setattr(hist, "MAX_CONTEXT_CHARS", 100)
    seen = {}

    def fake(prev, old):
        seen["prev"], seen["n"] = prev, len(old)
        return "요약문"
    h = hist.prepare_history("이전요약", 0, rows(10, size=30), summarize=fake)
    assert (h.summary, h.new_summary, h.summarized_upto) == ("요약문", "요약문", 4)
    assert len(h.messages) == hist.KEEP_RAW and seen == {"prev": "이전요약", "n": 4}


def test_summary_failure_falls_back_to_raw(monkeypatch):
    monkeypatch.setattr(hist, "MAX_CONTEXT_CHARS", 100)
    monkeypatch.setattr(hist, "MAX_RAW_ON_FAIL", 8)

    def boom(prev, old):
        raise RuntimeError("model down")
    h = hist.prepare_history("이전요약", 0, rows(10, size=30), summarize=boom)
    assert h.new_summary is None and h.summarized_upto is None
    assert h.summary == "이전요약" and len(h.messages) == 8


def test_empty_summary_counts_as_failure(monkeypatch):
    monkeypatch.setattr(hist, "MAX_CONTEXT_CHARS", 100)
    h = hist.prepare_history(None, 0, rows(10, size=30), summarize=lambda p, o: "  ")
    assert h.new_summary is None


def test_tool_rows_ignored():
    data = rows(2) + [{"seq": 3, "role": "tool", "content": "x"}]
    assert len(hist.prepare_history(None, 0, data).messages) == 2
