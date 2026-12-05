"""대화 기록 준비: 요약 이후 메시지를 모델 입력으로 바꾸고, 길면 앞부분을 요약한다. DB는 접근하지 않는다."""
import logging
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

MAX_CONTEXT_CHARS = 12000     # 임시 값. 토큰 8000개 정도를 글자 수로 어림 (한글 1토큰 ≈ 1.5자)
KEEP_RAW = 6                  # 요약 때 원문으로 남기는 최근 메시지 수
MAX_RAW_ON_FAIL = 20          # 요약 실패 시 원문으로 넣는 최대 메시지 수
MAX_SUMMARY_CHARS = 1500

SUMMARY_PROMPT = """대화 내역을 향후 대화에서 참고할 수 있도록 한국어로 요약하라.
- 사용자의 질의 목적, 현재 요구, 확인된 정보(장소 또는 내규 등), 미완료된 질문만 남길 것.
- {limit}자 이내 요약문만 출력하라.

[이전 요약]
{prev}

[대화]
{dialog}"""


@dataclass
class History:
    summary: str | None = None
    messages: list[dict] = field(default_factory=list)    # [{role: user|assistant, content}]
    new_summary: str | None = None                        # 이번에 새로 만든 요약 (저장 필요)
    summarized_upto: int | None = None                    # 그 요약이 포함하는 마지막 seq


def _llm_summarize(prev: str | None, rows: list[dict]) -> str:
    from agent.runner import build_model       # 늦게 import: LangChain 없이도 이 모듈을 쓸 수 있게
    dialog = "\n".join(f"{'사용자' if r['role'] == 'user' else '도우미'}: {r['content']}" for r in rows)
    prompt = SUMMARY_PROMPT.format(limit=MAX_SUMMARY_CHARS, prev=prev or "(없음)", dialog=dialog)
    out = build_model().invoke(prompt).content
    return out if isinstance(out, str) else ""


def _to_messages(rows: list[dict]) -> list[dict]:
    return [{"role": "user" if r["role"] == "user" else "assistant", "content": r["content"]} for r in rows]


def prepare_history(summary: str | None, upto_seq: int, rows: list[dict], summarize=None) -> History:
    """rows: 요약에 포함되지 않은 메시지(seq 순). 문맥이 길면 최근 KEEP_RAW 개만 남기고 요약한다.

    요약이 실패하면 예외 없이 원문 최근 MAX_RAW_ON_FAIL 개로 계속한다.
    """
    rows = [r for r in rows if r["role"] in ("user", "agent")]
    total = len(summary or "") + sum(len(r["content"]) for r in rows)
    if total <= MAX_CONTEXT_CHARS or len(rows) <= KEEP_RAW:
        return History(summary, _to_messages(rows))
    old, recent = rows[:-KEEP_RAW], rows[-KEEP_RAW:]
    try:
        new = ((summarize or _llm_summarize)(summary, old) or "").strip()[:MAX_SUMMARY_CHARS]
        if not new:
            raise ValueError("빈 요약")
    except Exception:
        log.exception("대화 요약 실패, 원문으로 계속")
        return History(summary, _to_messages(rows[-MAX_RAW_ON_FAIL:]))
    return History(new, _to_messages(recent), new_summary=new, summarized_upto=old[-1]["seq"])
