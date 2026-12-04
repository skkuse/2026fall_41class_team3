"""벡터 색인(Chroma) 구축과 Agent 문서 검색. 다른 파트는 아래 두 함수만 부르면 된다.

- build_index(): 청킹 -> 임베딩 -> Chroma 새 컬렉션 -> 활성화까지 한 번에. 문서가 바뀌면 다시 부른다 (전체 재구축).
- search_documents(query, filters, k): Agent 문서 검색. 활성 색인이 없으면 SQLite 키워드 검색으로 대신한다.

Chroma 위치: 환경변수 CHROMA_HOST가 있으면 서버 모드(HttpClient, CHROMA_PORT 기본 8000),
없으면 CHROMA_PATH(기본 data/chroma) 폴더에 파일로 저장.
임베딩: 기본은 langchain-openai OpenAIEmbeddings (EMBEDDING_MODEL, 기본 text-embedding-3-small, OPENAI_API_KEY 필요).
다른 모델이나 테스트는 embed_documents()/embed_query()가 있는 객체를 embeddings=로 넘긴다.
Chroma에는 chunk_id·임베딩·메타데이터만 넣고, 청크 텍스트는 SQLite에서 붙인다 (search.search가 처리).
"""
import os
from datetime import datetime
from functools import lru_cache

from . import search as _search

DEFAULT_MODEL = "text-embedding-3-small"
BATCH = 100

_client = None


def get_client():
    global _client
    if _client is None:
        import chromadb
        host = os.environ.get("CHROMA_HOST")
        if host:
            _client = chromadb.HttpClient(host=host, port=int(os.environ.get("CHROMA_PORT", "8000")))
        else:
            _client = chromadb.PersistentClient(path=os.environ.get("CHROMA_PATH", "data/chroma"))
    return _client


def set_client(client) -> None:
    """테스트나 다른 Chroma 클라이언트를 쓸 때."""
    global _client
    _client = client


@lru_cache(maxsize=4)
def default_embeddings(model: str):
    from langchain_openai import OpenAIEmbeddings
    return OpenAIEmbeddings(model=model)


def build_index(embeddings=None, model: str | None = None) -> dict:
    """청크 없는 문서를 청킹하고, 전체 청크를 새 컬렉션에 넣은 뒤 그것을 활성 색인으로 바꾼다.
    이전 컬렉션은 지운다. 반환: {index_id, name, chunk_count, dimension}"""
    model = model or os.environ.get("EMBEDDING_MODEL", DEFAULT_MODEL)
    emb = embeddings or default_embeddings(model)
    client = get_client()

    _search.rebuild_pending()
    name = "chunks-" + datetime.now().strftime("%Y%m%d%H%M%S%f")
    col = client.create_collection(name, configuration={"hnsw": {"space": "cosine"}})
    count, dim, after = 0, None, 0
    try:
        while batch := _search.chunks_for_indexing(after_chunk_id=after, limit=BATCH):
            vecs = emb.embed_documents([c["text"] for c in batch])
            col.add(ids=[str(c["chunk_id"]) for c in batch], embeddings=vecs,
                    metadatas=[c["metadata"] for c in batch])
            dim = dim or len(vecs[0])
            count += len(batch)
            after = batch[-1]["chunk_id"]
        if count == 0:
            raise ValueError("색인할 청크가 없음 (document 행이 있는지 확인)")
    except Exception:
        client.delete_collection(name)
        raise

    old = _search.get_active_index()
    index_id = _search.create_index_config(name, model, dim)
    _search.activate_index(index_id, count)
    _search.clear_tombstones(_search.pending_tombstones())   # 전체 재구축이라 지울 대기열은 필요 없음
    if old is not None:
        try:
            client.delete_collection(old["name"])
        except Exception:
            pass                                             # 이미 없으면 무시
    return {"index_id": index_id, "name": name, "chunk_count": count, "dimension": dim}


def search_documents(query: str, filters: dict | None = None, k: int = 5, embeddings=None) -> list[dict]:
    """Agent 문서 검색. 반환은 search.search와 같음:
    [{chunk_id, score, text, doc_id, doc_type, title, source_url, trust_level, published_at, dept_id}]
    score는 cosine 유사도 (클수록 가까움). filters 키: doc_type, trust_level, dept_id, campus,
    published_from, published_to ('YYYY-MM-DD')."""
    idx = _search.get_active_index()
    if idx is None:
        return _search.search(query, filters, k)
    emb = embeddings or default_embeddings(idx["embedding_model"])
    col = get_client().get_collection(idx["name"])

    def vector_search(q: str, where: dict, n: int) -> list[tuple[int, float]]:
        r = col.query(query_embeddings=[emb.embed_query(q)], n_results=n, where=where or None)
        return [(int(i), 1 - d) for i, d in zip(r["ids"][0], r["distances"][0])]

    return _search.search(query, filters, k, vector_search=vector_search)
