"""요청 하나의 에이전트 실행 상태. 모델에는 보이지 않고, 도구가 runtime.context 로만 읽는다."""
import logging
import threading
import time
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

MAX_MODEL_CALLS = 6          # 팀 확정: 모델 호출 6회
MAX_TOOL_CALLS = 8           # 팀 확정: 도구 호출 8회
TOTAL_LIMIT_SEC = 60         # 팀 확정: 큐 대기 포함 60초

NOTICE_TOOL_LIMIT = "도구 호출 횟수 상한 도달. 더 호출하지 말고 지금까지 얻은 정보로 답해야함."
NOTICE_TIMEOUT = "처리 시간 상한 도달. 더 호출하지 말고 지금까지 얻은 정보로 답해야함."
NOTICE_TOOL_ERROR = "도구 실행 중 오류. 사용자에게 잠시 후 다시 시도 안내 해야함."


@dataclass
class AgentContext:
    user_id: int | None = None
    department_id: int | None = None
    campus: str | None = None
    location: dict | None = None
    conversation_id: str | None = None
    deadline: float = field(default_factory=lambda: time.monotonic() + TOTAL_LIMIT_SEC)
    artifacts: list = field(default_factory=list)    # 도구가 모은 지도 artifact (호출 순서)
    trace: list = field(default_factory=list)        # 도구 호출 기록 (저장 후 tool_call 테이블에 적재)
    _started: int = field(default=0, init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def place_context(self) -> dict:
        """tools/places.py 가 읽는 값. user_id, campus, location"""
        return {"user_id": self.user_id, "campus": self.campus, "location": self.location}

    def final_artifacts(self) -> list:
        """응답에 담을 artifact. 장소가 있는 것이 하나라도 있으면 빈 것은 뺀다 (뒤의 빈 결과가 앞의 결과를 지우지 않게).
        모두 비었으면 마지막 하나만 남겨 FE 가 빈 지도로 보이게 한다."""
        with self._lock:
            found = [a for a in self.artifacts if a.get("places")]
            return found or self.artifacts[-1:]

    def run_tool(self, name: str, tool_input: dict, fn):
        """도구 본문 fn 을 상한과 시간 확인 후 실행한다. 예외 대신 안내 문구를 돌려준다.

        fn 은 content(str) 또는 (content, artifact) 또는 (content, artifact, retrieval) 을 반환.
        artifact 는 장소가 비어도 모은다 (결과 없음, 검색 실패도 FE 가 빈 지도로 보여준다).
        retrieval 은 문서 검색 기록 {query, filters, hits, index_id} 이며 호출 기록에 같이 담긴다.
        tool_input 에는 모델이 넘긴 인자만 담는다 (user_id 같은 서버 값 제외).
        """
        if time.monotonic() >= self.deadline:
            return NOTICE_TIMEOUT
        with self._lock:                        # 도구가 병렬로 불려도 상한을 넘지 않게 시작 때 센다
            if self._started >= MAX_TOOL_CALLS:
                return NOTICE_TOOL_LIMIT
            self._started += 1
        start = time.monotonic()
        try:
            out = fn()
            if isinstance(out, tuple):
                content, artifact, *rest = out
                retrieval = rest[0] if rest else None
            else:
                content, artifact, retrieval = out, None, None
            ok = True
        except Exception:
            log.exception("도구 실행 실패: %s", name)
            content, artifact, retrieval, ok = NOTICE_TOOL_ERROR, None, None, False
        with self._lock:
            if artifact:
                self.artifacts.append(artifact)
            entry = {"tool_name": name, "tool_input": tool_input, "success": ok,
                     "result_summary": content[:200], "duration_ms": int((time.monotonic() - start) * 1000)}
            if retrieval:
                entry["retrieval"] = retrieval
            self.trace.append(entry)
        return content