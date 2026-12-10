"""적재 스크립트(scripts/load_regulations, load_notices) 파서와 적재 테스트. 네트워크 없이 작은 HTML로 확인한다."""
import base64
import os

import pytest

os.environ.setdefault("DB_SECRET_KEY", base64.b64encode(b"k" * 32).decode())
pytest.importorskip("sqlalchemy")

from db import configure, init_db, make_engine, notices, regulations, search, seed_data  # noqa: E402
from scripts import load_notices as ln, load_regulations as lr  # noqa: E402

RULE_PAGE = """
<th>성균관대학교 학칙 <span class="date">(제) 개정일 : 2026.08.31</span></th>
<div class="viewWrap"><div class="fr-view">
<p><strong>제 1 장 &nbsp;총 &nbsp;칙</strong></p>
<p><strong>제1조(목적)</strong> 이 학칙은 목적을 정한다.</p>
<p><strong>제 1 절 &nbsp;입학</strong></p>
<p><strong>제2조의2(정의)</strong> ① 첫째 항.</p><p>② 둘째 항.</p>
<div><table><tr><td><p>칸1</p></td><td><p>칸2</p></td></tr></table></div>
<p>제1조에 따라 이 줄은 앞 조문에 붙는다.</p>
<p><strong>제3조</strong> 삭제 &lt;2020.3.1&gt;</p>
<p><strong>부 칙</strong></p><p>이 학칙은 2026년 8월 31일부터 시행한다.</p>
</div></div>
"""

LIST_A = """
<dl class="board-list-content-wrap "><dt class="board-list-content-title">
<span class="c-board-list-category">[학사]</span>
<a href="?mode=view&amp;articleNo=101&amp;article.offset=0&amp;articleLimit=10" title="자세히 보기"> 수강신청 안내 </a>
</dt><dd><ul><li>공지</li><li>2026-12-01</li></ul></dd></dl>
<dl class="board-list-content-wrap "><dt><a href="?mode=view&amp;articleNo=101&amp;article.offset=0">수강신청 안내</a></dt>
<dd><ul><li>2026-12-01</li></ul></dd></dl>
"""

LIST_B = """
<dl class="board-list-content-wrap"><dt class="board-list-content-title ">
<span class="c-board-list-category" data-board-id="1">  [장학]  </span>
<a href="?mode=view&link=null&amp;viewBoardId=1&amp;itemId=ABC&amp;article.offset=0&amp;articleLimit=3">장학금 신청</a>
</dt><dd><ul><li> No.415 </li><li>2026-12-04 15:58</li></ul></dd></dl>
"""

VIEW_A = """
<em class="ellipsis">[학사] 수강신청 안내</em>
<ul class="filedown_list"><li><a class="ellipsis" href="?mode=download&amp;articleNo=101&amp;attachNo=9">안내문.pdf</a></li></ul>
<dl class="board-write-box board-write-box-v03"><dt>게시글 내용</dt><dd><pre class="pre">신청 기간: 12. 9.(수)까지

문의: 학사팀</pre></dd></dl>
"""

VIEW_B = """
<div class="board-view-title-wrap"><h4><span class="c-board-view-category">[장학]</span> 장학금 신청 </h4></div>
<ul class="board-view-file-wrap"><li><a class="file-down-btn" href="https://portal/f?id=1">양식.hwp</a></li></ul>
<div class="board-view-content-wrap board-view-txt"><p>마감 12월 10일</p><div><p>문의 사무실</p></div></div>
"""


@pytest.fixture
def db(tmp_path):
    engine = make_engine(str(tmp_path / "t.db"))
    init_db(engine)
    configure(engine)
    seed_data.load_reference()
    yield engine
    engine.dispose()


def test_parse_rule_page():
    d = lr.parse_rule_page(RULE_PAGE)
    assert d["effective_from"] == "2026-08-31"
    arts = {(a["article_no"], a["branch_no"]): a for a in d["articles"]}
    assert set(arts) == {(1, 0), (2, 2), (3, 0)}
    assert arts[(1, 0)]["title"] == "목적" and arts[(1, 0)]["chapter"] == "제 1 장 총 칙"
    a2 = arts[(2, 2)]
    assert a2["chapter"] == "제 1 장 총 칙 > 제 1 절 입학"           # 절은 장 아래로
    assert "② 둘째 항." in a2["content"] and "칸1 | 칸2" in a2["content"]
    assert "제1조에 따라" in a2["content"]                             # 본문 줄은 새 조문이 아님
    assert arts[(3, 0)]["title"] is None and arts[(3, 0)]["content"].startswith("제3조 삭제")
    assert len(d["addenda"]) == 1 and "시행한다" in d["addenda"][0]["content"]


def test_load_regulations_is_idempotent(db):
    sample = {"name": "학칙", "part": None, "source_url": "https://r/1", **lr.parse_rule_page(RULE_PAGE)}
    first = lr.load([sample])
    assert first["added"] == ["학칙"] and first["new_chunks"] >= 3
    assert lr.load([sample]) == {"added": [], "skipped": ["학칙"], "new_chunks": 0}
    assert regulations.get_article("학칙", 2, 2)["label"] == "학칙 제2조의2(정의)"
    assert search.search("둘째 항", {"doc_type": ["조문"]}, 3)[0]["title"] == "학칙 제2조의2(정의)"


def test_parse_list_both_formats():
    a = ln.parse_list(LIST_A)
    assert len(a) == 1                                                   # 상단 고정 중복은 한 번만
    assert a[0] == {"article_no": 101, "title": "수강신청 안내", "category": "학사",
                    "posted_at": "2026-12-01", "href": "?mode=view&articleNo=101"}
    b = ln.parse_list(LIST_B)
    assert b[0]["article_no"] == 415 and b[0]["category"] == "장학"
    assert b[0]["href"] == "?mode=view&viewBoardId=1&itemId=ABC" and b[0]["posted_at"] == "2026-12-04"


def test_parse_view_both_formats():
    a = ln.parse_view(VIEW_A, "https://x.skku.edu/n.do")
    assert a["title"] == "[학사] 수강신청 안내" and "문의: 학사팀" in a["body"]
    assert a["attachments"] == [{"name": "안내문.pdf",
                                 "url": "https://x.skku.edu/n.do?mode=download&articleNo=101&attachNo=9"}]
    b = ln.parse_view(VIEW_B, "https://y.skku.edu/n.do")
    assert b["title"] == "장학금 신청" and b["body"] == "마감 12월 10일\n문의 사무실"
    assert b["attachments"][0]["url"] == "https://portal/f?id=1"


def test_crawl_board_new_skip_and_shared(db, monkeypatch):
    pages = {"list": LIST_A, "view": VIEW_A}
    monkeypatch.setattr(ln, "fetch", lambda url, params=None: pages["list" if params else "view"])
    monkeypatch.setattr(ln, "PAUSE_SEC", 0)
    boards = {b["board_id"]: b for b in notices.list_active_boards()}
    school, dept = boards[1], next(b for b in boards.values() if b["scope"] == "DEPT")

    assert ln.crawl_board(school, 5, "c1", None)["new_count"] == 1
    assert ln.crawl_board(school, 5, "c2", None)["skipped_count"] == 1          # 같은 글, 같은 내용
    c = ln.crawl_board(dept, 5, "c3", None)                                    # 다른 게시판의 같은 공지
    assert c["new_count"] == 0 and c["skipped_count"] == 1
    rows, total = notices.list_visible_notices(dept_id=dept["dept_id"])
    assert total == 1
    n = notices.get_notice(rows[0]["notice_id"])
    assert {(p["board_id"], p["article_no"]) for p in n["postings"]} == {(1, 101), (dept["board_id"], 101)}
    assert notices.find_posting(1, 101)["posting_id"]

    pages["view"] = VIEW_A.replace("학사팀", "교무팀")                         # 원문 수정
    assert ln.crawl_board(school, 5, "c4", None)["updated_count"] == 1
    assert "교무팀" in notices.get_notice(rows[0]["notice_id"])["body"]


def test_crawl_board_failure_is_recorded(db, monkeypatch):
    monkeypatch.setattr(ln, "fetch", lambda url, params=None: "<html>다른 형식</html>")
    board = notices.list_active_boards()[0]
    c = ln.crawl_board(board, 5, "c1", None)
    assert "지원하지 않는 게시판 형식" in c["error"]


def test_index_built_only_with_api_key(db, monkeypatch):
    from db import vector_index
    calls = []
    monkeypatch.setattr(vector_index, "build_index", lambda: calls.append(1) or {"index_id": 1})
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert "건너뜀" in lr.maybe_build_index(["학칙"]) and calls == []
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert "index_id" in lr.maybe_build_index(["학칙"]) and calls == [1]
    monkeypatch.setattr(search, "get_active_index", lambda: {"index_id": 1})
    assert "기존 색인 유지" in lr.maybe_build_index([]) and calls == [1]       # 새 규정 없으면 다시 안 만듦
