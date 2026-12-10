"""알림 배치가 주기 사이에 기억하는 것 (공지 내용은 저장하지 않는다).

- seen: 게시판별로 이미 넘긴 글의 번호. 고정 공지("공지" 글)와 번호 없는 글을 매번 새 글로 잡지 않으려고 쓴다.
  번호가 있는 일반 글은 DB board.last_article_no(커서)로 충분하다.
- sent: 사용자에게 메일을 보낸 공지의 표시값(말머리+제목+본문 해시)과 날짜. 같은 공지가 다른 게시판에 또 올라와도
  DUPLICATE_WINDOW_DAYS 동안은 다시 보내지 않는다.

파일 하나(notice_settings.STATE_PATH, 기본 data/notice_state.json)에 JSON 으로 둔다. data/ 는 .gitignore 대상.
파일이 없거나 깨졌으면 빈 상태로 시작한다 (최악의 경우 고정 공지 알림이 한 번 더 갈 수 있다).
"""
from __future__ import annotations

import json
import logging
import os
from datetime import date, timedelta
from pathlib import Path

from services import notice_settings as cfg

logger = logging.getLogger(__name__)


class NoticeState:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or cfg.STATE_PATH)
        self.seen: dict[str, list[int]] = {}
        self.sent: dict[str, str] = {}

    @classmethod
    def load(cls, path: Path | None = None) -> "NoticeState":
        state = cls(path)
        try:
            data = json.loads(state.path.read_text(encoding="utf-8"))
            state.seen = {str(k): [int(n) for n in v] for k, v in data.get("seen", {}).items()}
            state.sent = {str(k): str(v) for k, v in data.get("sent", {}).items()}
        except FileNotFoundError:
            pass
        except (ValueError, TypeError, AttributeError, OSError):
            logger.warning("알림 상태 파일을 읽지 못해 빈 상태로 시작: %s", state.path)
        return state

    # --- 이미 본 글 ---
    def is_seen(self, board_id: int, article_no: int) -> bool:
        return article_no in self.seen.get(str(board_id), ())

    def mark_seen(self, board_id: int, article_nos) -> None:
        items = self.seen.setdefault(str(board_id), [])
        for no in article_nos:
            if no in items:
                items.remove(no)
            items.append(no)
        del items[:-cfg.SEEN_KEEP_PER_BOARD]

    # --- 보낸 메일 ---
    @staticmethod
    def _sent_key(user_id: int, notice_key: str) -> str:
        return f"{user_id}:{notice_key}"

    def was_sent(self, user_id: int, notice_key: str) -> bool:
        return self._sent_key(user_id, notice_key) in self.sent

    def mark_sent(self, user_id: int, notice_key: str, today: date) -> None:
        self.sent[self._sent_key(user_id, notice_key)] = today.isoformat()

    def prune(self, today: date) -> None:
        oldest = (today - timedelta(days=cfg.DUPLICATE_WINDOW_DAYS)).isoformat()
        self.sent = {k: d for k, d in self.sent.items() if d >= oldest}

    def save(self) -> None:
        """다른 이름으로 다 쓴 뒤 바꿔 끼운다 (쓰다 멈춰도 파일이 깨지지 않게)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps({"seen": self.seen, "sent": self.sent}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)
