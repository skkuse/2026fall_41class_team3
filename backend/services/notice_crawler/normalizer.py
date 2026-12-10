"""문자열 정규화, 제목 해시, 글 번호·중복 판정 값, 수집 데이터 검증."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import date, timedelta
from urllib.parse import urlparse

from services.notice_crawler.models import Board, CrawledPost, PostRef

_LEADING_CATEGORY = re.compile(r"^\s*\[([^\]]{1,20})\]\s*")
_LEADING_BRACKETS = re.compile(r"^\s*(?:[\[\(【<][^\]\)】>]{1,20}[\]\)】>]\s*)+")
_WHITESPACE = re.compile(r"\s+")


def normalize_text(text: str | None) -> str:
    """비교용 정규화: NFKC → 소문자 → 공백 전부 제거. 키워드 매칭과 키워드 중복 판정이 같은 함수를 쓴다."""
    return _WHITESPACE.sub("", unicodedata.normalize("NFKC", text or "").lower())


def clean_text(text: str | None) -> str:
    """보여 줄 문자열: NFKC, 연속 공백·줄바꿈을 공백 하나로."""
    return " ".join(unicodedata.normalize("NFKC", text or "").split())


def split_category(raw_title: str) -> tuple[str, str]:
    """'[채용/모집] 제목' → ('채용/모집', '제목'). 말머리가 없으면 ('', 제목)."""
    title = clean_text(raw_title)
    match = _LEADING_CATEGORY.match(title)
    if not match:
        return "", title
    return match.group(1).strip(), title[match.end():].strip()


def title_hash(title: str) -> str:
    """제목으로 글을 알아보는 값. 앞에 붙은 [말머리]를 떼고 정규화한 제목의 sha1."""
    stripped = _LEADING_BRACKETS.sub("", unicodedata.normalize("NFKC", title or ""))
    return hashlib.sha1(normalize_text(stripped or title).encode("utf-8")).hexdigest()


def storage_article_no(ref: PostRef) -> int:
    """DB notice_posting.article_no (게시판 안에서 글 식별, 정수). 글 번호가 없는 글(영상학과의 번호 칸이 빈 글 등)은
    제목 해시로 만든 음수를 쓴다. 진짜 글 번호는 양수라 겹치지 않는다."""
    if ref.article_no is not None:
        return ref.article_no
    return -int(title_hash(ref.title)[:12], 16)


def make_post_key(ref: PostRef) -> str:
    """로그·화면용 글 식별값 "n:5012". 번호 없는 글은 음수 번호."""
    return f"n:{storage_article_no(ref)}"


# 아래 세 값은 DB 담당의 임시 크롤러(scripts/load_notices.py)와 같은 방식으로 만든다.
# 두 수집기가 같은 DB에 쓰더라도 같은 공지를 같은 공지로 알아보게 하려는 것.
def title_norm(title: str) -> str:
    """DB notice.title_norm. 앞의 [말머리]들 제거, 공백 하나로, 영문 소문자."""
    stripped = re.sub(r"^(\s*\[[^\]]*\])+", "", title or "")
    return re.sub(r"\s+", " ", stripped).strip().lower()


def _sha(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(p or "" for p in parts).encode()).hexdigest()


def dup_key(category: str, title: str) -> str:
    """DB notice.dup_key. 다른 게시판에 같은 공지가 올라왔는지 찾는 후보 키 (말머리 + 정규화 제목)."""
    return _sha(category or "", title_norm(title))[:32]


def content_hash(title: str, body: str) -> str:
    """DB notice.content_hash / notice_posting.content_hash. 제목 + 저장하는 본문."""
    return _sha(title, body)


def validate_post(post: CrawledPost, board: Board, today: date) -> str | None:
    """저장·알림해도 되는 글이면 None, 아니면 제외 사유 (NFR-REL-03).
    게시일을 못 읽은 글은 빼지 않는다 (저장할 때 수집일로 채움). 날짜 때문에 공지를 놓치지 않게."""
    if not post.title.strip():
        return "제목 없음"
    if not post.url:
        return "원문 링크 없음"
    if (urlparse(post.url).hostname or "") != board.allowed_host:
        return "원문 도메인 불일치"
    if post.posted_at is None:
        return None
    if post.posted_at > today + timedelta(days=1):
        return "게시일이 미래"
    if post.posted_at.year < 2000:
        return "게시일 오류"
    return None
