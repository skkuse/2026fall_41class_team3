"""채팅으로 알림 키워드를 조회·등록·삭제하는 로직.

LangChain에 의존하지 않는 구조로, 도구 래퍼 tools/keyword_tools.py 가 이 함수들을 호출한다 (지도의 places.py 와 같은 방식).
모든 함수는 (content, artifact) 를 돌려준다.
  content  — 모델이 읽는 문장
  artifact — 프론트로 그대로 넘기는 객체. 없으면 None
context 는 api/chat.py 가 만든 {user_id, department_id, campus, location}. user_id 는 모델이 아니라 세션에서 온다.

등록·삭제는 confirmed=False 면 저장하지 않고 확인 요청만 돌려준다. 사용자가 승인하면
모델이 confirmed=True 로 다시 호출한다 (FR-ALM-01, NFR-SEC-02).
"""
import logging

from services import keyword_service
from services import notice_settings as cfg
from services.keyword_service import KeywordError

logger = logging.getLogger(__name__)

NOTICE_LOGIN_REQUIRED = "로그인하지 않은 사용자는 키워드 알림 사용 불가. 이메일 인증 후 이용하도록 안내 해야함."
NOTICE_FAILED = "현재 키워드를 처리할 수 없음. 사용자에게 잠시 후 다시 시도 안내 해야함."


# --- artifact ------------------------------------------------------------------
def keyword_list_artifact(items: list[dict], action: str = "none", keyword: str = "") -> dict:
    """KeywordListArtifact. action: added / removed / none"""
    return {"type": "keyword_list", "keywords": keyword_service.keyword_names(items),
            "max_count": cfg.MAX_KEYWORDS, "change": {"action": action, "keyword": keyword}}


def keyword_confirm_artifact(action: str, keyword: str) -> dict:
    """KeywordConfirmArtifact. action: add / remove"""
    return {"type": "keyword_confirm", "action": action, "keyword": keyword}


def auth_required_artifact() -> dict:
    """AuthRequiredArtifact"""
    return {"type": "auth_required", "feature": "keyword_alert"}


def _user_id(context: dict | None):
    return (context or {}).get("user_id")


def _names(items: list[dict]) -> str:
    return ", ".join(keyword_service.keyword_names(items)) or "없음"


# --- 도구 로직 -------------------------------------------------------------------
def list_keywords(context: dict | None) -> tuple[str, dict | None]:
    user_id = _user_id(context)
    if user_id is None:
        return NOTICE_LOGIN_REQUIRED, auth_required_artifact()
    try:
        items = keyword_service.list_keywords(user_id)
    except Exception:
        logger.exception("키워드 조회 실패")
        return NOTICE_FAILED, None
    return (f"등록된 알림 키워드 {len(items)}개 (최대 {cfg.MAX_KEYWORDS}개): {_names(items)}",
            keyword_list_artifact(items))


def add_keyword(keyword: str, confirmed: bool, context: dict | None) -> tuple[str, dict | None]:
    user_id = _user_id(context)
    if user_id is None:
        return NOTICE_LOGIN_REQUIRED, auth_required_artifact()
    try:
        cleaned = keyword_service.clean_keyword(keyword)
        items = keyword_service.list_keywords(user_id)
        if keyword_service.find_keyword(items, cleaned) is not None:
            return (f"'{cleaned}'은(는) 이미 등록된 키워드. 저장하지 않았음을 안내 해야함.",
                    keyword_list_artifact(items, "none", cleaned))
        if len(items) >= cfg.MAX_KEYWORDS:
            return (f"키워드가 이미 최대 {cfg.MAX_KEYWORDS}개라 등록 불가. "
                    f"키워드 관리 창에서 지운 뒤 다시 시도하도록 안내 해야함. 현재: {_names(items)}", None)
        if not confirmed:
            return (f"아직 저장하지 않음. '{cleaned}' 키워드로 알림을 등록할지 사용자에게 확인 해야함.",
                    keyword_confirm_artifact("add", cleaned))
        items = keyword_service.add_keyword(user_id, cleaned)
    except KeywordError as e:
        return f"{e.message} 사용자에게 안내 해야함.", None
    except Exception:
        logger.exception("키워드 등록 실패")
        return NOTICE_FAILED, None
    return (f"'{cleaned}' 등록 완료. 다음 공지 수집부터 적용됨. 현재 키워드: {_names(items)}",
            keyword_list_artifact(items, "added", cleaned))


def remove_keyword(keyword: str, confirmed: bool, context: dict | None) -> tuple[str, dict | None]:
    user_id = _user_id(context)
    if user_id is None:
        return NOTICE_LOGIN_REQUIRED, auth_required_artifact()
    try:
        cleaned = keyword_service.clean_keyword(keyword)
        item = keyword_service.find_keyword(keyword_service.list_keywords(user_id), cleaned)
        if item is None:
            return f"'{cleaned}'은(는) 등록되어 있지 않은 키워드. 사용자에게 안내 해야함.", None
        if not confirmed:
            return (f"아직 삭제하지 않음. '{item['keyword']}' 키워드를 삭제할지 사용자에게 확인 해야함.",
                    keyword_confirm_artifact("remove", item["keyword"]))
        removed, items = keyword_service.remove_keyword_by_text(user_id, cleaned)
    except KeywordError as e:
        return f"{e.message} 사용자에게 안내 해야함.", None
    except Exception:
        logger.exception("키워드 삭제 실패")
        return NOTICE_FAILED, None
    return (f"'{removed['keyword']}' 삭제 완료. 현재 키워드: {_names(items)}",
            keyword_list_artifact(items, "removed", removed["keyword"]))
