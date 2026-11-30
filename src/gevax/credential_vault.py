"""Workspace-bound authenticated encryption for integration credentials.

The application deliberately does not create encryption keys. Operators provide
an active key and any old keys needed during rotation through a protected secret
source. Ciphertexts are bound to their workspace, connection, and credential kind.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from gevax.config import Settings
from gevax.models import AuditEvent, IntegrationCredential, OAuthTransaction, ToolIntegration, User


class CredentialVaultError(ValueError):
    """Safe, non-secret error raised for credential encryption failures."""


_KEY_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
_CREDENTIAL_KINDS = {"access_token", "refresh_token", "provider_secret"}


@dataclass(frozen=True, slots=True)
class EncryptedValue:
    key_id: str
    nonce_b64: str
    ciphertext_b64: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class OAuthAttempt:
    state: str = field(repr=False)
    code_challenge: str
    code_challenge_method: str = "S256"


@dataclass(frozen=True, slots=True)
class ConsumedOAuthTransaction:
    workspace_id: str
    initiated_by: str | None
    provider_key: str
    redirect_uri: str
    requested_scopes: tuple[str, ...]
    code_verifier: str = field(repr=False)


class CredentialVault:
    """AES-256-GCM envelope operations and workspace-scoped credential access."""

    def __init__(self, keys: Mapping[str, bytes], active_key_id: str):
        if not _KEY_ID_PATTERN.fullmatch(active_key_id or ""):
            raise CredentialVaultError("Credential encryption active key is not configured")
        copied = dict(keys)
        if active_key_id not in copied:
            raise CredentialVaultError("Active credential encryption key is unavailable")
        for key_id, key in copied.items():
            if not _KEY_ID_PATTERN.fullmatch(key_id) or len(key) != 32:
                raise CredentialVaultError("Credential encryption keyring is invalid")
        self._keys = copied
        self.active_key_id = active_key_id

    @classmethod
    def from_settings(cls, settings: Settings) -> CredentialVault:
        raw = settings.credential_encryption_keyring_json
        active_key_id = settings.credential_encryption_active_key_id
        if not raw or not active_key_id:
            raise CredentialVaultError("Credential encryption is not configured")
        try:
            encoded_keys = json.loads(raw)
            if not isinstance(encoded_keys, dict) or not encoded_keys:
                raise ValueError
            keys = {
                key_id: base64.b64decode(encoded, validate=True)
                for key_id, encoded in encoded_keys.items()
                if isinstance(key_id, str) and isinstance(encoded, str)
            }
            if len(keys) != len(encoded_keys):
                raise ValueError
        except (ValueError, TypeError, json.JSONDecodeError):
            raise CredentialVaultError("Credential encryption keyring is invalid") from None
        return cls(keys, active_key_id)

    @staticmethod
    def _aad(workspace_id: str, resource_id: str, secret_kind: str) -> bytes:
        return f"gevax:credential:v1:{workspace_id}:{resource_id}:{secret_kind}".encode()

    def encrypt(
        self, value: str, *, workspace_id: str, resource_id: str, secret_kind: str
    ) -> EncryptedValue:
        if not isinstance(value, str) or not value:
            raise CredentialVaultError("Credential value must not be empty")
        nonce = secrets.token_bytes(12)
        encrypted = AESGCM(self._keys[self.active_key_id]).encrypt(
            nonce, value.encode("utf-8"), self._aad(workspace_id, resource_id, secret_kind)
        )
        return EncryptedValue(
            key_id=self.active_key_id,
            nonce_b64=base64.b64encode(nonce).decode("ascii"),
            ciphertext_b64=base64.b64encode(encrypted).decode("ascii"),
        )

    def decrypt(
        self,
        encrypted: EncryptedValue,
        *,
        workspace_id: str,
        resource_id: str,
        secret_kind: str,
    ) -> str:
        key = self._keys.get(encrypted.key_id)
        if key is None:
            raise CredentialVaultError("Credential encryption key is unavailable")
        try:
            nonce = base64.b64decode(encrypted.nonce_b64, validate=True)
            ciphertext = base64.b64decode(encrypted.ciphertext_b64, validate=True)
            if len(nonce) != 12:
                raise ValueError
            clear = AESGCM(key).decrypt(
                nonce, ciphertext, self._aad(workspace_id, resource_id, secret_kind)
            )
            return clear.decode("utf-8")
        except (InvalidTag, ValueError, UnicodeDecodeError):
            raise CredentialVaultError("Credential could not be decrypted") from None

    @staticmethod
    def _validate_actor(session: Session, *, workspace_id: str, actor_id: str | None) -> None:
        if actor_id is not None and session.scalar(
            select(User.id).where(User.id == actor_id, User.workspace_id == workspace_id)
        ) is None:
            raise CredentialVaultError("Credential actor does not belong to this workspace")

    def store(
        self,
        session: Session,
        *,
        workspace_id: str,
        integration_id: str,
        credential_kind: str,
        value: str,
        expires_at: datetime | None = None,
        actor_id: str | None = None,
    ) -> None:
        if credential_kind not in _CREDENTIAL_KINDS:
            raise CredentialVaultError("Credential kind is unsupported")
        self._validate_actor(session, workspace_id=workspace_id, actor_id=actor_id)
        connection = session.scalar(
            select(ToolIntegration).where(
                ToolIntegration.id == integration_id,
                ToolIntegration.workspace_id == workspace_id,
            )
        )
        if connection is None:
            raise CredentialVaultError("Integration connection not found")
        encrypted = self.encrypt(
            value,
            workspace_id=workspace_id,
            resource_id=integration_id,
            secret_kind=credential_kind,
        )
        row = session.scalar(
            select(IntegrationCredential).where(
                IntegrationCredential.integration_id == integration_id,
                IntegrationCredential.workspace_id == workspace_id,
                IntegrationCredential.credential_kind == credential_kind,
            )
        )
        is_new = row is None
        if row is None:
            row = IntegrationCredential(
                integration_id=integration_id,
                workspace_id=workspace_id,
                credential_kind=credential_kind,
                key_id=encrypted.key_id,
                nonce_b64=encrypted.nonce_b64,
                ciphertext_b64=encrypted.ciphertext_b64,
                expires_at=expires_at,
            )
            session.add(row)
        else:
            row.key_id = encrypted.key_id
            row.nonce_b64 = encrypted.nonce_b64
            row.ciphertext_b64 = encrypted.ciphertext_b64
            row.expires_at = expires_at
            row.rotated_at = datetime.now(UTC)
        connection.revision += 1
        connection.connection_status = "configured"
        session.add(
            AuditEvent(
                workspace_id=workspace_id,
                actor_id=actor_id,
                action=(
                    "integration.credential_stored" if is_new else "integration.credential_rotated"
                ),
                resource_type="integration",
                resource_id=integration_id,
                details_json={"credential_kind": credential_kind, "key_id": encrypted.key_id},
            )
        )
        session.flush()

    def load(
        self,
        session: Session,
        *,
        workspace_id: str,
        integration_id: str,
        credential_kind: str,
    ) -> str:
        row = session.scalar(
            select(IntegrationCredential).where(
                IntegrationCredential.integration_id == integration_id,
                IntegrationCredential.workspace_id == workspace_id,
                IntegrationCredential.credential_kind == credential_kind,
            )
        )
        if row is None:
            raise CredentialVaultError("Integration credential is unavailable")
        return self.decrypt(
            EncryptedValue(row.key_id, row.nonce_b64, row.ciphertext_b64),
            workspace_id=workspace_id,
            resource_id=integration_id,
            secret_kind=credential_kind,
        )

    def delete_connection_credentials(
        self,
        session: Session,
        *,
        workspace_id: str,
        integration_id: str,
        actor_id: str | None = None,
    ) -> int:
        self._validate_actor(session, workspace_id=workspace_id, actor_id=actor_id)
        connection = session.scalar(
            select(ToolIntegration).where(
                ToolIntegration.id == integration_id,
                ToolIntegration.workspace_id == workspace_id,
            )
        )
        if connection is None:
            raise CredentialVaultError("Integration connection not found")
        result = session.execute(
            delete(IntegrationCredential).where(
                IntegrationCredential.integration_id == integration_id,
                IntegrationCredential.workspace_id == workspace_id,
            )
        )
        connection.enabled = False
        connection.connection_status = "disconnected"
        connection.revision += 1
        session.add(
            AuditEvent(
                workspace_id=workspace_id,
                actor_id=actor_id,
                action="integration.credentials_deleted",
                resource_type="integration",
                resource_id=integration_id,
                details_json={"credential_count": result.rowcount or 0},
            )
        )
        return result.rowcount or 0

    def rotate_connection_credentials(
        self,
        session: Session,
        *,
        workspace_id: str,
        integration_id: str,
        actor_id: str | None = None,
    ) -> int:
        self._validate_actor(session, workspace_id=workspace_id, actor_id=actor_id)
        connection = session.scalar(
            select(ToolIntegration).where(
                ToolIntegration.id == integration_id,
                ToolIntegration.workspace_id == workspace_id,
            )
        )
        if connection is None:
            raise CredentialVaultError("Integration connection not found")
        rows = list(
            session.scalars(
                select(IntegrationCredential).where(
                    IntegrationCredential.integration_id == integration_id,
                    IntegrationCredential.workspace_id == workspace_id,
                )
            )
        )
        now = datetime.now(UTC)
        for row in rows:
            clear = self.decrypt(
                EncryptedValue(row.key_id, row.nonce_b64, row.ciphertext_b64),
                workspace_id=workspace_id,
                resource_id=integration_id,
                secret_kind=row.credential_kind,
            )
            encrypted = self.encrypt(
                clear,
                workspace_id=workspace_id,
                resource_id=integration_id,
                secret_kind=row.credential_kind,
            )
            row.key_id = encrypted.key_id
            row.nonce_b64 = encrypted.nonce_b64
            row.ciphertext_b64 = encrypted.ciphertext_b64
            row.rotated_at = now
        if rows:
            connection.revision += 1
            session.add(
                AuditEvent(
                    workspace_id=workspace_id,
                    actor_id=actor_id,
                    action="integration.credentials_reencrypted",
                    resource_type="integration",
                    resource_id=integration_id,
                    details_json={"credential_count": len(rows), "key_id": self.active_key_id},
                )
            )
        return len(rows)


class OAuthStateService:
    """One-time OAuth state and PKCE verifier persistence; no provider calls."""

    def __init__(self, vault: CredentialVault, *, ttl_seconds: int = 600):
        if not 60 <= ttl_seconds <= 1800:
            raise ValueError("OAuth state lifetime must be between 60 and 1800 seconds")
        self.vault = vault
        self.ttl_seconds = ttl_seconds

    def issue(
        self,
        session: Session,
        *,
        workspace_id: str,
        initiated_by: str | None,
        provider_key: str,
        allowed_provider_keys: set[str],
        redirect_uri: str,
        allowed_redirect_uris: set[str],
        requested_scopes: list[str],
        allowed_scopes: set[str],
    ) -> OAuthAttempt:
        if provider_key not in allowed_provider_keys:
            raise CredentialVaultError("OAuth provider is not registered")
        if redirect_uri not in allowed_redirect_uris:
            raise CredentialVaultError("OAuth redirect URI is not registered")
        if not provider_key or len(provider_key) > 80:
            raise CredentialVaultError("OAuth provider is invalid")
        if len(requested_scopes) > 40 or any(
            not scope or len(scope) > 300 for scope in requested_scopes
        ):
            raise CredentialVaultError("OAuth scope request is invalid")
        if not set(requested_scopes) <= allowed_scopes:
            raise CredentialVaultError("OAuth requested scope is not allowed")
        if (
            initiated_by is not None
            and session.scalar(
                select(User).where(User.id == initiated_by, User.workspace_id == workspace_id)
            )
            is None
        ):
            raise CredentialVaultError("OAuth initiator does not belong to this workspace")
        transaction_id = secrets.token_urlsafe(24)
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        encrypted = self.vault.encrypt(
            verifier,
            workspace_id=workspace_id,
            resource_id=transaction_id,
            secret_kind="oauth_pkce_verifier",
        )
        row = OAuthTransaction(
            id=transaction_id,
            workspace_id=workspace_id,
            initiated_by=initiated_by,
            provider_key=provider_key,
            state_hash=hashlib.sha256(state.encode()).hexdigest(),
            redirect_uri=redirect_uri,
            requested_scopes_json=sorted(set(requested_scopes)),
            key_id=encrypted.key_id,
            verifier_nonce_b64=encrypted.nonce_b64,
            verifier_ciphertext_b64=encrypted.ciphertext_b64,
            expires_at=datetime.now(UTC) + timedelta(seconds=self.ttl_seconds),
        )
        session.add(row)
        session.add(
            AuditEvent(
                workspace_id=workspace_id,
                actor_id=initiated_by,
                action="integration.oauth_started",
                resource_type="integration_oauth_transaction",
                resource_id=transaction_id,
                details_json={
                    "provider_key": provider_key,
                    "requested_scopes": sorted(set(requested_scopes)),
                },
            )
        )
        session.flush()
        return OAuthAttempt(state=state, code_challenge=challenge)

    def consume(
        self,
        session: Session,
        *,
        state: str,
        provider_key: str,
        redirect_uri: str,
    ) -> ConsumedOAuthTransaction:
        if not state or len(state) > 200:
            raise CredentialVaultError("OAuth state is invalid or expired")
        state_hash = hashlib.sha256(state.encode()).hexdigest()
        now = datetime.now(UTC)
        row = session.scalar(
            select(OAuthTransaction).where(
                OAuthTransaction.state_hash == state_hash,
                OAuthTransaction.provider_key == provider_key,
                OAuthTransaction.redirect_uri == redirect_uri,
                OAuthTransaction.expires_at > now,
                OAuthTransaction.consumed_at.is_(None),
            )
        )
        if row is None:
            raise CredentialVaultError("OAuth state is invalid or expired")
        claimed = session.execute(
            update(OAuthTransaction)
            .where(
                OAuthTransaction.id == row.id,
                OAuthTransaction.consumed_at.is_(None),
                OAuthTransaction.expires_at > now,
            )
            .values(consumed_at=now)
            .execution_options(synchronize_session=False)
        )
        if claimed.rowcount != 1:
            raise CredentialVaultError("OAuth state is invalid or expired")
        session.add(
            AuditEvent(
                workspace_id=row.workspace_id,
                actor_id=row.initiated_by,
                action="integration.oauth_state_consumed",
                resource_type="integration_oauth_transaction",
                resource_id=row.id,
                details_json={"provider_key": row.provider_key},
            )
        )
        verifier = self.vault.decrypt(
            EncryptedValue(row.key_id, row.verifier_nonce_b64, row.verifier_ciphertext_b64),
            workspace_id=row.workspace_id,
            resource_id=row.id,
            secret_kind="oauth_pkce_verifier",
        )
        return ConsumedOAuthTransaction(
            workspace_id=row.workspace_id,
            initiated_by=row.initiated_by,
            provider_key=row.provider_key,
            redirect_uri=row.redirect_uri,
            requested_scopes=tuple(row.requested_scopes_json),
            code_verifier=verifier,
        )

    @staticmethod
    def purge_expired(session: Session, *, now: datetime | None = None) -> int:
        result = session.execute(
            delete(OAuthTransaction).where(
                OAuthTransaction.expires_at <= (now or datetime.now(UTC))
            )
        )
        return result.rowcount or 0


def safe_credential_metadata(row: IntegrationCredential) -> dict[str, str]:
    """Return identifiers only; never expose ciphertext, nonce, or key material."""
    return {
        "credential_kind": row.credential_kind,
        "key_id": row.key_id,
        "updated_at": row.updated_at.isoformat(),
    }
