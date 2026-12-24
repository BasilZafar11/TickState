import os
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

import api.main as api_main
from api.main import app
from api.db import Base, get_db
from api.model_loader import get_model, init_model

TEST_DB_FILE = "test_fraud.db"
TEST_DB_URL = f"sqlite:///{TEST_DB_FILE}"
test_engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="session", autouse=True)
def setup_test_environment():
    os.environ["API_KEY"] = "test-secret-key-12345"
    os.environ["MODEL_PATH"] = "model/isolation_forest.pkl"
    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)
    init_model("model/isolation_forest.pkl")
    app.dependency_overrides[get_db] = override_get_db
    yield
    Base.metadata.drop_all(bind=test_engine)
    if os.path.exists(TEST_DB_FILE):
        try:
            os.remove(TEST_DB_FILE)
        except Exception:
            pass


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_model_bundle_loaded():
    bundle = get_model()
    assert bundle.is_loaded is True
    assert bundle.model is not None
    assert bundle.scaler is not None
    assert len(bundle.feature_cols) == 30
    assert "Time" in bundle.feature_cols
    assert "Amount" in bundle.feature_cols
    assert isinstance(bundle.threshold, float)


def test_score_transaction_inference():
    bundle = get_model()
    sample_transaction = {col: 0.0 for col in bundle.feature_cols}
    sample_transaction["Time"] = 100.0
    sample_transaction["Amount"] = 25.50

    result = bundle.score_transaction(sample_transaction)
    assert "anomaly_score" in result
    assert "is_fraud" in result
    assert "threshold_used" in result
    assert isinstance(result["anomaly_score"], float)
    assert isinstance(result["is_fraud"], bool)
    assert result["threshold_used"] == bundle.threshold


def test_health_endpoint(client):
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["model_loaded"] is True
    assert "status" in data
    assert "database" in data
    assert "timestamp" in data


def test_score_endpoint_unauthorized(client):
    sample_payload = {col: 0.0 for col in get_model().feature_cols}
    response = client.post("/score", json=sample_payload)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "ApiKey"
    assert response.json()["code"] == "unauthorized"
    assert response.json()["request_id"] == response.headers["X-Request-ID"]


def test_score_endpoint_invalid_key(client):
    sample_payload = {col: 0.0 for col in get_model().feature_cols}
    response = client.post(
        "/score",
        headers={"X-API-Key": "wrong-key"},
        json=sample_payload,
    )
    assert response.status_code == 401


def test_score_endpoint_success(client):
    sample_payload = {col: 0.0 for col in get_model().feature_cols}
    sample_payload["Time"] = 406.0
    sample_payload["Amount"] = 120.00
    sample_payload["transaction_id"] = "test-uuid-9999"

    response = client.post(
        "/score",
        headers={"X-API-Key": "test-secret-key-12345"},
        json=sample_payload,
    )
    assert response.status_code == 200
    UUID(response.headers["X-Request-ID"])
    assert float(response.headers["X-Process-Time-Ms"]) >= 0
    data = response.json()
    assert data["transaction_id"] == "test-uuid-9999"
    assert isinstance(data["anomaly_score"], float)
    assert isinstance(data["is_fraud"], bool)
    assert isinstance(data["threshold_used"], float)
    assert "scored_at" in data


def test_metrics_endpoint(client):
    response = client.get(
        "/metrics",
        headers={"X-API-Key": "test-secret-key-12345"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "total_scored" in data
    assert "total_flagged_fraud" in data
    assert "fraud_rate_percentage" in data
    assert data["total_scored"] >= 1


@pytest.mark.parametrize(
    ("field", "value"),
    [("Amount", -1), ("Time", -1), ("V1", "Infinity"), ("V28", "NaN"), ("transaction_id", "x" * 65), ("actual_label", 2)],
)
def test_invalid_score_fields(client, field, value):
    payload = {col: 0.0 for col in get_model().feature_cols}
    payload[field] = value
    response = client.post("/score", json=payload, headers={"X-API-Key": os.environ["API_KEY"]})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["request_id"] == response.headers["X-Request-ID"]
    assert body["issues"][0]["location"] == ["body", field]
    assert "input" not in body["issues"][0]


def test_readiness_requires_database_and_model(client, monkeypatch):
    monkeypatch.setattr(api_main, "check_db_health", lambda: True)
    assert client.get("/ready").status_code == 200

    with monkeypatch.context() as health_check:
        health_check.setattr(api_main, "check_db_health", lambda: False)
        response = client.get("/ready")
        assert response.status_code == 503
        assert response.json()["request_id"] == response.headers["X-Request-ID"]
        assert client.get("/health").json()["status"] == "degraded"

    monkeypatch.setattr(app.state, "model_bundle", None)
    assert client.get("/ready").status_code == 503


@pytest.mark.parametrize(
    ("exception", "status_code", "code"),
    [
        (OperationalError(None, None, RuntimeError("private database error")), 503, "service_unavailable"),
        (RuntimeError("private database error"), 500, "internal_server_error"),
    ],
)
def test_score_errors_do_not_expose_internal_details(client, monkeypatch, exception, status_code, code):
    def fail_to_save(**kwargs):
        raise exception

    monkeypatch.setattr(api_main, "save_scored_transaction", fail_to_save)
    payload = {col: 0.0 for col in get_model().feature_cols}
    response = client.post("/score", json=payload, headers={"X-API-Key": os.environ["API_KEY"]})

    assert response.status_code == status_code
    assert response.json()["code"] == code
    assert response.json()["request_id"] == response.headers["X-Request-ID"]
    assert "private database error" not in response.text
