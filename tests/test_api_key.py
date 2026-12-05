"""Only Backend may call the model once a key is set (05/12/2026)."""

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app

client = TestClient(app)
KEY = "test-key-123"


@pytest.fixture
def with_key(monkeypatch):
    monkeypatch.setattr(settings, "SERVICE_API_KEY", KEY)


def test_without_a_key_configured_nothing_changes():
    assert settings.SERVICE_API_KEY == ""
    assert client.get("/api/v1/meta/catalog").status_code == 200
    assert client.get("/chat").status_code == 200


def test_health_stays_open(with_key):
    assert client.get("/health").status_code == 200


def test_api_refuses_a_call_without_the_key(with_key):
    assert client.get("/api/v1/meta/catalog").status_code == 401
    response = client.post("/api/v1/chat/ask", json={"message": "máy lạnh không lạnh"})
    assert response.status_code == 401


def test_api_refuses_a_wrong_key(with_key):
    response = client.get("/api/v1/meta/catalog", headers={"X-API-Key": "wrong"})
    assert response.status_code == 401


def test_api_answers_with_the_right_key(with_key):
    response = client.get("/api/v1/meta/catalog", headers={"X-API-Key": KEY})
    assert response.status_code == 200


def test_docs_and_chat_page_are_gone_with_a_key(with_key):
    for path in ("/docs", "/redoc", "/openapi.json", "/chat", "/chat/"):
        assert client.get(path, headers={"X-API-Key": KEY}).status_code == 404
        assert client.get(path).status_code == 404


def test_the_refusal_says_nothing_secret(with_key):
    body = client.get("/api/v1/meta/catalog").text
    assert KEY not in body
