"""Application configuration.

Every runtime value comes from environment variables (optionally loaded from a
local ``.env`` file). The defaults are safe for local development only; the app
refuses to start in production with an insecure secret key.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.github_private_key import is_valid_github_private_key

INSECURE_SECRET = "dev-only-insecure-secret-change-in-production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Application -------------------------------------------------------
    app_name: str = "AgentOps Intelligence"
    app_version: str = "0.1.0"
    app_env: Literal["development", "test", "production"] = "development"
    debug: bool = True
    api_v1_prefix: str = "/api/v1"

    # --- Security ----------------------------------------------------------
    secret_key: str = INSECURE_SECRET
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 120
    password_min_length: int = 8
    auth_rate_limit_per_minute: int = 20
    login_max_failed_attempts: int = 5
    login_lockout_minutes: int = 15

    # Which X-Forwarded-For hop identifies the caller when the app runs behind a
    # proxy. ``last`` (the default) takes the hop the closest proxy appended,
    # so a client-supplied prefix cannot spoof it; ``first`` exists only for a
    # proxy that overwrites the header with the client address in front. The
    # bundled nginx overwrites, which yields a single hop either way.
    client_ip_hop: Literal["first", "last"] = "last"

    # Shared rate-limit state. ``memory`` keeps counters in this process only
    # (safe fallback for single-process deployments); ``redis`` shares counters
    # across every worker via REDIS_URL.
    rate_limit_backend: Literal["memory", "redis"] = "memory"
    redis_url: str | None = None

    # Multi-organization operation. Provisioning new organizations through the
    # API is disabled unless the operator explicitly enables it.
    organization_provisioning_enabled: bool = False
    invite_ttl_minutes: int = 60 * 24 * 7
    # Unattended self-service registration. An account created without an
    # invitation joins the default organization as an engineer, so the endpoint
    # is refused in production unless an operator opts in explicitly: anyone
    # who reaches the API would otherwise read incident data and decide on
    # remediation. Invitations are unaffected by this flag.
    allow_public_registration: bool = False

    # One-time first-administrator bootstrap for managed platforms that offer
    # no shell. Both values must be present for it to act, it only ever creates
    # an account when the database holds no users at all, and it never logs the
    # password. Remove both variables once the account exists.
    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: str | None = None

    # --- Database ----------------------------------------------------------
    database_url: str = "sqlite:///./agentops.db"
    sql_echo: bool = False

    # --- CORS --------------------------------------------------------------
    frontend_origin: str = "http://localhost:5173"
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    # --- Uploads -----------------------------------------------------------
    max_upload_mb: int = 10
    upload_dir: str = "storage/uploads"
    allowed_log_extensions: list[str] = [".txt", ".log", ".json", ".csv"]
    allowed_doc_extensions: list[str] = [".pdf", ".txt", ".md", ".docx"]

    # --- LLM ---------------------------------------------------------------
    llm_provider: Literal["mock", "gemini", "ollama", "openai"] = "mock"
    # Generic key/model for the Gemini provider. OpenAI has its own key below so
    # the two can coexist without either one overwriting the other. The default
    # model is free-tier eligible (verified against ai.google.dev pricing);
    # free-tier prompts/outputs may be used to improve Google's products, so
    # only synthetic demo data belongs here.
    llm_api_key: str | None = None
    llm_model: str = "gemini-3.8-flash"
    llm_timeout_seconds: int = 60
    llm_max_retries: int = 2
    # Upper bound for any completion, for every provider. Callers may ask for
    # less; they can never exceed this value.
    llm_max_output_tokens: int = 1200

    # Official OpenAI SDK (Responses API). Read only when LLM_PROVIDER=openai.
    # The key is never returned by any API endpoint or written to logs.
    openai_api_key: str | None = None
    openai_model: str = "gpt-4.1-mini"
    openai_timeout_seconds: int = 60
    # Optional. Set only when routing through an OpenAI-compatible gateway.
    openai_base_url: str | None = None

    # --- Code Intelligence ------------------------------------------------
    # GitHub App credentials. Nothing is considered connected until a real
    # installation callback has been verified; see docs/GITHUB_APP_SETUP.md.
    github_app_id: str | None = None
    github_app_slug: str | None = None
    github_app_client_id: str | None = None
    github_app_client_secret: str | None = None
    # RSA PEM private key. Literal newlines, escaped \\n, quoted values and
    # whitespace-collapsed single-line values are normalized before parsing.
    github_app_private_key: str | None = None
    github_webhook_secret: str | None = None
    github_api_base: str = "https://api.github.com"
    github_oauth_base: str = "https://github.com"

    # Scans are queued; the worker decides whether an isolated runner exists.
    code_scan_lease_seconds: int = 900
    code_scan_max_attempts: int = 2
    code_worker_poll_seconds: float = 2.0
    # Demo fixture ingestion replays recorded scanner output for clearly
    # labelled synthetic repositories. It never executes repository code.
    code_demo_scans_enabled: bool = True

    # Scan artifact storage is opt-in. When CODE_ARTIFACT_DIR is set, files are
    # written under {dir}/{org}/{job}/ with org-scoped API access only and are
    # purged after code_artifact_retention_days.
    code_artifact_dir: str = ""
    code_artifact_retention_days: int = 30
    code_artifact_max_bytes: int = 2_000_000

    # Isolated execution. Off until an operator provisions a real sandbox.
    sandbox_execution_enabled: bool = False
    sandbox_runner_url: str | None = None
    sandbox_runner_token: str | None = None
    sandbox_image: str = "agentops-scanner:local"
    sandbox_timeout_seconds: int = 900
    sandbox_memory_mb: int = 2048
    sandbox_cpu_limit: float = 2.0
    sandbox_network_disabled: bool = True

    # --- Simulation --------------------------------------------------------
    # Actions are always executed against a simulated environment in this build.
    simulation_mode: bool = True

    # --- Service health checks (SSRF protection) ---------------------------
    # Only these hosts can be contacted for real checks. Everything else must
    # be a simulated service. Private ranges are always blocked unless listed.
    health_check_allowlist: list[str] = ["localhost", "127.0.0.1"]
    health_check_timeout_seconds: int = 5
    health_check_max_response_bytes: int = 8192

    # --- Website discovery and health audits --------------------------------
    # Bounded probes run only against the website URL registered on a
    # repository with explicit authorization. Every request (including each
    # redirect hop) is re-validated with SSRF rules; private/loopback ranges
    # stay blocked unless the host is explicitly listed here (testing only).
    website_scan_timeout_seconds: float = 8.0
    website_scan_max_requests: int = 20
    website_scan_max_links: int = 12
    website_scan_max_assets: int = 12
    website_scan_max_response_bytes: int = 262144
    website_scan_max_redirects: int = 5
    website_scan_user_agent: str = "AgentOps-WebsiteAudit/1.0"
    website_scan_allowed_hosts: list[str] = []

    @field_validator("database_url")
    @classmethod
    def _normalize_postgres_driver(cls, value: str) -> str:
        """Route a bare PostgreSQL URL at the psycopg 3 driver.

        Managed platforms (Render included) hand out ``postgresql://...``, which
        SQLAlchemy maps to psycopg2 -- a driver this image does not install, so
        the engine would fail at the first connection. Only the scheme is
        rewritten; credentials, host, database and query options pass through
        untouched. An explicit ``+driver`` is never overridden.
        """
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value[len(prefix) :]
        return value

    @field_validator(
        "cors_origins", "health_check_allowlist", "website_scan_allowed_hosts", mode="before"
    )
    @classmethod
    def _split_csv(cls, value: object) -> object:
        """Split a comma separated string when the settings are built in code.

        Environment values never reach this hook: pydantic-settings JSON-decodes
        list fields before validation runs, so ``CORS_ORIGINS`` must be a JSON
        array in ``.env`` and Docker Compose.
        """
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def openai_configured(self) -> bool:
        """True only when an actual key is present (never the key itself)."""
        return bool(self.openai_api_key and self.openai_api_key.strip())

    @property
    def gemini_configured(self) -> bool:
        """True only when an actual Gemini key is present (not whitespace)."""
        return bool(self.llm_api_key and self.llm_api_key.strip())

    @property
    def github_private_key_valid(self) -> bool:
        """True only when the configured value is a parseable RSA private key."""
        return is_valid_github_private_key(self.github_app_private_key)

    @property
    def github_configured(self) -> bool:
        """True only when App authentication has usable credentials."""
        return bool(
            self.github_app_id
            and self.github_private_key_valid
            and self.github_webhook_secret
        )

    @property
    def github_missing_settings(self) -> list[str]:
        required = {
            "GITHUB_APP_ID": self.github_app_id,
            "GITHUB_APP_PRIVATE_KEY": (
                self.github_app_private_key if self.github_private_key_valid else None
            ),
            "GITHUB_WEBHOOK_SECRET": self.github_webhook_secret,
            "GITHUB_APP_SLUG": self.github_app_slug,
        }
        return [name for name, value in required.items() if not value]

    @property
    def sandbox_available(self) -> bool:
        """True only when execution is enabled and the runner can be called.

        The runner rejects every request without its bearer token, so a URL
        alone is not an available sandbox.
        """
        return bool(
            self.sandbox_execution_enabled
            and self.sandbox_runner_url
            and self.sandbox_runner_token
        )

    @property
    def artifact_store_available(self) -> bool:
        return bool(self.code_artifact_dir)

    def validate_runtime(self) -> None:
        """Fail fast on unsafe production configuration."""
        if self.is_production:
            if self.secret_key == INSECURE_SECRET or len(self.secret_key) < 32:
                raise RuntimeError(
                    "SECRET_KEY must be set to a strong value (>=32 chars) in production."
                )
            if self.debug:
                raise RuntimeError("DEBUG must be false in production.")
            if self.database_url.startswith("sqlite"):
                raise RuntimeError("SQLite is not supported in production; use PostgreSQL.")
            # Selecting a live provider without credentials would only fail at the
            # first investigation. Refuse to boot instead of degrading silently.
            if self.llm_provider == "openai" and not self.openai_configured:
                raise RuntimeError(
                    "LLM_PROVIDER=openai requires OPENAI_API_KEY in production. "
                    "Set the key or use LLM_PROVIDER=mock."
                )
            if self.llm_provider == "gemini" and not self.gemini_configured:
                raise RuntimeError(
                    "LLM_PROVIDER=gemini requires LLM_API_KEY in production. "
                    "Set the key or use LLM_PROVIDER=mock."
                )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
