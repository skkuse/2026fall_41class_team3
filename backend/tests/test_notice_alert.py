"""공지 크롤링·키워드 알림 (5.2.3). DB 함수(db.notices, db.users, db.profile, db.user)는
메모리 가짜(FakeDB)로 바꾸고, 네트워크는 쓰지 않는다. 공지는 DB에 저장하지 않고 캘린더로 넘긴다.

실행 (backend/ 에서): pytest tests/test_notice_alert.py
"""
import base64
import importlib
import json
import logging
import os
import pathlib
import sys
import types
from datetime import date, datetime, timezone
from urllib.parse import urlparse

import pytest
from flask import Flask

os.environ.setdefault("DB_SECRET_KEY", base64.b64encode(b"k" * 32).decode())
BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

DB_FUNCS = {
    "db.notices": ["list_active_boards", "start_crawl_run", "finish_crawl_run", "set_board_active"],
    "db.users": ["list_keyword_subscribers", "list_user_boards", "set_user_boards", "get_user_scope",
                 "list_departments", "list_keywords", "add_keyword", "delete_keyword"],
    "db.profile": ["list_interests", "list_user_interest_ids", "save_profile"],
    "db.user": ["get_user_by_id"],
}


def _ensure_db_modules():
    """sqlalchemy 가 없는 환경에서도 import 가 되게, 못 불러오는 db 모듈만 빈 모듈로 대신한다.
    있으면 진짜 모듈을 불러오고, 함수는 테스트마다 FakeDB 로 바꿔 끼운다."""
    try:
        importlib.import_module("db")
    except ImportError:
        pkg = types.ModuleType("db")
        pkg.__path__ = [str(BACKEND / "db")]
        sys.modules["db"] = pkg
    for name, funcs in DB_FUNCS.items():
        try:
            importlib.import_module(name)
        except ImportError:
            module = types.ModuleType(name)
            for f in funcs:
                setattr(module, f, lambda *a, **k: (_ for _ in ()).throw(NotImplementedError(name)))
            sys.modules[name] = module
            setattr(sys.modules["db"], name.split(".")[1], module)
    try:
        importlib.import_module("db.errors")
    except ImportError:
        errors = types.ModuleType("db.errors")
        errors.DbError = type("DbError", (Exception,), {})
        sys.modules["db.errors"] = errors


_ensure_db_modules()

from api import boards as boards_api  # noqa: E402
from api import guards  # noqa: E402
from api import keywords as keywords_api  # noqa: E402
from api.errors import register_error_handlers  # noqa: E402
from batch import run_notice_batch  # noqa: E402
from services import board_service, calendar_handoff, keyword_service, notice_alert, notice_mail  # noqa: E402
from services import notice_settings as cfg  # noqa: E402
from services.notice_state import NoticeState  # noqa: E402
from services.notice_crawler import check_board, collector, parsers  # noqa: E402
from services.notice_crawler.fetcher import FetchError  # noqa: E402
from services.notice_crawler.models import Board, CrawledPost, PostRef  # noqa: E402
from services.notice_crawler.normalizer import (make_post_key, normalize_text, split_category,  # noqa: E402
                                                storage_article_no, title_hash, validate_post)
from tools import keywords as keyword_tools  # noqa: E402

TODAY = date(2026, 11, 27)
NOW = datetime(2026, 11, 27, 3, 0, tzinfo=timezone.utc)
HOST = "sw.skku.edu"

# DB 와 같은 모양: 학과 게시판은 faculty_id 가 없다 (schema.sql board CHECK)
SCHOOL = Board(1, "학교 공지", "https://www.skku.edu/notice01.do", "www.skku.edu", "skku_cms")
FACULTY = Board(12, "소프트웨어융합대학 공지", "https://sw.skku.edu/f.do", HOST, "skku_cms", faculty_id=11)
OTHER_FACULTY = Board(13, "정보통신대학 공지", "https://ice.skku.edu/f.do", "ice.skku.edu", "skku_cms", faculty_id=10)
DEPT = Board(58, "소프트웨어학과 공지", "https://sw.skku.edu/notice.do", HOST, "skku_cms", dept_id=50)
OTHER_DEPT = Board(53, "전자전기공학부 공지", "https://ee.skku.edu/notice.do", "ee.skku.edu", "skku_cms", dept_id=46)
ALL_BOARDS = [SCHOOL, FACULTY, OTHER_FACULTY, DEPT, OTHER_DEPT]
DEPT_FACULTY = {50: 11, 46: 10, 51: 11, 73: 11, 75: 11}


def board(last=100):
    return Board(58, "소프트웨어학과 공지", f"https://{HOST}/notice.do", HOST, "skku_cms", dept_id=50,
                 last_article_no=last)


def ref(no, title, pinned=False, category="장학"):
    return PostRef(no, f"https://{HOST}/notice.do?mode=view&articleNo={no}", title, category, TODAY, pinned)


def post(title="교내 장학금 신청 안내", body="", category="장학", no=100):
    return CrawledPost(58, no, False, f"n:{no}", category, title, body, TODAY, f"https://{HOST}/v?articleNo={no}")


class FakeSource:
    """목록 쪽과 글 본문을 메모리에서 돌려주는 가짜 게시판."""

    def __init__(self, pages, bodies=None, fail=(), broken=()):
        self.pages, self.bodies = pages, bodies or {}
        self.fail, self.broken = set(fail), set(broken)
        self.pages_read, self.fetched = 0, []

    def list_refs(self, page):
        self.pages_read += 1
        return self.pages[page - 1] if page <= len(self.pages) else []

    def get_post(self, r):
        self.fetched.append(r.title)
        if r.title in self.fail:
            raise FetchError("timeout")
        if r.title in self.broken:
            raise parsers.ParseError("dom changed")
        return CrawledPost(58, r.article_no, r.is_pinned, make_post_key(r), r.category, r.title,
                           self.bodies.get(r.title, ""), r.posted_at, r.url)


# --- 가짜 DB (db 모듈 함수를 메모리에서 흉내) --------------------------------------------------
class FakeDB:
    def __init__(self):
        self.boards = {b.board_id: {"board_id": b.board_id, "name": b.name, "list_url": b.list_url,
                                    "allowed_host": b.allowed_host, "parser_type": b.parser_type,
                                    "faculty_id": b.faculty_id, "dept_id": b.dept_id, "is_active": 1,
                                    "consecutive_failures": 0, "last_article_no": b.last_article_no}
                       for b in ALL_BOARDS}
        self.users = {1: {"email": "u1@skku.edu", "dept_id": 50}, 2: {"email": "u2@skku.edu", "dept_id": 46}}
        self.interest_names = {1: "장학", 2: "인턴", 3: "교환학생"}
        self.user_interests = {1: [1, 2]}
        self.keywords = {1: [{"keyword_id": 1, "keyword": "TOEIC 특강", "keyword_norm": "toeic 특강",
                              "created_at": "t"}]}
        self.next_kw = 2
        self.user_boards = {}
        self.runs = []

    # db.notices
    def list_active_boards(self):
        return [dict(b) for b in self.boards.values() if b["is_active"]]

    def start_crawl_run(self, board_id, cycle_started_at):
        self.runs.append({"board_id": board_id, "status": "RUNNING"})
        return len(self.runs)

    def finish_crawl_run(self, run_id, status, counts=None, error_message=None, last_article_no=None):
        run = self.runs[run_id - 1]
        run.update(status=status, counts=counts, error=error_message)
        b = self.boards[run["board_id"]]
        if status == "SUCCESS":
            b["consecutive_failures"] = 0
            if last_article_no is not None and last_article_no > b["last_article_no"]:
                b["last_article_no"] = last_article_no
        else:
            b["consecutive_failures"] += 1

    def set_board_active(self, board_id, is_active):
        self.boards[board_id]["is_active"] = int(is_active)

    # db.users
    def _kw_list(self, uid):
        out = [{"keyword": k["keyword"], "keyword_norm": k["keyword_norm"], "source": "KEYWORD"}
               for k in self.keywords.get(uid, [])]
        out += [{"keyword": self.interest_names[i], "keyword_norm": self.interest_names[i], "source": "INTEREST"}
                for i in self.user_interests.get(uid, [])]
        return out

    def list_keyword_subscribers(self, board_id=None):
        return [{"user_id": uid, "email": u["email"], "dept_id": u["dept_id"], "keywords": self._kw_list(uid)}
                for uid, u in self.users.items() if self._kw_list(uid)]

    def list_user_boards(self, user_id):
        return list(self.user_boards.get(user_id, []))

    def set_user_boards(self, user_id, board_ids):
        self.user_boards[user_id] = list(dict.fromkeys(board_ids))
        return self.list_user_boards(user_id)

    def get_user_scope(self, user_id):
        dept = self.users.get(user_id, {}).get("dept_id")
        return {"is_verified": True, "dept_id": dept, "faculty_id": DEPT_FACULTY.get(dept)}

    def list_departments(self):
        return [{"dept_id": d, "faculty_id": f} for d, f in DEPT_FACULTY.items()]

    def list_keywords(self, user_id):
        return [dict(k) for k in self.keywords.get(user_id, [])]

    def add_keyword(self, user_id, keyword):
        norm = " ".join(keyword.split()).lower()
        rows = self.keywords.setdefault(user_id, [])
        if any(r["keyword_norm"] == norm for r in rows):
            return None
        row = {"keyword_id": self.next_kw, "keyword": keyword.strip(), "keyword_norm": norm, "created_at": "t"}
        self.next_kw += 1
        rows.append(row)
        return dict(row)

    def delete_keyword(self, user_id, keyword_id):
        before = len(self.keywords.get(user_id, []))
        self.keywords[user_id] = [r for r in self.keywords.get(user_id, []) if r["keyword_id"] != keyword_id]
        return len(self.keywords[user_id]) < before

    # db.profile / db.user
    def list_interests(self):
        return [{"id": i, "name": n} for i, n in self.interest_names.items()]

    def list_user_interest_ids(self, user_id):
        return sorted(self.user_interests.get(user_id, []))

    def save_profile(self, user_id, department_id, interest_ids):
        self.users[user_id]["dept_id"] = department_id
        if interest_ids is not None:
            self.user_interests[user_id] = list(interest_ids)
        return self.get_user_by_id(user_id)

    def get_user_by_id(self, user_id):
        u = self.users.get(user_id)
        return {"id": user_id, "email": u["email"], "department_id": u["dept_id"]} if u else None


@pytest.fixture
def fake_db(monkeypatch):
    fake = FakeDB()
    for name, funcs in DB_FUNCS.items():
        for f in funcs:
            monkeypatch.setattr(sys.modules[name], f, getattr(fake, f))
    monkeypatch.setattr(guards, "get_user_by_id", fake.get_user_by_id)
    return fake


@pytest.fixture(autouse=True)
def local_files(tmp_path, monkeypatch):
    """알림 상태 파일과 캘린더 전달 폴더를 테스트용 임시 폴더로. 캘린더 Worker 는 없는 것으로 (파일이 남음)."""
    monkeypatch.setattr(cfg, "STATE_PATH", tmp_path / "notice_state.json")
    monkeypatch.setattr(cfg, "CALENDAR_INBOX_DIR", tmp_path / "calendar_inbox")
    monkeypatch.setattr(calendar_handoff, "worker_available", lambda: False)
    return tmp_path


def inbox_messages(tmp_path):
    out = []
    for f in sorted((tmp_path / "calendar_inbox").glob("*.jsonl")):
        out += [json.loads(line) for line in f.read_text(encoding="utf-8").splitlines()]
    return out


# --- 정규화 ---------------------------------------------------------------------
def test_normalize_and_split():
    assert normalize_text(" TOEIC  특강 ") == "toeic특강"
    assert normalize_text("ＴＯＥＩＣ") == "toeic"                       # 전각 문자
    assert split_category("[채용/모집]  2026 하반기   채용 공고") == ("채용/모집", "2026 하반기 채용 공고")
    assert split_category("말머리 없는 제목") == ("", "말머리 없는 제목")
    assert title_hash("[공지] 휴강 안내") == title_hash("휴강안내")
    assert make_post_key(ref(5012, "a")) == "n:5012"
    assert make_post_key(ref(5012, "a", pinned=True)) == "n:5012"      # 고정 공지도 글 번호가 있으면 그 번호
    no_number = PostRef(None, "https://x/a", "번호 없는 글")
    assert storage_article_no(no_number) < 0 and storage_article_no(no_number) == storage_article_no(no_number)


def test_validate_post():
    b = board()
    ok = FakeSource([]).get_post(ref(1, "제목"))
    assert validate_post(ok, b, TODAY) is None
    assert validate_post(FakeSource([]).get_post(ref(1, "  ")), b, TODAY) == "제목 없음"
    ok.url = "https://evil.example.com/a"
    assert validate_post(ok, b, TODAY) == "원문 도메인 불일치"
    future = FakeSource([]).get_post(PostRef(1, f"https://{HOST}/v", "t", "", date(2027, 1, 1)))
    assert validate_post(future, b, TODAY) == "게시일이 미래"
    no_date = FakeSource([]).get_post(PostRef(1, f"https://{HOST}/v", "t", "", None))
    assert validate_post(no_date, b, TODAY) is None                    # 날짜 때문에 공지를 놓치지 않는다


# --- skku_cms 파서 (실제 페이지가 아니라 목록 형식을 흉내 낸 HTML) -------------------------------
LIST_HTML = """
<ul class="board-list">
 <li><dl><dt><a href="?mode=view&amp;articleNo=900&amp;article.offset=0">[학사] 2026-2학기 학사일정 안내</a></dt>
   <dd><ul><li>공지</li><li>학사팀</li><li>2026-09-01</li><li>조회수100</li></ul></dd></dl></li>
 <li><dl><dt><a href="?mode=view&amp;articleNo=5012">[채용/모집] 교직원 채용 공고 NEW</a></dt>
   <dd><ul><li>No.4499</li><li>총괄지원팀</li><li>2026-11-26</li><li>조회수26</li></ul></dd></dl></li>
 <li><dl><dt><a href="?mode=view&amp;articleNo=5011">장학금 신청 안내</a></dt>
   <dd><ul><li>No.4498</li><li>학생지원팀</li><li>2026-11-25</li><li>조회수9</li></ul></dd></dl></li>
</ul>"""

DETAIL_HTML = """
<nav>장학제도 학사일정</nav>
<div class="board-view-content-wrap"><p>신청 기간: 12월 1일까지</p><script>var x=1;</script>
<div><p>대상: 재학생</p></div></div>
<ul class="file"><li><a href="?mode=download&amp;articleNo=5011&amp;attachNo=1">신청서.hwp</a></li></ul>
<footer>공지사항</footer>"""


def test_skku_list_url_keeps_board_query():
    b = Board(1, "x", "https://www.skku.edu/skku/campus/skk_comm/notice08.do?mode=list&boardNo=1",
              "www.skku.edu", "skku_cms")
    url = parsers.list_page_url(b, 3)
    assert "boardNo=1" in url and "mode=list" in url and url.count("mode=") == 1
    assert f"article.offset={2 * cfg.LIST_PAGE_SIZE}" in url and f"articleLimit={cfg.LIST_PAGE_SIZE}" in url


def test_skku_parse_list():
    page = f"https://{HOST}/notice.do?mode=list"
    refs = parsers.parse_list(LIST_HTML, board(), page)
    assert [(r.article_no, r.is_pinned, r.category, r.title, r.posted_at) for r in refs] == [
        (900, True, "학사", "2026-2학기 학사일정 안내", date(2026, 9, 1)),
        (5012, False, "채용/모집", "교직원 채용 공고", date(2026, 11, 26)),
        (5011, False, "", "장학금 신청 안내", date(2026, 11, 25)),
    ]
    assert refs[1].url == f"https://{HOST}/notice.do?mode=view&articleNo=5012"


def test_skku_parse_detail_uses_only_body_area():
    r = ref(5011, "장학금 신청 안내", category="")
    p = parsers.parse_detail(DETAIL_HTML, board(), r)
    assert p.body_text == "신청 기간: 12월 1일까지\n대상: 재학생"
    assert "장학제도" not in p.body_text and "var x" not in p.body_text
    assert p.attachments == [{"name": "신청서.hwp",
                              "url": f"https://{HOST}/notice.do?mode=download&articleNo=5011&attachNo=1"}]
    assert p.post_key == "n:5011"


def test_skku_parse_detail_without_body_area_keeps_title_only(caplog):
    with caplog.at_level(logging.WARNING):
        p = parsers.parse_detail("<nav>장학제도</nav><div>본문</div>", board(), ref(1, "t"))
    assert p.body_text == "" and "본문 영역" in caplog.text


# --- 수집 (커서 + 이미 본 글 표시) ------------------------------------------------------------
NONE_KNOWN = (lambda no: False)


def test_first_run_takes_first_page_as_baseline():
    src = FakeSource([[ref(900, "학사 일정", True), ref(105, "a"), ref(104, "b")], [ref(103, "c")]])
    r = collector.collect_board(board(last=0), TODAY, NONE_KNOWN, src)
    assert r.baseline and r.last_article_no == 105 and src.pages_read == 1
    assert [p.article_no for p in r.posts] == [104, 105, 900]          # 알림 없이 넘길 글


def test_only_posts_after_last_in_ascending_order():
    src = FakeSource([[ref(102, "c"), ref(101, "b"), ref(100, "a"), ref(99, "old")]])
    r = collector.collect_board(board(last=100), TODAY, NONE_KNOWN, src)
    assert [p.article_no for p in r.posts] == [101, 102]
    assert (r.last_article_no, src.pages_read, r.fetched) == (102, 1, 4)


def test_pages_until_last_is_reached():
    src = FakeSource([[ref(104, "e"), ref(103, "d")], [ref(102, "c"), ref(101, "b")],
                      [ref(100, "a"), ref(99, "old")], [ref(98, "older")]])
    r = collector.collect_board(board(last=100), TODAY, NONE_KNOWN, src)
    assert (len(r.posts), r.last_article_no, src.pages_read) == (4, 104, 3)


def test_no_new_posts_keeps_last():
    r = collector.collect_board(board(last=100), TODAY, NONE_KNOWN, FakeSource([[ref(100, "a"), ref(99, "old")]]))
    assert (r.posts, r.last_article_no) == ([], 100)


def test_transient_error_stops_before_failed_post():
    src = FakeSource([[ref(103, "c"), ref(102, "b"), ref(101, "a"), ref(100, "old")]], fail={"b"})
    r = collector.collect_board(board(last=100), TODAY, NONE_KNOWN, src)
    assert [p.article_no for p in r.posts] == [101] and r.last_article_no == 101


def test_broken_post_is_skipped_and_last_moves_on():
    src = FakeSource([[ref(103, "c"), ref(102, "b"), ref(101, "a"), ref(100, "old")]], broken={"b"})
    r = collector.collect_board(board(last=100), TODAY, NONE_KNOWN, src)
    assert ([p.article_no for p in r.posts], r.last_article_no, r.skipped) == ([101, 103], 103, 1)


def test_pinned_already_seen_is_not_fetched():
    known = {900}
    src = FakeSource([[ref(900, "학사 일정", True), ref(901, "휴강 안내", True), ref(100, "old")]])
    r = collector.collect_board(board(last=100), TODAY, lambda no: no in known, src)
    assert [p.title for p in r.posts] == ["휴강 안내"] and src.fetched == ["휴강 안내"]
    assert r.posts[0].article_no == 901 and r.last_article_no == 100   # 고정 공지는 커서를 움직이지 않는다


def test_pinned_and_numbered_same_post_fetched_once():
    src = FakeSource([[ref(101, "장학금 안내", True), ref(101, "장학금 안내"), ref(100, "old")]])
    r = collector.collect_board(board(last=100), TODAY, NONE_KNOWN, src)
    assert [p.article_no for p in r.posts] == [101] and src.fetched == ["장학금 안내"]


def test_numbered_post_already_seen_moves_cursor_without_fetch():
    src = FakeSource([[ref(102, "b"), ref(101, "a"), ref(100, "old")]])
    r = collector.collect_board(board(last=100), TODAY, lambda no: no == 102, src)
    assert [p.article_no for p in r.posts] == [101] and r.last_article_no == 102


def test_post_without_number_uses_title_hash_number():
    nn = PostRef(None, f"https://{HOST}/p/x", "번호 없는 글", "", TODAY, True)
    r = collector.collect_board(board(last=100), TODAY, NONE_KNOWN, FakeSource([[nn, ref(100, "old")]]))
    assert [p.article_no for p in r.posts] == [storage_article_no(nn)]
    r = collector.collect_board(board(last=100), TODAY, lambda no: no == storage_article_no(nn),
                                FakeSource([[nn, ref(100, "old")]]))
    assert r.posts == []


def test_collector_stops_when_site_has_no_paging():
    b = Board(92, "영상", "https://ott.skku.edu/n", "ott.skku.edu", "webflow", last_article_no=40)
    same = [PostRef(n, f"https://ott.skku.edu/yeongsanghaggwa-notice/p{n}", f"글{n}", posted_at=TODAY)
            for n in (52, 51)]
    asked = []

    class Src:
        def list_refs(self, page):
            asked.append(page)
            return list(same)

        def get_post(self, ref):
            return CrawledPost(b.board_id, ref.article_no, False, make_post_key(ref), "", ref.title, "",
                               ref.posted_at, ref.url, [])
    result = collector.collect_board(b, TODAY, NONE_KNOWN, Src())
    assert asked == [1, 2] and [p.article_no for p in result.posts] == [51, 52]


# --- 공지는 저장하지 않음: 이미 본 글·보낸 메일 표시와 캘린더 전달 ----------------------------------
def test_no_notice_or_notification_is_written_to_db():
    """내 코드가 DB의 공지·알림 기록 함수를 부르지 않는다 (공지는 넘기고 버리기로 함)."""
    mine = ["batch/run_notice_batch.py", "services/notice_alert.py", "services/calendar_handoff.py",
            "services/notice_state.py", "services/board_service.py", "services/keyword_service.py",
            *[str(f.relative_to(BACKEND)) for f in (BACKEND / "services/notice_crawler").glob("*.py")]]
    for name in mine:
        text = (BACKEND / name).read_text(encoding="utf-8")
        for banned in ("create_notice", "add_notice_posting", "find_posting", "notifications"):
            assert banned not in text, (name, banned)


def test_state_remembers_seen_and_sent(local_files):
    state = NoticeState.load()
    state.mark_seen(58, [900, -5])
    state.mark_sent(1, "k", date(2026, 11, 1))
    state.mark_sent(1, "k2", TODAY)
    state.save()
    again = NoticeState.load()
    assert again.is_seen(58, 900) and again.is_seen(58, -5) and not again.is_seen(12, 900)
    again.prune(TODAY)                                               # 14일 지난 표시는 지운다
    assert not again.was_sent(1, "k") and again.was_sent(1, "k2")
    again.mark_seen(58, range(1000, 1000 + cfg.SEEN_KEEP_PER_BOARD))
    assert not again.is_seen(58, 900) and len(again.seen["58"]) == cfg.SEEN_KEEP_PER_BOARD


def test_broken_state_file_starts_empty(local_files):
    cfg.STATE_PATH.write_text("{broken", encoding="utf-8")
    assert NoticeState.load().seen == {}


def test_calendar_message_matches_calendar_crawler_format(local_files):
    png = b"\x89PNG\r\n\x1a\n" + b"x" * 10
    p = CrawledPost(58, 101, False, "n:101", "장학", "포스터 공지", "", TODAY, f"https://{HOST}/v?articleNo=101",
                    images=[f"https://{HOST}/a.png", f"https://{HOST}/b.png"])
    fetched = []
    msg = calendar_handoff.to_message(DEPT, p, lambda url: fetched.append(url) or png)
    assert msg == {"boardId": 58, "noticeId": "101", "title": "포스터 공지", "content": "포스터 공지",
                   "sourceUrl": f"https://{HOST}/v?articleNo=101",
                   "images": [{"contentType": "image/png", "dataBase64": base64.b64encode(png).decode()}]}
    assert fetched == [f"https://{HOST}/a.png"]                       # 캘린더는 첫 그림만 쓴다

    def fail(url):
        raise FetchError("404")
    assert calendar_handoff.to_message(DEPT, p, fail)["images"] == [{"contentType": "", "dataBase64": ""}]
    assert calendar_handoff.to_message(DEPT, post(body="본문"))["images"] == []
    path = calendar_handoff.write_messages(DEPT, [msg], NOW)
    assert path.name == "notices_20261127T030000Z_board58.jsonl" and inbox_messages(local_files) == [msg]
    assert calendar_handoff.write_messages(DEPT, [], NOW) is None
    assert not list((local_files / "calendar_inbox").glob("*.part"))


# --- 키워드 서비스 ------------------------------------------------------------------
def test_list_keywords_interests_first(fake_db):
    assert keyword_service.list_keywords(1) == [
        {"source": "interest", "id": 1, "keyword": "장학"},
        {"source": "interest", "id": 2, "keyword": "인턴"},
        {"source": "custom", "id": 1, "keyword": "TOEIC 특강"},
    ]


def test_add_keyword_rules(fake_db, monkeypatch):
    items = keyword_service.add_keyword(1, "  교환  학생 ")
    assert items[-1] == {"source": "custom", "id": 2, "keyword": "교환 학생"}
    for dup in ("장학", "toeic특강", "교환학생"):                 # 관심사·직접 등록과 정규화 값이 같으면 중복
        with pytest.raises(keyword_service.KeywordError) as e:
            keyword_service.add_keyword(1, dup)
        assert e.value.code == "KEYWORD_DUPLICATE"
    for bad in ("", "   ", 5, "가" * (cfg.KEYWORD_MAX_LEN + 1)):
        with pytest.raises(keyword_service.KeywordError) as e:
            keyword_service.add_keyword(1, bad)
        assert e.value.code == "KEYWORD_INVALID"
    monkeypatch.setattr(cfg, "MAX_KEYWORDS", 4)                   # 관심사 2 + 직접 2 = 4
    with pytest.raises(keyword_service.KeywordError) as e:
        keyword_service.add_keyword(1, "공모전")
    assert e.value.code == "KEYWORD_LIMIT_EXCEEDED"


def test_remove_keyword_by_source_and_text(fake_db):
    keyword_service.remove_keyword(1, "interest", 2)
    assert fake_db.user_interests[1] == [1] and fake_db.users[1]["dept_id"] == 50   # 학과는 그대로
    assert [i["keyword"] for i in keyword_service.list_keywords(1)] == ["장학", "TOEIC 특강"]
    removed, items = keyword_service.remove_keyword_by_text(1, "toeic 특강")
    assert removed["keyword"] == "TOEIC 특강" and [i["keyword"] for i in items] == ["장학"]
    for source, item_id in (("custom", 99), ("interest", 99), ("other", 1)):
        with pytest.raises(keyword_service.KeywordError):
            keyword_service.remove_keyword(1, source, item_id)


# --- 채팅 도구 로직 (content, artifact) -------------------------------------------------
CTX = {"user_id": 1, "department_id": 50, "campus": None, "location": None}


def test_tools_require_login(fake_db):
    for content, artifact in (keyword_tools.list_keywords({"user_id": None}),
                              keyword_tools.add_keyword("장학", True, None),
                              keyword_tools.remove_keyword("장학", True, {})):
        assert artifact == {"type": "auth_required", "feature": "keyword_alert"}
        assert "이메일 인증" in content


def test_tool_add_asks_then_saves(fake_db):
    content, artifact = keyword_tools.add_keyword("교환학생", False, CTX)
    assert artifact == {"type": "keyword_confirm", "action": "add", "keyword": "교환학생"}
    assert len(keyword_service.list_keywords(1)) == 3                # 아직 저장 안 함
    content, artifact = keyword_tools.add_keyword("교환학생", True, CTX)
    assert artifact == {"type": "keyword_list", "keywords": ["장학", "인턴", "TOEIC 특강", "교환학생"],
                        "max_count": cfg.MAX_KEYWORDS, "change": {"action": "added", "keyword": "교환학생"}}
    content, artifact = keyword_tools.add_keyword("교환 학생", True, CTX)
    assert artifact["change"] == {"action": "none", "keyword": "교환 학생"} and "이미 등록" in content


def test_tool_add_over_limit_has_no_artifact(fake_db, monkeypatch):
    monkeypatch.setattr(cfg, "MAX_KEYWORDS", 3)
    content, artifact = keyword_tools.add_keyword("공모전", False, CTX)
    assert artifact is None and "최대 3개" in content and "키워드 관리 창" in content


def test_tool_remove_and_list(fake_db):
    content, artifact = keyword_tools.remove_keyword("인턴", False, CTX)
    assert artifact == {"type": "keyword_confirm", "action": "remove", "keyword": "인턴"}
    content, artifact = keyword_tools.remove_keyword("인턴", True, CTX)
    assert artifact["keywords"] == ["장학", "TOEIC 특강"] and artifact["change"]["action"] == "removed"
    content, artifact = keyword_tools.remove_keyword("없는것", True, CTX)
    assert artifact is None and "등록되어 있지 않은" in content
    content, artifact = keyword_tools.list_keywords(CTX)
    assert content == f"등록된 알림 키워드 2개 (최대 {cfg.MAX_KEYWORDS}개): 장학, TOEIC 특강"


def test_tool_db_failure_is_reported_not_raised(fake_db, monkeypatch):
    def boom(user_id):
        raise RuntimeError("locked")
    monkeypatch.setattr(sys.modules["db.profile"], "list_user_interest_ids", boom)
    assert keyword_tools.list_keywords(CTX) == (keyword_tools.NOTICE_FAILED, None)


# --- 화면 API ---------------------------------------------------------------------
def make_app():
    app = Flask(__name__)
    app.config.update(SECRET_KEY="test", TESTING=True)
    register_error_handlers(app)
    app.register_blueprint(keywords_api.bp)
    app.register_blueprint(boards_api.bp)
    return app


@pytest.fixture
def client(fake_db):
    c = make_app().test_client()
    with c.session_transaction() as sess:
        sess[guards.SESSION_KEY] = 1
    return c


@pytest.mark.parametrize("method, path", [("get", "/api/me/keywords"), ("delete", "/api/me/keywords/custom/1"),
                                          ("get", "/api/me/boards"), ("put", "/api/me/boards")])
def test_api_requires_login(fake_db, method, path):
    res = getattr(make_app().test_client(), method)(path, json={"board_ids": [1]})
    assert res.status_code == 401 and res.get_json()["code"] == "UNAUTHORIZED"


def test_api_keywords_list_and_delete(client):
    res = client.get("/api/me/keywords")
    assert res.get_json() == {"max_count": cfg.MAX_KEYWORDS, "items": [
        {"source": "interest", "id": 1, "keyword": "장학"}, {"source": "interest", "id": 2, "keyword": "인턴"},
        {"source": "custom", "id": 1, "keyword": "TOEIC 특강"}]}
    assert client.delete("/api/me/keywords/custom/1").status_code == 204
    assert client.delete("/api/me/keywords/interest/1").status_code == 204
    assert [i["keyword"] for i in client.get("/api/me/keywords").get_json()["items"]] == ["인턴"]
    for path in ("/api/me/keywords/custom/1", "/api/me/keywords/other/2"):
        res = client.delete(path)
        assert res.status_code == 404 and res.get_json()["code"] == "NOT_FOUND"


def test_api_boards(client, fake_db):
    assert client.get("/api/boards").get_json()["items"][:2] == [
        {"board_id": 1, "name": "학교 공지", "scope": "school"},
        {"board_id": 12, "name": "소프트웨어융합대학 공지", "scope": "faculty"}]
    assert client.get("/api/me/boards").get_json() == {"board_ids": [1, 12, 58], "is_default": True}
    assert client.put("/api/me/boards", json={"board_ids": [1, 53, 53]}).get_json() == {"board_ids": [1, 53]}
    assert client.get("/api/me/boards").get_json() == {"board_ids": [1, 53], "is_default": False}
    for bad in ({"board_ids": []}, {"board_ids": [999]}, {"board_ids": [True]}, {"board_ids": "1"}, {}):
        res = client.put("/api/me/boards", json=bad)
        assert res.status_code == 422 and res.get_json()["code"] == "INVALID_REQUEST"
    assert fake_db.user_boards[1] == [1, 53]


def test_major_student_gets_parent_and_own_major_board_only():
    boards = [SCHOOL, FACULTY,
              Board(59, "글로벌융합학부", "https://sco.skku.edu/a.do", "sco.skku.edu", "skku_cms", dept_id=51),
              Board(60, "데이터사이언스", "https://sco.skku.edu/d.do", "sco.skku.edu", "skku_cms", dept_id=73),
              Board(62, "컬처앤테크", "https://sco.skku.edu/c.do", "sco.skku.edu", "skku_cms", dept_id=75)]
    assert board_service.default_board_ids(boards, 73, 11) == [1, 12, 59, 60]
    assert board_service.default_board_ids(boards, 75, 11) == [1, 12, 59, 62]
    assert board_service.default_board_ids(boards, 50, 11) == [1, 12]
    user = {"board_ids": [], "dept_id": 73, "faculty_id": 11}
    assert [b.board_id for b in boards if board_service.is_subscribed(b, user)] == [1, 12, 59, 60]
    assert cfg.MAJOR_PARENT_DEPT[77] == cfg.MAJOR_PARENT_DEPT[78] == 70


def test_load_alert_users_adds_faculty_and_saved_boards(fake_db):
    fake_db.user_boards[2] = [53]
    fake_db.keywords[2] = [{"keyword_id": 9, "keyword": "인턴", "keyword_norm": "인턴", "created_at": "t"}]
    users = {u["user_id"]: u for u in board_service.load_alert_users()}
    assert users[1]["faculty_id"] == 11 and users[1]["board_ids"] == []
    assert users[2]["board_ids"] == [53] and users[2]["email"] == "u2@skku.edu"


# --- 매칭과 메일 -------------------------------------------------------------------
def alert_user(uid, keywords, board_ids=(), dept_id=50, faculty_id=11):
    return {"user_id": uid, "email": f"u{uid}@skku.edu", "dept_id": dept_id, "faculty_id": faculty_id,
            "board_ids": list(board_ids), "keywords": [{"keyword": k} for k in keywords]}


def test_match_keywords():
    p = post("2학기 교내 장학금 신청 안내", "TOEIC 성적표 제출")
    assert notice_alert.match_keywords(p, ["교내 장학", "toeic", "인턴", "TOEIC"]) == ["교내 장학", "toeic"]
    assert notice_alert.match_keywords(post(category="채용/모집", title="t"), [{"keyword": "채용"}]) == ["채용"]


def test_find_matches_uses_subscriptions_and_defaults():
    users = [alert_user(1, ["장학"]),                                  # 저장 안 함 → 기본(학교+소융대+소프트웨어학과)
             alert_user(2, ["장학"], dept_id=46, faculty_id=10),       # 다른 학과 → 기본값에 58번 없음
             alert_user(3, ["장학"], board_ids=[53]),                  # 저장한 게시판만
             alert_user(4, ["인턴"])]                                  # 키워드 불일치
    matches = notice_alert.find_matches(DEPT, [post()], users)
    assert [(m.user_id, m.matched_keywords) for m in matches] == [(1, ["장학"])]
    assert [m.user_id for m in notice_alert.find_matches(SCHOOL, [post()], users)] == [1, 2]


def test_build_mail_has_title_and_link():
    subject, body = notice_alert.build_mail("소프트웨어학과 공지", post(), ["장학"])
    assert subject == f"{cfg.MAIL_SUBJECT_PREFIX} [장학] 교내 장학금 신청 안내"
    assert "https://sw.skku.edu/v?articleNo=100" in body and "관심 키워드(장학)" in body


@pytest.mark.parametrize("outcomes, ok, attempts", [
    ([notice_mail.SendResult(False, False, "timeout"), notice_mail.SendResult(True)], True, 2),
    ([notice_mail.SendResult(False, False, "down")], False, 3),
    ([notice_mail.SendResult(False, True, "no such user")], False, 1),
])
def test_send_with_retry(monkeypatch, outcomes, ok, attempts):
    calls = []
    monkeypatch.setattr(notice_mail, "send_mail",
                        lambda to, s, t: calls.append(to) or outcomes[min(len(calls), len(outcomes)) - 1])
    assert notice_alert.send_with_retry("a@skku.edu", "s", "b").ok is ok and len(calls) == attempts


def test_send_matches_sends_same_notice_once(monkeypatch):
    sent = []
    monkeypatch.setattr(notice_mail, "send_mail", lambda to, s, t: sent.append(to) or notice_mail.SendResult(True))
    state = NoticeState.load()
    m = notice_alert.Match(1, "u1@skku.edu", post(body="신청서"), ["장학"])
    assert notice_alert.send_matches(DEPT, [m], state, TODAY) == {"sent": 1, "failed": 0, "duplicate": 0}
    same_elsewhere = notice_alert.Match(1, "u1@skku.edu", post(body="신청서", no=7), ["장학"])
    assert notice_alert.send_matches(FACULTY, [same_elsewhere], state, TODAY)["duplicate"] == 1
    other_body = notice_alert.Match(1, "u1@skku.edu", post(body="다른 내용", no=9), ["장학"])
    assert notice_alert.send_matches(SCHOOL, [other_body], state, TODAY)["sent"] == 1
    assert sent == ["u1@skku.edu"] * 2
    monkeypatch.setattr(notice_mail, "send_mail", lambda to, s, t: notice_mail.SendResult(False, False, "down"))
    failed = notice_alert.Match(2, "u2@skku.edu", post(), ["장학"])
    assert notice_alert.send_matches(DEPT, [failed], state, TODAY)["failed"] == 1
    assert not state.was_sent(2, notice_alert.notice_key(failed.post))     # 실패는 보낸 것으로 치지 않는다
    assert notice_alert.send_matches(DEPT, [notice_alert.Match(3, None, post(), ["장학"])], state, TODAY)["failed"] == 1


def test_send_mail_uses_shared_smtp_settings(monkeypatch):
    for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM"):
        monkeypatch.delenv(k, raising=False)
    result = notice_mail.send_mail("a@skku.edu", "s", "b")
    assert not result.ok and result.permanent and "SMTP_HOST" in result.error   # 설정 없음은 재시도 안 함
    sent = []

    class FakeSMTP:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def login(self, user, password):
            sent.append(("login", user))

        def send_message(self, msg):
            sent.append(("send", msg["To"], msg["From"], msg["Subject"]))
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_USER", "bot@skku.edu")
    monkeypatch.setenv("SMTP_PASSWORD", "pw")
    monkeypatch.setattr(notice_mail, "_connect", lambda host, port: FakeSMTP())
    assert notice_mail.send_mail("a@skku.edu", "제목", "본문").ok
    assert sent == [("login", "bot@skku.edu"), ("send", "a@skku.edu", "bot@skku.edu", "제목")]  # FROM 없으면 USER


# --- 배치 ------------------------------------------------------------------------
def batch_source():
    return FakeSource([[ref(900, "휴강 안내", True, category=""), ref(102, "인턴 채용 설명회", category=""),
                        ref(101, "교내 장학금 신청"), ref(100, "old")]],
                      bodies={"인턴 채용 설명회": "장학 재단 후원"})


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(notice_mail, "send_mail", lambda to, s, t: sent.append((to, s)) or notice_mail.SendResult(True))
    return sent


def only_board_58(fake_db):
    for bid in list(fake_db.boards):
        if bid != 58:
            fake_db.boards[bid]["is_active"] = 0


def test_run_cycle_hands_off_alerts_and_moves_cursor(fake_db, mails, monkeypatch, local_files):
    only_board_58(fake_db)
    fake_db.boards[58]["last_article_no"] = 100
    monkeypatch.setattr(collector, "WebBoardSource", lambda b: batch_source())
    run_notice_batch.run_cycle()
    # 사용자 1(장학·인턴, 기본 구독): 101(장학), 102(인턴) 2건. 휴강 안내는 키워드 없음. 사용자 2는 키워드 없음
    assert sorted(to for to, _ in mails) == ["u1@skku.edu"] * 2
    handed = inbox_messages(local_files)
    assert [(m["boardId"], m["noticeId"], m["title"]) for m in handed] == [
        (58, "101", "교내 장학금 신청"), (58, "102", "인턴 채용 설명회"), (58, "900", "휴강 안내")]
    assert handed[0]["content"] == "교내 장학금 신청" and handed[1]["content"] == "장학 재단 후원"
    assert fake_db.boards[58]["last_article_no"] == 102
    run = fake_db.runs[-1]
    assert run["status"] == "SUCCESS" and run["counts"]["new_count"] == 3 and run["counts"]["fetched_count"] == 4
    # 다음 주기: 같은 목록이면 넘기기·발송 없음 (고정 공지 900은 '이미 본 글'로 기억)
    mails.clear()
    run_notice_batch.run_cycle()
    assert mails == [] and len(inbox_messages(local_files)) == 3


def test_first_cycle_hands_off_without_alerts(fake_db, mails, monkeypatch, local_files):
    only_board_58(fake_db)
    monkeypatch.setattr(collector, "WebBoardSource", lambda b: batch_source())
    run_notice_batch.run_cycle()
    assert mails == [] and len(inbox_messages(local_files)) == 4 and fake_db.boards[58]["last_article_no"] == 102


def test_delivered_files_are_deleted_and_failed_ones_kept(local_files):
    inbox = local_files / "calendar_inbox"
    a = calendar_handoff.write_messages(DEPT, [{"x": 1}], NOW)
    b = calendar_handoff.write_messages(SCHOOL, [{"x": 2}], NOW)
    assert calendar_handoff.deliver_pending(available=lambda: False) == {"delivered": 0, "left": 2}
    seen = []
    result = calendar_handoff.deliver_pending(worker=lambda p: seen.append(p.name) or p == a, available=lambda: True)
    assert result == {"delivered": 1, "left": 1} and seen == sorted([a.name, b.name])
    assert sorted(f.name for f in inbox.iterdir()) == [b.name]          # 넘긴 파일은 지우고 실패한 것만 남김
    assert calendar_handoff.deliver_pending(worker=lambda p: True, available=lambda: True)["delivered"] == 1
    assert list(inbox.iterdir()) == []


def test_cycle_ends_with_delivery(fake_db, mails, monkeypatch, local_files):
    only_board_58(fake_db)
    monkeypatch.setattr(collector, "WebBoardSource", lambda b: batch_source())
    monkeypatch.setattr(calendar_handoff, "worker_available", lambda: True)
    monkeypatch.setattr(calendar_handoff, "run_worker", lambda p: True)
    run_notice_batch.run_cycle()
    assert list((local_files / "calendar_inbox").iterdir()) == []      # 넘기고 버림


def test_handoff_failure_keeps_cursor_for_retry(fake_db, mails, monkeypatch, local_files):
    only_board_58(fake_db)
    fake_db.boards[58]["last_article_no"] = 100
    monkeypatch.setattr(collector, "WebBoardSource", lambda b: batch_source())

    def broken(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(calendar_handoff, "write_messages", broken)
    run_notice_batch.run_cycle()
    assert fake_db.runs[-1]["status"] == "FAILED" and fake_db.boards[58]["last_article_no"] == 100 and mails == []


def test_run_cycle_isolates_board_failure_and_stops_after_limit(fake_db, mails, monkeypatch):
    processed = []
    fake_db.boards[1]["consecutive_failures"] = cfg.MAX_CONSECUTIVE_FAILURES - 1

    def process(b, users, now, state):
        if b.board_id == 1:
            raise FetchError("down")
        processed.append(b.board_id)
        return {"fetched_count": 0}, b.last_article_no

    monkeypatch.setattr(run_notice_batch, "process_board", process)
    run_notice_batch.run_cycle()
    assert processed == [12, 13, 58, 53]
    assert fake_db.runs[0]["status"] == "FAILED" and "down" in fake_db.runs[0]["error"]
    assert fake_db.boards[1]["is_active"] == 0                       # 연속 실패 한도 → 수집 중단


# --- DB seed 의 게시판 목록 (db/seed/prototype_reference.json) ---------------------------------
def test_seed_boards_have_known_parsers():
    boards = check_board.load_config()
    assert len(boards) == 91
    for b in boards:
        assert b["parser_type"] in parsers._PARSERS, b["name"]
        assert "#" not in b["list_url"]
    by_id = {b["board_id"]: b for b in boards}
    assert not by_id[54]["active"] and not by_id[56]["active"]        # 로그인 필요
    assert not by_id[67]["active"]                                    # 화학공학부: 봇 확인
    assert by_id[89]["dept_id"] == 70                                 # 응용AI융합학부 공용 → 두 전공이 상위 학부로 받음
    assert by_id[46]["list_url"] == "https://cscience.skku.edu/cscience/notice.do"


# --- 사이트 프로필 파서 (gnuboard, nano_board, cal_board, skkumed_asp, wordpress, webflow) ---------
def _pboard(parser_type, list_url):
    return Board(90, "테스트", list_url, urlparse(list_url).hostname, parser_type, faculty_id=1, dept_id=2)


GNU_LIST = """
<table><tbody>
<tr class="bo_notice"><td class="td_num2"><strong class="notice_icon">공지</strong></td>
  <td><a href="./board.php?bo_table=N3&amp;wr_id=50&amp;page=1">[학사] 수강신청 안내</a></td>
  <td class="td_datetime">26-03-02</td></tr>
<tr><td class="td_num2">231</td>
  <td><a href="./board.php?bo_table=N3&amp;wr_id=312&amp;page=1">2026 장학생 모집</a>
      <a href="./download.php?bo_table=N3&amp;wr_id=312&amp;no=0">첨부</a></td>
  <td class="td_datetime">26-11-26</td></tr>
<tr><td class="td_num2">232</td>
  <td><a href="./board.php?bo_table=N3&amp;wr_id=315">인턴 채용</a></td>
  <td class="td_datetime">10:31</td></tr>
</tbody></table>
<a href="./board.php?bo_table=N4&amp;wr_id=999">다른 게시판 글</a>
"""


def test_gnuboard_list_and_detail():
    b = _pboard("gnuboard", "http://bio.skku.edu/bbs/board.php?bo_table=N3")
    assert parsers.list_page_url(b, 2) == "http://bio.skku.edu/bbs/board.php?bo_table=N3&page=2"
    refs = parsers.parse_list(GNU_LIST, b, "http://bio.skku.edu/bbs/board.php?bo_table=N3")
    got = [(r.article_no, r.is_pinned, r.category, r.title, r.posted_at) for r in refs]
    assert got[0] == (50, True, "학사", "수강신청 안내", date(2026, 3, 2))
    assert got[1] == (312, False, "", "2026 장학생 모집", date(2026, 11, 26))
    assert got[2][:2] == (315, False) and got[2][4] is not None        # 시각만 보이면 오늘
    assert len(refs) == 3                                              # 다운로드·다른 게시판 링크 제외
    detail = ('<h2>2026 장학생 모집</h2><section id="bo_v_atc"><div id="bo_v_con"><p>교내 장학 신청</p>'
              '<script>x()</script></div></section><a href="./download.php?bo_table=N3&wr_id=312&no=0">'
              '신청서.hwp</a><nav>장학제도</nav>')
    post = parsers.parse_detail(detail, b, refs[1])
    assert post.body_text == "교내 장학 신청" and post.post_key == "n:312"
    assert post.attachments[0]["name"] == "신청서.hwp"


def test_gnuboard_keeps_extra_query_of_list_url():
    b = _pboard("gnuboard", "https://pharm.skku.edu/bbs/board.php?bo_table=notice&sca=학부")
    url = parsers.list_page_url(b, 3)
    assert "bo_table=notice" in url and "page=3" in url and "sca=" in url


def test_cal_board_pinned_rows_and_paging():
    b = _pboard("cal_board", "https://cal.skku.edu/index.php?hCode=BOARD&bo_idx=17")
    assert parsers.list_page_url(b, 2) == "https://cal.skku.edu/index.php?hCode=BOARD&bo_idx=17&page=list&pg=2"
    page = """<table><tr><th>번호</th><th>제목</th><th>등록일</th></tr>
      <tr><td>공지</td><td>장학</td><td><a href="index.php?page=view&pg=&idx=1300&hCode=BOARD&bo_idx=17">장학금 안내</a></td>
          <td>319</td><td>2026-09-22</td></tr>
      <tr><td>217</td><td>일반</td><td><a href="index.php?page=view&pg=&idx=1310&hCode=BOARD&bo_idx=17">세미나</a></td>
          <td>12</td><td>2026-11-20</td></tr>
      <tr><td>1</td><td><a href="index.php?page=view&idx=5&hCode=BOARD&bo_idx=18">대학원 글</a></td></tr></table>"""
    refs = parsers.parse_list(page, b, b.list_url)
    assert [(r.article_no, r.is_pinned, r.posted_at) for r in refs] == [
        (1300, True, date(2026, 9, 22)), (1310, False, date(2026, 11, 20))]


def test_nano_and_skkumed_links():
    nano = _pboard("nano_board", "https://nano.skku.edu/bbs/board.php?tbl=bbs42")
    page = ('<li><a href="/bbs/board.php?tbl=bbs42&mode=VIEW&num=281&page=1">학사일정</a> 2025-01-22</li>'
            '<li><a href="/bbs/board.php?tbl=teacher&mode=VIEW&num=29">교수</a></li>')
    assert [r.article_no for r in parsers.parse_list(page, nano, nano.list_url)] == [281]
    med = _pboard("skkumed_asp", "https://www.skkumed.ac.kr/community_notice.asp")
    assert parsers.list_page_url(med, 4) == "https://www.skkumed.ac.kr/community_notice.asp?pg=4"
    page = ('<tr><td>4800</td><td><a href="community_notice_w.asp?bcode=nt&number=4800&pg=1">서브인턴십 모집</a></td>'
            '<td>2026-11-20</td></tr>')
    refs = parsers.parse_list(page, med, med.list_url)
    assert [(r.article_no, r.posted_at) for r in refs] == [(4800, date(2026, 11, 20))]
    # 목록에 날짜가 없으면 상세의 제목 뒤 첫 날짜
    ref = PostRef(4801, "https://www.skkumed.ac.kr/community_notice_w.asp?bcode=nt&number=4801", "새 글")
    post = parsers.parse_detail("<p>2020-01-01 사이트 개설</p><h4>새 글</h4><li>2026-11-21 오전 8:25:46</li>",
                                med, ref)
    assert post.posted_at == date(2026, 11, 21)


def test_wordpress_uses_title_hash_and_ignores_sidebar():
    b = _pboard("wordpress", "https://cheme.skku.edu/notice-undergraduate/")
    assert parsers.list_page_url(b, 1) == b.list_url
    assert parsers.list_page_url(b, 2) == "https://cheme.skku.edu/notice-undergraduate/page/2/"
    page = """<header><a href="/2020/01/01/menu-post/">메뉴</a></header><main id="primary">
      <article><a href="https://cheme.skku.edu/2026/04/23/hyechun/"><img></a>
        <h2><a href="https://cheme.skku.edu/2026/04/23/hyechun/">[학부/장학]제42기 혜춘장학회 장학생 추천</a></h2></article>
      <article><h2><a href="/2026/04/22/inkompass/">INKOMPASS 인턴 모집</a></h2></article>
      </main><aside id="secondary"><a href="/2026/04/21/news/">대학원 소식</a></aside>"""
    refs = parsers.parse_list(page, b, b.list_url)
    assert [(r.title, r.is_pinned, r.article_no, r.posted_at) for r in refs] == [
        ("제42기 혜춘장학회 장학생 추천", True, None, date(2026, 4, 23)),
        ("INKOMPASS 인턴 모집", True, None, date(2026, 4, 22))]
    assert refs[0].category == "학부/장학"
    post = parsers.parse_detail('<div class="entry-content"><p>추천 안내</p></div>', b, refs[0])
    assert post.body_text == "추천 안내" and post.post_key.startswith("n:-")


def test_webflow_list():
    b = _pboard("webflow", "https://ott.skku.edu/ftm-skku-edu/notice")
    page = """<div role="list"><div role="listitem"><a href="/yeongsanghaggwa-notice/2026-friedscreen">
      2026 FRIEDSCREEN 기획단원 모집</a><div>프라이드스크린</div><div>2026.03.04.</div></div>
      <div role="listitem"><a href="/yeongsanghaggwa-notice/bonsim">2026학년도 1학기 본심 안내</a>
      <div>2026. 4. 22.</div></div></div><a href="/ftm-skku-edu/notice">NOTICE</a>"""
    refs = parsers.parse_list(page, b, b.list_url)
    assert [(r.title, r.posted_at, r.is_pinned) for r in refs] == [
        ("2026 FRIEDSCREEN 기획단원 모집", date(2026, 3, 4), True),
        ("2026학년도 1학기 본심 안내", date(2026, 4, 22), True)]


# --- 12/04 실제 HTML 로 맞춘 부분 (사이트에서 받은 줄을 줄여 옮김) ---------------------------
def test_integration_board_uses_row_number():
    b = _pboard("skku_integration", "https://liberalarts.skku.edu/liberal/community/under_notice.do")
    assert parsers.list_page_url(b, 1) == (b.list_url + "?mode=list&articleLimit=30&article.offset=0")
    assert parsers.list_page_url(b, 3).endswith("article.offset=60")
    page = """<a href="/liberal/community/under_notice.do" class="active">공지사항</a>
    <ul class="board-list-wrap"><li class=" "><dl class="board-list-content-wrap"><dt class="board-list-content-title ">
      <span class="c-board-list-category" data-board-id="138879">[학사]</span>
      <a href="?mode=view&link=null&amp;viewBoardId=138879&amp;itemId=59BB4AF5EXCBJW&amp;article.offset=0&amp;articleLimit=10"
         title="자세히 보기">[교직] 2026년 2학기 교직적성 검사 안내</a><span class="c-board-list-new">NEW</span></dt>
      <dd class="board-list-content-info"><ul><li>No.998</li><li>교육대학원</li><li>2026-12-02 14:43</li></ul></dd>
    </dl></li></ul>"""
    refs = parsers.parse_list(page, b, parsers.list_page_url(b, 1))
    assert [(r.is_pinned, r.article_no, r.category, r.title, r.posted_at) for r in refs] == [
        (False, 998, "교직", "2026년 2학기 교직적성 검사 안내", date(2026, 12, 2))]


def test_gnuboard_link_wrapping_whole_row_and_month_day_dates():
    b = _pboard("gnuboard", "https://biopharm.skku.edu/bbs/board.php?bo_table=notice")
    page = """<ol class="bo_lst" id="board_list"><li class="notice">
      <a href="https://biopharm.skku.edu/bbs/board.php?bo_table=notice&amp;wr_id=86&amp;page=1" title="내용보기">
      <article class="bo_info"><h2><span class="category notice">공지</span> [학사] 2027학년도 수강신청 일정 안내</h2>
      <p><span class="write">관리자</span> <span class="time">2026-11-12</span></p></article></a></li>
      <li><a href="https://biopharm.skku.edu/bbs/board.php?bo_table=notice&amp;wr_id=90&amp;page=1">
      <article class="bo_info"><h2><span class="category">39</span> 장학생 선정 안내</h2>
      <p><span class="time">2026-12-01</span></p></article></a></li></ol>"""
    refs = parsers.parse_list(page, b, b.list_url)
    assert [(r.article_no, r.is_pinned, r.category, r.title, r.posted_at) for r in refs] == [
        (86, True, "학사", "2027학년도 수강신청 일정 안내", date(2026, 11, 12)),
        (90, False, "", "장학생 선정 안내", date(2026, 12, 1))]
    bio = _pboard("gnuboard", "http://bio.skku.edu/bbs/board.php?bo_table=N3")
    row = ('<tr><td class="text-center"> 108 </td><td><SPAN><a href="http://bio.skku.edu/bbs/board.php?bo_table=N3'
           '&amp;wr_id=115&amp;page=1"> 졸업평가 면제신청서 </a></SPAN></td><td>관리자</td><td>73</td>'
           '<td class="text-center">01-02</td></tr>')
    ref = parsers.parse_list(row, bio, bio.list_url)[0]
    assert (ref.posted_at.month, ref.posted_at.day) == (1, 2) and ref.posted_at <= parsers._kst_today()


def test_webflow_link_wrapping_whole_row():
    b = _pboard("webflow", "https://ott.skku.edu/ftm-skku-edu/notice")
    page = """<div role="listitem" class="collection-item-5 w-dyn-item"><a href="/yeongsanghaggwa-notice/2026-yesim"
      class="link-block-3 w-inline-block"><div class="table-line-copy"><div id="w-node-1" class="text-block-8">51</div>
      <div class="text-block-8">영상학과</div><div class="text-block-8-copy">2026학년도 2학기 예심 결과 안내</div>
      <div class="text-block-8">영상학과</div><div class="text-block-8">2026. 12. 3.</div></div></a></div>
      <div role="listitem"><a href="/yeongsanghaggwa-notice/no-number" class="link-block-3"><div class="text-block-8"></div>
      <div class="text-block-8-copy">번호 없는 글</div><div class="text-block-8">2026.11.30.</div></a></div>"""
    refs = parsers.parse_list(page, b, b.list_url)
    assert [(r.article_no, r.is_pinned, r.title, r.posted_at) for r in refs] == [
        (51, False, "2026학년도 2학기 예심 결과 안내", date(2026, 12, 3)),
        (None, True, "번호 없는 글", date(2026, 11, 30))]           # 번호 칸이 비면 제목으로 기억


def test_skkumed_date_after_number_item():
    b = _pboard("skkumed_asp", "https://www.skkumed.ac.kr/community_notice.asp")
    page = """<li class=" "><dl class="board-list-content-wrap "><dt class="board-list-content-title "> ·
      <a href="community_notice_w.asp?bcode=nt&number=4811&pg=1" title="자세히 보기">2027 동계 탐방행사 안내</a></dt>
      <dd class="board-list-content-info"><ul><li>&nbsp;No.4811 </li><li>의과대학행정실</li><li>2026-12-03</li>
      </ul></dd></dl></li>"""
    assert [(r.article_no, r.posted_at) for r in parsers.parse_list(page, b, b.list_url)] == [
        (4811, date(2026, 12, 3))]


def test_skku_cms_detail_date_when_list_has_none():
    b = Board(5, "화학과", "https://chem.skku.edu/chem/notice.do", "chem.skku.edu", "skku_cms")
    ref = PostRef(229028, "https://chem.skku.edu/chem/notice.do?mode=view&articleNo=229028", "연계과정 신청 안내",
                  "학부")
    page = ('<h3 class="noticeTit "> [학부] 연계과정 신청 안내 </h3><ul class="noticeInfoList">'
            '<li>POSTED DATE : 2026-11-25</li></ul><div class="noticeViewCont"><div class="fr-view"><p>안내</p></div></div>')
    post = parsers.parse_detail(page, b, ref)
    assert post.posted_at == date(2026, 11, 25) and post.body_text == "안내"


def test_truncated_list_title_is_completed_from_detail():
    b = _pboard("cal_board", "https://cal.skku.edu/index.php?hCode=BOARD&bo_idx=17")
    ref = PostRef(1419, "https://cal.skku.edu/index.php?page=view&idx=1419&hCode=BOARD&bo_idx=17",
                  "27학년도 1학기 학부·대학원 연계과정(舊학석사연계과정) �...", posted_at=TODAY)
    page = ('<table class="board_Vtable"><thead><tr><th colspan="3">27학년도 1학기 학부·대학원 연계과정(舊학석사연계과정) '
            '신청 안내</th></tr></thead></table><div class="board_content"><p>신청</p></div>')
    post = parsers.parse_detail(page, b, ref)
    assert post.title == "27학년도 1학기 학부·대학원 연계과정(舊학석사연계과정) 신청 안내"
    assert post.post_key == "n:1419" and post.body_text == "신청"


def test_detail_collects_body_images_for_calendar():
    b = Board(5, "연기예술학과", "https://acting.skku.edu/acting/notice.do", "acting.skku.edu", "skku_cms")
    ref = PostRef(228895, "https://acting.skku.edu/acting/notice.do?mode=view&articleNo=228895", "동계연극제",
                  posted_at=TODAY)
    page = ('<img src="/_res/logo.png"><div class="board-view-content-wrap board-view-txt"><div class="fr-view">'
            '<p><img src="/_res/editor_image/2026/11/a.jpg"><img src="/_res/editor_image/2026/11/a.jpg">'
            '<img src="https://cdn.skku.edu/b.png"></p></div></div>')
    post = parsers.parse_detail(page, b, ref)
    assert post.images == ["https://acting.skku.edu/_res/editor_image/2026/11/a.jpg", "https://cdn.skku.edu/b.png"]
    assert post.to_dict()["images"] == post.images
    gb = _pboard("gnuboard", "https://biopharm.skku.edu/bbs/board.php?bo_table=notice")
    page = '<div id="bo_v_con"><a href="x"><img src="https://biopharm.skku.edu/data/editor/t.png"/></a></div>'
    assert parsers.parse_detail(page, gb, ref).images == ["https://biopharm.skku.edu/data/editor/t.png"]


def test_batch_board_filter(fake_db, monkeypatch):
    processed = []
    monkeypatch.setattr(run_notice_batch, "process_board",
                        lambda b, users, now, state: processed.append(b.board_id) or ({}, b.last_article_no))
    run_notice_batch.run_cycle({1, 58})
    assert processed == [1, 58]
    assert run_notice_batch._board_ids(["x", "--once", "--boards", "1", "58"]) == {1, 58}
    assert run_notice_batch._board_ids(["x", "--boards", "3", "--once"]) == {3}
    assert run_notice_batch._board_ids(["x", "--once"]) is None


def test_hakbu_board_is_college_of_hakbu_faculty():
    """학부대학(단과대학 1) 공지는 계열 학생에게만 기본, 통합공지(2)는 모든 학생에게 기본."""
    rows = json.loads((BACKEND / "db/seed/prototype_reference.json").read_text(encoding="utf-8"))["boards"]
    boards = [Board.from_row(r) for r in rows if r["board_id"] in (1, 2, 3, 57)]
    assert board_service.default_board_ids(boards, 4, 1) == [1, 2, 3]        # 공학계열 (학부대학)
    assert board_service.default_board_ids(boards, 50, 11) == [1, 2, 57]     # 소프트웨어학과 (소프트웨어융합대학)
