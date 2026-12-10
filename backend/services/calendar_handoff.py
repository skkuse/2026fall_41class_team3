"""수집한 공지를 캘린더 파트로 넘긴다. 공지는 DB에 저장하지 않고, 넘긴 뒤 배치에서는 버린다.

형식은 캘린더 파트 crawler.py 가 만들던 JSONL 과 같다 (한 줄에 공지 1건):
    {"boardId": 58, "noticeId": "12345", "title": "...", "content": "...", "sourceUrl": "https://...",
     "images": [{"contentType": "image/png", "dataBase64": "..."}]}
- boardId 는 DB board_id (캘린더 board_mapping 과 같은 번호).
- noticeId 는 게시판의 글 번호 문자열. 번호 없는 글은 제목 해시로 만든 음수.
- content 는 본문. 그림만 있는 글은 제목.
- images 는 본문의 첫 그림 1장만 (캘린더 Worker 는 첫 그림만 쓴다). 받지 못하면 crawler.py 와 같이 빈 항목을 넣어
  다른 그림이 대표 그림으로 바뀌지 않게 한다.

CALENDAR_INBOX_DIR 는 저장소가 아니라 우체통이다:
1) 게시판마다 새 글이 있으면 파일 하나를 만든다 (다 쓴 뒤 이름을 바꾸므로 .jsonl 파일은 항상 완성본).
2) 주기 끝에 deliver_pending() 이 캘린더 Worker(python -m calendar_processing.worker --input <파일>)를 돌리고,
   성공한 파일은 바로 지운다. 실패한 파일만 남아 다음 주기에 다시 넘긴다.
캘린더 코드(calendar_processing)가 아직 없는 브랜치에서는 파일이 남아 있다가, 코드가 합쳐진 뒤 첫 주기에 처리된다.
"""
from __future__ import annotations

import base64
import json
import logging
import importlib.util
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Sequence

from services import notice_settings as cfg
from services.notice_crawler import fetcher
from services.notice_crawler.models import Board, CrawledPost

logger = logging.getLogger(__name__)

_IMAGE_TYPES = (
    ("image/png", lambda b: b.startswith(b"\x89PNG\r\n\x1a\n")),
    ("image/jpeg", lambda b: b.startswith(b"\xff\xd8\xff")),
    ("image/gif", lambda b: b.startswith((b"GIF87a", b"GIF89a"))),
    ("image/webp", lambda b: b.startswith(b"RIFF") and b[8:12] == b"WEBP"),
)
_EMPTY_IMAGE = {"contentType": "", "dataBase64": ""}


def image_item(data: bytes) -> dict:
    for mime, matches in _IMAGE_TYPES:
        if matches(data):
            return {"contentType": mime, "dataBase64": base64.b64encode(data).decode("ascii")}
    return dict(_EMPTY_IMAGE)                       # 캘린더가 받지 않는 형식 (svg, bmp 등)


def first_image(post: CrawledPost, fetch: Callable[[str], bytes] = fetcher.fetch_bytes) -> list[dict]:
    if not post.images:
        return []
    try:
        return [image_item(fetch(post.images[0]))]
    except fetcher.FetchError as e:
        logger.warning("그림을 받지 못함 (%s): %s", e, post.images[0])
        return [dict(_EMPTY_IMAGE)]


def to_message(board: Board, post: CrawledPost, fetch: Callable[[str], bytes] = fetcher.fetch_bytes) -> dict:
    return {
        "boardId": board.board_id,
        "noticeId": str(post.article_no),
        "title": post.title,
        "content": post.body_text or post.title,
        "sourceUrl": post.url,
        "images": first_image(post, fetch),
    }


def write_messages(board: Board, messages: Sequence[dict], now: datetime | None = None,
                   inbox: Path | None = None) -> Path | None:
    """메시지가 없으면 파일을 만들지 않는다. 쓰기 실패(OSError)는 그대로 올려 배치가 그 게시판을 실패로 기록하게 한다
    (커서가 움직이지 않으므로 다음 주기에 다시 넘긴다)."""
    if not messages:
        return None
    inbox = Path(inbox or cfg.CALENDAR_INBOX_DIR)
    inbox.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = inbox / f"notices_{stamp}_board{board.board_id}.jsonl"
    tmp = target.with_suffix(".part")
    with tmp.open("w", encoding="utf-8", newline="\n") as out:
        for message in messages:
            out.write(json.dumps(message, ensure_ascii=False) + "\n")
    os.replace(tmp, target)
    return target


def worker_available() -> bool:
    return importlib.util.find_spec("calendar_processing") is not None


def run_worker(path: Path) -> bool:
    """캘린더 Worker 로 파일 하나를 처리. 성공(종료 코드 0)이면 True. 설정(DB_PATH, CALENDAR_IMAGE_DIR,
    OPENAI_API_KEY)은 Worker 가 backend/.env 에서 읽는다."""
    backend = Path(__file__).resolve().parents[1]
    try:
        done = subprocess.run([sys.executable, "-m", "calendar_processing.worker", "--input", str(path)],
                              cwd=backend, timeout=cfg.CALENDAR_WORKER_TIMEOUT_SEC)
    except (OSError, subprocess.SubprocessError) as e:
        logger.warning("캘린더 Worker 실행 실패 (%s): %s", e, path.name)
        return False
    return done.returncode == 0


def deliver_pending(inbox: Path | None = None, worker: Callable[[Path], bool] | None = None,
                    available: Callable[[], bool] | None = None) -> dict:
    """우체통의 파일을 오래된 것부터 캘린더로 넘기고, 넘긴 파일은 지운다. 반환: {delivered, left}."""
    inbox = Path(inbox or cfg.CALENDAR_INBOX_DIR)
    worker, available = worker or run_worker, available or worker_available
    files = sorted(inbox.glob("*.jsonl")) if inbox.is_dir() else []
    if not files:
        return {"delivered": 0, "left": 0}
    if not available():
        logger.warning("캘린더 코드(calendar_processing)가 없어 파일 %d개를 남겨 둠: %s", len(files), inbox)
        return {"delivered": 0, "left": len(files)}
    delivered = 0
    for path in files:
        if worker(path):
            path.unlink(missing_ok=True)
            delivered += 1
        else:
            logger.warning("캘린더 처리 실패, 다음 주기에 다시: %s", path.name)
    return {"delivered": delivered, "left": len(files) - delivered}
