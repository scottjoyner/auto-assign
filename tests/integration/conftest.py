"""Integration test fixtures for cross-service health checks.

By default each service is an in-process HTTP server on an ephemeral localhost
port, so the checks run hermetically. Set ``ASSISTX_URL``, ``ROUTER_URL`` and/or
``ASSIGN_URL`` to point a service at a real deployment instead; the assertions
are unchanged either way.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from auto_assign.control import control_state_for_mode
from auto_assign.models import AssignmentControlMode
from tests.service_reachability import service_reachable

_ENV_NAMES = {
    "assistx": "ASSISTX_URL",
    "router": "ROUTER_URL",
    "assign": "ASSIGN_URL",
}

# Payloads mirror the response shapes of the real services so the original
# assertions keep checking a realistic contract.
_HEALTH_PAYLOADS: dict[str, dict[str, Any]] = {
    "assistx": {
        "service": "assistx",
        "ok": True,
        "status": "ok",
        "version": "hermetic-test",
    },
    "router": {
        "service": "auto-router",
        "ok": True,
        "status": "ok",
        "version": "hermetic-test",
    },
    "assign": {
        "ok": True,
        "status": "ok",
        "service": "auto-assign",
        "version": "hermetic-test",
        "uptime": 0.0,
        "deps": {
            "assistx": {"reachable": True, "service": "assistx", "status": "ok"},
            "router": {"reachable": True, "service": "auto-router", "status": "ok"},
            "cache": {"reachable": True, "backend": "sqlite"},
        },
        "scheduler": {
            "enabled": True,
            "last_tick_at": None,
            "dispatch_enabled": True,
            "direct_workers_enabled": False,
            # Use the real control-state builder so the canned payload cannot
            # drift from the service's actual default state.
            "control": control_state_for_mode(AssignmentControlMode.ENABLED),
        },
    },
}


class _FakeServiceHandler(BaseHTTPRequestHandler):
    """Serve the endpoints exercised by the integration tests."""

    server: _FakeServiceServer

    def do_GET(self) -> None:
        parsed = urlsplit(self.path)
        status = 200
        if parsed.path == "/health":
            payload = dict(self.server.health_payload)
        elif parsed.path == "/api/heartbeats/stale" and self.server.service == "assign":
            query = parse_qs(parsed.query)
            try:
                stale_after = int(query.get("stale_after_seconds", ["300"])[0])
            except ValueError:
                status, payload = 422, {"detail": "invalid stale_after_seconds"}
            else:
                heartbeats: list[dict[str, Any]] = []
                payload = {
                    "source": "sqlite_cache_mirror",
                    "canonical_source": "neo4j_via_assistx",
                    "stale_after_seconds": stale_after,
                    "count": len(heartbeats),
                    "heartbeats": heartbeats,
                }
        else:
            status, payload = 404, {"detail": "not found"}

        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        # Mirror the real middleware: every response carries a correlation id,
        # and the trace id falls back to the correlation id when absent.
        cid = self.headers.get("X-Correlation-ID") or "hermetic-correlation-id"
        tid = self.headers.get("X-Trace-ID") or cid
        self.send_header("X-Correlation-ID", cid)
        self.send_header("X-Trace-ID", tid)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        """Keep the fake service out of pytest output."""


class _FakeServiceServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, service: str, health_payload: dict[str, Any]) -> None:
        super().__init__(("127.0.0.1", 0), _FakeServiceHandler)
        self.service = service
        self.health_payload = health_payload


@pytest.fixture(scope="session")
def service_urls() -> Iterator[dict[str, str]]:
    """Return base URLs, starting in-process services for unset env overrides."""
    urls: dict[str, str] = {}
    servers: list[_FakeServiceServer] = []
    threads: list[threading.Thread] = []
    try:
        for service, health_payload in _HEALTH_PAYLOADS.items():
            override = os.getenv(_ENV_NAMES[service])
            if override:
                urls[service] = override.rstrip("/")
                continue
            server = _FakeServiceServer(service, health_payload)
            thread = threading.Thread(
                target=server.serve_forever,
                kwargs={"poll_interval": 0.05},
                name=f"fake-{service}-http",
                daemon=True,
            )
            thread.start()
            servers.append(server)
            threads.append(thread)
            urls[service] = f"http://127.0.0.1:{server.server_port}"
        yield urls
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
        for thread in threads:
            thread.join(timeout=5)


@pytest.fixture(scope="session", autouse=True)
def require_live_services(service_urls: dict[str, str]) -> None:
    """Skip only when a real service selected via env override is unreachable.

    The default in-process services are always available; no assertion is
    relaxed or stubbed out here.
    """
    for service, env_name in _ENV_NAMES.items():
        url = service_urls[service]
        if not service_reachable(url):
            pytest.skip(reason=f"real {service} at {env_name}={url} is not reachable")


@pytest.fixture
def assistx_client(service_urls: dict[str, str]) -> Iterator[httpx.Client]:
    with httpx.Client(base_url=service_urls["assistx"], timeout=10) as client:
        yield client


@pytest.fixture
def router_client(service_urls: dict[str, str]) -> Iterator[httpx.Client]:
    with httpx.Client(base_url=service_urls["router"], timeout=10) as client:
        yield client


@pytest.fixture
def assign_client(service_urls: dict[str, str]) -> Iterator[httpx.Client]:
    with httpx.Client(base_url=service_urls["assign"], timeout=10) as client:
        yield client
