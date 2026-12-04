"""채팅 엔드포인트: 대화 저장과 에이전트 호출을 이어 준다.

흐름: 입력 확인 → 대화 확인/생성 → 기록 불러오기(필요하면 요약) → 사용자 메시지 저장 → 에이전트 실행
      → 답변 저장 → 도구 호출 기록 저장 → 응답
모델은 user_id·email을 보지 못한다. context는 도구가 runtime.context로만 읽는다.
모델 오류, 시간 초과는 200과 안내 문구 reply. 입력 오류와 없는 대화만 4xx.
"""
import logging
import time

from flask import Blueprint, g, jsonify, request

from agent import prepare_history, run_agent
from agent.context import TOTAL_LIMIT_SEC
from agent.prompts import BASE_PROMPT, TOOL_GUIDE
from agent.runner import model_name
from api.errors import ApiError
from api.guards import optional_user
from db import conversations
from db.profile import get_department_name

log = logging.getLogger(__name__)
bp = Blueprint("chat", __name__, url_prefix="/api")

MAX_MESSAGE_LEN = 2000


def build_system_prompt(user) -> str:
    """사용자 정보에 따라 시스템 프롬프트 변경. 세 경우: 비로그인 / 로그인, 학과 미설정 / 로그인, 학과 설정"""
    if user is None:
        prompt = BASE_PROMPT + " 비로그인 사용자의 질의."
    elif user.department_id is None:
        prompt = BASE_PROMPT
    else:
        name = get_department_name(user.department_id)
        prompt = BASE_PROMPT + (f" 사용자의 학과는 {name}." if name else "")
    return prompt + "\n" + TOOL_GUIDE


def _optional_str(body: dict, key: str) -> str | None:
    value = body.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ApiError(422, "INVALID_REQUEST", f"{key} 형식이 올바르지 않습니다.")
    return value


def _open_conversation(conversation_id: str | None, user_id: int | None) -> dict:
    """요청의 대화를 확인하고 정보를 돌려준다. id 가 없으면 새로 만든다.

    로그인한 사용자가 익명으로 시작한 대화를 이어 가면 그 사용자 것으로 옮긴다.
    남의 대화, 없는 대화는 404
    """
    if conversation_id is None:
        conversation_id = conversations.create_conversation(user_id)
        return conversations.get_conversation(conversation_id, user_id)
    conv = conversations.get_conversation(conversation_id, user_id)
    if conv is None and user_id is not None and conversations.get_conversation(conversation_id, None):
        if conversations.claim_conversation(conversation_id, user_id):
            conv = conversations.get_conversation(conversation_id, user_id)
    if conv is None:
        raise ApiError(404, "NOT_FOUND", "대화를 찾을 수 없습니다.")
    return conv


def _save_trace(message_id: int, trace: list) -> None:
    """도구 호출과 문서 검색 기록 저장. 실패해도 응답은 그대로 보낸다"""
    for entry in trace:
        try:
            conversations.log_tool_call(message_id, entry["tool_name"], entry["tool_input"], entry["success"],
                                        entry["result_summary"], entry["duration_ms"])
        except Exception:
            log.exception("tool_call 기록 실패")
        r = entry.get("retrieval")
        if r:
            try:
                conversations.log_retrieval(message_id, r["query"], r["filters"], r["hits"], r.get("index_id"))
            except Exception:
                log.exception("retrieval 기록 실패")


@bp.post("/chat")
@optional_user
def post_chat():
    body = request.get_json(silent=True) or {}

    message = body.get("message")
    if not isinstance(message, str) or not message.strip():
        raise ApiError(422, "INVALID_REQUEST", "메시지를 입력해 주세요.")
    message = message.strip()
    if len(message) > MAX_MESSAGE_LEN:
        raise ApiError(422, "INVALID_REQUEST", f"메시지는 {MAX_MESSAGE_LEN}자 이하여야 합니다.")

    campus = _optional_str(body, "campus")
    conversation_id = _optional_str(body, "conversation_id")
    location = body.get("location")
    if location is not None and not (isinstance(location, dict)
                                     and all(isinstance(location.get(k), (int, float)) for k in ("lat", "lng"))):
        raise ApiError(422, "INVALID_REQUEST", "location은 {lat, lng}여야 합니다.")

    deadline = time.monotonic() + TOTAL_LIMIT_SEC         # 요약, 큐 대기, 에이전트 실행을 합쳐 60초
    user_id = g.user.id if g.user else None
    conv = _open_conversation(conversation_id, user_id)
    cid = conv["id"]

    rows = conversations.list_messages(cid, user_id, after_seq=conv["summary_upto_seq"] or 0) or []
    history = prepare_history(conv["summary"], conv["summary_upto_seq"] or 0, rows)
    if history.new_summary:
        conversations.save_summary(cid, history.new_summary, history.summarized_upto)

    conversations.add_message(cid, "user", message)
    context = {"user_id": user_id, "department_id": g.user.department_id if g.user else None,
               "campus": campus, "location": location, "conversation_id": cid, "deadline": deadline}
    trace: list = []
    reply, artifacts = run_agent(message, context, build_system_prompt(g.user), history=history, trace=trace)

    saved = conversations.add_message(cid, "agent", reply, model=model_name())
    _save_trace(saved["id"], trace)
    return jsonify(conversation_id=cid, reply=reply, artifacts=artifacts)
