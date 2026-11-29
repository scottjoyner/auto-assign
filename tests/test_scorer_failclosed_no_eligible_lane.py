"""Hermetic pins for the scorer's "no eligible lane" fail-closed contract.

No network, database, env mutation, or service startup. These tests exercise only
the pure in-memory scorer: when every candidate lane is skipped (or none is
offered), the scorer must return BLOCKED -- never a RECOMMENDED decision with an
empty or fabricated lane. That is the fail-closed guarantee the dispatch path
relies on: absence of an eligible lane is not permission to route work.
"""

from auto_assign.models import AssignmentCandidate, AssignmentStatus, Lane, RouterSnapshot
from auto_assign.scorer import AssignmentScorer
from auto_assign.settings import Settings


def _scorer() -> AssignmentScorer:
    return AssignmentScorer(Settings())


def test_empty_allowed_lanes_fails_closed() -> None:
    scorer = _scorer()
    candidate = AssignmentCandidate(task_id="ASS-no-lanes", allowed_lanes=[])
    router = RouterSnapshot(reachable=True)

    decision = scorer.score(candidate, router)

    assert decision.status == AssignmentStatus.BLOCKED
    assert decision.selected_lane == Lane.BLOCKED
    assert decision.score == 0.0
    assert decision.cache_only is True
    assert decision.reasons == ["no eligible lane available"]
    assert decision.skipped_lanes == []


def test_all_cloud_lanes_skipped_fails_closed_when_router_unreachable() -> None:
    scorer = _scorer()
    candidate = AssignmentCandidate(
        task_id="ASS-cloud-only",
        allowed_lanes=[Lane.ROUTER_MODEL, Lane.FREE_API],
    )
    router = RouterSnapshot(reachable=False)

    decision = scorer.score(candidate, router)

    assert decision.status == AssignmentStatus.BLOCKED
    assert decision.selected_lane == Lane.BLOCKED
    assert decision.score == 0.0
    assert decision.cache_only is True
    assert decision.reasons == ["no eligible lane available"]
    assert {skip.reason_code for skip in decision.skipped_lanes} == {"router_unavailable"}
