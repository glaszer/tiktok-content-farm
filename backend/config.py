from decimal import Decimal
from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    database_url: str = "postgresql://spud:spud_local_pass@localhost:5432/tiktok_farm"

    allow_paid_requests: bool = False
    monthly_budget_usd: Decimal = Field(default=Decimal("0.0000"), ge=0)
    daily_budget_usd: Decimal = Field(default=Decimal("0.0000"), ge=0)
    girls_budget_usd: Decimal = Field(default=Decimal("0.0000"), ge=0)
    animals_budget_usd: Decimal = Field(default=Decimal("0.0000"), ge=0)
    max_cost_per_video_usd: Decimal = Field(default=Decimal("0.0000"), ge=0)
    max_generation_retries: int = Field(default=3, ge=0, le=10)
    max_concurrent_jobs: int = Field(default=2, ge=1, le=50)

    token_encryption_key: str = "dev-only-replace-with-32-byte-fernet-key="

    triklz27_base_url: str = "https://triklz27.ru/v1"
    triklz27_api_key: str = ""

    cf_account_id: str = ""
    cf_api_token: str = ""
    nvidia_api_key: str = ""
    ai_horde_api_key: str = "0000000000"

    kokoro_base_url: str = "http://kokoro-tts:8880"

    r2_endpoint_url: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket_name: str = "tiktok-farm-assets"


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    return AppSettings()