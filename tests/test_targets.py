import socket

import pytest

from app.services.targets import TargetNotAllowed, ensure_public_target


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8000/",
        "http://api.localhost/",
        "http://127.0.0.1/",
        "http://10.0.0.5/",
        "http://192.168.1.1/admin",
        "http://169.254.169.254/latest/meta-data/",  # cloud metadata endpoint
        "http://[::1]/",
        "http://db.internal/",
    ],
)
def test_blocks_non_public_targets(url):
    with pytest.raises(TargetNotAllowed):
        ensure_public_target(url, resolve=False)


def test_allows_public_ip_literal():
    ensure_public_target("https://1.1.1.1/", resolve=False)


def test_blocks_hostname_resolving_to_private_address(monkeypatch):
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda host, port: [(None, None, None, "", ("10.1.2.3", 0))]
    )
    with pytest.raises(TargetNotAllowed, match="non-public"):
        ensure_public_target("https://sneaky.example.com/")


def test_allows_hostname_resolving_to_public_address(monkeypatch):
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda host, port: [(None, None, None, "", ("93.184.215.14", 0))]
    )
    ensure_public_target("https://example.com/")
