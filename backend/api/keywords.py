"""키워드 관리 창 엔드포인트: 내 알림 키워드 열람(GET), 삭제(DELETE).

키워드 추가는 채팅(tools/keywords.py), 첫 로그인 선택은 온보딩(PUT /api/me/profile)이 맡는다.
화면에서 삭제 버튼을 누르는 것이 사용자 확인이므로 재확인 단계는 없다.
"""
from flask import Blueprint, g, jsonify

from api.errors import ApiError
from api.guards import require_user
from services import keyword_service, notice_settings
from services.keyword_service import KeywordError

bp = Blueprint("keywords", __name__, url_prefix="/api")


@bp.get("/me/keywords")
@require_user
def get_my_keywords():
    """200: {items: [{source, id, keyword}], max_count}. 온보딩 관심사 먼저, 그다음 직접 등록한 키워드."""
    return jsonify(items=keyword_service.list_keywords(g.user.id), max_count=notice_settings.MAX_KEYWORDS)


@bp.delete("/me/keywords/<source>/<int:item_id>")
@require_user
def delete_my_keyword(source, item_id):
    """source 는 interest(온보딩 관심사) 또는 custom(직접 등록). 204, 없으면 404 NOT_FOUND."""
    try:
        keyword_service.remove_keyword(g.user.id, source, item_id)
    except KeywordError as e:
        raise ApiError(404, "NOT_FOUND", e.message)
    return "", 204
