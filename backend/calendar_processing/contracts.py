"""Crawler 내부 입력과 Agent 출력의 구조 검증. 원문은 오류 메시지에 넣지 않는다."""
import json
from dataclasses import dataclass
from urllib.parse import urlsplit


class InputError(ValueError):
    pass


class OutputError(ValueError):
    pass


@dataclass(frozen=True)
class Board:
    department_ids: tuple[int, ...]
    department_name: str

    def __post_init__(self):
        if (not self.department_ids or len(set(self.department_ids)) != len(self.department_ids)
                or any(type(i) is not int or not 0 < i <= 2**63 - 1 for i in self.department_ids)
                or not isinstance(self.department_name, str) or not self.department_name.strip()):
            raise ValueError("INVALID_BOARD_MAPPING")


@dataclass(frozen=True)
class Notice:
    board_id: int
    notice_id: str
    title: str
    content: str
    source_url: str
    images: object


def read_notice(message: object) -> Notice:
    if isinstance(message, (str, bytes)):
        try:
            message = json.loads(message)
        except (ValueError, UnicodeError):
            raise InputError("INVALID_JSON") from None
    if not isinstance(message, dict):
        raise InputError("INVALID_MESSAGE")
    try:
        return _validated_notice(message)
    except InputError as error:
        # 입력 검증에서 탈락해도 수신한 정상 식별자는 처리 로그에 남긴다.
        # 본문·제목·URL 등 분석 자료는 예외에 포함하지 않는다.
        board_id, notice_id = message.get("boardId"), message.get("noticeId")
        error.board_id = board_id if _valid_board_id(board_id) else None
        error.notice_id = notice_id if isinstance(notice_id, str) and notice_id.strip() else None
        raise


def _valid_board_id(value: object) -> bool:
    return type(value) is int and 0 < value <= 2**63 - 1


def _validated_notice(message: dict) -> Notice:
    if not _valid_board_id(message.get("boardId")):
        raise InputError("INVALID_boardId")
    values = {}
    for key in ("noticeId", "title", "content", "sourceUrl"):
        value = message.get(key)
        if not isinstance(value, str) or not value.strip():
            raise InputError(f"INVALID_{key}")
        # noticeId의 앞자리 0을 보존한다. 제목과 본문만 앞뒤 공백을 제거한다.
        values[key] = value.strip() if key in {"title", "content"} else value
    try:
        url = urlsplit(values["sourceUrl"])
        valid_url = (url.scheme in {"http", "https"} and url.hostname and url.port != 0
                     and not any(c.isspace() or ord(c) < 32 for c in values["sourceUrl"]))
    except ValueError:
        valid_url = False
    if not valid_url:
        raise InputError("INVALID_sourceUrl")
    return Notice(message["boardId"], values["noticeId"], values["title"], values["content"],
                  values["sourceUrl"], message.get("images", []))


def _object(properties: dict) -> dict:
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


_STRING = {"type": "string"}
_OPTIONAL_STRING = {"type": ["string", "null"]}
EVENT_PROPERTIES = {
    "event_title": _STRING, "start_at": _STRING, "end_at": _OPTIONAL_STRING,
    "isAllDay": {"type": "boolean"}, "summary": _STRING,
    "kind": {"type": "string", "enum": ["학사일정", "학과 행사", "공지 마감"]},
    "evidence": {"type": "array", "items": _STRING, "minItems": 1},
    "location": _OPTIONAL_STRING, "organizer": _OPTIONAL_STRING,
    "target_audience": _OPTIONAL_STRING,
}
EXTRACTION_SCHEMA = _object({
    "decision": {"type": "string", "enum": ["INCLUDE", "EXCLUDE"]},
    "decisionReason": _STRING,
    "events": {"type": "array", "items": _object(EVENT_PROPERTIES)},
})
VERIFICATION_PROPERTIES = {
    "candidateIndex": {"type": "integer"}, "passed": {"type": "boolean"},
    "reason": _STRING, "duplicateOf": {"type": ["integer", "null"]},
}
VERIFICATION_SCHEMA = _object({
    "results": {"type": "array", "items": _object(VERIFICATION_PROPERTIES)},
})


def _keys(value, expected):
    if not isinstance(value, dict) or set(value) != set(expected):
        raise OutputError("INVALID_AGENT_FIELDS")


def extraction_events(output: object) -> list[dict]:
    _keys(output, EXTRACTION_SCHEMA["properties"])
    if (output["decision"] not in ("INCLUDE", "EXCLUDE")
            or not isinstance(output["decisionReason"], str)
            or not isinstance(output["events"], list)):
        raise OutputError("INVALID_EXTRACTION")
    events = output["events"]
    if (output["decision"] == "INCLUDE") != bool(events):
        raise OutputError("INCONSISTENT_DECISION")
    for event in events:
        _keys(event, EVENT_PROPERTIES)
        for key in ("event_title", "start_at", "summary"):
            if not isinstance(event[key], str) or not event[key].strip():
                raise OutputError("INVALID_EVENT_FIELD")
        for key in ("end_at", "location", "organizer", "target_audience"):
            if event[key] is not None and not isinstance(event[key], str):
                raise OutputError("INVALID_EVENT_FIELD")
        if type(event["isAllDay"]) is not bool or event["kind"] not in ("학사일정", "학과 행사", "공지 마감"):
            raise OutputError("INVALID_EVENT_FIELD")
        evidence = event["evidence"]
        if not isinstance(evidence, list) or not evidence or any(not isinstance(q, str) for q in evidence):
            raise OutputError("INVALID_EVIDENCE")
    return events


def verification_results(output: object, count: int) -> list[dict]:
    _keys(output, VERIFICATION_SCHEMA["properties"])
    results = output["results"]
    if not isinstance(results, list) or len(results) != count:
        raise OutputError("MISSING_VERIFICATION")
    indexed = {}
    for result in results:
        _keys(result, VERIFICATION_PROPERTIES)
        index, duplicate = result["candidateIndex"], result["duplicateOf"]
        if (type(index) is not int or not 0 <= index < count or index in indexed
                or type(result["passed"]) is not bool or not isinstance(result["reason"], str)
                or (duplicate is not None and (type(duplicate) is not int or not 0 <= duplicate < index))):
            raise OutputError("INVALID_VERIFICATION")
        indexed[index] = result
    for result in results:
        duplicate = result["duplicateOf"]
        if duplicate is not None:
            representative = indexed[duplicate]
            if (not result["passed"] or not representative["passed"]
                    or representative["duplicateOf"] is not None):
                raise OutputError("INVALID_DUPLICATE_REFERENCE")
    return [indexed[i] for i in range(count)]
