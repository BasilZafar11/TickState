import os
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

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
