"""공지 크롤링·키워드 알림 배치. Flask 웹 서버와 별도 프로세스로 실행한다 (NFR-MNT-01). DB만 공유한다.

실행 (backend/ 에서, 가상환경을 켠 상태):
    python -m batch.run_notice_batch          # CRAWL_INTERVAL_SEC 마다 반복
    python -m batch.run_notice_batch --once   # 한 주기만 (테스트·cron 용)
    python -m batch.run_notice_batch --once --boards 1 58   # 게시판 id 지정 (확인용, id는 db/seed/prototype_reference.json)

공지는 DB에 저장하지 않는다. 캘린더 파트로 넘기고 버린다. DB에는 게시판별 커서와 실행 기록만 쓴다.

게시판 하나의 처리 순서:
    실행 기록 시작(crawl_run) → 수집 → 캘린더 파트로 넘기기(JSONL 파일, services/calendar_handoff.py)
    → 구독 사용자 매칭 → 메일 발송 → 이미 본 글·보낸 메일 표시 저장(services/notice_state.py)
    → 실행 기록 끝 + 커서(last_article_no) 저장.
첫 수집(커서 0)은 목록 1쪽을 캘린더로 넘기기만 하고 알림 메일은 보내지 않는다.
모든 게시판을 돈 뒤 넘긴 파일을 캘린더 Worker 로 처리하고 지운다 (calendar_handoff.deliver_pending).
"""
from __future__ import annotations

import logging
import sys
import time
from datetime import datetime, timezone

from dotenv import load_dotenv

load_dotenv()

from db import notices as notice_repo  # noqa: E402
from services import board_service, calendar_handoff, notice_alert  # noqa: E402
from services import notice_settings as cfg  # noqa: E402
from services.notice_crawler import collector  # noqa: E402
from services.notice_crawler.models import Board  # noqa: E402
from services.notice_state import NoticeState  # noqa: E402

logger = logging.getLogger("notice_batch")


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def process_board(board: Board, users: list[dict], now: datetime, state: NoticeState) -> tuple[dict, int]:
    """(실행 기록 counts, 저장할 커서). 예외는 run_cycle 이 실패로 기록한다 (커서가 그대로라 다음 주기에 다시 읽는다)."""
    today = now.date()
    result = collector.collect_board(board, today, lambda no: state.is_seen(board.board_id, no))
    counts = {"fetched_count": result.fetched, "new_count": len(result.posts), "updated_count": 0,
              "skipped_count": result.skipped}
    messages = [calendar_handoff.to_message(board, post) for post in result.posts]
    calendar_handoff.write_messages(board, messages, now)
    sent = {"sent": 0, "failed": 0, "duplicate": 0}
    if result.posts and not result.baseline:
        sent = notice_alert.send_matches(board, notice_alert.find_matches(board, result.posts, users), state, today)
    state.mark_seen(board.board_id, [post.article_no for post in result.posts])
    state.save()
    logger.info("%s: 새 글 %d (캘린더로 넘김), 제외 %d, 메일 %s%s", board.name, counts["new_count"],
                counts["skipped_count"], sent, " (첫 수집, 알림 없음)" if result.baseline else "")
    return counts, result.last_article_no


def run_cycle(board_ids: set[int] | None = None) -> None:
    now = datetime.now(timezone.utc)
    cycle = iso(now)
    users = board_service.load_alert_users()         # 한 주기에 한 번만 읽는다
    state = NoticeState.load()
    state.prune(now.date())
    logger.info("주기 시작: 알림 대상 사용자 %d명%s", len(users),
                f", 게시판 {sorted(board_ids)}" if board_ids else "")
    for row in notice_repo.list_active_boards():
        board = Board.from_row(row)
        if board_ids and board.board_id not in board_ids:
            continue
        run_id = notice_repo.start_crawl_run(board.board_id, cycle)
        try:
            counts, last_no = process_board(board, users, now, state)
        except Exception as e:                       # 한 게시판의 실패가 다른 게시판을 막지 않는다
            logger.exception("게시판 처리 실패: %s", board.name)
            notice_repo.finish_crawl_run(run_id, "FAILED", error_message=str(e)[:500])
            if board.consecutive_failures + 1 >= cfg.MAX_CONSECUTIVE_FAILURES:
                notice_repo.set_board_active(board.board_id, False)
                logger.error("연속 %d회 실패로 수집 중단: %s", board.consecutive_failures + 1, board.name)
            continue
        notice_repo.finish_crawl_run(run_id, "SUCCESS", counts, last_article_no=last_no)
    delivered = calendar_handoff.deliver_pending()
    if delivered["delivered"] or delivered["left"]:
        logger.info("캘린더로 넘김: 처리 후 지운 파일 %d, 남은 파일 %d", delivered["delivered"], delivered["left"])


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
