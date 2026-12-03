from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_reports_app_ok_and_unconfigured_backends():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"app": "ok", "database": "not_configured", "model_backend": "not_configured"}


def test_docs_page_is_served():
    response = client.get("/docs")

    assert response.status_code == 200
    assert "swagger" in response.text.lower()
