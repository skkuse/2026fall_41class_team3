"""키워드 매칭과 알림 메일 발송 (배치 전용). 공지와 알림 기록은 DB에 저장하지 않는다.

일시 오류는 그 자리에서 MAIL_ATTEMPTS 번까지 다시 보내고, 그래도 실패하면 로그만 남긴다.
여러 게시판에 같은 공지가 올라와도 사용자에게는 한 번만 간다: 보낸 공지의 표시값(말머리+제목+본문 해시)을
notice_state 에 DUPLICATE_WINDOW_DAYS 동안 기억한다.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Sequence

from datetime import date

from services import notice_mail
from services import notice_settings as cfg
from services.board_service import is_subscribed
from services.notice_crawler.models import Board, CrawledPost
from services.notice_crawler.normalizer import content_hash, dup_key, normalize_text
from services.notice_state import NoticeState

logger = logging.getLogger(__name__)


@dataclass
class Match:
    user_id: int
    email: str | None
    post: CrawledPost
    matched_keywords: list[str]


def notice_key(post: CrawledPost) -> str:
    """같은 공지를 알아보는 값. 말머리+정규화 제목과 본문이 같으면 다른 게시판의 글이어도 같은 공지."""
    return f"{dup_key(post.category, post.title)}:{content_hash(post.title, post.body_text or post.title)[:16]}"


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


def find_matches(board: Board, posts: Sequence[CrawledPost], users: Sequence[dict]) -> list[Match]:
    """이 게시판을 구독한 사용자 × 이번에 새로 읽은 글. 글 하나당 사용자에게 알림은 1건."""
    subscribers = [u for u in users if is_subscribed(board, u)]
    matches = []
    for post in posts:
        for user in subscribers:
            matched = match_keywords(post, user["keywords"])
            if matched:
                matches.append(Match(user["user_id"], user.get("email"), post, matched))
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


def send_matches(board: Board, matches: Sequence[Match], state: NoticeState, today: date) -> dict:
    """반환: {sent, failed, duplicate}. duplicate = 같은 공지를 이미 보낸 사용자 (다른 게시판에서 보냄)."""
    result = {"sent": 0, "failed": 0, "duplicate": 0}
    for match in matches:
        key = notice_key(match.post)
        if state.was_sent(match.user_id, key):
            result["duplicate"] += 1
            continue
        if not match.email:
            result["failed"] += 1
            continue
        subject, body = build_mail(board.name, match.post, match.matched_keywords)
        outcome = send_with_retry(match.email, subject, body)
        if outcome.ok:
            state.mark_sent(match.user_id, key, today)
            result["sent"] += 1
        else:
            result["failed"] += 1
            logger.warning("알림 발송 실패: user=%s board=%s url=%s error=%s",
                           match.user_id, board.board_id, match.post.url, outcome.error)
    return result
