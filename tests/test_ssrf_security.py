import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import dns.resolver
import pytest
from pydantic import HttpUrl, ValidationError

from config import settings
from core.task import (
    DNSUnavailable,
    UnsafeTarget,
    check_if_ip,
    check_if_public_ip,
    validate_targets,
)
from schemas.task import MAX_BODY_BYTES, TaskCreate, TaskResponse, TaskUpdate


@pytest.mark.parametrize(
    "ip", ["8.8.8.8", "1.1.1.1", "2606:4700:4700::1111", "2001:4860:4860::8888"]
)
async def test_public_literals(ip, offline_dns):
    assert check_if_ip(ip) and check_if_public_ip(ip)
    host = f"[{ip}]" if ":" in ip else ip
    await validate_targets([TaskCreate(url=f"https://{host}/").url])
    offline_dns.assert_not_called()


@pytest.mark.parametrize(
    "ip",
    [
        "0.0.0.0",
        "127.0.0.1",
        "10.0.0.2",
        "172.16.0.1",
        "192.168.10.8",
        "169.254.169.254",
        "100.64.10.1",
        "192.0.2.1",
        "224.0.0.1",
        "255.255.255.255",
        "168.63.129.16",
        "::",
        "::1",
        "fc00::1",
        "fe80::1",
        "ff02::1",
        "::ffff:127.0.0.1",
        "2001:db8::1",
        "64:ff9b::a00:1",
        "2002::1",
        "2001:1::1",
        "3fff::10",
        "::ffff:8.8.8.8",
        "192.88.99.2",
        "198.18.0.1",
    ],
)
def test_non_public(ip):
    assert not check_if_public_ip(ip)
    host = f"[{ip}]" if ":" in ip else ip
    with pytest.raises(ValidationError):
        TaskCreate(url=f"http://{host}/")


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost",
        "http://LOCALHOST./",
        "http://a.local",
        "http://my.internal",
        "http://api",
        "file:///tmp/x",
        "http://a:b@example.org",
        "http://example.org/#token",
        "http://example.com:0",
        "https://example.org:8080/",
        "http://127.1",
        "http://[fe80::1%25eth0]",
        "http://foo..bar",
        "http://foo\\bar",
        "https://example.com/\n",
    ],
)
def test_invalid_hosts(url):
    with pytest.raises(ValidationError):
        TaskUpdate(url=url)


@pytest.mark.parametrize(
    "a,aaaa,allowed",
    [
        (["8.8.8.8"], [], True),
        ([], ["2606:4700:4700::1111"], True),
        (["8.8.8.8", "10.1.1.1"], [], False),
        (["8.8.8.8"], ["::1"], False),
        ([], [], False),
        (["169.254.169.254"], [], False),
    ],
)
async def test_all_answers(offline_dns, a, aaaa, allowed):
    offline_dns.side_effect = lambda host, kind, **kw: [
        SimpleNamespace(address=x) for x in (a if kind == "A" else aaaa)
    ]
    urls = [HttpUrl("https://example.com"), HttpUrl("https://example.com/path")]
    if allowed:
        await validate_targets(urls)
    else:
        with pytest.raises(UnsafeTarget):
            await validate_targets(urls)
    assert offline_dns.await_count == 2


async def test_fail_closed_on_transient_lookup_error(offline_dns, monkeypatch):
    async def lookup(host, kind, **kwargs):
        if kind == "A":
            return [SimpleNamespace(address="8.8.8.8")]
        await asyncio.sleep(1)

    monkeypatch.setattr(settings, "dns_timeout", 0.02)
    offline_dns.side_effect = lookup
    with pytest.raises(DNSUnavailable):
        await validate_targets([HttpUrl("https://example.com")])
    offline_dns.side_effect = dns.resolver.NXDOMAIN()
    with pytest.raises(UnsafeTarget):
        await validate_targets([HttpUrl("https://example.com")])


async def test_recheck_on_update_and_no_dns_on_read(offline_dns):
    url = HttpUrl("https://example.com")
    await validate_targets([url])
    offline_dns.side_effect = lambda *a, **kw: [SimpleNamespace(address="127.0.0.1")]
    with pytest.raises(UnsafeTarget):
        await validate_targets([url])
    offline_dns.reset_mock()
    for _ in range(20):
        TaskResponse(
            id=uuid4(),
            url=url,
            headers=None,
            body=None,
            method="GET",
            status="done",
            attempt_count=1,
            max_attempts=3,
            result=None,
            created_at=datetime.now(UTC),
            updated_at=None,
        )
    offline_dns.assert_not_called()


def test_explicit_restrictions(monkeypatch):
    monkeypatch.setattr(settings, "allowed_domains", ["example.com"])
    monkeypatch.setattr(settings, "allowed_ports", [443])
    TaskCreate(url="https://example.com")
    for url in ["http://example.com", "https://sub.example.com", "https://8.8.8.8"]:
        with pytest.raises(ValidationError):
            TaskCreate(url=url)


@pytest.mark.parametrize(
    "args",
    [
        {"body": "a" * (MAX_BODY_BYTES + 1)},
        {"body": "\0"},
        {"headers": {"X": "x" * 16384}},
        {"headers": {"Host": "abc"}},
        {"headers": {"X": "x\r\nfoo"}},
        {"headers": {"X": "a", "x": "b"}},
        {"headers": {str(i): "x" for i in range(33)}},
        {"max_attempts": 0},
        {"max_attempts": 21},
    ],
)
def test_limits(args):
    with pytest.raises(ValidationError):
        TaskCreate(url="https://example.org", **args)
