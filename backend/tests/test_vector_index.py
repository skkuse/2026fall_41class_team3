"""vector_index: 가짜 임베딩 + 메모리 Chroma로 구축·검색·재구축 확인 (API 키 불필요)."""
import base64
import os
import uuid

import chromadb
import pytest

os.environ.setdefault("DB_SECRET_KEY", base64.b64encode(b"k" * 32).decode())

from db import configure, init_db, make_engine, seed_data, vector_index as vi  # noqa: E402
from db import regulations as rg, search  # noqa: E402


class FakeEmbeddings:
    """글자 빈도 벡터. 같은 글자가 많이 겹칠수록 가깝다."""
    DIM = 256

    def _vec(self, text):
        v = [0.0] * self.DIM
        for ch in text:
            v[ord(ch) % self.DIM] += 1.0
        return v

    def embed_documents(self, texts):
        return [self._vec(t) for t in texts]

    def embed_query(self, text):
        return self._vec(text)


@pytest.fixture(autouse=True)
def db(tmp_path):
    engine = make_engine(str(tmp_path / "t.db"))
    init_db(engine)
    configure(engine)
    seed_data.load_reference()
    client = chromadb.EphemeralClient(settings=chromadb.Settings(allow_reset=True))
    client.reset()                                   # 메모리 Chroma는 프로세스 안에서 공유됨
    vi.set_client(client)
    yield engine
    vi.set_client(None)


def _regs():
    rid = rg.upsert_regulation("학칙" + uuid.uuid4().hex[:4])
    rg.add_regulation_version(rid, "제정", "2026-03-01", "https://law/1",
                              articles=[{"article_no": 25, "title": "휴학", "content": "휴학은 수업일수 1/4 전까지 신청한다."},
                                        {"article_no": 30, "title": "군휴학", "content": "군휴학은 입대 시 언제든 가능하다."},
                                        {"article_no": 40, "title": "장학", "content": "성적 장학금은 직전 학기 성적으로 정한다."}])


def test_fallback_without_index():
    _regs()
    search.rebuild_pending()
    assert vi.search_documents("장학금", k=1)[0]["title"].endswith("(장학)")   # 색인 없으면 키워드 검색


def test_build_and_search():
    _regs()
    emb = FakeEmbeddings()
    info = vi.build_index(embeddings=emb, model="fake")
    assert info["chunk_count"] == 3 and info["dimension"] == FakeEmbeddings.DIM
    hits = vi.search_documents("성적 장학금", k=2, embeddings=emb)
    assert len(hits) == 2 and "장학" in hits[0]["text"] and hits[0]["score"] >= hits[1]["score"]
    assert vi.search_documents("장학", filters={"doc_type": "별표"}, embeddings=emb) == []


def test_rebuild_replaces_collection():
    _regs()
    emb = FakeEmbeddings()
    first = vi.build_index(embeddings=emb, model="fake")
    second = vi.build_index(embeddings=emb, model="fake")
    names = [c.name if hasattr(c, "name") else c for c in vi.get_client().list_collections()]
    assert second["name"] in names and first["name"] not in names
    assert search.get_active_index()["name"] == second["name"]


def test_empty_db_raises():
    with pytest.raises(ValueError):
        vi.build_index(embeddings=FakeEmbeddings(), model="fake")
    assert vi.get_client().list_collections() == []                  # 실패하면 만든 컬렉션도 지움
