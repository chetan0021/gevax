import base64
import hashlib

import pytest
from sqlalchemy import select

from gevax.credential_vault import (
    CredentialVault,
    CredentialVaultError,
    OAuthStateService,
)
from gevax.models import IntegrationCredential, OAuthTransaction, ToolIntegration, User

KEY_1 = b"a" * 32
KEY_2 = b"b" * 32


def test_aes_gcm_credential_round_trip_binds_workspace_connection_and_kind():
    vault = CredentialVault({"k1": KEY_1}, "k1")
    encrypted = vault.encrypt(
        "token-value", workspace_id="w1", resource_id="c1", secret_kind="access_token"
    )
    assert "token-value" not in repr(encrypted)
    assert (
        vault.decrypt(encrypted, workspace_id="w1", resource_id="c1", secret_kind="access_token")
        == "token-value"
    )
    for context in (
        {"workspace_id": "w2", "resource_id": "c1", "secret_kind": "access_token"},
        {"workspace_id": "w1", "resource_id": "c2", "secret_kind": "access_token"},
        {"workspace_id": "w1", "resource_id": "c1", "secret_kind": "refresh_token"},
    ):
        with pytest.raises(CredentialVaultError, match="could not be decrypted"):
            vault.decrypt(encrypted, **context)


def test_vault_rejects_missing_malformed_and_unavailable_keys():
    with pytest.raises(CredentialVaultError, match="not configured"):
        CredentialVault.from_settings(
            type(
                "Settings",
                (),
                {
                    "credential_encryption_keyring_json": "",
                    "credential_encryption_active_key_id": "",
                },
            )()
        )
    malformed = base64.b64encode(b"short").decode()
    with pytest.raises(CredentialVaultError, match="invalid"):
        CredentialVault({"k1": base64.b64decode(malformed)}, "k1")
    encrypted = CredentialVault({"k1": KEY_1}, "k1").encrypt(
        "secret", workspace_id="w", resource_id="c", secret_kind="access_token"
    )
    with pytest.raises(CredentialVaultError, match="key is unavailable"):
        CredentialVault({"k2": KEY_2}, "k2").decrypt(
            encrypted, workspace_id="w", resource_id="c", secret_kind="access_token"
        )


def test_store_load_redacts_and_isolates_credentials_per_workspace(client):
    vault = CredentialVault({"k1": KEY_1}, "k1")
    with client.app.state.SessionLocal() as session:
        owner = session.scalar(select(User).where(User.email == "owner@test.local"))
        other = session.scalar(select(User).where(User.email == "other@test.local"))
        connection = ToolIntegration(
            workspace_id=owner.workspace_id,
            tool_key="google.calendar",
            display_name="Calendar",
            provider_key="google.calendar",
        )
        session.add(connection)
        session.flush()
        connection_id = connection.id
        workspace_id = owner.workspace_id
        other_workspace_id = other.workspace_id
        with pytest.raises(CredentialVaultError, match="actor does not belong"):
            vault.store(
                session,
                workspace_id=workspace_id,
                integration_id=connection_id,
                credential_kind="refresh_token",
                value="cross-workspace-actor-secret",
                actor_id=other.id,
            )
        vault.store(
            session,
            workspace_id=workspace_id,
            integration_id=connection_id,
            credential_kind="refresh_token",
            value="refresh-secret-example",
        )
        session.flush()
        row = session.scalar(select(IntegrationCredential))
        assert row.ciphertext_b64 != "refresh-secret-example"
        assert "refresh-secret-example" not in repr(row)
        assert (
            vault.load(
                session,
                workspace_id=workspace_id,
                integration_id=connection_id,
                credential_kind="refresh_token",
            )
            == "refresh-secret-example"
        )
        with pytest.raises(CredentialVaultError, match="unavailable"):
            vault.load(
                session,
                workspace_id=other_workspace_id,
                integration_id=connection_id,
                credential_kind="refresh_token",
            )
        with pytest.raises(CredentialVaultError, match="not found"):
            vault.store(
                session,
                workspace_id=other_workspace_id,
                integration_id=connection_id,
                credential_kind="access_token",
                value="cross-workspace-attempt",
            )


def test_key_rotation_reencrypts_data_without_changing_plaintext(client):
    old_vault = CredentialVault({"k1": KEY_1}, "k1")
    new_vault = CredentialVault({"k1": KEY_1, "k2": KEY_2}, "k2")
    with client.app.state.SessionLocal() as session:
        owner = session.scalar(select(User).where(User.email == "owner@test.local"))
        connection = ToolIntegration(
            workspace_id=owner.workspace_id,
            tool_key="google.gmail",
            display_name="Gmail",
        )
        session.add(connection)
        session.flush()
        old_vault.store(
            session,
            workspace_id=owner.workspace_id,
            integration_id=connection.id,
            credential_kind="access_token",
            value="access-secret-example",
        )
        session.flush()
        connection_id, workspace_id = connection.id, owner.workspace_id
        session.commit()
        assert (
            new_vault.rotate_connection_credentials(
                session, workspace_id=workspace_id, integration_id=connection_id
            )
            == 1
        )
        row = session.scalar(select(IntegrationCredential))
        assert row.key_id == "k2"
        assert (
            new_vault.load(
                session,
                workspace_id=workspace_id,
                integration_id=connection_id,
                credential_kind="access_token",
            )
            == "access-secret-example"
        )
        assert connection.revision == 3


def test_delete_connection_credentials_disables_connection(client):
    vault = CredentialVault({"k1": KEY_1}, "k1")
    with client.app.state.SessionLocal() as session:
        owner = session.scalar(select(User).where(User.email == "owner@test.local"))
        connection = ToolIntegration(
            workspace_id=owner.workspace_id, tool_key="slack.oauth", display_name="Slack"
        )
        session.add(connection)
        session.flush()
        connection_id, workspace_id = connection.id, owner.workspace_id
        vault.store(
            session,
            workspace_id=workspace_id,
            integration_id=connection_id,
            credential_kind="access_token",
            value="slack-token-example",
        )
        session.flush()
        assert (
            vault.delete_connection_credentials(
                session, workspace_id=workspace_id, integration_id=connection_id
            )
            == 1
        )
        assert connection.enabled is False
        assert connection.connection_status == "disconnected"
        assert session.scalar(select(IntegrationCredential)) is None


def test_oauth_state_pkce_is_workspace_bound_exact_redirect_and_single_use(client):
    vault = CredentialVault({"k1": KEY_1}, "k1")
    oauth = OAuthStateService(vault)
    with client.app.state.SessionLocal() as session:
        owner = session.scalar(select(User).where(User.email == "owner@test.local"))
        attempt = oauth.issue(
            session,
            workspace_id=owner.workspace_id,
            initiated_by=owner.id,
            provider_key="google.calendar",
            allowed_provider_keys={"google.calendar"},
            redirect_uri="http://127.0.0.1:8000/v1/oauth/google/callback",
            allowed_redirect_uris={"http://127.0.0.1:8000/v1/oauth/google/callback"},
            requested_scopes=["calendar.events.readonly"],
            allowed_scopes={"calendar.events.readonly"},
        )
        session.flush()
        row = session.scalar(select(OAuthTransaction))
        assert row.state_hash == hashlib.sha256(attempt.state.encode()).hexdigest()
        assert attempt.state not in row.state_hash
        assert "oauth" not in row.verifier_ciphertext_b64
        with pytest.raises(CredentialVaultError, match="invalid or expired"):
            oauth.consume(
                session,
                state=attempt.state,
                provider_key="google.calendar",
                redirect_uri="https://evil.example/callback",
            )
        consumed = oauth.consume(
            session,
            state=attempt.state,
            provider_key="google.calendar",
            redirect_uri="http://127.0.0.1:8000/v1/oauth/google/callback",
        )
        assert consumed.workspace_id == owner.workspace_id
        assert consumed.initiated_by == owner.id
        assert consumed.requested_scopes == ("calendar.events.readonly",)
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(consumed.code_verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        assert challenge == attempt.code_challenge
        with pytest.raises(CredentialVaultError, match="invalid or expired"):
            oauth.consume(
                session,
                state=attempt.state,
                provider_key="google.calendar",
                redirect_uri="http://127.0.0.1:8000/v1/oauth/google/callback",
            )


def test_oauth_rejects_unregistered_redirect_and_expired_state(client):
    vault = CredentialVault({"k1": KEY_1}, "k1")
    oauth = OAuthStateService(vault)
    with client.app.state.SessionLocal() as session:
        owner = session.scalar(select(User).where(User.email == "owner@test.local"))
        with pytest.raises(CredentialVaultError, match="not registered"):
            oauth.issue(
                session,
                workspace_id=owner.workspace_id,
                initiated_by=owner.id,
                provider_key="google.calendar",
                allowed_provider_keys={"google.calendar"},
                redirect_uri="https://attacker.example/callback",
                allowed_redirect_uris={"http://127.0.0.1:8000/v1/oauth/google/callback"},
                requested_scopes=[],
                allowed_scopes={"calendar.events.readonly"},
            )
        attempt = oauth.issue(
            session,
            workspace_id=owner.workspace_id,
            initiated_by=owner.id,
            provider_key="google.calendar",
            allowed_provider_keys={"google.calendar"},
            redirect_uri="http://127.0.0.1:8000/v1/oauth/google/callback",
            allowed_redirect_uris={"http://127.0.0.1:8000/v1/oauth/google/callback"},
            requested_scopes=[],
            allowed_scopes={"calendar.events.readonly"},
        )
        session.flush()
        transaction = session.scalar(select(OAuthTransaction))
        transaction.expires_at = transaction.expires_at.replace(year=2000)
        session.flush()
        with pytest.raises(CredentialVaultError, match="invalid or expired"):
            oauth.consume(
                session,
                state=attempt.state,
                provider_key="google.calendar",
                redirect_uri="http://127.0.0.1:8000/v1/oauth/google/callback",
            )


def test_oauth_issue_rejects_unregistered_provider_scope_and_cross_workspace_actor(client):
    vault = CredentialVault({"k1": KEY_1}, "k1")
    oauth = OAuthStateService(vault)
    with client.app.state.SessionLocal() as session:
        owner = session.scalar(select(User).where(User.email == "owner@test.local"))
        other = session.scalar(select(User).where(User.email == "other@test.local"))
        args = {
            "session": session,
            "workspace_id": owner.workspace_id,
            "initiated_by": owner.id,
            "provider_key": "google.calendar",
            "allowed_provider_keys": {"google.calendar"},
            "redirect_uri": "http://127.0.0.1:8000/v1/oauth/google/callback",
            "allowed_redirect_uris": {"http://127.0.0.1:8000/v1/oauth/google/callback"},
            "requested_scopes": ["calendar.events.readonly"],
            "allowed_scopes": {"calendar.events.readonly"},
        }
        with pytest.raises(CredentialVaultError, match="provider is not registered"):
            oauth.issue(**{**args, "allowed_provider_keys": set()})
        with pytest.raises(CredentialVaultError, match="scope is not allowed"):
            oauth.issue(**{**args, "allowed_scopes": set()})
        with pytest.raises(CredentialVaultError, match="does not belong"):
            oauth.issue(**{**args, "initiated_by": other.id})
