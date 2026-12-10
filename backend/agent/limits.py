"""LLM 요청 속도 제한: 분당 N건을 넘으면 순서대로 기다리고, 마감 안에 못 들어가면 포기한다."""
import threading
import time
from collections import deque


class RateGate:
    def __init__(self, max_calls: int = 30, window_sec: float = 60.0, clock=time.monotonic, sleep=time.sleep):
        self._max, self._window = max_calls, window_sec
        self._clock, self._sleep = clock, sleep
        self._stamps: deque[float] = deque()
        self._lock = threading.Lock()

    def acquire(self, deadline: float) -> bool:
        """자리를 얻으면 True. 기다려도 deadline 안에 자리가 안 나면 False"""
        while True:
            with self._lock:
                now = self._clock()
                while self._stamps and now - self._stamps[0] >= self._window:
                    self._stamps.popleft()
                if len(self._stamps) < self._max:
                    self._stamps.append(now)
                    return True
                wait = self._window - (now - self._stamps[0])
            if self._clock() + wait > deadline:
                return False
            self._sleep(wait)
