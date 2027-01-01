"""Server settings, read from environment variables (or a .env file).

DATABASE_URL     SQLAlchemy URL. Default: a SQLite file in the working
                 directory. Docker Compose sets a PostgreSQL URL.
CREATE_FIRST_TOWN  create and run a town by itself when the database has
                 none (false). Off, the app's start page sets up the first
                 town; on, as for a server without the app
DEFAULT_POPULATION  citizens of a new town, as the start page suggests and
                 the first town gets (20)
DEFAULT_SPEED    ticks per real second for new simulations (2)
DEFAULT_MODEL_SHARE  share of a new town's founders whose decisions a model
                 makes, as suggested on the start page (0;
                 docs/DECISION_ENGINE.md §7)
DEFAULT_MINDS_WAIT  whether a new town's ticks wait for those answers
                 (false). For slow models: the town runs at the model's pace
EXPERIMENTS_DIR  where experiments started from the app keep their results, and
                 which finished ones it lists (runs/experiments, as on the
                 command line)
CORS_ORIGINS     comma-separated origins allowed to call the API
"""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./republic.db"
    create_first_town: bool = False
    default_population: int = 20
    default_speed: float = Field(default=2.0, gt=0, le=64)
    default_model_share: float = Field(default=0.0, ge=0.0, le=1.0)
    default_minds_wait: bool = False
    default_theft: bool = False
    default_advice: bool = False
    default_jail: bool = False
    default_executions: bool = False
    experiments_dir: str = "runs/experiments"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    run_migrations: bool = True
