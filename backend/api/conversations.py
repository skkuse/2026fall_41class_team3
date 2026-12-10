"""사이드바 대화 내역 API: 내 대화 목록, 메시지 조회, 제목 변경, 삭제. 모두 로그인 필요.

남의 대화, 없는 대화, 보관 기간이 지난 대화는 404. 비로그인 대화는 목록에 나오지 않는다.
"""
from flask import Blueprint, g, jsonify, request

from api.errors import ApiError
from api.guards import require_user
from db import conversations

bp = Blueprint("conversations", __name__, url_prefix="/api")

DEFAULT_LIMIT = 30
MAX_LIMIT = 100
MAX_TITLE_LEN = 100


def _int_arg(name: str, default: int, low: int, high: int | None = None) -> int:
    raw = request.args.get(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ApiError(422, "INVALID_REQUEST", f"{name}은 정수여야 합니다.")
    if value < low or (high is not None and value > high):
        raise ApiError(422, "INVALID_REQUEST", f"{name} 범위가 올바르지 않습니다.")
    return value


def _not_found() -> ApiError:
    return ApiError(404, "NOT_FOUND", "대화를 찾을 수 없습니다.")


@bp.get("/conversations")
@require_user
def list_conversations():
    limit = _int_arg("limit", DEFAULT_LIMIT, 1, MAX_LIMIT)
    offset = _int_arg("offset", 0, 0)
    items = conversations.list_conversations(g.user.id, limit, offset)
    return jsonify(items=items)


@bp.get("/conversations/<conversation_id>/messages")
@require_user
def get_messages(conversation_id: str):
    conv = conversations.get_conversation(conversation_id, g.user.id)
    rows = conversations.list_messages(conversation_id, g.user.id) if conv else None
    if conv is None or rows is None:
        raise _not_found()
    messages = [{"id": m["id"], "seq": m["seq"], "role": m["role"], "content": m["content"],
                 "created_at": m["created_at"]} for m in rows if m["role"] in ("user", "agent")]
    return jsonify(conversation_id=conversation_id, title=conv["title"], messages=messages)


@bp.patch("/conversations/<conversation_id>")
@require_user
def rename_conversation(conversation_id: str):
    body = request.get_json(silent=True) or {}
    title = body.get("title")
    if not isinstance(title, str):
        raise ApiError(422, "INVALID_REQUEST", "제목을 입력해 주세요.")
    title = " ".join(title.split())                      # 연속 공백과 줄바꿈을 공백 하나로
    if not title or len(title) > MAX_TITLE_LEN:
        raise ApiError(422, "INVALID_REQUEST", f"제목은 1~{MAX_TITLE_LEN}자여야 합니다.")
    if not conversations.rename_conversation(conversation_id, g.user.id, title):
        raise _not_found()
    return jsonify(id=conversation_id, title=title)


@bp.delete("/conversations/<conversation_id>")
@require_user
def delete_conversation(conversation_id: str):
    if not conversations.delete_conversation(conversation_id, g.user.id):
        raise _not_found()
    return jsonify(deleted=True)
