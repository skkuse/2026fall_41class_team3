"""공지 원문 수집·적재 (캘린더 일정 추출용 입력, 임시 크롤러).

게시판 목록(board 테이블, seed는 db/seed/prototype_reference.json)에서 최근 글을 받아 notice 테이블에 넣는다.
학교 공용 CMS(목록 'board-list-content-wrap', 본문 'board-write-box') 게시판만 읽는다.
활성 게시판 88개 중 78개가 이 형식이고, 나머지 10개(그누보드 등)는 건너뛰고 목록에 이름을 찍는다.

사용 (backend/에서):
    python -m scripts.load_notices                      # 학교·통합·학부대학 공지(1, 2, 3) 최근 10개씩
    python -m scripts.load_notices --boards 1 25 --limit 20
    python -m scripts.load_notices --all                # 활성 게시판 전부 (수 분 걸림)
    python -m scripts.load_notices --dump notices.json  # 넣은 공지를 JSON으로도 저장 (확인용)

- 이미 받은 글(같은 게시판·같은 글 번호)은 내용이 같으면 건너뛰고, 바뀌었으면 갱신한다.
- 다른 게시판에 같은 공지가 또 있으면(말머리+제목, 게시일 14일 안, 같은 내용) 한 공지에 게시 위치·노출 태그만 더한다.
- 실행 기록은 crawl_run, 게시판 커서는 board.last_article_no에 남는다.
- 캘린더 쪽은 notices.list_visible_notices(dept_id) / get_notice(id)로 읽고,
  처리 결과는 schedules.record_processing_result(board_id, str(article_no), ...)로 남기면 된다.
"""
import argparse
import hashlib
import json
import re
import time
from urllib.parse import urljoin

from db import get_engine, init_db, notices, seed_data
from db.util import now

from ._html import div_inner, fetch, to_text

DEFAULT_BOARDS = [1, 2, 3]
PAUSE_SEC = 0.3                      # 학교 서버 부담을 줄이려고 요청 사이에 쉼

RE_ITEM = re.compile(r'(?is)<dl class="board-list-content-wrap[^"]*">(.*?)</dl>')
RE_LINK = re.compile(r'href="(\?mode=view[^"]*)"[^>]*>(.*?)</a>', re.S)
RE_ARTICLE_NO = re.compile(r"articleNo=(\d+)")
RE_ITEM_NO = re.compile(r"No\.\s*(\d+)")          # 형식 B(viewBoardId·itemId 링크)는 목록의 'No.415'가 글 번호
RE_CATEGORY = re.compile(r'class="c-board-list-category"[^>]*>\s*\[?([^<\]]*)\]?\s*<')
RE_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")
RE_ATTACH = re.compile(r'href="(\?mode=download&amp;articleNo=\d+&amp;attachNo=\d+)"[^>]*>(.*?)</a>', re.S)


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", to_text(s)).strip()


def title_norm(title: str) -> str:
    """비교용 제목: 앞의 [말머리]들 제거, 공백 하나로, 영문 소문자."""
    t = re.sub(r"^(\s*\[[^\]]*\])+", "", title)
    return re.sub(r"\s+", " ", t).strip().lower()


def _sha(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(p or "" for p in parts).encode()).hexdigest()


def parse_list(page: str) -> list[dict]:
    """목록 페이지 -> [{article_no, title, category, posted_at}]. 상단 고정 글이 중복으로 나오면 한 번만."""
    out, seen = [], set()
    for item in RE_ITEM.findall(page):
        link = RE_LINK.search(item)
        date = RE_DATE.search(item)
        if not link or not date:
            continue
        href = link[1].replace("&amp;", "&")
        no_m = RE_ARTICLE_NO.search(href) or RE_ITEM_NO.search(item)
        if not no_m:
            continue
        no = int(no_m[1])
        if no in seen:
            continue
        seen.add(no)
        # 목록 위치 인자(article.offset 등)는 빼고 글을 가리키는 인자만 남긴다
        href = re.sub(r"&(article\.offset|articleLimit|link)=[^&]*", "", href)
        cat = RE_CATEGORY.search(item)
        out.append({"article_no": no, "title": _clean(link[2]), "category": cat[1].strip() if cat else None,
                    "posted_at": date[1], "href": href})
    return out


def parse_view(page: str, list_url: str) -> dict:
    """본문 페이지 -> {title, body, attachments}."""
    if 'class="board-view-content-wrap' in page:       # 형식 B
        m = re.search(r'(?is)<div class="board-view-title-wrap">\s*<h4>(.*?)</h4>', page)
        title = re.sub(r"^\s*\[[^\]]*\]\s*", "", _clean(m[1])) if m else None    # 말머리 span 제거
        body_html = div_inner(page, 'class="board-view-content-wrap')
        files = re.findall(r'(?is)<a class="file-down-btn" href="([^"]+)"[^>]*>(.*?)</a>', page)
    else:                                               # 형식 A
        m = re.search(r'(?is)<em class="ellipsis">(.*?)</em>', page)
        title = _clean(m[1]) if m else None
        # 본문은 <dl class="board-write-box"> 안 <dd>. 그 안에 표가 있어도 </dl>까지 잘라 dd 태그만 벗긴다
        box = re.search(r'(?is)class="board-write-box[^"]*">(.*?)</dl>', page)
        body_html = re.sub(r'(?is)^.*?<dd[^>]*>|</dd>\s*$', "", box[1].strip()) if box else ""
        files = RE_ATTACH.findall(page)
    attachments = [{"name": _clean(name), "url": urljoin(list_url, href.replace("&amp;", "&"))}
                   for href, name in files]
    return {"title": title, "body": to_text(body_html), "attachments": attachments}


def _tags(board: dict) -> list[dict]:
    return [{"scope": board["scope"], "faculty_id": board["faculty_id"] if board["scope"] == "COLLEGE" else None,
             "dept_id": board["dept_id"] if board["scope"] == "DEPT" else None}]


def build_post(board: dict, item: dict) -> dict:
    url = urljoin(board["list_url"], item["href"])
    view = parse_view(fetch(url), board["list_url"])
    title = view["title"] or item["title"]
    body = view["body"] or title
    norm = title_norm(title)
    return {"category": item["category"], "title": title, "title_norm": norm,
            "dup_key": _sha(item["category"] or "", norm)[:32], "body": body, "posted_at": item["posted_at"],
            "url": url, "attachments": view["attachments"], "content_hash": _sha(title, body),
            "article_no": item["article_no"]}


def crawl_board(board: dict, limit: int, cycle: str, dump: list | None) -> dict:
    counts = {"fetched_count": 0, "new_count": 0, "updated_count": 0, "skipped_count": 0}
    run_id = notices.start_crawl_run(board["board_id"], cycle)
    try:
        items = parse_list(fetch(board["list_url"], {"mode": "list", "articleLimit": limit, "article.offset": 0}))
        if not items:
            raise ValueError("목록에서 글을 찾지 못함 (지원하지 않는 게시판 형식)")
        for item in items[:limit]:
            counts["fetched_count"] += 1
            have = notices.find_posting(board["board_id"], item["article_no"])
            time.sleep(PAUSE_SEC)
            post = build_post(board, item)
            if have:
                if have["content_hash"] == post["content_hash"]:
                    notices.touch_posting(have["posting_id"])
                    counts["skipped_count"] += 1
                else:
                    notices.update_notice_content(have["notice_id"], have["posting_id"], post)
                    counts["updated_count"] += 1
                continue
            # 다른 게시판에 이미 실린 같은 공지: 말머리+제목·게시일 후보 중 본문까지 같은 것
            same = [n for n in notices.find_duplicate_candidates(post["dup_key"], post["posted_at"])
                    if _sha(n["title"], n["body"]) == post["content_hash"]]
            if same:
                notices.add_notice_posting(same[0]["notice_id"], post, board["board_id"], overwrite=False,
                                           new_tags=_tags(board))
                counts["skipped_count"] += 1
            else:
                notices.create_notice(post, board["board_id"], _tags(board))
                counts["new_count"] += 1
            if dump is not None:
                dump.append({"board_id": board["board_id"], **post})
        notices.finish_crawl_run(run_id, "SUCCESS", counts, last_article_no=max(i["article_no"] for i in items))
    except Exception as e:  # 게시판 하나가 실패해도 나머지는 계속
        notices.finish_crawl_run(run_id, "FAILED", counts, error_message=str(e)[:500])
        counts["error"] = str(e)[:200]
    return counts


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--boards", type=int, nargs="*", help=f"게시판 id (기본 {DEFAULT_BOARDS})")
    p.add_argument("--all", action="store_true", help="활성 게시판 전부")
    p.add_argument("--limit", type=int, default=10, help="게시판마다 최근 글 수 (기본 10)")
    p.add_argument("--dump", help="새로 넣은 공지를 저장할 JSON 경로")
    args = p.parse_args()
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass

    init_db(get_engine())
    seed_data.load_reference()                      # 게시판 목록이 없으면 먼저 넣는다
    boards = {b["board_id"]: b for b in notices.list_active_boards()}
    ids = list(boards) if args.all else (args.boards or DEFAULT_BOARDS)
    cycle, dump = now(), ([] if args.dump else None)
    for bid in ids:
        if bid not in boards:
            print(f"[{bid}] 활성 게시판이 아님, 건너뜀")
            continue
        c = crawl_board(boards[bid], args.limit, cycle, dump)
        print(f"[{bid}] {boards[bid]['name']}: {c}")
    if args.dump:
        with open(args.dump, "w", encoding="utf-8") as f:
            json.dump(dump, f, ensure_ascii=False, indent=1)
        print(f"저장: {args.dump}")


if __name__ == "__main__":
    main()
