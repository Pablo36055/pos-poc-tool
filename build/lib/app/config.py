"""Konfiguration aus Umgebungsvariablen (.env)."""
from datetime import date
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./data/dev.db"

    tenant_id: str = ""
    client_id: str = ""
    client_cert_path: str = ""
    client_cert_thumbprint: str = ""

    mailbox: str = "SAFDocs@360jetfuel.com"
    mail_folder: str = "inbox"
    backfill_since: date = date(2025, 6, 1)

    sharepoint_site_id: str = ""
    sharepoint_root_folder: str = "SAF Nachweise PoS-PoC"

    storage_dir: str = "./data/originals"
    poll_seconds: int = 900


@lru_cache
def get_settings() -> Settings:
    return Settings()
