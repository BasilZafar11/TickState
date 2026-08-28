import logging
import os
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import AsyncGenerator

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from api.auth import verify_api_key
from api.db import check_db_health, get_db, get_metrics_from_db, init_db, save_scored_transaction
from api.model_loader import get_model, init_model
from api.schemas import HealthResponse, MetricsResponse, ScoringResponse, TransactionInput

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("fraud_api.main")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    model_path = os.getenv("MODEL_PATH", "model/isolation_forest.pkl")
    try:
        init_model(model_path)
    except Exception as exc:
        logger.critical("Startup failed: could not load model from '%s': %s", model_path, exc)
        raise RuntimeError(f"Startup failed: {exc}") from exc

    db_ok = init_db()
    if not db_ok:
        logger.warning("Database unreachable at startup. Will retry on incoming requests.")

    yield


app = FastAPI(
    title="Real-Time Fraud Detection API",
    description="Real-time transaction scoring API using Isolation Forest, Kafka streaming, and MySQL.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_process_time_header(request: Request, call_next):
    start_time = time.perf_counter()
    response = await call_next(request)
    process_time = time.perf_counter() - start_time
    response.headers["X-Process-Time-Ms"] = f"{process_time * 1000.0:.2f}"
    return response


@app.get("/health", response_model=HealthResponse, tags=["Observability"])
async def health_check() -> HealthResponse:
    """Return model readiness and database connectivity status."""
    model = get_model()
    model_loaded = model.is_loaded
    db_connected = check_db_health()

    status_str = "healthy" if (model_loaded and db_connected) else "degraded"

    return HealthResponse(
        status=status_str,
        model_loaded=model_loaded,
        database="connected" if db_connected else "disconnected",
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


@app.post(
    "/score",
    response_model=ScoringResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(verify_api_key)],
    tags=["Inference"],
)
async def score_transaction(
    transaction: TransactionInput,
    db: Session = Depends(get_db),
) -> ScoringResponse:
    """Score a transaction for fraud risk and persist the result."""
    txn_id = transaction.transaction_id or str(uuid.uuid4())
    scored_time = datetime.now(timezone.utc)

    try:
        model = get_model()
        score_result = model.score_transaction(transaction.model_dump())
    except Exception as exc:
        logger.error("Inference failed for txn %s: %s", txn_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Inference error: {exc}",
        ) from exc

    anomaly_score = score_result["anomaly_score"]
    is_fraud = score_result["is_fraud"]
    threshold_used = score_result["threshold_used"]

    try:
        save_scored_transaction(
            db=db,
            transaction_id=txn_id,
            anomaly_score=anomaly_score,
            is_fraud_predicted=is_fraud,
            actual_label=transaction.actual_label,
            scored_at=scored_time,
        )
    except Exception as exc:
        logger.error("DB write failed for txn %s: %s", txn_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to persist transaction: {exc}",
        ) from exc

    logger.info(
        "txn_id=%s score=%.4f is_fraud=%s threshold=%.4e",
        txn_id,
        anomaly_score,
        is_fraud,
        threshold_used,
    )

    return ScoringResponse(
        transaction_id=txn_id,
        anomaly_score=anomaly_score,
        is_fraud=is_fraud,
        threshold_used=threshold_used,
        scored_at=scored_time.isoformat(),
    )


@app.get(
    "/metrics",
    response_model=MetricsResponse,
    dependencies=[Depends(verify_api_key)],
    tags=["Observability"],
)
async def get_metrics(db: Session = Depends(get_db)) -> MetricsResponse:
    """Return aggregate scoring metrics from the database."""
    try:
        metrics = get_metrics_from_db(db)
        return MetricsResponse(
            total_scored=metrics["total_scored"],
            total_flagged_fraud=metrics["total_flagged_fraud"],
            fraud_rate_percentage=metrics["fraud_rate_percentage"],
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
    except Exception as exc:
        logger.error("Failed to query metrics from db: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable for metrics query",
        ) from exc


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "api.main:app",
        host=os.getenv("API_HOST", "0.0.0.0"),
        port=int(os.getenv("API_PORT", 8000)),
        reload=False,
    )
