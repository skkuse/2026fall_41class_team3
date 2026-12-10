"""관심 게시판 엔드포인트: 게시판 목록(GET, 로그인 불필요), 내 관심 게시판 조회(GET)·전체 교체(PUT)."""
from flask import Blueprint, g, jsonify, request

from api.errors import ApiError
from api.guards import require_user
from services import board_service
from services.board_service import BoardError

bp = Blueprint("boards", __name__, url_prefix="/api")


@bp.get("/boards")
def get_boards():
    """수집 중인 게시판. 200: {items: [{board_id, name, scope}]}  scope: school / faculty / dept"""
    return jsonify(items=board_service.list_board_items())


@bp.get("/me/boards")
@require_user
def get_my_boards():
    """200: {board_ids, is_default}. 저장한 적이 없으면 학교 + 소속 단과대학 + 소속 학과 게시판이 기본값."""
    return jsonify(board_service.get_subscriptions(g.user.id, g.user.department_id))


@bp.put("/me/boards")
@require_user
def put_my_boards():
    """본문: {board_ids: [int]} 1개 이상. 200: {board_ids}. 잘못된 값이면 422 INVALID_REQUEST."""
    body = request.get_json(silent=True)
    board_ids = body.get("board_ids") if isinstance(body, dict) else None
    try:
        return jsonify(board_service.set_subscriptions(g.user.id, board_ids))
    except BoardError as e:
        raise ApiError(422, "INVALID_REQUEST", e.message)
