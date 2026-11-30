"""Environment-backed configuration with fail-closed production defaults."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Load private local settings from the project root; process variables still win.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(dotenv_path=PROJECT_ROOT / ".env", override=False)


@dataclass(frozen=True)
class Settings:
    environment: str = "development"
    database_url: str = field(default="sqlite:///./gevax.db", repr=False)
    auth_secret: str = field(default="", repr=False)
    token_ttl_seconds: int = 3600
    log_level: str = "INFO"
    gemini_api_key: str = field(default="", repr=False)
    gemini_live_model: str = "gemini-3.8-live"
    gemini_search_enabled: bool = False
    tavily_api_key: str = field(default="", repr=False)
    weather_enabled: bool = True
    gemini_workflow_model: str = "gemini-3.8-flash"
    gemini_workflow_fallback_model: str = "gemini-3.6-flash"
    slack_webhook_url: str = field(default="", repr=False)
    slack_timeout_seconds: int = 8
    telegram_bot_token: str = field(default="", repr=False)
    github_token: str = field(default="", repr=False)
    github_repository: str = ""
    discord_webhook_url: str = field(default="", repr=False)
    notion_token: str = field(default="", repr=False)
    notion_parent_page_id: str = ""
    google_sheets_service_account_json: str = field(default="", repr=False)
    google_sheets_spreadsheet_id: str = ""
    google_oauth_client_id: str = field(default="", repr=False)
    google_oauth_client_secret: str = field(default="", repr=False)
    google_oauth_redirect_uri: str = ""
    credential_encryption_keyring_json: str = field(default="", repr=False)
    credential_encryption_active_key_id: str = ""
    allowed_origins: tuple[str, ...] = ("http://localhost:5173",)
    single_user_mode: bool = False
    demo_user_email: str = "owner@localhost"
    demo_workspace_name: str = "Local Demo"
    db_pool_size: int = 5
    db_max_overflow: int = 10
    db_pool_timeout_seconds: int = 30
    db_pool_recycle_seconds: int = 1800
    db_connect_timeout_seconds: int = 8

    def __post_init__(self) -> None:
        if self.environment == "production" and len(self.auth_secret) < 32:
            raise ValueError("GEVAX_AUTH_SECRET must contain at least 32 characters in production")
        if self.single_user_mode and self.environment != "development":
            raise ValueError("GEVAX_SINGLE_USER_MODE is allowed only in development")
        if not self.demo_user_email or not self.demo_workspace_name:
            raise ValueError("Configured demo user email and workspace name must not be empty")
        if self.environment == "production" and self.database_url.startswith("sqlite"):
            raise ValueError("Production requires a PostgreSQL database URL")
        if self.db_pool_size < 1 or self.db_max_overflow < 0:
            raise ValueError("Database pool size must be positive and max overflow non-negative")
        if not 1 <= self.slack_timeout_seconds <= 30:
            raise ValueError("GEVAX_SLACK_TIMEOUT_SECONDS must be between 1 and 30")
        if (
            min(
                self.db_pool_timeout_seconds,
                self.db_pool_recycle_seconds,
                self.db_connect_timeout_seconds,
            )
            < 1
        ):
            raise ValueError("Database pool and connection timeouts must be positive")

    @classmethod
    def from_env(cls) -> "Settings":
        origins = os.getenv("GEVAX_ALLOWED_ORIGINS", "http://localhost:5173")
        secret = os.getenv("GEVAX_AUTH_SECRET", "")
        env = os.getenv("GEVAX_ENV", "development").lower()
        single_user_value = os.getenv("GEVAX_SINGLE_USER_MODE", "false").strip().lower()
        if single_user_value not in {"true", "false", "1", "0", "yes", "no"}:
            raise ValueError("GEVAX_SINGLE_USER_MODE must be true or false")

        def boolean_setting(name: str, default: bool) -> bool:
            raw = os.getenv(name, str(default)).strip().lower()
            if raw not in {"true", "false", "1", "0", "yes", "no"}:
                raise ValueError(f"{name} must be true or false")
            return raw in {"true", "1", "yes"}

        def integer_setting(name: str, default: int) -> int:
            try:
                return int(os.getenv(name, str(default)))
            except ValueError:
                raise ValueError(f"{name} must be an integer") from None

        return cls(
            environment=env,
            database_url=os.getenv("GEVAX_DATABASE_URL", "sqlite:///./gevax.db"),
            auth_secret=secret
            or ("local-development-only-change-me" if env != "production" else ""),
            token_ttl_seconds=int(os.getenv("GEVAX_TOKEN_TTL_SECONDS", "3600")),
            log_level=os.getenv("GEVAX_LOG_LEVEL", "INFO").upper(),
            gemini_api_key=os.getenv("GEVAX_GEMINI_API_KEY", ""),
            gemini_live_model=os.getenv("GEVAX_GEMINI_LIVE_MODEL", "gemini-3.8-live"),
            gemini_search_enabled=boolean_setting("GEVAX_SEARCH_ENABLED", False),
            tavily_api_key=os.getenv("GEVAX_TAVILY_API_KEY", "").strip(),
            weather_enabled=boolean_setting("GEVAX_WEATHER_ENABLED", True),
            gemini_workflow_model=os.getenv("GEVAX_GEMINI_WORKFLOW_MODEL", "gemini-3.8-flash"),
            gemini_workflow_fallback_model=os.getenv(
                "GEVAX_GEMINI_WORKFLOW_FALLBACK_MODEL", "gemini-3.6-flash"
            ),
            slack_webhook_url=os.getenv("GEVAX_SLACK_WEBHOOK_URL", "").strip(),
            slack_timeout_seconds=integer_setting("GEVAX_SLACK_TIMEOUT_SECONDS", 8),
            telegram_bot_token=os.getenv("GEVAX_TELEGRAM_BOT_TOKEN", "").strip(),
            github_token=os.getenv("GEVAX_GITHUB_TOKEN", "").strip(),
            github_repository=os.getenv("GEVAX_GITHUB_REPOSITORY", "").strip(),
            discord_webhook_url=os.getenv("GEVAX_DISCORD_WEBHOOK_URL", "").strip(),
            notion_token=os.getenv("GEVAX_NOTION_TOKEN", "").strip(),
            notion_parent_page_id=os.getenv("GEVAX_NOTION_PARENT_PAGE_ID", "").strip(),
            google_sheets_service_account_json=os.getenv("GEVAX_GOOGLE_SHEETS_SERVICE_ACCOUNT_JSON", "").strip(),
            google_sheets_spreadsheet_id=os.getenv("GEVAX_GOOGLE_SHEETS_SPREADSHEET_ID", "").strip(),
            google_oauth_client_id=os.getenv("GEVAX_GOOGLE_OAUTH_CLIENT_ID", "").strip(),
            google_oauth_client_secret=os.getenv("GEVAX_GOOGLE_OAUTH_CLIENT_SECRET", "").strip(),
            google_oauth_redirect_uri=os.getenv("GEVAX_GOOGLE_OAUTH_REDIRECT_URI", "").strip(),
            credential_encryption_keyring_json=os.getenv(
                "GEVAX_CREDENTIAL_ENCRYPTION_KEYRING_JSON", ""
            ),
            credential_encryption_active_key_id=os.getenv(
                "GEVAX_CREDENTIAL_ENCRYPTION_ACTIVE_KEY_ID", ""
            ).strip(),
            allowed_origins=tuple(
                origin.strip() for origin in origins.split(",") if origin.strip()
            ),
            single_user_mode=single_user_value in {"true", "1", "yes"},
            demo_user_email=os.getenv("GEVAX_DEMO_USER_EMAIL", "owner@localhost").strip().lower(),
            demo_workspace_name=os.getenv("GEVAX_DEMO_WORKSPACE_NAME", "Local Demo").strip(),
            db_pool_size=integer_setting("GEVAX_DB_POOL_SIZE", 5),
            db_max_overflow=integer_setting("GEVAX_DB_MAX_OVERFLOW", 10),
            db_pool_timeout_seconds=integer_setting("GEVAX_DB_POOL_TIMEOUT_SECONDS", 30),
            db_pool_recycle_seconds=integer_setting("GEVAX_DB_POOL_RECYCLE_SECONDS", 1800),
            db_connect_timeout_seconds=integer_setting("GEVAX_DB_CONNECT_TIMEOUT_SECONDS", 8),
        )
