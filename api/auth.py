import os
from typing import Optional
from fastapi import Header, HTTPException, status


def get_api_key_env() -> str:
    return os.getenv("API_KEY", "fraud-secret-key-prod-2026")


async def verify_api_key(x_api_key: Optional[str] = Header(None, alias="X-API-Key")) -> str:
    """Validate X-API-Key header against the API_KEY environment variable."""
    expected_api_key = get_api_key_env()
    if not x_api_key or x_api_key.strip() != expected_api_key.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key. Provide a valid 'X-API-Key' header.",
            headers={"WWW-Authenticate": "ApiKey"},
        )
    return x_api_key
