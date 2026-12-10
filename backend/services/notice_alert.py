"""키워드 매칭과 알림 메일 발송 (배치 전용). db.notifications 로 알림 기록을 남긴다.

발송 전에 PENDING 으로 기록하고(같은 사용자·같은 공지는 한 번만, DB UNIQUE), 결과에 따라 SENT / FAILED / DEAD.
일시 오류는 그 자리에서 MAIL_ATTEMPTS 번까지 다시 보내고, 그래도 실패하면 FAILED 로 남긴다.
여러 게시판에 같은 공지가 올라와도 사용자에게는 한 번만 간다 (알림 기록이 공지 단위).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Sequence

from db import notifications as notif_repo
from services import notice_mail
from services import notice_settings as cfg
from services.board_service import is_subscribed
from services.notice_crawler.models import Board, CrawledPost
from services.notice_crawler.normalizer import normalize_text

logger = logging.getLogger(__name__)


@dataclass
class Match:
    user_id: int
    email: str | None
    post: CrawledPost
    notice_id: int
    matched_keywords: list[str]


def _keyword_text(keyword) -> str:
    return keyword["keyword"] if isinstance(keyword, dict) else keyword


def match_keywords(post: CrawledPost, keywords: Sequence) -> list[str]:
    """말머리·제목·본문에 들어 있는 키워드 (FR-ALM-03). 대소문자·공백은 무시. 같은 키워드는 한 번만.
    keywords 는 문자열 또는 db.users.list_keyword_subscribers 의 키워드 dict."""
    haystack = normalize_text(f"{post.category} {post.title} {post.body_text}")
    matched, seen = [], set()
    for keyword in keywords:
        text = _keyword_text(keyword)
        norm = normalize_text(text)
        if norm and norm in haystack and norm not in seen:
            seen.add(norm)
            matched.append(text)
    return matched


def find_matches(board: Board, saved: Sequence[tuple[CrawledPost, int]], users: Sequence[dict]) -> list[Match]:
    """이 게시판을 구독한 사용자 × 이번에 저장한 글 (글, notice_id). 글 하나당 사용자에게 알림은 1건."""
    subscribers = [u for u in users if is_subscribed(board, u)]
    matches = []
    for post, notice_id in saved:
        for user in subscribers:
            matched = match_keywords(post, user["keywords"])
            if matched:
                matches.append(Match(user["user_id"], user.get("email"), post, notice_id, matched))
    return matches


def build_mail(board_name: str, post: CrawledPost, matched_keywords: Sequence[str]) -> tuple[str, str]:
    """(메일 제목, 본문). 글 제목과 원문 링크를 반드시 넣는다 (FR-ALM-04)."""
    head = f"[{post.category}] " if post.category else ""
    subject = f"{cfg.MAIL_SUBJECT_PREFIX} {head}{post.title}"
    lines = [
        f"관심 키워드({', '.join(matched_keywords)})가 들어간 새 글이 올라왔습니다.",
        "",
        f"게시판: {board_name}",
        f"제목: {head}{post.title}",
        f"게시일: {post.posted_at.isoformat() if post.posted_at else '-'}",
        f"원문: {post.url}",
        "",
        "키워드는 채팅이나 키워드 관리 창에서 바꿀 수 있습니다.",
    ]
    return subject, "\n".join(lines)


def send_with_retry(to: str, subject: str, body: str) -> notice_mail.SendResult:
    """일시 오류면 MAIL_ATTEMPTS 번까지 바로 다시 보낸다. 영구 오류는 바로 포기."""
    outcome = notice_mail.send_mail(to, subject, body)
    for _ in range(cfg.MAIL_ATTEMPTS - 1):
        if outcome.ok or outcome.permanent:
            break
        outcome = notice_mail.send_mail(to, subject, body)
    return outcome


def send_matches(board: Board, matches: Sequence[Match]) -> dict:
    """반환: {sent, failed, duplicate}. duplicate = 이미 알림 기록이 있는 사용자·공지 (다른 게시판에서 보냄)."""
    result = {"sent": 0, "failed": 0, "duplicate": 0}
    for match in matches:
        notif_id = notif_repo.create_pending_notification(match.user_id, "NOTICE", match.notice_id,
                                                          match.matched_keywords)
        if notif_id is None:
            result["duplicate"] += 1
            continue
        if not match.email:
            notif_repo.mark_notification_failed(notif_id, "수신자 이메일 없음", permanent=True)
            result["failed"] += 1
            continue
        subject, body = build_mail(board.name, match.post, match.matched_keywords)
        outcome = send_with_retry(match.email, subject, body)
        if outcome.ok:
            notif_repo.mark_notification_sent(notif_id)
            result["sent"] += 1
        else:
            notif_repo.mark_notification_failed(notif_id, outcome.error or "발송 실패", permanent=outcome.permanent)
            result["failed"] += 1
            logger.warning("알림 발송 실패: user=%s board=%s notice=%s error=%s",
                           match.user_id, board.board_id, match.notice_id, outcome.error)
    return result
