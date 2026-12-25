"""Application configuration."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

INSECURE_DEV_SECRET = "dev-only-change-me-32-bytes-minimum"
INSECURE_DEV_MARKER_SECRET = "dev-only-marker-secret-change-me-32b"
MIN_PROD_SECRET_LENGTH = 32


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables."""

    app_name: str = "GitHub Project Coach"
    app_env: str = "development"
    app_git_sha: str = "dev"
    database_url: str = (
        "postgresql+psycopg://coach_user:coach_password@localhost:5432/github_coach_db"
    )
    redis_url: str = "redis://localhost:6379/0"

    github_app_id: int | None = None
    github_private_key: str | None = None
    github_private_key_path: str | None = None
    github_client_id: str | None = None
    github_client_secret: str | None = None
    github_webhook_secret: str | None = None
    github_api_url: str = "https://api.github.com"
    github_oauth_url: str = "https://github.com/login/oauth"
    github_oauth_redirect_uri: str = "http://localhost:8000/api/v1/auth/github/callback"
    github_app_slug: str | None = None

    session_secret: str = INSECURE_DEV_SECRET
    session_cookie_name: str = "gpc_session"
    oauth_state_cookie_name: str = "gpc_oauth_state"
    session_ttl_seconds: int = 86_400
    cookie_secure: bool = False

    audit_hmac_secret: str = INSECURE_DEV_SECRET
    audit_checkpoint_path: str | None = None
    # Withdrawal login marker key ring (dedicated secret; no insecure default).
    withdrawal_marker_hmac_secret: str | None = None
    withdrawal_marker_key_id: str = "v1"
    withdrawal_marker_previous_secrets: str | None = None
    backfill_days: int = 90
    sync_cooldown_seconds: int = 300
    sync_stale_timeout_seconds: int = 1200
    demo_mode: bool = False
    github_reserve_requests: int = 100
    llm_timeout_seconds: float = 20.0
    llm_enabled: bool = False
    llm_provider: str = "openai"
    llm_api_key: str | None = None
    llm_model: str = ""
    llm_base_url: str | None = None
    llm_max_tokens: int = 800
    llm_reasoning_max_tokens: int | None = None
    llm_daily_budget: int = 200

    tenant_slug: str = "se2026-t07"
    tenant_name: str = "SE2026-T07 Entropy"
    frontend_url: str = "http://localhost:3000"
    cors_origins: str = "http://localhost:3000"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_ignore_empty=True,
    )

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() == "production"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""

    return Settings()


settings = get_settings()
