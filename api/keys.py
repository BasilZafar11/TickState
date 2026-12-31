import secrets
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import AwareDatetime, BaseModel, StringConstraints, field_validator
from sqlalchemy import select, update

from api.accounts import Database, get_current_account, utc_now, verify_browser_origin
from api.auth import key_digest
from api.db import DeveloperAccount, DeveloperApiKey
from api.schemas import ErrorResponse

router = APIRouter(prefix="/auth/keys", tags=["Developer keys"])
CurrentAccount = Annotated[DeveloperAccount, Depends(get_current_account)]


class ApiKeyCreate(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class ApiKeySummary(BaseModel):
    id: int
    name: str
    prefix: str
    scope: Literal["score"] = "score"
    created_at: AwareDatetime
    last_used_at: AwareDatetime | None
    revoked_at: AwareDatetime | None

    @field_validator("created_at", "last_used_at", "revoked_at", mode="before")
    @classmethod
    def mark_database_timestamps_as_utc(cls, value):
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value


class ApiKeyCreated(ApiKeySummary):
    key: str


@router.post(
    "",
    status_code=201,
    dependencies=[Depends(verify_browser_origin)],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def create_key(data: ApiKeyCreate, account: CurrentAccount, db: Database, response: Response) -> ApiKeyCreated:
    token = f"fdk_{secrets.token_urlsafe(32)}"
    record = DeveloperApiKey(
        account_id=account.id,
        name=data.name,
        token_digest=key_digest(token),
        prefix=token[:12],
        created_at=utc_now(),
    )
    db.add(record)
    db.flush()
    summary = ApiKeySummary.model_validate(record, from_attributes=True)
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return ApiKeyCreated(**summary.model_dump(), key=token)


@router.get("", responses={401: {"model": ErrorResponse}})
def list_keys(account: CurrentAccount, db: Database, response: Response) -> list[ApiKeySummary]:
    records = db.scalars(
        select(DeveloperApiKey)
        .where(DeveloperApiKey.account_id == account.id)
        .order_by(DeveloperApiKey.id.desc())
    )
    response.headers["Cache-Control"] = "no-store"
    return [ApiKeySummary.model_validate(record, from_attributes=True) for record in records]


@router.delete(
    "/{key_id}",
    status_code=204,
    dependencies=[Depends(verify_browser_origin)],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def revoke_key(key_id: int, account: CurrentAccount, db: Database) -> Response:
    owned_key = (DeveloperApiKey.id == key_id, DeveloperApiKey.account_id == account.id)
    if db.scalar(select(DeveloperApiKey.id).where(*owned_key)) is None:
        raise HTTPException(status_code=404, detail="API key not found.")
    db.execute(update(DeveloperApiKey).where(*owned_key, DeveloperApiKey.revoked_at.is_(None)).values(revoked_at=utc_now()))
    db.commit()
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
