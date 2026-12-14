"""Guard against monitors that point at internal infrastructure (SSRF).

A hosted monitoring service fetches arbitrary user-supplied URLs from inside
its own network, so by default it refuses targets that resolve to loopback,
private, link-local or otherwise non-public addresses.
"""

import ipaddress
import socket
from urllib.parse import urlsplit


class TargetNotAllowed(ValueError):
    pass


def _is_public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return ip.is_global and not ip.is_multicast


def ensure_public_target(url: str, *, resolve: bool = True) -> None:
    host = urlsplit(url).hostname
    if not host:
        raise TargetNotAllowed("URL has no host")
    if host == "localhost" or host.endswith(".localhost") or host.endswith(".internal"):
        raise TargetNotAllowed(f"host {host!r} is not publicly reachable")

    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None

    if literal is not None:
        if not _is_public(literal):
            raise TargetNotAllowed(f"address {host} is not a public address")
        return

    if not resolve:
        return
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise TargetNotAllowed(f"could not resolve host {host!r}") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not _is_public(ip):
            raise TargetNotAllowed(f"host {host!r} resolves to non-public address {ip}")
