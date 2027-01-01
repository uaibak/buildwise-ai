from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlparse, urlunparse

import httpcore
import httpx

from app.core.config import Settings
from app.core.errors import SSRFBlockedError

_METADATA_IPS = frozenset({
    ipaddress.ip_address("169.254.169.254"),
    ipaddress.ip_address("fd00:ec2::254"),
    ipaddress.ip_address("100.100.100.200"),
    ipaddress.ip_address("169.254.170.2"),
})
_PUBLIC_HTTPS_PORTS = frozenset({443, 8443})
_PUBLIC_HTTP_PORTS = frozenset({80, 8080})

DnsResolver = Callable[[str], list[str]]


def default_dns_resolver(host: str) -> list[str]:
    results = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    seen: list[str] = []
    for family, _type, _proto, _canonname, sockaddr in results:
        ip = sockaddr[0]
        if ip not in seen:
            seen.append(ip)
    return seen


@dataclass(frozen=True)
class ValidatedEndpoint:
    url: str
    host: str
    port: int
    resolved_ip: str
    scheme: str
    is_approved_local: bool = False


def _ip_is_public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    candidate = ip.ipv4_mapped if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped else ip
    if candidate in _METADATA_IPS or ip in _METADATA_IPS:
        return False
    return candidate.is_global and not (
        candidate.is_private
        or candidate.is_loopback
        or candidate.is_link_local
        or candidate.is_reserved
        or candidate.is_multicast
        or candidate.is_unspecified
    )


class SSRFValidator:
    """Validates custom endpoints before connecting and pins DNS at socket level."""

    def __init__(self, settings: Settings, resolver: DnsResolver | None = None) -> None:
        self._settings = settings
        self._resolver = resolver or default_dns_resolver

    def _approved_local_key(self, host: str, port: int) -> str:
        return f"{host.lower()}:{port}"

    def is_approved_local(self, host: str, port: int) -> bool:
        return (
            self._settings.allow_local_ai_endpoints
            and self._approved_local_key(host, port) in self._settings.approved_local_endpoint_set
        )

    def validate_host(self, host: str, port: int, *, scheme: str) -> str:
        """Resolve and validate a host, returning the single pinned IP to connect to."""
        cleaned_host = host.strip().strip("[]").lower()
        if not cleaned_host or any(c in cleaned_host for c in "/\\@?#"):
            raise SSRFBlockedError("Invalid endpoint host")

        local_approved = self.is_approved_local(cleaned_host, port)
        try:
            literal_ip = ipaddress.ip_address(cleaned_host)
        except ValueError:
            literal_ip = None

        if literal_ip is not None:
            if local_approved and literal_ip.is_loopback:
                return str(literal_ip)
            if not _ip_is_public(literal_ip):
                raise SSRFBlockedError("Endpoint resolves to a blocked network address")
            if scheme == "https" and port not in _PUBLIC_HTTPS_PORTS:
                raise SSRFBlockedError("Endpoint port is not permitted")
            if scheme == "http" and port not in _PUBLIC_HTTP_PORTS:
                raise SSRFBlockedError("Endpoint port is not permitted")
            return str(literal_ip)

        try:
            resolved = self._resolver(cleaned_host)
        except Exception as exc:  # noqa: BLE001
            raise SSRFBlockedError("Endpoint hostname could not be resolved") from exc

        if not resolved:
            raise SSRFBlockedError("Endpoint hostname has no DNS records")

        ips = [ipaddress.ip_address(ip) for ip in resolved]
        if local_approved and all(ip.is_loopback for ip in ips):
            return str(ips[0])
        # Reject if ANY record is non-public, preventing DNS rebinding via mixed records.
        if any(not _ip_is_public(ip) for ip in ips):
            raise SSRFBlockedError("Endpoint resolves to a blocked network address")
        if scheme == "https" and port not in _PUBLIC_HTTPS_PORTS:
            raise SSRFBlockedError("Endpoint port is not permitted")
        if scheme == "http" and port not in _PUBLIC_HTTP_PORTS:
            raise SSRFBlockedError("Endpoint port is not permitted")
        return str(ips[0])

    def validate(self, url: str) -> ValidatedEndpoint:
        try:
            parsed = urlparse(url)
        except ValueError as exc:
            raise SSRFBlockedError("Malformed endpoint URL") from exc

        scheme = parsed.scheme.lower()
        if scheme not in ("http", "https"):
            raise SSRFBlockedError("Only http and https endpoint schemes are supported")
        if parsed.username or parsed.password:
            raise SSRFBlockedError("Credentials in endpoint URLs are not permitted")
        if parsed.fragment:
            raise SSRFBlockedError("Endpoint URL fragments are not permitted")
        if not parsed.hostname:
            raise SSRFBlockedError("Endpoint URL must include a host")

        host = parsed.hostname.lower()
        try:
            port = parsed.port or (443 if scheme == "https" else 80)
        except ValueError as exc:
            raise SSRFBlockedError("Invalid endpoint port") from exc

        local_approved = self.is_approved_local(host, port)
        if scheme == "http":
            if not local_approved and not (
                not self._settings.is_production and self._settings.allow_insecure_http
            ):
                raise SSRFBlockedError("HTTPS is required for custom endpoints")

        pinned_ip = self.validate_host(host, port, scheme=scheme)
        normalized = urlunparse((scheme, f"{host}:{port}", parsed.path or "/", "", parsed.query, ""))
        return ValidatedEndpoint(
            url=normalized,
            host=host,
            port=port,
            resolved_ip=pinned_ip,
            scheme=scheme,
            is_approved_local=local_approved,
        )


class PinnedAsyncNetworkBackend(httpcore.AsyncNetworkBackend):
    """httpcore backend that pins each TCP connection to a validated IP.

    TLS SNI and certificate hostname verification still use the original hostname
    because httpcore derives them from the request origin, not this backend.
    """

    def __init__(self, validator: SSRFValidator) -> None:
        self._validator = validator
        self._inner = httpcore.AsyncBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        # Re-validate on every connect so DNS rebinding between requests cannot bypass checks.
        pinned_ip = self._validator.validate_host(
            host, port, scheme="https" if port in _PUBLIC_HTTPS_PORTS else "http"
        )
        return await self._inner.connect_tcp(
            pinned_ip,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    async def connect_unix_socket(
        self, path: str, timeout: float | None = None, socket_options: Any = None
    ) -> httpcore.AsyncNetworkStream:
        raise SSRFBlockedError("Unix socket connections are not permitted")


class SSRFGuardedTransport(httpx.AsyncBaseTransport):
    def __init__(self, validator: SSRFValidator) -> None:
        self._pool = httpcore.AsyncConnectionPool(
            network_backend=PinnedAsyncNetworkBackend(validator),
            max_connections=20,
            max_keepalive_connections=5,
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self._pool.handle_async_request(request)  # type: ignore[return-value]

    async def aclose(self) -> None:
        await self._pool.aclose()


def build_guarded_client(settings: Settings, validator: SSRFValidator | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=SSRFGuardedTransport(validator or SSRFValidator(settings)),
        timeout=httpx.Timeout(settings.ai_http_timeout_seconds, connect=10.0),
        follow_redirects=False,
    )
