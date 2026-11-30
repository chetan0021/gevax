from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlalchemy import select

from gevax.credential_vault import CredentialVault, OAuthStateService
from gevax.google_oauth import (
    CALENDAR_EVENTS_READONLY,
    GOOGLE_AUTHORIZATION_ENDPOINT,
    GOOGLE_REVOCATION_ENDPOINT,
    GOOGLE_TOKEN_ENDPOINT,
    GoogleConnectionTokenService,
    GoogleOAuthClient,
    GoogleOAuthConfig,
    OAuthProviderError,
)
from gevax.models import AuditEvent, IntegrationCredential, ToolIntegration, User

KEY = b"c" * 32
REDIRECT = "http://127.0.0.1:8000/v1/oauth/google/callback"


def _response(status=200, payload=None):
    return httpx.Response(
        status,
        json=payload or {},
        request=httpx.Request("POST", GOOGLE_TOKEN_ENDPOINT),
    )


def test_google_authorization_url_is_backend_started_stateful_pkce_and_least_scope(client):
    vault = CredentialVault({"k1": KEY}, "k1")
    oauth = GoogleOAuthClient(
        GoogleOAuthConfig("client-id-example", "client-secret-example", REDIRECT),
        OAuthStateService(vault),
        post=lambda *args, **kwargs: _response(),
    )
    with client.app.state.SessionLocal() as session:
        owner = session.scalar(select(User).where(User.email == "owner@test.local"))
        url = oauth.authorization_url(
            session,
            workspace_id=owner.workspace_id,
            initiated_by=owner.id,
            requested_scopes=[CALENDAR_EVENTS_READONLY],
            allowed_redirect_uris={REDIRECT},
        )
        parsed = urlparse(url)
        query = parse_qs(parsed.query)
        assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == GOOGLE_AUTHORIZATION_ENDPOINT
        assert query["scope"] == [CALENDAR_EVENTS_READONLY]
        assert query["code_challenge_method"] == ["S256"]
        assert len(query["code_challenge"][0]) == 43
        assert query["access_type"] == ["offline"]
        assert "client-secret-example" not in url
        assert "client-secret-example" not in repr(oauth.config)
        assert "calendar" not in query["scope"][0].replace("calendar.events.readonly", "")


def test_google_oauth_redirect_is_https_or_fixed_loopback_and_scope_is_allowlisted():
    with pytest.raises(ValueError, match="loopback URL"):
        GoogleOAuthConfig("client", "secret", "http://oauth.attacker.example/callback")
    with pytest.raises(ValueError, match="loopback URL"):
        GoogleOAuthConfig("client", "secret", "https://user@google.example/callback")
    assert GoogleOAuthConfig("client", "secret", REDIRECT).redirect_uri == REDIRECT


def test_exchange_callback_validates_and_encrypts_credentials(client):
    payload = {
        "access_token": "google-access-secret-example",
        "refresh_token": "google-refresh-secret-example",
        "expires_in": 3600,
        "token_type": "Bearer",
        "scope": CALENDAR_EVENTS_READONLY,
    }
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return _response(payload=payload)

    vault = CredentialVault({"k1": KEY}, "k1")
    client_oauth = GoogleOAuthClient(
        GoogleOAuthConfig("client-id-example", "client-secret-example", REDIRECT),
        OAuthStateService(vault),
        post=post,
    )
    token_service = GoogleConnectionTokenService(vault, client_oauth)
    with client.app.state.SessionLocal() as session:
        owner = session.scalar(select(User).where(User.email == "owner@test.local"))
        url = client_oauth.authorization_url(
            session,
            workspace_id=owner.workspace_id,
            initiated_by=owner.id,
            requested_scopes=[CALENDAR_EVENTS_READONLY],
            allowed_redirect_uris={REDIRECT},
        )
        state = parse_qs(urlparse(url).query)["state"][0]
        token, scopes, workspace_id, _initiator = client_oauth.exchange_callback(
            session,
            state=state,
            code="one-time-auth-code",
            redirect_uri=REDIRECT,
        )
        connection = token_service.save_authorized_tokens(
            session,
            workspace_id=workspace_id,
            token=token,
            granted_scopes=scopes,
        )
        session.flush()
        assert connection.enabled is True
        assert connection.connection_status == "connected"
        assert connection.granted_scopes_json == [CALENDAR_EVENTS_READONLY]
        rows = list(session.scalars(select(IntegrationCredential)))
        assert {row.credential_kind for row in rows} == {"access_token", "refresh_token"}
        assert all("google-" not in row.ciphertext_b64 for row in rows)
        assert all(
            row.expires_at is None or row.expires_at.replace(tzinfo=UTC) > datetime.now(UTC)
            for row in rows
        )
        assert calls[0][0] == GOOGLE_TOKEN_ENDPOINT
        assert calls[0][1]["follow_redirects"] is False
        assert calls[0][1]["data"]["code_verifier"]
        audit_text = " ".join(
            str(item.details_json) for item in session.scalars(select(AuditEvent))
        )
        assert "google-access-secret-example" not in audit_text
        assert "google-refresh-secret-example" not in audit_text


def test_google_oauth_rejects_scope_expansion_missing_refresh_and_bad_responses(client):
    vault = CredentialVault({"k1": KEY}, "k1")

    def make_oauth(payload):
        oauth = GoogleOAuthClient(
            GoogleOAuthConfig("client-id", "client-secret", REDIRECT),
            OAuthStateService(vault),
            post=lambda *args, **kwargs: _response(payload=payload),
        )
        return oauth

    with client.app.state.SessionLocal() as session:
        owner = session.scalar(select(User).where(User.email == "owner@test.local"))
        expanded = make_oauth(
            {
                "access_token": "token",
                "refresh_token": "refresh",
                "expires_in": 3600,
                "token_type": "Bearer",
                "scope": f"{CALENDAR_EVENTS_READONLY} https://www.googleapis.com/auth/calendar",
            }
        )
        url = expanded.authorization_url(
            session,
            workspace_id=owner.workspace_id,
            initiated_by=owner.id,
            requested_scopes=[CALENDAR_EVENTS_READONLY],
            allowed_redirect_uris={REDIRECT},
        )
        with pytest.raises(OAuthProviderError, match="provider_scope_mismatch"):
            expanded.exchange_callback(
                session,
                state=parse_qs(urlparse(url).query)["state"][0],
                code="code",
                redirect_uri=REDIRECT,
            )
        no_refresh = make_oauth(
            {
                "access_token": "token",
                "expires_in": 3600,
                "token_type": "Bearer",
                "scope": CALENDAR_EVENTS_READONLY,
            }
        )
        url = no_refresh.authorization_url(
            session,
            workspace_id=owner.workspace_id,
            initiated_by=owner.id,
            requested_scopes=[CALENDAR_EVENTS_READONLY],
            allowed_redirect_uris={REDIRECT},
        )
        with pytest.raises(OAuthProviderError, match="offline_refresh_token_unavailable"):
            no_refresh.exchange_callback(
                session,
                state=parse_qs(urlparse(url).query)["state"][0],
                code="code",
                redirect_uri=REDIRECT,
            )


def test_google_refresh_updates_access_and_marks_reauthorization_on_invalid_grant(client):
    vault = CredentialVault({"k1": KEY}, "k1")
    outcomes = [
        _response(
            payload={
                "access_token": "new-access-secret-example",
                "expires_in": 1800,
                "token_type": "Bearer",
                "scope": CALENDAR_EVENTS_READONLY,
            }
        )
    ]
    oauth = GoogleOAuthClient(
        GoogleOAuthConfig("client-id", "client-secret", REDIRECT),
        OAuthStateService(vault),
        post=lambda *args, **kwargs: outcomes.pop(0),
    )
    lifecycle = GoogleConnectionTokenService(vault, oauth)
    with client.app.state.SessionLocal() as session:
        owner = session.scalar(select(User).where(User.email == "owner@test.local"))
        connection = ToolIntegration(
            workspace_id=owner.workspace_id, tool_key="google.calendar", display_name="Google"
        )
        session.add(connection)
        session.flush()
        vault.store(
            session,
            workspace_id=owner.workspace_id,
            integration_id=connection.id,
            credential_kind="refresh_token",
            value="refresh-secret-example",
        )
        connection.enabled = True
        connection.granted_scopes_json = [CALENDAR_EVENTS_READONLY]
        session.flush()
        access = lifecycle.refresh_connection(
            session, workspace_id=owner.workspace_id, integration_id=connection.id
        )
        assert access == "new-access-secret-example"
        assert (
            vault.load(
                session,
                workspace_id=owner.workspace_id,
                integration_id=connection.id,
                credential_kind="access_token",
            )
            == access
        )
        assert connection.connection_status == "connected"

        def invalid_grant(*args, **kwargs):
            return httpx.Response(
                400,
                json={"error": "invalid_grant"},
                request=httpx.Request("POST", GOOGLE_TOKEN_ENDPOINT),
            )

        oauth._post = invalid_grant
        with pytest.raises(OAuthProviderError) as exc_info:
            lifecycle.refresh_connection(
                session, workspace_id=owner.workspace_id, integration_id=connection.id
            )
        assert exc_info.value.reauthorization_required is True
        assert connection.connection_status == "reauthorization_required"
        assert connection.enabled is False


def test_disconnect_revokes_before_deleting_local_ciphertext(client):
    vault = CredentialVault({"k1": KEY}, "k1")
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return httpx.Response(200, request=httpx.Request("POST", url))

    oauth = GoogleOAuthClient(
        GoogleOAuthConfig("client-id", "client-secret", REDIRECT),
        OAuthStateService(vault),
        post=post,
    )
    lifecycle = GoogleConnectionTokenService(vault, oauth)
    with client.app.state.SessionLocal() as session:
        owner = session.scalar(select(User).where(User.email == "owner@test.local"))
        connection = ToolIntegration(
            workspace_id=owner.workspace_id, tool_key="google.calendar", display_name="Google"
        )
        session.add(connection)
        session.flush()
        connection_id, workspace_id = connection.id, owner.workspace_id
        vault.store(
            session,
            workspace_id=workspace_id,
            integration_id=connection_id,
            credential_kind="refresh_token",
            value="refresh-secret-example",
        )
        lifecycle.disconnect(session, workspace_id=workspace_id, integration_id=connection_id)
        assert calls[0][0] == GOOGLE_REVOCATION_ENDPOINT
        assert calls[0][1]["data"]["token"] == "refresh-secret-example"
        assert connection.connection_status == "disconnected"
        assert session.scalar(select(IntegrationCredential)) is None


def test_google_revocation_failure_preserves_local_credentials(client):
    vault = CredentialVault({"k1": KEY}, "k1")
    oauth = GoogleOAuthClient(
        GoogleOAuthConfig("client-id", "client-secret", REDIRECT),
        OAuthStateService(vault),
        post=lambda url, **kwargs: httpx.Response(503, request=httpx.Request("POST", url)),
    )
    lifecycle = GoogleConnectionTokenService(vault, oauth)
    with client.app.state.SessionLocal() as session:
        owner = session.scalar(select(User).where(User.email == "owner@test.local"))
        connection = ToolIntegration(
            workspace_id=owner.workspace_id, tool_key="google.calendar", display_name="Google"
        )
        session.add(connection)
        session.flush()
        vault.store(
            session,
            workspace_id=owner.workspace_id,
            integration_id=connection.id,
            credential_kind="refresh_token",
            value="refresh-secret-example",
        )
        with pytest.raises(OAuthProviderError, match="provider_revocation_failed"):
            lifecycle.disconnect(
                session, workspace_id=owner.workspace_id, integration_id=connection.id
            )
        assert session.scalar(select(IntegrationCredential)) is not None
