import pytest

from gevax.config import Settings


def test_production_requires_strong_auth_secret(monkeypatch):
    monkeypatch.setenv("GEVAX_ENV", "production")
    monkeypatch.setenv("GEVAX_AUTH_SECRET", "short")
    with pytest.raises(ValueError, match="at least 32"):
        Settings.from_env()


def test_development_configuration_defaults(monkeypatch):
    monkeypatch.delenv("GEVAX_ENV", raising=False)
    monkeypatch.delenv("GEVAX_AUTH_SECRET", raising=False)
    monkeypatch.delenv("GEVAX_DATABASE_URL", raising=False)
    settings = Settings.from_env()
    assert settings.environment == "development"
    assert settings.database_url.startswith("sqlite")
    assert settings.auth_secret


def test_single_user_mode_is_explicit_and_development_only(monkeypatch):
    monkeypatch.setenv("GEVAX_ENV", "development")
    monkeypatch.setenv("GEVAX_SINGLE_USER_MODE", "true")
    settings = Settings.from_env()
    assert settings.single_user_mode is True
    assert settings.demo_user_email == "owner@localhost"
    assert settings.demo_workspace_name == "Local Demo"

    monkeypatch.setenv("GEVAX_ENV", "production")
    monkeypatch.setenv("GEVAX_AUTH_SECRET", "test-secret-with-at-least-thirty-two-chars")
    monkeypatch.setenv(
        "GEVAX_DATABASE_URL",
        "postgresql+psycopg://user:password@localhost:5432/gevax",
    )
    with pytest.raises(ValueError, match="only in development"):
        Settings.from_env()


def test_database_pool_settings_validate(monkeypatch):
    monkeypatch.setenv("GEVAX_DB_POOL_SIZE", "0")
    with pytest.raises(ValueError, match="pool size"):
        Settings.from_env()


def test_free_web_features_default_safely_and_validate_flags(monkeypatch):
    monkeypatch.setenv("GEVAX_SEARCH_ENABLED", "false")
    monkeypatch.setenv("GEVAX_TAVILY_API_KEY", "")
    monkeypatch.setenv("GEVAX_WEATHER_ENABLED", "true")
    defaults = Settings.from_env()
    assert defaults.gemini_search_enabled is False
    assert defaults.tavily_api_key == ""
    assert defaults.weather_enabled is True

    monkeypatch.setenv("GEVAX_SEARCH_ENABLED", "true")
    monkeypatch.setenv("GEVAX_TAVILY_API_KEY", "local-test-key")
    monkeypatch.setenv("GEVAX_WEATHER_ENABLED", "false")
    configured = Settings.from_env()
    assert configured.gemini_search_enabled is True
    assert configured.tavily_api_key == "local-test-key"
    assert configured.weather_enabled is False

    monkeypatch.setenv("GEVAX_WEATHER_ENABLED", "sometimes")
    with pytest.raises(ValueError, match="GEVAX_WEATHER_ENABLED"):
        Settings.from_env()


def test_settings_repr_redacts_database_and_provider_secrets():
    settings = Settings(
        database_url="postgresql://user:db-secret@host/db",
        auth_secret="auth-secret-example",
        gemini_api_key="gemini-secret-example",
        slack_webhook_url="slack-secret-example",
        google_oauth_client_id="google-client-id-example",
        google_oauth_client_secret="google-client-secret-example",
        credential_encryption_keyring_json='{"key":"base64-secret-example"}',
    )
    rendered = repr(settings)
    for secret in (
        "db-secret",
        "auth-secret-example",
        "gemini-secret-example",
        "slack-secret-example",
        "google-client-id-example",
        "google-client-secret-example",
        "base64-secret-example",
    ):
        assert secret not in rendered
