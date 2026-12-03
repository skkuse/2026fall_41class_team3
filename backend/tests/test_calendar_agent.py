"""GPT API 요청 계약과 오류 처리를 네트워크 없이 검증한다."""
import json
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError

import pytest


@pytest.fixture
def adapter(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from calendar_processing import openai_agent
    return openai_agent


def response(value, **overrides):
    return {"status": "completed", "error": None, "output": [
        {"type": "reasoning"},
        {"type": "message", "role": "assistant", "status": "completed", "content": [
            {"type": "output_text", "text": json.dumps(value)}]},
    ], **overrides}


def test_real_http_request_shape_and_full_inputs(adapter, monkeypatch):
    requests = []
    def fake_urlopen(request, timeout):
        requests.append((request, timeout))
        return BytesIO(json.dumps(response({"ok": True})).encode())
    monkeypatch.setattr(adapter, "urlopen", fake_urlopen)
    agent = adapter.OpenAIAgent("test-key")
    inputs = {"title": "공지", "content": "가" * 50000, "departmentName": "학과", "referenceMonth": "2026-11"}
    assert agent.extract(inputs) == {"ok": True}
    assert agent.verify(inputs, [{"event_title": "특강"}]) == {"ok": True}
    first, timeout = requests[0]
    assert timeout == 120 and first.full_url == "https://api.openai.com/v1/responses"
    assert first.get_header("Authorization") == "Bearer test-key"
    payload = json.loads(first.data)
    assert payload["model"] == "gpt-5" and payload["store"] is False
    assert payload["text"]["format"]["strict"] is True
    assert payload["text"]["format"]["schema"]["additionalProperties"] is False
    assert json.loads(payload["input"]) == inputs
    verification = json.loads(requests[1][0].data)
    assert json.loads(verification["input"])["candidates"] == [{"event_title": "특강"}]
    assert "referenceMonth를 상대 날짜의 기준일로 사용하지 않는다" in payload["instructions"]
    assert "최소 인덱스" in verification["instructions"]


@pytest.mark.parametrize("envelope", [
    response({}, status="incomplete"), response({}, error={"message": "private"}),
    response({}, output=[]), response({}, output=[{"type": "message", "role": "assistant", "status": "completed",
                                                 "content": [{"type": "refusal", "refusal": "private"}]}]),
    response({}, output=[{"type": "message", "role": "assistant", "status": "completed",
                          "content": [{"type": "output_text", "text": "invalid JSON private"}]}]),
    None,
])
def test_bad_model_responses_are_sanitized(adapter, monkeypatch, envelope):
    monkeypatch.setattr(adapter, "urlopen", lambda *a, **kw: BytesIO(json.dumps(envelope).encode()))
    with pytest.raises(adapter.AgentError, match="^INVALID_MODEL_RESPONSE$"):
        adapter.OpenAIAgent("test").extract({})


@pytest.mark.parametrize("error", [TimeoutError("private"), HTTPError("url", 429, "private", {}, None)])
def test_network_failures_are_not_retried(adapter, monkeypatch, error):
    calls = []
    def fail(*args, **kwargs):
        calls.append(1)
        raise error
    monkeypatch.setattr(adapter, "urlopen", fail)
    with pytest.raises(adapter.AgentError, match="^MODEL_REQUEST_FAILED$"):
        adapter.OpenAIAgent("test").extract({})
    assert calls == [1]


def test_missing_key_and_invalid_timeout(adapter, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="OPENAI_API_KEY_REQUIRED"):
        adapter.OpenAIAgent()
    for timeout in (0, -1, float("nan")):
        with pytest.raises(ValueError, match="INVALID_AGENT_CONFIGURATION"):
            adapter.OpenAIAgent("test", timeout=timeout)
