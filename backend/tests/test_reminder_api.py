from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_analysis_store, get_reminder_store
from app.core.config import get_settings
from app.main import app
from app.services.analysis_store import AnalysisStore
from app.services.auth_store import AuthStore
from app.services.reminders import ReminderStore
from tests.conftest import logged_in_client

PATH = "/api/analyses/demo/reminders"


@pytest.fixture
def reminder_clients(tmp_path):
    analyses = AnalysisStore(":memory:")
    auth = AuthStore(":memory:")
    reminders = ReminderStore(tmp_path / "analysis.db")
    previous_overrides = app.dependency_overrides.copy()
    try:
        app.dependency_overrides[get_settings] = lambda: SimpleNamespace(reminders_enabled=True)
        app.dependency_overrides[get_analysis_store] = lambda: analyses
        app.dependency_overrides[get_reminder_store] = lambda: reminders
        owner = logged_in_client("owner", auth)
        other = logged_in_client("other", auth)
        user_id = owner.get("/api/auth/me").json()["user_id"]
        analyses.save("demo", datetime.now(timezone.utc).isoformat(), {}, {}, [], user_id=user_id)
        yield owner, other
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)


def reminder_body():
    payment = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=1)
    return {
        "payment_at": payment.isoformat(),
        "monitor_until": (payment + timedelta(days=30)).isoformat(),
    }


def test_reminders_api_schedules_and_cancels(reminder_clients):
    owner, _ = reminder_clients
    assert owner.get(PATH).json() == {"enabled": True, "pending": []}
    body = reminder_body()
    naive_payment = datetime.fromisoformat(body["payment_at"]).replace(tzinfo=None)
    assert owner.put(PATH, json={"payment_at": naive_payment.isoformat()}).status_code == 422
    result = owner.put(PATH, json=body)
    assert result.status_code == 200
    assert [item["kind"] for item in result.json()["pending"]] == ["payment", "periodic"]
    assert owner.put(PATH, json=body).json() == result.json()
    assert owner.get(PATH).json() == result.json()
    assert owner.delete(PATH).json() == {"enabled": True, "pending": []}


@pytest.mark.parametrize("method", ["GET", "PUT", "DELETE"])
def test_reminders_api_enforces_login_and_analysis_ownership(reminder_clients, method):
    owner, other = reminder_clients
    body = reminder_body()
    expected = owner.put(PATH, json=body)
    assert expected.status_code == 200
    kwargs = {"json": body} if method == "PUT" else {}
    assert TestClient(app).request(method, PATH, **kwargs).status_code == 401
    missing = owner.request(method, "/api/analyses/missing/reminders", **kwargs)
    forbidden = other.request(method, PATH, **kwargs)
    assert missing.status_code == forbidden.status_code == 404
    assert missing.json() == forbidden.json()
    assert owner.get(PATH).json() == expected.json()


def test_reminders_api_is_disabled_without_smtp(reminder_clients):
    owner, _ = reminder_clients
    app.dependency_overrides[get_settings] = lambda: SimpleNamespace(reminders_enabled=False)
    empty = {"enabled": False, "pending": []}
    assert owner.get(PATH).json() == empty
    assert owner.delete(PATH).json() == empty
    assert owner.put(PATH, json=reminder_body()).status_code == 503
