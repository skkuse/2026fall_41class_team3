"""알림 키워드 도구의 LangChain wrapper. 실제 로직은 tools/keywords.py (LangChain 무관).

user_id 는 모델 인자가 아니라 runtime.context(AgentContext) 에서 읽는다. 모델은 키워드와 승인 여부만 정한다.
지도 도구와 같이 ctx.run_tool 로 실행해 호출 상한·시간·기록을 공유한다. 도구 결과 artifact
(keyword_list / keyword_confirm / auth_required)는 ctx.artifacts 에 모인다.
"""
from langchain.tools import ToolRuntime, tool

from agent.context import AgentContext
from tools import keywords


def _context(ctx: AgentContext) -> dict:
    return {"user_id": ctx.user_id, "department_id": ctx.department_id}


@tool
def list_interest_keywords(runtime: ToolRuntime[AgentContext]) -> str:
    """사용자가 등록한 공지 알림 키워드 목록을 본다. 예: "내 키워드 보여줘" """
    ctx = runtime.context
    return ctx.run_tool("list_interest_keywords", {}, lambda: keywords.list_keywords(_context(ctx)))


@tool
def add_interest_keyword(keyword: str, confirmed: bool, runtime: ToolRuntime[AgentContext]) -> str:
    """공지 알림 키워드를 등록한다. 예: "교환학생 키워드 등록해줘"
    처음에는 confirmed=false 로 불러 등록할지 사용자에게 묻고, 사용자가 승인한 뒤에만 confirmed=true 로 다시 부른다.
    keyword: 등록할 키워드 (예: 교환학생). confirmed: 사용자가 등록을 승인했는지"""
    ctx = runtime.context
    return ctx.run_tool("add_interest_keyword", {"keyword": keyword, "confirmed": confirmed},
                        lambda: keywords.add_keyword(keyword, confirmed, _context(ctx)))


@tool
def remove_interest_keyword(keyword: str, confirmed: bool, runtime: ToolRuntime[AgentContext]) -> str:
    """등록된 공지 알림 키워드를 삭제한다. 예: "인턴 키워드 지워줘"
    처음에는 confirmed=false 로 불러 삭제할지 사용자에게 묻고, 사용자가 승인한 뒤에만 confirmed=true 로 다시 부른다.
    keyword: 삭제할 키워드. confirmed: 사용자가 삭제를 승인했는지"""
    ctx = runtime.context
    return ctx.run_tool("remove_interest_keyword", {"keyword": keyword, "confirmed": confirmed},
                        lambda: keywords.remove_keyword(keyword, confirmed, _context(ctx)))


KEYWORD_TOOLS = [list_interest_keywords, add_interest_keyword, remove_interest_keyword]
