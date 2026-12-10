"""게시판 HTML 파싱. 게시판 유형(board.parser_type)마다 파서를 하나씩 등록한다.

등록된 유형: skku_cms (학교 CMS, .do 주소 대부분), gnuboard, nano_board, cal_board, skkumed_asp,
wordpress, webflow, skku_integration. skku_cms 를 뺀 나머지는 파일 아래쪽의 "사이트 프로필" 하나로 처리한다.
실제 페이지에서 잘 읽히는지는 python -m services.notice_crawler.check_board "<게시판 이름>" 으로 확인한다.

skku_cms: www.skku.edu 공지사항과 같은 CMS를 쓰는 게시판.
  - 목록 한 줄: "[말머리] 제목", 고정 글이면 "공지" 아니면 "No.4499", 작성자, YYYY-MM-DD, 조회수
  - 글 링크: ?mode=view&articleNo=<글 ID>
  - 목록 쪽 이동: ?mode=list&articleLimit=<쪽당 글 수>&article.offset=<건너뛸 글 수>

[확인 필요] 위 형식은 검색 결과로 본 목록 텍스트와 이 CMS의 일반적인 주소 형식에 맞춘 것이다.
실제 페이지의 HTML로는 아직 검증하지 않았다. 특히 본문 영역의 class 이름(BODY_CLASSES)은
브라우저의 '페이지 소스 보기'로 확인해 고쳐야 한다. 본문을 찾지 못하면 본문 없이 제목·말머리로만 매칭한다
(페이지 전체 텍스트를 쓰면 메뉴의 '장학제도' 같은 글자 때문에 모든 글이 매칭되므로 쓰지 않는다).
"""
from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass
from datetime import date
from html.parser import HTMLParser
from typing import Callable
from urllib.parse import parse_qs, urlencode, urljoin, urlparse, urlunparse

from services import notice_settings as cfg
from services.notice_crawler.models import Board, CrawledPost, PostRef
from services.notice_crawler.normalizer import clean_text, make_post_key, split_category

logger = logging.getLogger(__name__)


class ParseError(Exception):
    """HTML 구조가 예상과 다르다. 그 글만 건너뛴다."""


# --- 등록 ---------------------------------------------------------------------
ListUrlBuilder = Callable[[Board, int], str]
ListParser = Callable[[str, Board, str], list[PostRef]]
DetailParser = Callable[[str, Board, PostRef], CrawledPost]
_PARSERS: dict[str, tuple[ListUrlBuilder, ListParser, DetailParser]] = {}


def register(parser_type: str, list_url: ListUrlBuilder, list_parser: ListParser,
             detail_parser: DetailParser) -> None:
    _PARSERS[parser_type] = (list_url, list_parser, detail_parser)


def _get(board: Board):
    if board.parser_type not in _PARSERS:
        raise ParseError(f"등록되지 않은 parser_type: {board.parser_type}")
    return _PARSERS[board.parser_type]


def list_page_url(board: Board, page: int) -> str:
    """page(1부터)번째 목록 페이지 주소."""
    return _get(board)[0](board, page)


def parse_list(page_html: str, board: Board, page_url: str) -> list[PostRef]:
    """목록 HTML → 글 목록 (고정 공지 포함, 화면 순서)."""
    return _get(board)[1](page_html, board, page_url)


def parse_detail(page_html: str, board: Board, ref: PostRef) -> CrawledPost:
    """상세 HTML → CrawledPost."""
    return _get(board)[2](page_html, board, ref)


# --- 공통 도구 ------------------------------------------------------------------
_TAG = re.compile(r"<[^>]+>")
_DATE = re.compile(r"(?<!\d)(\d{4})\s*[-./]\s*(\d{1,2})\s*[-./]\s*(\d{1,2})(?!\d)")
_SHORT_DATE = re.compile(r"(?<![\d.\-/])(\d{2})-(\d{2})-(\d{2})(?![\d\-])")     # 그누보드 목록의 26-11-27
_MONTH_DAY = re.compile(r"(?<![\d.\-/:])(\d{2})-(\d{2})(?![\d\-:])")                 # 그누보드 목록의 11-20 (올해)


def strip_tags(fragment: str) -> str:
    return clean_text(html.unescape(_TAG.sub(" ", fragment)))


def find_date(text: str, allow_short: bool = False) -> date | None:
    """YYYY-MM-DD, YYYY.MM.DD, "2026. 4. 22." 형식. allow_short 이면 YY-MM-DD 도."""
    patterns = [(_DATE, 0)] + ([(_SHORT_DATE, 2000)] if allow_short else [])
    for pattern, base in patterns:
        for match in pattern.finditer(text):
            try:
                return date(base + int(match.group(1)), int(match.group(2)), int(match.group(3)))
            except ValueError:
                continue
    if allow_short:
        today = _kst_today()
        for match in _MONTH_DAY.finditer(text):
            try:
                found = date(today.year, int(match.group(1)), int(match.group(2)))
            except ValueError:
                continue
            return found if found <= today else found.replace(year=today.year - 1)
    return None


class _ClassTextExtractor(HTMLParser):
    """class에 주어진 이름 중 하나가 들어 있는 첫 요소의 텍스트를 모은다. script, style 안은 버린다."""

    _VOID = {"br", "img", "hr", "input", "meta", "link", "area", "base", "col", "embed", "source", "wbr"}

    def __init__(self, class_names: tuple[str, ...]):
        super().__init__(convert_charrefs=True)
        self.class_names = class_names
        self.depth = 0            # 찾은 요소 안에서의 깊이. 0이면 아직 못 찾았거나 이미 끝남
        self.done = False
        self.skip = 0
        self.parts: list[str] = []
        self.images: list[str] = []   # 본문 안 <img> 의 src (포스터만 올린 공지가 많다)

    def handle_starttag(self, tag, attrs):
        if self.done:
            return
        if self.depth:
            if tag == "img":
                src = dict(attrs).get("src") or dict(attrs).get("data-path") or ""
                if src and not src.startswith("data:"):
                    self.images.append(src)
            if tag in ("script", "style"):
                self.skip += 1
            if tag not in self._VOID:
                self.depth += 1
            if tag in ("br", "p", "div", "li", "tr"):
                self.parts.append("\n")
            return
        classes = (dict(attrs).get("class") or "").split()
        if any(name in classes for name in self.class_names) and tag not in self._VOID:
            self.depth = 1

    def handle_endtag(self, tag):
        if not self.depth or self.done:
            return
        if tag in ("script", "style") and self.skip:
            self.skip -= 1
        self.depth -= 1
        if self.depth == 0:
            self.done = True

    def handle_data(self, data):
        if self.depth and not self.skip and not self.done:
            self.parts.append(data)


def body_images(page_html: str, base_url: str, ids: tuple[str, ...] = (),
                classes: tuple[str, ...] = ()) -> list[str]:
    """본문 영역 안의 그림 주소 (절대 주소, 순서 유지, 중복 제거). 본문 영역을 못 찾으면 []."""
    found: list[str] = []
    for parser in ([_IdTextExtractor(ids)] if ids else []) + ([_ClassTextExtractor(classes)] if classes else []):
        parser.feed(page_html)
        if parser.depth or parser.done:
            found = parser.images
            break
    urls: list[str] = []
    for src in found:
        url = urljoin(base_url, html.unescape(src))
        if url not in urls:
            urls.append(url)
    return urls


def extract_by_class(page_html: str, class_names: tuple[str, ...]) -> str | None:
    """찾으면 줄바꿈을 살린 텍스트, 못 찾으면 None."""
    parser = _ClassTextExtractor(class_names)
    parser.feed(page_html)
    if not parser.depth and not parser.done:
        return None
    lines = [clean_text(line) for line in "".join(parser.parts).split("\n")]
    return "\n".join(line for line in lines if line)


# --- skku_cms -----------------------------------------------------------------
_VIEW_LINK = re.compile(
    r"<a\b[^>]*?href\s*=\s*[\"']([^\"']*?mode=view[^\"']*?articleNo=(\d+)[^\"']*)[\"'][^>]*>(.*?)</a>",
    re.IGNORECASE | re.DOTALL)
_DOWNLOAD_LINK = re.compile(
    r"<a\b[^>]*?href\s*=\s*[\"']([^\"']*?mode=download[^\"']*)[\"'][^>]*>(.*?)</a>",
    re.IGNORECASE | re.DOTALL)
_NUMBERED = re.compile(r"No\.\s*\d+")
_PINNED = re.compile(r"(?:^|\s)공지(?:\s|$)")
BODY_CLASSES = ("board-view-content-wrap", "board-view-content", "fr-view", "board-view-con",
                "board-write-box")   # 학과 사이트는 fr-view/board-view-content-wrap, 학교 메인은 board-write-box (12/04 확인)


def skku_list_url(board: Board, page: int) -> str:
    parts = urlparse(board.list_url)
    query = {k: v[-1] for k, v in parse_qs(parts.query, keep_blank_values=True).items()}
    query.update({"mode": "list", "articleLimit": str(cfg.LIST_PAGE_SIZE),
                  "article.offset": str((page - 1) * cfg.LIST_PAGE_SIZE)})
    return urlunparse(parts._replace(query=urlencode(query)))


def skku_parse_list(page_html: str, board: Board, page_url: str) -> list[PostRef]:
    """글 링크마다 그 링크부터 다음 글 링크 앞까지의 텍스트에서 고정 여부와 게시일을 읽는다."""
    matches = list(_VIEW_LINK.finditer(page_html))
    refs: dict[tuple[int, bool], PostRef] = {}
    for index, match in enumerate(matches):
        href, article_no, inner = match.group(1), int(match.group(2)), match.group(3)
        raw_title = re.sub(r"\s*NEW\s*$", "", strip_tags(inner))
        if not raw_title:
            continue                                   # 썸네일 같은 빈 링크
        end = matches[index + 1].start() if index + 1 < len(matches) else len(page_html)
        row_text = strip_tags(page_html[match.end():end])
        is_pinned = bool(_PINNED.search(row_text)) and not _NUMBERED.search(row_text)
        category, title = split_category(raw_title)
        key = (article_no, is_pinned)
        if key in refs:
            continue
        refs[key] = PostRef(article_no=article_no, url=urljoin(page_url, html.unescape(href)),
                            title=title, category=category, posted_at=find_date(row_text),
                            is_pinned=is_pinned)
    return list(refs.values())


def skku_parse_detail(page_html: str, board: Board, ref: PostRef) -> CrawledPost:
    body = extract_by_class(page_html, BODY_CLASSES)
    if body is None:
        logger.warning("본문 영역을 찾지 못함 (제목으로만 매칭): %s", ref.url)
        body = ""
    attachments = []
    for match in _DOWNLOAD_LINK.finditer(page_html):
        name = strip_tags(match.group(2))
        if name:
            attachments.append({"name": name, "url": urljoin(ref.url, html.unescape(match.group(1)))})
    return CrawledPost(board_id=board.board_id, article_no=ref.article_no, is_pinned=ref.is_pinned,
                       post_key=make_post_key(ref), category=ref.category, title=ref.title,
                       body_text=body, posted_at=ref.posted_at or detail_date(page_html, ref),
                       url=ref.url, attachments=attachments,
                       images=body_images(page_html, ref.url, classes=BODY_CLASSES))


def detail_date(page_html: str, ref: PostRef, allow_short: bool = False) -> date | None:
    """목록에 날짜가 없을 때 상세 페이지에서 제목 뒤의 첫 날짜 (작성일 표시). 화학과처럼 목록에 날짜가 없는 게시판."""
    text = strip_tags(page_html)
    at = text.find(ref.title[:20]) if ref.title else -1
    return find_date(text[at:] if at >= 0 else text, allow_short)


register("skku_cms", skku_list_url, skku_parse_list, skku_parse_detail)


# --- 사이트 프로필: skku_cms 가 아닌 게시판 -------------------------------------------
# 게시판 프로그램마다 다른 것(글 링크 모양, 쪽 넘김, 본문 위치)만 SiteProfile 에 적고 읽는 코드는 같이 쓴다.
#
# 글 번호가 주소(id_param)나 목록 줄(row_number_pattern)에 있으면 "마지막 글 번호" 커서로 새 글을 찾는다.
# 번호를 찾지 못한 글(wordpress 사이트, 번호 칸이 빈 줄)은 제목 해시로 만든 음수를 글 번호로 저장한다
# (normalizer.storage_article_no, DB notice_posting.article_no).
#
# [확인 필요] 표시가 있는 값은 검색 결과에 보인 주소 모양으로 정한 것이고 실제 HTML 로는 보지 못했다.
# 본문 영역(body_ids, body_classes)을 못 찾으면 본문 없이 제목으로만 키워드를 매칭한다.

@dataclass(frozen=True)
class SiteProfile:
    link_must_contain: tuple[str, ...]          # 글 링크 href 에 모두 들어 있어야 하는 글자
    id_param: str | None = None                 # 글 번호가 들어 있는 주소 파라미터. None 이면 제목 해시 방식
    same_params: tuple[str, ...] = ()           # 목록 주소와 값이 같아야 하는 파라미터 (다른 게시판 글 제외)
    path_pattern: str | None = None             # 번호 없는 사이트: 글 주소 경로 정규식
    page_param: str | None = "page"             # 쪽 번호 파라미터. None 이면 1쪽만
    page_extra: tuple[tuple[str, str], ...] = ()
    page_offset_size: int | None = None         # 쪽 번호 대신 건너뛸 글 수를 넣는 사이트 (article.offset=30)
    row_number_pattern: str | None = None       # 주소에는 번호가 없고 목록 줄에만 글 번호가 보이는 사이트
    page_path: str | None = None                # 경로로 쪽을 넘기는 사이트 ("/page/{n}/")
    body_ids: tuple[str, ...] = ()
    body_classes: tuple[str, ...] = ()
    pinned_pattern: str = r"bo_notice|notice_icon|class=\"[^\"]*\bnotice\b|alt=\"공지\"|>\s*공지\s*<"
    region_start: tuple[str, ...] = ()          # 목록을 이 표시 뒤에서만 찾는다 (사이드바의 '최신 글' 제외)
    region_end: tuple[str, ...] = ()
    date_in_path: bool = False                  # /2026/03/04/글/ 처럼 경로에 날짜가 있음
    short_dates: bool = False                   # 목록 날짜가 YY-MM-DD 나 MM-DD
    title_pattern: str | None = None            # 링크가 줄 전체를 감쌀 때 그 안에서 제목만 고르는 정규식


_TITLE_IN_BLOCK = r"<h\d[^>]*>(.*?)</h\d>"

PROFILES: dict[str, SiteProfile] = {
    # 단과대학 통합게시판 (학교 CMS 의 다른 화면): 글 주소 ?mode=view&viewBoardId=..&itemId=<해시> 에는 번호가 없고
    # 목록 줄의 "No.998" 을 글 번호로 쓴다 (12/04 HTML 확인). 이 번호가 화면 순번이라면 예전 글이 지워질 때
    # 번호가 당겨져 새 글 하나를 놓칠 수 있다 (12/04 번호 방식으로 결정).
    "skku_integration": SiteProfile(
        link_must_contain=("mode=view", "itemId="), path_pattern=r".", row_number_pattern=r"No\.\s*(\d+)",
        page_param="article.offset", page_offset_size=30,
        page_extra=(("mode", "list"), ("articleLimit", "30")), body_classes=BODY_CLASSES),
    # bio.skku.edu, pharm.skku.edu, biopharm.skku.edu: 그누보드. 글 board.php?bo_table=X&wr_id=N, 쪽 &page=N
    "gnuboard": SiteProfile(
        link_must_contain=("board.php",), id_param="wr_id", same_params=("bo_table",),
        body_ids=("bo_v_con",), body_classes=("bo_v_con",), short_dates=True, title_pattern=_TITLE_IN_BLOCK),
    # nano.skku.edu: 글 board.php?tbl=bbs42&mode=VIEW&num=281 (검색 결과로 확인), 쪽 &page=N
    "nano_board": SiteProfile(
        link_must_contain=("board.php", "mode=VIEW"), id_param="num", same_params=("tbl",),
        body_ids=("DivContents",)),                                     # 12/04 HTML 확인
    # cal.skku.edu: 글 index.php?bo_idx=17&hCode=BOARD&idx=1009&page=view (확인), 쪽 &page=list&pg=N (확인)
    "cal_board": SiteProfile(
        link_must_contain=("page=view",), id_param="idx", same_params=("bo_idx",),
        page_param="pg", page_extra=(("page", "list"),),
        body_classes=("board_content",)),                              # 12/04 HTML 확인
    # www.skkumed.ac.kr: 글 community_notice_w.asp?bcode=nt&number=4658 (확인), 쪽 &pg=N (확인)
    "skkumed_asp": SiteProfile(
        link_must_contain=("community_notice_w.asp",), id_param="number", page_param="pg",
        body_classes=("board-view-content-wrap", "fr-view")),          # 12/04 HTML 확인 (학교 CMS 와 같은 화면)
    # cheme.skku.edu: 워드프레스. 글 주소 /2025/03/04/<제목>/ 에 번호가 없다 (확인). 쪽 /page/N/
    "wordpress": SiteProfile(
        link_must_contain=(), path_pattern=r"^/\d{4}/\d{2}/\d{2}/[^/]+/?$", page_param=None,
        page_path="/page/{n}/", body_classes=("entry-content", "post-content"),
        region_start=("<main", 'id="primary"', 'id="content"'),
        region_end=("<aside", 'id="secondary"', "</main>"), date_in_path=True),
    # ott.skku.edu (영상학과): 글 주소 /yeongsanghaggwa-notice/<영문 제목> 에 번호가 없고, 줄 첫 칸의 "51" 을
    # 글 번호로 쓴다 (12/04 확인). 직원이 손으로 넣는 값이라 번호가 빈 줄은 제목으로 기억한다. 목록은 1쪽만.
    "webflow": SiteProfile(
        link_must_contain=(), path_pattern=r"^/[a-z0-9-]*notice[a-z0-9-]*/[^/?#]+/?$", page_param=None,
        row_number_pattern=r"class=\"text-block-8\"[^>]*>\s*(\d+)\s*<",
        body_classes=("w-richtext", "rich-text", "post-body"),        # 본문 [확인 필요]
        title_pattern=r"class=\"[^\"]*text-block-8-copy[^\"]*\"[^>]*>(.*?)</div>"),  # 링크가 줄 전체 (12/04 확인)
}

_ANY_LINK = re.compile(r"<a\b[^>]*?href\s*=\s*[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", re.IGNORECASE | re.DOTALL)
_ROW_START = re.compile(r"<(?:tr|li|article)\b|role=\"listitem\"", re.IGNORECASE)
_ROW_END = re.compile(r"</(?:tr|li|article)>", re.IGNORECASE)
_TIME_ONLY = re.compile(r"(?<![\d:])\d{1,2}:\d{2}(?![\d:])")
_PATH_DATE = re.compile(r"^/(\d{4})/(\d{2})/(\d{2})/")


def _query(url: str) -> dict[str, str]:
    return {k: v[-1] for k, v in parse_qs(urlparse(url).query, keep_blank_values=True).items()}


def _kst_today() -> date:
    from datetime import datetime, timedelta, timezone
    # 한국은 서머타임이 없어 고정 +9 시간이면 된다 (zoneinfo 는 Windows 에서 tzdata 패키지가 필요)
    return datetime.now(timezone(timedelta(hours=9))).date()


def profile_list_url(board: Board, page: int) -> str:
    prof = PROFILES[board.parser_type]
    parts = urlparse(board.list_url)
    if prof.page_path:
        if page == 1:
            return board.list_url
        path = parts.path.rstrip("/") + prof.page_path.format(n=page)
        return urlunparse(parts._replace(path=path))
    query = _query(board.list_url)
    query.update(dict(prof.page_extra))
    if prof.page_param:
        query[prof.page_param] = str((page - 1) * prof.page_offset_size if prof.page_offset_size else page)
    elif not prof.page_extra:
        return board.list_url
    return urlunparse(parts._replace(query=urlencode(query)))


def _list_region(page_html: str, prof: SiteProfile) -> str:
    start = min((i for i in (page_html.find(m) for m in prof.region_start) if i >= 0), default=0)
    ends = [i for i in (page_html.find(m, start + 1) for m in prof.region_end) if i > start]
    return page_html[start:min(ends)] if ends else page_html[start:]


def _match_post_link(href: str, page_url: str, board: Board, prof: SiteProfile) -> tuple[str, int | None] | None:
    """글 링크면 (절대 주소, 글 번호 또는 None), 아니면 None."""
    url = urljoin(page_url, html.unescape(href))
    parts = urlparse(url)
    if (parts.hostname or "") != board.allowed_host:
        return None
    if any(word not in url for word in prof.link_must_contain):
        return None
    if prof.id_param:
        query = _query(url)
        value = query.get(prof.id_param, "")
        if not value.isdigit():
            return None
        list_query = _query(board.list_url)
        if any(query.get(p) != list_query.get(p) for p in prof.same_params if p in list_query):
            return None
        return url, int(value)
    if prof.path_pattern and re.search(prof.path_pattern, parts.path):
        url = urlunparse(parts._replace(fragment=""))
        if url.rstrip("/") == board.list_url.rstrip("/"):
            return None                                # 목록 자기 자신 (메뉴의 '공지사항' 링크)
        return url, None
    return None


def profile_parse_list(page_html: str, board: Board, page_url: str) -> list[PostRef]:
    """글 링크마다 그 글의 줄(앞쪽 줄 시작부터 다음 글 링크 앞까지)에서 고정 여부와 게시일을 읽는다."""
    prof = PROFILES[board.parser_type]
    region = _list_region(page_html, prof)
    found = []
    for m in _ANY_LINK.finditer(region):
        hit = _match_post_link(m.group(1), page_url, board, prof)
        if hit:
            found.append((m, *hit))
    today = _kst_today()
    refs: dict[tuple, PostRef] = {}
    prev_end = 0
    for index, (m, url, number) in enumerate(found):
        inner = m.group(2)
        title_html = inner
        if prof.title_pattern:
            tm = re.search(prof.title_pattern, inner, re.IGNORECASE | re.DOTALL)
            if tm:
                title_html = tm.group(1)
        title_html = re.sub(r"<span[^>]*class=\"[^\"]*\bcategory\b[^\"]*\"[^>]*>.*?</span>", " ", title_html,
                            flags=re.IGNORECASE | re.DOTALL)      # 그누보드 목록의 순번·'공지' 칸
        title_text = re.sub(r"\s*(NEW|new|N)\s*$", "", strip_tags(title_html))
        next_start = found[index + 1][0].start() if index + 1 < len(found) else len(region)
        row_starts = [r.start() for r in _ROW_START.finditer(region, prev_end, m.start())]
        row_start = row_starts[-1] if row_starts else max(prev_end, m.start() - 300)
        end_match = _ROW_END.search(region, m.end(), next_start)
        row_end = end_match.end() if end_match else next_start
        prev_end = m.end()
        if not title_text:
            continue                                   # 썸네일 같은 빈 링크. 같은 글의 제목 링크가 따로 있다
        before, after = region[row_start:m.start()], region[m.end():row_end]
        rest = inner.replace(title_html, " ") if title_html is not inner else ""
        window = strip_tags(rest + " " + region[m.end():next_start])       # 날짜는 다음 글 링크 앞까지
        row_text = strip_tags(before + " " + rest + " " + after)
        if number is None and prof.row_number_pattern:
            nm = re.search(prof.row_number_pattern, before + inner + after)
            number = int(nm.group(1)) if nm else None
        if prof.id_param:
            is_pinned = bool(re.search(prof.pinned_pattern, before + inner + after, re.IGNORECASE))
        else:
            is_pinned = number is None                 # 번호를 못 찾은 글은 제목 해시로 기억
        posted_at = None
        if prof.date_in_path:
            pm = _PATH_DATE.match(urlparse(url).path)
            if pm:
                posted_at = date(int(pm.group(1)), int(pm.group(2)), int(pm.group(3)))
        if posted_at is None:
            posted_at = find_date(window, prof.short_dates) or find_date(row_text, prof.short_dates)
        if posted_at is None and _TIME_ONLY.search(window):
            posted_at = today                          # 오늘 올라온 글은 시각만 보이는 게시판이 많다
        category, title = split_category(title_text)
        key = (number, is_pinned) if number is not None else (url,)
        if key in refs:
            continue
        refs[key] = PostRef(article_no=number, url=url, title=title, category=category,
                            posted_at=posted_at, is_pinned=is_pinned)
    return list(refs.values())


class _IdTextExtractor(_ClassTextExtractor):
    """id 가 주어진 이름 중 하나인 첫 요소의 텍스트."""

    def handle_starttag(self, tag, attrs):
        if self.done or self.depth:
            return super().handle_starttag(tag, attrs)
        if dict(attrs).get("id") in self.class_names and tag not in self._VOID:
            self.depth = 1


def extract_body(page_html: str, ids: tuple[str, ...], classes: tuple[str, ...]) -> str | None:
    if ids:
        parser = _IdTextExtractor(ids)
        parser.feed(page_html)
        if parser.depth or parser.done:
            lines = [clean_text(line) for line in "".join(parser.parts).split("\n")]
            return "\n".join(line for line in lines if line)
    return extract_by_class(page_html, classes) if classes else None


_ATTACH = re.compile(r"<a\b[^>]*?href\s*=\s*[\"']([^\"']*(?:download|file_down|filedown|wp-content/uploads)"
                     r"[^\"']*)[\"'][^>]*>(.*?)</a>", re.IGNORECASE | re.DOTALL)


def profile_parse_detail(page_html: str, board: Board, ref: PostRef) -> CrawledPost:
    prof = PROFILES[board.parser_type]
    body = extract_body(page_html, prof.body_ids, prof.body_classes)
    if body is None:
        logger.warning("본문 영역을 찾지 못함 (제목으로만 매칭): %s", ref.url)
        body = ""
    posted_at = ref.posted_at or detail_date(page_html, ref, prof.short_dates)
    title = full_title(page_html, ref.title)
    attachments, seen = [], set()
    for match in _ATTACH.finditer(page_html):
        name, url = strip_tags(match.group(2)), urljoin(ref.url, html.unescape(match.group(1)))
        if name and url not in seen:
            seen.add(url)
            attachments.append({"name": name, "url": url})
    return CrawledPost(board_id=board.board_id, article_no=ref.article_no, is_pinned=ref.is_pinned,
                       post_key=make_post_key(ref), category=ref.category, title=title,
                       body_text=body, posted_at=posted_at, url=ref.url, attachments=attachments,
                       images=body_images(page_html, ref.url, prof.body_ids, prof.body_classes))


def full_title(page_html: str, list_title: str) -> str:
    """목록 제목이 "..." 로 잘려 있으면(건설환경공학부) 상세 페이지에서 같은 글자로 시작하는 전체 제목을 찾는다.
    글 식별(post_key, 제목 해시)은 목록 제목 그대로 쓰고, 메일·일정에 보이는 제목만 바꾼다."""
    if not list_title.endswith(("...", "…")):
        return list_title
    prefix = list_title.rstrip(".…").rstrip("\ufffd ")[:-1].strip()     # 잘린 자리의 깨진 글자 한 자 제외
    if len(prefix) < 5:
        return list_title
    for text in re.findall(r">([^<]+)<", page_html):
        text = clean_text(html.unescape(text))
        for candidate in (text, split_category(text)[1]):     # 상세 제목에는 [모집] 같은 말머리가 붙어 있기도 하다
            if candidate.startswith(prefix) and len(candidate) > len(prefix) + 1:
                return candidate
    return list_title


for _name in PROFILES:
    register(_name, profile_list_url, profile_parse_list, profile_parse_detail)
