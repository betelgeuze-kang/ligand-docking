"""Synthetic unit tests for the R7-SF-1A preparation runner.

Everything is synthetic: no real CASF file is deserialized, no native scorer is
imported or called, and the default loader/provider seams remain blocked.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner

SYNTHETIC_LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"


def _embed_ligand(seed: int = 17) -> Any:
    mol = Chem.AddHs(Chem.MolFromSmiles(SYNTHETIC_LIGAND_SMILES))
    assert AllChem.EmbedMolecule(mol, randomSeed=seed) >= 0
    AllChem.MMFFOptimizeMolecule(mol)
    return mol


def _embed_receptor() -> Any:
    mol = Chem.MolFromSmiles("CCO")
    assert mol is not None
    assert AllChem.EmbedMolecule(mol, randomSeed=23) >= 0
    AllChem.MMFFOptimizeMolecule(mol)
    return mol


def _pocket() -> Any:
    mol = Chem.MolFromSmiles("CCO")
    assert mol is not None
    assert AllChem.EmbedMolecule(mol, randomSeed=29) >= 0
    return mol


class SyntheticCASFLoader:
    """In-memory 2-Mol tuple seam (Mol0 ligand, Mol1 diagnostics)."""

    def __init__(
        self,
        ligand: Any,
        *,
        fail_ids: tuple[str, ...] = (),
        wrong_candidate: bool = False,
    ) -> None:
        self.ligand = ligand
        self.fail_ids = fail_ids
        self.wrong_candidate = wrong_candidate
        self.calls: list[str] = []

    def load(self, *, candidate_id: str, expected_sha256: str) -> Any:
        self.calls.append(candidate_id)
        if expected_sha256 != prep.FROZEN_CASF_FILE_SHA256[candidate_id]:
            raise AssertionError("runner must pass the frozen CASF file SHA")
        if candidate_id in self.fail_ids:
            raise prep.PreparationError(
                runner.LIGAND_ROLE_INVALID,
                f"synthetic loader failure for {candidate_id}",
                candidate_id=candidate_id,
            )
        tuple_id = "1gpk_999" if self.wrong_candidate else candidate_id
        return runner.CASFTwoMolTuple(
            candidate_id=tuple_id,
            file_sha256=expected_sha256,
            ligand_molecule=Chem.Mol(self.ligand),
            pocket_molecule=_pocket(),
        )


class SyntheticComplexProvider:
    def __init__(self, receptor: Any, reference: Any) -> None:
        self.receptor = receptor
        self.reference = reference
        self.calls = 0

    def load(self) -> Any:
        self.calls += 1
        return runner.FrozenComplexInput(
            complex_file_sha256=prep.FRAME_COMPLEX_SHA256,
            frame_freeze_sha256=prep.FRAME_FREEZE_SHA256,
            reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
            receptor_molecule=Chem.Mol(self.receptor),
            pocket_atom_indices=(0, 1),
            reference_molecule=Chem.Mol(self.reference),
        )


@pytest.fixture(scope="module")
def ligand() -> Any:
    return _embed_ligand()


@pytest.fixture(scope="module")
def receptor() -> Any:
    return _embed_receptor()


@pytest.fixture(scope="module")
def reference(ligand: Any) -> Any:
    reference = Chem.RemoveHs(ligand)
    assert reference.GetNumAtoms() == 18
    return reference


@pytest.fixture()
def source_paths(tmp_path: Path) -> dict[str, Path]:
    paths: dict[str, Path] = {}
    for field in runner.SOURCE_BINDING_FIELDS:
        path = tmp_path / f"synthetic-{field}.txt"
        path.write_text(f"synthetic source for {field}\n", encoding="utf-8")
        paths[field] = path
    return paths


@pytest.fixture(autouse=True)
def _inject_source_paths(
    monkeypatch: pytest.MonkeyPatch, source_paths: dict[str, Path]
) -> None:
    real_verify = runner.verify_source_bindings

    def fake_verify(
        approval: runner.SF1AApprovalArtifact | None,
        *,
        source_paths: dict[str, Path] | None = None,
    ) -> None:
        real_verify(
            approval,
            source_paths=source_paths if source_paths is not None else fixture_paths,
        )

    fixture_paths = dict(source_paths)
    monkeypatch.setattr(runner, "verify_source_bindings", fake_verify)


def _make_approval(
    tmp_path: Path,
    source_paths: dict[str, Path],
    *,
    claim_name: str = "claim.json",
    **overrides: Any,
) -> runner.SF1AApprovalArtifact:
    kwargs: dict[str, Any] = {
        "approval_id": "sf1a-approval-synthetic",
        "status": "APPROVED",
        "approval_message_id": "msg-synthetic-approval-1",
        "approval_nonce": "nonce-synthetic-single-use-1",
        "claim_path": str(tmp_path / claim_name),
        "issued_at": "2020-01-01T00:00:00Z",
        "expires_at": "2099-01-01T00:00:00Z",
    }
    for field in runner.SOURCE_BINDING_FIELDS:
        kwargs[field] = hashlib.sha256(source_paths[field].read_bytes()).hexdigest()
    kwargs.update(overrides)
    return runner.SF1AApprovalArtifact(**kwargs)


@pytest.fixture()
def approval(
    tmp_path: Path, source_paths: dict[str, Path]
) -> runner.SF1AApprovalArtifact:
    return _make_approval(tmp_path, source_paths)


@pytest.fixture()
def binding_inputs(
    ligand: Any,
    receptor: Any,
    reference: Any,
) -> runner.SF1ABindingInputs:
    return runner.SF1ABindingInputs(
        candidate_set=prep.default_approved_candidate_set(),
        casf_loader=SyntheticCASFLoader(ligand),
        complex_provider=SyntheticComplexProvider(receptor, reference),
    )


def test_preflight_refuses_missing_approval_binding_claim_and_output() -> None:
    gate = runner.preflight_runner(None)
    assert gate.ready is False
    assert gate.approval_id is None
    codes = gate.refusal_codes
    assert runner.APPROVAL_MISSING in codes
    assert runner.BINDING_INPUT_MISSING in codes
    assert runner.CLAIM_REQUIRED in codes
    assert runner.OUTPUT_DIR_REQUIRED in codes

    approval_without_binding = runner.SF1AApprovalArtifact(
        approval_id="sf1a-approval-synthetic"
    )
    gate = runner.preflight_runner(approval_without_binding)
    assert gate.ready is False
    assert runner.APPROVAL_MISSING not in gate.refusal_codes
    assert runner.BINDING_INPUT_MISSING in gate.refusal_codes

    with pytest.raises(prep.PreparationError) as info:
        runner.SF1APreparationRunner(None).run()
    assert info.value.code == runner.APPROVAL_MISSING


def test_preflight_refuses_bad_approval_values(
    approval: runner.SF1AApprovalArtifact,
    binding_inputs: runner.SF1ABindingInputs,
    tmp_path: Path,
    source_paths: dict[str, Path],
) -> None:
    claim = tmp_path / "claim.json"
    out = tmp_path / "out"
    gate = runner.preflight_runner(
        approval,
        binding_inputs=binding_inputs,
        claim_path=claim,
        output_dir=out,
    )
    assert gate.ready is True
    assert gate.approval_id == "sf1a-approval-synthetic"
    assert not claim.exists()
    assert not out.exists()

    not_approved = _make_approval(tmp_path, source_paths, status="PENDING")
    gate = runner.preflight_runner(
        not_approved,
        binding_inputs=binding_inputs,
        claim_path=claim,
        output_dir=out,
    )
    assert gate.ready is False
    assert runner.APPROVAL_NOT_APPROVED in gate.refusal_codes

    wrong_casf = _make_approval(
        tmp_path,
        source_paths,
        casf_file_sha256_by_candidate={
            **{
                candidate_id: prep.FROZEN_CASF_FILE_SHA256[candidate_id]
                for candidate_id in prep.APPROVED_CANDIDATE_IDS
            },
            "1gpk_159": "a" * 64,
        },
    )
    gate = runner.preflight_runner(
        wrong_casf,
        binding_inputs=binding_inputs,
        claim_path=claim,
        output_dir=out,
    )
    assert gate.ready is False
    assert prep.CASF_FILE_SHA_MISMATCH in gate.refusal_codes

    wrong_mapping = _make_approval(
        tmp_path,
        source_paths,
        rev7_mapping_sha256_by_candidate={
            **{
                candidate_id: prep.APPROVED_REV7_MAPPING_SHAS[candidate_id]
                for candidate_id in prep.APPROVED_CANDIDATE_IDS
            },
            "1gpk_182": "b" * 64,
        },
    )
    gate = runner.preflight_runner(
        wrong_mapping,
        binding_inputs=binding_inputs,
        claim_path=claim,
        output_dir=out,
    )
    assert prep.REV7_MAPPING_SHA_MISMATCH in gate.refusal_codes

    wrong_rows = _make_approval(
        tmp_path,
        source_paths,
        rev7_rows_sha256="c" * 64,
    )
    gate = runner.preflight_runner(
        wrong_rows,
        binding_inputs=binding_inputs,
        claim_path=claim,
        output_dir=out,
    )
    assert prep.REV7_ROWS_SHA_MISMATCH in gate.refusal_codes

    # Approval and runner policies must agree; REBUILD cannot be chosen
    # silently while the approval authorizes PRESERVE_EXPLICIT_H.
    gate = runner.preflight_runner(
        approval,
        binding_inputs=binding_inputs,
        claim_path=claim,
        output_dir=out,
        policy=prep.REBUILD_H_FROM_HEAVY,
    )
    assert runner.PREPARATION_POLICY_MISMATCH in gate.refusal_codes

    with pytest.raises(prep.PreparationError) as info:
        runner.verify_frozen_bindings(wrong_rows)
    assert info.value.code == prep.REV7_ROWS_SHA_MISMATCH


def test_successful_synthetic_run_evidence_and_single_use_claim(
    approval: runner.SF1AApprovalArtifact,
    binding_inputs: runner.SF1ABindingInputs,
    tmp_path: Path,
) -> None:
    claim = tmp_path / "claim.json"
    out = tmp_path / "out"
    runner_instance = runner.SF1APreparationRunner(
        approval,
        binding_inputs=binding_inputs,
        claim_path=claim,
        output_dir=out,
    )
    result = runner_instance.run()
    assert result.contract == runner.RUNNER_CONTRACT
    assert result.status == "COMPLETED"
    assert result.approval_id == approval.approval_id
    assert result.preparation_policy == prep.PRESERVE_EXPLICIT_H
    assert result.attempted_count == 4
    assert result.completed_count == 4
    assert result.failed_count == 0
    assert result.failures == ()
    assert result.scorer_called is False
    assert result.evaluator_calls_before == 104
    assert result.evaluator_calls_after == 104
    assert len(result.preparation_binding_sha256) == 64
    assert not hasattr(result, "docking_proposal_fingerprint_sha256")
    assert not hasattr(result, "bound_set_digest_sha256")
    assert tuple(item.candidate_id for item in result.candidates) == (
        prep.APPROVED_CANDIDATE_IDS
    )
    for item in result.candidates:
        assert item.status == "COMPLETED"
        assert item.preparation_policy == prep.PRESERVE_EXPLICIT_H
        assert item.reload_verified is True
        assert item.raw_coordinates is not None
        assert item.prepared_coordinates is not None
        assert len(item.raw_coordinates) == 37
        assert len(item.prepared_coordinates) == 37
        # PRESERVE_EXPLICIT_H: raw and prepared coordinates/order are identical.
        assert item.raw_coordinates == item.prepared_coordinates
        assert item.raw_coordinate_sha256 == item.prepared_coordinate_sha256
        assert item.raw_atom_order == item.prepared_atom_order
        assert len(item.hydrogen_parent_map or ()) == 19
        assert item.prepared_ligand_sha256 is not None
        assert item.pocket_diagnostics is not None
        assert item.pocket_diagnostics["role"] == "pocket_diagnostics_only"

    # Claim is single-use and was consumed before any input loading.
    claim_path = out.parent / "claim.json"
    assert claim_path.exists()
    claim_payload = json.loads(claim_path.read_text())
    assert claim_payload["approval_id"] == approval.approval_id
    assert claim_payload["consumed"] is True
    assert claim_payload["approval_sha256"] == runner._canonical_sha256(
        approval.to_dict()
    )
    assert claim_payload["approval_nonce"] == approval.approval_nonce
    with pytest.raises(prep.PreparationError) as claim_info:
        runner.claim_single_use(claim, approval.approval_id)
    assert claim_info.value.code == runner.CLAIM_ALREADY_CONSUMED

    # A new runner with the same claim path is refused before doing any work.
    second = runner.SF1APreparationRunner(
        approval,
        binding_inputs=binding_inputs,
        claim_path=claim,
        output_dir=tmp_path / "out-second",
    )
    gate = second.preflight()
    assert gate.ready is False
    assert runner.CLAIM_ALREADY_CONSUMED in gate.refusal_codes
    with pytest.raises(prep.PreparationError) as second_info:
        second.run()
    assert second_info.value.code == runner.CLAIM_ALREADY_CONSUMED
    assert not (tmp_path / "out-second").exists()

    # Output artifacts are present and reload-verified.
    result_path = out / "result.json"
    assert result_path.exists()
    result_payload = json.loads(result_path.read_text())
    assert result_payload["contract"] == runner.RUNNER_CONTRACT
    assert result_payload["result"] == result.to_dict()
    assert result_payload["result_sha256"] == runner._canonical_sha256(
        result_payload["result"]
    )
    assert (
        result_payload["preparation_binding_sha256"]
        == result.preparation_binding_sha256
    )
    assert (out / "failure_ledger.json").exists()
    assert (out / "claim_receipt.json").exists()
    assert (out / "receptor_reference.json").exists()
    for candidate_id in prep.APPROVED_CANDIDATE_IDS:
        artifact_path = out / "candidate_arrays" / f"{candidate_id}.json"
        assert artifact_path.exists()
        artifact = json.loads(artifact_path.read_text())
        assert artifact["candidate_id"] == candidate_id
        assert artifact["preparation_policy"] == prep.PRESERVE_EXPLICIT_H
        assert (
            artifact["casf_file_sha256"] == prep.FROZEN_CASF_FILE_SHA256[candidate_id]
        )
        assert (
            artifact["rev7_mapping_sha256"]
            == prep.APPROVED_REV7_MAPPING_SHAS[candidate_id]
        )
        assert artifact["raw_coordinates"] == artifact["prepared_coordinates"]
        assert artifact["raw_atom_order"] == artifact["prepared_atom_order"]
        assert len(artifact["hydrogen_parent_map"]) == 19
        evidence_sha = artifact["evidence_sha256"]
        assert (
            runner._canonical_sha256(
                {
                    key: value
                    for key, value in artifact.items()
                    if key != "evidence_sha256"
                }
            )
            == evidence_sha
        )
        # Tampered coordinate evidence changes the canonical evidence SHA.
        tampered = dict(artifact)
        tampered["raw_coordinates"][0][0] += 1.0  # type: ignore[index]
        assert (
            runner._canonical_sha256(
                {
                    key: value
                    for key, value in tampered.items()
                    if key != "evidence_sha256"
                }
            )
            != evidence_sha
        )

    # Coordinate evidence records are immutable.
    with pytest.raises(Exception):
        result.candidates[0].raw_coordinates = ()  # type: ignore[misc]
    assert binding_inputs.casf_loader.calls == list(prep.APPROVED_CANDIDATE_IDS)
    assert binding_inputs.complex_provider.calls == 1


def test_rebuild_policy_run_is_explicit_and_opt_in(
    ligand: Any,
    receptor: Any,
    reference: Any,
    tmp_path: Path,
    source_paths: dict[str, Path],
) -> None:
    heavy_ligand = Chem.RemoveHs(ligand)
    approval = _make_approval(
        tmp_path,
        source_paths,
        claim_name="claim-default.json",
        approval_id="sf1a-approval-rebuild-synthetic",
        preparation_policy=prep.REBUILD_H_FROM_HEAVY,
    )
    inputs = runner.SF1ABindingInputs(
        candidate_set=prep.default_approved_candidate_set(),
        casf_loader=SyntheticCASFLoader(heavy_ligand),
        complex_provider=SyntheticComplexProvider(receptor, reference),
    )
    # Default policy is rejected against a REBUILD approval.
    default_policy = runner.SF1APreparationRunner(
        approval,
        binding_inputs=inputs,
        claim_path=tmp_path / "claim-default.json",
        output_dir=tmp_path / "out-default",
    )
    assert (
        runner.PREPARATION_POLICY_MISMATCH in default_policy.preflight().refusal_codes
    )

    run_approval = _make_approval(
        tmp_path,
        source_paths,
        approval_id="sf1a-approval-rebuild-synthetic",
        preparation_policy=prep.REBUILD_H_FROM_HEAVY,
    )
    result = runner.SF1APreparationRunner(
        run_approval,
        binding_inputs=inputs,
        claim_path=tmp_path / "claim.json",
        output_dir=tmp_path / "out",
        policy=prep.REBUILD_H_FROM_HEAVY,
    ).run()
    assert result.status == "COMPLETED"
    assert result.preparation_policy == prep.REBUILD_H_FROM_HEAVY
    assert result.completed_count == 4
    for item in result.candidates:
        assert item.status == "COMPLETED"
        assert item.preparation_policy == prep.REBUILD_H_FROM_HEAVY
        assert item.raw_coordinates is not None and len(item.raw_coordinates) == 18
        assert item.prepared_coordinates is not None
        assert len(item.prepared_coordinates) == 37
        assert len(item.raw_atom_order or ()) == 18
        assert len(item.prepared_atom_order or ()) == 37
        assert item.raw_coordinate_sha256 != item.prepared_coordinate_sha256
        assert len(item.hydrogen_parent_map or ()) == 19


def test_per_candidate_failure_accounting_and_no_fingerprint(
    ligand: Any,
    receptor: Any,
    reference: Any,
    tmp_path: Path,
    source_paths: dict[str, Path],
) -> None:
    approval = _make_approval(
        tmp_path, source_paths, approval_id="sf1a-approval-failure"
    )
    inputs = runner.SF1ABindingInputs(
        candidate_set=prep.default_approved_candidate_set(),
        casf_loader=SyntheticCASFLoader(ligand, fail_ids=("1gpk_182", "1gpk_231")),
        complex_provider=SyntheticComplexProvider(receptor, reference),
    )
    result = runner.SF1APreparationRunner(
        approval,
        binding_inputs=inputs,
        claim_path=tmp_path / "claim.json",
        output_dir=tmp_path / "out",
    ).run()
    assert result.status == "PARTIAL"
    assert result.attempted_count == 4
    assert result.completed_count == 2
    assert result.failed_count == 2
    assert [failure.candidate_id for failure in result.failures] == [
        "1gpk_182",
        "1gpk_231",
    ]
    assert all(
        failure.error_code == runner.LIGAND_ROLE_INVALID for failure in result.failures
    )
    statuses = {item.candidate_id: item.status for item in result.candidates}
    assert statuses == {
        "1gpk_159": "COMPLETED",
        "1gpk_182": "FAILED",
        "1gpk_194": "COMPLETED",
        "1gpk_231": "FAILED",
    }
    failed_records = [item for item in result.candidates if item.status == "FAILED"]
    assert all(item.failure is not None for item in failed_records)
    assert all(item.raw_coordinates is None for item in failed_records)
    assert all(item.prepared_ligand_sha256 is None for item in failed_records)
    # SF-1A binds preparation artifacts only; no SF-1B proposal fingerprint.
    # A partial run publishes no binding.
    assert result.preparation_binding_sha256 is None
    assert not hasattr(result, "bound_set_digest_sha256")
    assert not hasattr(result, "docking_proposal_fingerprint_sha256")
    assert result.scorer_called is False
    assert result.evaluator_calls_after == 104
    ledger = json.loads((tmp_path / "out" / "failure_ledger.json").read_text())
    assert ledger["attempted_count"] == 4
    assert ledger["completed_count"] == 2
    assert ledger["failed_count"] == 2

    # All-failed run yields FAILED and still writes the failure ledger.
    all_fail = runner.SF1ABindingInputs(
        candidate_set=prep.default_approved_candidate_set(),
        casf_loader=SyntheticCASFLoader(ligand, fail_ids=prep.APPROVED_CANDIDATE_IDS),
        complex_provider=SyntheticComplexProvider(receptor, reference),
    )
    all_fail_approval = _make_approval(
        tmp_path,
        source_paths,
        claim_name="claim-all.json",
        approval_id="sf1a-approval-failure",
    )
    failed_result = runner.SF1APreparationRunner(
        all_fail_approval,
        binding_inputs=all_fail,
        claim_path=tmp_path / "claim-all.json",
        output_dir=tmp_path / "out-all",
    ).run()
    assert failed_result.status == "FAILED"
    assert failed_result.completed_count == 0
    assert failed_result.failed_count == 4
    assert failed_result.failures
    # A partial/failed run must not publish an SF-1A binding for downstream use.
    assert failed_result.preparation_binding_sha256 is None
    assert not hasattr(failed_result, "docking_proposal_fingerprint_sha256")


def test_blocked_real_seams_and_wrong_tuple_role(
    ligand: Any,
    receptor: Any,
    reference: Any,
    tmp_path: Path,
    source_paths: dict[str, Path],
) -> None:
    # Default seams never load real inputs; preflight is pure, run is blocked
    # only after consuming the claim and before any candidate is prepared.
    approval = _make_approval(
        tmp_path,
        source_paths,
        claim_name="claim-blocked.json",
        approval_id="sf1a-approval-blocked",
    )
    blocked_inputs = runner.SF1ABindingInputs(
        candidate_set=prep.default_approved_candidate_set(),
        casf_loader=runner.BlockedRealCASFLoader(),
        complex_provider=runner.BlockedFrozenComplexProvider(),
    )
    claim = tmp_path / "claim-blocked.json"
    out = tmp_path / "out-blocked"
    blocked_runner = runner.SF1APreparationRunner(
        approval,
        binding_inputs=blocked_inputs,
        claim_path=claim,
        output_dir=out,
    )
    assert blocked_runner.preflight().ready is True
    with pytest.raises(prep.PreparationError) as info:
        blocked_runner.run()
    assert info.value.code == runner.REAL_CASF_LOADING_BLOCKED
    assert claim.exists()
    assert not (out / "candidate_arrays").exists()

    # Loader returning a tuple for the wrong candidate id is a per-candidate
    # failure accounted in the result, not silently accepted.
    wrong_inputs = runner.SF1ABindingInputs(
        candidate_set=prep.default_approved_candidate_set(),
        casf_loader=SyntheticCASFLoader(ligand, wrong_candidate=True),
        complex_provider=SyntheticComplexProvider(receptor, reference),
    )
    wrong_approval = _make_approval(
        tmp_path,
        source_paths,
        claim_name="claim-wrong.json",
        approval_id="sf1a-approval-blocked",
    )
    wrong_result = runner.SF1APreparationRunner(
        wrong_approval,
        binding_inputs=wrong_inputs,
        claim_path=tmp_path / "claim-wrong.json",
        output_dir=tmp_path / "out-wrong",
    ).run()
    # A runtime/tuple-isolation mismatch aborts the whole run; remaining
    # candidates are recorded as NOT_RUN without fabricated coordinates.
    assert wrong_result.status == "ABORTED"
    assert wrong_result.completed_count == 0
    assert wrong_result.failed_count == 1
    assert wrong_result.not_run_count == 3
    assert wrong_result.abort_code == runner.CASF_TUPLE_INVALID
    assert all(
        failure.error_code == runner.CASF_TUPLE_INVALID
        for failure in wrong_result.failures
    )
    assert [row.status for row in wrong_result.candidates] == [
        "FAILED",
        "NOT_RUN",
        "NOT_RUN",
        "NOT_RUN",
    ]


def test_scorer_call_is_explicitly_blocked() -> None:
    with pytest.raises(prep.PreparationError) as info:
        runner.assert_scorer_blocked()
    assert info.value.code == runner.SCORER_CALL_BLOCKED
    assert "104" in info.value.message
    assert runner.RUNNER_SCORER_STATUS == "BLOCKED"
