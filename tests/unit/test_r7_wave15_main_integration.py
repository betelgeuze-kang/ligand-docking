"""Wave 15 MAIN integration regression: cross-parent approval replay is closed."""

from __future__ import annotations

from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    ApprovalMismatchError,
    run_approved_sf1_scoring,
)
from tests.unit.r7_sf_wave5_fixtures import (
    FakeResourceMonitor,
    fixed_clock,
    make_execution_approval,
    make_request,
    mock_scorer,
)


def test_same_approval_rejected_across_unrelated_ledger_parents(
    tmp_path: Path,
) -> None:
    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)

    first_scorer, first_calls = mock_scorer()
    first = run_approved_sf1_scoring(
        request,
        approval,
        ledger_root=tmp_path / "parent-a" / "ledger",
        scorer_factory=lambda _request: first_scorer,
        clock=fixed_clock,
        resource_monitor=FakeResourceMonitor(),
    )
    assert len(first_calls) == 4
    assert first.summary["scored"] == 4

    second_scorer, second_calls = mock_scorer()
    seen: list[object] = []
    monitor = FakeResourceMonitor()

    def second_factory(value):
        seen.append(value)
        return second_scorer

    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "parent-b" / "ledger",
            scorer_factory=second_factory,
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert info.value.code == "APPROVAL_LEDGER_MISMATCH"
    assert seen == []
    assert second_calls == []
    assert monitor.started == 0
    assert not (tmp_path / "parent-b" / "ledger").exists()
