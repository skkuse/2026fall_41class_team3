"""지도 통합 테스트: 진짜 DB(임시 SQLite)와 지도 코드를 연결해 확인한다. 카카오만 가짜 응답으로 바꾼다

단위 테스트가 가짜 DB 로 확인하지 못하는 것을 본다
- 좋아요 API 로 저장한 결과가 장소 검색 결과(좋아요 수, 내 좋아요, 정렬)에 반영되는가
- 사용자별로 분리되는가
- DB 규칙(CASCADE, CHECK)이 실제로 지켜지는가
SQLAlchemy 가 없으면 전체를 건너뛴다
"""
import base64
import os
import pathlib
import sys

import pytest
from flask import Flask

os.environ.setdefault("DB_SECRET_KEY", base64.b64encode(b"k" * 32).decode())
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

pytest.importorskip("sqlalchemy")

from api import guards, map_places  # noqa: E402
from api.errors import register_error_handlers  # noqa: E402
from db import configure, init_db, make_engine  # noqa: E402
from db.user import create_user  # noqa: E402
from services import kakao_local  # noqa: E402
from tools import places  # noqa: E402

NATURAL = "자연과학"
HUMANITIES = "인문사회"


# --- 준비 ----------------------------------------------------------------------
def doc(n, **overrides):
    """카카오 응답 문서 한 건. distance 는 번호가 클수록 멀다 (카카오는 거리순으로 준다)"""
    d = {"id": str(n), "place_name": f"장소{n}", "category_name": "음식점 > 카페", "category_group_code": "CE7",
         "phone": "", "address_name": f"지번주소{n}", "road_address_name": f"도로명주소{n}",
         "x": "126.975", "y": "37.295", "place_url": f"http://place.map.kakao.com/{n}", "distance": str(n * 10)}
    d.update(overrides)
    return d


def url(place_id):
    return f"http://place.map.kakao.com/{place_id}"


@pytest.fixture
def engine(tmp_path):
    engine = make_engine(str(tmp_path / "t.db"))
    init_db(engine)
    configure(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def users(engine):
    """사용자 두 명의 id"""
    return create_user("a@skku.edu")["id"], create_user("b@skku.edu")["id"]


@pytest.fixture
def kakao(monkeypatch):
    """카카오 검색 결과를 정해 두는 가짜. kakao.docs 에 문서를 넣으면 검색할 때 그대로 돌려준다"""
    class Fake:
        docs = [doc(n) for n in range(1, 11)]
    monkeypatch.setattr(kakao_local, "collect_pages", lambda *args, **kwargs: list(Fake.docs))
    return Fake


@pytest.fixture(autouse=True)
def reset_rate_limiter():
    map_places.rate_limiter.clear()
    yield
    map_places.rate_limiter.clear()


@pytest.fixture
def app(engine):
    app = Flask(__name__)
    app.config.update(SECRET_KEY="test", TESTING=True)
    register_error_handlers(app)
    app.register_blueprint(map_places.bp)
    return app


def client_for(app, user_id):
    """그 사용자로 로그인한 클라이언트 (세션 쿠키에 user_id 를 직접 넣는다)"""
    client = app.test_client()
    with client.session_transaction() as sess:
        sess[guards.SESSION_KEY] = user_id
    return client


def like(user_id, place_id, campus=NATURAL, memo=None):
    from db.likes import insert_like
    assert insert_like(user_id, str(place_id), url(place_id), campus, memo) is True


def search(user_id, **context):
    """키워드 검색 한 번. (content, artifact) 반환"""
    return places.search_places("keyword", "카페", {"user_id": user_id, "campus": NATURAL, **context})


def by_id(artifact):
    return {p["place_id"]: p for p in artifact["places"]}


def order(artifact):
    return [p["place_id"] for p in artifact["places"]]


# --- 1. DB 의 좋아요가 검색 결과에 반영된다 ----------------------------------------
def test_search_attaches_like_count_and_my_flag(users, kakao):
    a, b = users
    like(a, 3)
    like(b, 3)
    like(b, 5)
    _, artifact = search(a)
    found = by_id(artifact)
    assert (found["3"]["like_count"], found["3"]["liked_by_me"]) == (2, True)
    assert (found["5"]["like_count"], found["5"]["liked_by_me"]) == (1, False)    # b 만 눌렀다
    assert (found["1"]["like_count"], found["1"]["liked_by_me"]) == (0, False)


def test_search_boosts_top_liked_places_above_api_order(users, kakao):
    a, b = users
    like(a, 8)
    like(b, 8)          # 8번: 2명
    like(a, 6)          # 6번: 1명
    like(a, 9)          # 9번: 1명
    like(a, 2)          # 2번: 1명 (상단 3개를 넘는다)
    _, artifact = search(a)
    assert order(artifact)[:3] == ["8", "2", "6"]       # 좋아요 수 내림차순, 같으면 API(거리) 순서
    assert order(artifact)[3:] == ["1", "3", "4", "5", "7", "9", "10"]    # 나머지는 API 순서


def test_search_without_any_likes_keeps_api_order(users, kakao):
    a, _ = users
    _, artifact = search(a)
    assert order(artifact) == [str(n) for n in range(1, 11)]
    assert all(p["like_count"] == 0 and p["liked_by_me"] is False for p in artifact["places"])


def test_anonymous_search_sees_counts_but_no_my_flag(users, kakao):
    a, _ = users
    like(a, 4)
    _, artifact = search(None)
    assert by_id(artifact)["4"]["like_count"] == 1
    assert all(p["liked_by_me"] is False for p in artifact["places"])
    assert order(artifact)[0] == "4"                    # 비로그인에게도 좋아요 정렬은 적용된다


def test_artifact_never_exposes_who_liked(users, kakao):
    a, b = users
    like(a, 1)
    like(b, 1)
    _, artifact = search(a)
    for p in artifact["places"]:
        assert set(p) == {"place_id", "name", "address", "lat", "lng", "distance_m", "place_url", "phone",
                          "category", "like_count", "liked_by_me"}


def test_search_falls_back_to_api_order_when_db_fails(users, kakao, monkeypatch):
    import db.likes
    a, _ = users
    like(a, 9)

    def locked():
        from db.errors import DbError
        raise DbError("locked")
    monkeypatch.setattr(db.likes, "session_scope", locked)
    _, artifact = search(a)
    assert order(artifact) == [str(n) for n in range(1, 11)]       # 정렬 없이 API 순서
    assert all(p["like_count"] is None and p["liked_by_me"] is False for p in artifact["places"])


# --- 2. 좋아요 API 와 검색이 같은 DB 를 본다 ----------------------------------------
def test_like_via_api_shows_up_in_next_search(app, users, kakao):
    a, b = users
    res = client_for(app, a).put("/api/places/7/like", json={"place_url": url(7), "campus": NATURAL, "memo": "조용함"})
    assert res.get_json() == {"place_id": "7", "created": True, "memo": "조용함"}
    _, mine = search(a)
    _, theirs = search(b)
    assert (by_id(mine)["7"]["like_count"], by_id(mine)["7"]["liked_by_me"]) == (1, True)
    assert (by_id(theirs)["7"]["like_count"], by_id(theirs)["7"]["liked_by_me"]) == (1, False)
    assert order(mine)[0] == "7" and order(theirs)[0] == "7"


def test_unlike_via_api_removes_boost_in_next_search(app, users, kakao):
    a, _ = users
    client = client_for(app, a)
    client.put("/api/places/7/like", json={"place_url": url(7), "campus": NATURAL})
    assert order(search(a)[1])[0] == "7"
    assert client.delete("/api/places/7/like").get_json() == {"place_id": "7", "deleted": True}
    _, artifact = search(a)
    assert order(artifact) == [str(n) for n in range(1, 11)]
    assert by_id(artifact)["7"]["like_count"] == 0


def test_second_put_does_not_double_count(app, users, kakao):
    a, _ = users
    client = client_for(app, a)
    assert client.put("/api/places/7/like", json={"place_url": url(7), "campus": NATURAL}).get_json()["created"] is True
    assert client.put("/api/places/7/like", json={"place_url": url(7), "campus": NATURAL}).get_json()["created"] is False
    assert by_id(search(a)[1])["7"]["like_count"] == 1


def test_my_likes_api_and_tool_text_show_the_same_saved_places(app, users):
    a, _ = users
    client = client_for(app, a)
    client.put("/api/places/7/like", json={"place_url": url(7), "campus": NATURAL, "memo": "조용한 카페"})
    client.put("/api/places/8/like", json={"place_url": url(8), "campus": HUMANITIES})
    items = client.get("/api/me/place-likes").get_json()["items"]
    assert {i["place_id"] for i in items} == {"7", "8"}
    content = places.my_likes_content(None, {"user_id": a})
    assert "2건" in content and "조용한 카페" in content and url(8) in content    # 메모가 없으면 place_url 을 보여 준다
    only_human = client.get("/api/me/place-likes", query_string={"campus": HUMANITIES}).get_json()["items"]
    assert [i["place_id"] for i in only_human] == ["8"]
    assert "1건" in places.my_likes_content(HUMANITIES, {"user_id": a})


# --- 3. 사용자 분리 -----------------------------------------------------------------
def test_users_cannot_see_or_delete_each_others_likes(app, users):
    a, b = users
    client_a, client_b = client_for(app, a), client_for(app, b)
    client_a.put("/api/places/7/like", json={"place_url": url(7), "campus": NATURAL, "memo": "a 의 메모"})
    assert client_b.get("/api/me/place-likes").get_json() == {"items": []}
    assert client_b.delete("/api/places/7/like").get_json()["deleted"] is False      # b 에게는 지울 것이 없다
    assert len(client_a.get("/api/me/place-likes").get_json()["items"]) == 1          # a 의 좋아요는 그대로
    assert "a 의 메모" not in places.my_likes_content(None, {"user_id": b})


def test_unauthenticated_requests_are_rejected_and_save_nothing(app, users):
    from db.likes import count_user_likes
    a, _ = users
    anonymous = app.test_client()
    assert anonymous.put("/api/places/7/like", json={"place_url": url(7), "campus": NATURAL}).status_code == 401
    assert anonymous.delete("/api/places/7/like").status_code == 401
    assert anonymous.get("/api/me/place-likes").status_code == 401
    assert count_user_likes(a) == 0


def test_cookie_of_deleted_user_is_rejected(app, users, engine):
    from sqlalchemy import text
    a, _ = users
    client = client_for(app, a)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM app_user WHERE user_id = :u"), {"u": a})
    assert client.get("/api/me/place-likes").status_code == 401


# --- 4. DB 규칙이 실제로 지켜진다 -----------------------------------------------------
def test_deleting_a_user_removes_their_likes(users, engine, kakao):
    from sqlalchemy import text
    a, b = users
    like(a, 3)
    like(b, 3)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM app_user WHERE user_id = :u"), {"u": a})      # CASCADE
    assert by_id(search(b)[1])["3"]["like_count"] == 1


def test_db_rejects_invalid_campus_and_mismatched_url(users, engine):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    a, _ = users
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO like_place (user_id, place_id, place_url, campus) "
                              "VALUES (:u, '1', :url, '서울')"), {"u": a, "url": url(1)})
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO like_place (user_id, place_id, place_url, campus) "
                              "VALUES (:u, '1', :url, '자연과학')"), {"u": a, "url": url(2)})


def test_one_row_per_user_and_place(users, engine):
    from sqlalchemy import text
    a, _ = users
    like(a, 3)
    from db.likes import insert_like
    assert insert_like(a, "3", url(3), NATURAL, "메모") is False         # 두 번째는 새 행이 아니라 메모 갱신
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM like_place WHERE user_id = :u"), {"u": a}).scalar() == 1


# --- 5. 한 사용자가 모든 단계를 지나가는 흐름 -----------------------------------------------
def test_full_flow_search_like_search_unlike(app, users, kakao):
    """검색 → 좋아요 → 다시 검색(상단, 내 좋아요) → 다른 사용자 검색(상단, 내 좋아요 아님) → 취소 → 원래대로"""
    a, b = users
    client = client_for(app, a)
    assert order(search(a)[1])[:3] == ["1", "2", "3"]
    client.put("/api/places/9/like", json={"place_url": url(9), "campus": NATURAL})
    _, after = search(a)
    assert order(after)[0] == "9" and by_id(after)["9"]["liked_by_me"] is True
    _, other = search(b)
    assert order(other)[0] == "9" and by_id(other)["9"]["liked_by_me"] is False
    client.delete("/api/places/9/like")
    assert order(search(a)[1]) == [str(n) for n in range(1, 11)]
