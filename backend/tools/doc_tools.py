"""문서 검색 도구의 LangChain wrapper. 검색 로직은 tools/regulation_search.py.

학과는 모델 인자가 아니라 runtime.context 에서 읽는다. 모델은 검색어와 문서 종류만 정한다.
"""
from typing import Literal

from langchain.tools import ToolRuntime, tool

from agent.context import AgentContext
from tools import regulation_search


@tool
def search_regulations(runtime: ToolRuntime[AgentContext], query: str,
                       doc_type: Literal["조문", "별표"] | None = None) -> str:
    """학칙과 학사 규정 등 학교 규정에서 질문과 관련된 조문과 별표를 찾는다.
    query: 찾을 내용을 담은 검색어 (예: 휴학 신청 기간, 졸업 학점)
    doc_type: 조문 또는 별표. 표 형태의 기준만 보려는 등 꼭 좁힐 때만 지정"""
    ctx = runtime.context

    def run():
        content, record = regulation_search.search_regulations(query, doc_type, {"department_id": ctx.department_id})
        return content, None, record

    return ctx.run_tool("search_regulations", {"query": query, "doc_type": doc_type}, run)
