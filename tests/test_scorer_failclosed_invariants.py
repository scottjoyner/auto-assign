"""Hermetic, no-I/O pins for pure scorer invariants.

These tests exercise only in-memory helpers: no network, no database, no env
mutation, and no service startup. They document fail-closed behavior that the
dispatch path relies on: a canonical AssistX/Neo4j terminal or active state must
block a recommendation regardless of letter-case, and the decision idempotency
key must be a stable, status-scoped function of its inputs.
"""

from auto_assign.events import EventType
from auto_assign.models import AssignmentCandidate, AssignmentStatus, Lane, RouterSnapshot
from auto_assign.scorer import AssignmentScorer
from auto_assign.settings import Settings


def _scorer() -> AssignmentScorer:
    return AssignmentScorer(Settings())


def _candidate() -> AssignmentCandidate:
    return AssignmentCandidate(task_id="ASS-failclosed", allowed_lanes=[Lane.ROUTER_MODEL])


def test_canonical_terminal_status_blocks_regardless_of_letter_case() -> None:
    scorer = _scorer()
    candidate = _candidate()
    router = RouterSnapshot(reachable=True)

    for raw_status in ("DONE", "Complete", "CANCELLED"):
        decision = scorer.score(candidate, router, canonical_status=raw_status)
        assert decision.status == AssignmentStatus.BLOCKED
        assert decision.selected_lane == Lane.BLOCKED
        assert decision.cache_only is True
        assert decision.canonical_status == raw_status


def test_canonical_active_status_blocks_duplicate_regardless_of_letter_case() -> None:
    scorer = _scorer()
    candidate = _candidate()
    router = RouterSnapshot(reachable=True)

    for raw_status in ("RUNNING", "Claimed", "DISPATCHED"):
        decision = scorer.score(candidate, router, canonical_status=raw_status)
        assert decision.status == AssignmentStatus.BLOCKED
        assert decision.selected_lane == Lane.BLOCKED
        assert any(
            skip.reason_code == "duplicate_active_assignment" for skip in decision.skipped_lanes
        )


def test_decision_idempotency_key_is_deterministic_and_status_scoped() -> None:
    scorer = _scorer()

    key = scorer.decision_idempotency_key("ASS-key", "ready", "done")

    assert key == scorer.decision_idempotency_key("ASS-key", "ready", "done")
    assert key.startswith(f"{EventType.ASSIGNMENT_DECISION}:")
    assert "ASS-key" in key
    assert key.endswith(":done")
    assert key != scorer.decision_idempotency_key("ASS-key", "ready", "running")
    assert scorer.decision_idempotency_key("ASS-key") == scorer.decision_idempotency_key(
        "ASS-key", "ready", None
    )
