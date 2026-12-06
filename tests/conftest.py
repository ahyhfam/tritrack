"""Registration fixtures resolve to a synthetic public address, without DNS traffic."""
import socket
import pytest


@pytest.fixture(autouse=True)
def registration_dns(monkeypatch):
    from src import race_manager
    from src.public_http import destinations, validate
    def lookup(host, port, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
    def resolve(url):
        with monkeypatch.context() as patch:
            patch.setattr(socket, "getaddrinfo", lookup)
            destinations(validate(url))
    monkeypatch.setattr(race_manager, "resolve_public", resolve)
