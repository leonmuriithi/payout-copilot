import os
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from typing import Optional

INSECURE_DEFAULT_SECRET = "dev-only-secret-change-me"


@dataclass(frozen=True)
class Settings:
    env: str
    database_url: str
    jwt_secret: str
    jwt_ttl_minutes: int
    anthropic_api_key: Optional[str]
    anthropic_model: str
    price_input_per_mtok: Decimal
    price_output_per_mtok: Decimal
    copilot_daily_token_budget: int


@lru_cache
def get_settings():
    env = os.getenv("APP_ENV", "development")
    secret = os.getenv("JWT_SECRET", INSECURE_DEFAULT_SECRET)
    if env == "production" and secret == INSECURE_DEFAULT_SECRET:
        raise RuntimeError("JWT_SECRET must be set in production")
    return Settings(
        env=env,
        database_url=os.getenv("DATABASE_URL", "sqlite:///./dev.db"),
        jwt_secret=secret,
        jwt_ttl_minutes=int(os.getenv("JWT_TTL_MINUTES", "60")),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY") or None,
        anthropic_model=os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5"),
        # Illustrative defaults. Set these from the provider's current price list.
        price_input_per_mtok=Decimal(os.getenv("PRICE_INPUT_PER_MTOK", "3")),
        price_output_per_mtok=Decimal(os.getenv("PRICE_OUTPUT_PER_MTOK", "15")),
        copilot_daily_token_budget=int(os.getenv("COPILOT_DAILY_TOKEN_BUDGET", "200000")),
    )
