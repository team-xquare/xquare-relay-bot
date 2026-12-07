from __future__ import annotations

import os
from dataclasses import dataclass


DEFAULT_ADMIN_ID = 1337070890323673182


def _optional_int(name: str) -> int | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    return int(raw)


@dataclass(frozen=True)
class Config:
    discord_token: str
    relay_url: str
    relay_api_key: str
    guild_id: int | None
    db_path: str
    default_admin_id: int
    log_level: str
    npm_url: str
    npm_email: str
    npm_password: str
    npm_verify_ssl: bool

    @classmethod
    def from_env(cls) -> "Config":
        token = os.environ.get("DISCORD_TOKEN", "").strip()
        if not token:
            raise RuntimeError("DISCORD_TOKEN is required")
        relay_api_key = os.environ.get("RELAY_API_KEY", "").strip()
        if not relay_api_key:
            raise RuntimeError("RELAY_API_KEY is required")
        return cls(
            discord_token=token,
            relay_url=os.environ.get("RELAY_URL", "https://xquare-relay-admin.dsmhs.kr").strip().rstrip("/"),
            relay_api_key=relay_api_key,
            guild_id=_optional_int("DISCORD_GUILD_ID"),
            db_path=os.environ.get("DB_PATH", "data/admins.db").strip(),
            default_admin_id=_optional_int("DEFAULT_ADMIN_ID") or DEFAULT_ADMIN_ID,
            log_level=os.environ.get("LOG_LEVEL", "INFO").strip().upper(),
            npm_url=os.environ.get("NPM_URL", "http://10.0.1.10:81").strip().rstrip("/"),
            npm_email=os.environ.get("NPM_EMAIL", "").strip(),
            npm_password=os.environ.get("NPM_PASSWORD", "").strip(),
            npm_verify_ssl=os.environ.get("NPM_VERIFY_SSL", "true").strip().lower()
            in ("1", "true", "yes", "on"),
        )
