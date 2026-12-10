"""수집한 글을 DB 공지(notice)로 저장한다. db.notices 함수만 부른다 (배치 전용).

같은 게시판·같은 글 번호가 이미 있으면 새로 만들지 않는다 (확인 시각만 갱신).
다른 게시판에 같은 공지가 있으면(말머리+제목이 같고 게시일 차이 DUPLICATE_WINDOW_DAYS 이내, 제목·본문도 같음)
공지는 하나로 두고 이 게시판의 게시 위치와 노출 태그만 더한다.
"""
from __future__ import annotations

import logging
from datetime import date

from db import notices as repo
from services import notice_settings as cfg
from services.notice_crawler.models import Board, CrawledPost
from services.notice_crawler.normalizer import content_hash, dup_key, title_norm

logger = logging.getLogger(__name__)


def to_parsed_post(post: CrawledPost, today: date) -> dict:
    """db.notices 의 ParsedPost 형식. 게시일을 못 읽은 글은 수집일로 채운다."""
    if post.posted_at is None:
        logger.warning("게시일 없음, 수집일로 저장: %s", post.url)
    body = post.body_text or post.title             # 그림만 있는 글은 제목을 본문으로 (DB 담당 크롤러와 같게)
    return {
        "category": post.category or None,
        "title": post.title,
        "title_norm": title_norm(post.title),
        "dup_key": dup_key(post.category, post.title),
        "body": body,
        "posted_at": (post.posted_at or today).isoformat(),
        "url": post.url,
        "attachments": [dict(a) for a in post.attachments],
        "images": list(post.images),                    # notice 에 열이 생기면 저장된다 (지금은 무시됨)
        "content_hash": content_hash(post.title, body),
        "article_no": post.article_no,
    }


def save_post(board: Board, post: CrawledPost, today: date) -> dict:
    """{notice_id, status}. status: "new"(새 공지) / "linked"(다른 게시판의 같은 공지에 연결) / "known"(이미 저장됨)."""
    parsed = to_parsed_post(post, today)
    existing = repo.find_posting(board.board_id, parsed["article_no"])
    if existing is not None:
        repo.touch_posting(existing["posting_id"])
        return {"notice_id": existing["notice_id"], "status": "known"}
    for cand in repo.find_duplicate_candidates(parsed["dup_key"], parsed["posted_at"], cfg.DUPLICATE_WINDOW_DAYS):
        if content_hash(cand.get("title"), cand.get("body")) == parsed["content_hash"]:
            repo.add_notice_posting(cand["notice_id"], parsed, board.board_id, overwrite=False,
                                    new_tags=[board.tag])
            return {"notice_id": cand["notice_id"], "status": "linked"}
    notice_id = repo.create_notice(parsed, board.board_id, [board.tag])
    return {"notice_id": notice_id, "status": "new"}
