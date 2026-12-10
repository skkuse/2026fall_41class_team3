"""게시판 1개 수집: 마지막으로 읽은 글 번호보다 큰 글과, 아직 DB에 없는 고정 공지를 골라 상세까지 읽는다.

이미 본 글인지는 DB에 저장된 게시 위치(notice_posting)로 판단한다 (is_known). 고정 공지("공지"가 붙은 상단 글)는
번호가 커서보다 작아도 처음 보는 글이면 새 글이다. 결과(CollectResult)를 batch가 받아
저장(notice_store) → 알림(notice_alert) → 실행 기록과 커서 저장(db.notices.finish_crawl_run) 순으로 쓴다.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Callable, Protocol

from services import notice_settings as cfg
from services.notice_crawler import fetcher, parsers
from services.notice_crawler.models import Board, CrawledPost, PostRef
from services.notice_crawler.normalizer import make_post_key, storage_article_no, validate_post

logger = logging.getLogger(__name__)


class BoardSource(Protocol):
    """게시판에서 글을 읽어 오는 방법. 테스트에서는 가짜로 바꿔 끼운다."""

    def list_refs(self, page: int) -> list[PostRef]: ...
    def get_post(self, ref: PostRef) -> CrawledPost: ...


class WebBoardSource:
    """실제 게시판: fetcher로 요청하고 parsers로 파싱한다."""

    def __init__(self, board: Board):
        self.board = board

    def list_refs(self, page: int) -> list[PostRef]:
        url = parsers.list_page_url(self.board, page)
        return parsers.parse_list(fetcher.fetch_html(url), self.board, url)

    def get_post(self, ref: PostRef) -> CrawledPost:
        return parsers.parse_detail(fetcher.fetch_html(ref.url), self.board, ref)


@dataclass
class CollectResult:
    posts: list[CrawledPost] = field(default_factory=list)   # 저장·알림 대상 (article_no 는 DB에 넣을 값)
    last_article_no: int = 0                                 # 성공하면 저장할 커서
    fetched: int = 0                                         # 목록에서 본 글 수
    skipped: int = 0                                         # 파싱·검증 실패로 뺀 글 수
    baseline: bool = False                                   # 첫 수집 (알림 없이 저장만)


def _numbers(refs: list[PostRef]) -> list[int]:
    return [r.article_no for r in refs if not r.is_pinned and r.article_no is not None]


def select_new(refs: list[PostRef], last_article_no: int, is_known: Callable[[int], bool]) -> list[PostRef]:
    """새로 읽을 글. 번호 글은 커서보다 큰 것(번호 오름차순), 고정 공지와 번호 없는 글은 DB에 없는 것.
    같은 글이 고정 영역과 번호 목록에 함께 있으면 한 번만."""
    chosen: dict[int, PostRef] = {}
    for r in refs:
        if r.is_pinned or r.article_no is None:
            continue
        if r.article_no > last_article_no and r.article_no not in chosen and not is_known(r.article_no):
            chosen[r.article_no] = r
    numbered = [chosen[n] for n in sorted(chosen)]
    extra: dict[int, PostRef] = {}
    for r in refs:
        if not (r.is_pinned or r.article_no is None):
            continue
        no = storage_article_no(r)
        if no in chosen or no in extra or is_known(no):
            continue
        extra[no] = r
    return numbered + list(extra.values())


def collect_board(board: Board, today: date, is_known: Callable[[int], bool],
                  source: BoardSource | None = None) -> CollectResult:
    """목록 요청이 실패하면 FetchError가 그대로 올라가 batch가 그 게시판만 실패로 기록한다.

    첫 수집(last_article_no == 0)은 목록 1쪽의 글을 알림 없이 저장해 기준선으로 삼는다.
    """
    source = source or WebBoardSource(board)
    baseline = board.last_article_no == 0
    result = CollectResult(last_article_no=board.last_article_no, baseline=baseline)

    # 1) 목록: 커서 이하 번호가 나올 때까지 쪽을 넘긴다. 첫 수집은 1쪽만.
    refs: list[PostRef] = []
    for page in range(1, cfg.MAX_LIST_PAGES + 1):
        page_refs = source.list_refs(page)
        if page > 1 and page_refs and {r.url for r in page_refs} <= {r.url for r in refs}:
            break               # 쪽 넘김이 없는 사이트: 같은 목록이 다시 나옴
        refs.extend(page_refs)
        if baseline or not page_refs or not _numbers(page_refs):
            break
        if any(n <= board.last_article_no for n in _numbers(page_refs)):
            break
    result.fetched = len(refs)
    if baseline:
        result.last_article_no = max(_numbers(refs), default=0)

    # 2) 상세: 번호 글은 작은 번호부터. 일시 오류가 나면 멈추고 그 직전 글까지만 읽은 것으로 둔다.
    #    고정 공지·번호 없는 글은 저장되지 않으면 다음 주기에 다시 새 글로 잡히므로 실패해도 넘어간다.
    stopped = False
    for ref in select_new(refs, board.last_article_no, is_known):
        numbered = not ref.is_pinned and ref.article_no is not None
        try:
            post = source.get_post(ref)
        except fetcher.FetchError:
            logger.warning("상세 요청 실패, 다음 주기에 이어서: %s", ref.url)
            if numbered and not baseline:
                stopped = True
                break
            continue
        except parsers.ParseError:
            result.skipped += 1
            if numbered and not baseline:
                result.last_article_no = max(result.last_article_no, ref.article_no)
            continue
        if numbered and not baseline:
            result.last_article_no = max(result.last_article_no, ref.article_no)
        reason = validate_post(post, board, today)
        if reason:
            logger.info("제외 (%s): %s", reason, ref.url)
            result.skipped += 1
            continue
        result.posts.append(replace(post, article_no=storage_article_no(ref), post_key=make_post_key(ref)))
    if not stopped:
        # 이미 DB에 있던 새 번호 글(다른 수집기가 먼저 저장한 글)까지 커서를 올린다
        result.last_article_no = max([result.last_article_no] + _numbers(refs))
    return result
