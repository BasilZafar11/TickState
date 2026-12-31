from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select

from api.accounts import Database, get_current_account
from api.auth import ApiPrincipal, verify_api_key
from api.db import DeveloperAccount, DeveloperApiKey
from api.rate_limits import RateLimiter, ScoringLimiter
from api.schemas import ErrorResponse

router = APIRouter(tags=["Usage"])


class KeyUsage(BaseModel):
    key_id: int
    limit: int
    remaining: int
    reset_after_seconds: int


class UsageResponse(BaseModel):
    total_requests: int
    admitted_requests: int
    rate_limited_requests: int
    window_seconds: int
    keys: list[KeyUsage]


def usage_response(limiter: RateLimiter, account_id: int, key_ids: list[int]) -> UsageResponse:
    admitted, rate_limited, quotas = limiter.usage(account_id, key_ids)
    return UsageResponse(
        total_requests=admitted + rate_limited,
        admitted_requests=admitted,
        rate_limited_requests=rate_limited,
        window_seconds=limiter.window_seconds,
        keys=[
            KeyUsage(key_id=key_id, limit=quota.limit, remaining=quota.remaining, reset_after_seconds=quota.reset_after_seconds)
            for key_id, quota in zip(key_ids, quotas)
        ],
    )


@router.get("/usage", responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
def get_key_usage(
    principal: Annotated[ApiPrincipal, Depends(verify_api_key)], limiter: ScoringLimiter, response: Response,
) -> UsageResponse:
    if principal.account_id is None or principal.key_id is None:
        raise HTTPException(status_code=403, detail="A developer API key is required to view account usage.")
    response.headers["Cache-Control"] = "no-store"
    return usage_response(limiter, principal.account_id, [principal.key_id])


@router.get("/auth/usage", responses={401: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
def get_account_usage(
    account: Annotated[DeveloperAccount, Depends(get_current_account)], db: Database, limiter: ScoringLimiter, response: Response,
) -> UsageResponse:
    key_ids = db.scalars(
        select(DeveloperApiKey.id)
        .where(DeveloperApiKey.account_id == account.id, DeveloperApiKey.revoked_at.is_(None))
        .order_by(DeveloperApiKey.id.desc())
    ).all()
    response.headers["Cache-Control"] = "no-store"
    return usage_response(limiter, account.id, list(key_ids))
