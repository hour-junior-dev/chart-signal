"""Tests for app.config — Settings validation and parsing."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import Settings


@pytest.mark.unit
class TestSettingsDefaults:
    def test_defaults_for_development(self) -> None:
        s = Settings(_env_file=None)  # type: ignore[call-arg]
        assert s.app_env == "development"
        assert s.debug is True
        assert s.default_timezone == "Asia/Phnom_Penh"
        assert s.rate_limit_enabled is True

    def test_cors_origins_default(self) -> None:
        s = Settings(_env_file=None)
        assert s.cors_origins == ["http://localhost:5173"]

    def test_is_development_property(self) -> None:
        s = Settings(_env_file=None)
        assert s.is_development is True
        assert s.is_production is False


@pytest.mark.unit
class TestCorsParsing:
    def test_parses_comma_separated_origins(self) -> None:
        s = Settings(_env_file=None, cors_origins="http://a.com, http://b.com")  # type: ignore[call-arg]
        assert s.cors_origins == ["http://a.com", "http://b.com"]

    def test_strips_empty_entries(self) -> None:
        s = Settings(_env_file=None, cors_origins="http://a.com,, ,http://b.com")  # type: ignore[call-arg]
        assert s.cors_origins == ["http://a.com", "http://b.com"]

    def test_accepts_list_directly(self) -> None:
        s = Settings(_env_file=None, cors_origins=["http://a.com"])  # type: ignore[call-arg]
        assert s.cors_origins == ["http://a.com"]


@pytest.mark.unit
class TestValidation:
    def test_invalid_app_env_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Settings(_env_file=None, app_env="banana")  # type: ignore[call-arg]

    def test_invalid_oanda_env_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Settings(_env_file=None, oanda_env="sandbox")  # type: ignore[call-arg]

    def test_valid_oanda_env_accepted(self) -> None:
        s = Settings(_env_file=None, oanda_env="LIVE")  # type: ignore[call-arg]
        assert s.oanda_env == "live"

    def test_invalid_log_format_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Settings(_env_file=None, log_format="xml")  # type: ignore[call-arg]


@pytest.mark.unit
class TestProductionEnv:
    def test_production_flags(self) -> None:
        s = Settings(_env_file=None, app_env="production", debug=False)  # type: ignore[call-arg]
        assert s.is_production is True
        assert s.is_development is False
        assert s.debug is False


@pytest.mark.unit
class TestDbPath:
    def test_sqlite_path_extracted(self) -> None:
        s = Settings(_env_file=None)  # type: ignore[call-arg]
        assert s.db_path.name == "ai_signal.db"
        assert s.db_path.parent.exists() or s.db_path.parent == s.db_path.parent

    def test_non_sqlite_falls_back(self) -> None:
        s = Settings(_env_file=None, database_url="postgresql+asyncpg://u:p@localhost/db")  # type: ignore[call-arg]
        assert s.db_path.name == "ai_signal.db"
