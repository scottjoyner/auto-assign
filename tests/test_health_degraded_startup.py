"""Hermetic regression test for degraded startup: /health must still answer.

The lifespan handler intentionally degrades to ``app.state.assignment_service = None``
when ``build_service()`` raises.  Without a guard, ``/health`` then dereferences
``None`` and returns HTTP 500.  This test drives that exact path with a monkeypatched
builder: no network calls, no Neo4j, no live integration.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from auto_assign import main
from auto_assign.main import app


def test_health_answers_degraded_when_startup_build_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken_build_service(*_args, **_kwargs):
        raise RuntimeError("synthetic startup build failure")

    monkeypatch.setattr(main, "build_service", broken_build_service)

    # The module-level app is shared with other tests; make sure the lifespan
    # really takes the degraded branch instead of reusing a service left behind
    # by a prior fixture.
    if hasattr(app.state, "assignment_service"):
        del app.state.assignment_service
    try:
        with TestClient(app) as client:
            assert app.state.assignment_service is None

            response = client.get("/health")

            assert response.status_code == 200
            payload = response.json()
            assert payload["ok"] is False
            assert payload["status"] == "degraded"
            assert payload["version"]
            assert payload["uptime"] >= 0
            assert set(payload["deps"]) == {"assistx", "router", "cache"}
            for dep in payload["deps"].values():
                assert dep["reachable"] is False
                assert dep["reason"] == "service_unavailable"
            assert payload["scheduler"]["enabled"] is False
            assert payload["scheduler"]["dispatch_enabled"] is False
    finally:
        # Leave the shared app in its pristine state for the rest of the suite.
        if hasattr(app.state, "assignment_service"):
            del app.state.assignment_service
