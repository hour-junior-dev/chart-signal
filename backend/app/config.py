from __future__ import annotations

import os
import re
import tempfile
import threading
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = BASE_DIR / ".env"
_ENV_WRITE_LOCK = threading.Lock()
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_PATH,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "AI Signal Desk"
    app_env: str = Field(default="development", validation_alias="APP_ENV")
    debug: bool = Field(default=True, validation_alias="DEBUG")
    api_host: str = Field(default="0.0.0.0", validation_alias="API_HOST")
    api_port: int = Field(default=8088, validation_alias="API_PORT")
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"], validation_alias="CORS_ORIGINS")

    # API Security
    api_key: str = Field(default="", validation_alias="API_KEY")  # Required in production
    api_keys: str = Field(default="", validation_alias="API_KEYS")  # Comma-separated API keys
    api_key_header: str = Field(default="X-API-Key", validation_alias="API_KEY_HEADER")
    jwt_secret_key: str = Field(default="", validation_alias="JWT_SECRET_KEY")
    jwt_algorithm: str = Field(default="HS256", validation_alias="JWT_ALGORITHM")
    jwt_expire_minutes: int = Field(default=60 * 24 * 7, validation_alias="JWT_EXPIRE_MINUTES")  # 7 days

    # Rate Limiting
    rate_limit_enabled: bool = Field(default=True, validation_alias="RATE_LIMIT_ENABLED")
    rate_limit_requests: int = Field(default=100, validation_alias="RATE_LIMIT_REQUESTS")
    rate_limit_window_seconds: int = Field(default=60, validation_alias="RATE_LIMIT_WINDOW_SECONDS")

    # Database
    database_url: str = Field(default="sqlite+aiosqlite:///data/ai_signal.db", validation_alias="DATABASE_URL")
    database_echo: bool = Field(default=False, validation_alias="DATABASE_ECHO")
    database_pool_size: int = Field(default=10, validation_alias="DATABASE_POOL_SIZE")
    database_max_overflow: int = Field(default=20, validation_alias="DATABASE_MAX_OVERFLOW")

    # Redis
    redis_url: str = Field(default="redis://localhost:6379/0", validation_alias="REDIS_URL")
    redis_max_connections: int = Field(default=50, validation_alias="REDIS_MAX_CONNECTIONS")

    # Celery
    celery_broker_url: str = Field(default="redis://localhost:6379/1", validation_alias="CELERY_BROKER_URL")
    celery_result_backend: str = Field(default="redis://localhost:6379/2", validation_alias="CELERY_RESULT_BACKEND")
    celery_task_serializer: str = Field(default="json", validation_alias="CELERY_TASK_SERIALIZER")
    celery_result_serializer: str = Field(default="json", validation_alias="CELERY_RESULT_SERIALIZER")
    celery_timezone: str = Field(default="Asia/Phnom_Penh", validation_alias="CELERY_TIMEZONE")
    celery_enable_utc: bool = Field(default=True, validation_alias="CELERY_ENABLE_UTC")

    # External APIs - Gemini
    gemini_api_key: str = Field(default="", validation_alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-2.5-flash", validation_alias="GEMINI_MODEL")

    # External APIs - Telegram
    telegram_bot_token: str = Field(default="", validation_alias="TELEGRAM_BOT_TOKEN")
    telegram_chat_id: str = Field(default="", validation_alias="TELEGRAM_CHAT_ID")

    # External APIs - OANDA
    oanda_enabled: bool = Field(default=False, validation_alias="OANDA_ENABLED")
    oanda_api_key: str = Field(default="", validation_alias="OANDA_API_KEY")
    oanda_account_id: str = Field(default="", validation_alias="OANDA_ACCOUNT_ID")
    oanda_env: str = Field(default="practice", validation_alias="OANDA_ENV")

    # External APIs - Binance
    binance_enabled: bool = Field(default=False, validation_alias="BINANCE_ENABLED")
    binance_api_key: str = Field(default="", validation_alias="BINANCE_API_KEY")
    binance_api_secret: str = Field(default="", validation_alias="BINANCE_API_SECRET")

    # Webhook Security
    webhook_secret: str = Field(default="", validation_alias="WEBHOOK_SECRET")

    # MT5 Bridge
    mt5_enabled: bool = Field(default=False, validation_alias="MT5_ENABLED")
    mt5_sim_mode: bool = Field(default=True, validation_alias="MT5_SIM_MODE")
    mt5_webhook_secret: str = Field(default="", validation_alias="MT5_WEBHOOK_SECRET")

    # Swissquote
    swissquote_enabled: bool = Field(default=False, validation_alias="SWISSQUOTE_ENABLED")
    swissquote_token: str = Field(default="", validation_alias="SWISSQUOTE_TOKEN")

    # Scanner
    scan_symbols: str = Field(
        default="EURUSD,GBPUSD,XAUUSD,BTCUSD,USDJPY",
        validation_alias="SCAN_SYMBOLS",
    )  # Comma-separated symbols
    scan_timeframes: str = Field(default="M15,H1", validation_alias="SCAN_TIMEFRAMES")  # Comma-separated
    scan_interval_seconds: int = Field(default=300, validation_alias="SCAN_INTERVAL_SECONDS")

    # Grading
    include_sim_in_grading: bool = Field(default=True, validation_alias="INCLUDE_SIM_IN_GRADING")

    # Background Workers
    auto_scan_interval_sec: int = Field(default=300, validation_alias="AUTO_SCAN_INTERVAL_SEC")  # 5 minutes
    auto_grader_interval_sec: int = Field(default=30, validation_alias="AUTO_GRADER_INTERVAL_SEC")

    # Timezone
    default_timezone: str = Field(default="Asia/Phnom_Penh", validation_alias="DEFAULT_TIMEZONE")

    # Logging
    log_level: str = Field(default="INFO", validation_alias="LOG_LEVEL")
    log_format: str = Field(default="json", validation_alias="LOG_FORMAT")  # json or console

    # Sentry — optional error tracking; empty string disables it
    sentry_dsn: str = Field(default="", validation_alias="SENTRY_DSN")
    sentry_traces_sample_rate: float = Field(default=0.1, validation_alias="SENTRY_TRACES_SAMPLE_RATE")

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, v: str | list[str]) -> list[str]:
        if isinstance(v, str):
            return [origin.strip() for origin in v.split(",") if origin.strip()]
        return v

    @field_validator("api_keys", mode="before")
    @classmethod
    def parse_api_keys(cls, v: str | list[str]) -> str:
        # Normalise to a comma-separated string; use api_keys_list for iteration
        if isinstance(v, list):
            return ",".join(v)
        return v

    @field_validator("scan_symbols", mode="before")
    @classmethod
    def parse_scan_symbols(cls, v: str | list[str]) -> str:
        if isinstance(v, list):
            return ",".join(v)
        return v

    @field_validator("scan_timeframes", mode="before")
    @classmethod
    def parse_scan_timeframes(cls, v: str | list[str]) -> str:
        if isinstance(v, list):
            return ",".join(v)
        return v

    @field_validator("oanda_env")
    @classmethod
    def validate_oanda_env(cls, v: str) -> str:
        v = v.lower().strip()
        if v not in ("practice", "live"):
            raise ValueError("OANDA_ENV must be 'practice' or 'live'")
        return v

    @field_validator("app_env")
    @classmethod
    def validate_app_env(cls, v: str) -> str:
        v = v.lower().strip()
        if v not in ("development", "staging", "production"):
            raise ValueError("APP_ENV must be 'development', 'staging', or 'production'")
        return v

    @field_validator("log_format")
    @classmethod
    def validate_log_format(cls, v: str) -> str:
        v = v.lower().strip()
        if v not in ("json", "console"):
            raise ValueError("LOG_FORMAT must be 'json' or 'console'")
        return v

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def is_development(self) -> bool:
        return self.app_env == "development"

    @property
    def api_keys_list(self) -> list[str]:
        """Comma-separated API keys as a list; falls back to api_key if set."""
        raw = self.api_keys or self.api_key
        return [key.strip() for key in raw.split(",") if key.strip()]

    @property
    def scan_symbols_list(self) -> list[str]:
        """Comma-separated scan symbols as a list."""
        return [s.strip() for s in self.scan_symbols.split(",") if s.strip()]

    @property
    def scan_timeframes_list(self) -> list[str]:
        """Comma-separated scan timeframes as a list."""
        return [tf.strip() for tf in self.scan_timeframes.split(",") if tf.strip()]

    @property
    def db_path(self) -> Path:
        """Extract path from sqlite URL for backward compatibility."""
        if self.database_url.startswith("sqlite"):
            # sqlite+aiosqlite:///data/ai_signal.db -> data/ai_signal.db
            path_str = self.database_url.split("///", 1)[-1]
            p = Path(path_str)
            if not p.is_absolute():
                p = BASE_DIR / p
            p.parent.mkdir(parents=True, exist_ok=True)
            return p
        return BASE_DIR / "data" / "ai_signal.db"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()


def update_env_values(updates: dict[str, str]) -> None:
    """Atomically update keys inside backend/.env and reload environment."""
    for key in updates:
        if not _ENV_KEY_RE.fullmatch(key):
            raise ValueError(f"Invalid environment variable name: {key!r}")

    with _ENV_WRITE_LOCK:
        existing_lines: list[str] = []
        if ENV_PATH.exists():
            existing_lines = ENV_PATH.read_text(encoding="utf-8").splitlines()

        remaining = dict(updates)
        new_lines: list[str] = []

        for line in existing_lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in line:
                new_lines.append(line)
                continue
            key = line.split("=", 1)[0].strip()
            if key in remaining:
                val = remaining.pop(key).replace("\n", "").replace("\r", "")
                new_lines.append(f"{key}={val}")
                os.environ[key] = val
            else:
                new_lines.append(line)

        for key, val in remaining.items():
            clean_val = val.replace("\n", "").replace("\r", "")
            new_lines.append(f"{key}={clean_val}")
            os.environ[key] = clean_val

        content = "\n".join(new_lines) + "\n"
        ENV_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=ENV_PATH.parent,
                prefix=".env.",
                suffix=".tmp",
                delete=False,
            ) as tmp:
                tmp.write(content)
                tmp.flush()
                os.fsync(tmp.fileno())
                tmp_path = tmp.name
            Path(tmp_path).replace(ENV_PATH)
        except Exception:
            if tmp_path and Path(tmp_path).exists():
                try:
                    Path(tmp_path).unlink()
                except OSError:
                    pass
            raise

        # Clear cache to reload settings
        get_settings.cache_clear()
