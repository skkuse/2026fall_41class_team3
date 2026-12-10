"""OpenAI Responses API 어댑터. 호출별 1회 요청, 자동 재시도 없음."""
import json
import math
import os
from urllib.request import Request, urlopen

from .contracts import EXTRACTION_SCHEMA, VERIFICATION_SCHEMA
from .prompts import EXTRACT, VERIFY


class AgentError(RuntimeError):
    pass


class OpenAIAgent:
    ENDPOINT = "https://api.openai.com/v1/responses"

    def __init__(self, api_key: str | None = None, *, model="gpt-5", timeout=120.0):
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY")
        if not self.api_key or not self.api_key.strip():
            raise ValueError("OPENAI_API_KEY_REQUIRED")
        if not model or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("INVALID_AGENT_CONFIGURATION")
        self.model, self.timeout = model, timeout

    def extract(self, inputs: dict) -> object:
        return self._request("calendar_extraction", EXTRACTION_SCHEMA, EXTRACT, inputs)

    def verify(self, inputs: dict, candidates: list[dict]) -> object:
        return self._request("calendar_verification", VERIFICATION_SCHEMA, VERIFY,
                             {**inputs, "candidates": candidates})

    def _request(self, name: str, schema: dict, instructions: str, inputs: dict) -> object:
        payload = {"model": self.model, "instructions": instructions,
                   "input": json.dumps(inputs, ensure_ascii=False), "store": False,
                   "text": {"format": {"type": "json_schema", "name": name,
                                       "strict": True, "schema": schema}}}
        request = Request(self.ENDPOINT, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                          headers={"Authorization": f"Bearer {self.api_key}",
                                   "Content-Type": "application/json"}, method="POST")
        try:
            with urlopen(request, timeout=self.timeout) as response:
                envelope = json.loads(response.read())
        except Exception:
            # HTTP 오류 본문·요청 원문·키를 외부 예외에 포함하지 않는다.
            raise AgentError("MODEL_REQUEST_FAILED") from None
        try:
            if envelope.get("status") != "completed" or envelope.get("error"):
                raise ValueError
            texts = []
            for item in envelope["output"]:
                if item.get("type") != "message":
                    continue  # reasoning 항목은 최종 출력 텍스트가 아니다.
                if item.get("role") != "assistant" or item.get("status") != "completed":
                    raise ValueError
                for part in item["content"]:
                    if part.get("type") != "output_text":
                        raise ValueError  # refusal도 저장 없이 실패 처리한다.
                    texts.append(part["text"])
            if not texts:
                raise ValueError
            return json.loads("".join(texts))
        except (ValueError, TypeError, KeyError, AttributeError):
            raise AgentError("INVALID_MODEL_RESPONSE") from None
