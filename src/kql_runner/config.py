"""Application configuration via Pydantic BaseSettings.

All secrets are SecretStr — never cast to plain str outside the auth call site.
"""

from __future__ import annotations

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables or .env file.

    Required fields have no defaults — missing any raises ValidationError at startup.
    Optional tuning fields carry sensible defaults.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    # Sentinel / Log Analytics credentials (RO app registration)
    sentinel_ro_tenant_id: str
    sentinel_ro_client_id: str
    sentinel_ro_client_secret: SecretStr
    sentinel_workspace_id: str

    # Defender XDR Advanced Hunting credentials (RO app registration)
    defender_ro_tenant_id: str
    defender_ro_client_id: str
    defender_ro_client_secret: SecretStr

    # Tuning parameters (optional, with defaults)
    sentinel_server_timeout: int = 180
    defender_http_timeout: int = 180
    backoff_max_retries: int = 5
