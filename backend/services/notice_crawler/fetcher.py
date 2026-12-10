"""게시판 HTTP 요청 (외부 요소: 교내 공지사항 웹사이트).

같은 호스트에는 REQUEST_INTERVAL_SEC 간격 이상으로만 요청한다. 실패는 FetchError로 알린다.
"""
from __future__ import annotations

import time
from urllib.parse import urlparse

import requests

from services import notice_settings as cfg

_last_request_at: dict[str, float] = {}


class FetchError(Exception):
    """네트워크 오류, 타임아웃, 4xx/5xx. 다음 주기에 다시 시도한다."""


def _wait_for_host(url: str) -> None:
    host = urlparse(url).hostname or ""
    elapsed = time.monotonic() - _last_request_at.get(host, float("-inf"))
    if elapsed < cfg.REQUEST_INTERVAL_SEC:
        time.sleep(cfg.REQUEST_INTERVAL_SEC - elapsed)
    _last_request_at[host] = time.monotonic()


def fetch_html(url: str) -> str:
    _wait_for_host(url)
    try:
        resp = requests.get(url, headers={"User-Agent": cfg.USER_AGENT}, timeout=cfg.REQUEST_TIMEOUT_SEC)
        resp.raise_for_status()
    except requests.RequestException as e:
        raise FetchError(str(e)) from e
    if resp.encoding is None or resp.encoding.lower() == "iso-8859-1":
        resp.encoding = resp.apparent_encoding
    return resp.text


def fetch_bytes(url: str, max_bytes: int = cfg.MAX_IMAGE_BYTES) -> bytes:
    """그림 파일 등 이진 내용. max_bytes 보다 크면 FetchError (캘린더로 넘길 첫 그림용)."""
    _wait_for_host(url)
    try:
        resp = requests.get(url, headers={"User-Agent": cfg.USER_AGENT}, timeout=cfg.REQUEST_TIMEOUT_SEC,
                            stream=True)
        resp.raise_for_status()
        data = b""
        for chunk in resp.iter_content(64 * 1024):
            data += chunk
            if len(data) > max_bytes:
                raise FetchError("그림이 너무 큼")
        return data
    except requests.RequestException as e:
        raise FetchError(str(e)) from e
