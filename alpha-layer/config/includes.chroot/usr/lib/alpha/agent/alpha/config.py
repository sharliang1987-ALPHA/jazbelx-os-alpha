"""Validated ALPHA-native runtime configuration. Secrets are environment-only."""
from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ALPHA_",
        env_file=".env",
        extra="ignore",
    )

    api_token: str = ""
    provider: str = "native"
    local_base_url: str = ""
    local_model: str = "alpha-symbolic-0.1"
    cloud_enabled: bool = False
    cloud_base_url: str = ""
    cloud_api_key: str = ""
    cloud_model: str = ""
    database_path: str = "./data/alpha.sqlite3"
    task_database_path: str = "./data/tasks.sqlite3"
    approval_database_path: str = "./data/approvals.sqlite3"
    workspace_path: str = "./workspace"
    cors_origins: str = ""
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
        if self.provider != "native":
            raise RuntimeError("This ALPHA build only permits the native reasoning engine.")
        if self.cloud_enabled or self.cloud_api_key or self.cloud_base_url or self.cloud_model:
            raise RuntimeError("External model providers are disabled in this ALPHA build.")
        if not self.local_model:
            raise RuntimeError("ALPHA_LOCAL_MODEL cannot be empty.")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide validated settings instance."""
    return Settings()
