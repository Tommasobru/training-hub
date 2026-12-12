"""Configurazione centralizzata, letta da variabili d'ambiente / file .env."""
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
FRONTEND_DIR = ROOT_DIR / "frontend"

# Carica .env anche in os.environ: così l'SDK Anthropic trova ANTHROPIC_API_KEY.
load_dotenv(ROOT_DIR / ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_DIR / ".env", extra="ignore")

    app_host: str = "127.0.0.1"
    app_port: int = 8000
    timezone: str = "Europe/Rome"
    database_url: str = f"sqlite:///{DATA_DIR / 'training.db'}"

    llm_provider: str = "anthropic"  # anthropic | openai | ollama | none
    llm_model: str = "claude-opus-5-5"
    llm_effort: str = "medium"
    openai_api_key: str = ""
    openai_model: str = "gpt-6.3-astra"
    openai_reasoning_effort: str = "medium"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1"
    coach_history_workouts: int = 30

    telegram_token: str = ""
    telegram_chat_id: str = ""
    morning_reminder_time: str = "07:00"
    weekly_report_day: int = 6
    weekly_report_time: str = "20:00"

    strava_client_id: str = ""
    strava_client_secret: str = ""
    strava_sync_interval_min: int = 30
    strava_backfill_days: int = 120


@lru_cache
def get_settings() -> Settings:
    return Settings()
