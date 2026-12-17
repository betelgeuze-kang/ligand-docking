"""Synthetic end-to-end tests for the SF-1B prepared reentry CLI (Wave 10).

The SF-1A run is produced through the production runner with a synthetic CASF
loader/provider; the reentry CLI then consumes only the saved artifacts.
No real CASF/PDB/SDF file is opened and no native scorer is called.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner

SYNTHETIC_LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"

_CLI_PATH = (
    Path(__file__).resolve().parents[2]
    / "tools"
    / "r7"
    / "run_sf1b_prepared_reentry.py"
)
_spec = importlib.util.spec_from_file_location("sf1b_reentry_cli", _CLI_PATH)
assert _spec is not None and _spec.loader is not None
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)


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
        real_verify(approval_obj, source_paths=source_paths if source_paths is not None else fixture_paths)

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


def test_reentry_cli_reconstructs_context_and_identities(
    prepared_run: Path, tmp_path: Path
) -> None:
    out = tmp_path / "reentry.json"
    assert cli.main(["--run-dir", str(prepared_run), "--out", str(out)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["contract"] == cli.REENTRY_CONTRACT
    assert payload["target_id"] == "1gpk"
    assert payload["status"] == "PREPARED_CONTEXT_ONLY"
    assert payload["scorer_called"] is False
    assert payload["evaluator_calls"] == 0
    assert [cid for cid, _ in payload["proposal_identities"]] == list(
        prep.APPROVED_CANDIDATE_IDS
    )
    assert payload["context"]["contract"] == "r7-sf1b-prepared-context/1.1.0"
    assert payload["worker_dry_run"]["scorer_called"] is False
    assert payload["source_manifest_sha256"] == hashlib.sha256(
        (prepared_run / "artifact_manifest.json").read_bytes()
    ).hexdigest()


def test_reentry_cli_refuses_overwrite(prepared_run: Path, tmp_path: Path) -> None:
    out = tmp_path / "reentry.json"
    out.write_text("existing", encoding="utf-8")
    assert cli.main(["--run-dir", str(prepared_run), "--out", str(out)]) == 2
    assert out.read_text(encoding="utf-8") == "existing"


def test_reentry_cli_rejects_tampered_artifact(
    prepared_run: Path, tmp_path: Path
) -> None:
    coords = prepared_run / "receptor" / "coordinates.npy"
    original = coords.read_bytes()
    tampered = bytearray(original)
    tampered[-1] ^= 0x01
    coords.write_bytes(bytes(tampered))
    out = tmp_path / "reentry.json"
    assert cli.main(["--run-dir", str(prepared_run), "--out", str(out)]) == 2
    assert not out.exists()


def test_reentry_cli_rejects_expected_candidates_mismatch(
    prepared_run: Path, tmp_path: Path
) -> None:
    out = tmp_path / "reentry.json"
    rc = cli.main(
        [
            "--run-dir",
            str(prepared_run),
            "--out",
            str(out),
            "--expected-candidates",
            "1gpk_159",
        ]
    )
    assert rc == 2
    assert not out.exists()
