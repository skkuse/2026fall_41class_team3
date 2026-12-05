"""학교 게시판의 목록·상세 HTML 파싱. 네트워크·DB·Agent 호출은 하지 않는다."""
import copy
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup


class CrawlError(RuntimeError):
    pass


@dataclass(frozen=True)
class PostLink:
    notice_id: str
    title: str
    url: str
    pinned: bool


@dataclass
class ListPage:
    posts: list[PostLink]
    next_url: str | None


def query_url(url: str, **updates) -> str:
    parts = urlsplit(url)
    query = parse_qs(parts.query, keep_blank_values=True)
    for key, value in updates.items():
        if value is None:
            query.pop(key, None)
        else:
            query[key] = [str(value)]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query, doseq=True), ''))


def first_list_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.path.endswith('.do'):
        return query_url(url, mode='list', **{'article.offset': 0, 'articleLimit': 10})
    if parts.hostname == 'cal.skku.edu':
        return query_url(url, page='list', pg=1)
    if 'bo_table=' in parts.query or 'tbl=' in parts.query:
        return query_url(url, page=1)
    return url


def _clean_title(tag) -> str:
    tag = copy.copy(tag)
    for other in tag.select('.c-board-list-category,.c-board-view-category,.category,.sound_only,.new_icon,.badge'):
        other.decompose()
    return tag.get_text(' ', strip=True)


def _pinned(row) -> bool:
    if set(row.get('class', [])) & {'notice', 'bo_notice', 'notice_row', 'kboard-list-notice'}:
        return True
    if row.select_one('.board-list-content-top,.b-top-box,.bo_notice,.category.notice,.kboard-list-notice'):
        return True
    first = row.select_one('.board-list-content-info li,.td_num2,.td_num,td,.kboard-list-uid')
    if first:
        if first.get_text(' ', strip=True).strip() in {'공지', 'Notice', 'NOTICE', '고정'}:
            return True
        if any(re.search(r'(notice|공지)', (img.get('alt', '') + ' ' + img.get('src', '')), re.I)
               for img in first.select('img')):
            return True
    return False


def _post_id(anchor, row) -> str | None:
    query = parse_qs(urlsplit(anchor.get('href', '')).query)
    for key in ('articleNo', 'wr_id', 'num', 'uid', 'idx'):
        if query.get(key) and query[key][0].strip():
            return query[key][0]
    # 통합게시판의 itemId는 조회마다 바뀌므로 저장 식별자로 쓰지 않는다.
    number = row.select_one('.board-list-content-info li,.table-line-copy > div,.kboard-list-uid')
    if number:
        match = re.fullmatch(r'(?:No\.?)?\s*(\d+)', number.get_text(' ', strip=True))
        if match:
            return match.group(1)
    if row.get('id', '').startswith('post-'):
        return row['id'][5:]
    return None


def _next_page(soup, current_url: str) -> str | None:
    current = urlsplit(current_url)
    query = parse_qs(current.query)
    # Webflow와 WordPress의 next 링크는 별도로 표시된다.
    for anchor in soup.select('a.w-pagination-next[href],a.next.page-numbers[href],a[rel=next][href]'):
        target = urljoin(current_url, anchor['href'])
        if urlsplit(target).hostname == current.hostname:
            return target
    candidates = []
    for anchor in soup.select('a[href]'):
        target = urljoin(current_url, anchor['href'])
        parts = urlsplit(target)
        if parts.hostname != current.hostname or parts.path != current.path:
            continue
        values = parse_qs(parts.query)
        if any(key in values for key in ('articleNo', 'wr_id', 'idx', 'num', 'uid', 'itemId')):
            continue
        for key in ('article.offset', 'pg', 'page', 'pageid'):
            new = values.get(key, [''])[0]
            old = query.get(key, ['0' if key == 'article.offset' else '1'])[0]
            if new.isdigit() and old.isdigit() and int(new) > int(old):
                candidates.append((int(new), target))
                break
    return min(candidates)[1] if candidates else None


def parse_list(html: str, page_url: str) -> ListPage:
    soup = BeautifulSoup(html, 'html.parser')
    posts, found = [], set()
    # 목록 영역에 있는 제목만 선택한다. 메뉴·다른 게시판·이전/다음 글은 제외한다.
    anchors = soup.select(
        '.board-list-content-title a[href],.b-td-left a[href],.noticeTit a[href],'
        '#bo_list a[href*="wr_id"],#fboardlist a[href*="wr_id"],'
        '.board_table a[href*="idx="],.w-dyn-item a[href],'
        '.kboard-list tbody a[href],.entry-title a[href]')
    if not anchors:
        anchors = [a for a in soup.select('table a[href]')
                   if any(k in parse_qs(urlsplit(a['href']).query) for k in ('articleNo', 'wr_id', 'num', 'uid', 'idx'))]
    for anchor in anchors:
        row = anchor.find_parent('tr') or anchor.find_parent('li') or anchor.find_parent(class_='w-dyn-item')
        row = row or anchor.find_parent('article') or anchor.parent
        notice_id = _post_id(anchor, row)
        if notice_id is None:
            raise CrawlError('POST_ID_NOT_FOUND')
        if notice_id in found:
            continue
        target = urljoin(page_url, anchor['href'])
        if urlsplit(target).hostname != urlsplit(page_url).hostname:
            raise CrawlError('UNEXPECTED_POST_HOST')
        # GNU 목록의 h2, Webflow 제목 셀은 분류·작성자를 제외한 원제목이다.
        title_tag = row.select_one('.text-block-8-copy,.bo_info h2') or anchor
        posts.append(PostLink(notice_id, _clean_title(title_tag), target, _pinned(row)))
        found.add(notice_id)
    empty = bool(soup.select_one('.board-list-wrap,.b-board-list-box,#bo_list,#fboardlist,.board_table,.w-dyn-empty,.kboard-list'))
    if not posts and not empty:
        raise CrawlError('UNSUPPORTED_LIST_LAYOUT')
    return ListPage(posts, _next_page(soup, page_url))


def parse_detail(html: str, page_url: str, post: PostLink) -> tuple[str, str, list[str]]:
    soup = BeautifulSoup(html, 'html.parser')
    body = soup.select_one(
        '.board-view-content-wrap,.b-content-box,#bo_v_con,.board_content,'
        '.rich-text-block-3.w-richtext,.kboard-content .content-view,.entry-content,'
        '.board_view_con,.view_cont,.board_txt,#DivContents,.noticeViewCont')
    if body is None:
        raise CrawlError('UNSUPPORTED_DETAIL_LAYOUT')
    title_tag = soup.select_one(
        '.board-view-title-wrap h4,.b-title-box,.board_Vtable > thead th,'
        '#bo_v_title .bo_v_tit,#bo_v_title,.tite_group h1,#bo_view h2,.bo_view h2,'
        '.kboard-title h1,h1.entry-title,h1.heading-19,.noticeViewHead .noticeTit')
    title = _clean_title(title_tag) if title_tag else post.title
    images = []
    image_root = soup.select_one('#bo_v_atc') or body
    for image in soup.select('#bo_v_img img') + image_root.select('img'):
        src = image.get('data-src') or image.get('data-original') or image.get('src')
        if src:
            target = src if src.startswith('data:') else urljoin(page_url, src)
            if target not in images:
                images.append(target)
    clean = copy.copy(body)
    for tag in clean.select('script,style,noscript,iframe'):
        tag.decompose()
    # inline span 경계를 문장 중간 개행으로 만들지 않고 문단·줄바꿈·표 경계를 보존한다.
    for tag in clean.select('br'):
        tag.replace_with('\n')
    for tag in clean.select('p,div,li,tr,h1,h2,h3,h4,h5,h6'):
        tag.insert_after('\n')
    for tag in clean.select('td,th'):
        tag.insert_after(' ')
    content = '\n'.join(re.sub(r'[ \t\xa0]+', ' ', line).strip()
                        for line in clean.get_text().splitlines())
    content = re.sub(r'\n{3,}', '\n\n', content).strip()
    if not title or not content:
        raise CrawlError('EMPTY_TITLE_OR_CONTENT')
    return title, content, images
