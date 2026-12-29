"""Server settings, read from environment variables (or a .env file).

DATABASE_URL     SQLAlchemy URL. Default: a SQLite file in the working
                 directory. Docker Compose sets a PostgreSQL URL.
DEFAULT_POPULATION  citizens in the town created on first start (20)
DEFAULT_SPEED    ticks per real second for new simulations (2)
CORS_ORIGINS     comma-separated origins allowed to call the API
"""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./republic.db"
    default_population: int = 20
    default_speed: float = Field(default=2.0, gt=0, le=64)
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    run_migrations: bool = True
