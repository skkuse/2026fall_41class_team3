"""빌드된 프론트엔드(frontend/dist)를 Flask가 함께 서빙한다.

화면과 API가 같은 주소가 되므로 세션 쿠키 로그인이 그대로 동작하고 서버를 하나만 띄우면 된다.
dist 가 없으면 아무것도 등록하지 않아 개발 방식(Vite 개발 서버 + 프록시)은 그대로다.
dist 위치: 환경변수 FRONTEND_DIST, 없으면 저장소의 frontend/dist
"""
import logging
import os
from pathlib import Path

from flask import abort, send_from_directory

logger = logging.getLogger(__name__)

DEFAULT_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
ASSET_MAX_AGE = 60 * 60 * 24 * 365   # assets/ 파일명에는 내용 해시가 들어 있어 오래 캐시해도 된다


def dist_dir() -> Path:
    configured = os.environ.get("FRONTEND_DIST")
    return Path(configured).expanduser().resolve() if configured else DEFAULT_DIST


def register_frontend(app, dist: Path | None = None) -> bool:
    """dist/index.html 이 있으면 정적 파일과 SPA 라우트를 등록한다. 등록했으면 True."""
    root = (dist or dist_dir()).resolve()
    if not (root / "index.html").is_file():
        logger.info("프론트엔드 빌드(%s)가 없어 화면은 서빙하지 않습니다 (API만 동작).", root)
        return False

    def index():
        response = send_from_directory(root, "index.html", max_age=0)
        response.headers["Cache-Control"] = "no-cache"
        return response

    def page(path: str):
        if path == "api" or path.startswith("api/"):
            abort(404)                                    # 없는 API 경로를 화면으로 덮지 않는다
        if (root / path).is_file():                       # 경로 이탈은 send_from_directory 가 막는다
            age = ASSET_MAX_AGE if path.startswith("assets/") else 3600
            return send_from_directory(root, path, max_age=age)
        if "." in path.rsplit("/", 1)[-1]:
            abort(404)                                    # 없는 파일(js, css, 이미지)은 404
        return index()                                    # 그 외는 앱 화면(새로고침, 딥링크)

    app.add_url_rule("/", "frontend_index", index)
    app.add_url_rule("/<path:path>", "frontend_page", page)
    logger.info("프론트엔드 서빙: %s", root)
    return True
