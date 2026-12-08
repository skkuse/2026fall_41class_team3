"""단일 프로세스 OAuth state와 사용자별 등록 잠금. 토큰·일정 ID는 저장하지 않는다."""
import secrets
import time
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Lock


@dataclass(frozen=True)
class PendingState:
    value: str
    nonce: str
    verifier: str
    expires: float


class StateStore:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._lock = Lock()
        self._items = {}

    def issue(self, user_id: int, session_id: str) -> PendingState:
        current = self.clock()
        pending = PendingState(secrets.token_urlsafe(32), secrets.token_urlsafe(32),
                               secrets.token_urlsafe(64), current + 600)
        with self._lock:
            self._items = {k: v for k, v in self._items.items() if v.expires > current}
            self._items[(user_id, session_id)] = pending
        return pending

    def consume(self, user_id: int, session_id: str, value: str) -> PendingState | None:
        with self._lock:
            key = (user_id, session_id)
            pending = self._items.get(key)
            if not pending:
                return None
            if pending.expires <= self.clock():
                self._items.pop(key)
                return None
            if not secrets.compare_digest(pending.value.encode(), value.encode()):
                return None
            return self._items.pop(key)

    def forget_user(self, user_id: int) -> None:
        with self._lock:
            self._items = {k: v for k, v in self._items.items() if k[0] != user_id}

    def forget_session(self, session_id: str) -> None:
        with self._lock:
            self._items = {k: v for k, v in self._items.items() if k[1] != session_id}


class UserLocks:
    """외부 API 호출부터 성공 기록까지 직렬화한다. 사용이 끝난 잠금은 제거한다."""
    def __init__(self):
        self._guard = Lock()
        self._items = {}

    @contextmanager
    def hold(self, user_id: int):
        with self._guard:
            lock, count = self._items.get(user_id, (Lock(), 0))
            self._items[user_id] = (lock, count + 1)
        try:
            with lock:
                yield
        finally:
            with self._guard:
                _, count = self._items[user_id]
                if count == 1:
                    del self._items[user_id]
                else:
                    self._items[user_id] = (lock, count - 1)
