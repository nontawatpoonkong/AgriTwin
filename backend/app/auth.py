"""Accounts: e-mail + password login and opaque bearer tokens (standard library crypto, app/security.py).

Accounts are created by the owner with `python -m app.cli create-user`; there is no self sign-up.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_session
from .models import User, UserSession
from .security import burn_verify_time, hash_secret, new_session_token, token_digest, verify_secret

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
_bearer = HTTPBearer(auto_error=False)

MIN_PASSWORD_LENGTH = 10
_UNAUTHORIZED = {"WWW-Authenticate": "Bearer"}
# Writing last_used_at on every request would turn every read into a write.
_LAST_USED_RESOLUTION = timedelta(minutes=5)


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class UserOut(BaseModel):
    id: int
    email: str
    display_name: str | None


class LoginOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserOut


def normalize_email(email: str) -> str:
    return email.strip().lower()


def create_user(session: Session, email: str, password: str, display_name: str | None = None) -> User:
    """Create an account. The caller commits. Used by the CLI and by tests."""
    email = normalize_email(email)
    if "@" not in email:
        raise ValueError("email must contain @")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    if session.scalar(select(User.id).where(User.email == email)) is not None:
        raise ValueError(f"an account for {email} already exists")
    user = User(email=email, display_name=display_name, password_hash=hash_secret(password))
    session.add(user)
    session.flush()
    return user


def _user_out(user: User) -> UserOut:
    return UserOut(id=user.id, email=user.email, display_name=user.display_name)


@router.post("/login", response_model=LoginOut)
def login(body: LoginIn, session: Session = Depends(get_session)) -> LoginOut:
    user = session.scalar(select(User).where(User.email == normalize_email(body.email)))
    if user is None or user.disabled_at is not None:
        burn_verify_time()  # same cost as a real check: no account enumeration by timing
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid email or password", headers=_UNAUTHORIZED)
    if not verify_secret(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid email or password", headers=_UNAUTHORIZED)
    token = new_session_token()
    expires_at = datetime.now(timezone.utc) + timedelta(hours=get_settings().session_ttl_hours)
    session.add(UserSession(user_id=user.id, token_hash=token_digest(token), expires_at=expires_at))
    session.commit()
    return LoginOut(access_token=token, expires_at=expires_at, user=_user_out(user))


def _session_row(session: Session, credentials: HTTPAuthorizationCredentials | None) -> UserSession:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "sign in required", headers=_UNAUTHORIZED)
    row = session.scalar(select(UserSession).where(UserSession.token_hash == token_digest(credentials.credentials)))
    now = datetime.now(timezone.utc)
    if row is None or row.revoked_at is not None or row.expires_at <= now:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "session expired or invalid", headers=_UNAUTHORIZED)
    return row


def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: Session = Depends(get_session),
) -> User:
    """FastAPI dependency: the signed-in user, or 401."""
    row = _session_row(session, credentials)
    user = session.get(User, row.user_id)
    if user is None or user.disabled_at is not None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "account disabled", headers=_UNAUTHORIZED)
    now = datetime.now(timezone.utc)
    if row.last_used_at is None or now - row.last_used_at > _LAST_USED_RESOLUTION:
        row.last_used_at = now
        session.commit()
    return user


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)) -> UserOut:
    return _user_out(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: Session = Depends(get_session),
) -> None:
    row = _session_row(session, credentials)
    row.revoked_at = datetime.now(timezone.utc)
    session.commit()
