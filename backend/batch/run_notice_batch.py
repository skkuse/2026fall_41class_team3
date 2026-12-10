"""공지 크롤링·키워드 알림 배치. Flask 웹 서버와 별도 프로세스로 실행한다 (NFR-MNT-01). DB만 공유한다.

실행 (backend/ 에서, 가상환경을 켠 상태):
    python -m batch.run_notice_batch          # CRAWL_INTERVAL_SEC 마다 반복
    python -m batch.run_notice_batch --once   # 한 주기만 (테스트·cron 용)
    python -m batch.run_notice_batch --once --boards 1 58   # 게시판 id 지정 (확인용, id는 db/seed/prototype_reference.json)

게시판 하나의 처리 순서:
    실행 기록 시작(crawl_run) → 수집 → 공지 저장(notice) → 구독 사용자 매칭 → 알림 기록·메일 발송
    → 실행 기록 끝 + 커서(last_article_no) 저장.
첫 수집(커서 0)은 목록 1쪽을 알림 없이 저장만 한다. 캘린더 파트는 저장된 공지를 DB에서 읽는다
(db.notices.list_notices_changed_since(..., field="content")).
"""
from __future__ import annotations

import logging
import sys
import time
from datetime import datetime, timezone

from dotenv import load_dotenv

load_dotenv()

from db import notices as notice_repo  # noqa: E402
from services import board_service, notice_alert, notice_store  # noqa: E402
from services import notice_settings as cfg  # noqa: E402
from services.notice_crawler import collector  # noqa: E402
from services.notice_crawler.models import Board  # noqa: E402

logger = logging.getLogger("notice_batch")


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def process_board(board: Board, users: list[dict], now: datetime) -> tuple[dict, int]:
    """(실행 기록 counts, 저장할 커서). 예외는 run_cycle 이 실패로 기록한다."""
    today = now.date()
    result = collector.collect_board(
        board, today, lambda no: notice_repo.find_posting(board.board_id, no) is not None)
    counts = {"fetched_count": result.fetched, "new_count": 0, "updated_count": 0,
              "skipped_count": result.skipped}
    saved = []
    for post in result.posts:
        stored = notice_store.save_post(board, post, today)
        if stored["status"] == "known":
            continue
        counts["new_count" if stored["status"] == "new" else "updated_count"] += 1
        saved.append((post, stored["notice_id"]))
    sent = {"sent": 0, "failed": 0, "duplicate": 0}
    if saved and not result.baseline:
        sent = notice_alert.send_matches(board, notice_alert.find_matches(board, saved, users))
    logger.info("%s: 저장 %d, 연결 %d, 제외 %d, 메일 %s%s", board.name, counts["new_count"],
                counts["updated_count"], counts["skipped_count"], sent, " (첫 수집, 알림 없음)" if result.baseline else "")
    return counts, result.last_article_no


def run_cycle(board_ids: set[int] | None = None) -> None:
    now = datetime.now(timezone.utc)
    cycle = iso(now)
    users = board_service.load_alert_users()         # 한 주기에 한 번만 읽는다
    logger.info("주기 시작: 알림 대상 사용자 %d명%s", len(users),
                f", 게시판 {sorted(board_ids)}" if board_ids else "")
    for row in notice_repo.list_active_boards():
        board = Board.from_row(row)
        if board_ids and board.board_id not in board_ids:
            continue
        run_id = notice_repo.start_crawl_run(board.board_id, cycle)
        try:
            counts, last_no = process_board(board, users, now)
        except Exception as e:                       # 한 게시판의 실패가 다른 게시판을 막지 않는다
            logger.exception("게시판 처리 실패: %s", board.name)
            notice_repo.finish_crawl_run(run_id, "FAILED", error_message=str(e)[:500])
            if board.consecutive_failures + 1 >= cfg.MAX_CONSECUTIVE_FAILURES:
                notice_repo.set_board_active(board.board_id, False)
                logger.error("연속 %d회 실패로 수집 중단: %s", board.consecutive_failures + 1, board.name)
            continue
        notice_repo.finish_crawl_run(run_id, "SUCCESS", counts, last_article_no=last_no)


def _board_ids(argv: list[str]) -> set[int] | None:
    if "--boards" not in argv:
        return None
    ids = set()
    for arg in argv[argv.index("--boards") + 1:]:
        if arg.startswith("--"):
            break
        ids.add(int(arg))
    return ids


def main() -> None:
    # force: 먼저 import 된 모듈이 로그 설정을 해 두었어도 진행 로그가 화면에 보이게
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s", force=True)
    board_ids = _board_ids(sys.argv)
    from db import get_engine, init_db         # 웹 서버(app.py)와 같은 방식으로 DB 를 준비한다
    init_db(get_engine())
    while True:
        started = time.monotonic()
        try:
            run_cycle(board_ids)
        except Exception:                       # 배치가 죽지 않게
            logger.exception("주기 실패")
        if "--once" in sys.argv:
            break
        time.sleep(max(0.0, cfg.CRAWL_INTERVAL_SEC - (time.monotonic() - started)))


if __name__ == "__main__":
    main()
