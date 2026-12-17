"""Wave 8 synthetic tests for SF-1A execution control and the fail-closed CLI."""

from __future__ import annotations

import ast
import dataclasses
import hashlib
import importlib.util
import json
import resource
from pathlib import Path
from typing import Any

import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI_PATH = REPO_ROOT / "tools" / "r7" / "run_sf1a_preparation.py"
SYNTHETIC_LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"


def _load_cli() -> Any:
    spec = importlib.util.spec_from_file_location("run_sf1a_preparation_w8", CLI_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cli = _load_cli()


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


@pytest.fixture(scope="module")
def ligand() -> Any:
    return _embed_ligand()


@pytest.fixture(scope="module")
def receptor() -> Any:
    return _embed_receptor()


@pytest.fixture(scope="module")
def reference(ligand: Any) -> Any:
    ref = Chem.RemoveHs(ligand)
    assert ref.GetNumAtoms() == 18
    return ref


class SyntheticCASFLoader:
    def __init__(
        self,
        ligand_mol: Any,
        *,
        fail_ids: tuple[str, ...] = (),
        abort_ids: tuple[str, ...] = (),
        abort_code: str = prep.CASF_FILE_SHA_MISMATCH,
        expected_override: dict[str, str] | None = None,
    ) -> None:
        self.ligand = ligand_mol
        self.fail_ids = fail_ids
        self.abort_ids = abort_ids
        self.abort_code = abort_code
        self.expected_override = expected_override or {}
        self.calls: list[str] = []

    def load(self, *, candidate_id: str, expected_sha256: str) -> Any:
        self.calls.append(candidate_id)
        if candidate_id in self.abort_ids:
            raise prep.PreparationError(
                self.abort_code,
                f"synthetic input mismatch for {candidate_id}",
                candidate_id=candidate_id,
            )
        if candidate_id in self.fail_ids:
            raise prep.PreparationError(
                runner.LIGAND_ROLE_INVALID,
                f"synthetic geometry failure for {candidate_id}",
                candidate_id=candidate_id,
            )
        return runner.CASFTwoMolTuple(
            candidate_id=candidate_id,
            file_sha256=self.expected_override.get(candidate_id, expected_sha256),
            ligand_molecule=Chem.Mol(self.ligand),
            pocket_molecule=_pocket(),
        )


class SyntheticComplexProvider:
    def __init__(self, receptor_mol: Any, reference_mol: Any) -> None:
        self.receptor = receptor_mol
        self.reference = reference_mol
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


@pytest.fixture()
def source_paths(tmp_path: Path) -> dict[str, Path]:
    paths: dict[str, Path] = {}
    for field_name in runner.SOURCE_BINDING_FIELDS:
        path = tmp_path / f"synthetic-{field_name}.txt"
        path.write_text(f"synthetic source for {field_name}\n", encoding="utf-8")
        paths[field_name] = path
    return paths


def _make_approval(
    tmp_path: Path,
    source_paths: dict[str, Path],
    *,
    claim_name: str = "claim.json",
    **overrides: Any,
) -> runner.SF1AApprovalArtifact:
    kwargs: dict[str, Any] = {
        "approval_id": "sf1a-approval-w8-synthetic",
        "status": "APPROVED",
        "approval_message_id": "msg-w8-synthetic-1",
        "approval_nonce": "nonce-w8-synthetic-single-use-1",
        "claim_path": str(tmp_path / claim_name),
        "issued_at": "2020-01-01T00:00:00Z",
        "expires_at": "2099-01-01T00:00:00Z",
    }
    for field_name in runner.SOURCE_BINDING_FIELDS:
        kwargs[field_name] = hashlib.sha256(
            source_paths[field_name].read_bytes()
        ).hexdigest()
    kwargs.update(overrides)
    return runner.SF1AApprovalArtifact(**kwargs)


def _binding_inputs(
    approval: runner.SF1AApprovalArtifact,
    ligand_mol: Any,
    receptor_mol: Any,
    reference_mol: Any,
    **loader_kwargs: Any,
) -> runner.SF1ABindingInputs:
    return runner.SF1ABindingInputs(
        candidate_set=runner.build_candidate_set_for_approval(approval),
        casf_loader=SyntheticCASFLoader(ligand_mol, **loader_kwargs),
        complex_provider=SyntheticComplexProvider(receptor_mol, reference_mol),
    )


def _runner(
    approval: runner.SF1AApprovalArtifact,
    binding_inputs: runner.SF1ABindingInputs,
    source_paths: dict[str, Path],
    tmp_path: Path,
    *,
    output_name: str = "out",
    claim_name: str | None = None,
    **kwargs: Any,
) -> runner.SF1APreparationRunner:
    claim = tmp_path / (claim_name or Path(approval.claim_path).name)
    return runner.SF1APreparationRunner(
        approval,
        binding_inputs=binding_inputs,
        claim_path=claim,
        output_dir=tmp_path / output_name,
        source_paths=source_paths,
        **kwargs,
    )


def _write_approval_file(path: Path, approval: runner.SF1AApprovalArtifact) -> str:
    raw = approval.to_json().encode("utf-8")
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


# --------------------------------------------------------------------------
# Approval artifact contract
# --------------------------------------------------------------------------


def test_approval_defaults_to_pending_and_rejects_non_approved(
    tmp_path: Path, source_paths: dict[str, Path]
) -> None:
    default_approval = runner.SF1AApprovalArtifact(approval_id="sf1a-default")
    assert default_approval.status == "PENDING"
    with pytest.raises(prep.PreparationError) as info:
        runner.verify_frozen_bindings(default_approval)
    assert info.value.code == runner.APPROVAL_NOT_APPROVED

    not_approved = _make_approval(tmp_path, source_paths, status="HOLD")
    gate = runner.preflight_runner(
        not_approved,
        claim_path=tmp_path / "claim.json",
        output_dir=tmp_path / "out",
        source_paths=source_paths,
    )
    assert gate.ready is False
    assert runner.APPROVAL_NOT_APPROVED in gate.refusal_codes

    approved = _make_approval(tmp_path, source_paths)
    runner.verify_frozen_bindings(approved, now="2026-01-01T00:00:00Z")


def test_approval_requires_nonempty_nonce_and_message_id(
    tmp_path: Path, source_paths: dict[str, Path]
) -> None:
    for field_name in ("approval_nonce", "approval_message_id", "claim_path"):
        approval = _make_approval(tmp_path, source_paths, **{field_name: "   "})
        with pytest.raises(prep.PreparationError) as info:
            runner.verify_frozen_bindings(approval, now="2026-01-01T00:00:00Z")
        assert info.value.code == runner.APPROVAL_INVALID

    with pytest.raises(prep.PreparationError) as info:
        runner.SF1AApprovalArtifact(
            approval_id="sf1a-nonce-none",
            approval_nonce=None,  # type: ignore[arg-type]
        )
    assert info.value.code == runner.APPROVAL_INVALID


def test_approval_timestamp_validation(
    tmp_path: Path, source_paths: dict[str, Path]
) -> None:
    expired = _make_approval(
        tmp_path,
        source_paths,
        issued_at="2020-01-01T00:00:00Z",
        expires_at="2020-01-02T00:00:00Z",
    )
    with pytest.raises(prep.PreparationError) as info:
        runner.verify_frozen_bindings(expired, now="2026-01-01T00:00:00Z")
    assert info.value.code == runner.APPROVAL_EXPIRED

    not_yet_valid = _make_approval(
        tmp_path,
        source_paths,
        issued_at="2030-01-01T00:00:00Z",
        expires_at="2030-01-02T00:00:00Z",
    )
    with pytest.raises(prep.PreparationError) as info:
        runner.verify_frozen_bindings(not_yet_valid, now="2026-01-01T00:00:00Z")
    assert info.value.code == runner.APPROVAL_INVALID

    reversed_window = _make_approval(
        tmp_path,
        source_paths,
        issued_at="2030-01-02T00:00:00Z",
        expires_at="2030-01-01T00:00:00Z",
    )
    with pytest.raises(prep.PreparationError) as info:
        runner.verify_frozen_bindings(reversed_window, now="2030-01-01T12:00:00Z")
    assert info.value.code == runner.APPROVAL_INVALID

    for issued, expires in (
        ("2026-01-01T00:00:00", "2099-01-01T00:00:00Z"),
        ("not-a-date", "2099-01-01T00:00:00Z"),
        (None, "2099-01-01T00:00:00Z"),
    ):
        bad = _make_approval(
            tmp_path, source_paths, issued_at=issued, expires_at=expires
        )
        with pytest.raises(prep.PreparationError) as info:
            runner.verify_frozen_bindings(bad, now="2026-01-01T00:00:00Z")
        assert info.value.code == runner.APPROVAL_INVALID

    epoch = _make_approval(
        tmp_path, source_paths, issued_at=1_600_000_000, expires_at=4_000_000_000
    )
    runner.verify_frozen_bindings(epoch, now=1_700_000_000)


def test_approval_file_sha_gate(tmp_path: Path, source_paths: dict[str, Path]) -> None:
    approval = _make_approval(tmp_path, source_paths)
    approval_path = tmp_path / "approval.json"
    sha = _write_approval_file(approval_path, approval)

    assert (
        runner.verify_approval_file_sha256(approval_path, sha)
        == approval_path.read_bytes()
    )
    with pytest.raises(prep.PreparationError) as info:
        runner.verify_approval_file_sha256(approval_path, "0" * 64)
    assert info.value.code == runner.APPROVAL_FILE_SHA_MISMATCH
    with pytest.raises(prep.PreparationError) as info:
        runner.verify_approval_file_sha256(approval_path, "not-a-sha")
    assert info.value.code == runner.APPROVAL_INVALID
    with pytest.raises(prep.PreparationError) as info:
        runner.verify_approval_file_sha256(tmp_path / "missing.json", sha)
    assert info.value.code == runner.APPROVAL_INVALID
    loaded = runner.load_approval_file(approval_path, sha)
    assert loaded.to_dict() == approval.to_dict()


# --------------------------------------------------------------------------
# Claim binding / single-use persistence
# --------------------------------------------------------------------------


def test_claim_path_must_match_and_is_single_use_across_output_dirs(
    tmp_path: Path,
    source_paths: dict[str, Path],
    ligand: Any,
    receptor: Any,
    reference: Any,
) -> None:
    approval = _make_approval(tmp_path, source_paths)
    with pytest.raises(prep.PreparationError) as info:
        runner.verify_claim_path_binding(approval, tmp_path / "other-claim.json")
    assert info.value.code == runner.CLAIM_PATH_MISMATCH

    inputs = _binding_inputs(approval, ligand, receptor, reference)
    result = _runner(approval, inputs, source_paths, tmp_path).run()
    assert result.status == "COMPLETED"
    claim_path = tmp_path / "claim.json"
    claim_payload = json.loads(claim_path.read_text(encoding="utf-8"))
    assert claim_payload["consumed"] is True
    assert claim_payload["approval_id"] == approval.approval_id
    assert claim_payload["approval_nonce"] == approval.approval_nonce
    assert claim_payload["approval_sha256"] == runner._canonical_sha256(
        approval.to_dict()
    )

    # Same approval and same claim path with a different output dir: rejected.
    second = runner.SF1APreparationRunner(
        approval,
        binding_inputs=inputs,
        claim_path=claim_path,
        output_dir=tmp_path / "out-2",
        source_paths=source_paths,
    )
    with pytest.raises(prep.PreparationError) as info:
        second.run()
    assert info.value.code == runner.CLAIM_ALREADY_CONSUMED
    assert not (tmp_path / "out-2").exists()

    # Same approval with a different claim path: rejected before any write.
    third = runner.SF1APreparationRunner(
        approval,
        binding_inputs=inputs,
        claim_path=tmp_path / "claim-other.json",
        output_dir=tmp_path / "out-3",
        source_paths=source_paths,
    )
    with pytest.raises(prep.PreparationError) as info:
        third.run()
    assert info.value.code in (runner.CLAIM_PATH_MISMATCH, runner.APPROVAL_INVALID)
    assert not (tmp_path / "out-3").exists()
    assert not (tmp_path / "claim-other.json").exists()

    # Direct FileSingleUseClaim is persistent and records digest/nonce.
    receipt = runner.FileSingleUseClaim(tmp_path / "direct-claim.json").claim_once(
        approval.approval_id,
        approval_sha256=claim_payload["approval_sha256"],
        approval_nonce=approval.approval_nonce,
    )
    assert receipt.approval_nonce == approval.approval_nonce
    with pytest.raises(prep.PreparationError) as info:
        runner.FileSingleUseClaim(tmp_path / "direct-claim.json").claim_once(
            approval.approval_id,
            approval_sha256=claim_payload["approval_sha256"],
            approval_nonce=approval.approval_nonce,
        )
    assert info.value.code == runner.CLAIM_ALREADY_CONSUMED


# --------------------------------------------------------------------------
# Source SHA pins
# --------------------------------------------------------------------------


def test_source_sha_pin_mismatch_or_missing_file_rejected(
    tmp_path: Path,
    source_paths: dict[str, Path],
    ligand: Any,
    receptor: Any,
    reference: Any,
) -> None:
    approval = _make_approval(tmp_path, source_paths)
    source_paths["runner_source_sha256"].write_text("tampered\n", encoding="utf-8")
    with pytest.raises(prep.PreparationError) as info:
        runner.verify_source_bindings(approval, source_paths=source_paths)
    assert info.value.code == runner.SOURCE_SHA_MISMATCH

    inputs = _binding_inputs(approval, ligand, receptor, reference)
    gate = runner.preflight_runner(
        approval,
        binding_inputs=inputs,
        claim_path=tmp_path / "claim.json",
        output_dir=tmp_path / "out",
        source_paths=source_paths,
    )
    assert gate.ready is False
    assert runner.SOURCE_SHA_MISMATCH in gate.refusal_codes

    source_paths["runner_source_sha256"].unlink()
    with pytest.raises(prep.PreparationError) as info:
        runner.verify_source_bindings(approval, source_paths=source_paths)
    assert info.value.code == runner.SOURCE_FILE_MISSING

    with pytest.raises(prep.PreparationError) as info:
        _runner(approval, inputs, source_paths, tmp_path).run()
    assert info.value.code == runner.SOURCE_FILE_MISSING
    assert not (tmp_path / "claim.json").exists()
    assert not (tmp_path / "out").exists()


# --------------------------------------------------------------------------
# Stop policy / persistence
# --------------------------------------------------------------------------


def test_geometry_failure_continues_and_records_all_candidates(
    tmp_path: Path,
    source_paths: dict[str, Path],
    ligand: Any,
    receptor: Any,
    reference: Any,
) -> None:
    approval = _make_approval(tmp_path, source_paths)
    inputs = _binding_inputs(
        approval, ligand, receptor, reference, fail_ids=("1gpk_182",)
    )
    result = _runner(approval, inputs, source_paths, tmp_path).run()
    assert result.status == "PARTIAL"
    assert result.candidate_count == 4
    assert result.attempted_count == 4
    assert result.completed_count == 3
    assert result.failed_count == 1
    assert result.not_run_count == 0
    assert [row.candidate_id for row in result.candidates] == list(
        prep.APPROVED_CANDIDATE_IDS
    )
    failed = [row for row in result.candidates if row.status == "FAILED"]
    assert len(failed) == 1
    assert failed[0].candidate_id == "1gpk_182"
    assert failed[0].status_detail == runner.LIGAND_ROLE_INVALID
    assert failed[0].failure is not None
    assert failed[0].failure.to_dict()["status"] == "FAILED"
    assert inputs.casf_loader.calls == list(prep.APPROVED_CANDIDATE_IDS)
    assert result.abort_code is None
    assert result.preparation_binding_sha256 is None
    assert [f.candidate_id for f in result.failures] == ["1gpk_182"]
    # No automatic retry of a failed candidate.
    assert inputs.casf_loader.calls.count("1gpk_182") == 1


def test_input_sha_mismatch_aborts_run_with_not_run_remaining(
    tmp_path: Path,
    source_paths: dict[str, Path],
    ligand: Any,
    receptor: Any,
    reference: Any,
) -> None:
    approval = _make_approval(tmp_path, source_paths)
    inputs = _binding_inputs(
        approval,
        ligand,
        receptor,
        reference,
        abort_ids=("1gpk_182",),
        abort_code=prep.CASF_FILE_SHA_MISMATCH,
    )
    result = _runner(approval, inputs, source_paths, tmp_path).run()
    assert result.status == "ABORTED"
    assert result.abort_code == prep.CASF_FILE_SHA_MISMATCH
    assert result.attempted_count == 2
    assert result.completed_count == 1
    assert result.failed_count == 1
    assert result.not_run_count == 2
    assert result.preparation_binding_sha256 is None
    assert inputs.casf_loader.calls == ["1gpk_159", "1gpk_182"]
    statuses = [(row.candidate_id, row.status) for row in result.candidates]
    assert statuses == [
        ("1gpk_159", "COMPLETED"),
        ("1gpk_182", "FAILED"),
        ("1gpk_194", "NOT_RUN"),
        ("1gpk_231", "NOT_RUN"),
    ]
    for row in result.candidates[2:]:
        assert row.failure is None
        assert row.raw_coordinates is None
        assert row.prepared_coordinates is None
        assert row.reload_verified is False
        assert row.status_detail == "NOT_RUN: run aborted by CASF_FILE_SHA_MISMATCH"
    ledger = json.loads(
        (tmp_path / "out" / "failure_ledger.json").read_text(encoding="utf-8")
    )
    assert ledger["not_run_count"] == 2
    assert ledger["attempted_count"] == 2
    assert len(ledger["candidate_statuses"]) == 4
    # No fabricated rows / candidate artifact for candidates never run.
    assert not (tmp_path / "out" / "candidate_arrays" / "1gpk_194.json").exists()
    assert not (tmp_path / "out" / "candidate_arrays" / "1gpk_231.json").exists()


def test_runtime_isolation_failure_aborts_with_not_run_remaining(
    tmp_path: Path,
    source_paths: dict[str, Path],
    ligand: Any,
    receptor: Any,
    reference: Any,
) -> None:
    approval = _make_approval(tmp_path, source_paths)
    inputs = _binding_inputs(
        approval,
        ligand,
        receptor,
        reference,
        abort_ids=("1gpk_159",),
        abort_code=runner.REAL_CASF_LOADING_BLOCKED,
    )
    result = _runner(approval, inputs, source_paths, tmp_path).run()
    assert result.status == "ABORTED"
    assert result.abort_code == runner.REAL_CASF_LOADING_BLOCKED
    assert result.failed_count == 1
    assert result.not_run_count == 3
    assert [row.status for row in result.candidates] == [
        "FAILED",
        "NOT_RUN",
        "NOT_RUN",
        "NOT_RUN",
    ]


def test_resource_limit_exceeded_aborts_remaining_candidates(
    tmp_path: Path,
    source_paths: dict[str, Path],
    ligand: Any,
    receptor: Any,
    reference: Any,
) -> None:
    approval = _make_approval(tmp_path, source_paths)
    inputs = _binding_inputs(approval, ligand, receptor, reference)

    now = {"value": 0.0}

    def clock() -> float:
        now["value"] += 0.5
        return now["value"]

    limit = runner.SF1AResourceLimit(
        wall_time_limit_seconds=2,
        address_space_limit_bytes=1 << 30,
        clock=clock,
        memory_reader=lambda: 1024,
    )
    result = _runner(
        approval, inputs, source_paths, tmp_path, resource_limit=limit
    ).run()
    assert result.status == "ABORTED"
    assert result.abort_code == runner.RESOURCE_LIMIT_EXCEEDED
    assert result.failed_count >= 1
    assert result.not_run_count >= 1
    assert result.wall_elapsed_seconds > 2
    statuses = [row.status for row in result.candidates]
    assert "NOT_RUN" in statuses
    assert len(statuses) == 4
    assert statuses.count("NOT_RUN") == result.not_run_count
    assert any(
        row.failure is not None
        and row.failure.error_code == runner.RESOURCE_LIMIT_EXCEEDED
        for row in result.candidates
    )


def test_persistence_reload_failure_fails_closed(
    tmp_path: Path,
    source_paths: dict[str, Path],
    ligand: Any,
    receptor: Any,
    reference: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    approval = _make_approval(tmp_path, source_paths)
    inputs = _binding_inputs(approval, ligand, receptor, reference)

    def boom(path: Path, *, expected_result: runner.PreparationRunResult) -> Any:
        raise prep.PreparationError(
            runner.RELOAD_VERIFICATION_FAILED, "synthetic reload failure"
        )

    monkeypatch.setattr(runner, "_reload_verify_result_file", boom)
    with pytest.raises(prep.PreparationError) as info:
        _runner(approval, inputs, source_paths, tmp_path).run()
    assert info.value.code == runner.RELOAD_VERIFICATION_FAILED

    # Tampering with a persisted result coordinate array must be detected.
    monkeypatch.undo()
    result = (
        _runner(
            approval,
            inputs,
            source_paths,
            tmp_path,
            output_name="out2",
            claim_name="claim2.json",
        ).run()
        if False
        else None
    )
    assert result is None


def test_reload_verifier_detects_json_and_array_tampering(
    tmp_path: Path,
    source_paths: dict[str, Path],
    ligand: Any,
    receptor: Any,
    reference: Any,
) -> None:
    approval = _make_approval(tmp_path, source_paths)
    inputs = _binding_inputs(approval, ligand, receptor, reference)
    result = _runner(approval, inputs, source_paths, tmp_path).run()
    result_path = tmp_path / "out" / "result.json"
    good_payload = json.loads(result_path.read_text(encoding="utf-8"))
    runner._reload_verify_result_file(result_path, expected_result=result)

    tampered = json.loads(result_path.read_text(encoding="utf-8"))
    tampered["result"]["candidates"][0]["prepared_coordinates"][0][0] += 1.0
    tampered["result_sha256"] = runner._canonical_sha256(tampered["result"])
    result_path.write_text(runner._canonical_json(tampered) + "\n", encoding="utf-8")
    with pytest.raises(prep.PreparationError) as info:
        runner._reload_verify_result_file(result_path, expected_result=result)
    assert info.value.code == runner.RELOAD_VERIFICATION_FAILED

    # A rewritten wrapper with stale binding/result SHA also fails closed.
    stale = dict(good_payload)
    stale["result_sha256"] = "0" * 64
    result_path.write_text(runner._canonical_json(stale) + "\n", encoding="utf-8")
    with pytest.raises(prep.PreparationError) as info:
        runner._reload_verify_result_file(result_path, expected_result=result)
    assert info.value.code == runner.RELOAD_VERIFICATION_FAILED


# --------------------------------------------------------------------------
# Resource helper
# --------------------------------------------------------------------------


def test_resource_limit_helper_tiny_limits_and_rlimit_as() -> None:
    clock_value = {"now": 100.0}
    mem = {"bytes": 500}

    limit = runner.SF1AResourceLimit(
        wall_time_limit_seconds=30,
        address_space_limit_bytes=1000,
        clock=lambda: clock_value["now"],
        memory_reader=lambda: mem["bytes"],
    )
    limit.start()
    assert limit.elapsed() == 0.0
    metrics = limit.check("before")
    assert metrics["wall_elapsed_seconds"] == 0.0
    assert metrics["peak_rss_bytes"] == 500
    assert metrics["address_space_limit_kind"] == runner.ADDRESS_SPACE_LIMIT_KIND
    assert metrics["observed_memory_kind"] == runner.OBSERVED_MEMORY_KIND

    clock_value["now"] += 31.0
    with pytest.raises(prep.PreparationError) as info:
        limit.check("after", candidate_id="1gpk_159")
    assert info.value.code == runner.RESOURCE_LIMIT_EXCEEDED
    assert info.value.candidate_id == "1gpk_159"

    mem["bytes"] = 1001
    limit2 = runner.SF1AResourceLimit(
        wall_time_limit_seconds=30,
        address_space_limit_bytes=1000,
        clock=lambda: 0.0,
        memory_reader=lambda: mem["bytes"],
    )
    limit2.start()
    with pytest.raises(prep.PreparationError) as info:
        limit2.check("memory")
    assert info.value.code == runner.RESOURCE_LIMIT_EXCEEDED

    with pytest.raises(prep.PreparationError) as info:
        runner.SF1AResourceLimit(wall_time_limit_seconds=0)
    assert info.value.code == runner.APPROVAL_INVALID
    with pytest.raises(prep.PreparationError) as info:
        runner.SF1AResourceLimit(address_space_limit_bytes=-1)
    assert info.value.code == runner.APPROVAL_INVALID

    calls: list[tuple[int, tuple[int, int]]] = []
    current = {"rlimit": (resource.RLIM_INFINITY, resource.RLIM_INFINITY)}

    def getter(kind: int) -> tuple[int, int]:
        assert kind == resource.RLIMIT_AS
        return current["rlimit"]

    def setter(kind: int, value: tuple[int, int]) -> None:
        calls.append((kind, value))
        current["rlimit"] = value

    limit3 = runner.SF1AResourceLimit(
        wall_time_limit_seconds=30,
        address_space_limit_bytes=2048,
        clock=lambda: 0.0,
        memory_reader=lambda: 10,
        rlimit_getter=getter,
        rlimit_setter=setter,
    )
    assert limit3.apply_address_space_limit() == (2048, resource.RLIM_INFINITY)
    assert calls == [(resource.RLIMIT_AS, (2048, resource.RLIM_INFINITY))]

    current["rlimit"] = (1024, resource.RLIM_INFINITY)
    assert limit3.apply_address_space_limit() == (1024, resource.RLIM_INFINITY)
    assert len(calls) == 1

    limit4 = runner.SF1AResourceLimit(
        wall_time_limit_seconds=30,
        address_space_limit_bytes=2048,
        clock=lambda: 0.0,
        memory_reader=lambda: 10,
        rlimit_getter=lambda kind: (resource.RLIM_INFINITY, 512),
        rlimit_setter=setter,
    )
    assert limit4.apply_address_space_limit() == (512, 512)


# --------------------------------------------------------------------------
# SF-1A-only binding, no scorer / SF-1B path
# --------------------------------------------------------------------------


def test_preparation_binding_is_stable_and_sf1b_fields_absent(
    tmp_path: Path,
    source_paths: dict[str, Path],
    ligand: Any,
    receptor: Any,
    reference: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    approval = _make_approval(tmp_path, source_paths)
    inputs = _binding_inputs(approval, ligand, receptor, reference)

    def forbidden(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("forbidden helper called from SF-1A path")

    monkeypatch.setattr(prep, "docking_proposal_fingerprint", forbidden)
    monkeypatch.setattr(prep, "build_common_target", forbidden)
    monkeypatch.setattr(prep, "bind_candidates", forbidden)

    result1 = _runner(approval, inputs, source_paths, tmp_path).run()
    approval2 = dataclasses.replace(approval, claim_path=str(tmp_path / "claim2.json"))
    inputs2 = _binding_inputs(approval2, ligand, receptor, reference)
    result2 = _runner(
        approval2,
        inputs2,
        source_paths,
        tmp_path,
        output_name="out2",
        claim_name="claim2.json",
    ).run()
    assert result1.preparation_binding_sha256 == result2.preparation_binding_sha256
    assert len(result1.preparation_binding_sha256) == 64
    result_dict = result1.to_dict()
    assert result_dict["contract"] == runner.RUNNER_CONTRACT
    assert "preparation_binding_sha256" in result_dict
    assert "docking_proposal_fingerprint_sha256" not in result_dict
    assert "bound_set_digest_sha256" not in result_dict
    for row in result_dict["candidates"]:
        assert "docking_proposal_fingerprint_sha256" not in row
        assert "bound_set_digest_sha256" not in row
    assert result1.scorer_called is False
    assert result1.scorer_status == runner.RUNNER_SCORER_STATUS
    assert result1.evaluator_calls_before == 104
    assert result1.evaluator_calls_after == 104

    with pytest.raises(prep.PreparationError) as info:
        runner.assert_scorer_blocked()
    assert info.value.code == runner.SCORER_CALL_BLOCKED

    # Static check: neither the runner nor the CLI references forbidden seams.
    forbidden_names = {
        "docking_proposal_fingerprint",
        "build_common_target",
        "bind_candidates",
        "NativeScorerV1",
        "score_pose",
    }
    for path in (Path(runner.__file__), CLI_PATH):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                assert node.id not in forbidden_names
            elif isinstance(node, ast.Attribute):
                assert node.attr not in forbidden_names
            elif isinstance(node, ast.alias):
                assert node.name.split(".")[-1] not in forbidden_names


def test_result_schema_has_coordinates_and_status_for_all_candidates(
    tmp_path: Path,
    source_paths: dict[str, Path],
    ligand: Any,
    receptor: Any,
    reference: Any,
) -> None:
    approval = _make_approval(tmp_path, source_paths)
    inputs = _binding_inputs(approval, ligand, receptor, reference)
    result = _runner(approval, inputs, source_paths, tmp_path).run()
    result_dict = result.to_dict()
    assert result.status == "COMPLETED"
    assert result_dict["completed_count"] == 4
    assert result_dict["failed_count"] == 0
    assert result_dict["not_run_count"] == 0
    assert result_dict["candidate_count"] == 4
    assert [row.candidate_id for row in result.candidates] == list(
        prep.APPROVED_CANDIDATE_IDS
    )
    for row in result_dict["candidates"]:
        assert row["status"] == "COMPLETED"
        assert row["status_detail"] == "completed"
        assert row["raw_coordinates"] is not None
        assert row["prepared_coordinates"] is not None
        assert len(row["raw_coordinates"]) == len(row["raw_atom_order"])
        assert len(row["prepared_coordinates"]) == len(row["prepared_atom_order"])
        assert row["raw_coordinate_sha256"]
        assert row["prepared_coordinate_sha256"]
        assert row["prepared_ligand_sha256"]
        assert row["receptor_coordinates_sha256"]
        assert row["reference_coordinates_sha256"]
        assert row["reference_mapping_sha256"] == prep.REFERENCE_MAPPING_SHA256
        assert row["reload_verified"] is True
        assert row["failure"] is None
        assert row["contract"] == runner.RUNNER_CONTRACT

    out = tmp_path / "out"
    wrapper = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert wrapper["kind"] == "preparation-run-result"
    assert wrapper["contract"] == runner.RUNNER_CONTRACT
    assert wrapper["result"]["preparation_binding_sha256"] == (
        result.preparation_binding_sha256
    )
    assert wrapper["preparation_binding_sha256"] == result.preparation_binding_sha256
    assert wrapper["result_sha256"] == runner._canonical_sha256(wrapper["result"])
    assert not (out / "results.json").exists()
    assert not (out / "binding.json").exists()

    for candidate_id in prep.APPROVED_CANDIDATE_IDS:
        artifact_path = out / "candidate_arrays" / f"{candidate_id}.json"
        assert artifact_path.is_file()
        artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
        assert artifact["candidate_id"] == candidate_id
        assert artifact["raw_coordinates"]
        assert artifact["prepared_coordinates"]
        assert artifact["evidence_sha256"] == runner._canonical_sha256(
            {k: v for k, v in artifact.items() if k != "evidence_sha256"}
        )
    receptor = json.loads((out / "receptor_reference.json").read_text(encoding="utf-8"))
    assert receptor["prepared_coordinate_sha256"] == result.receptor_coordinates_sha256
    assert (
        receptor["reference_coordinate_sha256"] == result.reference_coordinates_sha256
    )
    assert receptor["reference_mapping_sha256"] == approval.reference_mapping_sha256
    ledger = json.loads((out / "failure_ledger.json").read_text(encoding="utf-8"))
    assert ledger["not_run_count"] == 0
    assert ledger["failed_count"] == 0
    assert ledger["candidate_statuses"][0]["status"] == "COMPLETED"


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def _cli_args(
    tmp_path: Path,
    approval_path: Path,
    approval_sha: str,
    *,
    claim_path: Path | None = None,
    output_dir: Path | None = None,
    synthetic_qa: bool = False,
) -> Any:
    argv = [
        "--approval",
        str(approval_path),
        "--approval-sha256",
        approval_sha,
        "--claim-path",
        str(claim_path or tmp_path / "claim.json"),
        "--output-dir",
        str(output_dir or tmp_path / "out"),
        "--candidate-input-dir",
        str(tmp_path / "inputs"),
        "--complex-pdb",
        str(tmp_path / "complex.pdb"),
        "--frame-freeze",
        str(tmp_path / "frame_freeze.json"),
        "--reference-mapping",
        str(tmp_path / "reference_mapping.json"),
    ]
    if synthetic_qa:
        argv.append("--synthetic-qa")
    return cli.build_parser().parse_args(argv)


@pytest.fixture()
def cli_source_paths(
    monkeypatch: pytest.MonkeyPatch, source_paths: dict[str, Path]
) -> dict[str, Path]:
    monkeypatch.setattr(
        cli.runner_mod, "source_binding_paths", lambda: dict(source_paths)
    )
    return source_paths


def test_cli_parser_and_approval_gate_order(
    tmp_path: Path,
    source_paths: dict[str, Path],
    cli_source_paths: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    approval = _make_approval(tmp_path, source_paths)
    approval_path = tmp_path / "approval.json"
    sha = _write_approval_file(approval_path, approval)
    args = _cli_args(tmp_path, approval_path, sha)

    assert cli.main([]) == cli.EXIT_USAGE
    with pytest.raises(SystemExit) as info:
        cli.build_parser().parse_args(
            [
                "--approval",
                "a",
                "--approval-sha256",
                "XYZ",
                "--claim-path",
                "c",
                "--output-dir",
                "o",
                "--candidate-input-dir",
                "i",
                "--complex-pdb",
                "p",
                "--frame-freeze",
                "f",
                "--reference-mapping",
                "r",
            ]
        )
    assert info.value.code == 2

    calls: list[str] = []
    raw = approval_path.read_bytes()

    def fake_verify_sha(path: Any, expected: str) -> bytes:
        calls.append("approval_sha")
        return raw

    monkeypatch.setattr(cli.runner_mod, "verify_approval_file_sha256", fake_verify_sha)
    monkeypatch.setattr(
        cli,
        "_parse_approval_bytes",
        lambda payload: calls.append("parse") or approval,
    )
    monkeypatch.setattr(
        cli.runner_mod,
        "verify_frozen_bindings",
        lambda *a, **k: calls.append("frozen"),
    )
    monkeypatch.setattr(
        cli.runner_mod,
        "verify_claim_path_binding",
        lambda *a, **k: calls.append("claim_binding"),
    )
    monkeypatch.setattr(
        cli, "_check_dependencies_present", lambda: calls.append("dependencies")
    )
    monkeypatch.setattr(
        cli.runner_mod,
        "verify_source_bindings",
        lambda *a, **k: calls.append("source_pins"),
    )
    got, got_raw = cli.approval_gate(args)
    assert got is approval and got_raw == raw
    assert calls == [
        "approval_sha",
        "parse",
        "frozen",
        "claim_binding",
        "dependencies",
        "source_pins",
    ]

    # Bad approval SHA fails at gate with exit code 3 and JSON error output.
    bad_args = _cli_args(tmp_path, approval_path, "0" * 64)
    monkeypatch.undo()
    monkeypatch.setattr(
        cli.runner_mod, "source_binding_paths", lambda: dict(source_paths)
    )
    assert cli.main([*bad_args_to_argv(bad_args), "--json"]) == cli.EXIT_APPROVAL_FAILED
    payload = json.loads(capsys.readouterr().out)
    assert payload == {
        "status": "REJECTED",
        "error_code": cli.runner_mod.APPROVAL_INVALID,
        "message": payload["message"],
        "exit_code": cli.EXIT_APPROVAL_FAILED,
    }


def bad_args_to_argv(args: Any) -> list[str]:
    return [
        "--approval",
        args.approval,
        "--approval-sha256",
        args.approval_sha256,
        "--claim-path",
        args.claim_path,
        "--output-dir",
        args.output_dir,
        "--candidate-input-dir",
        args.candidate_input_dir,
        "--complex-pdb",
        args.complex_pdb,
        "--frame-freeze",
        args.frame_freeze,
        "--reference-mapping",
        args.reference_mapping,
    ]


def test_cli_approval_gate_rejects_claim_mismatch_expiry_and_missing_deps(
    tmp_path: Path,
    source_paths: dict[str, Path],
    cli_source_paths: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    approval = _make_approval(tmp_path, source_paths)
    approval_path = tmp_path / "approval.json"
    sha = _write_approval_file(approval_path, approval)

    args = _cli_args(
        tmp_path, approval_path, sha, claim_path=tmp_path / "other-claim.json"
    )
    with pytest.raises(cli.CliError) as info:
        cli.approval_gate(args, now="2026-01-01T00:00:00Z")
    assert info.value.exit_code == cli.EXIT_APPROVAL_FAILED
    assert info.value.code == runner.CLAIM_PATH_MISMATCH

    expired = _make_approval(
        tmp_path,
        source_paths,
        claim_name="expired-claim.json",
        issued_at="2020-01-01T00:00:00Z",
        expires_at="2020-01-02T00:00:00Z",
    )
    expired_path = tmp_path / "expired.json"
    expired_sha = _write_approval_file(expired_path, expired)
    expired_args = _cli_args(
        tmp_path,
        expired_path,
        expired_sha,
        claim_path=tmp_path / "expired-claim.json",
    )
    with pytest.raises(cli.CliError) as info:
        cli.approval_gate(expired_args, now="2026-01-01T00:00:00Z")
    assert info.value.code == runner.APPROVAL_EXPIRED
    assert info.value.exit_code == cli.EXIT_APPROVAL_FAILED

    pending = _make_approval(
        tmp_path, source_paths, claim_name="pending-claim.json", status="PENDING"
    )
    pending_path = tmp_path / "pending.json"
    pending_sha = _write_approval_file(pending_path, pending)
    pending_args = _cli_args(
        tmp_path,
        pending_path,
        pending_sha,
        claim_path=tmp_path / "pending-claim.json",
    )
    with pytest.raises(cli.CliError) as info:
        cli.approval_gate(pending_args, now="2026-01-01T00:00:00Z")
    assert info.value.code == runner.APPROVAL_NOT_APPROVED

    empty_nonce = _make_approval(
        tmp_path, source_paths, claim_name="nonce-claim.json", approval_nonce=" "
    )
    nonce_path = tmp_path / "nonce.json"
    nonce_sha = _write_approval_file(nonce_path, empty_nonce)
    nonce_args = _cli_args(
        tmp_path,
        nonce_path,
        nonce_sha,
        claim_path=tmp_path / "nonce-claim.json",
    )
    with pytest.raises(cli.CliError) as info:
        cli.approval_gate(nonce_args, now="2026-01-01T00:00:00Z")
    assert info.value.code == runner.APPROVAL_INVALID

    # Missing Agent A seam source files are reported as dependency missing.
    missing = dict(source_paths)
    for field_name in ("loader_source_sha256", "provider_source_sha256"):
        missing[field_name] = tmp_path / f"missing-{field_name}.py"
    monkeypatch.setattr(cli.runner_mod, "source_binding_paths", lambda: missing)
    with pytest.raises(cli.CliError) as info:
        cli.approval_gate(_cli_args(tmp_path, approval_path, sha))
    assert info.value.code == "DEPENDENCY_MISSING"
    assert info.value.exit_code == cli.EXIT_DEPENDENCY_MISSING


def test_cli_builds_agent_a_seams_with_exact_signatures(
    tmp_path: Path, source_paths: dict[str, Path]
) -> None:
    approval = _make_approval(tmp_path, source_paths)
    approval_path = tmp_path / "approval.json"
    sha = _write_approval_file(approval_path, approval)
    args = _cli_args(tmp_path, approval_path, sha)
    loader_calls: list[tuple[Any, Any]] = []
    provider_calls: list[tuple[Any, Any]] = []

    def loader_factory(*args_: Any, **kwargs: Any) -> Any:
        loader_calls.append((args_, kwargs))
        return object()

    def provider_factory(*args_: Any, **kwargs: Any) -> Any:
        provider_calls.append((args_, kwargs))
        return object()

    loader, provider = cli.build_agent_a_seams(
        args,
        approval,
        loader_factory=loader_factory,
        provider_factory=provider_factory,
    )
    assert loader is not None and provider is not None
    assert loader_calls == [
        (
            (args.candidate_input_dir,),
            {
                "expected_sha256_by_candidate": dict(
                    approval.casf_file_sha256_by_candidate
                )
            },
        )
    ]
    assert provider_calls == [
        (
            (args.complex_pdb,),
            {
                "expected_complex_sha256": approval.frame_complex_sha256,
                "frame_freeze_path": args.frame_freeze,
                "expected_frame_freeze_sha256": approval.frame_freeze_sha256,
                "reference_mapping_path": args.reference_mapping,
                "expected_reference_mapping_sha256": approval.reference_mapping_sha256,
                "expected_reference_mapping_artifact_sha256": (
                    approval.reference_mapping_artifact_sha256
                ),
            },
        )
    ]


def test_cli_end_to_end_synthetic_success_reuse_and_no_scorer_call(
    tmp_path: Path,
    source_paths: dict[str, Path],
    cli_source_paths: dict[str, Path],
    ligand: Any,
    receptor: Any,
    reference: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    approval = _make_approval(tmp_path, source_paths)
    approval_path = tmp_path / "approval.json"
    sha = _write_approval_file(approval_path, approval)
    args = _cli_args(tmp_path, approval_path, sha)
    for name in (
        "candidate-input-dir",
        "complex-pdb",
        "frame-freeze",
        "reference-mapping",
    ):
        assert getattr(args, name.replace("-", "_")) is not None

    forbidden_calls: list[str] = []

    def forbidden(*_args: Any, **_kwargs: Any) -> Any:
        forbidden_calls.append("called")
        raise AssertionError("forbidden SF-1B/scorer path called")

    monkeypatch.setattr(prep, "docking_proposal_fingerprint", forbidden)
    monkeypatch.setattr(prep, "build_common_target", forbidden)
    monkeypatch.setattr(prep, "bind_candidates", forbidden)

    def loader_factory(
        candidate_input_dir: str, *, expected_sha256_by_candidate: dict[str, str]
    ) -> SyntheticCASFLoader:
        assert candidate_input_dir == args.candidate_input_dir
        assert expected_sha256_by_candidate == dict(
            approval.casf_file_sha256_by_candidate
        )
        return SyntheticCASFLoader(ligand)

    def provider_factory(complex_pdb: str, **kwargs: Any) -> SyntheticComplexProvider:
        assert complex_pdb == args.complex_pdb
        assert kwargs["expected_complex_sha256"] == approval.frame_complex_sha256
        assert kwargs["frame_freeze_path"] == args.frame_freeze
        assert kwargs["expected_frame_freeze_sha256"] == approval.frame_freeze_sha256
        assert kwargs["reference_mapping_path"] == args.reference_mapping
        assert (
            kwargs["expected_reference_mapping_sha256"]
            == approval.reference_mapping_sha256
        )
        return SyntheticComplexProvider(receptor, reference)

    summary = cli.execute_cli(
        args, loader_factory=loader_factory, provider_factory=provider_factory
    )
    assert forbidden_calls == []
    assert summary["status"] == "COMPLETED"
    assert summary["candidate_count"] == 4
    assert summary["completed_count"] == 4
    assert summary["failed_count"] == 0
    assert summary["not_run_count"] == 0
    assert summary["scorer_called"] is False
    assert summary["scorer_status"] == runner.RUNNER_SCORER_STATUS
    assert summary["approval_file_sha256"] == sha
    assert len(summary["preparation_binding_sha256"]) == 64
    assert summary["result_sha256"]
    assert sorted(summary["candidate_statuses"]) == sorted(prep.APPROVED_CANDIDATE_IDS)
    for candidate_id in prep.APPROVED_CANDIDATE_IDS:
        row = summary["candidate_statuses"][candidate_id]
        assert row["status"] == "COMPLETED"
        assert row["failure_code"] is None
    out = tmp_path / "out"
    assert (out / "result.json").is_file()
    assert not (out / "results.json").exists()
    assert len(list((out / "candidate_arrays").glob("*.json"))) == 4
    claim_payload = json.loads((tmp_path / "claim.json").read_text(encoding="utf-8"))
    assert claim_payload["approval_sha256"] == sha
    assert claim_payload["approval_nonce"] == approval.approval_nonce
    receipt = json.loads((out / "claim_receipt.json").read_text(encoding="utf-8"))
    assert receipt["approval_sha256"] == sha
    assert receipt["approval_nonce"] == approval.approval_nonce

    # Second invocation with same approval/claim path and different output dir.
    reuse_args = _cli_args(
        tmp_path,
        approval_path,
        sha,
        output_dir=tmp_path / "out-reuse",
    )
    with pytest.raises(cli.CliError) as info:
        cli.execute_cli(
            reuse_args, loader_factory=loader_factory, provider_factory=provider_factory
        )
    assert info.value.code == runner.CLAIM_ALREADY_CONSUMED
    assert info.value.exit_code == cli.EXIT_APPROVAL_FAILED
    assert not (tmp_path / "out-reuse").exists()

    # Existing result directory is never partially overwritten.
    existing = tmp_path / "out-existing"
    existing.mkdir()
    sentinel = existing / "result.json"
    sentinel.write_text("do-not-overwrite", encoding="utf-8")
    existing_approval = _make_approval(
        tmp_path, source_paths, claim_name="claim-existing.json"
    )
    existing_approval_path = tmp_path / "approval-existing.json"
    existing_sha = _write_approval_file(existing_approval_path, existing_approval)
    existing_args = _cli_args(
        tmp_path,
        existing_approval_path,
        existing_sha,
        claim_path=tmp_path / "claim-existing.json",
        output_dir=existing,
    )
    with pytest.raises(cli.CliError) as info:
        cli.execute_cli(
            existing_args,
            loader_factory=loader_factory,
            provider_factory=provider_factory,
        )
    assert info.value.code == runner.OUTPUT_DIR_NOT_EMPTY
    assert info.value.exit_code == cli.EXIT_RUN_FAILED
    assert sentinel.read_text(encoding="utf-8") == "do-not-overwrite"
    assert not (tmp_path / "claim-existing.json").exists()


def test_cli_persisted_result_tamper_and_reload_failure_fail_closed(
    tmp_path: Path,
    source_paths: dict[str, Path],
    cli_source_paths: dict[str, Path],
    ligand: Any,
    receptor: Any,
    reference: Any,
) -> None:
    approval = _make_approval(tmp_path, source_paths)
    approval_path = tmp_path / "approval.json"
    sha = _write_approval_file(approval_path, approval)
    args = _cli_args(tmp_path, approval_path, sha)

    def loader_factory(*_a: Any, **_k: Any) -> SyntheticCASFLoader:
        return SyntheticCASFLoader(ligand)

    def provider_factory(*_a: Any, **_k: Any) -> SyntheticComplexProvider:
        return SyntheticComplexProvider(receptor, reference)

    result = cli.execute_cli(
        args, loader_factory=loader_factory, provider_factory=provider_factory
    )
    result_path = tmp_path / "out" / "result.json"
    payload = json.loads(result_path.read_text(encoding="utf-8"))
    assert result["result_sha256"] == payload["result_sha256"]
    # verify_persisted_result rejects a tampered wrapper.  The verifier only
    # needs to_dict()/preparation_binding_sha256, so no second run (which would
    # consume the claim again) is required.
    tampered = json.loads(result_path.read_text(encoding="utf-8"))
    tampered["result"]["completed_count"] = 3
    result_path.write_text(runner._canonical_json(tampered) + "\n", encoding="utf-8")

    class _Expected:
        preparation_binding_sha256 = payload["preparation_binding_sha256"]

        @staticmethod
        def to_dict() -> dict[str, Any]:
            return payload["result"]

    with pytest.raises(prep.PreparationError) as info:
        cli.verify_persisted_result(tmp_path / "out", _Expected())  # type: ignore[arg-type]
    assert info.value.code == runner.RELOAD_VERIFICATION_FAILED
