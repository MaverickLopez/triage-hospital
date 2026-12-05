"""Configuración central leída de variables de entorno (ver `.env.example`)."""

from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

LLMProvider = Literal["mock", "ollama", "anthropic"]
CalendarBackend = Literal["local", "google"]


class Settings(BaseSettings):
    """Valores por defecto seguros: modo mock y simulador local, sin credenciales."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    triage_llm_provider: LLMProvider = "mock"
    triage_llm_model: str = ""
    triage_llm_temperature: float = 0.0
    triage_ollama_base_url: str = "http://localhost:11434"
    anthropic_api_key: SecretStr | None = None
    # Solo para el juez de las evals (`--judge openai`); el sistema no la usa.
    openai_api_key: SecretStr | None = None
    mlflow_tracking_uri: str = "http://localhost:5000"
    triage_tracing: bool = False
    triage_mlflow_experiment: str = "triage"
    triage_calendar_backend: CalendarBackend = "local"
    triage_google_calendar_id: str = ""
    triage_google_credentials_file: str = ""
    triage_google_token_file: str = ""
    triage_queue_path: Path = Path("data/queue/sin_triage.jsonl")
    triage_runtime_dir: Path = Path("data/runtime")


def get_settings() -> Settings:
    """Devuelve la configuración actual (se relee en cada llamada, útil en tests)."""
    return Settings()
