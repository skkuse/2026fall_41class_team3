"""게시판 하나를 실제로 읽어 보고 결과를 보여 준다. DB 와 메일은 쓰지 않는다.
게시판 목록은 DB seed 파일(db/seed/prototype_reference.json)에서 읽는다.

실행 (backend/ 에서):
    python -m services.notice_crawler.check_board "생명과학과 공지사항"
    python -m services.notice_crawler.check_board https://cal.skku.edu/index.php?hCode=BOARD&bo_idx=17
    python -m services.notice_crawler.check_board --all            # 수집 중인 게시판 전체 요약
    python -m services.notice_crawler.check_board --all --save html_samples   # 받은 HTML 도 파일로 저장

확인할 것: 글이 여러 개 나오는지, 번호·날짜가 채워지는지, 고정 공지 표시가 맞는지,
본문 글자 수가 0 이 아닌지 (0 이면 parsers.py 에서 그 유형의 본문 class/id 를 고친다).
"""
from __future__ import annotations

import argparse
import pathlib
import re
import sys
from urllib.parse import urlparse

import json

from services.notice_crawler import fetcher, parsers
from services.notice_crawler.models import Board
from services.notice_crawler.normalizer import validate_post


SEED_PATH = pathlib.Path(__file__).resolve().parents[2] / "db" / "seed" / "prototype_reference.json"


def load_config(path: pathlib.Path = SEED_PATH) -> list[dict]:
    """[{board_id, name, list_url, parser_type, active, ...}] (seed 의 boards)."""
    boards = json.loads(path.read_text(encoding="utf-8"))["boards"]
    return [{**b, "active": bool(b["is_active"])} for b in boards]


def _board(entry: dict) -> Board:
    return Board(board_id=0, name=entry["name"], list_url=entry["list_url"],
                 allowed_host=urlparse(entry["list_url"]).hostname or "", parser_type=entry["parser_type"])


_save_dir: pathlib.Path | None = None


def _fetch(url: str, board: Board, kind: str) -> str:
    text = fetcher.fetch_html(url)
    if _save_dir is not None:
        safe = re.sub(r'[\\/:*?"<>|\s]+', "_", board.name)
        (_save_dir / f"{safe}__{kind}.html").write_text(text, encoding="utf-8")
    return text


def check(entry: dict, details: int = 2, verbose: bool = True) -> bool:
    board = _board(entry)
    url = parsers.list_page_url(board, 1)
    try:
        refs = parsers.parse_list(_fetch(url, board, "list"), board, url)
    except (fetcher.FetchError, parsers.ParseError) as e:
        print(f"[실패] {board.name}: {e}")
        return False
    numbered = [r for r in refs if not r.is_pinned]
    dated = sum(r.posted_at is not None for r in refs)
    ok = bool(refs)
    if verbose:
        print(f"== {board.name} ({board.parser_type})\n   목록 주소: {url}")
        print(f"   글 {len(refs)}개 (번호 글 {len(numbered)}, 고정/해시 {len(refs) - len(numbered)}), 날짜 있음 {dated}")
        for r in refs[:8]:
            mark = "고정" if r.is_pinned else f"No.{r.article_no}"
            print(f"   - [{mark}] {r.posted_at or '날짜없음'} | {r.category + ' | ' if r.category else ''}{r.title[:50]}")
    from services.notice_crawler.parsers import _kst_today
    body_len = None
    for i, r in enumerate((numbered or refs)[:details]):
        try:
            post = parsers.parse_detail(_fetch(r.url, board, f"detail{i + 1}"), board, r)
        except (fetcher.FetchError, parsers.ParseError) as e:
            print(f"   [상세 실패] {r.url}: {e}")
            ok = False
            continue
        reason = validate_post(post, board, _kst_today())
        ok = ok and reason is None
        body_len = len(post.body_text) if body_len is None else body_len
        if verbose:
            print(f"   상세: {r.url}\n     본문 {len(post.body_text)}자, 첨부 {len(post.attachments)}개, "
                  f"게시일 {post.posted_at}, 검증 {reason or '통과'}")
            if post.body_text:
                print("     본문 앞부분:", post.body_text[:80].replace("\n", " "))
    if not verbose:
        body = "-" if body_len is None else f"{body_len}자"
        print(f"{'OK ' if ok else '확인'} {board.name}: 목록 글 {len(refs)}개, 날짜 읽힘 {dated}개, 첫 글 본문 {body}")
    return ok


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="게시판 읽기 확인")
    ap.add_argument("target", nargs="?", help="게시판 이름(일부) 또는 목록 주소")
    ap.add_argument("--all", action="store_true", help="config 의 수집 대상 게시판 전체를 요약")
    ap.add_argument("--save", metavar="폴더", help="받은 목록·상세 HTML 을 이 폴더에 저장")
    args = ap.parse_args(argv)
    global _save_dir
    if args.save:
        _save_dir = pathlib.Path(args.save)
        _save_dir.mkdir(parents=True, exist_ok=True)
    boards = load_config()
    if args.all:
        results = [check(b, details=1, verbose=False) for b in boards if b["active"]]
        print(f"\n{sum(results)}/{len(results)} 정상")
        return 0
    if not args.target:
        ap.print_help()
        return 1
    hits = [b for b in boards if args.target in (b["name"], b["list_url"]) or args.target in b["name"]]
    if not hits and args.target.startswith("http"):
        print("seed 에 없는 주소입니다. 먼저 db/seed/prototype_reference.json 의 boards 에 넣어 주세요.", file=sys.stderr)
        return 1
    for entry in hits:
        check(entry)
    return 0 if hits else 1


if __name__ == "__main__":
    raise SystemExit(main())
