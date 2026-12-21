"""Validation for configurable API base URLs."""
from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit, urlunsplit


HTTPS_REQUIRED_MESSAGE = (
    "HTTPS is required for remote API endpoints. HTTP is permitted only for localhost or loopback addresses."
)
INVALID_URL_MESSAGE = "API base URL must be a valid HTTP or HTTPS URL without embedded credentials."


def validate_base_url(value: str) -> str:
    """Validate and normalize a base URL before a client can attach credentials."""
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(INVALID_URL_MESSAGE)
    try:
        parts = urlsplit(value)
        hostname = parts.hostname
        port = parts.port
    except ValueError:
        raise ValueError(INVALID_URL_MESSAGE) from None

    if (parts.scheme.lower() not in {"http", "https"} or not parts.netloc
            or not hostname or parts.username is not None or parts.password is not None
            or parts.query or parts.fragment):
        raise ValueError(INVALID_URL_MESSAGE)

    if parts.scheme.lower() == "http":
        host = hostname.rstrip(".").lower()
        is_loopback = host == "localhost"
        if not is_loopback:
            try:
                address = ipaddress.ip_address(host)
                is_loopback = address.is_loopback or (
                    isinstance(address, ipaddress.IPv6Address)
                    and address.ipv4_mapped is not None
                    and address.ipv4_mapped.is_loopback
                )
            except ValueError:
                is_loopback = False
        if not is_loopback:
            raise ValueError(HTTPS_REQUIRED_MESSAGE)

    # urlsplit validates ports above; preserve IPv6 brackets and any configured path.
    netloc = parts.netloc.lower()
    return urlunsplit((parts.scheme.lower(), netloc, parts.path.rstrip("/"), "", ""))
