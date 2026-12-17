"""Independent Wave 12 QA tests for the SF-1B prepared reentry path.

The SF-1A run is produced through the production runner from a synthetic
provider (no real CASF, no native scorer).  The independent audit tool then
re-verifies stored artifacts and, separately, the pure SF-1B context/proposal
transforms are exercised in memory.  Tamper fixtures mutate copies of the
synthetic run only.
"""

from __future__ import annotations

import dataclasses
import hashlib
import importlib.util
import json
import shutil
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner
from betelgeuze_engine_v2.docking import r7_sf1a_artifact_store as store
from betelgeuze_engine_v2.docking import r7_sf1b_prepared_context as sf1b

SYNTHETIC_LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"
REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_tool(module_name: str, relative: str) -> Any:
    path = REPO_ROOT / relative
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


audit = _load_tool("wf12_audit_sf1b_reentry", "tools/r7/audit_sf1b_reentry_w12.py")
cli = _load_tool("wf12_run_sf1b_reentry", "tools/r7/run_sf1b_prepared_reentry.py")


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


def _make_approval(tmp_path: Path, source_paths: dict[str, Path]) -> runner.SF1AApprovalArtifact:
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


@pytest.fixture(scope="module")
def synthetic_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("sf1a-synthetic")
    ligand = _embed_ligand()
    receptor = _embed_receptor()
    reference = Chem.RemoveHs(ligand)
    source_paths: dict[str, Path] = {}
    for field in runner.SOURCE_BINDING_FIELDS:
        path = root / f"synthetic-{field}.txt"
        path.write_text(f"synthetic source for {field}\n", encoding="utf-8")
        source_paths[field] = path
    approval = _make_approval(root, source_paths)
    real_verify = runner.verify_source_bindings
    fixture_paths = dict(source_paths)

    def fake_verify(approval_obj: Any, *, source_paths: dict[str, Path] | None = None) -> None:
        real_verify(
            approval_obj,
            source_paths=source_paths if source_paths is not None else fixture_paths,
        )

    runner.verify_source_bindings = fake_verify  # type: ignore[assignment]
    try:
        inputs = runner.SF1ABindingInputs(
            candidate_set=prep.default_approved_candidate_set(),
            casf_loader=_SyntheticLoader(ligand),
            complex_provider=_SyntheticProvider(receptor, reference),
        )
        out = root / "sf1a-run"
        result = runner.SF1APreparationRunner(
            approval,
            binding_inputs=inputs,
            claim_path=Path(approval.claim_path),
            output_dir=out,
        ).run()
    finally:
        runner.verify_source_bindings = real_verify  # type: ignore[assignment]
    assert result.status == "COMPLETED"
    return out


@pytest.fixture()
def pinned_audit(synthetic_run: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    receptor_source = json.loads(
        (synthetic_run / "receptor" / "record.json").read_text(encoding="utf-8")
    )["source_record"]
    reference_source = json.loads(
        (synthetic_run / "reference" / "record.json").read_text(encoding="utf-8")
    )["source_record"]
    monkeypatch.setattr(audit, "EXPECTED_BOND_COUNT", 38)
    monkeypatch.setattr(audit, "EXPECTED_RECEPTOR_ATOM_COUNT", 3)
    monkeypatch.setattr(audit, "EXPECTED_RECEPTOR_BOND_COUNT", 2)
    monkeypatch.setattr(
        audit, "EXPECTED_RECEPTOR_SYSTEM_SHA256", receptor_source["receptor_system_sha256"]
    )
    monkeypatch.setattr(
        audit,
        "EXPECTED_RECEPTOR_COORDINATES_SHA256",
        receptor_source["receptor_coordinates_sha256"],
    )
    monkeypatch.setattr(
        audit,
        "EXPECTED_POCKET_DEFINITION_SHA256",
        receptor_source["pocket_definition_sha256"],
    )
    monkeypatch.setattr(
        audit,
        "EXPECTED_REFERENCE_COORDINATES_SHA256",
        reference_source["reference_coordinate_sha256"],
    )
    monkeypatch.setattr(audit, "EXPECTED_REFERENCE_BOND_COUNT", 19)
    monkeypatch.setattr(audit, "EXPECTED_REFERENCE_FORMAL_CHARGE", 1)
    return audit


def _manifest_sha256(run: Path) -> str:
    return hashlib.sha256((run / "artifact_manifest.json").read_bytes()).hexdigest()


def _copy_run(source: Path, tmp_path: Path) -> Path:
    destination = tmp_path / "tampered-run"
    shutil.copytree(source, destination)
    return destination


def _flip_npy_bit(path: Path) -> None:
    array = np.load(path)
    assert array.dtype == np.float64
    array[0, 0] = np.nextafter(array[0, 0], np.inf)
    np.save(path, array)


def _mutate_coordinate_bit(run: Path) -> None:
    _flip_npy_bit(run / "ligands" / "1gpk_159" / "coordinates.npy")


def _mutate_bond_order(run: Path) -> None:
    path = run / "ligands" / "1gpk_159" / "topology.json"
    topology = json.loads(path.read_text(encoding="utf-8"))
    assert topology["bonds"][0]["order"] != "DOUBLE"
    topology["bonds"][0]["order"] = "DOUBLE"
    path.write_text(json.dumps(topology), encoding="utf-8")


def _mutate_formal_charge(run: Path) -> None:
    path = run / "ligands" / "1gpk_159" / "topology.json"
    topology = json.loads(path.read_text(encoding="utf-8"))
    topology["atoms"][0]["formal_charge"] -= 1
    path.write_text(json.dumps(topology), encoding="utf-8")


def _mutate_h_parent(run: Path) -> None:
    path = run / "ligands" / "1gpk_159" / "topology.json"
    topology = json.loads(path.read_text(encoding="utf-8"))
    hydrogen = next(atom for atom in topology["atoms"] if atom["atomic_number"] == 1)
    hydrogen["hydrogen_parent_index"] = (
        15 if hydrogen["hydrogen_parent_index"] != 15 else 16
    )
    path.write_text(json.dumps(topology), encoding="utf-8")


def _mutate_candidate_swap(run: Path) -> None:
    source = run / "ligands" / "1gpk_182"
    destination = run / "ligands" / "1gpk_159"
    for name in ("topology.json", "record.json", "coordinates.npy"):
        shutil.copy2(source / name, destination / name)


def _mutate_receptor_swap(run: Path) -> None:
    for name in ("topology.json", "record.json", "coordinates.npy"):
        shutil.copy2(run / "reference" / name, run / "receptor" / name)


def _mutate_reference_coordinate(run: Path) -> None:
    _flip_npy_bit(run / "reference" / "coordinates.npy")


def _mutate_partial_artifact(run: Path) -> None:
    (run / "receptor" / "topology.json").unlink()


def _mutate_cross_candidate_mix(run: Path) -> None:
    shutil.copy2(
        run / "candidate_arrays" / "1gpk_182.json",
        run / "candidate_arrays" / "1gpk_159.json",
    )


TAMPER_SCENARIOS: tuple[tuple[str, Callable[[Path], None], str], ...] = (
    ("coordinate_bit", _mutate_coordinate_bit, "LIGAND_COORDINATES_DIGEST_MISMATCH"),
    ("bond_order", _mutate_bond_order, "LIGAND_TOPOLOGY_DIGEST_MISMATCH"),
    ("formal_charge", _mutate_formal_charge, "CANDIDATE_FORMAL_CHARGE_MISMATCH"),
    ("h_parent", _mutate_h_parent, "LIGAND_H_PARENT_TOPOLOGY_MISMATCH"),
    ("candidate_swap", _mutate_candidate_swap, "CANDIDATE_ID_MISMATCH"),
    ("receptor_swap", _mutate_receptor_swap, "RECEPTOR_ATOM_COUNT_MISMATCH"),
    ("reference_coordinate", _mutate_reference_coordinate, "REFERENCE_COORDINATES_DIGEST_MISMATCH"),
    ("partial_artifact", _mutate_partial_artifact, "ARTIFACT_FILE_MISSING"),
    ("cross_candidate_mix", _mutate_cross_candidate_mix, "CANDIDATE_ARRAYS_BINDING_MISMATCH"),
)


def test_synthetic_run_passes_independent_audit(
    synthetic_run: Path, pinned_audit: Any
) -> None:
    report = pinned_audit.run_audit(
        synthetic_run,
        expected_manifest_sha256=_manifest_sha256(synthetic_run),
        perform_reentry_rebuild=True,
    )
    assert report["status"] == "PASS", report["failures"]
    assert report["exit_code"] == 0
    assert [warning["code"] for warning in report["warnings"]] == [
        "SF1BC_NO_EXPLICIT_COUNTERS"
    ]
    summary = report["summary"]
    assert summary["candidate_order"] == ["1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231"]
    assert summary["sf1b_preconditions"]["ready"] is True
    reentry = summary["reentry"]
    assert reentry["performed"] is True
    assert reentry["native_scorer_calls"] == 0
    assert reentry["real_casf_loaded"] is False
    checks = reentry["independent_checks"]
    assert checks["context_artifact_sha256"] is True
    assert checks["proposal_identities"] is True
    assert set(checks["worker_dry_run"].values()) == {True}


@pytest.mark.parametrize(
    ("name", "mutate", "expected_code"),
    TAMPER_SCENARIOS,
    ids=[scenario[0] for scenario in TAMPER_SCENARIOS],
)
def test_tamper_fixture_is_detected(
    synthetic_run: Path,
    pinned_audit: Any,
    tmp_path: Path,
    name: str,
    mutate: Callable[[Path], None],
    expected_code: str,
) -> None:
    confirmation = _copy_run(synthetic_run, tmp_path)
    mutate(confirmation)
    report = pinned_audit.run_audit(
        confirmation,
        expected_manifest_sha256=_manifest_sha256(synthetic_run),
        perform_reentry_rebuild=False,
    )
    codes = {failure["code"] for failure in report["failures"]}
    assert report["status"] == "FAIL", name
    assert report["exit_code"] == 3, name
    assert expected_code in codes, sorted(codes)


def test_stored_reentry_identity_tamper_is_detected(
    synthetic_run: Path, pinned_audit: Any, tmp_path: Path
) -> None:
    stored = cli.build_reentry(str(synthetic_run))
    stored["proposal_identities"][0][1] = "0" * 64
    stored_path = tmp_path / "reentry-tampered.json"
    stored_path.write_text(json.dumps(stored), encoding="utf-8")
    report = pinned_audit.run_audit(
        synthetic_run,
        expected_manifest_sha256=_manifest_sha256(synthetic_run),
        reentry_json=stored_path,
        perform_reentry_rebuild=True,
    )
    assert report["status"] == "FAIL"
    assert "SF1B_STORED_OUTPUT_MISMATCH" in {
        failure["code"] for failure in report["failures"]
    }


def test_pure_context_rejects_tampered_coordinates_and_identity_tracks_context(
    synthetic_run: Path, pinned_audit: Any
) -> None:
    loaded = store.load_sf1a_run(synthetic_run)
    ligand_systems = {
        candidate_id: sf1b.prepared_ligand_to_all_atom_system(
            loaded.ligand_records[candidate_id]
        )
        for candidate_id in loaded.approval.candidate_ids
    }
    receptor_system = sf1b.receptor_to_all_atom_system(loaded.receptor_record)
    reference_system = cli._reference_system(loaded)
    context = sf1b.build_authenticated_context(
        bound=loaded.bound,
        receptor_system=receptor_system,
        ligand_systems=ligand_systems,
        reference_system=reference_system,
        reference_coordinates_sha256=loaded.reference_coordinate_sha256,
    )
    identities = sf1b.candidate_proposal_identities(bound=loaded.bound, context=context)
    payload = cli.build_reentry(str(synthetic_run))
    assert context.artifact_sha256 == payload["context"]["artifact_sha256"]
    assert [[cid, identities[cid]] for cid in identities] == payload["proposal_identities"]

    tampered = ligand_systems["1gpk_159"].with_coordinates(
        _offset_first_coordinate(ligand_systems["1gpk_159"]),
        operation="w12-tamper-test",
    )
    with pytest.raises(sf1b.SF1BContextError) as exc_info:
        sf1b.build_authenticated_context(
            bound=loaded.bound,
            receptor_system=receptor_system,
            ligand_systems={**ligand_systems, "1gpk_159": tampered},
            reference_system=reference_system,
            reference_coordinates_sha256=loaded.reference_coordinate_sha256,
        )
    assert exc_info.value.code == sf1b.CONVERSION_MISMATCH

    changed_context = dataclasses.replace(context, artifact_sha256="0" * 64)
    changed_identities = sf1b.candidate_proposal_identities(
        bound=loaded.bound, context=changed_context
    )
    assert list(changed_identities) == list(identities)
    assert all(
        changed_identities[candidate_id] != identities[candidate_id]
        for candidate_id in identities
    )


def _offset_first_coordinate(system: Any) -> Any:
    coordinates = system.coordinates.clone()
    coordinates[0, 0, 0] = coordinates[0, 0, 0] + 1e-6
    return coordinates
