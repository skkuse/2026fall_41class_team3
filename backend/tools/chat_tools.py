"""대화 기록 도구: 요약으로 줄어든 앞부분 원문을 다시 본다. 대화 id 는 서버가 context 로 넣는다."""
from langchain.tools import ToolRuntime, tool

from agent.context import AgentContext
from db import conversations

MAX_LAST_N = 20


@tool
def recall_conversation(runtime: ToolRuntime[AgentContext], query: str | None = None, last_n: int = 10) -> str:
    """이 대화의 지난 메시지 원문을 본다. 요약에 빠진 내용을 확인할 때만 쓴다.
    query: 있으면 이 말이 들어간 메시지만. last_n: 가져올 최대 개수"""
    ctx = runtime.context

    def fetch():
        if ctx.conversation_id is None:
            return "대화 기록 없음."
        rows = conversations.recall_conversation(ctx.conversation_id, query or None, max(1, min(last_n, MAX_LAST_N)))
        if not rows:
            return "조건에 맞는 메시지 없음."
        return "\n".join(f"{'사용자' if r['role'] == 'user' else '도우미'}: {r['content']}" for r in rows)

    return ctx.run_tool("recall_conversation", {"query": query, "last_n": last_n}, fetch)
