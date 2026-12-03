"""수동 크롤링 결과(JSON/JSONL)를 순차 분석·저장하는 일회성 Worker."""
import argparse
import json
import logging
import os
import sys
from pathlib import Path
from typing import Protocol

from dotenv import load_dotenv

from .contracts import Board
from .images import ImageStore
from .openai_agent import OpenAIAgent
from .processor import Processor


class Source(Protocol):
    def receive(self) -> object:
        """공지 한 건 반환. 입력 종료는 StopIteration."""
        ...


class StdinSource:
    """크롤링 스크립트의 JSONL 표준 출력을 받으며 EOF에서 종료한다."""
    def __init__(self, stream=None):
        self.stream = stream if stream is not None else sys.stdin

    def receive(self) -> object:
        while True:
            line = self.stream.readline()
            if line == "":
                raise StopIteration
            if line.strip():
                return line


class FileSource:
    def __init__(self, path: str):
        self.stream = None
        path = Path(path)
        if path.suffix.lower() in {".jsonl", ".ndjson"}:
            self.stream = path.open(encoding="utf-8-sig")
            self.source = StdinSource(self.stream)
        else:
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
            except (ValueError, UnicodeError):
                raise ValueError("INVALID_JSON_FILE") from None
            if not isinstance(data, (dict, list)):
                raise ValueError("JSON_ARRAY_OR_OBJECT_REQUIRED")
            self.items = iter(data if isinstance(data, list) else [data])

    def receive(self) -> object:
        return self.source.receive() if self.stream is not None else next(self.items)

    def close(self):
        if self.stream is not None:
            self.stream.close()


def run_worker(source: Source, processor: Processor) -> dict:
    summary = {"processedCount": 0, "statuses": dict.fromkeys(
        ("COMPLETED", "PARTIAL", "EXCLUDED", "FAILED"), 0)}
    while True:
        try:
            message = source.receive()
        except StopIteration:
            return summary
        result = processor.process(message)
        summary["processedCount"] += 1
        if isinstance(result, dict) and result.get("status") in summary["statuses"]:
            summary["statuses"][result["status"]] += 1


def main(argv=None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="수동 크롤링 결과를 일정으로 저장 (한 프로세스만 실행)")
    parser.add_argument("--db-path", default=os.environ.get("DB_PATH"), help="기존 DB 파일 경로")
    parser.add_argument("--image-dir", default=os.environ.get("CALENDAR_IMAGE_DIR"), help="Flask와 공유할 이미지 폴더")
    parser.add_argument("--model", default=os.environ.get("OPENAI_CALENDAR_MODEL", "gpt-5"))
    parser.add_argument("--timeout", type=float, default=120.0)
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--input", help="크롤링 결과 .json 또는 .jsonl 파일")
    sources.add_argument("--stdin", action="store_true", help="표준 입력에서 JSONL 수신")
    sources.add_argument("--list-boards", action="store_true", help="DB에서 조회한 게시판·학과 매핑만 출력")
    args = parser.parse_args(argv)
    if not args.db_path:
        parser.error("--db-path 또는 DB_PATH가 필요합니다.")
    if not args.list_boards and not args.image_dir:
        parser.error("--image-dir 또는 CALENDAR_IMAGE_DIR가 필요합니다.")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logger = logging.getLogger("calendar.worker")
    engine, source, stage = None, None, "STARTUP"
    try:
        from db import schedules
        from db.engine import configure, make_engine

        database = Path(args.db_path).expanduser().resolve()
        if not database.is_file():
            raise ValueError("DB_FILE_NOT_FOUND")
        engine = make_engine(str(database), read_only=args.list_boards)
        configure(engine)
        rows = schedules.get_calendar_board_mappings()
        if args.list_boards:
            print(json.dumps({"boards": rows}, ensure_ascii=False))
            return 0
        if not rows:
            raise ValueError("NO_MAPPED_BOARDS")
        boards = {row["board_id"]: Board(tuple(row["department_ids"]), row["department_name"]) for row in rows}
        # 잘못된 파일로 모델 호출을 시작하지 않도록 입력을 먼저 준비한다.
        source = StdinSource() if args.stdin else FileSource(args.input)
        agent = OpenAIAgent(model=args.model, timeout=args.timeout)
        processor = Processor(agent, schedules, boards, ImageStore(args.image_dir))
        stage = "SOURCE"
        summary = run_worker(source, processor)
        print(json.dumps(summary))
        return 1 if summary["statuses"]["FAILED"] else 0
    except KeyboardInterrupt:
        return 130
    except Exception as error:
        # 본문·모델 응답·비밀키가 들어갈 수 있는 원래 예외는 출력하지 않는다.
        code = str(error)
        known = {"DB_FILE_NOT_FOUND", "NO_MAPPED_BOARDS", "INVALID_JSON_FILE", "JSON_ARRAY_OR_OBJECT_REQUIRED",
                 "UNDERGRADUATE_DEPARTMENT_MAPPING_INCOMPLETE", "OPENAI_API_KEY_REQUIRED"}
        logger.error(json.dumps({"status": "FAILED", "error": code if code in known else f"{stage}_FAILED"}))
        return 1
    finally:
        close = getattr(source, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                logger.error(json.dumps({"error": "SOURCE_CLOSE_FAILED"}))
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
