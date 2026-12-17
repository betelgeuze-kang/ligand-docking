"""Wave 14 Agent B: synthetic connectivity checks for the SF-1B -> SF-1C product path.

Every molecular input in this module is synthetic and every scorer/worker that
could leave the process is replaced by an explicit call ledger.  The tests prove
the existing product bridge, runner approval path, and test-double seam are
structurally connectable without invoking a real native scorer.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import torch
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import authority
from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner
from betelgeuze_engine_v2.docking import r7_sf1a_artifact_store as store
from betelgeuze_engine_v2.docking import r7_sf1b_prepared_context as sf1b
from betelgeuze_engine_v2.docking import r7_sf1b_sf1c_product_bridge as bridge
from betelgeuze_engine_v2.docking import external_real_scorer_adapter as adapter
from betelgeuze_engine_v2.docking import external_real_scorer_worker as worker
from betelgeuze_engine_v2.docking.external_pose_adapter import ExternalPoseInput
from betelgeuze_engine_v2.docking.external_real_scorer_inputs import (
    SCORER_CONFIG_MISMATCH,
    SCORER_IDENTITY_MISMATCH,
    SCORER_SOURCE_MISMATCH,
    NativeExtensionIdentityPin,
    RealScorerInputError,
    ScorerBackendReceiptBinding,
    ScorerIdentityPin,
    REAL_SCORER_MODULE,
    REAL_SCORER_QUALNAME,
    verify_scorer_identity_pin,
)
from betelgeuze_engine_v2.docking.external_scoring_batch import (
    build_external_scoring_batch,
)
from betelgeuze_engine_v2.docking.external_scoring_context import (
    ExternalReferenceBinding,
    ExternalScoringContext,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    ExternalScoringRunner,
)
from betelgeuze_engine_v2.docking.proposals import DockingProposal
from betelgeuze_engine_v2.docking.scorer_v1 import (
    ScorerBackend,
    ScorerBackendOptions,
    ScorerBackendReceipt,
    ScorerV1Config,
)
from tests.unit.r7_sf_wave3_fixtures import NOW, make_approval, make_mock_scorer

SYNTHETIC_LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"
REENTRY_PATH = (
    Path(__file__).resolve().parents[2]
    / "r7-evidence"
    / "r7-sf1b-1gpk-001"
    / "reentry.json"
)
EXPECTED_CONTEXT_KEYS = {
    "schema_id",
    "target_id",
    "receptor_system_sha256",
    "receptor_atom_count",
    "ligand_topology",
    "ligand_partial_charges_sha256",
    "charge_model",
    "reference",
    "pocket_definition_sha256",
    "scorer_id",
    "scorer_version",
    "scorer_config_sha256",
    "problem_fingerprint_sha256",
    "search_space_fingerprint_sha256",
    "contract",
}
EXPECTED_REQUEST_KEYS = {
    "contract",
    "target_id",
    "context",
    "context_fingerprint_sha256",
    "scorer_context_fingerprint_sha256",
    "authority_input_receipt_sha256",
    "config_fingerprint_sha256",
    "proposal_fingerprint_sha256",
    "backend_receipt_sha256",
    "scorer_pin",
    "scorer_config",
    "scorer_backend",
    "backend_options",
    "backend_receipt",
    "external_proposal",
    "target",
}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _freeze(value: Any) -> Any:
    """Deterministic structural value that can include torch tensors."""

    if isinstance(value, torch.Tensor):
        return (
            "tensor",
            tuple(value.shape),
            tuple(float(item) for item in value.detach().cpu().reshape(-1).tolist()),
        )
    if isinstance(value, dict):
        return tuple(sorted((str(key), _freeze(item)) for key, item in value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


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


def _prepare_synthetic_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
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
    fixture_paths = dict(source_paths)

    def fake_verify(
        approval_obj: Any, *, source_paths: dict[str, Path] | None = None
    ) -> None:
        real_verify(
            approval_obj,
            source_paths=source_paths if source_paths is not None else fixture_paths,
        )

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


@pytest.fixture()
def prepared_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return _prepare_synthetic_run(tmp_path, monkeypatch)


def _scorer_inputs(
    tmp_path: Path, *, config: ScorerV1Config, options: ScorerBackendOptions
):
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
        backend_id="wave14-synthetic-backend",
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
        implementation_source_sha256=_sha(b"wave14 synthetic pocket implementation"),
        metadata={"synthetic_qa": True, "source": "wave14-product-connection-test"},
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


def _inputs(
    prepared_run: Path, tmp_path: Path
) -> tuple[
    store.LoadedSF1ARun,
    ScorerIdentityPin,
    ScorerBackendReceipt,
    ScorerV1Config,
    ScorerBackendOptions,
    bridge.ProductBridgeAuthority,
    Any,
]:
    loaded = store.load_sf1a_run(prepared_run)
    config = ScorerV1Config()
    options = ScorerBackendOptions(thread_count=1, max_batch_size=64)
    pin, receipt = _scorer_inputs(tmp_path, config=config, options=options)
    return (
        loaded,
        pin,
        receipt,
        config,
        options,
        _make_authority(loaded),
        _make_pocket(loaded),
    )


def _build(
    loaded: store.LoadedSF1ARun,
    pin: ScorerIdentityPin,
    receipt: ScorerBackendReceipt,
    config: ScorerV1Config,
    options: ScorerBackendOptions,
    authority_input: bridge.ProductBridgeAuthority,
    pocket: Any,
    **overrides: Any,
) -> bridge.ProductBridgeResult:
    kwargs: dict[str, Any] = {
        "loaded": loaded,
        "authority": authority_input,
        "scorer_pin": pin,
        "scorer_config": config,
        "backend_options": options,
        "backend_receipt": receipt,
        "pocket": pocket,
    }
    kwargs.update(overrides)
    return bridge.build_product_bridge(**kwargs)


def _forbid_scorer_and_worker_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    called: list[str] = []

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        called.append("forbidden")
        raise AssertionError("real worker/scorer path must not be called")

    monkeypatch.setattr(worker, "_run_worker", forbidden)
    monkeypatch.setattr(worker, "score_pose", forbidden)
    monkeypatch.setattr(adapter, "build_production_scorer_factory", forbidden)
    monkeypatch.setattr(adapter, "_test_double_worker", forbidden)
    return called


def test_bridge_makes_product_contracts_and_requests_deterministically_without_calls(
    prepared_run: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    called = _forbid_scorer_and_worker_calls(monkeypatch)
    loaded, pin, receipt, config, options, authority_input, pocket = _inputs(
        prepared_run, tmp_path
    )

    first = _build(loaded, pin, receipt, config, options, authority_input, pocket)
    second = _build(loaded, pin, receipt, config, options, authority_input, pocket)
    assert called == []
    assert first.worker_calls == 0 and first.scorer_calls == 0
    assert first.worker_invoked is False and first.scorer_called is False

    context_doc = first.context.to_dict()
    assert len(context_doc) == 15
    assert set(context_doc) == EXPECTED_CONTEXT_KEYS
    assert isinstance(first.context, ExternalScoringContext)
    assert isinstance(first.context.reference, ExternalReferenceBinding)
    assert first.context.contract == "r7-sf-external-scoring-context/1.0.0"
    assert len(first.proposals) == 4
    assert len(first.pose_inputs) == 4
    assert all(isinstance(item, DockingProposal) for item in first.proposals)
    assert all(isinstance(item, ExternalPoseInput) for item in first.pose_inputs)
    assert len(first.requests) == 4

    for request, candidate, preflight in zip(
        first.requests, first.prepared_candidates, first.request_preflight, strict=True
    ):
        assert set(request) == EXPECTED_REQUEST_KEYS
        assert request["contract"] == worker.WORKER_REQUEST_CONTRACT
        assert request["target_id"] == first.context.target_id
        assert request["proposal_fingerprint_sha256"] == (
            candidate.proposal_fingerprint_sha256
        )
        assert request["context_fingerprint_sha256"] == first.context.fingerprint_sha256
        assert request["context"] == context_doc
        assert request["scorer_pin"]["scorer_id"] == pin.scorer_id
        assert request["scorer_config"]["fingerprint_sha256"] == (
            config.fingerprint_sha256
        )
        assert preflight["status"] == "valid"
        assert preflight["worker_invoked"] is False
        assert preflight["scorer_called"] is False
        assert bridge.preflight_worker_request(
            request,
            expected_context_fingerprint_sha256=first.context.fingerprint_sha256,
        )["status"] == "valid"

    # A second build from identical inputs yields identical structures.
    assert _freeze(first.requests) == _freeze(second.requests)
    assert first.context.fingerprint_sha256 == second.context.fingerprint_sha256
    assert [item.proposal_fingerprint_sha256 for item in first.prepared_candidates] == [
        item.proposal_fingerprint_sha256 for item in second.prepared_candidates
    ]
    assert called == []


def test_bridge_request_is_strict_json_and_worker_reconstruction_succeeds(
    prepared_run: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    called = _forbid_scorer_and_worker_calls(monkeypatch)
    loaded, pin, receipt, config, options, authority_input, pocket = _inputs(
        prepared_run, tmp_path
    )
    result = _build(loaded, pin, receipt, config, options, authority_input, pocket)
    request = result.requests[0]

    # Target systems are serialized as strict-JSON tensor documents, so the
    # payload can cross the real worker process boundary.
    json.dumps(request, sort_keys=True, allow_nan=False)
    worker._canonical_json(request["target"]["ligand_system"])
    worker._canonical_json(request["target"]["receptor_system"])

    receptor, ligand, authority, pocket_doc = worker._reconstruct_systems(
        request["target"]
    )
    assert authority.receptor_system_sha256 == request["target"][
        "receptor_system"
    ]["system_sha256"]
    assert authority.ligand_system_sha256 == request["target"]["ligand_system"][
        "system_sha256"
    ]
    assert receptor.atom_count == len(
        request["target"]["receptor_system"]["system"]["topology"]["atoms"]
    )
    assert ligand.atom_count == len(
        request["target"]["ligand_system"]["system"]["topology"]["atoms"]
    )
    assert pocket_doc == request["target"]["pocket"]
    assert called == []


def test_bridge_rejects_scorer_identity_config_context_and_source_mismatches(
    prepared_run: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    called = _forbid_scorer_and_worker_calls(monkeypatch)
    loaded, pin, receipt, config, options, authority_input, pocket = _inputs(
        prepared_run, tmp_path
    )
    valid = _build(loaded, pin, receipt, config, options, authority_input, pocket)

    # Direct identity/config verification is fail-closed.
    with pytest.raises(RealScorerInputError) as excinfo:
        verify_scorer_identity_pin(
            pin,
            context=replace(valid.context, scorer_id="other-scorer"),
        )
    assert excinfo.value.code == SCORER_IDENTITY_MISMATCH
    with pytest.raises(RealScorerInputError) as excinfo:
        verify_scorer_identity_pin(
            pin,
            context=replace(valid.context, scorer_config_sha256="0" * 64),
        )
    assert excinfo.value.code == SCORER_CONFIG_MISMATCH

    # Config mismatch with the pin/config pair fails closed in the bridge.
    bad_config = ScorerV1Config(typed_vdw_weight=1.25)
    with pytest.raises(bridge.ProductBridgeError) as excinfo:
        _build(loaded, pin, receipt, bad_config, options, authority_input, pocket)
    assert excinfo.value.code == bridge.BRIDGE_SCORER_MISMATCH

    # A scorer source that does not match its pin fails closed.
    bad_source_pin = replace(pin, implementation_source_sha256="1" * 64)
    with pytest.raises(bridge.ProductBridgeError) as excinfo:
        _build(
            loaded, bad_source_pin, receipt, config, options, authority_input, pocket
        )
    assert excinfo.value.code == bridge.BRIDGE_SCORER_MISMATCH
    with pytest.raises(RealScorerInputError) as excinfo:
        verify_scorer_identity_pin(bad_source_pin)
    assert excinfo.value.code == SCORER_SOURCE_MISMATCH

    # A context binding mismatch inside a worker request is rejected.
    request = copy.deepcopy(valid.requests[0])
    request["context_fingerprint_sha256"] = "f" * 64
    with pytest.raises(bridge.ProductBridgeError) as excinfo:
        bridge.preflight_worker_request(
            request, expected_context_fingerprint_sha256=valid.context.fingerprint_sha256
        )
    assert excinfo.value.code == bridge.BRIDGE_PRECHECK_FAILED

    request = copy.deepcopy(valid.requests[0])
    request["context"]["scorer_config_sha256"] = "0" * 64
    with pytest.raises(bridge.ProductBridgeError) as excinfo:
        bridge.preflight_worker_request(request)
    assert excinfo.value.code == bridge.BRIDGE_PRECHECK_FAILED
    assert called == []


def test_bridge_rejects_authority_and_pocket_mismatches(
    prepared_run: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    called = _forbid_scorer_and_worker_calls(monkeypatch)
    loaded, pin, receipt, config, options, authority_input, pocket = _inputs(
        prepared_run, tmp_path
    )
    bad_authority = bridge.ProductBridgeAuthority(
        **{
            **authority_input.to_dict(),
            "manifest_sha256": "0" * 64,
        }
    )
    with pytest.raises(bridge.ProductBridgeError) as excinfo:
        _build(loaded, pin, receipt, config, options, bad_authority, pocket)
    assert excinfo.value.code == bridge.BRIDGE_AUTHORITY_MISMATCH

    bad_pocket = replace(pocket, coordinate_frame_id="r7-sf1c-frame-v1-" + "0" * 32)
    with pytest.raises(bridge.ProductBridgeError) as excinfo:
        _build(loaded, pin, receipt, config, options, authority_input, bad_pocket)
    assert excinfo.value.code == bridge.BRIDGE_POCKET_MISMATCH
    assert called == []


def test_stored_sf1b_reentry_is_evidence_not_a_direct_bridge_input() -> None:
    assert REENTRY_PATH.is_file()
    reentry = json.loads(REENTRY_PATH.read_text(encoding="utf-8"))
    assert reentry["contract"] == "r7-sf1b-reentry/1.0.0"
    assert reentry["status"] == "PREPARED_CONTEXT_ONLY"
    assert reentry["scorer_called"] is False
    assert reentry["evaluator_calls"] == 0
    assert "approval" not in reentry
    assert "manifest_sha256" not in reentry
    assert "receptor_record" not in reentry
    assert "reference_record" not in reentry

    with pytest.raises(TypeError, match="loaded must be a LoadedSF1ARun"):
        bridge.build_product_bridge(
            loaded=reentry,
            authority=None,
            scorer_pin=None,
            scorer_config=None,
            backend_options=None,
            backend_receipt=None,
            pocket=None,
        )


def test_mock_runner_and_test_double_factory_use_bridge_artifacts_without_native(
    prepared_run: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    called = _forbid_scorer_and_worker_calls(monkeypatch)
    loaded, pin, receipt, config, options, authority_input, pocket = _inputs(
        prepared_run, tmp_path
    )
    result = _build(loaded, pin, receipt, config, options, authority_input, pocket)
    batch = build_external_scoring_batch(result.context, result.pose_inputs)
    binding = result.prepared_target.scorer_binding
    approval = make_approval(
        batch,
        binding,
        scope="SF-0",
        max_calls=4,
        approval_id="wave14-mock-approval",
    )
    scorer = make_mock_scorer(result.context, binding)
    runner = ExternalScoringRunner(
        context=result.context, binding=binding, scorer=scorer
    )

    run_result = runner.run_sf0(approval, batch, scorer=scorer, now=NOW)
    summary = run_result.summary()
    # The shared synthetic SF-1A ligand fixture has one canonical pose, so the
    # runner records one score and three explicit duplicate-pose rows.
    assert summary["requested"] == 4
    assert summary["pass"] == 1
    assert summary["duplicate"] == 3
    assert summary["scored"] == 1
    assert summary["call_attempted"] == 1
    assert summary["denominator_preserved"] is True
    assert run_result.real_scorer_call_approved is False
    assert run_result.real_scorer_call_count == 0
    assert run_result.authorization_status == "APPROVED_FOR_SYNTHETIC_MOCK_ONLY"
    assert scorer.call_count == 1
    request_fingerprints = {
        item["proposal_fingerprint_sha256"] for item in result.requests
    }
    scored_rows = [
        row for row in run_result.rows if row.score_status == "SCORED"
    ]
    assert len(scored_rows) == 1
    assert {row.proposal_fingerprint_sha256 for row in scored_rows} <= (
        request_fingerprints
    )
    assert all(
        row.score is not None and math.isfinite(row.score)
        for row in scored_rows
    )

    # The explicit test-double factory seam also accepts the bridge prepared target.
    request_like = SimpleNamespace(prepared_target=result.prepared_target)
    supervisor_calls: list[dict[str, Any]] = []
    double_calls: list[str] = []

    def supervisor(**kwargs: Any) -> dict[str, Any]:
        supervisor_calls.append(dict(kwargs))
        return {"status": "ok", "payload": {"accepted": True}}

    def fake_scorer(pose: object, context: object) -> float:
        double_calls.append("called")
        return 0.0

    factory = adapter.build_test_double_scorer_factory(
        request_like,
        fake_scorer,
        supervisor,
        result.requests[0]["authority_input_receipt_sha256"],
        pin.scorer_context_fingerprint_sha256,
    )
    assert factory.is_test_double_seam is True
    assert factory.is_test_double_factory is True
    double = factory(request_like)
    pose = SimpleNamespace(
        proposal_fingerprint_sha256=result.prepared_candidates[0].proposal_fingerprint_sha256
    )
    assert double(pose, result.context) == 0.0
    assert len(supervisor_calls) == 1
    assert supervisor_calls[0]["worker_attr"] == "_test_double_worker"
    assert supervisor_calls[0]["payload"]["test_double"] is True
    assert double_calls == ["called"]
    assert called == []
