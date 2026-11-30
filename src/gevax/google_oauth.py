"""Google OAuth authorization-code client used by future Calendar connectors.

This module performs no calls at import or application startup. Callers must first
complete local Google Cloud setup and invoke methods explicitly. It intentionally
supports the read-only Calendar pilot scope only; added scopes require review.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode, urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from gevax.config import Settings
from gevax.credential_vault import (
    CredentialVault,
    CredentialVaultError,
    OAuthStateService,
)
from gevax.models import ToolIntegration

CALENDAR_EVENTS_READONLY = "https://www.googleapis.com/auth/calendar.events.readonly"
GOOGLE_AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GOOGLE_REVOCATION_ENDPOINT = "https://oauth2.googleapis.com/revoke"


class OAuthProviderError(RuntimeError):
    """Provider error with only a safe normalized code, never a response body."""

    def __init__(self, code: str, *, reauthorization_required: bool = False):
        super().__init__(code)
        self.code = code
        self.reauthorization_required = reauthorization_required


class GoogleOAuthToken(BaseModel):
    model_config = ConfigDict(extra="ignore")

    access_token: str = Field(min_length=1, repr=False)
    refresh_token: str | None = Field(default=None, repr=False)
    expires_in: int = Field(gt=0, le=31_536_000)
    token_type: str = "Bearer"
    scope: str | None = None


@dataclass(frozen=True, slots=True)
class GoogleOAuthConfig:
    client_id: str = field(repr=False)
    client_secret: str = field(repr=False)
    redirect_uri: str
    timeout_seconds: int = 10

    def __post_init__(self):
        if not self.client_id or not self.client_secret:
            raise ValueError("Google OAuth client configuration is not complete")
        if not 1 <= self.timeout_seconds <= 30:
            raise ValueError("Google OAuth timeout must be between 1 and 30 seconds")
        parsed = urlsplit(self.redirect_uri)
        local_hosts = {"localhost", "127.0.0.1", "::1"}
        if (
            not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.fragment
            or parsed.query
            or not parsed.path
            or (
                parsed.scheme != "https"
                and not (parsed.scheme == "http" and parsed.hostname in local_hosts)
            )
        ):
            raise ValueError("Google OAuth redirect URI must be HTTPS or a fixed loopback URL")

    @classmethod
    def from_settings(cls, settings: Settings) -> GoogleOAuthConfig:
        return cls(
            client_id=settings.google_oauth_client_id,
            client_secret=settings.google_oauth_client_secret,
            redirect_uri=settings.google_oauth_redirect_uri,
        )


class GoogleOAuthClient:
    PROVIDER_KEY = "google.calendar"
    ALLOWED_SCOPES = frozenset({CALENDAR_EVENTS_READONLY})

    def __init__(
        self,
        config: GoogleOAuthConfig,
        state_service: OAuthStateService,
        *,
        post: Callable = httpx.post,
    ):
        self.config = config
        self.state_service = state_service
        self._post = post

    def authorization_url(
        self,
        session: Session,
        *,
        workspace_id: str,
        initiated_by: str | None,
        requested_scopes: list[str],
        allowed_redirect_uris: set[str],
    ) -> str:
        if set(requested_scopes) != set(self.ALLOWED_SCOPES):
            raise CredentialVaultError("Google Calendar requires its reviewed read-only scope")
        attempt = self.state_service.issue(
            session,
            workspace_id=workspace_id,
            initiated_by=initiated_by,
            provider_key=self.PROVIDER_KEY,
            allowed_provider_keys={self.PROVIDER_KEY},
            redirect_uri=self.config.redirect_uri,
            allowed_redirect_uris=allowed_redirect_uris,
            requested_scopes=requested_scopes,
            allowed_scopes=set(self.ALLOWED_SCOPES),
        )
        query = urlencode(
            {
                "client_id": self.config.client_id,
                "redirect_uri": self.config.redirect_uri,
                "response_type": "code",
                "scope": " ".join(sorted(set(requested_scopes))),
                "state": attempt.state,
                "code_challenge": attempt.code_challenge,
                "code_challenge_method": "S256",
                "access_type": "offline",
                "include_granted_scopes": "true",
            }
        )
        return f"{GOOGLE_AUTHORIZATION_ENDPOINT}?{query}"

    def exchange_callback(
        self, session: Session, *, state: str, code: str, redirect_uri: str
    ) -> tuple[GoogleOAuthToken, tuple[str, ...], str, str | None]:
        if not code or len(code) > 2048:
            raise OAuthProviderError("invalid_authorization_response")
        transaction = self.state_service.consume(
            session,
            state=state,
            provider_key=self.PROVIDER_KEY,
            redirect_uri=redirect_uri,
        )
        if redirect_uri != self.config.redirect_uri:
            raise OAuthProviderError("invalid_redirect_uri")
        # Commit the one-time state claim before the provider request. A failed
        # token exchange must not make the same callback reusable.
        session.commit()
        token = self._token_request(
            {
                "code": code,
                "client_id": self.config.client_id,
                "client_secret": self.config.client_secret,
                "redirect_uri": self.config.redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": transaction.code_verifier,
            },
            expected_scopes=set(transaction.requested_scopes),
        )
        scopes = tuple(sorted(set((token.scope or "").split())))
        missing = set(transaction.requested_scopes) - set(scopes)
        if missing:
            raise OAuthProviderError("required_scope_not_granted")
        if not token.refresh_token:
            raise OAuthProviderError("offline_refresh_token_unavailable")
        return token, scopes, transaction.workspace_id, transaction.initiated_by

    def refresh(self, refresh_token: str, *, granted_scopes: set[str]) -> GoogleOAuthToken:
        if not refresh_token:
            raise OAuthProviderError("refresh_token_unavailable", reauthorization_required=True)
        return self._token_request(
            {
                "client_id": self.config.client_id,
                "client_secret": self.config.client_secret,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
            expected_scopes=granted_scopes,
            refresh_flow=True,
        )

    def revoke(self, token: str) -> None:
        if not token:
            raise OAuthProviderError("revocation_token_unavailable")
        try:
            response = self._post(
                GOOGLE_REVOCATION_ENDPOINT,
                data={"token": token},
                timeout=self.config.timeout_seconds,
                follow_redirects=False,
            )
        except httpx.TimeoutException:
            raise OAuthProviderError("provider_timeout") from None
        except httpx.HTTPError:
            raise OAuthProviderError("provider_unavailable") from None
        if response.status_code != 200:
            raise OAuthProviderError("provider_revocation_failed")

    def _token_request(
        self,
        data: dict[str, str],
        *,
        expected_scopes: set[str],
        refresh_flow: bool = False,
    ) -> GoogleOAuthToken:
        try:
            response = self._post(
                GOOGLE_TOKEN_ENDPOINT,
                data=data,
                timeout=self.config.timeout_seconds,
                follow_redirects=False,
            )
        except httpx.TimeoutException:
            raise OAuthProviderError("provider_timeout") from None
        except httpx.HTTPError:
            raise OAuthProviderError("provider_unavailable") from None
        if response.status_code >= 400:
            error_code = "provider_token_error"
            reauth = False
            try:
                provider_error = response.json().get("error")
                if provider_error == "invalid_grant":
                    error_code = "reauthorization_required"
                    reauth = True
            except (ValueError, AttributeError):
                pass
            raise OAuthProviderError(error_code, reauthorization_required=reauth)
        try:
            token = GoogleOAuthToken.model_validate(response.json())
        except (ValidationError, ValueError):
            raise OAuthProviderError("invalid_provider_token_response") from None
        if token.token_type.lower() != "bearer":
            raise OAuthProviderError("unsupported_token_type")
        if token.scope:
            returned = set(token.scope.split())
            if not returned <= self.ALLOWED_SCOPES or not expected_scopes <= returned:
                raise OAuthProviderError("provider_scope_mismatch")
        elif not refresh_flow:
            raise OAuthProviderError("provider_scope_missing")
        return token


class GoogleConnectionTokenService:
    """Store, refresh, revoke and disconnect tokens without exposing them to clients."""

    def __init__(self, vault: CredentialVault, oauth_client: GoogleOAuthClient):
        self.vault = vault
        self.oauth_client = oauth_client

    def save_authorized_tokens(
        self,
        session: Session,
        *,
        workspace_id: str,
        token: GoogleOAuthToken,
        granted_scopes: tuple[str, ...],
        external_account_label: str = "Google Calendar",
        actor_id: str | None = None,
    ) -> ToolIntegration:
        if set(granted_scopes) != set(self.oauth_client.ALLOWED_SCOPES):
            raise OAuthProviderError("provider_scope_mismatch")
        connection = session.scalar(
            select(ToolIntegration).where(
                ToolIntegration.workspace_id == workspace_id,
                ToolIntegration.tool_key == self.oauth_client.PROVIDER_KEY,
            )
        )
        if connection is None:
            connection = ToolIntegration(
                workspace_id=workspace_id,
                tool_key=self.oauth_client.PROVIDER_KEY,
                display_name="Google Calendar",
            )
            session.add(connection)
            session.flush()
        access_expiry = datetime.now(UTC) + timedelta(seconds=token.expires_in)
        self.vault.store(
            session,
            workspace_id=workspace_id,
            integration_id=connection.id,
            credential_kind="access_token",
            value=token.access_token,
            expires_at=access_expiry,
            actor_id=actor_id,
        )
        if token.refresh_token:
            self.vault.store(
                session,
                workspace_id=workspace_id,
                integration_id=connection.id,
                credential_kind="refresh_token",
                value=token.refresh_token,
                actor_id=actor_id,
            )
        connection.provider_key = self.oauth_client.PROVIDER_KEY
        connection.external_account_label = external_account_label[:255]
        connection.granted_scopes_json = sorted(set(granted_scopes))
        connection.enabled = True
        connection.connection_status = "connected"
        connection.last_health_at = datetime.now(UTC)
        connection.revision += 1
        return connection

    def refresh_connection(
        self,
        session: Session,
        *,
        workspace_id: str,
        integration_id: str,
        actor_id: str | None = None,
    ) -> str:
        connection = self._connection(session, workspace_id, integration_id)
        refresh_token = self.vault.load(
            session,
            workspace_id=workspace_id,
            integration_id=integration_id,
            credential_kind="refresh_token",
        )
        try:
            token = self.oauth_client.refresh(
                refresh_token, granted_scopes=set(connection.granted_scopes_json or [])
            )
        except OAuthProviderError as exc:
            if exc.reauthorization_required:
                connection.enabled = False
                connection.connection_status = "reauthorization_required"
                connection.revision += 1
            raise
        self.vault.store(
            session,
            workspace_id=workspace_id,
            integration_id=integration_id,
            credential_kind="access_token",
            value=token.access_token,
            expires_at=datetime.now(UTC) + timedelta(seconds=token.expires_in),
            actor_id=actor_id,
        )
        if token.refresh_token:
            self.vault.store(
                session,
                workspace_id=workspace_id,
                integration_id=integration_id,
                credential_kind="refresh_token",
                value=token.refresh_token,
                actor_id=actor_id,
            )
        connection.enabled = True
        connection.connection_status = "connected"
        connection.last_health_at = datetime.now(UTC)
        connection.revision += 1
        return token.access_token

    def disconnect(
        self,
        session: Session,
        *,
        workspace_id: str,
        integration_id: str,
        actor_id: str | None = None,
    ) -> None:
        connection = self._connection(session, workspace_id, integration_id)
        try:
            refresh_token = self.vault.load(
                session,
                workspace_id=workspace_id,
                integration_id=integration_id,
                credential_kind="refresh_token",
            )
        except CredentialVaultError:
            refresh_token = ""
        revoke_token = refresh_token
        if not revoke_token:
            try:
                revoke_token = self.vault.load(
                    session,
                    workspace_id=workspace_id,
                    integration_id=integration_id,
                    credential_kind="access_token",
                )
            except CredentialVaultError:
                revoke_token = ""
        if revoke_token:
            self.oauth_client.revoke(revoke_token)
        self.vault.delete_connection_credentials(
            session, workspace_id=workspace_id, integration_id=integration_id, actor_id=actor_id
        )
        connection.connection_status = "disconnected"
        connection.last_health_at = datetime.now(UTC)

    @staticmethod
    def _connection(session: Session, workspace_id: str, integration_id: str) -> ToolIntegration:
        row = session.scalar(
            select(ToolIntegration).where(
                ToolIntegration.id == integration_id,
                ToolIntegration.workspace_id == workspace_id,
            )
        )
        if row is None:
            raise CredentialVaultError("Integration connection not found")
        if row.tool_key != GoogleOAuthClient.PROVIDER_KEY:
            raise CredentialVaultError("Provider connection does not match the Google client")
        return row
