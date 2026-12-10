"""캘린더 로컬 연동 검증용 Flask 진입점.

backend/에서 python -m flask --app calendar_app:create_app run 으로 실행한다.
기존 공통 register_api()를 대체하지 않으며 로그인·채팅을 등록하지 않는다.
"""
import os
from pathlib import Path

from flask import Flask

from api.calendar import bp
from api.errors import register_error_handlers
from db.engine import configure, make_engine


def create_app(config: dict | None = None) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config.from_mapping(
        DB_PATH=os.environ.get("DB_PATH"),
        CALENDAR_IMAGE_DIR=os.environ.get("CALENDAR_IMAGE_DIR"),
    )
    if config is not None:
        app.config.update(config)
    if not app.config.get("DB_PATH"):
        raise RuntimeError("DB_PATH에 Worker와 공유할 기존 DB 파일을 지정해 주세요.")
    if not app.config.get("CALENDAR_IMAGE_DIR"):
        raise RuntimeError("CALENDAR_IMAGE_DIR에 Worker와 공유할 이미지 폴더를 지정해 주세요.")
    database = Path(app.config["DB_PATH"]).expanduser().resolve()
    if not database.is_file():
        raise RuntimeError("DB_PATH의 DB 파일이 없습니다. DB 담당자가 제공한 DB를 먼저 준비해 주세요.")
    app.config["DB_PATH"] = str(database)
    app.config["CALENDAR_IMAGE_DIR"] = str(Path(app.config["CALENDAR_IMAGE_DIR"]).expanduser().resolve())
    # API 프로세스당 DB 하나. 스키마·초기 데이터를 자동 생성하거나 변경하지 않는다.
    engine = make_engine(str(database))
    configure(engine)
    app.extensions["calendar_db_engine"] = engine
    register_error_handlers(app)
    app.register_blueprint(bp)
    return app
