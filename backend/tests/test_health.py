from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.main import app

client = TestClient(app)


def test_settings_loaded() -> None:
    settings = get_settings()
    assert settings.APP_NAME == "PartSync API"
    assert "partsync_dev" in settings.DATABASE_URL
    assert "http://localhost:3000" in settings.cors_origins_list


def test_database_session_select_one() -> None:
    db = SessionLocal()
    try:
        result = db.execute(text("SELECT 1")).scalar()
        assert result == 1
    finally:
        db.close()


def test_health_root_endpoint() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["database"] == "connected"
    assert isinstance(payload["postgis"], bool)


def test_health_v1_endpoint() -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["database"] == "connected"
    assert isinstance(payload["postgis"], bool)
