"""공지 한 건의 순차 처리. 큐·Flask 요청·특정 LLM SDK에는 의존하지 않는다."""
import json
import logging
from datetime import datetime, timezone
from typing import Protocol

from .contracts import Board, InputError, OutputError, extraction_events, read_notice, verification_results
from .dates import KST, normalize_event
from .images import ImageStore


class Agent(Protocol):
    def extract(self, inputs: dict) -> object: ...
    def verify(self, inputs: dict, candidates: list[dict]) -> object: ...


class Repository(Protocol):
    def has_saved_notice(self, board_id: int, notice_id: str) -> bool: ...
    def save_event_changes(self, events: list[dict], department_ids: list[int]) -> list[int]: ...


class Processor:
    def __init__(self, agent: Agent, repository: Repository, boards: dict[int, Board],
                 images: ImageStore, *, clock=None, logger=None):
        self.agent, self.repository, self.boards, self.images = agent, repository, boards, images
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.logger = logger or logging.getLogger("calendar.processing")

    def process(self, message: object) -> dict:
        started = self.clock()
        result = {"boardId": None, "noticeId": None, "departmentIds": [], "status": "FAILED",
                  "startedAt": started.isoformat(), "savedCount": 0, "excludedCount": 0,
                  "duplicateCount": 0, "reason": None, "error": None}
        stage, image_path = "INPUT", None
        try:
            notice = read_notice(message)
            result.update(boardId=notice.board_id, noticeId=notice.notice_id)
            board = self.boards.get(notice.board_id)
            if board is None:
                result.update(status="EXCLUDED", reason="UNKNOWN_BOARD")
                return result
            result["departmentIds"] = list(board.department_ids)
            stage = "DUPLICATE_CHECK"
            if self.repository.has_saved_notice(notice.board_id, notice.notice_id):
                result.update(status="EXCLUDED", reason="ALREADY_SAVED_NOTICE")
                return result
            inputs = {"title": notice.title, "content": notice.content,
                      "departmentName": board.department_name,
                      "referenceMonth": started.astimezone(KST).strftime("%Y-%m")}
            stage = "EXTRACTION"
            candidates = extraction_events(self.agent.extract(inputs))
            if not candidates:
                result.update(status="EXCLUDED", reason="NO_EVENTS")
                return result
            stage = "VERIFICATION"
            checks = verification_results(self.agent.verify(inputs, candidates), len(candidates))
            events = []
            for candidate, check in zip(candidates, checks):
                if not check["passed"]:
                    result["excludedCount"] += 1
                    continue
                if check["duplicateOf"] is not None:
                    result["duplicateCount"] += 1
                    continue
                try:
                    event = normalize_event(candidate)
                except (ValueError, OverflowError):
                    result["excludedCount"] += 1
                    continue
                event.update(board_id=notice.board_id, notice_id=notice.notice_id,
                             notice_title=notice.title, source_url=notice.source_url)
                events.append(event)
            if not events:
                result.update(status="FAILED", reason="NO_VALID_EVENTS", error="ALL_CANDIDATES_REJECTED")
                return result
            stage = "IMAGE"
            try:
                image_path = self.images.save_first(notice.images)
            except (ValueError, OSError):
                self._warning(result, "IMAGE_SAVE_FAILED")
            for event in events:
                event["image_path"] = image_path
            stage = "SAVE"
            saved_ids = self.repository.save_event_changes(events, list(board.department_ids))
            result.update(savedCount=len(saved_ids),
                          status="PARTIAL" if result["excludedCount"] else "COMPLETED",
                          reason="SAVED")
        except InputError as error:
            result.update(status="EXCLUDED", reason=str(error),
                          boardId=getattr(error, "board_id", None), noticeId=getattr(error, "notice_id", None))
            board = self.boards.get(result["boardId"])
            if board is not None:
                result["departmentIds"] = list(board.department_ids)
        except OutputError:
            result["error"] = f"{stage}_INVALID_RESPONSE"
        except Exception:
            # SDK/DB 예외 문자열에 원문·evidence·인증정보가 들어갈 수 있어 코드만 기록한다.
            result["error"] = f"{stage}_FAILED"
        finally:
            if image_path and result["status"] == "FAILED":
                try:
                    self.images.discard(image_path)
                except (ValueError, OSError):
                    self._warning(result, "IMAGE_CLEANUP_FAILED")
            result["completedAt"] = self.clock().isoformat()
            self.logger.info(json.dumps(result, ensure_ascii=False))
        return result

    def _warning(self, result: dict, error: str):
        self.logger.warning(json.dumps({"boardId": result["boardId"], "noticeId": result["noticeId"],
                                        "error": error}, ensure_ascii=False))
