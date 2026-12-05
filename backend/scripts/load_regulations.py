"""규정 샘플 수집·적재 (규정 질의 tool용).

샘플: 학교 규정집(www.skku.edu/state/current/current_rulebook.do)의 현행 규정 본문.
      지금은 성균관대학교 학칙, 학칙시행세칙 두 개. 별표는 본문 페이지에 없고 PDF 첨부라 넣지 않았다.

사용 (backend/에서):
    python -m scripts.load_regulations             # seed JSON을 DB에 적재 + 청킹 (+ 벡터 색인, 아래)
    python -m scripts.load_regulations --fetch     # 사이트에서 다시 받아 seed JSON을 갱신하고 적재

- 같은 규정에 같은 시행일 버전이 이미 있으면 건너뛴다 (여러 번 돌려도 됨).
- 벡터 색인은 OPENAI_API_KEY(환경변수 또는 .env)가 있으면 자동으로 만들고, 없으면 건너뛴다.
  새 규정이 없고 색인이 이미 있으면 다시 만들지 않는다.
- 사이트에 새 개정이 올라오면 --fetch로 받으면 새 버전으로 들어가고 이전 버전은 effective_to가 닫힌다.
"""
import argparse
import json
import os
import re
from pathlib import Path

from db import get_engine, init_db, regulations, search

from ._html import div_inner, fetch, to_text

RULEBOOK_URL = "https://www.skku.edu/state/current/current_rulebook.do"
SEED = Path(__file__).resolve().parents[1] / "db" / "seed" / "regulations_sample.json"

# (규정 이름, 규정집 분류 코드 srRuleCd1, srRuleCd2, 편)
RULES = [
    ("성균관대학교 학칙", 747, 880, "제2편 헌장/학칙/행동강령"),
    ("성균관대학교 학칙시행세칙", 747, 2790, "제2편 헌장/학칙/행동강령"),
]

RE_CHAPTER = re.compile(r"^제\s*\d+\s*(장|절|관)(의\s*\d+)?\s")
RE_ARTICLE = re.compile(r"^제\s*(\d+)\s*조(?:의\s*(\d+))?\s*(?:\(([^)]*)\))?\s*(.*)$")
RE_ADDENDUM = re.compile(r"^부\s*칙")
RE_DATE = re.compile(r"개정일\s*:\s*(\d{4})\.(\d{1,2})\.(\d{1,2})")


def parse_rule_page(page: str) -> dict:
    """규정 본문 페이지 -> {effective_from, articles, addenda}."""
    m = RE_DATE.search(page)
    if not m:
        raise ValueError("개정일을 찾지 못함 (페이지 구조가 바뀌었을 수 있음)")
    effective_from = f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}"
    body = div_inner(page, 'class="fr-view"')
    lines = [ln for ln in to_text(body).splitlines() if ln.strip()]

    articles, addenda, chapter, cur, in_addenda = [], [], None, None, False
    seen = set()
    for ln in lines:
        if RE_ADDENDUM.match(ln):
            in_addenda = True
            addenda.append([ln])
            continue
        if in_addenda:
            addenda[-1].append(ln)
            continue
        if RE_CHAPTER.match(ln):
            head = re.sub(r"\s+", " ", ln)
            # 절·관은 장 아래에 붙인다 (예: '제 3 장 학사운영 > 제 4 절 휴학ㆍ복학ㆍ제적 및 자퇴')
            if re.match(r"^제\s*\d+\s*장", head) or chapter is None:
                chapter = head
            else:
                chapter = chapter.split(" > ")[0] + " > " + head
            cur = None
            continue
        a = RE_ARTICLE.match(ln)
        # 본문 중 '제5조에 따라…'로 시작하는 줄과 구분: 제목 괄호가 있거나 '삭제'인 경우만 새 조문
        if a and (a[3] is not None or a[4].startswith("삭제")):
            key = (int(a[1]), int(a[2] or 0))
            if key in seen:            # 같은 번호가 또 나오면 앞의 것만 (사이트 표기 오류 대비)
                cur = None
                continue
            seen.add(key)
            cur = {"article_no": key[0], "branch_no": key[1], "title": a[3], "chapter": chapter,
                   "content": ln}
            articles.append(cur)
        elif cur is not None:
            cur["content"] += "\n" + ln
    return {"effective_from": effective_from, "articles": articles,
            "addenda": [{"content": "\n".join(x)} for x in addenda]}


def fetch_samples() -> list[dict]:
    out = []
    for name, cd1, cd2, part in RULES:
        params = {"mode": "recent", "srRuleCd1": cd1, "srRuleCd2": cd2}
        parsed = parse_rule_page(fetch(RULEBOOK_URL, params))
        url = f"{RULEBOOK_URL}?mode=recent&srRuleCd1={cd1}&srRuleCd2={cd2}"
        out.append({"name": name, "part": part, "source_url": url, **parsed})
        print(f"수집: {name} 시행 {parsed['effective_from']}, 조문 {len(parsed['articles'])}, 부칙 {len(parsed['addenda'])}")
    return out


def load(samples: list[dict]) -> dict:
    current = {r["name"]: r["effective_from"] for r in regulations.list_regulations()}
    added, skipped = [], []
    for r in samples:
        if current.get(r["name"]) == r["effective_from"]:
            skipped.append(r["name"])
            continue
        reg_id = regulations.upsert_regulation(r["name"], part=r.get("part"))
        regulations.add_regulation_version(reg_id, "개정" if r["name"] in current else "제정",
                                           r["effective_from"], r["source_url"], articles=r["articles"],
                                           addenda=r.get("addenda"), annexes=r.get("annexes"))
        added.append(r["name"])
    chunks = search.rebuild_pending()
    return {"added": added, "skipped": skipped, "new_chunks": chunks}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--fetch", action="store_true", help="규정집 사이트에서 다시 받아 seed JSON 갱신")
    args = p.parse_args()
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass

    if args.fetch:
        samples = fetch_samples()
        SEED.write_text(json.dumps(samples, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"저장: {SEED}")
    else:
        samples = json.loads(SEED.read_text(encoding="utf-8"))

    init_db(get_engine())
    result = load(samples)
    print(result)
    print(maybe_build_index(result["added"]))


def maybe_build_index(added: list[str]) -> str:
    """OPENAI_API_KEY가 있으면 벡터 색인을 만든다. 없으면 키워드 검색으로 대신하니 건너뛴다.

    새로 넣은 규정이 없고 활성 색인도 이미 있으면 임베딩 비용을 아끼려고 다시 만들지 않는다.
    """
    if not os.environ.get("OPENAI_API_KEY"):
        return "색인: OPENAI_API_KEY 없음, 건너뜀 (규정 검색은 키워드 검색으로 동작)"
    if not added and search.get_active_index():
        return "색인: 새 규정 없음, 기존 색인 유지"
    from db import vector_index
    return f"색인: {vector_index.build_index()}"


if __name__ == "__main__":
    main()
