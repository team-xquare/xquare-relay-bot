from __future__ import annotations

import logging
import shlex
from typing import Any, Optional

import asyncssh
import discord
from discord import app_commands

from .formatting import code_block, format_gateways, format_vms, pretty
from .relay import RelayError


log = logging.getLogger("xquare.commands")

SETUP_URL = "https://raw.githubusercontent.com/team-xquare/xquare-ct-relay-v2/main/scripts/enable-ssh-password-auth.sh"
SETUP_SCRIPT = f"""set -e
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y curl
curl -fsSL "{SETUP_URL}" -o /tmp/xquare-ssh-setup.sh
bash /tmp/xquare-ssh-setup.sh
"""


async def is_admin(interaction: discord.Interaction) -> bool:
    if interaction.client.admin_store.is_admin(interaction.user.id):
        return True
    await interaction.response.send_message("관리자만 사용할 수 있는 명령어입니다.", ephemeral=True)
    return False


async def reply(interaction: discord.Interaction, content: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(content, ephemeral=True)
    else:
        await interaction.response.send_message(content, ephemeral=True)


async def defer(interaction: discord.Interaction) -> None:
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True, thinking=True)


def _redact(text: str, *secrets: str) -> str:
    result = str(text)
    for secret in secrets:
        if secret:
            result = result.replace(secret, "[REDACTED]")
    return result


def _compact(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if value is not None}


@app_commands.command(name="ping", description="봇이 살아있는지 확인합니다.")
@app_commands.check(is_admin)
async def ping(interaction: discord.Interaction) -> None:
    await reply(interaction, "pong")


class RelayGroup(app_commands.Group, name="relay"):
    @app_commands.command(name="status", description="릴레이 상태와 게이트웨이 정보를 조회합니다.")
    @app_commands.check(is_admin)
    async def status(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        data = await interaction.client.relay.status()
        await reply(interaction, pretty(data))

    @app_commands.command(name="health", description="릴레이 헬스체크를 수행합니다.")
    @app_commands.check(is_admin)
    async def health(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        data = await interaction.client.relay.health()
        await reply(interaction, pretty(data))


class VMGroup(app_commands.Group, name="vm"):
    @app_commands.command(name="list", description="등록된 VM 목록을 조회합니다.")
    @app_commands.check(is_admin)
    async def list(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        data = await interaction.client.relay.list_vms()
        items = data.get("items", []) if isinstance(data, dict) else []
        await reply(interaction, f"VM {len(items)}대\n{code_block(format_vms(items))}")

    @app_commands.command(name="get", description="VM 한 대의 상세 정보를 조회합니다.")
    @app_commands.describe(uid="VM UID")
    @app_commands.check(is_admin)
    async def get(self, interaction: discord.Interaction, uid: str) -> None:
        await defer(interaction)
        data = await interaction.client.relay.get_vm(uid)
        await reply(interaction, pretty(data))

    @app_commands.command(name="add", description="VM을 등록합니다.")
    @app_commands.describe(
        name="VM 이름",
        ip="VM IP 주소",
        ssh_port="SSH 포트 (기본 22)",
        username="기본 SSH 사용자 (기본 root)",
        description="설명",
        enabled="활성화 여부",
    )
    @app_commands.check(is_admin)
    async def add(
        self,
        interaction: discord.Interaction,
        name: str,
        ip: str,
        ssh_port: Optional[int] = None,
        username: Optional[str] = None,
        description: Optional[str] = None,
        enabled: Optional[bool] = None,
    ) -> None:
        await defer(interaction)
        payload = _compact(
            {
                "name": name,
                "ip": ip,
                "ssh_port": ssh_port,
                "username": username,
                "description": description,
                "enabled": enabled,
            }
        )
        data = await interaction.client.relay.create_vm(payload)
        await reply(interaction, f"VM 등록 완료\n{pretty(data)}")

    @app_commands.command(name="update", description="VM 정보를 수정합니다.")
    @app_commands.describe(
        uid="VM UID",
        name="새 이름",
        ip="새 IP 주소",
        ssh_port="새 SSH 포트",
        username="새 기본 SSH 사용자",
        description="새 설명",
        enabled="활성화 여부",
    )
    @app_commands.check(is_admin)
    async def update(
        self,
        interaction: discord.Interaction,
        uid: str,
        name: Optional[str] = None,
        ip: Optional[str] = None,
        ssh_port: Optional[int] = None,
        username: Optional[str] = None,
        description: Optional[str] = None,
        enabled: Optional[bool] = None,
    ) -> None:
        await defer(interaction)
        payload = _compact(
            {
                "name": name,
                "ip": ip,
                "ssh_port": ssh_port,
                "username": username,
                "description": description,
                "enabled": enabled,
            }
        )
        data = await interaction.client.relay.update_vm(uid, payload)
        await reply(interaction, f"VM 수정 완료\n{pretty(data)}")

    @app_commands.command(name="enable", description="VM을 활성화합니다.")
    @app_commands.describe(uid="VM UID")
    @app_commands.check(is_admin)
    async def enable(self, interaction: discord.Interaction, uid: str) -> None:
        await defer(interaction)
        data = await interaction.client.relay.update_vm(uid, {"enabled": True})
        await reply(interaction, f"VM 활성화 완료\n{pretty(data)}")

    @app_commands.command(name="disable", description="VM을 비활성화합니다.")
    @app_commands.describe(uid="VM UID")
    @app_commands.check(is_admin)
    async def disable(self, interaction: discord.Interaction, uid: str) -> None:
        await defer(interaction)
        data = await interaction.client.relay.update_vm(uid, {"enabled": False})
        await reply(interaction, f"VM 비활성화 완료\n{pretty(data)}")

    @app_commands.command(name="delete", description="VM을 삭제합니다.")
    @app_commands.describe(uid="VM UID")
    @app_commands.check(is_admin)
    async def delete(self, interaction: discord.Interaction, uid: str) -> None:
        await defer(interaction)
        data = await interaction.client.relay.delete_vm(uid)
        await reply(interaction, f"VM {uid} 삭제 완료\n{pretty(data)}")

    @app_commands.command(name="setup", description="VM에 SSH 접속해 비밀번호 인증 시작 스크립트를 실행합니다.")
    @app_commands.describe(
        host="대상 VM IP",
        username="SSH 사용자 이름",
        password="SSH 및 sudo 비밀번호 (응답에 노출되지 않습니다)",
    )
    @app_commands.check(is_admin)
    async def setup(self, interaction: discord.Interaction, host: str, username: str, password: str) -> None:
        await defer(interaction)
        command = f"sudo -S bash -c {shlex.quote(SETUP_SCRIPT)}"
        try:
            async with asyncssh.connect(
                host=host,
                username=username,
                password=password,
                known_hosts=None,
                connect_timeout=15,
            ) as conn:
                result = await conn.run(
                    command,
                    input=f"{password}\n",
                    stderr=asyncssh.STDOUT,
                    timeout=300,
                )
            output = _redact(result.stdout or "", password)
            if result.exit_status != 0:
                await reply(interaction, f"스크립트 실패 (exit {result.exit_status})\n{code_block(output)}")
                return
            await reply(interaction, f"스크립트 실행 완료\n{code_block(output or '출력 없음')}")
        except Exception as exc:
            await reply(interaction, f"SSH 실행 실패\n{code_block(_redact(str(exc), password))}")


class GatewayGroup(app_commands.Group, name="gateway"):
    @app_commands.command(name="list", description="게이트웨이 목록을 조회합니다.")
    @app_commands.describe(show_token="토큰 전체 표시 여부")
    @app_commands.check(is_admin)
    async def list(self, interaction: discord.Interaction, show_token: bool = False) -> None:
        await defer(interaction)
        data = await interaction.client.relay.list_gateways()
        items = data.get("items", []) if isinstance(data, dict) else []
        await reply(interaction, f"게이트웨이 {len(items)}개\n{code_block(format_gateways(items, show_token))}")

    @app_commands.command(name="add", description="게이트웨이를 등록합니다.")
    @app_commands.describe(
        name="게이트웨이 이름",
        token="사용자 지정 토큰 (비우면 자동 생성)",
        description="설명",
        enabled="활성화 여부",
    )
    @app_commands.check(is_admin)
    async def add(
        self,
        interaction: discord.Interaction,
        name: str,
        token: Optional[str] = None,
        description: Optional[str] = None,
        enabled: Optional[bool] = None,
    ) -> None:
        await defer(interaction)
        payload = _compact({"name": name, "token": token, "description": description, "enabled": enabled})
        data = await interaction.client.relay.create_gateway(payload)
        await reply(interaction, f"게이트웨이 등록 완료\n{pretty(data)}")

    @app_commands.command(name="update", description="게이트웨이 토큰/설명/활성 상태를 수정합니다.")
    @app_commands.describe(
        name="게이트웨이 이름",
        token="새 토큰",
        description="새 설명",
        enabled="활성화 여부",
    )
    @app_commands.check(is_admin)
    async def update(
        self,
        interaction: discord.Interaction,
        name: str,
        token: Optional[str] = None,
        description: Optional[str] = None,
        enabled: Optional[bool] = None,
    ) -> None:
        await defer(interaction)
        payload = _compact({"token": token, "description": description, "enabled": enabled})
        data = await interaction.client.relay.update_gateway(name, payload)
        await reply(interaction, f"게이트웨이 수정 완료\n{pretty(data)}")

    @app_commands.command(name="enable", description="게이트웨이를 활성화합니다.")
    @app_commands.describe(name="게이트웨이 이름")
    @app_commands.check(is_admin)
    async def enable(self, interaction: discord.Interaction, name: str) -> None:
        await defer(interaction)
        data = await interaction.client.relay.update_gateway(name, {"enabled": True})
        await reply(interaction, f"게이트웨이 활성화 완료\n{pretty(data)}")

    @app_commands.command(name="disable", description="게이트웨이를 비활성화합니다.")
    @app_commands.describe(name="게이트웨이 이름")
    @app_commands.check(is_admin)
    async def disable(self, interaction: discord.Interaction, name: str) -> None:
        await defer(interaction)
        data = await interaction.client.relay.update_gateway(name, {"enabled": False})
        await reply(interaction, f"게이트웨이 비활성화 완료\n{pretty(data)}")

    @app_commands.command(name="delete", description="게이트웨이를 삭제합니다.")
    @app_commands.describe(name="게이트웨이 이름")
    @app_commands.check(is_admin)
    async def delete(self, interaction: discord.Interaction, name: str) -> None:
        await defer(interaction)
        data = await interaction.client.relay.delete_gateway(name)
        await reply(interaction, f"게이트웨이 {name} 삭제 완료\n{pretty(data)}")


class AdminGroup(app_commands.Group, name="admin"):
    @app_commands.command(name="list", description="봇 관리자 목록을 조회합니다.")
    @app_commands.check(is_admin)
    async def list(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        ids = interaction.client.admin_store.list()
        await reply(interaction, f"관리자 {len(ids)}명\n{code_block(chr(10).join(str(item) for item in ids))}")

    @app_commands.command(name="add", description="봇 관리자를 추가합니다.")
    @app_commands.describe(user_id="추가할 Discord 유저 ID")
    @app_commands.check(is_admin)
    async def add(self, interaction: discord.Interaction, user_id: str) -> None:
        await defer(interaction)
        if not user_id.isdigit():
            await reply(interaction, "유저 ID는 숫자여야 합니다.")
            return
        added = interaction.client.admin_store.add(int(user_id), interaction.user.id)
        message = "관리자를 추가했습니다." if added else "이미 등록된 관리자입니다."
        await reply(interaction, f"{message} (`{user_id}`)")

    @app_commands.command(name="remove", description="봇 관리자를 제거합니다.")
    @app_commands.describe(user_id="제거할 Discord 유저 ID")
    @app_commands.check(is_admin)
    async def remove(self, interaction: discord.Interaction, user_id: str) -> None:
        await defer(interaction)
        if not user_id.isdigit():
            await reply(interaction, "유저 ID는 숫자여야 합니다.")
            return
        removed = interaction.client.admin_store.remove(int(user_id))
        message = "관리자를 제거했습니다." if removed else "등록되지 않은 유저입니다."
        await reply(interaction, f"{message} (`{user_id}`)")


def register_commands(bot: discord.Client) -> None:
    bot.tree.add_command(ping)
    bot.tree.add_command(RelayGroup())
    bot.tree.add_command(VMGroup())
    bot.tree.add_command(GatewayGroup())
    bot.tree.add_command(AdminGroup())
