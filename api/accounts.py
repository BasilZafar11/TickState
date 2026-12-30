import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.db import DeveloperAccount, DeveloperSession, get_db
from api.schemas import ErrorResponse

SESSION_COOKIE = "fraud_session"
SESSION_LIFETIME = timedelta(hours=8)
password_hasher = PasswordHasher()
dummy_password_hash = password_hasher.hash(secrets.token_urlsafe(32))

router = APIRouter(prefix="/auth", tags=["Developer accounts"])
Database = Annotated[Session, Depends(get_db)]
SessionCookie = Annotated[str | None, Cookie(alias=SESSION_COOKIE)]


class LoginCredentials(BaseModel):
    email: EmailStr = Field(max_length=254)
    password: SecretStr = Field(min_length=1, max_length=128)


class RegistrationCredentials(LoginCredentials):
    password: SecretStr = Field(min_length=15, max_length=128)


class AccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str


def utc_now() -> datetime:
    # MySQL DATETIME and SQLite both store this value without a timezone offset.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def session_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_browser_origin(request: Request) -> None:
    origin = request.headers.get("Origin")
    expected_origin = f"{request.url.scheme}://{request.url.netloc}"
    if request.headers.get("Sec-Fetch-Site") == "cross-site" or (origin and origin != expected_origin):
        raise HTTPException(status_code=403, detail="The request must come from the API origin.")


def secure_cookie(request: Request) -> bool:
    return request.url.scheme == "https" or request.url.hostname not in {"localhost", "127.0.0.1", "::1"}


def get_current_account(db: Database, session_token: SessionCookie = None) -> DeveloperAccount:
    if session_token:
        account = db.scalar(
            select(DeveloperAccount)
            .join(DeveloperSession)
            .where(
                DeveloperSession.token_digest == session_digest(session_token),
                DeveloperSession.expires_at > utc_now(),
            )
        )
        if account is not None:
            return account
    raise HTTPException(status_code=401, detail="Sign in to access your developer account.")


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    responses={403: {"model": ErrorResponse}, 409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
    dependencies=[Depends(verify_browser_origin)],
)
def register(credentials: RegistrationCredentials, response: Response, db: Database) -> AccountResponse:
    email = credentials.email.lower()
    account = DeveloperAccount(
        email=email, password_hash=password_hasher.hash(credentials.password.get_secret_value()),
    )
    db.add(account)
    try:
        db.flush()
        result = AccountResponse.model_validate(account)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if db.scalar(select(DeveloperAccount.id).where(DeveloperAccount.email == email)) is None:
            raise
        raise HTTPException(status_code=409, detail="An account with this email already exists.") from exc
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post(
    "/login",
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
    dependencies=[Depends(verify_browser_origin)],
)
def login(
    credentials: LoginCredentials,
    request: Request,
    response: Response,
    db: Database,
    session_token: SessionCookie = None,
) -> AccountResponse:
    account = db.scalar(select(DeveloperAccount).where(DeveloperAccount.email == credentials.email.lower()))
    stored_hash = account.password_hash if account is not None else dummy_password_hash
    password = credentials.password.get_secret_value()
    try:
        password_hasher.verify(stored_hash, password)
    except VerifyMismatchError:
        raise HTTPException(status_code=401, detail="Invalid email or password.") from None
    if account is None:
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    if password_hasher.check_needs_rehash(stored_hash):
        account.password_hash = password_hasher.hash(password)
    if session_token:
        db.execute(delete(DeveloperSession).where(DeveloperSession.token_digest == session_digest(session_token)))

    now = utc_now()
    db.execute(delete(DeveloperSession).where(
        DeveloperSession.account_id == account.id, DeveloperSession.expires_at <= now,
    ))
    token = secrets.token_urlsafe(32)
    db.add(DeveloperSession(
        token_digest=session_digest(token), account_id=account.id, expires_at=now + SESSION_LIFETIME,
    ))
    result = AccountResponse.model_validate(account)
    db.commit()
    response.set_cookie(
        SESSION_COOKIE, token, max_age=int(SESSION_LIFETIME.total_seconds()),
        httponly=True, secure=secure_cookie(request), samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={403: {"model": ErrorResponse}},
    dependencies=[Depends(verify_browser_origin)],
)
def logout(request: Request, db: Database, session_token: SessionCookie = None) -> Response:
    if session_token:
        db.execute(delete(DeveloperSession).where(DeveloperSession.token_digest == session_digest(session_token)))
        db.commit()
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.delete_cookie(SESSION_COOKIE, httponly=True, secure=secure_cookie(request), samesite="strict")
    return response


@router.get("/me", responses={401: {"model": ErrorResponse}})
def get_account(
    response: Response, account: Annotated[DeveloperAccount, Depends(get_current_account)],
) -> AccountResponse:
    response.headers["Cache-Control"] = "no-store"
    return AccountResponse.model_validate(account)
