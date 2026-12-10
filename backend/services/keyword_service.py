"""알림 키워드 관리. api/keywords.py(키워드 관리 창)와 tools/keywords.py(채팅)가 함께 쓴다.

알림 키워드 = 온보딩에서 고른 관심사 이름(user_interest) + 채팅으로 직접 등록한 키워드(interest_keyword).
첫 로그인 키워드 선택은 로그인 파트의 온보딩(PUT /api/me/profile)이 맡고, 여기서는 그 결과를 읽기만 한다.
두 출처를 합쳐 최대 MAX_KEYWORDS 개. 그 외 제한은 없고 빈 키워드와 대소문자·공백만 다른 중복만 거른다.

항목 형식: {"source": "interest" | "custom", "id": interest_id 또는 keyword_id, "keyword": 보여 줄 표기}
DB 오류는 그대로 올린다 (API는 503, 도구는 안내 문구로 처리). db.users·db.profile·db.user 함수만 부른다.
"""
from __future__ import annotations

from db import profile as profile_repo
from db import user as user_repo
from db import users as users_repo
from services import notice_settings as cfg
from services.notice_crawler.normalizer import clean_text, normalize_text

SOURCES = ("interest", "custom")


class KeywordError(Exception):
    """code: KEYWORD_INVALID / KEYWORD_DUPLICATE / KEYWORD_LIMIT_EXCEEDED / KEYWORD_NOT_FOUND"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def clean_keyword(keyword) -> str:
    """보여 줄 표기로 정리한다. 비었거나 너무 길면 KEYWORD_INVALID."""
    if not isinstance(keyword, str):
        raise KeywordError("KEYWORD_INVALID", "키워드는 문자열이어야 합니다.")
    cleaned = clean_text(keyword)
    if not normalize_text(cleaned):
        raise KeywordError("KEYWORD_INVALID", "키워드가 비어 있습니다.")
    if len(cleaned) > cfg.KEYWORD_MAX_LEN:
        raise KeywordError("KEYWORD_INVALID", f"키워드는 {cfg.KEYWORD_MAX_LEN}자 이하여야 합니다.")
    return cleaned


def list_keywords(user_id: int) -> list[dict]:
    """온보딩 관심사 먼저, 그다음 직접 등록한 키워드 (등록순)."""
    names = {i["id"]: i["name"] for i in profile_repo.list_interests()}
    items = [{"source": "interest", "id": i, "keyword": names[i]}
             for i in profile_repo.list_user_interest_ids(user_id) if i in names]
    items += [{"source": "custom", "id": r["keyword_id"], "keyword": r["keyword"]}
              for r in users_repo.list_keywords(user_id)]
    return items


def keyword_names(items: list[dict]) -> list[str]:
    return [item["keyword"] for item in items]


def find_keyword(items: list[dict], keyword: str) -> dict | None:
    target = normalize_text(keyword)
    return next((item for item in items if normalize_text(item["keyword"]) == target), None)


def add_keyword(user_id: int, keyword) -> list[dict]:
    """직접 등록 키워드 추가. 처리 후 전체 목록을 돌려준다."""
    cleaned = clean_keyword(keyword)
    items = list_keywords(user_id)
    if find_keyword(items, cleaned) is not None:
        raise KeywordError("KEYWORD_DUPLICATE", f"'{cleaned}'은(는) 이미 등록된 키워드입니다.")
    if len(items) >= cfg.MAX_KEYWORDS:
        raise KeywordError("KEYWORD_LIMIT_EXCEEDED",
                           f"키워드는 최대 {cfg.MAX_KEYWORDS}개까지 등록할 수 있습니다.")
    if users_repo.add_keyword(user_id, cleaned) is None:
        raise KeywordError("KEYWORD_DUPLICATE", f"'{cleaned}'은(는) 이미 등록된 키워드입니다.")
    return list_keywords(user_id)


def remove_keyword(user_id: int, source: str, item_id: int) -> None:
    """키워드 관리 창의 삭제. 관심사를 지우면 프로필의 관심사에서도 빠진다."""
    if source not in SOURCES:
        raise KeywordError("KEYWORD_NOT_FOUND", "키워드를 찾을 수 없습니다.")
    if source == "custom":
        deleted = users_repo.delete_keyword(user_id, item_id)
    else:
        deleted = _remove_interest(user_id, item_id)
    if not deleted:
        raise KeywordError("KEYWORD_NOT_FOUND", "키워드를 찾을 수 없습니다.")


def _remove_interest(user_id: int, interest_id: int) -> bool:
    """온보딩 관심사 하나 빼기. db.profile.save_profile 로 남은 관심사를 저장한다 (학과는 그대로)."""
    current = profile_repo.list_user_interest_ids(user_id)
    if interest_id not in current:
        return False
    user = user_repo.get_user_by_id(user_id)
    if user is None:
        return False
    profile_repo.save_profile(user_id, user["department_id"], [i for i in current if i != interest_id])
    return True


def remove_keyword_by_text(user_id: int, keyword) -> tuple[dict, list[dict]]:
    """채팅의 삭제: 표기로 찾아 지운다. (지운 항목, 처리 후 전체 목록)."""
    cleaned = clean_keyword(keyword)
    item = find_keyword(list_keywords(user_id), cleaned)
    if item is None:
        raise KeywordError("KEYWORD_NOT_FOUND", f"'{cleaned}'은(는) 등록되어 있지 않습니다.")
    remove_keyword(user_id, item["source"], item["id"])
    return item, list_keywords(user_id)
