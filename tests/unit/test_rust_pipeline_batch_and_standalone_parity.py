"""Standalone/parity tests for Step 13-14-W3 pipeline batch kernels.

The tests pass with or without the freshly built native extension: when the
native symbols are absent (or disabled) every wrapper must transparently use
the lossless Python reference implementation.
"""

from __future__ import annotations

import hashlib
import os
import runpy
from pathlib import Path

import numpy as np
import pytest

from betelgeuze_engine.product.runners import htvs_pipeline as hp
from betelgeuze_engine_v2.docking import pipeline as p

ENV_VARS = (
    *p._PIPELINE_RUST_ENV_VARS,
    "BETELGEUZE_DISABLE_RUST",
)
ATOL = 1.0e-12
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _restore_env():
    saved = {name: os.environ.get(name) for name in ENV_VARS}
    for name in ENV_VARS:
        os.environ.pop(name, None)
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def test_optional_ai_md_import_guard_fallback(tmp_path: Path) -> None:
    assert callable(hp.parse_finite_json_float)
    assert hp.parse_finite_json_float("1.25") == 1.25
    with pytest.raises(ValueError, match="non-finite"):
        hp.parse_finite_json_float("1e400")
    invalid = tmp_path / "overflow.json"
    invalid.write_text('{"x": 1e400}', encoding="utf-8")
    assert hp._read_json_with_sha256(str(invalid)) == ({}, "")
    valid = tmp_path / "valid.json"
    valid.write_text('{"x": 1.5}', encoding="utf-8")
    payload, digest = hp._read_json_with_sha256(str(valid))
    assert payload == {"x": 1.5}
    assert digest == hashlib.sha256(valid.read_bytes()).hexdigest()


def test_native_toggle_and_missing_symbol_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    names = (
        "pipeline_batch_filter_eligible",
        "pipeline_batch_combine_score_terms",
        "pipeline_batch_deduplicate_rank",
        "pipeline_batch_rank_eligible",
    )
    for env_name in p._PIPELINE_RUST_ENV_VARS:
        monkeypatch.setenv(env_name, "1")
        for name in names:
            assert p._native_pipeline_function(name) is None
        monkeypatch.delenv(env_name, raising=False)
    monkeypatch.setattr(
        p.importlib,
        "import_module",
        lambda name: (_ for _ in ()).throw(ImportError(name)),
    )
    for name in names:
        assert p._native_pipeline_function(name) is None
    assert p._pipeline_batch_filter_eligible([1, 1, 0], [1, 0, 1]) == [0]
    combined = p._pipeline_batch_combine_score_terms(
        np.asarray([[1.0, 2.0], [3.0, 4.0]], dtype=np.float64)
    )
    assert np.allclose(combined, np.asarray([3.0, 7.0]), atol=ATOL, rtol=0.0)


def test_batch_filter_eligible_parity() -> None:
    for success, eligible in (
        ([1, 1, 1, 0, 0], [1, 0, 1, 1, 0]),
        ([0, 0, 0], [1, 1, 1]),
        ([], []),
        ([1] * 33, [0, 1] * 16 + [1]),
    ):
        expected = p._pipeline_filter_eligible_python(success, eligible)
        observed = p._pipeline_batch_filter_eligible(success, eligible)
        assert observed == expected
        os.environ["BETELGEUZE_DISABLE_RUST_PIPELINE"] = "1"
        assert p._pipeline_batch_filter_eligible(success, eligible) == expected
        os.environ.pop("BETELGEUZE_DISABLE_RUST_PIPELINE")
    with pytest.raises(ValueError, match="lengths mismatch"):
        p._pipeline_batch_filter_eligible([1, 0], [1])


@pytest.mark.parametrize("rows,cols", [(0, 8), (1, 8), (17, 8), (5, 3)])
def test_batch_combine_score_terms_parity(rows: int, cols: int) -> None:
    rng = np.random.default_rng(1314 + rows + cols)
    terms = rng.normal(size=(rows, cols)).astype(np.float64)
    expected = p._pipeline_combine_score_terms_python(terms)
    observed = p._pipeline_batch_combine_score_terms(terms)
    np.testing.assert_allclose(observed, expected, atol=ATOL, rtol=0.0)
    os.environ["BETELGEUZE_DISABLE_RUST_PIPELINE"] = "1"
    fallback = p._pipeline_batch_combine_score_terms(terms)
    os.environ.pop("BETELGEUZE_DISABLE_RUST_PIPELINE")
    np.testing.assert_allclose(fallback, expected, atol=ATOL, rtol=0.0)
    # Explicit sequential summation boundary (order-sensitive magnitudes).
    boundary = np.asarray([[1.0e16, 1.0, -1.0e16]], dtype=np.float64)
    if cols == 3:
        np.testing.assert_allclose(
            p._pipeline_batch_combine_score_terms(boundary),
            p._pipeline_combine_score_terms_python(boundary),
            atol=ATOL,
            rtol=0.0,
        )
    for disabled in (False, True):
        os.environ["BETELGEUZE_DISABLE_RUST_PIPELINE"] = (
            "1" if disabled else "0"
        )
        with pytest.raises(ValueError, match="finite"):
            p._pipeline_batch_combine_score_terms(
                np.asarray([[float("nan"), 1.0]], dtype=np.float64)
            )
    os.environ.pop("BETELGEUZE_DISABLE_RUST_PIPELINE")
    with pytest.raises(ValueError, match="shape"):
        p._pipeline_batch_combine_score_terms(np.asarray([1.0], dtype=np.float64))


@pytest.mark.parametrize("lower_better", [True, False])
@pytest.mark.parametrize("top_k", [0, 1, 3, 100])
def test_batch_deduplicate_rank_parity(lower_better: bool, top_k: int) -> None:
    rng = np.random.default_rng(77 + int(lower_better) + top_k)
    main_scores = rng.normal(size=12)
    # Introduce exact score ties and duplicate candidate IDs, including a
    # better-scoring later duplicate that must win the dedup.
    main_scores[3] = main_scores[1]
    ids = [f"c{index % 9}" for index in range(12)]
    ids[7] = ids[1]
    if lower_better:
        main_scores[7] = main_scores[1] - 0.5
    else:
        main_scores[7] = main_scores[1] + 0.5
    indices = np.arange(12, dtype=np.int64)
    expected = p._pipeline_deduplicate_rank_python(
        main_scores,
        indices,
        ids,
        lower_better=lower_better,
        top_k=top_k,
    )
    observed = p._pipeline_batch_deduplicate_rank(
        main_scores,
        indices,
        ids,
        lower_better=lower_better,
        top_k=top_k,
    )
    assert observed == expected
    os.environ["BETELGEUZE_DISABLE_RUST_PIPELINE"] = "1"
    assert (
        p._pipeline_batch_deduplicate_rank(
            main_scores,
            indices,
            ids,
            lower_better=lower_better,
            top_k=top_k,
        )
        == expected
    )
    os.environ.pop("BETELGEUZE_DISABLE_RUST_PIPELINE")
    assert len(observed[0]) == len(set(obs for obs in observed[0]))
    assert sorted(observed[0] + observed[2]) == list(range(12))
    # Empty input.
    empty = p._pipeline_batch_deduplicate_rank(
        np.zeros(0, dtype=np.float64),
        np.zeros(0, dtype=np.int64),
        [],
        lower_better=lower_better,
        top_k=top_k,
    )
    assert empty == ([], [], [], 0)


@pytest.mark.parametrize("lower_better", [True, False])
@pytest.mark.parametrize("top_k", [0, 1, 5, 100])
def test_batch_rank_eligible_parity(lower_better: bool, top_k: int) -> None:
    rng = np.random.default_rng(20270114 + int(lower_better) + top_k)
    count = 40
    success = np.asarray(rng.random(count) > 0.2, dtype=np.uint8)
    eligible = np.asarray(rng.random(count) > 0.3, dtype=np.uint8)
    scores = rng.normal(size=count).astype(np.float64)
    scores[2] = scores[1]
    indices = np.arange(count, dtype=np.int64)
    ids = [f"c{index % 15}" for index in range(count)]
    expected = p._pipeline_rank_eligible_python(
        success,
        eligible,
        scores,
        indices,
        ids,
        lower_better=lower_better,
        top_k=top_k,
    )
    observed = p._pipeline_batch_rank_eligible(
        success,
        eligible,
        scores,
        indices,
        ids,
        lower_better=lower_better,
        top_k=top_k,
    )
    assert observed == expected
    os.environ["BETELGEUZE_DISABLE_RUST_PIPELINE"] = "1"
    assert (
        p._pipeline_batch_rank_eligible(
            success,
            eligible,
            scores,
            indices,
            ids,
            lower_better=lower_better,
            top_k=top_k,
        )
        == expected
    )
    os.environ.pop("BETELGEUZE_DISABLE_RUST_PIPELINE")
    filtered = [
        index
        for index in range(count)
        if success[index] and eligible[index]
    ]
    assert sorted(observed[0]) == filtered
    assert observed[2] == len(filtered)
    # Empty input.
    assert p._pipeline_batch_rank_eligible(
        np.zeros(0, dtype=np.uint8),
        np.zeros(0, dtype=np.uint8),
        np.zeros(0, dtype=np.float64),
        np.zeros(0, dtype=np.int64),
        [],
        lower_better=lower_better,
        top_k=top_k,
    ) == ([], [], 0)


def test_batch_kernel_validation_is_fail_closed() -> None:
    for disabled in (False, True):
        os.environ["BETELGEUZE_DISABLE_RUST_PIPELINE"] = (
            "1" if disabled else "0"
        )
        with pytest.raises(ValueError, match="finite"):
            p._pipeline_batch_rank_eligible(
                [1, 1],
                [1, 1],
                [0.5, float("nan")],
                [0, 1],
                ["a", "b"],
                lower_better=True,
                top_k=1,
            )
        with pytest.raises(ValueError, match="lengths mismatch"):
            p._pipeline_batch_rank_eligible(
                [1, 1],
                [1],
                [0.5, 0.1],
                [0, 1],
                ["a", "b"],
                lower_better=True,
                top_k=1,
            )
        with pytest.raises(ValueError, match="finite"):
            p._pipeline_batch_deduplicate_rank(
                [0.5, float("inf")],
                [0, 1],
                ["a", "b"],
                lower_better=True,
                top_k=1,
            )
    os.environ.pop("BETELGEUZE_DISABLE_RUST_PIPELINE")


def test_full_pipeline_receipt_native_vs_python_fallback() -> None:
    if p._native_pipeline_function("pipeline_batch_rank_eligible") is None:
        pytest.skip("fresh native pipeline batch kernels not loaded")
    standalone = runpy.run_path(
        str(
            ROOT
            / "tests/unit/test_engine_v2_standalone_pipeline_core.py"
        )
    )
    request = standalone["_request"]()
    native_result = standalone["DockingPipeline"]().run(request)
    assert native_result.receipt_sha256
    os.environ["BETELGEUZE_DISABLE_RUST_PIPELINE"] = "1"
    fallback_result = standalone["DockingPipeline"]().run(request)
    os.environ.pop("BETELGEUZE_DISABLE_RUST_PIPELINE")
    assert native_result.receipt_sha256 == fallback_result.receipt_sha256
    assert (
        native_result.top_proposal_indices
        == fallback_result.top_proposal_indices
    )
    assert len(native_result.candidates) == len(fallback_result.candidates) == 64
    for left, right in zip(
        native_result.candidates, fallback_result.candidates, strict=True
    ):
        assert left.status == right.status
        assert left.selection_eligible == right.selection_eligible
        assert left.score_binary64_hex == right.score_binary64_hex
        assert left.receipt_sha256 == right.receipt_sha256
