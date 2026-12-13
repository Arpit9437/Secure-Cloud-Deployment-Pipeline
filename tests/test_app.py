from fastapi.testclient import TestClient

from app.main import app, pod_hostname


client = TestClient(app)


def test_root_status():
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["status"] == "running"
    assert response.json()["service"] == "secure-cloud-deployment"


def test_root_identity():
    response = client.get("/")
    assert response.json()["pod"] == pod_hostname()


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
    assert isinstance(response.json()["pid"], int)


def test_version_default(monkeypatch):
    monkeypatch.delenv("APP_VERSION", raising=False)
    response = client.get("/version")
    assert response.status_code == 200
    assert response.json()["version"] == "local"


def test_version_override(monkeypatch):
    monkeypatch.setenv("APP_VERSION", "test-v1")
    response = client.get("/version")
    assert response.json()["version"] == "test-v1"


def test_version_hostname(monkeypatch):
    monkeypatch.setenv("APP_VERSION", "test-v1")
    response = client.get("/version")
    assert response.json()["hostname"] == pod_hostname()


def test_unknown_path():
    response = client.get("/unknown")
    assert response.status_code == 404


def test_unsupported_method():
    response = client.post("/health")
    assert response.status_code == 405
