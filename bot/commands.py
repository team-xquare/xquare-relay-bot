from __future__ import annotations

import logging
import shlex
from typing import Any, Optional

import asyncssh
import discord
from discord import app_commands

from .formatting import code_block, pretty
from .relay import RelayError
from .proxmox import ProxmoxClient, ProxmoxError
from .scripts import AVAILABLE_PACKAGES, family_from_os_release, install_script, parse_packages, setup_script


log = logging.getLogger("xquare.commands")

OS_CHOICES = [
    app_commands.Choice(name="auto (자동 감지)", value="auto"),
    app_commands.Choice(name="ubuntu / debian", value="ubuntu"),
    app_commands.Choice(name="redhat / centos / fedora", value="redhat"),
]


async def is_admin(interaction: discord.Interaction) -> bool:
    if interaction.client.admin_store.is_admin(interaction.user.id):
        return True
    await interaction.response.send_message("관리자만 사용할 수 있는 명령어입니다.")
    return False


async def reply(interaction: discord.Interaction, content: str | None = None, *, embed: discord.Embed | None = None) -> None:
    try:
        if interaction.response.is_done():
            await interaction.followup.send(content, embed=embed)
        else:
            await interaction.response.send_message(content, embed=embed)
    except discord.NotFound as exc:
        if exc.code != 10062:
            raise


async def defer(interaction: discord.Interaction) -> None:
    if not interaction.response.is_done():
        await interaction.response.defer(thinking=True)


def _redact(text: str, *secrets: str) -> str:
    result = str(text)
    for secret in secrets:
        if secret:
            result = result.replace(secret, "[REDACTED]")
    return result


def _compact(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if value is not None}


def _connect(host: str, username: str, password: str):
    return asyncssh.connect(
        host=host,
        username=username,
        password=password,
        known_hosts=None,
        connect_timeout=15,
    )


async def _resolve_family(conn: asyncssh.SSHClientConnection, requested: str) -> str:
    if requested != "auto":
        return requested
    result = await conn.run("cat /etc/os-release 2>/dev/null || true")
    return family_from_os_release(result.stdout or "")


async def _run_sudo(conn: asyncssh.SSHClientConnection, script: str, password: str, timeout: int = 600) -> tuple[int, str]:
    command = f"sudo -S bash -c {shlex.quote(script)}"
    result = await conn.run(command, input=f"{password}\n", stderr=asyncssh.STDOUT, timeout=timeout)
    return result.exit_status, _redact(result.stdout or "", password)


def _escape(value: object) -> str:
    return discord.utils.escape_markdown(str(value if value is not None else "-"))


def _gateway_embed(items: list[dict[str, Any]], show_token: bool) -> discord.Embed:
    online_count = sum(1 for item in items if item.get("online"))
    color = discord.Color.green() if items and online_count == len(items) else discord.Color.orange()
    embed = discord.Embed(
        title="게이트웨이 상태",
        description=f"총 {len(items)}개 · 온라인 {online_count}개 · 오프라인 {len(items) - online_count}개",
        color=color,
    )
    embed.timestamp = discord.utils.utcnow()
    for item in items[:20]:
        name = _escape(item.get("name"))
        status = "ONLINE" if item.get("online") else "OFFLINE"
        enabled = "ON" if item.get("enabled") else "OFF"
        token = str(item.get("token") or "-")
        if not show_token and token != "-":
            token = f"{token[:4]}..."
        description = _escape(item.get("description", ""))
        value = "\n".join(
            [
                f"**상태** `{status}`",
                f"**활성** `{enabled}`",
                f"**세션** `{item.get('sessions', 0)}`",
                f"**토큰** `{_escape(token)}`",
                f"**설명** {description}",
            ]
        )
        embed.add_field(name=f"{name} · {status}", value=value, inline=True)
    if len(items) > 20:
        embed.add_field(name="추가 게이트웨이", value=f"이외 {len(items) - 20}개는 생략했습니다.", inline=False)
    return embed


def _vm_embed(items: list[dict[str, Any]]) -> discord.Embed:
    enabled_count = sum(1 for item in items if item.get("enabled"))
    color = discord.Color.green() if items and enabled_count == len(items) else discord.Color.orange()
    embed = discord.Embed(
        title="가상 머신",
        description=f"총 {len(items)}대 · 활성 {enabled_count}대 · 비활성 {len(items) - enabled_count}대",
        color=color,
    )
    embed.timestamp = discord.utils.utcnow()
    for item in items[:20]:
        name = _escape(item.get("name"))
        uid = _escape(item.get("vm_uid"))
        status = "ON" if item.get("enabled") else "OFF"
        target = _escape(f"{item.get('ip')}:{item.get('ssh_port', 22)}")
        username = _escape(item.get("username"))
        description = _escape(item.get("description", ""))
        value = "\n".join(
            [
                f"**UID** `{uid}`",
                f"**상태** `{status}`",
                f"**주소** `{target}`",
                f"**기본 사용자** `{username}`",
                f"**접속** `ssh <user>-{uid}@<relay-host> -p 22022`",
                f"**설명** {description}",
            ]
        )
        embed.add_field(name=f"{name} · {status}", value=value, inline=True)
    if len(items) > 20:
        embed.add_field(name="추가 VM", value=f"이외 {len(items) - 20}대는 생략했습니다.", inline=False)
    return embed


def _ct_embed(items: list[dict[str, Any]]) -> discord.Embed:
    running_count = sum(1 for item in items if item.get("status") == "running")
    color = discord.Color.green() if items and running_count == len(items) else discord.Color.orange()
    embed = discord.Embed(
        title="Proxmox CT",
        description=f"총 {len(items)}대 · 실행 {running_count}대 · 중지 {len(items) - running_count}대",
        color=color,
    )
    embed.timestamp = discord.utils.utcnow()
    for item in items[:20]:
        vmid = item.get("vmid")
        name = _escape(item.get("name") or f"CT{vmid}")
        status = str(item.get("status") or "unknown").upper()
        ip = _escape(item.get("ip") or "-")
        memory = round((item.get("maxmem") or 0) / 1024 / 1024)
        disk = round((item.get("maxdisk") or 0) / 1024 / 1024 / 1024, 1)
        value = "\n".join(
            [
                f"**VMID** `{vmid}`",
                f"**상태** `{status}`",
                f"**IP** `{ip}`",
                f"**메모리** `{memory} MiB`",
                f"**디스크** `{disk} GiB`",
            ]
        )
        embed.add_field(name=f"{name} · {status}", value=value, inline=True)
    if len(items) > 20:
        embed.add_field(name="추가 CT", value=f"이외 {len(items) - 20}대는 생략했습니다.", inline=False)
    return embed


async def _relay_uid_by_name(bot: Any, name: str) -> str | None:
    data = await bot.relay.list_vms()
    items = data.get("items", []) if isinstance(data, dict) else []
    for item in items:
        if item.get("name") == name:
            return item.get("uid") or item.get("vm_uid")
    return None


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
        await reply(interaction, embed=_vm_embed(items))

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

    @app_commands.command(name="setup-script", description="셋업 스크립트를 복사할 수 있도록 출력합니다.")
    @app_commands.describe(os="대상 OS (auto는 출력용 기본값인 ubuntu)")
    @app_commands.choices(os=OS_CHOICES)
    @app_commands.check(is_admin)
    async def show_setup(self, interaction: discord.Interaction, os: str = "auto") -> None:
        await defer(interaction)
        family = "ubuntu" if os == "auto" else os
        await reply(interaction, f"{family} 셋업 스크립트\n{code_block(setup_script(family))}")

    @app_commands.command(name="setup", description="VM에 SSH 접속해 비밀번호 인증 셋업 스크립트를 실행합니다.")
    @app_commands.describe(
        host="대상 VM IP",
        username="SSH 사용자 이름",
        password="SSH 및 sudo 비밀번호 (응답에 노출되지 않습니다)",
        os="대상 OS (기본 자동 감지)",
    )
    @app_commands.choices(os=OS_CHOICES)
    @app_commands.check(is_admin)
    async def setup(
        self,
        interaction: discord.Interaction,
        host: str,
        username: str,
        password: str,
        os: str = "auto",
    ) -> None:
        await defer(interaction)
        try:
            async with _connect(host, username, password) as conn:
                family = await _resolve_family(conn, os)
                status, output = await _run_sudo(conn, setup_script(family), password)
            if status != 0:
                await reply(interaction, f"{family} 셋업 실패 (exit {status})\n{code_block(output)}")
                return
            await reply(interaction, f"{family} 셋업 완료\n{code_block(output or '출력 없음')}")
        except Exception as exc:
            await reply(interaction, f"SSH 실행 실패\n{code_block(_redact(str(exc), password))}")

    @app_commands.command(name="packages", description="설치 가능한 패키지 목록을 출력합니다.")
    @app_commands.check(is_admin)
    async def packages(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        await reply(
            interaction,
            f"설치 가능: {', '.join(AVAILABLE_PACKAGES)}, all\n"
            "예시: `/vm install host:1.2.3.4 username:root password:... packages:docker,git,nginx os:auto`",
        )

    @app_commands.command(name="install", description="SSH로 접속해 선택한 패키지를 한 번에 설치합니다.")
    @app_commands.describe(
        host="대상 VM IP",
        username="SSH 사용자 이름",
        password="SSH 및 sudo 비밀번호 (응답에 노출되지 않습니다)",
        packages="쉼표로 구분해 설치할 패키지 (예: docker,git,nginx / all)",
        os="대상 OS (기본 자동 감지)",
    )
    @app_commands.choices(os=OS_CHOICES)
    @app_commands.check(is_admin)
    async def install(
        self,
        interaction: discord.Interaction,
        host: str,
        username: str,
        password: str,
        packages: str,
        os: str = "auto",
    ) -> None:
        await defer(interaction)
        selected, unknown = parse_packages(packages)
        if unknown or not selected:
            detail = f"알 수 없는 패키지: {', '.join(unknown)}\n" if unknown else ""
            await reply(interaction, f"{detail}설치 가능: {', '.join(AVAILABLE_PACKAGES)}, all")
            return
        try:
            async with _connect(host, username, password) as conn:
                family = await _resolve_family(conn, os)
                status, output = await _run_sudo(conn, install_script(family, selected), password, timeout=900)
            label = ", ".join(selected)
            if status != 0:
                await reply(interaction, f"{family} 설치 실패 (exit {status}) - {label}\n{code_block(output)}")
                return
            await reply(interaction, f"{family} 설치 완료 - {label}\n{code_block(output or '출력 없음')}")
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
        await reply(interaction, embed=_gateway_embed(items, show_token))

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


class CTGroup(app_commands.Group, name="ct"):
    @app_commands.command(name="list", description="Proxmox CT 목록을 조회합니다.")
    @app_commands.check(is_admin)
    async def list(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        items = await interaction.client.proxmox.list_cts()
        await reply(interaction, embed=_ct_embed(items))

    @app_commands.command(name="create", description="CT를 만들고 자동 설정/패키지 설치 후 릴레이에 등록합니다.")
    @app_commands.describe(
        hostname="CT 호스트명",
        packages="설치할 패키지, 쉼표 구분 (예: docker,git,curl)",
        vmid="지정할 VMID, 비우면 자동",
        cores="CPU 코어 수",
        memory="메모리 MiB",
        disk="디스크 GiB",
        os="OS 계열",
        bridge="네트워크 브리지",
        template="OS 템플릿 경로",
        relay="릴레이 API에도 등록할지 여부",
    )
    @app_commands.choices(os=OS_CHOICES)
    @app_commands.check(is_admin)
    async def create(
        self,
        interaction: discord.Interaction,
        hostname: str,
        packages: str = "docker,git,curl",
        vmid: Optional[int] = None,
        cores: Optional[int] = None,
        memory: Optional[int] = None,
        disk: Optional[int] = None,
        os: str = "auto",
        bridge: Optional[str] = None,
        template: Optional[str] = None,
        relay: bool = True,
    ) -> None:
        await defer(interaction)
        client = interaction.client
        if not client.proxmox.enabled:
            await reply(interaction, "PROXMOX_TOKEN_ID와 PROXMOX_TOKEN_SECRET을 설정해 주세요.")
            return
        selected, unknown = parse_packages(packages)
        if unknown or not selected:
            await reply(interaction, f"패키지 확인 필요: 알 수 없음={unknown or '-'}")
            return
        result = await client.proxmox.provision_ct(
            hostname=hostname,
            packages=selected,
            cores=cores or 1,
            memory=memory or 1024,
            disk=disk or 8,
            vmid=vmid,
            os_family=os,
            bridge=bridge,
            template=template,
        )
        relay_message = "등록 생략"
        if relay:
            payload = {
                "name": hostname,
                "ip": result["ip"],
                "ssh_port": 22,
                "username": "root",
                "description": f"Proxmox CT {result['vmid']} on {result['node']}",
                "enabled": True,
            }
            try:
                data = await client.relay.create_vm(payload)
                uid = data.get("uid") or data.get("vm_uid") if isinstance(data, dict) else None
                relay_message = f"등록 완료 (`{uid}`)" if uid else "등록 완료"
            except RelayError as exc:
                relay_message = f"등록 실패: {exc}"
        embed = _ct_embed(
            [
                {
                    "vmid": result["vmid"],
                    "name": hostname,
                    "status": "running",
                    "ip": result["ip"],
                }
            ]
        )
        await reply(
            interaction,
            f"CT 생성 완료 · OS `{result['os']}` · 패키지 `{', '.join(selected)}`\n릴레이: {relay_message}",
            embed=embed,
        )

    @app_commands.command(name="ip", description="CT의 IP 주소를 조회합니다.")
    @app_commands.describe(vmid="CT VMID")
    @app_commands.check(is_admin)
    async def ip(self, interaction: discord.Interaction, vmid: int) -> None:
        await defer(interaction)
        ip = await interaction.client.proxmox.ct_ip(vmid)
        await reply(interaction, f"CT {vmid} IP: `{ip or '확인 불가'}`")

    @app_commands.command(name="start", description="CT를 시작합니다.")
    @app_commands.describe(vmid="CT VMID")
    @app_commands.check(is_admin)
    async def start(self, interaction: discord.Interaction, vmid: int) -> None:
        await defer(interaction)
        upid = await interaction.client.proxmox.status_action(vmid, "start")
        await interaction.client.proxmox.wait_task(upid)
        await reply(interaction, f"CT {vmid} 시작 완료")

    @app_commands.command(name="stop", description="CT를 종료합니다.")
    @app_commands.describe(vmid="CT VMID", force="강제 종료 여부")
    @app_commands.check(is_admin)
    async def stop(self, interaction: discord.Interaction, vmid: int, force: bool = False) -> None:
        await defer(interaction)
        action = "stop" if force else "shutdown"
        upid = await interaction.client.proxmox.status_action(vmid, action)
        await interaction.client.proxmox.wait_task(upid)
        await reply(interaction, f"CT {vmid} 종료 완료")

    @app_commands.command(name="delete", description="CT를 삭제하고 릴레이 등록도 제거합니다.")
    @app_commands.describe(vmid="CT VMID", force="실행 중이어도 강제 삭제")
    @app_commands.check(is_admin)
    async def delete(self, interaction: discord.Interaction, vmid: int, force: bool = False) -> None:
        await defer(interaction)
        client = interaction.client
        items = await client.proxmox.list_cts()
        target = next((item for item in items if str(item.get("vmid")) == str(vmid)), None)
        name = str(target.get("name")) if target else f"CT{vmid}"
        upid = await client.proxmox.delete_ct(vmid, force=force)
        await client.proxmox.wait_task(upid)
        relay_message = "릴레이 등록 없음"
        uid = await _relay_uid_by_name(client, name)
        if uid:
            try:
                await client.relay.delete_vm(uid)
                relay_message = f"릴레이 등록 제거 (`{uid}`)"
            except RelayError as exc:
                relay_message = f"릴레이 제거 실패: {exc}"
        await reply(interaction, f"CT {vmid} ({name}) 삭제 완료 · {relay_message}")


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
    bot.tree.add_command(CTGroup())
    bot.tree.add_command(GatewayGroup())
    bot.tree.add_command(AdminGroup())
