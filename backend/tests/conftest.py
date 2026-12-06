from fastapi.testclient import TestClient

from app.api.deps import get_auth_store
from app.main import app
from app.services.auth_store import AuthStore


def logged_in_client(username: str = "tester", auth_store: AuthStore | None = None) -> TestClient:
    """메모리 사용자 저장소에 가입한 뒤 토큰을 기본 헤더로 넣은 TestClient를 돌려줍니다.

    같은 auth_store를 넘기면 여러 사용자가 한 저장소를 함께 씁니다.
    """
    if auth_store is None:
        auth_store = AuthStore(":memory:")
    app.dependency_overrides[get_auth_store] = lambda: auth_store
    http = TestClient(app)
    res = http.post("/api/auth/signup", json={"username": username, "password": "password123"})
    assert res.status_code == 201, res.text
    http.headers["Authorization"] = f"Bearer {res.json()['token']}"
    return http
