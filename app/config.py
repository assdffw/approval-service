"""
Application configuration.

All settings are read from environment variables so the service can be
configured the same way in docker-compose, CI, and local runs without
touching code.
"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Default to a local SQLite file so `docker compose up` / `uvicorn app.main:app`
    # works out of the box without any external dependency.
    database_url: str = "sqlite:///./approval_service.db"

    # Name of the service, used in audit/event payloads.
    service_name: str = "approval-service"

    # If true, outbox events are flushed (logged) synchronously right after
    # commit. In a real deployment this would be replaced by a relay/worker
    # that reads the outbox table and publishes to a broker (Kafka/SQS/etc).
    publish_events_inline: bool = True

    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
