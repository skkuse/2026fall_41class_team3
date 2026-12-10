"""frontend/dist 서빙 (api/frontend.py). 임시 dist 와 가짜 API 라우트 하나만 쓴다."""
import pytest
from flask import Flask, jsonify

from api.frontend import register_frontend


@pytest.fixture
def dist(tmp_path):
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<html>app</html>", encoding="utf-8")
    (root / "assets" / "index-abc123.js").write_text("console.log(1)", encoding="utf-8")
    (root / "map.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    return root


def make_app(dist):
    app = Flask(__name__)

    @app.get("/api/ping")
    def ping():
        return jsonify(ok=True)

    return app, register_frontend(app, dist)


@pytest.fixture
def client(dist):
    app, registered = make_app(dist)
    assert registered
    return app.test_client()


def test_root_and_app_routes_return_index(client):
    for path in ("/", "/chat", "/calendar/2026"):         # 새로고침, 딥링크
        r = client.get(path)
        assert r.status_code == 200 and b"app" in r.data
        assert r.headers["Cache-Control"] == "no-cache"


def test_static_files_served_with_cache(client):
    r = client.get("/assets/index-abc123.js")
    assert r.status_code == 200 and r.data == b"console.log(1)"
    assert "max-age=31536000" in r.headers["Cache-Control"]
    assert client.get("/map.svg").status_code == 200


def test_missing_asset_is_404_not_index(client):
    assert client.get("/assets/missing.js").status_code == 404


def test_api_routes_win_and_unknown_api_is_404(client):
    assert client.get("/api/ping").get_json() == {"ok": True}
    r = client.get("/api/unknown")
    assert r.status_code == 404 and b"app" not in r.data
    assert client.get("/api").status_code == 404


def test_path_traversal_is_not_served(client):
    for path in ("/../secret.txt", "/assets/../../secret.txt", "/%2e%2e/secret.txt", "/assets/..%2f..%2fsecret.txt"):
        r = client.get(path)
        assert b"secret" not in r.data


def test_no_dist_registers_nothing(tmp_path):
    app, registered = make_app(tmp_path / "nothing")
    assert registered is False
    c = app.test_client()
    assert c.get("/").status_code == 404 and c.get("/api/ping").status_code == 200


def test_dist_dir_from_env(monkeypatch, dist):
    monkeypatch.setenv("FRONTEND_DIST", str(dist))
    app = Flask(__name__)
    assert register_frontend(app) is True
    assert app.test_client().get("/").status_code == 200
