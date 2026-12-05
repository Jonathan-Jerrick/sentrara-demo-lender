"""Settings, from the environment (LENDER_*). Production refuses to start on
what would work but is unsafe, as Sentrara does."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal
from urllib.parse import unquote, urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LENDER_", extra="ignore", case_sensitive=False)

    env: Literal["development", "staging", "production"] = "development"
    database_url: str = "postgresql+asyncpg://lender_app@postgres:5432/lender"
    # Sentrara's gateway on the internal network, and the keys of Customer
    # Support Bot and of its small-allowance twin. They never reach the browser.
    sentrara_url: str = "http://gateway:8080"
    sentrara_key: str = ""
    sentrara_small_key: str = ""
    model: str = "openai/gpt-oss-20b"
    # 64 hex characters. Seals conversation text and signs the borrower cookie
    # (through two keys derived from it).
    data_key: str = ""
    public_url: str = "http://localhost:8090"
    # The built frontend's folder; empty serves the API alone.
    web_root: str = ""

    max_message_chars: int = Field(default=2_000, ge=10, le=20_000)
    messages_per_minute: int = Field(default=10, ge=1, le=10_000)
    messages_per_day: int = Field(default=60, ge=1, le=100_000)
    # Groq's free tier is about 1,000 requests a day; the demo must not run it out.
    calls_per_day: int = Field(default=600, ge=1, le=1_000_000)
    borrower_days: int = Field(default=7, ge=1, le=365)
    history_messages: int = Field(default=12, ge=0, le=100)
    gateway_timeout_s: float = Field(default=90, ge=1, le=600)

    @field_validator("database_url")
    @classmethod
    def _async_driver(cls, value: str) -> str:
        if value.startswith("postgresql://"):
            return value.replace("postgresql://", "postgresql+asyncpg://", 1)
        return value

    @field_validator("data_key")
    @classmethod
    def _hex(cls, value: str) -> str:
        if value and (len(value) != 64 or any(c not in "0123456789abcdefABCDEF" for c in value)):
            raise ValueError("LENDER_DATA_KEY must be 64 hex characters: openssl rand -hex 32")
        return value

    @model_validator(mode="after")
    def _production(self) -> Settings:
        if self.env != "production":
            return self
        password = unquote(urlsplit(self.database_url).password or "")
        if password.startswith("dev-") or len(password) < 20:
            raise ValueError("production refuses a default or short database password")
        if not self.data_key:
            raise ValueError("production requires LENDER_DATA_KEY")
        if not self.sentrara_key:
            raise ValueError("production requires LENDER_SENTRARA_KEY")
        return self

    @property
    def secure_cookies(self) -> bool:
        return self.env != "development"

    def cookie_name(self, base: str) -> str:
        """`__Host-` wherever cookies are Secure: Sentrara lives on a sibling
        hostname, and an unprefixed cookie could be set from there."""
        return f"__Host-{base}" if self.secure_cookies else base


@lru_cache
def get_settings() -> Settings:
    return Settings()
