"""Impostazioni salvate nel DB (modificabili da web e Telegram, sopravvivono ai riavvii)."""
from backend.database import session_scope
from backend.models import AppSetting

ACTIVE_PROVIDER = "llm_provider"
ATHLETE_PROFILE = "athlete_profile"


def get_setting(key: str, default: str | None = None) -> str | None:
    with session_scope() as db:
        row = db.get(AppSetting, key)
        return row.value if row and row.value is not None else default


def set_setting(key: str, value: str | None) -> None:
    with session_scope() as db:
        row = db.get(AppSetting, key)
        if row:
            row.value = value
        else:
            db.add(AppSetting(key=key, value=value))
