"""Environment-backed configuration for EquiSync."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Dict

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_FX_RATES: Dict[str, float] = {
    "USD": 1.0,
    "EUR": 1.08,
    "GBP": 1.27,
    "INR": 0.012,
    "CAD": 0.74,
    "AUD": 0.66,
}

DEFAULT_TURNOVER_MULTIPLIERS: Dict[str, float] = {
    "L1": 0.50,
    "L2": 0.50,
    "JUNIOR": 0.50,
    "ENTRY": 0.50,
    "L3": 0.75,
    "MID": 0.75,
    "L4": 1.25,
    "SENIOR": 1.25,
    "L5": 1.50,
    "STAFF": 1.50,
    "PRINCIPAL": 1.50,
    "LEAD": 1.50,
    "M1": 1.75,
    "M2": 1.85,
    "MANAGER": 1.75,
    "D1": 2.00,
    "DIRECTOR": 2.00,
    "VP": 2.00,
    "EXEC": 2.00,
    "EXECUTIVE": 2.00,
}


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and optional .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "EquiSync"
    app_version: str = "0.1.0"
    environment: str = "development"
    log_level: str = "INFO"

    database_url: str = "sqlite:///./equisync.db"
    auto_seed_sample: bool = True
    sample_data_path: str = "data/sample_payroll.csv"

    reporting_currency: str = "USD"
    fx_rates: Dict[str, float] = Field(default_factory=lambda: dict(DEFAULT_FX_RATES))

    # Equity & outlier thresholds
    underpaid_warning_compa: float = Field(default=0.90, gt=0, lt=1.5)
    underpaid_critical_compa: float = Field(default=0.85, gt=0, lt=1.5)
    overpaid_warning_compa: float = Field(default=1.15, gt=1.0, lt=3.0)
    target_remediation_compa: float = Field(default=0.95, gt=0.5, lt=1.5)
    performance_inversion_rating: float = Field(default=4.0, ge=1.0, le=5.0)
    performance_inversion_compa: float = Field(default=0.92, gt=0.5, lt=1.5)
    min_band_size: int = Field(default=2, ge=1)

    # Turnover replacement cost multipliers by level keyword
    turnover_multipliers: Dict[str, float] = Field(
        default_factory=lambda: dict(DEFAULT_TURNOVER_MULTIPLIERS)
    )
    default_turnover_multiplier: float = Field(default=1.0, gt=0)

    # Outbound webhook defaults
    default_webhook_url: str = ""
    webhook_secret: str = ""
    webhook_timeout_seconds: int = Field(default=10, ge=1, le=120)

    cors_origins: str = "*"

    @field_validator("reporting_currency")
    @classmethod
    def _normalize_currency(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("fx_rates", mode="before")
    @classmethod
    def _parse_fx_rates(cls, value: object) -> Dict[str, float]:
        if isinstance(value, str):
            parsed = json.loads(value)
        elif isinstance(value, dict):
            parsed = value
        else:
            raise ValueError("FX_RATES must be a JSON object or dict.")
        return {str(k).strip().upper(): float(v) for k, v in parsed.items()}

    def get_turnover_multiplier(self, level: str) -> float:
        """Resolve replacement-cost multiplier for an employee level."""
        normalized = level.strip().upper()
        if normalized in self.turnover_multipliers:
            return self.turnover_multipliers[normalized]
        for key, mult in self.turnover_multipliers.items():
            if key in normalized:
                return mult
        return self.default_turnover_multiplier

    def parsed_cors_origins(self) -> list[str]:
        if self.cors_origins.strip() == "*":
            return ["*"]
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings instance."""
    return Settings()
