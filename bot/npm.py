from __future__ import annotations

import json
import logging
import ssl
from typing import Any

import aiohttp

from .config import Config


log = logging.getLogger("xquare.npm")


class NPMError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _insecure_ssl_context() -> ssl.SSLContext:
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def _split_domains(value: str) -> list[str]:
    domains = [part.strip().lower() for part in value.replace(" ", ",").split(",")]
    return [domain for domain in domains if domain]


def _domain_matches(pattern: str, domain: str) -> bool:
    pattern = pattern.lower()
    domain = domain.lower()
    if pattern.startswith("*."):
        suffix = pattern[1:]
        return domain.endswith(suffix) and domain.count(".") == pattern.count(".")
    return pattern == domain


def _certificate_domains(item: dict[str, Any]) -> list[str]:
    names = [str(name).lower() for name in item.get("domain_names", [])]
    meta = item.get("meta")
    certificate = meta.get("certificate") if isinstance(meta, dict) else None
    if certificate:
        try:
            from cryptography import x509

            parsed = x509.load_pem_x509_certificate(str(certificate).encode())
            san = parsed.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            names.extend(name.lower() for name in san.get_values_for_type(x509.DNSName))
        except Exception:
            pass
    return [
        name
        for name in dict.fromkeys(names)
        if "." in name and "," not in name and not any(character.isspace() for character in name)
    ]


class NPMClient:
    def __init__(self, config: Config):
        self.url = config.npm_url.rstrip("/")
        self.email = config.npm_email
        self.password = config.npm_password
        self.verify_ssl = config.npm_verify_ssl
        self.timeout = aiohttp.ClientTimeout(total=30)
        self.ssl_context = None if self.verify_ssl else _insecure_ssl_context()
        self.session: aiohttp.ClientSession | None = None
        self.token: str | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.url and self.email and self.password)

    async def close(self) -> None:
        if self.session is not None and not self.session.closed:
            await self.session.close()

    async def _session(self) -> aiohttp.ClientSession:
        if self.session is None or self.session.closed:
            connector = aiohttp.TCPConnector(ssl=self.ssl_context)
            self.session = aiohttp.ClientSession(timeout=self.timeout, connector=connector)
        return self.session

    async def _error(self, response: aiohttp.ClientResponse) -> NPMError:
        text = await response.text()
        message = text.strip()
        try:
            data = json.loads(text)
            error = data.get("error") if isinstance(data, dict) else None
            if isinstance(error, dict) and error.get("message"):
                message = str(error["message"])
            elif isinstance(data, dict) and data.get("message"):
                message = str(data["message"])
        except json.JSONDecodeError:
            pass
        return NPMError(f"HTTP {response.status}: {message[:300]}", response.status)

    async def _login(self) -> str:
        session = await self._session()
        try:
            async with session.post(
                f"{self.url}/api/tokens",
                json={"identity": self.email, "secret": self.password},
            ) as response:
                if response.status >= 400:
                    raise await self._error(response)
                data = await response.json()
        except aiohttp.ClientError as exc:
            raise NPMError(f"NPM 연결 실패: {exc}") from exc
        token = data.get("token") if isinstance(data, dict) else None
        if not token:
            raise NPMError("NPM 로그인 응답에 토큰이 없습니다. 2FA가 켜져 있으면 API 로그인이 제한됩니다.")
        self.token = str(token)
        log.info("NPM login ok")
        return self.token

    async def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        retry: bool = True,
    ) -> Any:
        if not self.enabled:
            raise NPMError("NPM_URL, NPM_EMAIL, NPM_PASSWORD가 설정되지 않았습니다.")
        token = self.token or await self._login()
        session = await self._session()
        headers = {"Authorization": f"Bearer {token}"}
        try:
            async with session.request(
                method,
                f"{self.url}/api/{path.lstrip('/')}",
                json=payload,
                params=params,
                headers=headers,
            ) as response:
                if response.status == 401 and retry:
                    self.token = None
                    return await self._request(method, path, payload, params, retry=False)
                if response.status >= 400:
                    raise await self._error(response)
                if response.status == 204:
                    return None
                text = await response.text()
                return json.loads(text) if text.strip() else None
        except aiohttp.ClientError as exc:
            raise NPMError(f"NPM 연결 실패: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise NPMError(f"NPM 응답을 해석하지 못했습니다: {exc}") from exc

    async def list_proxy_hosts(self) -> list[dict[str, Any]]:
        rows = await self._request("GET", "nginx/proxy-hosts")
        return rows if isinstance(rows, list) else []

    async def list_certificates(self) -> list[dict[str, Any]]:
        rows = await self._request("GET", "nginx/certificates")
        return rows if isinstance(rows, list) else []

    async def resolve_certificate_id(self, certificate: str, domains: list[str]) -> int:
        if certificate.strip().isdigit():
            return int(certificate.strip())
        certificates = await self.list_certificates()
        wanted = certificate.strip().lower()
        for item in certificates:
            names = _certificate_domains(item)
            if wanted and (
                wanted == str(item.get("id"))
                or wanted == str(item.get("nice_name", "")).lower()
                or any(_domain_matches(name, wanted) for name in names)
            ):
                return int(item.get("id") or 0)
            if not wanted and any(
                _domain_matches(name, domain) for name in names for domain in domains
            ):
                return int(item.get("id") or 0)
        if wanted:
            raise NPMError(f"인증서를 찾지 못했습니다: {certificate}")
        return 0

    async def create_proxy_host(
        self,
        domain: str,
        forward_host: str,
        forward_port: int = 80,
        certificate: str = "",
        forward_scheme: str = "http",
    ) -> dict[str, Any]:
        domains = _split_domains(domain)
        if not domains:
            raise NPMError("도메인을 입력해 주세요.")
        if not forward_host.strip():
            raise NPMError("포워딩 IP를 입력해 주세요.")
        certificate_id = await self.resolve_certificate_id(certificate, domains)
        payload = {
            "domain_names": domains,
            "forward_scheme": forward_scheme,
            "forward_host": forward_host.strip(),
            "forward_port": forward_port,
            "access_list_id": 0,
            "certificate_id": certificate_id,
            "ssl_forced": bool(certificate_id),
            "caching_enabled": False,
            "block_exploits": True,
            "advanced_config": "",
            "meta": {"letsencrypt_agree": False, "dns_challenge": False},
            "allow_websocket_upgrade": True,
            "http2_support": bool(certificate_id),
            "hsts_enabled": False,
            "hsts_subdomains": False,
            "trust_forwarded_proto": False,
            "enabled": True,
            "locations": [],
        }
        result = await self._request("POST", "nginx/proxy-hosts", payload)
        if not isinstance(result, dict):
            raise NPMError("NPM 프록시 생성 응답이 올바르지 않습니다.")
        log.info("NPM proxy host created: %s -> %s:%s", domains, forward_host, forward_port)
        return result
