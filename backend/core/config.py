import os
import sys
from pathlib import Path
from typing import List

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from data_sources.ib._config import IBSourceConfig


def _default_env_repo() -> Path:
    if sys.platform == "win32":
        return Path("C:/codebase/env-repo")
    return Path.home() / "codebase" / "env-repo"


ENV_REPO = Path(os.getenv("ENV_REPO", _default_env_repo()))
ENV_FILE = ENV_REPO / "30_ReviewApp.env"


class Settings(IBSourceConfig, BaseSettings):
    # --- Database ---
    DATABASE_URL: str

    # --- Interactive Brokers ---
    IB_CLIENT_ID: int

    # --- API ---
    API_PREFIX: str
    ALLOWED_ORIGINS: str

    # --- Anthropic (Weekly Review) ---
    ANTHROPIC_API_KEY: str
    ANTHROPIC_MODEL: str
    TIMEZONE: str

    # --- IB Flex Web Service ---
    IB_FLEX_TOKEN: str
    IB_FLEX_QUERY_ID: str



    @field_validator("ALLOWED_ORIGINS")
    @classmethod
    def parse_allowed_origins(cls, v: str) -> List[str]:
        return v.split(",") if v else []

    model_config = SettingsConfigDict(
        env_file=ENV_FILE if ENV_FILE.is_file() else None,
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()