
import ipaddress

import dns.resolver
from pydantic import HttpUrl

from services.logger import logger


def check_if_ip(ip: str | None) -> bool:
    if ip is None:
        return False
    try:
        ipaddress.ip_address(ip)
        return True
    except ValueError:
        return False


def check_if_public_ip(ip: str | None) -> bool:
    if ip is None:
        return False
    try:
        ip_obj = ipaddress.ip_address(ip)
        return ip_obj.is_global
    except ValueError:
        return False


def validate_public_ip(value: HttpUrl) -> bool:
    host = value.host

    if check_if_ip(host):
        return check_if_public_ip(host)

    try:
        answers = dns.resolver.resolve(host, 'A')
        for answer in answers:
            ip_str = str(answer)
            if not check_if_public_ip(ip_str):
                return False
        return True
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return False
    except Exception as e: # noqa: BLE001
        logger.error(e)
        return False


def validate_for_field(value: HttpUrl) -> HttpUrl:
    ok = validate_public_ip(value)
    if ok:
        return value
    else:
        raise ValueError("Local/private IPs are not allowed")