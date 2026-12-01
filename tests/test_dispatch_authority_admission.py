import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from auto_assign.service import AssignmentService


def service(mode=True, reachable=True, enabled=True):
    s = object.__new__(AssignmentService)
    s.settings = SimpleNamespace(dispatch_enabled=enabled, dispatch_concurrency=1)
    s._control = Mock(return_value={"dispatch_allowed": mode})
    s.assistx = SimpleNamespace(
        health=AsyncMock(return_value={"reachable": reachable}),
        get_ready_tasks=AsyncMock(return_value=[]),
        create_task=AsyncMock(),
        enqueue_task=AsyncMock(),
    )
    s.cache = SimpleNamespace(list_assignments=Mock(return_value=[]))
    return s


@pytest.mark.parametrize("method", ["dispatch_tasks", "drain_ready_backlog"])
@pytest.mark.parametrize(
    "mode,reachable,reason",
    [
        (False, True, "assignment_control_blocked"),
        (True, False, "canonical_backend_unavailable"),
        (None, True, "assignment_control_blocked"),
    ],
)
def test_admission_blocks_before_work_lookup(method, mode, reachable, reason):
    s = service(mode, reachable)
    r = asyncio.run(getattr(s, method)(dry_run=False))
    assert r.get("dispatch_hold") == reason
    s.cache.list_assignments.assert_not_called()
    s.assistx.get_ready_tasks.assert_not_awaited()
    s.assistx.create_task.assert_not_awaited()
    s.assistx.enqueue_task.assert_not_awaited()


@pytest.mark.parametrize("method", ["dispatch_tasks", "drain_ready_backlog"])
def test_health_exception_fails_closed(method):
    s = service()
    s.assistx.health.side_effect = RuntimeError("synthetic")
    r = asyncio.run(getattr(s, method)(dry_run=False))
    assert r.get("dispatch_hold") == "dispatch_admission_unverified"
    s.assistx.create_task.assert_not_awaited()
    s.assistx.enqueue_task.assert_not_awaited()


@pytest.mark.parametrize("method", ["dispatch_tasks", "drain_ready_backlog"])
def test_healthy_allows_lookup(method):
    s = service()
    r = asyncio.run(getattr(s, method)(dry_run=False))
    assert "dispatch_hold" not in r
    if method == "dispatch_tasks":
        s.cache.list_assignments.assert_called_once()
    else:
        s.assistx.get_ready_tasks.assert_awaited_once()


@pytest.mark.parametrize("method", ["dispatch_tasks", "drain_ready_backlog"])
def test_dry_run_keeps_observation_path(method):
    s = service(False, False)
    r = asyncio.run(getattr(s, method)(dry_run=True))
    assert r["dry_run"] is True
    s.assistx.health.assert_not_awaited()
    s.assistx.create_task.assert_not_awaited()
    s.assistx.enqueue_task.assert_not_awaited()


def test_dispatch_tasks_disabled():
    s = service(enabled=False)
    r = asyncio.run(s.dispatch_tasks(dry_run=False))
    assert r.get("dispatch_hold") == "dispatch_disabled"
    s.cache.list_assignments.assert_not_called()
