from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api.deps import get_analysis_store
from app.api.routes import reminders
from app.core.config import get_settings
from app.main import create_app
from app.services.reminders import ReminderStore


def test_reminders_api_schedules_and_cancels(tmp_path, monkeypatch):
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: SimpleNamespace(reminders_enabled=True)
    app.dependency_overrides[get_analysis_store] = lambda: {"demo": {"analysis_id": "demo"}}
    store = ReminderStore(tmp_path / "analysis.db")
    monkeypatch.setattr(reminders, "get_reminder_store", lambda: store)

    client = TestClient(app)
    path = "/api/analyses/demo/reminders"
    assert client.get(path).json() == {"enabled": True, "pending": []}
    payment = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=1)
    bad_body = {"payment_at": payment.replace(tzinfo=None).isoformat()}
    assert client.put(path, json=bad_body).status_code == 422
    body = {"payment_at": payment.isoformat(), "monitor_until": (payment + timedelta(days=30)).isoformat()}
    assert client.put("/api/analyses/missing/reminders", json=body).status_code == 404
    result = client.put(path, json=body)
    assert result.status_code == 200
    assert [item["kind"] for item in result.json()["pending"]] == ["payment", "periodic"]
    assert client.put(path, json=body).json() == result.json()
    assert client.get(path).json() == result.json()
    assert client.delete(path).json() == {"enabled": True, "pending": []}


def test_reminders_api_is_disabled_without_smtp():
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: SimpleNamespace(reminders_enabled=False)
    client = TestClient(app)
    path = "/api/analyses/demo/reminders"
    assert client.get(path).json() == {"enabled": False, "pending": []}
    response = client.put(path, json={"payment_at": "2027-01-01T12:00:00+09:00"})
    assert response.status_code == 503
