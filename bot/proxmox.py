from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import shlex
import ssl
from typing import Any
from urllib.parse import quote

import aiohttp
import asyncssh

from .config import Config
from .scripts import family_from_os_release, install_script, setup_script


log = logging.getLogger("xquare.proxmox")


class ProxmoxError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _decode_private_key(raw: str, encoded: str) -> str:
    if raw:
        return raw.replace("\\n", "\n")
    if not encoded:
        return ""
    try:
        return base64.b64decode(encoded, validate=True).decode()
    except (binascii.Error, UnicodeDecodeError) as exc:
        raise ProxmoxError("PROXMOX_CT_SSH_KEY_B64 디코딩에 실패했습니다.") from exc


def _redact(text: str, secret: str) -> str:
    if not secret:
        return text
    return text.replace(secret, "***")


def _insecure_ssl_context() -> ssl.SSLContext:
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


class ProxmoxClient:
    def __init__(self, config: Config):
        self.url = config.proxmox_url
        self.node = config.proxmox_node
        self.storage = config.proxmox_storage
        self.template = config.proxmox_template
        self.bridge = config.proxmox_bridge
        self.public_key = config.proxmox_ct_ssh_public_key
        self.private_key = _decode_private_key(
            config.proxmox_ct_ssh_private_key,
            config.proxmox_ct_ssh_key_b64,
        )
        self.root_password = config.proxmox_ct_root_password
        self.token_id = config.proxmox_token_id
        self.token_secret = config.proxmox_token_secret
        self.timeout = aiohttp.ClientTimeout(total=90)
        self.ssl_context = None if config.proxmox_verify_ssl else _insecure_ssl_context()
        self.session: aiohttp.ClientSession | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.token_id and self.token_secret)

    async def close(self) -> None:
        if self.session is not None and not self.session.closed:
            await self.session.close()

    async def _session(self) -> aiohttp.ClientSession:
        if self.session is None or self.session.closed:
            connector = aiohttp.TCPConnector(ssl=self.ssl_context)
            self.session = aiohttp.ClientSession(timeout=self.timeout, connector=connector)
        return self.session

    async def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        session = await self._session()
        headers = {
            "Authorization": f"PVEAPIToken={self.token_id}={self.token_secret}",
            "Accept": "application/json",
        }
        url = f"{self.url}/api2/json/{path.lstrip('/')}"
        try:
            async with session.request(
                method, url, data=payload, params=params, headers=headers
            ) as response:
                body = await response.text()
                if response.status >= 400:
                    detail = body.strip().replace("\n", " ")[:300] or "no response body"
                    raise ProxmoxError(f"HTTP {response.status}: {detail}", response.status)
                if not body.strip():
                    return None
                data = json.loads(body)
                return data.get("data")
        except aiohttp.ClientError as exc:
            raise ProxmoxError(f"request failed: {exc}") from exc

    async def next_id(self) -> int:
        value = await self._request("GET", "cluster/nextid")
        return int(value)

    async def list_cts(self) -> list[dict[str, Any]]:
        items = await self._request("GET", f"nodes/{quote(self.node, safe='')}/lxc")
        return items or []

    async def create_ct(self, payload: dict[str, Any]) -> str:
        upid = await self._request("POST", f"nodes/{quote(self.node, safe='')}/lxc", payload)
        return str(upid)

    async def task_status(self, upid: str) -> dict[str, Any]:
        path = f"nodes/{quote(self.node, safe='')}/tasks/{quote(upid, safe='')}/status"
        return await self._request("GET", path) or {}

    async def task_log(self, upid: str, limit: int = 40) -> list[str]:
        path = f"nodes/{quote(self.node, safe='')}/tasks/{quote(upid, safe='')}/log"
        lines = await self._request("GET", path, params={"limit": limit}) or []
        return [str(line.get("t", "")) for line in lines if isinstance(line, dict)]

    async def wait_task(self, upid: str, timeout: float = 300.0) -> dict[str, Any]:
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            status = await self.task_status(upid)
            if status.get("status") == "stopped":
                if status.get("exitstatus") != "OK":
                    tail = (await self.task_log(upid))[-5:]
                    detail = "\n".join(tail) or status.get("exitstatus", "unknown")
                    raise ProxmoxError(f"작업 실패: {detail}")
                return status
            await asyncio.sleep(2)
        raise ProxmoxError(f"작업 시간 초과: {upid}")

    async def ct_interfaces(self, vmid: int) -> list[dict[str, Any]]:
        path = f"nodes/{quote(self.node, safe='')}/lxc/{vmid}/interfaces"
        try:
            return await self._request("GET", path) or []
        except ProxmoxError:
            return []

    async def ct_status(self, vmid: int) -> dict[str, Any]:
        path = f"nodes/{quote(self.node, safe='')}/lxc/{vmid}/status/current"
        return await self._request("GET", path) or {}

    async def ct_ip(self, vmid: int) -> str:
        for interface in await self.ct_interfaces(vmid):
            inet = interface.get("inet")
            if inet and not inet.startswith("127."):
                return str(inet).split("/")[0]
            for item in interface.get("ip-addresses", []):
                address = item.get("ip-address", "")
                kind = str(item.get("ip-address-type", ""))
                if address and not address.startswith("127.") and kind in ("ipv4", "inet"):
                    return str(address).split("/")[0]
        status = await self.ct_status(vmid)
        ip = status.get("ip")
        if ip and ip not in ("0.0.0.0", "-"):
            return str(ip).split("/")[0]
        return ""

    async def wait_for_ip(self, vmid: int, timeout: float = 90.0) -> str:
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            ip = await self.ct_ip(vmid)
            if ip:
                return ip
            await asyncio.sleep(3)
        raise ProxmoxError(f"CT {vmid}의 IP를 확인하지 못했습니다.")

    async def status_action(self, vmid: int, action: str) -> str:
        path = f"nodes/{quote(self.node, safe='')}/lxc/{vmid}/status/{action}"
        return str(await self._request("POST", path))

    async def delete_ct(self, vmid: int, force: bool = False) -> str:
        path = f"nodes/{quote(self.node, safe='')}/lxc/{vmid}"
        return str(
            await self._request(
                "DELETE",
                path,
                params={"force": 1 if force else 0, "purge": 1},
            )
        )

    async def _connect_ct(self, ip: str) -> asyncssh.SSHClientConnection:
        if self.private_key:
            key = asyncssh.import_private_key(self.private_key)
            return await asyncssh.connect(
                ip,
                username="root",
                client_keys=[key],
                known_hosts=None,
                connect_timeout=15,
            )
        if self.root_password:
            return await asyncssh.connect(
                ip,
                username="root",
                password=self.root_password,
                known_hosts=None,
                connect_timeout=15,
            )
        raise ProxmoxError("CT 자동 설정을 위해 PROXMOX_CT_SSH_KEY_B64 또는 PROXMOX_CT_ROOT_PASSWORD가 필요합니다.")

    async def _provision_ct(self, ip: str, packages: list[str], os_family: str) -> str:
        await asyncio.sleep(5)
        async with await self._connect_ct(ip) as connection:
            result = await connection.run("cat /etc/os-release 2>/dev/null || true", check=False)
            family = (
                family_from_os_release(result.stdout or "")
                if os_family == "auto"
                else os_family
            )
            for script in (setup_script(family), install_script(family, packages)):
                command = f"bash -c {shlex.quote(script)}"
                output = await connection.run(
                    command,
                    stderr=asyncssh.STDOUT,
                    timeout=900,
                    check=False,
                )
                text = _redact(output.stdout or "", self.root_password)
                if output.exit_status != 0:
                    raise ProxmoxError(f"CT 설정 실패({family}):\n{text[-1500:]}")
            return family

    async def provision_ct(
        self,
        hostname: str,
        packages: list[str],
        cores: int = 1,
        memory: int = 1024,
        disk: int = 8,
        vmid: int | None = None,
        os_family: str = "auto",
        bridge: str | None = None,
        template: str | None = None,
    ) -> dict[str, Any]:
        if not self.enabled:
            raise ProxmoxError("PROXMOX_TOKEN_ID와 PROXMOX_TOKEN_SECRET이 설정되지 않았습니다.")
        if not self.public_key and not self.root_password:
            raise ProxmoxError("CT 접속용 SSH 키 또는 PROXMOX_CT_ROOT_PASSWORD가 필요합니다.")
        target_vmid = vmid or await self.next_id()
        payload: dict[str, Any] = {
            "vmid": target_vmid,
            "ostemplate": template or self.template,
            "hostname": hostname,
            "storage": self.storage,
            "rootfs": f"{self.storage}:{disk}",
            "cores": cores,
            "memory": memory,
            "swap": 512,
            "net0": f"name=eth0,bridge={bridge or self.bridge},ip=dhcp",
            "nameserver": "8.8.8.8,1.1.1.1",
            "start": 1,
            "onboot": 1,
            "unprivileged": 1,
            "features": "nesting=1,keyctl=1",
            "description": f"created by xquare-relay-bot",
        }
        if self.root_password:
            payload["password"] = self.root_password
        if self.public_key:
            payload["ssh-public-keys"] = self.public_key
        upid = await self.create_ct(payload)
        await self.wait_task(upid)
        ip = await self.wait_for_ip(target_vmid)
        detected_family = await self._provision_ct(ip, packages, os_family)
        result = {
            "vmid": target_vmid,
            "hostname": hostname,
            "ip": ip,
            "os": detected_family,
            "packages": packages,
            "node": self.node,
            "upid": upid,
        }
        log.info("provisioned CT %s (%s) at %s", target_vmid, hostname, ip)
        return result
