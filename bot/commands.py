from __future__ import annotations

import logging
import shlex
from typing import Any, Optional

import asyncssh
import discord
from discord import app_commands

from .formatting import code_block, pretty
from .npm import NPMClient, NPMError, _certificate_domains
from .relay import RelayError
from .scripts import AVAILABLE_PACKAGES, install_script, parse_packages, setup_script
from .ui import PagerView


log = logging.getLogger("xquare.commands")

OS_CHOICES = [
    app_commands.Choice(name="auto (자동 감지)", value="auto"),
    app_commands.Choice(name="ubuntu / debian", value="ubuntu"),
    app_commands.Choice(name="redhat / centos / fedora", value="redhat"),
]

SCHEME_CHOICES = [
    app_commands.Choice(name="http", value="http"),
    app_commands.Choice(name="https", value="https"),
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
    text = (result.stdout or "").lower()
    if any(name in text for name in ("ubuntu", "debian", "linuxmint", "pop!_os")):
        return "ubuntu"
    if any(name in text for name in ("rhel", "centos", "fedora", "rocky", "alma", "amzn", "oracle")):
        return "redhat"
    raise ValueError("OS 자동 감지에 실패했습니다. os 옵션을 직접 지정해 주세요.")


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
        title="게이트웨이 목록",
        description=f"총 **{len(items)}개** · 온라인 **{online_count}개** · 오프라인 **{len(items) - online_count}개**",
        color=color,
    )
    embed.timestamp = discord.utils.utcnow()
    if not items:
        embed.add_field(name="목록", value="등록된 게이트웨이가 없습니다.", inline=False)
        return embed
    for item in items[:20]:
        name = _escape(item.get("name"))
        online = bool(item.get("online"))
        status = "ONLINE" if online else "OFFLINE"
        enabled = "ON" if item.get("enabled") else "OFF"
        token = str(item.get("token") or "-")
        if not show_token and token != "-":
            token = f"{token[:4]}..." if len(token) > 4 else "***"
        description = _escape(item.get("description", "")) or "-"
        value = (
            f"**상태** `{status}`  **활성** `{enabled}`  **세션** `{item.get('sessions', 0)}`\n"
            f"**토큰** `{_escape(token)}`\n"
            f"**설명** {description}"
        )
        embed.add_field(name=name, value=value, inline=False)
    if len(items) > 20:
        embed.add_field(name="추가 게이트웨이", value=f"이외 {len(items) - 20}개는 생략했습니다.", inline=False)
    return embed


def _vm_embed(items: list[dict[str, Any]]) -> discord.Embed:
    enabled_count = sum(1 for item in items if item.get("enabled"))
    color = discord.Color.green() if items and enabled_count == len(items) else discord.Color.orange()
    embed = discord.Embed(
        title="가상 머신 목록",
        description=f"총 **{len(items)}대** · 활성 **{enabled_count}대** · 비활성 **{len(items) - enabled_count}대**",
        color=color,
    )
    embed.timestamp = discord.utils.utcnow()
    if not items:
        embed.add_field(name="목록", value="등록된 VM이 없습니다.", inline=False)
        return embed
    for item in items[:20]:
        name = _escape(item.get("name"))
        uid = _escape(item.get("vm_uid"))
        status = "ON" if item.get("enabled") else "OFF"
        target = _escape(f"{item.get('ip')}:{item.get('ssh_port', 22)}")
        username = _escape(item.get("username"))
        description = _escape(item.get("description", "")) or "-"
        value = (
            f"**UID** `{uid}`  **상태** `{status}`\n"
            f"**주소** `{target}`  **기본 사용자** `{username}`\n"
            f"**접속** `ssh <user>-{uid}@<relay-host> -p 22022`\n"
            f"**설명** {description}"
        )
        embed.add_field(name=name, value=value, inline=False)
    if len(items) > 20:
        embed.add_field(name="추가 VM", value=f"이외 {len(items) - 20}대는 생략했습니다.", inline=False)
    return embed


def _gateway_pages(items: list[dict[str, Any]], show_token: bool, per_page: int = 5) -> list[discord.Embed]:
    if not items:
        return [_gateway_embed([], show_token)]
    online_count = sum(1 for item in items if item.get("online"))
    page_count = (len(items) + per_page - 1) // per_page
    pages = []
    for index in range(page_count):
        embed = _gateway_embed(items[index * per_page : (index + 1) * per_page], show_token)
        embed.description = (
            f"총 **{len(items)}개** · 온라인 **{online_count}개** · "
            f"페이지 **{index + 1} / {page_count}**"
        )
        pages.append(embed)
    return pages


def _vm_pages(items: list[dict[str, Any]], per_page: int = 5) -> list[discord.Embed]:
    if not items:
        return [_vm_embed([])]
    enabled_count = sum(1 for item in items if item.get("enabled"))
    page_count = (len(items) + per_page - 1) // per_page
    pages = []
    for index in range(page_count):
        embed = _vm_embed(items[index * per_page : (index + 1) * per_page])
        embed.description = (
            f"총 **{len(items)}대** · 활성 **{enabled_count}대** · "
            f"페이지 **{index + 1} / {page_count}**"
        )
        pages.append(embed)
    return pages


def _npm_host_embed(
    items: list[dict[str, Any]],
    *,
    total: int | None = None,
    page: int = 1,
    pages: int = 1,
) -> discord.Embed:
    total_count = len(items) if total is None else total
    enabled_count = sum(1 for item in items if item.get("enabled"))
    embed = discord.Embed(
        title="NPM 프록시 호스트",
        description=(
            f"총 **{total_count}개** · 이 페이지 활성 **{enabled_count}개** · "
            f"페이지 **{page} / {pages}**"
        ),
        color=discord.Color.green() if enabled_count == len(items) and items else discord.Color.orange(),
    )
    embed.timestamp = discord.utils.utcnow()
    if not items:
        embed.add_field(name="목록", value="등록된 프록시 호스트가 없습니다.", inline=False)
        return embed
    for item in items:
        domains = [str(domain) for domain in item.get("domain_names", [])]
        domain_text = _escape(", ".join(domains) or "-")
        target = _escape(
            f"{item.get('forward_scheme', 'http')}://{item.get('forward_host')}:{item.get('forward_port')}"
        )
        certificate = item.get("certificate")
        if isinstance(certificate, dict) and certificate.get("nice_name"):
            certificate_text = str(certificate["nice_name"])
        else:
            certificate_text = f"#{item.get('certificate_id')}" if item.get("certificate_id") else "없음"
        value = "\n".join(
            [
                f"**도메인** {domain_text}",
                f"**포워딩** `{target}`",
                f"**인증서** `{_escape(certificate_text)}`",
                f"**상태** `{'ON' if item.get('enabled') else 'OFF'}`",
            ]
        )
        label = domains[0] if domains else "-"
        embed.add_field(name=f"#{item.get('id')} · {_escape(label)}", value=value, inline=False)
    return embed


def _npm_host_pages(items: list[dict[str, Any]], per_page: int = 5) -> list[discord.Embed]:
    if not items:
        return [_npm_host_embed([])]
    page_count = (len(items) + per_page - 1) // per_page
    return [
        _npm_host_embed(
            items[index * per_page : (index + 1) * per_page],
            total=len(items),
            page=index + 1,
            pages=page_count,
        )
        for index in range(page_count)
    ]


def _npm_cert_embed(
    items: list[dict[str, Any]],
    *,
    total: int | None = None,
    page: int = 1,
    pages: int = 1,
) -> discord.Embed:
    total_count = len(items) if total is None else total
    embed = discord.Embed(
        title="NPM 인증서",
        description=f"총 **{total_count}개** · 페이지 **{page} / {pages}**",
        color=discord.Color.blurple(),
    )
    embed.timestamp = discord.utils.utcnow()
    if not items:
        embed.add_field(name="목록", value="등록된 인증서가 없습니다.", inline=False)
        return embed
    for item in items:
        domains = _certificate_domains(item)
        expires = str(item.get("expires_on") or "-")[:10]
        value = "\n".join(
            [
                f"**이름** {_escape(item.get('nice_name') or '-')}",
                f"**도메인** {_escape(', '.join(domains) or '-')}",
                f"**제공자** `{_escape(item.get('provider') or '-')}`",
                f"**만료** `{_escape(expires)}`",
            ]
        )
        embed.add_field(name=f"#{item.get('id')} · {_escape(item.get('nice_name') or '-')}", value=value, inline=False)
    return embed


def _npm_cert_pages(items: list[dict[str, Any]], per_page: int = 5) -> list[discord.Embed]:
    if not items:
        return [_npm_cert_embed([])]
    page_count = (len(items) + per_page - 1) // per_page
    return [
        _npm_cert_embed(
            items[index * per_page : (index + 1) * per_page],
            total=len(items),
            page=index + 1,
            pages=page_count,
        )
        for index in range(page_count)
    ]


class NPMAddModal(discord.ui.Modal, title="NPM 프록시 추가"):
    domain = discord.ui.TextInput(
        label="도메인",
        placeholder="app.dsmhs.kr 또는 a.dsmhs.kr,b.dsmhs.kr",
        max_length=500,
    )
    ip = discord.ui.TextInput(label="포워딩 IP", placeholder="10.0.1.23", max_length=255)
    port = discord.ui.TextInput(label="포트", default="80", max_length=5)
    certificate = discord.ui.TextInput(
        label="인증서 ID / 이름 / 도메인",
        placeholder="비우면 도메인에 맞는 인증서 자동 선택",
        required=False,
        max_length=255,
    )

    def __init__(self, npm: NPMClient, pager: "NPMListView") -> None:
        super().__init__()
        self.npm = npm
        self.pager = pager

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(thinking=True)
        try:
            host = await self.npm.create_proxy_host(
                domain=str(self.domain.value or ""),
                forward_host=str(self.ip.value or ""),
                forward_port=int(self.port.value or "80"),
                certificate=str(self.certificate.value or ""),
            )
        except (ValueError, NPMError) as exc:
            await interaction.followup.send(f"NPM 프록시 추가 실패\n{code_block(str(exc))}")
            return
        await self.pager.reload()
        await interaction.followup.send(
            content="NPM 프록시를 추가했습니다.",
            embed=_npm_host_embed([host], total=1),
        )


class NPMListView(PagerView):
    def __init__(self, owner_id: int, pages: list[discord.Embed], refresh, npm: NPMClient) -> None:
        super().__init__(owner_id, pages, refresh)
        self.npm = npm
        self.mode = "hosts"
        self.add_button = discord.ui.Button(label="프록시 추가", style=discord.ButtonStyle.success, row=1)
        self.add_button.callback = self._open_add
        self.toggle_button = discord.ui.Button(label="인증서 보기", style=discord.ButtonStyle.secondary, row=1)
        self.toggle_button.callback = self._toggle
        self.add_item(self.add_button)
        self.add_item(self.toggle_button)

    async def reload(self) -> None:
        if self.mode == "certs":
            pages = _npm_cert_pages(await self.npm.list_certificates())
        elif self.refresh_callback is not None:
            pages = await self.refresh_callback()
        else:
            pages = self.pages
        self.pages = pages or [discord.Embed(title="목록", description="표시할 항목이 없습니다.")]
        self.index = min(self.index, len(self.pages) - 1)
        self._sync()
        if self.message is not None:
            await self.message.edit(embed=self.pages[self.index], view=self)

    async def _open_add(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(NPMAddModal(self.npm, self))

    async def _toggle(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        self.mode = "certs" if self.mode == "hosts" else "hosts"
        self.index = 0
        self.add_button.disabled = self.mode == "certs"
        self.toggle_button.label = "프록시 보기" if self.mode == "certs" else "인증서 보기"
        await self.reload()


async def _send_pages(interaction: discord.Interaction, pages: list[discord.Embed], refresh) -> None:
    view = PagerView(interaction.user.id, pages, refresh)
    view.message = await interaction.followup.send(embed=pages[0], view=view)


async def _send_npm_list(interaction: discord.Interaction) -> None:
    npm = interaction.client.npm
    if not npm.enabled:
        await reply(interaction, "NPM_URL, NPM_EMAIL, NPM_PASSWORD을 설정해 주세요.")
        return

    async def build() -> list[discord.Embed]:
        return _npm_host_pages(await npm.list_proxy_hosts())

    pages = await build()
    view = NPMListView(interaction.user.id, pages, build, npm)
    view.message = await interaction.followup.send(embed=pages[0], view=view)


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

        async def build() -> list[discord.Embed]:
            data = await interaction.client.relay.list_vms()
            items = data.get("items", []) if isinstance(data, dict) else []
            return _vm_pages(items)

        await _send_pages(interaction, await build(), build)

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

        async def build() -> list[discord.Embed]:
            data = await interaction.client.relay.list_gateways()
            items = data.get("items", []) if isinstance(data, dict) else []
            return _gateway_pages(items, show_token)

        await _send_pages(interaction, await build(), build)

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


class NPMGroup(app_commands.Group, name="npm"):
    @app_commands.command(name="list", description="Nginx Proxy Manager 프록시 호스트 목록을 조회합니다.")
    @app_commands.check(is_admin)
    async def list(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        await _send_npm_list(interaction)

    @app_commands.command(name="certs", description="NPM 인증서 목록을 조회합니다.")
    @app_commands.check(is_admin)
    async def certs(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        npm = interaction.client.npm
        if not npm.enabled:
            await reply(interaction, "NPM_URL, NPM_EMAIL, NPM_PASSWORD을 설정해 주세요.")
            return

        async def build() -> list[discord.Embed]:
            return _npm_cert_pages(await npm.list_certificates())

        await _send_pages(interaction, await build(), build)

    @app_commands.command(name="add", description="NPM에 프록시 호스트를 추가합니다.")
    @app_commands.describe(
        domain="대상 도메인 (쉼표로 여러 개 가능)",
        ip="포워딩할 내부 IP",
        port="포워딩 포트 (기본 80)",
        certificate="인증서 ID/이름/도메인, 비우면 자동 선택",
        scheme="포워딩 스킴 (기본 http)",
    )
    @app_commands.choices(scheme=SCHEME_CHOICES)
    @app_commands.check(is_admin)
    async def add(
        self,
        interaction: discord.Interaction,
        domain: str,
        ip: str,
        port: int = 80,
        certificate: Optional[str] = None,
        scheme: str = "http",
    ) -> None:
        await defer(interaction)
        npm = interaction.client.npm
        if not npm.enabled:
            await reply(interaction, "NPM_URL, NPM_EMAIL, NPM_PASSWORD을 설정해 주세요.")
            return
        host = await npm.create_proxy_host(
            domain=domain,
            forward_host=ip,
            forward_port=port,
            certificate=certificate or "",
            forward_scheme=scheme,
        )
        await reply(interaction, "NPM 프록시를 추가했습니다.", embed=_npm_host_embed([host], total=1))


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
    bot.tree.add_command(NPMGroup())
    bot.tree.add_command(AdminGroup())
