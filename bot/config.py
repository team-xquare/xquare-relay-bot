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
    proxmox_url: str
    proxmox_token_id: str
    proxmox_token_secret: str
    proxmox_node: str
    proxmox_storage: str
    proxmox_template: str
    proxmox_bridge: str
    proxmox_verify_ssl: bool
    proxmox_ct_ssh_public_key: str
    proxmox_ct_ssh_private_key: str
    proxmox_ct_ssh_key_b64: str
    proxmox_ct_root_password: str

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
            proxmox_url=os.environ.get("PROXMOX_URL", "https://10.220.147.72:8006").strip().rstrip("/"),
            proxmox_token_id=os.environ.get("PROXMOX_TOKEN_ID", "").strip(),
            proxmox_token_secret=os.environ.get("PROXMOX_TOKEN_SECRET", "").strip(),
            proxmox_node=os.environ.get("PROXMOX_NODE", "pve").strip(),
            proxmox_storage=os.environ.get("PROXMOX_STORAGE", "local-lvm").strip(),
            proxmox_template=os.environ.get(
                "PROXMOX_TEMPLATE",
                "local:vztmpl/ubuntu-24.04-standard_24.04-2_amd64.tar.zst",
            ).strip(),
            proxmox_bridge=os.environ.get("PROXMOX_BRIDGE", "vmbr0").strip(),
            proxmox_verify_ssl=os.environ.get("PROXMOX_VERIFY_SSL", "false").strip().lower()
            in ("1", "true", "yes", "on"),
            proxmox_ct_ssh_public_key=os.environ.get("PROXMOX_CT_SSH_PUBLIC_KEY", "").strip(),
            proxmox_ct_ssh_private_key=os.environ.get("PROXMOX_CT_SSH_PRIVATE_KEY", "").strip(),
            proxmox_ct_ssh_key_b64=os.environ.get("PROXMOX_CT_SSH_KEY_B64", "").strip(),
            proxmox_ct_root_password=os.environ.get("PROXMOX_CT_ROOT_PASSWORD", "").strip(),
        )
