import hashlib
import os
import secrets
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Security
from fastapi.security import APIKeyHeader
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from api.accounts import utc_now
from api.db import DeveloperApiKey, get_db

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


@dataclass(frozen=True)
class ApiPrincipal:
    scope: Literal["score", "metrics"]
    account_id: int | None = None
    key_id: int | None = None


def key_digest(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def invalid_api_key() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Invalid or missing API key. Provide a valid 'X-API-Key' header.",
        headers={"WWW-Authenticate": "ApiKey"},
    )


def verify_api_key(
    key: Annotated[str | None, Security(api_key_header)],
    db: Annotated[Session, Depends(get_db)],
) -> ApiPrincipal:
    if not key or not key.strip():
        raise invalid_api_key()

    supplied_digest = key_digest(key.strip())
    metrics_key = os.getenv("API_KEY", "").strip()
    stream_key = os.getenv("STREAM_API_KEY", "").strip()
    if metrics_key and secrets.compare_digest(supplied_digest, key_digest(metrics_key)):
        if secrets.compare_digest(supplied_digest, key_digest(stream_key)):
            raise invalid_api_key()
        return ApiPrincipal(scope="metrics")
    if stream_key and secrets.compare_digest(supplied_digest, key_digest(stream_key)):
        return ApiPrincipal(scope="score")

    key_record = db.execute(
        select(DeveloperApiKey.id, DeveloperApiKey.account_id).where(
            DeveloperApiKey.token_digest == supplied_digest,
            DeveloperApiKey.revoked_at.is_(None),
        )
    ).one_or_none()
    if key_record is None:
        raise invalid_api_key()
    return ApiPrincipal(scope="score", account_id=key_record.account_id, key_id=key_record.id)


def require_scoring_key(
    principal: Annotated[ApiPrincipal, Depends(verify_api_key)],
    db: Annotated[Session, Depends(get_db)],
) -> ApiPrincipal:
    if principal.scope != "score":
        raise HTTPException(status_code=403, detail="This key cannot score transactions.")
    if principal.key_id is not None:
        updated = db.execute(
            update(DeveloperApiKey)
            .where(DeveloperApiKey.id == principal.key_id, DeveloperApiKey.revoked_at.is_(None))
            .values(last_used_at=utc_now())
        )
        if updated.rowcount != 1:
            raise invalid_api_key()
        db.commit()
    return principal


def require_metrics_key(principal: Annotated[ApiPrincipal, Depends(verify_api_key)]) -> None:
    if principal.scope != "metrics":
        raise HTTPException(status_code=403, detail="This key cannot read service metrics.")
