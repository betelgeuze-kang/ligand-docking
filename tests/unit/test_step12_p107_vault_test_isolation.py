"""Step 12 Path A P1-07 regression tests: legacy vault test isolation.

Guarantees:
  1. Pre-sealing `locked_v1` absence guards continue to pass on isolated temporary vault fixtures.
  2. Synthetic read-only post-sealing `locked_v1` fixtures fail closed on pre-sealing guards.
  3. Zero unit tests in `tests/unit/test_step11_*.py` or `tests/unit/test_step12_*.py` directly
     assert `.exists()` against the real personal host path
     `/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1`.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import re
import sys

import pytest

from tests.unit._vault_test_fixtures import (
    make_isolated_pre_sealing_vault,
    synthetic_readonly_post_sealing_vault,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
TESTS_UNIT_DIR = REPO_ROOT / "tests" / "unit"


def _load_benchmark_module(name: str, rel_path: str):
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_stage2_2_leakage_non_sealing_guard_isolated_pre_and_post_sealing(tmp_path: Path) -> None:
    mod = _load_benchmark_module(
        "_p107_stage2_2_leakage",
        "benchmarks/docking_search_v2/step11_stage2_2_leakage_and_attribution.py",
    )
    pre_vault = make_isolated_pre_sealing_vault(tmp_path)
    guard = mod.verify_non_sealing_guard(pre_vault)
    assert guard["locked_v1_exists"] is False
    assert guard["vault_sealed"] is False

    with synthetic_readonly_post_sealing_vault(tmp_path) as (post_vault, locked):
        assert locked.is_dir()
        assert (locked / "LOCK1_SEALED_MANIFEST.sha256").is_file()
        with pytest.raises(RuntimeError, match="locked_v1"):
            mod.verify_non_sealing_guard(post_vault)


def test_stage2_p4_corpus_non_sealing_guard_isolated_pre_and_post_sealing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = _load_benchmark_module(
        "_p107_stage2_p4_corpus",
        "benchmarks/docking_search_v2/step11_stage2_p4_corpus_audit.py",
    )
    pre_vault = make_isolated_pre_sealing_vault(tmp_path)
    monkeypatch.setattr(mod, "VAULT_ROOT", pre_vault)
    guard = mod.verify_non_sealing_guard()
    assert guard["locked_v1_exists"] is False
    assert guard["vault_sealed"] is False

    with synthetic_readonly_post_sealing_vault(tmp_path) as (post_vault, _):
        monkeypatch.setattr(mod, "VAULT_ROOT", post_vault)
        with pytest.raises(RuntimeError, match="locked_v1"):
            mod.verify_non_sealing_guard()


def test_stage1_4_diversity_non_sealing_guard_isolated_pre_and_post_sealing(tmp_path: Path) -> None:
    mod = _load_benchmark_module(
        "_p107_stage1_4_div",
        "benchmarks/docking_search_v2/step11_stage1_4_g6_diversity_audit.py",
    )
    pre_vault = make_isolated_pre_sealing_vault(tmp_path)
    guard = mod.verify_non_sealing_guard(pre_vault, action_records=[])
    assert guard["locked_v1_exists"] is False
    assert guard["vault_sealed"] is False

    with synthetic_readonly_post_sealing_vault(tmp_path) as (post_vault, _):
        with pytest.raises(RuntimeError):
            mod.verify_non_sealing_guard(post_vault, action_records=[])


def test_zero_unit_tests_assert_live_host_locked_v1_existence() -> None:
    """Static regression gate: no Step 11/12 unit test may probe the live host locked_v1 path."""
    forbidden_patterns = (
        re.compile(r'assert\s+not\s+\(\s*(?:VAULT|VAULT_ROOT|m\.DEFAULT_VAULT_ROOT)\s*/\s*["\']locked_v1["\']\s*\)\.exists\(\)'),
        re.compile(r'assert\s+\(\s*(?:vault|VAULT|VAULT_ROOT|m\.DEFAULT_VAULT_ROOT)\s*/\s*["\']locked_v1["\']\s*\)\.exists\(\)\s+is\s+False'),
        re.compile(r'assert\s+not\s+LOCKED_V1\.exists\(\)'),
    )
    violations: list[str] = []
    for tf in sorted(TESTS_UNIT_DIR.glob("test_step1[12]_*.py")):
        if tf.name == Path(__file__).name:
            continue
        for ln_no, line in enumerate(tf.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            for pat in forbidden_patterns:
                if pat.search(line):
                    violations.append(f"{tf.name}:{ln_no}: {stripped}")
    assert violations == [], f"Live host locked_v1 assertions found: {violations}"
