"""Synthetic end-to-end tests for the SF-1B -> SF-1C product bridge (Wave 13).

An SF-1A run is created with the production runner and synthetic RDKit
molecules only.  The bridge then builds the product scoring context, candidate
pose inputs, DockingProposal objects, and pure worker request payloads.  No
real molecular data is opened and no scorer or worker is invoked.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import torch
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import authority
from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner
from betelgeuze_engine_v2.docking import r7_sf1b_prepared_context as sf1b
from betelgeuze_engine_v2.docking import r7_sf1a_artifact_store as store
from betelgeuze_engine_v2.docking import r7_sf1b_sf1c_product_bridge as bridge
from betelgeuze_engine_v2.docking.external_real_scorer_inputs import (
    NativeExtensionIdentityPin,
    ScorerBackendReceiptBinding,
    ScorerIdentityPin,
    REAL_SCORER_MODULE,
    REAL_SCORER_QUALNAME,
)
from betelgeuze_engine_v2.docking.external_scorer_connector import (
    create_candidate_scorer_binding,
)
from betelgeuze_engine_v2.docking.external_scoring_context import (
    ExternalLigandTopology,
    ExternalReferenceBinding,
    ExternalScoringContext,
    create_external_scoring_context,
)
from betelgeuze_engine_v2.docking.proposals import DockingProposal
from betelgeuze_engine_v2.docking.scorer_v1 import (
    ScorerBackend,
    ScorerBackendOptions,
    ScorerBackendReceipt,
    ScorerV1Config,
)

SYNTHETIC_LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _embed_ligand() -> Any:
    mol = Chem.AddHs(Chem.MolFromSmiles(SYNTHETIC_LIGAND_SMILES))
    assert AllChem.EmbedMolecule(mol, randomSeed=17) >= 0
    AllChem.MMFFOptimizeMolecule(mol)
    return mol


def _embed_receptor() -> Any:
    mol = Chem.MolFromSmiles("CCO")
    assert mol is not None
    assert AllChem.EmbedMolecule(mol, randomSeed=23) >= 0
    AllChem.MMFFOptimizeMolecule(mol)
    return mol


class _SyntheticLoader:
    def __init__(self, ligand: Any) -> None:
        self.ligand = ligand

    def load(self, *, candidate_id: str, expected_sha256: str) -> Any:
        assert expected_sha256 == prep.FROZEN_CASF_FILE_SHA256[candidate_id]
        pocket = Chem.MolFromSmiles("CCO")
        assert pocket is not None
        AllChem.EmbedMolecule(pocket, randomSeed=29)
        return runner.CASFTwoMolTuple(
            candidate_id=candidate_id,
            file_sha256=expected_sha256,
            ligand_molecule=Chem.Mol(self.ligand),
            pocket_molecule=pocket,
        )


class _SyntheticProvider:
    def __init__(self, receptor: Any, reference: Any) -> None:
        self.receptor = receptor
        self.reference = reference

    def load(self) -> Any:
        return runner.FrozenComplexInput(
            complex_file_sha256=prep.FRAME_COMPLEX_SHA256,
            frame_freeze_sha256=prep.FRAME_FREEZE_SHA256,
            reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
            receptor_molecule=Chem.Mol(self.receptor),
            pocket_atom_indices=(0, 1),
            reference_molecule=Chem.Mol(self.reference),
        )


def _make_approval(
    tmp_path: Path, source_paths: dict[str, Path]
) -> runner.SF1AApprovalArtifact:
    kwargs: dict[str, Any] = {
        "approval_id": "sf1a-approval-synthetic",
        "status": "APPROVED",
        "approval_message_id": "msg-synthetic-approval-1",
        "approval_nonce": "nonce-synthetic-single-use-1",
        "claim_path": str(tmp_path / "claim.json"),
        "issued_at": "2020-01-01T00:00:00Z",
        "expires_at": "2099-01-01T00:00:00Z",
    }
    for field in runner.SOURCE_BINDING_FIELDS:
        kwargs[field] = hashlib.sha256(source_paths[field].read_bytes()).hexdigest()
    return runner.SF1AApprovalArtifact(**kwargs)


@pytest.fixture()
def prepared_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    ligand = _embed_ligand()
    receptor = _embed_receptor()
    reference = Chem.RemoveHs(ligand)
    source_paths: dict[str, Path] = {}
    for field in runner.SOURCE_BINDING_FIELDS:
        path = tmp_path / f"synthetic-{field}.txt"
        path.write_text(f"synthetic source for {field}\n", encoding="utf-8")
        source_paths[field] = path
    approval = _make_approval(tmp_path, source_paths)
    real_verify = runner.verify_source_bindings

    def fake_verify(approval_obj: Any, *, source_paths: dict[str, Path] | None = None) -> None:
        real_verify(
            approval_obj,
            source_paths=source_paths if source_paths is not None else fixture_paths,
        )

    fixture_paths = dict(source_paths)
    monkeypatch.setattr(runner, "verify_source_bindings", fake_verify)
    inputs = runner.SF1ABindingInputs(
        candidate_set=prep.default_approved_candidate_set(),
        casf_loader=_SyntheticLoader(ligand),
        complex_provider=_SyntheticProvider(receptor, reference),
    )
    out = tmp_path / "sf1a-run"
    result = runner.SF1APreparationRunner(
        approval,
        binding_inputs=inputs,
        claim_path=Path(approval.claim_path),
        output_dir=out,
    ).run()
    assert result.status == "COMPLETED"
    return out


def _scorer_inputs(tmp_path: Path, *, config: ScorerV1Config, options: ScorerBackendOptions):
    source = tmp_path / "synthetic_scorer_v1.py"
    source.write_bytes(b"# synthetic ChemistryPoseScorerV1 source\n")
    extension = tmp_path / "betelgeuze_engine_v2_native.synthetic.so"
    extension.write_bytes(b"synthetic native extension bytes\n")
    cargo = tmp_path / "Cargo.lock"
    cargo.write_bytes(b"synthetic cargo lock bytes\n")
    native = NativeExtensionIdentityPin.from_files(
        extension_path=extension,
        cargo_lock_path=cargo,
        backend_version="0.0.0-synthetic",
        rustc_version="rustc synthetic",
        target_triple="x86_64-unknown-linux-gnu",
        build_flags=("profile=synthetic",),
    )
    receipt_binding = ScorerBackendReceiptBinding.from_native_pin(
        native,
        implementation_source_sha256=_sha(source.read_bytes()),
        options_fingerprint_sha256=options.fingerprint_sha256,
    )
    pin = ScorerIdentityPin(
        scorer_id="chemistry-pose-scorer-v1-synthetic",
        scorer_version="1.0.0-synthetic",
        scorer_module=REAL_SCORER_MODULE,
        scorer_qualname=REAL_SCORER_QUALNAME,
        scorer_source_path=str(source),
        implementation_source_sha256=_sha(source.read_bytes()),
        scorer_config_sha256=config.fingerprint_sha256,
        scorer_context_fingerprint_sha256=_sha(b"synthetic-scorer-context"),
        backend_id="wave13-synthetic-backend",
        native_extension=native,
        backend_receipt=receipt_binding,
    )
    receipt = ScorerBackendReceipt(
        backend=ScorerBackend.RUST_CPU_REQUIRED,
        backend_version=native.backend_version,
        implementation_source_sha256=_sha(source.read_bytes()),
        options_fingerprint_sha256=options.fingerprint_sha256,
        extension_sha256=native.extension_sha256,
        cargo_lock_sha256=native.cargo_lock_sha256,
        rustc_version=native.rustc_version,
        target_triple=native.target_triple,
        build_flags=native.build_flags,
    )
    assert receipt.receipt_sha256 == receipt_binding.receipt_sha256
    return pin, receipt


def _make_pocket(loaded: store.LoadedSF1ARun) -> authority.PocketDefinition:
    receptor_system = sf1b.receptor_to_all_atom_system(loaded.receptor_record)
    indices = tuple(loaded.receptor_record.pocket_atom_indices)
    rows = receptor_system.coordinates[0].detach().cpu().tolist()
    center = [
        sum(float(rows[index][axis]) for index in indices) / len(indices)
        for axis in range(3)
    ]
    return authority.PocketDefinition(
        scope=authority.DockingScope.KNOWN_POCKET,
        method_id="r7-pdbqt-pocket",
        method_version="1.0.0",
        coordinate_frame_id=bridge.derive_product_coordinate_frame_id(loaded),
        center=torch.tensor(center, dtype=torch.float64),
        radius_angstrom=8.0,
        source_artifact_sha256=loaded.receptor_record.pocket_definition_sha256,
        implementation_source_sha256=_sha(b"wave13 synthetic pocket implementation"),
        metadata={"synthetic_qa": True, "source": "wave13-product-bridge-test"},
    )


def _make_authority(loaded: store.LoadedSF1ARun) -> bridge.ProductBridgeAuthority:
    approval = loaded.approval
    claim = loaded.claim_receipt
    approval_sha = prep._canonical_sha256(approval.to_dict())
    return bridge.ProductBridgeAuthority(
        target_id=loaded.common_target.target_id,
        manifest_sha256=loaded.manifest_sha256,
        approval_id=approval.approval_id,
        approval_sha256=approval_sha,
        source_authority_id="sf1a-approval-synthetic",
        source_authority_sha256=approval_sha,
        source_authority_receipt_sha256=prep._canonical_sha256(claim.to_dict()),
        source_authority_artifact_path=str(Path(loaded.run_dir) / "artifact_manifest.json"),
    )


def test_bridge_builds_product_objects_and_evidence_without_execution(
    prepared_run: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from betelgeuze_engine_v2.docking import external_real_scorer_worker as worker

    called: list[str] = []

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        called.append("worker")
        raise AssertionError("worker/scorer must not be called by the bridge")

    monkeypatch.setattr(worker, "_run_worker", forbidden)
    monkeypatch.setattr(worker, "score_pose", forbidden)

    loaded = store.load_sf1a_run(prepared_run)
    config = ScorerV1Config()
    options = ScorerBackendOptions(thread_count=1, max_batch_size=64)
    pin, receipt = _scorer_inputs(tmp_path, config=config, options=options)
    pocket = _make_pocket(loaded)
    authority_input = _make_authority(loaded)

    result = bridge.build_product_bridge(
        loaded=loaded,
        authority=authority_input,
        scorer_pin=pin,
        scorer_config=config,
        backend_options=options,
        backend_receipt=receipt,
        pocket=pocket,
    )

    assert called == []
    assert result.contract == bridge.SF1C_PRODUCT_BRIDGE_CONTRACT
    assert result.worker_calls == 0 and result.scorer_calls == 0
    assert result.worker_invoked is False and result.scorer_called is False

    context = result.context
    assert isinstance(context, ExternalScoringContext)
    assert context.target_id == "1gpk"
    assert context.charge_model.startswith("rdkit-gasteiger-v1-iterations-12/rdkit-")
    assert len(context.ligand_partial_charges_sha256) == 64
    assert context.ligand_topology.system_sha256 == result.target_ligand_system_sha256
    assert context.receptor_atom_count == loaded.receptor_record.receptor_atom_count
    assert context.problem_fingerprint_sha256 == (
        authority.build_authenticated_known_pocket_docking_problem(
            result.receptor_system,
            result.target_ligand_system,
            pocket,
            receptor_model_index=0,
            ligand_model_index=0,
            receptor_margin_angstrom=4.0,
        ).problem.fingerprint_sha256
    )
    assert isinstance(context.reference, ExternalReferenceBinding)
    assert context.reference.fingerprint_sha256 == result.reference_binding.fingerprint_sha256

    assert result.candidate_count == len(prep.APPROVED_CANDIDATE_IDS)
    assert len(result.proposals) == result.candidate_count
    assert all(isinstance(item, DockingProposal) for item in result.proposals)
    sf1b_ids = {
        item["sf1b_candidate_id"]: item["sf1b_proposal_identity_sha256"]
        for item in result.sf1b_provenance
    }
    for candidate in result.prepared_candidates:
        proposal = candidate.proposal.proposal
        assert candidate.proposal_fingerprint_sha256 == proposal.fingerprint_sha256
        assert candidate.proposal_fingerprint_sha256 != sf1b_ids[candidate.candidate_id]
        assert candidate.proposal.context_fingerprint_sha256 == context.fingerprint_sha256
        assert proposal.problem_fingerprint_sha256 == context.problem_fingerprint_sha256
        assert proposal.search_space_fingerprint_sha256 == context.search_space_fingerprint_sha256
        assert len(candidate.proposal_fingerprint_sha256) == 64
    assert len({candidate.proposal_fingerprint_sha256 for candidate in result.prepared_candidates}) == (
        result.candidate_count
    )

    assert len(result.pose_inputs) == result.candidate_count
    for pose in result.pose_inputs:
        assert pose.topology_sha256 == context.ligand_topology.system_sha256
        assert pose.partial_charges_sha256 == context.ligand_partial_charges_sha256
        assert pose.context_fingerprint_sha256 == context.fingerprint_sha256
        assert pose.source_kind == "ORIGINAL_POSE"
        assert pose.source_receipt_sha256 is None
        assert len(pose.coordinates) == context.ligand_topology.atom_count

    assert len(result.requests) == result.candidate_count
    assert [item["worker_request_contract"] for item in result.request_preflight] == [
        worker.WORKER_REQUEST_CONTRACT
    ] * result.candidate_count
    for request, candidate in zip(
        result.requests, result.prepared_candidates, strict=True
    ):
        assert request["contract"] == worker.WORKER_REQUEST_CONTRACT
        assert request["context_fingerprint_sha256"] == context.fingerprint_sha256
        assert request["proposal_fingerprint_sha256"] == (
            candidate.proposal_fingerprint_sha256
        )
        assert request["target"]["ligand_system"]["system_sha256"] == (
            context.ligand_topology.system_sha256
        )
        assert request["target"]["receptor_system"]["system_sha256"] == (
            context.receptor_system_sha256
        )
        assert request["target"]["pocket"]["fingerprint_sha256"] == (
            context.pocket_definition_sha256
        )
        assert request["target"]["receptor_margin_angstrom"] == 4.0
        assert len(request["authority_input_receipt_sha256"]) == 64
        assert bridge.preflight_worker_request(
            request, expected_context_fingerprint_sha256=context.fingerprint_sha256
        )["status"] == "valid"

    # Every BLOCKER and GAP has explicit evidence in the returned bridge result.
    blockers = result.blocker_evidence["blockers"]
    assert tuple(result.blocker_evidence["blocker_ids"]) == bridge.BLOCKER_IDS
    assert set(blockers) == set(bridge.BLOCKER_IDS)
    assert result.blocker_evidence["evidence_complete_for_blocker_ids"] is True
    for blocker_id in bridge.BLOCKER_IDS:
        assert blockers[blocker_id]["evidence"]
    assert set(result.gap_evidence) == set(bridge.GAP_IDS)
    for gap_id in bridge.GAP_IDS:
        assert result.gap_evidence[gap_id]["evidence"]
    assert result.blocker_evidence["blockers"]["CTX-SCHEMA-001"]["evidence"][
        "context_contract"
    ] == "r7-sf-external-scoring-context/1.0.0"
    assert result.blocker_evidence["blockers"]["PRODUCT-WORKER-BUG-001"]["evidence"][
        "target_ligand_matches_context_topology_identity"
    ] is True
    assert result.blocker_evidence["blockers"]["LIGAND-CHARGE-001"]["evidence"][
        "scientifically_validated"
    ] is False

    # Evidence object is JSON-serializable and still reports no execution.
    evidence_json = json.dumps(result.blocker_evidence, sort_keys=True)
    assert "worker_invoked" in evidence_json
    assert called == []


def test_bridge_refuses_missing_or_inconsistent_caller_authority(
    prepared_run: Path, tmp_path: Path
) -> None:
    loaded = store.load_sf1a_run(prepared_run)
    config = ScorerV1Config()
    options = ScorerBackendOptions(thread_count=1, max_batch_size=64)
    pin, receipt = _scorer_inputs(tmp_path, config=config, options=options)
    pocket = _make_pocket(loaded)
    authority_input = _make_authority(loaded)

    bad_authority = bridge.ProductBridgeAuthority(
        **{
            **authority_input.to_dict(),
            "manifest_sha256": "0" * 64,
        }
    )
    with pytest.raises(bridge.ProductBridgeError) as excinfo:
        bridge.build_product_bridge(
            loaded=loaded,
            authority=bad_authority,
            scorer_pin=pin,
            scorer_config=config,
            backend_options=options,
            backend_receipt=receipt,
            pocket=pocket,
        )
    assert excinfo.value.code == bridge.BRIDGE_AUTHORITY_MISMATCH

    bad_pocket = replace(
        pocket, coordinate_frame_id="r7-sf1c-frame-v1-" + "0" * 32
    )
    with pytest.raises(bridge.ProductBridgeError) as excinfo:
        bridge.build_product_bridge(
            loaded=loaded,
            authority=authority_input,
            scorer_pin=pin,
            scorer_config=config,
            backend_options=options,
            backend_receipt=receipt,
            pocket=bad_pocket,
        )
    assert excinfo.value.code == bridge.BRIDGE_POCKET_MISMATCH


def test_reference_binding_and_context_use_documented_digest_schemes(
    prepared_run: Path,
) -> None:
    loaded = store.load_sf1a_run(prepared_run)
    binding = bridge.derive_product_reference_binding(loaded)
    assert binding.mapping_sha256 == loaded.reference_record.mapping_sha256
    assert binding.coordinate_frame_id == bridge.derive_product_coordinate_frame_id(loaded)
    assert binding.fingerprint_sha256 == bridge._sha256(binding.to_dict())
    assert binding.reference_ligand_sha256 != loaded.reference_record.mapping_sha256
    assert binding.reference_residue_sha256 != binding.reference_ligand_sha256
    assert bridge.REFERENCE_BINDING_SCHEME == "r7-sf1c-reference-binding-v1"
