"""Validated runtime configuration. Secrets are environment-only."""
from functools import lru_cache
from urllib.parse import urlparse
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ALPHA_",
        env_file=".env",
        extra="ignore",
    )

    api_token: str = ""
    provider: str = "local"
    local_base_url: str = "http://127.0.0.1:11434/v1"
    local_model: str = "qwen2.5:3b"
    cloud_enabled: bool = False
    cloud_base_url: str = ""
    cloud_api_key: str = ""
    cloud_model: str = ""
    database_path: str = "./data/alpha.sqlite3"
    task_database_path: str = "./data/tasks.sqlite3"
    approval_database_path: str = "./data/approvals.sqlite3"
    capability_database_path: str = "./data/capabilities.sqlite3"
    workspace_path: str = "./workspace"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    request_timeout_seconds: int = Field(default=90, ge=5, le=180)
    max_message_chars: int = Field(default=8000, ge=100, le=20000)
    history_limit: int = Field(default=12, ge=1, le=50)
    memory_enabled: bool = False
    memory_acl_database_path: str = "./data/memory-acl.sqlite3"

    @property
    def allowed_origins(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    def validate_runtime(self) -> None:
        if len(self.api_token) < 32:
            raise RuntimeError("ALPHA_API_TOKEN must contain at least 32 characters.")
        if self.provider not in {"local", "cloud"}:
            raise RuntimeError("ALPHA_PROVIDER must be 'local' or 'cloud'.")

        local_url = urlparse(self.local_base_url)
        if local_url.scheme != "http" or local_url.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise RuntimeError("Local model endpoint must use HTTP loopback only.")

        if self.provider == "cloud":
            if not self.cloud_enabled:
                raise RuntimeError("Cloud provider is disabled. Set ALPHA_CLOUD_ENABLED=true explicitly.")
            cloud_url = urlparse(self.cloud_base_url)
            if cloud_url.scheme != "https" or not cloud_url.hostname:
                raise RuntimeError("Cloud provider must use a valid HTTPS base URL.")
            if not all((self.cloud_api_key, self.cloud_model)):
                raise RuntimeError("Cloud provider requires an API key and model.")
        if self.provider == "local" and not self.local_model:
            raise RuntimeError("ALPHA_LOCAL_MODEL cannot be empty.")


@lru_cache
def get_settings() -> Settings:
    return Settings()
