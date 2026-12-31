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
    patch_hardcoded_locked_v1_path,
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


def test_stage2_5_pocket_audit_non_sealing_guard_isolated_pre_and_post_sealing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = _load_benchmark_module(
        "_p203_stage2_5_w2_pocket",
        "benchmarks/docking_search_v2/step11_stage2_5_w2_pocket_audit.py",
    )
    pre_vault = make_isolated_pre_sealing_vault(tmp_path)
    patch_hardcoded_locked_v1_path(monkeypatch, mod, pre_vault / "locked_v1")
    guard = mod.non_sealing_guard()
    assert guard["locked_v1_exists"] is False
    assert guard["vault_sealed"] is False

    with synthetic_readonly_post_sealing_vault(tmp_path) as (_, locked):
        patch_hardcoded_locked_v1_path(monkeypatch, mod, locked)
        with pytest.raises(mod.AuditError, match="locked_v1"):
            mod.non_sealing_guard()


def test_zero_unit_tests_assert_live_host_locked_v1_existence() -> None:
    """Static regression gate: no Step 11/12 unit test may probe the live host locked_v1 path
    directly, via module alias attributes (e.g. `audit.LOCAL_LOCKED_V1`), via zero-arg default
    calls to `verify_non_sealing_guard()`, or inside subprocess code strings.
    """
    direct_forbidden_patterns = (
        (
            "HOST_VAULT_LOCKED_V1_PROBE",
            re.compile(
                r'\(\s*(?:[A-Za-z_][A-Za-z0-9_]*\.)?(?:vault|VAULT|VAULT_ROOT|DEFAULT_VAULT_ROOT|LOCAL_VAULT_ROOT)\s*/\s*["\']locked_v1["\']\s*\)\s*\.\s*(?:exists|is_dir|is_file|stat)\s*\('
            ),
        ),
        (
            "HOST_LOCKED_V1_CONST_PROBE",
            re.compile(
                r'(?:[A-Za-z_][A-Za-z0-9_]*\.)?(?:LOCAL_)?LOCKED_V1\s*\.\s*(?:exists|is_dir|is_file|stat)\s*\('
            ),
        ),
        (
            "HOST_VAULT_PASSED_TO_GUARD",
            re.compile(
                r'verify_non_sealing_guard\([^)]*(?:VAULT_ROOT|DEFAULT_VAULT_ROOT|LOCAL_VAULT_ROOT)\b'
            ),
        ),
    )
    zero_arg_guard_re = re.compile(r'verify_non_sealing_guard\(\s*\)')
    bare_non_sealing_guard_re = re.compile(r'(?<!verify_)non_sealing_guard\(\s*\)')
    violations: list[str] = []
    for tf in sorted(TESTS_UNIT_DIR.glob("test_step1[12]_*.py")):
        if tf.name == Path(__file__).name:
            continue
        lines = tf.read_text(encoding="utf-8").splitlines()
        for ln_no, line in enumerate(lines, 1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            for tag, pat in direct_forbidden_patterns:
                if pat.search(line):
                    violations.append(f"{tf.name}:{ln_no} [{tag}]: {stripped}")
            # Zero-arg verify_non_sealing_guard() is ONLY permitted when preceded within 5 lines
            # by an explicit monkeypatch.setattr(..., "VAULT_ROOT", ...) redirecting to a tmp fixture
            if zero_arg_guard_re.search(line):
                window = "\n".join(lines[max(0, ln_no - 6) : ln_no])
                if 'monkeypatch.setattr(' not in window or '"VAULT_ROOT"' not in window:
                    violations.append(
                        f"{tf.name}:{ln_no} [ZERO_ARG_GUARD_WITHOUT_MONKEYPATCH]: {stripped}"
                    )
            # Bare non_sealing_guard() calls (Stage 2.5.x) must redirect hardcoded host locked_v1
            if bare_non_sealing_guard_re.search(line) and not stripped.startswith("def "):
                window = "\n".join(lines[max(0, ln_no - 10) : ln_no])
                if (
                    "patch_hardcoded_locked_v1_path" not in window
                    and "subprocess_locked_v1_redirect_snippet" not in window
                    and "{redirect}" not in window
                ):
                    violations.append(
                        f"{tf.name}:{ln_no} [BARE_NON_SEALING_GUARD_WITHOUT_REDIRECT]: {stripped}"
                    )
    assert violations == [], f"Live host locked_v1 probes found: {violations}"
