import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from auto_assign.service import AssignmentService


def svc(lane=None, ready=None):
    s = object.__new__(AssignmentService)
    s.settings = SimpleNamespace(dispatch_enabled=True, dispatch_concurrency=1)
    s._control = Mock(return_value={"dispatch_allowed": True})
    s.assistx = SimpleNamespace(
        health=AsyncMock(return_value={"reachable": True}),
        get_ready_tasks=AsyncMock(return_value=ready or []),
        create_task=AsyncMock(return_value={"created": True}),
        enqueue_task=AsyncMock(return_value={"enqueued": True}),
    )
    s.cache = SimpleNamespace(
        list_assignments=Mock(
            return_value=[
                {
                    "task_id": "synthetic-task",
                    "status": "recommended",
                    "selected_lane": lane,
                    "payload": {"runbook": "synthetic"},
                }
            ]
        )
    )
    return s


@pytest.mark.parametrize("lane", ["router_model", "free_api"])
def test_llm_materialized_but_not_rq_enqueued(lane):
    s = svc(lane)
    r = asyncio.run(s.dispatch_tasks(dry_run=False))
    assert r["created"] == 1
    assert s.assistx.create_task.await_args.kwargs["required_capabilities"] == ["llm"]
    s.assistx.enqueue_task.assert_not_awaited()


def test_script_materialized_and_enqueued():
    s = svc("local_only")
    r = asyncio.run(s.dispatch_tasks(dry_run=False))
    assert r["created"] == 1
    s.assistx.enqueue_task.assert_awaited_once()


@pytest.mark.parametrize("lane", [None, "blocked", "unknown"])
def test_unknown_lane_no_creation(lane):
    s = svc(lane)
    asyncio.run(s.dispatch_tasks(dry_run=False))
    s.assistx.create_task.assert_not_awaited()
    s.assistx.enqueue_task.assert_not_awaited()


@pytest.mark.parametrize(
    "caps",
    [
        None,
        [],
        "garbage",
        {"script": True},
        ["LLM"],
        ["script", "llm"],
        ["other"],
        ["script", "other"],
    ],
)
def test_backlog_unknown_or_non_script_not_enqueued(caps):
    s = svc(ready=[{"id": "synthetic-task", "required_capabilities": caps}])
    r = asyncio.run(s.drain_ready_backlog(dry_run=False))
    assert r["skipped"] == 1
    s.assistx.enqueue_task.assert_not_awaited()


@pytest.mark.parametrize("caps", [["script"], '["script"]'])
def test_backlog_script_enqueued(caps):
    s = svc(ready=[{"id": "synthetic-task", "required_capabilities": caps}])
    r = asyncio.run(s.drain_ready_backlog(dry_run=False))
    assert r["enqueued"] == 1
    s.assistx.enqueue_task.assert_awaited_once()
