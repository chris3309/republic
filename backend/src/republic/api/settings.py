"""Server settings, read from environment variables (or a .env file).

DATABASE_URL     SQLAlchemy URL. Default: a SQLite file in the working
                 directory. Docker Compose sets a PostgreSQL URL.
DEFAULT_POPULATION  citizens in the town created on first start (20)
DEFAULT_SPEED    ticks per real second for new simulations (2)
DEFAULT_MODEL_SHARE  share of that first town's founders whose decisions a
                 model makes (0; docs/DECISION_ENGINE.md §7)
DEFAULT_MINDS_WAIT  whether that town's ticks wait for those answers (false).
                 For slow models: the town runs at the model's pace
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
    default_model_share: float = Field(default=0.0, ge=0.0, le=1.0)
    default_minds_wait: bool = False
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    run_migrations: bool = True
