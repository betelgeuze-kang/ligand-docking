"""Wave 8 in-process boundary checks for the SF-1A runner (Agent C, independent QA).

These tests stay synthetic/static-only: no real CASF input is read, no scorer is
imported, no minimization/docking runs and no evaluator call is made.  They
complement ``test_r7_independent_wave8_sf1a_cli.py`` (real subprocess CLI path)
with in-process checks that are hard to express through the CLI:

* whole-run abort accounting for injected wall-clock pressure (remaining
  candidates become ``NOT_RUN``, no silent partial success, no automatic retry);
* single-use claim re-use after an aborted run;
* exact stop-policy classification for a runtime loader abort;
* static proof that the SF-1A execution surface has no scoring/proposal calls.

The runner's own preflight is exercised via the real ``run()`` path; nothing is
monkeypatched except the injectable resource clock/memory readers.
"""

from __future__ import annotations

import ast
import hashlib
import json
import pickle
from pathlib import Path
from typing import Any

import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner

REPO_ROOT = Path(__file__).resolve().parents[2]
CANDIDATE_IDS = ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231")
LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"
SYNTHETIC_SHA = "a" * 64


def _ligand(seed: int) -> Chem.Mol:
    molecule = Chem.AddHs(Chem.MolFromSmiles(LIGAND_SMILES))
    assert AllChem.EmbedMolecule(molecule, randomSeed=seed) == 0
    AllChem.MMFFOptimizeMolecule(molecule, maxIters=200)
    assert molecule.GetNumAtoms() == 37
    assert Chem.GetFormalCharge(molecule) == 1
    return molecule


def _source_pins() -> dict[str, str]:
    """Actual source-SHA pins; fail closed if a pinned file is absent."""

    return runner.compute_source_binding_sha256()


def _approval(
    tmp_path: Path,
    *,
    approval_id: str = "approval-wave8-inproc",
    claim_path: Path | None = None,
    **overrides: Any,
) -> tuple[runner.SF1AApprovalArtifact, str, Path]:
    claim = claim_path or (tmp_path / "claim.json")
    payload: dict[str, Any] = dict(
        approval_id=approval_id,
        status="APPROVED",
        candidate_ids=CANDIDATE_IDS,
        casf_file_sha256_by_candidate={cid: SYNTHETIC_SHA for cid in CANDIDATE_IDS},
        rev7_mapping_sha256_by_candidate={cid: SYNTHETIC_SHA for cid in CANDIDATE_IDS},
        frame_complex_sha256=SYNTHETIC_SHA,
        frame_freeze_sha256=SYNTHETIC_SHA,
        reference_mapping_sha256=SYNTHETIC_SHA,
        approval_nonce="nonce-wave8-inproc",
        approval_message_id="message-wave8-inproc",
        claim_path=str(claim),
        issued_at="2020-01-01T00:00:00Z",
        expires_at="2099-01-01T00:00:00Z",
        evaluator_global_calls_before=prep.EVALUATOR_GLOBAL_CALLS_AT_AUTHORING,
        evaluator_calls_allowed=0,
        **_source_pins(),
    )
    payload.update(overrides)
    approval = runner.SF1AApprovalArtifact(**payload)
    approval_path = tmp_path / "approval.json"
    approval_path.write_bytes(approval.to_json().encode("utf-8") + b"\n")
    digest = hashlib.sha256(approval_path.read_bytes()).hexdigest()
    return approval, digest, claim


class _SyntheticLoader:
    """In-memory loader; optionally aborts a chosen candidate at load time."""

    def __init__(
        self, *, fail_candidate: str | None = None, abort_code: str | None = None
    ) -> None:
        self.calls: list[str] = []
        self._fail_candidate = fail_candidate
        self._abort_code = abort_code

    def load(self, *, candidate_id: str, expected_sha256: str) -> Any:
        assert expected_sha256 == SYNTHETIC_SHA
        self.calls.append(candidate_id)
        if candidate_id == self._fail_candidate:
            assert self._abort_code is not None
            raise prep.PreparationError(self._abort_code, "injected loader abort")
        return runner.CASFTwoMolTuple(
            candidate_id=candidate_id,
            file_sha256=SYNTHETIC_SHA,
            ligand_molecule=Chem.Mol(_ligand(17)),
            pocket_molecule=Chem.Mol(_ligand(29)),
        )


class _SyntheticProvider:
    def __init__(self) -> None:
        self.calls = 0
        ligand = _ligand(17)
        reference = Chem.RemoveHs(ligand)
        assert reference.GetNumAtoms() == 18
        self._payload = runner.FrozenComplexInput(
            complex_file_sha256=SYNTHETIC_SHA,
            frame_freeze_sha256=SYNTHETIC_SHA,
            reference_mapping_sha256=SYNTHETIC_SHA,
            receptor_molecule=_ligand(23),
            pocket_atom_indices=(0, 1),
            reference_molecule=reference,
        )

    def load(self) -> Any:
        self.calls += 1
        return self._payload


def _candidate_set(approval: runner.SF1AApprovalArtifact) -> Any:
    with runner._synthetic_anchor_scope(approval, enabled=True):
        return runner.build_candidate_set_for_approval(approval, synthetic_qa=True)


def _run(
    tmp_path: Path,
    *,
    loader: Any,
    provider: Any,
    overrides: dict[str, Any] | None = None,
    approval_override: dict[str, Any] | None = None,
) -> tuple[runner.SF1AApprovalArtifact, Path, Any]:
    approval, digest, claim = _approval(tmp_path, **(approval_override or {}))
    candidate_set = _candidate_set(approval)
    binding_inputs = runner.SF1ABindingInputs(
        candidate_set=candidate_set,
        casf_loader=loader,
        complex_provider=provider,
    )
    output_dir = tmp_path / "out"
    runner_kwargs: dict[str, Any] = dict(
        binding_inputs=binding_inputs,
        claim_path=claim,
        output_dir=output_dir,
        approval_sha256=digest,
        synthetic_qa=True,
    )
    runner_kwargs.update(overrides or {})
    result = runner.SF1APreparationRunner(approval, **runner_kwargs).run()
    return approval, output_dir, result


def _result_json(output_dir: Path) -> dict[str, Any]:
    wrapper = json.loads((output_dir / "result.json").read_text(encoding="utf-8"))
    assert wrapper["kind"] == "preparation-run-result"
    return wrapper


def test_resource_limit_aborts_whole_run_and_marks_remaining_not_run(
    tmp_path: Path,
) -> None:
    loader = _SyntheticLoader()
    provider = _SyntheticProvider()

    # Wave 9 adds durability checkpoints before/around the candidate loop that
    # also read the injected clock, so a fixed tick list is coupled to the
    # number of checkpoints.  Drive the clock from observable progress instead:
    # 0 until candidate 1 has completed and candidate 2 has been loaded, then
    # 500 so candidate 2 after_candidate aborts with RESOURCE_LIMIT_EXCEEDED.
    def clock() -> float:
        return 500.0 if len(loader.calls) >= 2 else 0.0

    limit = runner.SF1AResourceLimit(
        wall_time_limit_seconds=1,
        address_space_limit_bytes=1 << 32,
        clock=clock,
        memory_reader=lambda: 0,
    )
    approval, output_dir, result = _run(
        tmp_path, loader=loader, provider=provider, overrides={"resource_limit": limit}
    )

    assert result.status == "ABORTED"
    assert result.abort_code == "RESOURCE_LIMIT_EXCEEDED"
    assert result.attempted_count == 2
    assert result.completed_count == 1
    assert result.failed_count == 1
    assert result.not_run_count == 2
    assert [row.candidate_id for row in result.candidates] == list(CANDIDATE_IDS)
    assert [row.status for row in result.candidates] == [
        "COMPLETED",
        "FAILED",
        "NOT_RUN",
        "NOT_RUN",
    ]
    assert result.candidates[1].status_detail == "RESOURCE_LIMIT_EXCEEDED"
    assert result.candidates[2].status_detail.startswith("NOT_RUN: run aborted by")
    assert result.candidates[2].failure is None
    # No automatic retry: only the first two candidates were ever loaded.
    assert loader.calls == ["1gpk_159", "1gpk_182"]
    assert provider.calls == 1

    wrapper = _result_json(output_dir)
    assert wrapper["result"]["status"] == "ABORTED"
    assert wrapper["result"]["not_run_count"] == 2
    ledger = json.loads(
        (output_dir / "failure_ledger.json").read_text(encoding="utf-8")
    )
    assert ledger["no_automatic_regeneration"] is True
    assert ledger["attempted_count"] == 2
    assert ledger["not_run_count"] == 2

    # The claim is consumed; a second attempt must fail before any load.
    second = runner.SF1APreparationRunner(
        approval,
        binding_inputs=runner.SF1ABindingInputs(
            candidate_set=_candidate_set(approval),
            casf_loader=loader,
            complex_provider=provider,
        ),
        claim_path=approval.claim_path,
        output_dir=tmp_path / "out-second",
        approval_sha256=None,
        synthetic_qa=True,
    )
    with pytest.raises(prep.PreparationError) as excinfo:
        second.run()
    assert excinfo.value.code == "CLAIM_ALREADY_CONSUMED"
    assert not (tmp_path / "out-second").exists()
    assert len(loader.calls) == 2


def test_runtime_loader_abort_policy_marks_remaining_not_run(tmp_path: Path) -> None:
    loader = _SyntheticLoader(
        fail_candidate="1gpk_182", abort_code="REAL_CASF_LOADING_BLOCKED"
    )
    provider = _SyntheticProvider()
    _, output_dir, result = _run(tmp_path, loader=loader, provider=provider)

    assert result.status == "ABORTED"
    assert result.abort_code == "REAL_CASF_LOADING_BLOCKED"
    assert result.attempted_count == 2
    assert result.completed_count == 1
    assert result.failed_count == 1
    assert result.not_run_count == 2
    assert [row.status for row in result.candidates] == [
        "COMPLETED",
        "FAILED",
        "NOT_RUN",
        "NOT_RUN",
    ]
    assert result.candidates[1].failure is not None
    assert result.candidates[1].failure.error_code == "REAL_CASF_LOADING_BLOCKED"
    assert loader.calls == ["1gpk_159", "1gpk_182"]
    assert _result_json(output_dir)["result"]["abort_code"] == (
        "REAL_CASF_LOADING_BLOCKED"
    )


def test_sf1a_execution_surface_has_no_scoring_or_proposal_calls() -> None:
    """Static AST check: no scoring/proposal callable is invoked or imported."""

    forbidden_calls = {
        "NativeScorerV1",
        "score_pose",
        "docking_proposal_fingerprint",
        "score_complex",
        "score_batch",
    }
    forbidden_module_fragments = ("scoring", "native_scorer", "external_real_scorer")
    paths = [
        REPO_ROOT / "betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py",
        REPO_ROOT / "betelgeuze_engine_v2/docking/r7_1gpk_casf_loader.py",
        REPO_ROOT / "betelgeuze_engine_v2/docking/r7_1gpk_complex_provider.py",
        REPO_ROOT / "tools/r7/run_sf1a_preparation.py",
    ]

    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = (
                    func.id
                    if isinstance(func, ast.Name)
                    else func.attr
                    if isinstance(func, ast.Attribute)
                    else None
                )
                assert name not in forbidden_calls, f"{path}: forbidden call {name}"
            if isinstance(node, ast.ImportFrom):
                module = (node.module or "").lower()
                assert not any(
                    fragment in module for fragment in forbidden_module_fragments
                ), f"{path}: forbidden import from {module}"
            if isinstance(node, ast.Import):
                for alias in node.names:
                    lowered = alias.name.lower()
                    assert not any(
                        fragment in lowered for fragment in forbidden_module_fragments
                    ), f"{path}: forbidden import {alias.name}"


def test_pickle_roundtrip_of_synthetic_tuple_is_deterministic() -> None:
    """The CLI fixtures' pickle format is the documented 2-tuple payload."""

    ligand = _ligand(17)
    pocket = _ligand(29)
    raw = pickle.dumps((ligand, pocket), protocol=4)
    first, second = pickle.loads(raw)
    assert isinstance(first, Chem.Mol) and isinstance(second, Chem.Mol)
    assert first.GetNumAtoms() == 37
    assert second.GetNumConformers() == 1
