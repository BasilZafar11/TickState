import logging
import os
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from http import HTTPStatus
from typing import Annotated, AsyncGenerator

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from sqlalchemy.exc import InterfaceError, OperationalError, TimeoutError as DatabaseTimeoutError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from api.accounts import router as accounts_router
from api.auth import ApiPrincipal, require_metrics_key, require_scoring_key
from api.db import check_db_health, get_db, get_metrics_from_db, init_db
from api.keys import router as keys_router
from api.model_loader import init_model
from api.rate_limits import ScoringLimiter, create_rate_limiter
from api.schemas import ErrorResponse, HealthResponse, MetricsResponse, ScoringResponse, TransactionInput, ValidationIssue
from api.scoring import score_once
from api.usage import router as usage_router

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("fraud_api.main")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    model_path = os.getenv("MODEL_PATH", "model/isolation_forest.pkl")
    try:
        app.state.model_bundle = init_model(model_path)
    except Exception as exc:
        logger.critical("Startup failed: could not load model from '%s': %s", model_path, exc)
        raise RuntimeError(f"Startup failed: {exc}") from exc

    db_ok = init_db()
    if not db_ok:
        logger.warning("Database unreachable at startup. Will retry on incoming requests.")

    limiter = create_rate_limiter()
    app.state.rate_limiter = limiter
    try:
        yield
    finally:
        limiter.close()


app = FastAPI(
    title="Real-Time Fraud Detection API",
    description="Real-time transaction scoring API using Isolation Forest, Kafka streaming, and MySQL.",
    version="1.0.0",
    lifespan=lifespan,
)
app.include_router(accounts_router)
app.include_router(keys_router)
app.include_router(usage_router)

@app.middleware("http")
async def add_request_headers(request: Request, call_next):
    request.state.request_id = str(uuid.uuid4())
    start_time = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("Unhandled API error request_id=%s", request.state.request_id)
        response = error_response(request, 500, "internal_server_error", "An internal error occurred.")
    process_time = time.perf_counter() - start_time
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["X-Process-Time-Ms"] = f"{process_time * 1000.0:.2f}"
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID", "X-Process-Time-Ms", "X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset-After", "Retry-After"],
)


def error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    *,
    issues: list[ValidationIssue] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ErrorResponse(code=code, message=message, request_id=request.state.request_id, issues=issues)
    return JSONResponse(body.model_dump(exclude_none=True), status_code=status_code, headers=headers)


@app.exception_handler(StarletteHTTPException)
async def handle_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    try:
        code = HTTPStatus(exc.status_code).name.lower()
    except ValueError:
        code = "http_error"
    return error_response(request, exc.status_code, code, exc.detail, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    issues = [
        ValidationIssue(location=list(error["loc"]), code=error["type"], message=error["msg"])
        for error in exc.errors()
    ]
    return error_response(request, 422, "validation_error", "Request validation failed.", issues=issues)


@app.exception_handler(OperationalError)
@app.exception_handler(InterfaceError)
@app.exception_handler(DatabaseTimeoutError)
async def handle_database_unavailable(request: Request, exc: Exception) -> JSONResponse:
    logger.error("Database operation failed request_id=%s", request.state.request_id, exc_info=exc)
    return error_response(request, 503, "service_unavailable", "The database is temporarily unavailable.")


@app.exception_handler(RedisError)
async def handle_rate_limit_store_unavailable(request: Request, exc: RedisError) -> JSONResponse:
    logger.error("Quota store operation failed request_id=%s error=%s", request.state.request_id, type(exc).__name__)
    return error_response(request, 503, "service_unavailable", "The quota store is temporarily unavailable.")


def dependency_health(request: Request, limiter: ScoringLimiter) -> HealthResponse:
    model = getattr(request.app.state, "model_bundle", None)
    model_loaded = model is not None and model.is_loaded
    db_connected = check_db_health()

    redis_connected = limiter.is_available()
    status_str = "healthy" if model_loaded and db_connected and redis_connected else "degraded"

    return HealthResponse(
        status=status_str,
        model_loaded=model_loaded,
        database="connected" if db_connected else "disconnected",
        redis="connected" if redis_connected else "disconnected",
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


@app.get("/health", response_model=HealthResponse, tags=["Observability"])
def health_check(request: Request, limiter: ScoringLimiter) -> HealthResponse:
    """Return model, database, and Redis connectivity status."""
    return dependency_health(request, limiter)


@app.get(
    "/ready",
    response_model=HealthResponse,
    responses={503: {"model": ErrorResponse, "description": "A scoring dependency is unavailable"}},
    tags=["Observability"],
)
def readiness_check(request: Request, limiter: ScoringLimiter) -> HealthResponse:
    """Report whether scoring dependencies are available."""
    health = dependency_health(request, limiter)
    if health.status != "healthy":
        raise HTTPException(status_code=503, detail="A scoring dependency is unavailable.")
    return health


@app.post(
    "/score",
    response_model=ScoringResponse,
    status_code=status.HTTP_200_OK,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse, "headers": {"Retry-After": {"schema": {"type": "integer"}}}},
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
    tags=["Inference"],
)
def score_transaction(
    request: Request,
    transaction: TransactionInput,
    response: Response,
    principal: Annotated[ApiPrincipal, Depends(require_scoring_key)],
    limiter: ScoringLimiter,
    db: Session = Depends(get_db),
) -> ScoringResponse:
    """Score a transaction for fraud risk and persist the result."""
    allowed, quota = limiter.acquire(principal)
    quota_headers = quota.headers()
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Scoring rate limit exceeded.",
            headers={**quota_headers, "Retry-After": str(max(1, quota.reset_after_seconds))},
        )
    response.headers.update(quota_headers)
    owner_id = principal.account_id if principal.account_id is not None else 0
    return score_once(db, owner_id, transaction, request.state.request_id)


@app.get(
    "/metrics",
    response_model=MetricsResponse,
    dependencies=[Depends(require_metrics_key)],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 500: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
    tags=["Observability"],
)
async def get_metrics(db: Session = Depends(get_db)) -> MetricsResponse:
    """Return aggregate scoring metrics from the database."""
    metrics = get_metrics_from_db(db)
    return MetricsResponse(
        total_scored=metrics["total_scored"],
        total_flagged_fraud=metrics["total_flagged_fraud"],
        fraud_rate_percentage=metrics["fraud_rate_percentage"],
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "api.main:app",
        host=os.getenv("API_HOST", "0.0.0.0"),
        port=int(os.getenv("API_PORT", 8000)),
        reload=False,
    )
