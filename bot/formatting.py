from __future__ import annotations

import json
from typing import Any


def truncate(text: str, limit: int = 1800) -> str:
    text = str(text)
    if len(text) <= limit:
        return text
    cut = limit - 20
    suffix = f"\n... truncated ({len(text) - cut} chars)"
    keep = max(0, limit - len(suffix))
    return f"{text[:keep]}{suffix}"


def code_block(text: str) -> str:
    safe = str(text).replace("```", "'''")
    return f"```\n{truncate(safe)}\n```"


def pretty(data: Any) -> str:
    return code_block(json.dumps(data, ensure_ascii=False, indent=2))


def _cell(value: Any, width: int = 32) -> str:
    text = str(value if value is not None else "-").replace("\n", " ").replace("`", "'")
    if len(text) > width:
        text = f"{text[:width - 3]}..."
    return text


def _flag(value: Any) -> str:
    return "ON" if value else "OFF"


def format_vms(items: list[dict[str, Any]]) -> str:
    if not items:
        return "등록된 VM이 없습니다."
    lines = ["UID           NAME / IP:PORT / USER / ENABLED / DESCRIPTION"]
    for item in items:
        uid = _cell(item.get("vm_uid"), 14)
        name = _cell(item.get("name"), 20)
        target = _cell(f"{item.get('ip')}:{item.get('ssh_port', 22)}", 24)
        username = _cell(item.get("username"), 16)
        enabled = _flag(item.get("enabled"))
        description = _cell(item.get("description", ""), 36)
        lines.append(f"{uid:<14} {name:<21} {target:<25} {username:<17} {enabled:<7} {description}")
    return "\n".join(lines)


def format_gateways(items: list[dict[str, Any]], show_token: bool = False) -> str:
    if not items:
        return "등록된 게이트웨이가 없습니다."
    lines = ["NAME / ONLINE / SESSIONS / ENABLED / TOKEN / DESCRIPTION"]
    for item in items:
        token = item.get("token") or ""
        if not show_token and token:
            token = f"{str(token)[:4]}..."
        name = _cell(item.get("name"), 24)
        online = _flag(item.get("online"))
        sessions = item.get("sessions", 0)
        enabled = _flag(item.get("enabled"))
        description = _cell(item.get("description", ""), 36)
        lines.append(f"{name:<25} {online:<7} {sessions!s:<9} {enabled:<8} {_cell(token, 16):<17} {description}")
    return "\n".join(lines)
