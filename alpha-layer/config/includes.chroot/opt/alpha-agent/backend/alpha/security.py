"""Authentication helpers for the single-owner bootstrap deployment."""
import hashlib
import secrets
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from .config import get_settings

_bearer = HTTPBearer(auto_error=False)


def token_fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def require_owner(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> str:
    expected = get_settings().api_token
    if not expected or credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    if not secrets.compare_digest(credentials.credentials, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials.")
    return token_fingerprint(credentials.credentials)
