"""Minimal signed bearer tokens for local foundation use; production SSO is an integration boundary."""

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.requests import HTTPConnection

from gevax.config import Settings
from gevax.db import get_session
from gevax.models import User, Workspace

bearer = HTTPBearer(auto_error=False)


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def issue_token(user: User, settings: Settings) -> str:
    payload = {
        "sub": user.id,
        "workspace": user.workspace_id,
        "role": user.role,
        "exp": int(time.time()) + settings.token_ttl_seconds,
        "v": 1,
    }
    encoded = _b64(json.dumps(payload, separators=(",", ":")).encode())
    signature = _b64(
        hmac.new(settings.auth_secret.encode(), encoded.encode(), hashlib.sha256).digest()
    )
    return f"{encoded}.{signature}"


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, encoded_hash: str) -> bool:
    try:
        algorithm, salt_text, digest_text = encoded_hash.split("$", 2)
        if algorithm != "scrypt":
            return False
        salt = base64.urlsafe_b64decode(salt_text + "=" * (-len(salt_text) % 4))
        digest = base64.urlsafe_b64decode(digest_text + "=" * (-len(digest_text) % 4))
        return hmac.compare_digest(
            hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1), digest
        )
    except (ValueError, TypeError):
        return False


@dataclass(frozen=True)
class Principal:
    user_id: str
    workspace_id: str
    role: str


def resolve_demo_owner(session: Session, settings: Settings) -> User:
    demo_users = list(
        session.scalars(
            select(User)
            .join(Workspace, User.workspace_id == Workspace.id)
            .where(
                User.email == settings.demo_user_email,
                User.active.is_(True),
                User.role.in_(("owner", "admin")),
                Workspace.name == settings.demo_workspace_name,
            )
        )
    )
    if not demo_users:
        raise HTTPException(
            status_code=503,
            detail="Configured demo owner/workspace is missing; run the development seed command",
        )
    if len(demo_users) != 1:
        raise HTTPException(
            status_code=503,
            detail="Configured demo owner/workspace is ambiguous; resolve duplicate seed records",
        )
    return demo_users[0]


def _verify_signed_token(raw_token: str, app_settings: Settings, session: Session) -> Principal:
    if "." not in raw_token:
        raise HTTPException(status_code=401, detail="Invalid token")
    encoded, signature = raw_token.rsplit(".", 1)
    expected = _b64(
        hmac.new(app_settings.auth_secret.encode(), encoded.encode(), hashlib.sha256).digest()
    )
    if not hmac.compare_digest(signature, expected):
        raise HTTPException(status_code=401, detail="Invalid token")
    try:
        payload = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    except (ValueError, json.JSONDecodeError):
        raise HTTPException(status_code=401, detail="Invalid token") from None
    if payload.get("v") != 1 or payload.get("exp", 0) < int(time.time()):
        raise HTTPException(status_code=401, detail="Expired or unsupported token")
    user = session.scalar(select(User).where(User.id == payload.get("sub"), User.active.is_(True)))
    if (
        user is None
        or user.workspace_id != payload.get("workspace")
        or user.role != payload.get("role")
    ):
        raise HTTPException(status_code=401, detail="Inactive or stale identity")
    return Principal(user.id, user.workspace_id, user.role)


def current_principal(
    request: HTTPConnection,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    session: Session = Depends(get_session),
) -> Principal:
    app_settings = request.app.state.settings

    if credentials is not None:
        if credentials.scheme.lower() != "bearer" or "." not in credentials.credentials:
            raise HTTPException(
                status_code=401,
                detail="Bearer token required",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return _verify_signed_token(credentials.credentials, app_settings, session)

    cookie_token = request.cookies.get("gevax_session")
    if cookie_token:
        return _verify_signed_token(cookie_token, app_settings, session)

    if app_settings.single_user_mode:
        client_host = request.client.host if request.client else None
        if client_host not in {"127.0.0.1", "::1", "testclient"}:
            raise HTTPException(
                status_code=403,
                detail="Single-user development mode is limited to loopback clients",
            )
        user = resolve_demo_owner(session, app_settings)
        return Principal(user.id, user.workspace_id, user.role)

    raise HTTPException(
        status_code=401, detail="Bearer token required", headers={"WWW-Authenticate": "Bearer"}
    )


def require_admin(principal: Principal = Depends(current_principal)) -> Principal:
    if principal.role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Workspace administrator role required")
    return principal
