"""Unit-test environment adjustments for historical R7 suites.

Wave 5-7 SF-1 entry/worker suites exercise production-path behavior using
pytest's temporary directory as their ledger root.  Wave 17 classifies ledger
roots under the system temporary directory as synthetic and therefore rejects
them before claim in strict production mode.  Keep those historical test bodies
unchanged and give them a production-classified temporary boundary plus one
isolated durable binding-store namespace per test.
"""

from __future__ import annotations

import tempfile

import pytest

_LEGACY_PRODUCTION_PATH_TESTS = frozenset(
    {
        "test_r7_sf_wave5_entry.py",
        "test_r7_independent_wave6_contract.py",
        "test_r7_independent_wave6_integration.py",
        "test_r7_sf_wave7_worker.py",
    }
)


@pytest.fixture(autouse=True)
def _legacy_production_binding_store(request, monkeypatch):
    if request.path.name not in _LEGACY_PRODUCTION_PATH_TESTS:
        return
    tmp_path = request.getfixturevalue("tmp_path")
    boundary = tmp_path / "not-a-temp-root"
    boundary.mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(boundary))
    monkeypatch.setenv(
        "BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY",
        str(tmp_path / "binding-registry"),
    )
