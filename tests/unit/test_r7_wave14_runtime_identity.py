"""Wave 14 MAIN: runtime identity pin regression checks.

These checks only hash source files; they never import or execute the native
extension and never invoke a scorer.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from betelgeuze_engine_v2.docking import external_real_scorer_adapter as adapter


ROOT = Path(__file__).resolve().parents[2]


def test_adapter_scorer_source_pin_is_complete_and_matches_source() -> None:
    pin = adapter.EXPECTED_SCORER_SOURCE_SHA256
    assert len(pin) == 64
    assert re.fullmatch(r"[0-9a-f]{64}", pin)
    source = ROOT / "betelgeuze_engine_v2" / "docking" / "scorer_v1.py"
    assert hashlib.sha256(source.read_bytes()).hexdigest() == pin


def test_adapter_static_pin_constants_are_complete_sha256_values() -> None:
    for value in (
        adapter.EXPECTED_NATIVE_EXTENSION_SHA256,
        adapter.EXPECTED_CARGO_LOCK_SHA256,
        adapter.EXPECTED_SCORER_SOURCE_SHA256,
    ):
        assert re.fullmatch(r"[0-9a-f]{64}", value)
