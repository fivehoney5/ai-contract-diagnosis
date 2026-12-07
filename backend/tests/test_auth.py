import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_analysis_engine, get_analysis_store, get_auth_store
from app.main import app
from app.services.analysis_store import AnalysisStore
from app.services.auth_store import AuthStore, hash_password, verify_password
from tests.conftest import logged_in_client
from tests.test_analyses import Calls, fake_engine

FORM = {"address": "가상 주소", "property_type": "아파트", "deposit": "300000000"}
REGISTRY = [("registry_file", ("등기부.pdf", b"%PDF", "application/pdf"))]


@pytest.fixture
def auth():
    store = AuthStore(":memory:")
    app.dependency_overrides[get_auth_store] = lambda: store
    yield TestClient(app), store
    app.dependency_overrides.clear()


def _signup(http, username="alice", password="password123"):
    return http.post("/api/auth/signup", json={"username": username, "password": password})


def test_password_hash_never_stores_plain_text():
    stored = hash_password("password123")
    assert stored.startswith("scrypt$") and "password123" not in stored
    assert verify_password("password123", stored)
    assert not verify_password("password124", stored)
    assert hash_password("password123") != stored  # 사용자마다 salt가 달라 해시도 다름
    assert not verify_password("password123", "망가진 값")


def test_signup_returns_token_that_works(auth):
    http, store = auth
    res = _signup(http)
    assert res.status_code == 201
    body = res.json()
    assert body["user"]["username"] == "alice" and body["token"]

    me = http.get("/api/auth/me", headers={"Authorization": f"Bearer {body['token']}"})
    assert me.status_code == 200 and me.json()["username"] == "alice"

    # DB에는 비밀번호 원문도, 토큰 원문도 없음
    with store._conn() as conn:
        password_hash = conn.execute("SELECT password_hash FROM users").fetchone()[0]
        token_hash = conn.execute("SELECT token_hash FROM sessions").fetchone()[0]
    assert "password123" not in password_hash and token_hash != body["token"]


def test_signup_rejects_duplicate_and_bad_input(auth):
    http, _ = auth
    assert _signup(http).status_code == 201
    dup = _signup(http, password="different123")
    assert dup.status_code == 409 and "이미 쓰고 있는 아이디" in dup.json()["detail"]
    assert _signup(http, username="ab").status_code == 422  # 너무 짧음
    assert _signup(http, username="한글아이디").status_code == 422  # 영문·숫자·밑줄만
    assert _signup(http, username="bob", password="short").status_code == 422  # 8자 미만


def test_login_success_and_same_message_for_wrong_password_or_unknown_user(auth):
    http, _ = auth
    _signup(http)
    ok = http.post("/api/auth/login", json={"username": "alice", "password": "password123"})
    assert ok.status_code == 200 and ok.json()["token"]

    wrong = http.post("/api/auth/login", json={"username": "alice", "password": "wrongpass1"})
    unknown = http.post("/api/auth/login", json={"username": "nobody", "password": "password123"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["detail"] == unknown.json()["detail"]  # 어느 쪽이 틀렸는지 알려 주지 않음


def test_logout_invalidates_only_that_token(auth):
    http, _ = auth
    first = _signup(http).json()["token"]
    second = http.post("/api/auth/login", json={"username": "alice", "password": "password123"}).json()["token"]

    assert http.post("/api/auth/logout", headers={"Authorization": f"Bearer {first}"}).status_code == 204
    assert http.get("/api/auth/me", headers={"Authorization": f"Bearer {first}"}).status_code == 401
    assert http.get("/api/auth/me", headers={"Authorization": f"Bearer {second}"}).status_code == 200


def test_missing_bad_or_expired_token_is_401(auth):
    http, store = auth
    token = _signup(http).json()["token"]
    assert http.get("/api/auth/me").status_code == 401
    bad = http.get("/api/auth/me", headers={"Authorization": "Bearer not-a-real-token"})
    assert bad.status_code == 401 and bad.headers["www-authenticate"] == "Bearer"

    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(timespec="seconds")
    with store._conn() as conn:
        conn.execute("UPDATE sessions SET expires_at = ?", (past,))
    assert http.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


@pytest.fixture
def two_users():
    """같은 분석 저장소와 사용자 저장소를 쓰는 두 사용자."""
    calls = Calls()
    analyses = AnalysisStore(":memory:")
    users = AuthStore(":memory:")
    app.dependency_overrides[get_analysis_engine] = lambda: fake_engine(calls)
    app.dependency_overrides[get_analysis_store] = lambda: analyses
    alice = logged_in_client("alice", users)
    bob = logged_in_client("bob", users)
    yield alice, bob, analyses
    app.dependency_overrides.clear()


def test_analysis_endpoints_require_login(two_users):
    alice, _, _ = two_users
    analysis_id = alice.post("/api/analyses", data=FORM).json()["analysis_id"]
    anonymous = TestClient(app)
    assert anonymous.post("/api/analyses", data=FORM).status_code == 401
    assert anonymous.get("/api/analyses").status_code == 401
    assert anonymous.get(f"/api/analyses/{analysis_id}").status_code == 401
    assert anonymous.post(f"/api/analyses/{analysis_id}/recheck", files=REGISTRY).status_code == 401


def test_users_only_see_and_recheck_their_own_analyses(two_users):
    alice, bob, _ = two_users
    first = alice.post("/api/analyses", data=FORM).json()["analysis_id"]
    bob_id = bob.post("/api/analyses", data={**FORM, "address": "밥의 주소"}).json()["analysis_id"]

    assert [r["analysis_id"] for r in alice.get("/api/analyses").json()] == [first]
    assert [r["analysis_id"] for r in bob.get("/api/analyses").json()] == [bob_id]

    # 남의 분석은 있는지조차 알 수 없게 404
    assert bob.get(f"/api/analyses/{first}").status_code == 404
    assert bob.post(f"/api/analyses/{first}/recheck", files=REGISTRY).status_code == 404

    recheck = alice.post(f"/api/analyses/{first}/recheck", files=REGISTRY)
    assert recheck.status_code == 201 and recheck.json()["recheck_of"] == first
    assert {r["analysis_id"] for r in alice.get("/api/analyses").json()} == {first, recheck.json()["analysis_id"]}
    assert len(bob.get("/api/analyses").json()) == 1


def test_old_database_gets_user_column_and_old_rows_stay_hidden(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.execute("""CREATE TABLE analyses (analysis_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, grade TEXT,
                        input_json TEXT NOT NULL, result_json TEXT NOT NULL, notes_json TEXT NOT NULL,
                        recheck_of TEXT, comparison_json TEXT)""")
        conn.execute("INSERT INTO analyses VALUES ('old', '2026-12-01T10:00:00+09:00', '주의', '{}', '{}', '[]', NULL, NULL)")
    store = AnalysisStore(path)
    store.save("mine", "2026-12-06T10:00:00+09:00", {}, {"grade": "안전"}, [], user_id=1)

    assert [r["analysis_id"] for r in store.list_recent(user_id=1)] == ["mine"]
    assert store.get("old", user_id=1) is None
    assert store.get("mine", user_id=2) is None
    assert store.get("mine", user_id=1)["analysis_id"] == "mine"


def test_auth_store_shares_database_file_with_analyses(tmp_path):
    path = tmp_path / "service.db"
    AnalysisStore(path)
    users = AuthStore(path)
    user = users.create_user("alice", "password123")
    token = users.create_session(user)
    assert AuthStore(path).user_for_token(token) == user  # 서버를 다시 켜도 로그인 유지
