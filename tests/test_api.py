import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier
from unittest.mock import Mock
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

import api.main as api_main
import api.scoring as scoring
from api.main import app
from api.accounts import SESSION_COOKIE
from api.auth import key_digest
from api.db import Base, DeveloperAccount, DeveloperApiKey, DeveloperSession, ScoredTransaction, get_db
from api.model_loader import get_model, init_model
from api.rate_limits import Quota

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
    os.environ["STREAM_API_KEY"] = "test-stream-key-67890"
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
def limiter(monkeypatch):
    limiter = Mock()
    limiter.is_available.return_value = True
    limiter.acquire.return_value = (True, Quota(60, 59, 60))
    limiter.window_seconds = 60
    monkeypatch.setattr(api_main, "create_rate_limiter", lambda: limiter)
    return limiter


@pytest.fixture
def client(limiter):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def account_client(limiter):
    with TestClient(app, base_url="https://testserver") as test_client:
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
        headers={"X-API-Key": os.environ["STREAM_API_KEY"]},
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
    response = client.post("/score", json=payload, headers={"X-API-Key": os.environ["STREAM_API_KEY"]})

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

    monkeypatch.setattr(scoring, "save_scored_transaction", fail_to_save)
    payload = {col: 0.0 for col in get_model().feature_cols}
    response = client.post("/score", json=payload, headers={"X-API-Key": os.environ["STREAM_API_KEY"]})

    assert response.status_code == status_code
    assert response.json()["code"] == code
    assert response.json()["request_id"] == response.headers["X-Request-ID"]
    assert "private database error" not in response.text


def test_account_session_lifecycle(account_client):
    credentials = {"email": "Developer@example.com", "password": "a long test passphrase"}
    assert account_client.get("/auth/me").status_code == 401

    registered = account_client.post("/auth/register", json=credentials)
    assert registered.status_code == 201
    profile = registered.json()
    assert profile.keys() == {"id", "email"}
    assert profile["email"] == "developer@example.com"
    assert account_client.post("/auth/register", json={**credentials, "email": profile["email"]}).status_code == 409

    failed = account_client.post("/auth/login", json={**credentials, "password": "incorrect password"})
    unknown = account_client.post("/auth/login", json={**credentials, "email": "unknown@example.com"})
    assert failed.status_code == unknown.status_code == 401
    assert failed.json()["message"] == unknown.json()["message"]

    signed_in = account_client.post("/auth/login", json=credentials)
    assert signed_in.status_code == 200
    cookie = signed_in.headers["set-cookie"]
    assert all(attribute in cookie for attribute in ("HttpOnly", "Secure", "SameSite=strict", "Max-Age=28800"))
    assert account_client.get("/auth/me").json() == profile
    first_token = account_client.cookies[SESSION_COOKIE]
    with TestingSessionLocal() as db:
        account = db.get(DeveloperAccount, profile["id"])
        session = db.scalar(select(DeveloperSession).where(DeveloperSession.account_id == account.id))
        assert account.password_hash.startswith("$argon2id$")
        assert session.token_digest != first_token

    assert account_client.post("/auth/login", json=credentials).status_code == 200
    new_token = account_client.cookies[SESSION_COOKIE]
    assert new_token != first_token
    assert account_client.get("/auth/me", headers={"Cookie": f"{SESSION_COOKIE}={first_token}"}).status_code == 401

    blocked = account_client.post("/auth/logout", headers={"Origin": "https://other.example"})
    assert blocked.status_code == 403
    assert account_client.get("/auth/me").status_code == 200

    assert account_client.post("/auth/logout", headers={"Origin": "https://testserver"}).status_code == 204
    assert account_client.get("/auth/me").status_code == 401
    assert account_client.get("/auth/me", headers={"Cookie": f"{SESSION_COOKIE}={new_token}"}).status_code == 401


def test_expired_account_session_is_rejected(account_client):
    credentials = {"email": "expired@example.com", "password": "a long test passphrase"}
    assert account_client.post("/auth/register", json=credentials).status_code == 201
    profile = account_client.post("/auth/login", json=credentials).json()
    with TestingSessionLocal() as db:
        session = db.scalar(select(DeveloperSession).where(DeveloperSession.account_id == profile["id"]))
        session.expires_at = datetime(2000, 1, 1)
        db.commit()
    assert account_client.get("/auth/me").status_code == 401


def test_developer_key_lifecycle_and_scope(account_client):
    credentials = {"email": "key-owner@example.com", "password": "a long test passphrase"}
    assert account_client.get("/auth/keys").status_code == 401
    assert account_client.post("/auth/register", json=credentials).status_code == 201
    assert account_client.post("/auth/login", json=credentials).status_code == 200
    assert account_client.post("/auth/keys", json={"name": "   "}).status_code == 422

    created = account_client.post("/auth/keys", json={"name": " Billing backend "})
    assert created.status_code == 201
    assert created.headers["Cache-Control"] == "no-store"
    key_data = created.json()
    key = key_data.pop("key")
    key_id = key_data["id"]
    assert key.startswith(key_data["prefix"])
    assert key_data["name"] == "Billing backend"
    assert key_data["scope"] == "score"
    assert key_data["last_used_at"] is None
    assert account_client.get("/auth/keys").json() == [key_data]

    with TestingSessionLocal() as db:
        assert db.get(DeveloperApiKey, key_id).token_digest == key_digest(key)

    headers = {"X-API-Key": key}
    payload = {col: 0.0 for col in get_model().feature_cols}
    assert account_client.post("/score", json=payload, headers=headers).status_code == 200
    assert account_client.get("/metrics", headers=headers).status_code == 403
    assert account_client.get("/auth/keys").json()[0]["last_used_at"] is not None

    assert account_client.post("/auth/logout").status_code == 204
    assert account_client.get("/auth/keys", headers=headers).status_code == 401
    assert account_client.post("/score", json=payload, headers=headers).status_code == 200

    other = {**credentials, "email": "other-key-owner@example.com"}
    assert account_client.post("/auth/register", json=other).status_code == 201
    assert account_client.post("/auth/login", json=other).status_code == 200
    assert account_client.get("/auth/keys").json() == []
    assert account_client.delete(f"/auth/keys/{key_id}").status_code == 404

    assert account_client.post("/auth/login", json=credentials).status_code == 200
    assert account_client.delete(f"/auth/keys/{key_id}").status_code == 204
    revoked = account_client.get("/auth/keys").json()[0]
    assert revoked["revoked_at"] is not None
    assert account_client.delete(f"/auth/keys/{key_id}").status_code == 204
    assert account_client.get("/auth/keys").json()[0] == revoked
    assert account_client.post("/score", json=payload, headers=headers).status_code == 401


def test_operator_and_stream_credentials_have_distinct_scopes(client):
    payload = {col: 0.0 for col in get_model().feature_cols}
    assert client.post("/score", json=payload, headers={"X-API-Key": os.environ["API_KEY"]}).status_code == 403
    assert client.get("/metrics", headers={"X-API-Key": os.environ["STREAM_API_KEY"]}).status_code == 403


def test_scoring_replays_original_result_and_rejects_changed_payload(client, monkeypatch):
    headers = {"X-API-Key": os.environ["STREAM_API_KEY"]}
    payload = {col: 0.0 for col in get_model().feature_cols}
    payload["transaction_id"] = "retry-test"
    first = client.post("/score", headers=headers, json=payload)
    assert first.status_code == 200

    def unexpected_model_call():
        pytest.fail("Retries should use the stored result")

    monkeypatch.setattr(scoring, "get_model", unexpected_model_call)
    retry = client.post("/score", headers=headers, json={**payload, "actual_label": None})
    assert retry.status_code == 200
    assert retry.json() == first.json()
    conflict = client.post("/score", headers=headers, json={**payload, "Amount": 1})
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "conflict"


def test_concurrent_scoring_retries_store_one_result(client, monkeypatch):
    model = get_model()
    original_score = model.score_transaction
    infer_together = Barrier(2, timeout=10)

    def score_concurrently(payload):
        infer_together.wait()
        return original_score(payload)

    monkeypatch.setattr(model, "score_transaction", score_concurrently)
    headers = {"X-API-Key": os.environ["STREAM_API_KEY"]}
    payload = {col: 0.0 for col in model.feature_cols}
    payload["transaction_id"] = "concurrent-retry-test"

    with ThreadPoolExecutor(max_workers=2) as workers:
        requests = [workers.submit(client.post, "/score", headers=headers, json=payload) for _ in range(2)]
        first, second = [request.result(timeout=15) for request in requests]
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    with TestingSessionLocal() as db:
        count = db.scalar(select(func.count()).select_from(ScoredTransaction).where(
            ScoredTransaction.transaction_id == payload["transaction_id"],
        ))
    assert count == 1


def test_scoring_identity_is_account_scoped_across_keys(account_client):
    payload = {col: 0.0 for col in get_model().feature_cols}
    payload["transaction_id"] = "account-retry-test"
    credentials = {"email": "retry-owner@example.com", "password": "a long test passphrase"}
    assert account_client.post("/auth/register", json=credentials).status_code == 201
    assert account_client.post("/auth/login", json=credentials).status_code == 200

    first_key = account_client.post("/auth/keys", json={"name": "First key"}).json()["key"]
    rotated_key = account_client.post("/auth/keys", json={"name": "Rotated key"}).json()["key"]
    first = account_client.post("/score", headers={"X-API-Key": first_key}, json=payload)
    retry = account_client.post("/score", headers={"X-API-Key": rotated_key}, json=payload)
    assert first.status_code == retry.status_code == 200
    assert retry.json() == first.json()

    other = {**credentials, "email": "other-retry-owner@example.com"}
    assert account_client.post("/auth/register", json=other).status_code == 201
    assert account_client.post("/auth/login", json=other).status_code == 200
    other_key = account_client.post("/auth/keys", json={"name": "Other account"}).json()["key"]
    changed = {**payload, "Amount": 1}
    assert account_client.post("/score", headers={"X-API-Key": other_key}, json=changed).status_code == 200
    assert account_client.post("/score", headers={"X-API-Key": os.environ["STREAM_API_KEY"]}, json=changed).status_code == 200

    with TestingSessionLocal() as db:
        count = db.scalar(select(func.count()).select_from(ScoredTransaction).where(
            ScoredTransaction.transaction_id == payload["transaction_id"],
        ))
    assert count == 3


def test_rate_limit_headers_and_redis_failure(client, limiter, monkeypatch):
    headers = {"X-API-Key": os.environ["STREAM_API_KEY"]}
    model = get_model()
    payload = {field: 0.0 for field in model.feature_cols}
    admitted = client.post("/score", headers=headers, json=payload)
    assert admitted.status_code == 200
    assert admitted.headers["X-RateLimit-Remaining"] == "59"

    limiter.acquire.return_value = (False, Quota(2, 0, 12))
    limited = client.post("/score", headers=headers, json=payload)
    assert limited.status_code == 429
    assert limited.headers["Retry-After"] == "12"
    assert limited.headers["X-RateLimit-Remaining"] == "0"
    assert limited.json()["code"] == "too_many_requests"

    limiter.acquire.side_effect = RedisConnectionError("Redis unavailable")
    limiter.is_available.return_value = False
    monkeypatch.setattr(api_main, "check_db_health", lambda: True)
    assert client.post("/score", headers=headers, json=payload).status_code == 503
    assert client.get("/ready").status_code == 503
    assert client.get("/health").json()["redis"] == "disconnected"


def test_usage_resolves_account_and_active_key(account_client, limiter):
    assert account_client.get("/usage").status_code == 401
    assert account_client.get("/auth/usage").status_code == 401
    assert account_client.get("/usage", headers={"X-API-Key": os.environ["STREAM_API_KEY"]}).status_code == 403
    credentials = {"email": "usage@example.com", "password": "a long test passphrase"}
    account_id = account_client.post("/auth/register", json=credentials).json()["id"]
    assert account_client.post("/auth/login", json=credentials).status_code == 200
    issued = account_client.post("/auth/keys", json={"name": "Usage test key"}).json()
    limiter.usage.return_value = (5, 1, [Quota(60, 55, 20)])

    by_key = account_client.get("/usage", headers={"X-API-Key": issued["key"]})
    by_account = account_client.get("/auth/usage")
    assert by_key.status_code == by_account.status_code == 200
    assert by_key.json() == by_account.json() == {
        "total_requests": 6, "admitted_requests": 5, "rate_limited_requests": 1, "window_seconds": 60,
        "keys": [{"key_id": issued["id"], "limit": 60, "remaining": 55, "reset_after_seconds": 20}],
    }
    assert all(call.args == (account_id, [issued["id"]]) for call in limiter.usage.call_args_list)
