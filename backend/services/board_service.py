"""게시판 목록과 관심 게시판. api/boards.py 와 알림 배치가 함께 쓴다. db.notices·db.users 함수만 부른다.

관심 게시판을 저장한 적이 없는 사용자는 기본값(학교 + 소속 단과대학 + 소속 학과 + 상위 학부 게시판)으로 알림을 받는다.
상위 학부: 전공 학과(예: 데이터사이언스융합전공 73)는 notice_settings.MAJOR_PARENT_DEPT 로 학부(글로벌융합학부 51)를
가리키고, 학부 공지와 자기 전공 공지만 기본으로 받는다 (다른 전공 게시판은 받지 않음).
저장할 때는 1개 이상이어야 한다 (빈 목록을 허용하면 '저장 안 함'과 구분되지 않음).
"""
from __future__ import annotations

from db import notices as notice_repo
from db import users as user_repo
from services import notice_settings as cfg
from services.notice_crawler.models import Board


class BoardError(Exception):
    """code: BOARD_INVALID"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def active_boards() -> list[Board]:
    return [Board.from_row(r) for r in notice_repo.list_active_boards()]


def to_item(board: Board) -> dict:
    """BoardItem = {board_id, name, scope(school / faculty / dept)}"""
    return {"board_id": board.board_id, "name": board.name, "scope": board.scope}


def parent_dept_of(dept_id: int | None) -> int | None:
    return cfg.MAJOR_PARENT_DEPT.get(dept_id) if dept_id is not None else None


def is_default_board(board: Board, dept_id: int | None, faculty_id: int | None) -> bool:
    if board.scope == "school":
        return True
    if board.scope == "faculty":
        return faculty_id is not None and board.faculty_id == faculty_id
    return board.dept_id is not None and board.dept_id in (dept_id, parent_dept_of(dept_id))


def default_board_ids(boards: list[Board], dept_id: int | None, faculty_id: int | None) -> list[int]:
    return [b.board_id for b in boards if is_default_board(b, dept_id, faculty_id)]


def is_subscribed(board: Board, user: dict) -> bool:
    """알림 배치용. user = load_alert_users() 의 한 항목."""
    if user["board_ids"]:
        return board.board_id in user["board_ids"]
    return is_default_board(board, user.get("dept_id"), user.get("faculty_id"))


def load_alert_users() -> list[dict]:
    """키워드가 있는 사용자 전체 + 학과의 단과대학 + 저장한 관심 게시판. 배치가 한 주기에 한 번 부른다.

    [{user_id, email, dept_id, faculty_id, keywords: [{keyword, keyword_norm, ...}], board_ids: [int]}]
    """
    faculty_of = {d["dept_id"]: d["faculty_id"] for d in user_repo.list_departments()}
    users = []
    for u in user_repo.list_keyword_subscribers():
        users.append({**u, "faculty_id": faculty_of.get(u.get("dept_id")),
                      "board_ids": user_repo.list_user_boards(u["user_id"])})
    return users


def list_board_items() -> list[dict]:
    return [to_item(b) for b in active_boards()]


def get_subscriptions(user_id: int, dept_id: int | None) -> dict:
    """{board_ids, is_default}. 저장한 적이 없으면 기본값을 is_default=True 로 (저장은 하지 않음)."""
    saved = user_repo.list_user_boards(user_id)
    if saved:
        return {"board_ids": sorted(saved), "is_default": False}
    scope = user_repo.get_user_scope(user_id) or {}
    return {"board_ids": default_board_ids(active_boards(), dept_id, scope.get("faculty_id")),
            "is_default": True}


def set_subscriptions(user_id: int, board_ids) -> dict:
    """전체 교체. 정수 배열이 아니거나, 비었거나, 수집 중이 아닌 게시판이 있으면 BOARD_INVALID."""
    if (not isinstance(board_ids, list) or not board_ids
            or not all(isinstance(b, int) and not isinstance(b, bool) for b in board_ids)):
        raise BoardError("BOARD_INVALID", "board_ids 는 게시판 번호 1개 이상의 배열이어야 합니다.")
    unique = list(dict.fromkeys(board_ids))
    active = {b.board_id for b in active_boards()}
    if any(b not in active for b in unique):
        raise BoardError("BOARD_INVALID", "구독할 수 없는 게시판이 포함되어 있습니다.")
    return {"board_ids": sorted(user_repo.set_user_boards(user_id, unique))}
