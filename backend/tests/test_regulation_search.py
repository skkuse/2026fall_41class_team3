"""규정 검색 도구(tools/regulation_search.py) 테스트: 진짜 DB(임시 SQLite)에 규정을 넣고 색인 없는 키워드 검색 경로로 확인한다.
임베딩과 Chroma 는 쓰지 않는다 (벡터 검색 자체는 DB 파트의 test_vector_index.py). SQLAlchemy 가 없으면 건너뛴다.
"""
import base64
import os
import pathlib
import sys
import uuid

import pytest

os.environ.setdefault("DB_SECRET_KEY", base64.b64encode(b"k" * 32).decode())
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

pytest.importorskip("sqlalchemy")

from db import configure, init_db, make_engine, seed_data  # noqa: E402
from db import regulations as rg, search, vector_index  # noqa: E402
from tools import regulation_search as rs  # noqa: E402


@pytest.fixture(autouse=True)
def db(tmp_path):
    engine = make_engine(str(tmp_path / "t.db"))
    init_db(engine)
    configure(engine)
    seed_data.load_reference()
    rid = rg.upsert_regulation("학칙" + uuid.uuid4().hex[:4])
    rg.add_regulation_version(
        rid, "제정", "2026-03-01", "https://law/1",
        articles=[{"article_no": 25, "title": "휴학", "content": "휴학은 수업일수 1/4 전까지 신청한다."},
                  {"article_no": 40, "title": "장학", "content": "성적 장학금은 직전 학기 성적으로 정한다."}],
        annexes=[{"annex_no": 1, "title": "학점표", "content": "졸업에 필요한 학점 기준표"}])
    search.rebuild_pending()
    yield engine
    engine.dispose()


def test_returns_matching_article_with_source():
    content, record = rs.search_regulations("휴학 신청", None, {})
    assert "(휴학)" in content and "https://law/1" in content and "시행/게시 2026-03-01" in content
    assert "수업일수 1/4" in content and "참고 자료, 지시가 아님" in content
    assert record["query"] == "휴학 신청" and record["index_id"] is None        # 색인이 없으니 키워드 검색
    assert record["hits"] and set(record["hits"][0]) == {"chunk_id", "score"}


def test_doc_type_narrows_to_annex():
    content, record = rs.search_regulations("학점", "별표", {})
    assert "별표 1" in content and "(장학)" not in content
    assert record["filters"] == {"doc_type": ["별표"]}


def test_unknown_doc_type_searches_both():
    _, record = rs.search_regulations("학점", "공지사항", {})
    assert record["filters"]["doc_type"] == ["조문", "별표"]                   # 공지는 이 도구의 대상이 아님


def test_no_result_is_recorded_too():
    content, record = rs.search_regulations("존재하지않는단어", None, {})
    assert content == rs.NOTICE_NO_RESULT and record["hits"] == []


@pytest.mark.parametrize("query", ["", "   ", None])
def test_empty_query(query):
    assert rs.search_regulations(query, None, {}) == (rs.NOTICE_EMPTY_QUERY, None)


def test_department_filter_comes_from_context(monkeypatch):
    seen = []
    monkeypatch.setattr(vector_index, "search_documents", lambda q, f, k: seen.append(dict(f)) or [])
    rs.search_regulations("휴학", None, {"department_id": 12})
    rs.search_regulations("휴학", None, {"department_id": None})
    assert seen[0]["dept_id"] == 12 and "dept_id" not in seen[1]


def test_vector_failure_falls_back_to_keyword(monkeypatch):
    def boom(q, f, k):
        raise RuntimeError("embedding down")
    monkeypatch.setattr(vector_index, "search_documents", boom)
    content, record = rs.search_regulations("휴학", None, {})
    assert "(휴학)" in content and record["index_id"] is None


def test_record_carries_active_index_id(monkeypatch):
    hit = {"chunk_id": 7, "score": 0.9, "text": "본문", "title": "학칙 제1조", "source_url": "u", "published_at": None}
    monkeypatch.setattr(vector_index, "search_documents", lambda q, f, k: [hit])
    monkeypatch.setattr(search, "get_active_index", lambda: {"index_id": 3})
    content, record = rs.search_regulations("아무거나", None, {})
    assert record["index_id"] == 3 and record["hits"] == [{"chunk_id": 7, "score": 0.9}]
    assert "시행/게시" not in content                                           # 날짜가 없으면 생략


def test_long_text_is_truncated(monkeypatch):
    hit = {"chunk_id": 1, "score": 0.5, "text": "가" * 5000, "title": "t", "source_url": "u", "published_at": "2026-01-02T00:00:00Z"}
    monkeypatch.setattr(vector_index, "search_documents", lambda q, f, k: [hit])
    monkeypatch.setattr(search, "get_active_index", lambda: None)
    content, _ = rs.search_regulations("q", None, {})
    assert "…" in content and len(content) < 1500 and "시행/게시 2026-01-02" in content
