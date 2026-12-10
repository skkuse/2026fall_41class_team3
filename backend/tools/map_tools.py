"""지도 도구의 LangChain wrapper. 실제 검색 로직은 tools/places.py (LangChain 무관).

user_id, 캠퍼스, 위치는 모델 인자가 아니라 runtime.context 에서 읽는다. 모델은 질의만 정한다.
"""
from langchain.tools import ToolRuntime, tool

from agent.context import AgentContext
from services import map_settings
from tools import places

_CATEGORIES = ", ".join(f"{code}({name})" for code, name in map_settings.CATEGORY_CODES.items())


@tool
def search_by_keyword(query: str, runtime: ToolRuntime[AgentContext]) -> str:
    """가게나 시설 이름, 메뉴 같은 검색어로 기준 위치 주변 장소를 찾는다. 결과는 사용자 화면의 지도에도 표시된다.
    query: 검색어 (예: 김밥, 복사집)"""
    ctx = runtime.context
    return ctx.run_tool("search_by_keyword", {"query": query},
                        lambda: places.search_places("keyword", query, ctx.place_context()))


def _search_by_category(category_code: str, runtime: ToolRuntime[AgentContext]) -> str:
    ctx = runtime.context
    return ctx.run_tool("search_by_category", {"category_code": category_code},
                        lambda: places.search_places("category", category_code, ctx.place_context()))


_search_by_category.__doc__ = (
    "장소 종류(카테고리 그룹 코드)로 기준 위치 주변 장소를 찾는다. 결과는 사용자 화면의 지도에도 표시된다. "
    "질의 내용의 카테고리와 정확히 일치하는 종류의 주변 장소를 검색한다. "
    "결과는 사용자 화면 지도에도 표시된다.\n"
    f"category_code: {_CATEGORIES} 중 하나")
search_by_category = tool("search_by_category")(_search_by_category)


@tool
def list_my_likes(runtime: ToolRuntime[AgentContext], all_campuses: bool = False) -> str:
    """로그인한 사용자가 저장해 둔 장소 목록과 메모를 본다. 기본은 현재 캠퍼스만.
    all_campuses: 모든 캠퍼스의 저장 장소를 볼 때 true"""
    ctx = runtime.context
    campus = None if all_campuses else ctx.campus
    return ctx.run_tool("list_my_likes", {"all_campuses": all_campuses},
                        lambda: places.my_likes_content(campus, ctx.place_context()))
