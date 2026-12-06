"""Configuration loader for OmegaBI ML Assistant and standalone omega-bi-mcp."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    def load_dotenv(*_args: object, **_kwargs: object) -> bool:
        return False


def _load_env_files() -> None:
    """Load .env from current working directory, package root, or monorepo root."""
    pkg_root = Path(__file__).resolve().parents[1]
    repo_root = pkg_root.parent
    for candidate in (Path.cwd() / ".env", pkg_root / ".env", repo_root / ".env"):
        if candidate.is_file():
            load_dotenv(candidate, override=False)


_load_env_files()


@dataclass(frozen=True)
class Settings:
    """Application settings loaded from environment variables."""

    omega_base_url: str
    omega_public_url: str
    omega_host_header: str
    omega_username: str
    omega_password: str
    omega_realm: str
    omega_external_ds_guid: str
    omega_etl_storage_guid: str
    omega_etl_schema_guid: str
    omega_etl_task_guid: str
    results_pg_dsn: str
    default_source_pg_dsn: str
    ollama_base_url: str
    ollama_model: str
    app_port: int
    mcp_port: int
    lmos_agent_port: int


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance from .env / environment."""
    return Settings(
        omega_base_url=os.getenv("OMEGA_BASE_URL", "https://127.0.0.1:18443").rstrip("/"),
        omega_public_url=os.getenv("OMEGA_PUBLIC_URL", "https://omega").rstrip("/"),
        omega_host_header=os.getenv("OMEGA_HOST_HEADER", "").strip(),
        omega_username=os.getenv("OMEGA_USERNAME", "").strip(),
        omega_password=os.getenv("OMEGA_PASSWORD", ""),
        omega_realm=os.getenv("OMEGA_REALM", "").strip(),
        omega_external_ds_guid=os.getenv("OMEGA_EXTERNAL_DS_GUID", "").strip(),
        omega_etl_storage_guid=os.getenv("OMEGA_ETL_STORAGE_GUID", "").strip(),
        omega_etl_schema_guid=os.getenv("OMEGA_ETL_SCHEMA_GUID", "").strip(),
        omega_etl_task_guid=os.getenv("OMEGA_ETL_TASK_GUID", "").strip(),
        results_pg_dsn=os.getenv("RESULTS_PG_DSN", "").strip(),
        default_source_pg_dsn=os.getenv("DEFAULT_SOURCE_PG_DSN", "").strip(),
        ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/"),
        ollama_model=os.getenv("OLLAMA_MODEL", "qwen2.5-coder:7b"),
        app_port=int(os.getenv("APP_PORT", "8890")),
        mcp_port=int(os.getenv("MCP_PORT", "8891")),
        lmos_agent_port=int(os.getenv("LMOS_AGENT_PORT", "8892")),
    )
