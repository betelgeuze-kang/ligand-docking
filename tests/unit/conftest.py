"""Materialize the two immutable Step 11 inputs only for Stage 2.5 tests."""

from pathlib import Path

import pytest


@pytest.fixture(scope="session", autouse=True)
def step11_w2_tables(request):
    if any(item.path.name.startswith("test_step11_stage2_5") for item in request.session.items):
        from benchmarks.docking_search_v2.step11_w2_archive import restore_tables

        restore_tables(Path(__file__).resolve().parents[2])
