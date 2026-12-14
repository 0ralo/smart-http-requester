"""Admission checks. Workers must check each actual network destination again."""

import asyncio
import ipaddress
import re
from pathlib import Path

import dns.asyncresolver
import dns.exception
import dns.resolver
from pydantic import HttpUrl

from config import settings


class UnsafeTarget(ValueError):
    """Malformed or disallowed URL, literal or DNS answer."""


class DNSUnavailable(Exception):
    """No authoritative decision was possible within the timeout."""


_DNS_SLOTS = asyncio.Semaphore(settings.dns_concurrency)
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_DENIED_SUFFIXES = (
    "localhost",
    "local",
    "internal",
    "home.arpa",
    "invalid",
    "onion",
    "arpa",
)
# Only accept currently allocated IPv6 unicast space. Keep this table in
# sync with the copies embedded in both network clients.
_IPV6_UNICAST = ipaddress.ip_network("2000::/3")
_DENIED_NETWORKS = tuple(
    ipaddress.ip_network(line)
    for line in Path(__file__)
    .with_name("denied_networks.txt")
    .read_text(encoding="ascii")
    .splitlines()
    if line
)


def check_if_ip(ip: str | None) -> bool:
    try:
        ipaddress.ip_address(ip)
        return True
    except ValueError:
        return False


def check_if_public_ip(ip: str | None) -> bool:
    if not ip or "%" in ip:
        return False
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr not in _IPV6_UNICAST:
        return False
    return (
        addr.is_global
        and not addr.is_multicast
        and not addr.is_reserved
        and not addr.is_unspecified
        and not addr.is_link_local
        and not addr.is_loopback
        and not addr.is_private
        and not any(addr in net for net in _DENIED_NETWORKS)
    )


def target_host(url: HttpUrl) -> str:
    if url.username is not None or url.password is not None or url.fragment is not None:
        raise UnsafeTarget("URL credentials and fragments are not allowed")
    if not url.port or (
        settings.allowed_ports and url.port not in settings.allowed_ports
    ):
        raise UnsafeTarget("Port is not allowed")
    host = (url.host or "").strip("[]").lower().removesuffix(".")
    if not host or "%" in host:
        raise UnsafeTarget("Invalid host")
    if settings.allowed_domains and host not in {
        d.lower().rstrip(".") for d in settings.allowed_domains
    }:
        raise UnsafeTarget("Host is not allowed")
    if check_if_ip(host):
        if not check_if_public_ip(host):
            raise UnsafeTarget("Address is not allowed")
        return host
    if (
        len(host) > 253
        or "." not in host
        or any(not _LABEL.fullmatch(label) for label in host.split("."))
        or any(
            host == suffix or host.endswith("." + suffix) for suffix in _DENIED_SUFFIXES
        )
    ):
        raise UnsafeTarget("Invalid or local host")
    return host


async def _answers(host: str, record_type: str) -> list[str]:
    try:
        answer = await dns.asyncresolver.resolve(
            host + ".",
            record_type,
            search=False,
            lifetime=settings.dns_timeout,
            raise_on_no_answer=False,
        )
        return [r.address for r in answer]
    except dns.resolver.NoAnswer:
        return []
    except dns.resolver.NXDOMAIN:
        raise UnsafeTarget("Host does not exist") from None
    except dns.exception.DNSException, OSError:
        raise DNSUnavailable from None


async def _resolve(host: str) -> None:
    async with _DNS_SLOTS:
        a, aaaa = await asyncio.gather(
            _answers(host, "A"), _answers(host, "AAAA"), return_exceptions=True
        )
    for result in (a, aaaa):
        if isinstance(result, BaseException):
            raise result
    if not (a or aaaa) or not all(check_if_public_ip(ip) for ip in a + aaaa):
        raise UnsafeTarget("Destination is not allowed")


async def validate_targets(urls: list[HttpUrl]) -> None:
    hosts = {target_host(url) for url in urls}
    try:
        async with asyncio.timeout(settings.dns_timeout):
            results = await asyncio.gather(
                *(_resolve(h) for h in hosts if not check_if_ip(h)),
                return_exceptions=True,
            )
    except TimeoutError:
        raise DNSUnavailable from None
    for result in results:
        if isinstance(result, BaseException):
            raise result
