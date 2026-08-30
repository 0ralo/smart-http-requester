from unittest.mock import MagicMock, patch

import pytest
from pydantic import BaseModel, HttpUrl, ValidationError

from core.task import check_if_ip, check_if_public_ip, validate_public_ip
from schemas.task import SafeHttpUrl

# ===== ТЕСТЫ ДЛЯ ВСПОМОГАТЕЛЬНЫХ ФУНКЦИЙ =====


class TestHelperFunctions:
    @pytest.mark.parametrize(
        "ip,expected",
        [
            ("8.8.8.8", True),
            ("1.1.1.1", True),
            ("192.168.1.1", False),
            ("127.0.0.1", False),  # Loopback
            ("10.0.0.1", False),
            ("172.16.0.1", False),
            ("::1", False),  # IPv6 loopback
            ("2001:4860:4860::8888", True),
            (None, False),
            ("not-an-ip", False),
        ],
    )
    def test_check_if_public_ip(self, ip, expected):
        assert check_if_public_ip(ip) == expected

    @pytest.mark.parametrize(
        "ip,expected",
        [
            ("8.8.8.8", True),
            ("192.168.1.1", True),
            ("::1", True),
            ("not-an-ip", False),
            (None, False),
        ],
    )
    def test_check_if_ip(self, ip, expected):
        assert check_if_ip(ip) == expected


class TestValidatePublicIp:
    @pytest.mark.parametrize(
        "host",
        [
            "8.8.8.8",
            "1.1.1.1",
        ],
    )
    def test_public_ip_returns_true(self, host):
        value = HttpUrl(f"http://{host}")
        assert validate_public_ip(value) is True

    @pytest.mark.parametrize(
        "host",
        [
            "127.0.0.1",
            "192.168.1.1",
            "10.0.0.1",
        ],
    )
    def test_private_ip_returns_false(self, host):
        value = HttpUrl(f"http://{host}")
        assert validate_public_ip(value) is False

    @patch("core.task.dns")
    def test_public_domain_returns_true(self, mock_resolve):
        mock_resolve.return_value = [
            MagicMock(address="8.8.8.8"),
        ]
        value = HttpUrl("https://google.com")
        assert validate_public_ip(value) is True

    @patch("dns.resolver.resolve")
    def test_domain_with_private_ip_returns_false(self, mock_resolve):
        mock_resolve.return_value = ["192.168.1.1"]
        value = HttpUrl("http://internal.example.com")
        assert validate_public_ip(value) is False

    @patch("dns.resolver.resolve")
    def test_domain_with_mixed_ips_returns_false(self, mock_resolve):
        mock_resolve.return_value = [
            "8.8.8.8",  # Публичный
            "192.168.1.1",  # Приватный
        ]
        value = HttpUrl("http://example.com")
        assert validate_public_ip(value) is False


class SSRFSecurity(BaseModel):
    url: SafeHttpUrl


class TestSSRFSecurity:
    @pytest.mark.parametrize(
        "url",
        [
            "https://google.com",
            "http://8.8.8.8",
            "https://1.1.1.1",
            "http://example.org:8080",
            "https://google.com/path?query=1",
        ],
    )
    def test_public_urls_pass(self, url):
        model = SSRFSecurity(url=url)
        assert str(model.url).rstrip("/") == url.rstrip("/")
        if hasattr(model.url, "host"):
            assert model.url.host in url

    @pytest.mark.parametrize(
        "url",
        [
            "http://127.0.0.1",
            "http://localhost",
            "http://localhost:8080",
            "http://192.168.1.1",
            "http://10.0.0.1",
            "http://172.16.0.1",
            "http://[::1]",
        ],
    )
    def test_private_urls_blocked(self, url):
        with pytest.raises(ValidationError) as exc_info:
            SSRFSecurity(url=url)
        assert "Local/private IPs are not allowed" in str(exc_info.value)

    def test_invalid_url_raises_error(self):
        with pytest.raises(ValidationError):
            SSRFSecurity(url="not-a-url")

    @patch("dns.resolver.resolve")
    def test_domain_with_private_ip_blocked(self, mock_resolve):
        mock_resolve.return_value = [
            "192.168.1.1",
        ]
        with pytest.raises(ValidationError) as exc_info:
            SSRFSecurity(url="http://internal.example.com")
        assert "Local/private IPs are not allowed" in str(exc_info.value)

    @patch("dns.resolver")
    def test_domain_with_public_ip_passes(self, mock_resolve):
        mock_resolve.return_value = [
            "8.8.8.8",
        ]
        model = SSRFSecurity(url="http://example.com")
        assert model.url.host == "example.com"


class TestSSRFProtection:
    @patch("dns.resolver.resolve")
    def test_sslip_io_attack_prevention(self, mock_resolve):
        mock_resolve.return_value = [
            "192.168.1.1",
        ]
        with pytest.raises(ValidationError):
            SSRFSecurity(url="http://192-168-1-1.sslip.io")

    @patch("core.task.dns")
    def test_dns_rebinding_attack_mitigation(self, mock_resolve):
        mock_resolve.return_value = [MagicMock(address="8.8.8.8")]

        model = SSRFSecurity(url="http://attack.example.com")
        assert model.url.host == "attack.example.com"
