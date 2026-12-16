"""Offline guard: AI endpoints must point at the local network.

The deployment is air-gapped, so any configured AI/grammar/translation URL is
validated to resolve to a loopback, private, link-local or docker-internal
address. Public internet hosts are rejected unless the administrator sets
AI_ALLOW_EXTERNAL_ENDPOINTS=true in the server environment.
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from django.conf import settings


class EndpointNotAllowed(ValueError):
    pass


def _is_private_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local


def validate_local_endpoint(url: str, resolve: bool = True) -> str:
    if not url:
        return url
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise EndpointNotAllowed("Enter a full URL starting with http:// or https://")
    if settings.AI_ALLOW_EXTERNAL_ENDPOINTS:
        return url
    host = parsed.hostname
    if host in {"localhost"} or _is_private_ip(host):
        return url
    if "." not in host or host.endswith((".local", ".internal", ".lan", ".localdomain", ".svc", ".cluster.local", ".intranet", ".corp")):
        return url  # docker-compose service names and intranet names
    if resolve:
        try:
            infos = socket.getaddrinfo(host, parsed.port or 80, proto=socket.IPPROTO_TCP)
            addresses = {info[4][0] for info in infos}
            if addresses and all(_is_private_ip(a) for a in addresses):
                return url
        except socket.gaierror:
            pass
    raise EndpointNotAllowed(
        "This server is configured for offline operation: AI endpoints must be on the local network "
        "(localhost, a private IP address or a docker service name)."
    )
