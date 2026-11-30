from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote


import aiohttp


def _encode(value: str) -> str:
    return quote(value, safe="")


class RelayError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class RelayClient:
    def __init__(self, base_url: str, api_key: str, timeout: float = 20.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = aiohttp.ClientTimeout(total=timeout)
        self.session: aiohttp.ClientSession | None = None

    async def start(self) -> None:
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(timeout=self.timeout)

    async def close(self) -> None:
        if self.session is not None and not self.session.closed:
            await self.session.close()

    async def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        await self.start()
        assert self.session is not None
        headers = {
            "X-API-Key": self.api_key,
            "Accept": "application/json",
        }
        try:
            async with self.session.request(method, f"{self.base_url}{path}", json=payload, headers=headers) as response:
                body = await response.text()
                if response.status >= 400:
                    detail = body.strip().replace("\n", " ")[:200] or "no response body"
                    raise RelayError(f"HTTP {response.status}: {detail}", response.status)
                if not body.strip():
                    return None
                return json.loads(body)
        except aiohttp.ClientError as exc:
            raise RelayError(f"request failed: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise RelayError("invalid JSON response from relay") from exc

    async def health(self) -> Any:
        return await self._request("GET", "/health")

    async def status(self) -> Any:
        return await self._request("GET", "/api/status")

    async def list_vms(self) -> Any:
        return await self._request("GET", "/api/vms")

    async def get_vm(self, vm_uid: str) -> Any:
        return await self._request("GET", f"/api/vms/{_encode(vm_uid)}")

    async def create_vm(self, payload: dict[str, Any]) -> Any:
        return await self._request("POST", "/api/vms", payload)

    async def update_vm(self, vm_uid: str, payload: dict[str, Any]) -> Any:
        return await self._request("PUT", f"/api/vms/{_encode(vm_uid)}", payload)

    async def delete_vm(self, vm_uid: str) -> Any:
        return await self._request("DELETE", f"/api/vms/{_encode(vm_uid)}")

    async def list_gateways(self) -> Any:
        return await self._request("GET", "/api/gateways")

    async def create_gateway(self, payload: dict[str, Any]) -> Any:
        return await self._request("POST", "/api/gateways", payload)

    async def update_gateway(self, name: str, payload: dict[str, Any]) -> Any:
        return await self._request("PUT", f"/api/gateways/{_encode(name)}", payload)

    async def delete_gateway(self, name: str) -> Any:
        return await self._request("DELETE", f"/api/gateways/{_encode(name)}")
