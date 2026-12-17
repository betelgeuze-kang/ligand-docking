"""Independent Wave-8 QA: exercise the actual SF-1A CLI as a subprocess.

Synthetic/static only.  These tests never read a real CASF file, never call a
scorer, never run docking/minimization, and never activate production
defaults.  Every candidate input, complex PDB, frame-freeze/reference-mapping
file and approval artifact is generated in a temporary directory.
"""

from __future__ import annotations

import hashlib
import json
import os
import pickle
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI = REPO_ROOT / "tools" / "r7" / "run_sf1a_preparation.py"
PYTHON = sys.executable

CANDIDATE_IDS = ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231")
LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"
FROZEN_SELECTION = {
    "candidate_set_sha256": (
        "948fd8fbeceb568c57accd4842939cfe101ac01dd159d3be4823c2bc1339c489"
    ),
    "selection_sha256": (
        "cc8ccbd44f54cbd53fd0d700b8383e10123978b61909bc74e6360863f7d870fd"
    ),
    "selection_file_sha256": (
        "5b282ffcd1163cdfd0c93076b8ba1b6b13374f3ab3a1415fecfa99bf3553d996"
    ),
    "rev7_rows_sha256": (
        "0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a"
    ),
}
SYNTHETIC_SHA = "a" * 64
#: Wave-9 dual identity: the REV7 correspondence digest is distinct from the
#: byte SHA-256 of the metadata-only reference-mapping JSON artifact.
REV7_REFERENCE_MAPPING_SHA256 = (
    "5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645"
)
REFERENCE_MAPPING_ARTIFACT_SHA256 = (
    "e7fc564e2c992bc46e85ea154863d0e7ce2d98fbd6c3e0df8610a14a46da4d9e"
)


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def run_cli(
    *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [PYTHON, str(CLI), *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=180,
    )


def _source_pins() -> dict[str, str]:
    files = {
        "loader_source_sha256": "betelgeuze_engine_v2/docking/r7_1gpk_casf_loader.py",
        "provider_source_sha256": (
            "betelgeuze_engine_v2/docking/r7_1gpk_complex_provider.py"
        ),
        "runner_source_sha256": (
            "betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py"
        ),
        "policy_document_sha256": "docs/r7/R7-SF-1A-RECEPTOR-PREPARATION-POLICY.md",
    }
    pins: dict[str, str] = {}
    for field, relative in files.items():
        path = REPO_ROOT / relative
        pins[field] = sha256_file(path) if path.is_file() else SYNTHETIC_SHA
    return pins


def approval_payload(
    tmp_path: Path,
    *,
    status: str = "APPROVED",
    nonce: str = "nonce-synthetic-single-use-1",
    message_id: str = "msg-synthetic-approval-1",
    issued_at: Any = "2020-01-01T00:00:00Z",
    expires_at: Any = "2099-01-01T00:00:00Z",
    claim_path: Path | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    claim = claim_path if claim_path is not None else tmp_path / "claim.json"
    payload: dict[str, Any] = {
        "contract": "r7-sf1a-execution-approval/1.0.0",
        "approval_id": "sf1a-approval-wave8-synthetic",
        "status": status,
        "target_id": "1gpk",
        "preparation_policy": "r7-sf1a-preserve-explicit-h/1.0.0",
        "candidate_ids": list(CANDIDATE_IDS),
        "casf_file_sha256_by_candidate": {
            candidate_id: SYNTHETIC_SHA for candidate_id in CANDIDATE_IDS
        },
        "rev7_mapping_sha256_by_candidate": {
            candidate_id: SYNTHETIC_SHA for candidate_id in CANDIDATE_IDS
        },
        **FROZEN_SELECTION,
        "frame_complex_sha256": SYNTHETIC_SHA,
        "frame_freeze_sha256": SYNTHETIC_SHA,
        "reference_mapping_sha256": REV7_REFERENCE_MAPPING_SHA256,
        "reference_mapping_artifact_sha256": REFERENCE_MAPPING_ARTIFACT_SHA256,
        "evaluator_global_calls_before": 104,
        "evaluator_calls_allowed": 0,
        "approval_nonce": nonce,
        "approval_message_id": message_id,
        "claim_path": str(claim),
        "issued_at": issued_at,
        "expires_at": expires_at,
        **_source_pins(),
        "wall_time_limit_seconds": 300,
        "address_space_limit_bytes": 4 * 1024 * 1024 * 1024,
    }
    payload.update(overrides)
    return payload


def write_approval(path: Path, payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    path.write_bytes(raw)
    return sha256_bytes(raw)


def cli_args(
    tmp_path: Path,
    approval_path: Path,
    approval_sha: str,
    *,
    claim: Path | None = None,
    output: Path | None = None,
    inputs_dir: Path | None = None,
    complex_pdb: Path | None = None,
    frame_freeze: Path | None = None,
    reference_mapping: Path | None = None,
    json_mode: bool = True,
) -> list[str]:
    claim = claim if claim is not None else tmp_path / "claim.json"
    output = output if output is not None else tmp_path / "out"
    args = [
        "--approval",
        str(approval_path),
        "--approval-sha256",
        approval_sha,
        "--claim-path",
        str(claim),
        "--output-dir",
        str(output),
        "--candidate-input-dir",
        str(inputs_dir if inputs_dir is not None else tmp_path / "inputs"),
        "--complex-pdb",
        str(complex_pdb if complex_pdb is not None else tmp_path / "complex.pdb"),
        "--frame-freeze",
        str(
            frame_freeze if frame_freeze is not None else tmp_path / "frame-freeze.json"
        ),
        "--reference-mapping",
        str(
            reference_mapping
            if reference_mapping is not None
            else tmp_path / "reference-mapping.json"
        ),
        "--synthetic-qa",
    ]
    if json_mode:
        args.append("--json")
    return args


def write_valid_approval(tmp_path: Path) -> tuple[Path, str]:
    path = tmp_path / "approval.json"
    payload = approval_payload(tmp_path)
    return path, write_approval(path, payload)


# ---------------------------------------------------------------------------
# Synthetic SF-1A fixtures (no real CASF input, no scorer, no docking).
# ---------------------------------------------------------------------------


def _embed(smiles: str, seed: int) -> Any:
    from rdkit import Chem
    from rdkit.Chem import AllChem

    molecule = Chem.AddHs(Chem.MolFromSmiles(smiles))
    assert AllChem.EmbedMolecule(molecule, randomSeed=seed) == 0
    AllChem.MMFFOptimizeMolecule(molecule)
    return molecule


def _ligand(seed: int) -> Any:
    from rdkit import Chem
    from rdkit.Chem import rdMolDescriptors

    molecule = _embed(LIGAND_SMILES, seed)
    assert molecule.GetNumAtoms() == 37
    assert Chem.GetFormalCharge(molecule) == 1
    assert rdMolDescriptors.CalcMolFormula(molecule) == "C15H19N2O+"
    return molecule


def _pdb_atom(
    *,
    record: str,
    serial: int,
    atom_name: str,
    res_name: str,
    chain: str,
    res_seq: int,
    position: Any,
    element: str,
) -> str:
    x, y, z = (float(value) for value in position)
    return (
        f"{record:<6}{serial:>5} {atom_name:<4} {res_name:<3} {chain:<1}"
        f"{res_seq:>4}    {x:8.3f}{y:8.3f}{z:8.3f}{1.0:6.2f}{0.0:6.2f}"
        f"          {element:>2}  "
    )


def _complex_pdb(receptor: Any, reference: Any) -> str:
    from rdkit import Chem

    lines: list[str] = []
    serial = 1
    for index, atom in enumerate(receptor.GetAtoms()):
        if atom.GetAtomicNum() <= 1:
            continue
        position = receptor.GetConformer().GetAtomPosition(index)
        lines.append(
            _pdb_atom(
                record="ATOM",
                serial=serial,
                atom_name=f"{atom.GetSymbol()}{index + 1}",
                res_name="ALA",
                chain="A",
                res_seq=1,
                position=(position.x, position.y, position.z),
                element=atom.GetSymbol(),
            )
        )
        serial += 1
    lines.append("TER")
    heavy_reference = Chem.RemoveHs(reference)
    for index, atom in enumerate(heavy_reference.GetAtoms()):
        position = heavy_reference.GetConformer().GetAtomPosition(index)
        lines.append(
            _pdb_atom(
                record="HETATM",
                serial=serial,
                atom_name=f"{atom.GetSymbol()}{index + 1}",
                res_name="HUP",
                chain="A",
                res_seq=1540,
                position=(position.x, position.y, position.z),
                element=atom.GetSymbol(),
            )
        )
        serial += 1
    lines.append("END")
    return "\n".join(lines) + "\n"


def _write_json(path: Path, payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    path.write_bytes(raw)
    return sha256_bytes(raw)


def write_synthetic_fixtures(tmp_path: Path) -> dict[str, Any]:
    """Build synthetic CASF pickles, complex PDB, freeze and mapping files."""

    inputs = tmp_path / "inputs"
    inputs.mkdir()
    ligands: dict[str, Any] = {}
    pockets: dict[str, Any] = {}
    casf_shas: dict[str, str] = {}
    for offset, candidate_id in enumerate(CANDIDATE_IDS):
        ligand = _ligand(17 + 2 * offset)
        pocket = _embed("CCO", 29)
        ligands[candidate_id] = ligand
        pockets[candidate_id] = pocket
        raw = pickle.dumps((ligand, pocket), protocol=4)
        # Wave 9 frozen CASF files are extensionless; ``.pickle`` is rejected.
        path = inputs / candidate_id
        path.write_bytes(raw)
        casf_shas[candidate_id] = sha256_bytes(raw)

    complex_pdb = tmp_path / "1gpk_complex.pdb"
    complex_pdb.write_text(
        _complex_pdb(_embed("CCO", 23), _ligand(17)), encoding="utf-8"
    )
    complex_sha = sha256_file(complex_pdb)

    frame_freeze = tmp_path / "frame-freeze.json"
    frame_freeze_sha = _write_json(
        frame_freeze,
        {
            "contract": "r7-1a3b-correspondence/1.0.0",
            "artifacts": {
                str(complex_pdb): {
                    "sha256": complex_sha,
                    "bytes": complex_pdb.stat().st_size,
                }
            },
        },
    )

    reference_mapping = tmp_path / "reference-mapping.json"
    reference_mapping_sha = _write_json(
        reference_mapping,
        {
            "candidate_rev7_mapping_sha256": {
                candidate_id: SYNTHETIC_SHA for candidate_id in CANDIDATE_IDS
            },
            "contract": "r7-sf1a-reference-mapping-artifact/1.0.0",
            "frame_complex_sha256": complex_sha,
            "frame_evidence_contract": "r7-1b6-frame-evidence/1.0.0",
            "frame_freeze_sha256": frame_freeze_sha,
            "reference_coordinate_frame": "CARTESIAN_FROZEN_COMPLEX",
            "reference_coordinates_sha256": None,
            "reference_coordinates_status": "PENDING_COORDINATE_BINDING",
            "reference_heavy_atom_count": 18,
            "reference_heavy_element_counts": {"C": 15, "N": 2, "O": 1},
            "reference_ligand_key": "HUP:A:1540 ",
            "rev7_mapping_contract": "r7-1b7-correspondence/1.0.0",
            "rev7_reference_mapping_sha256": REV7_REFERENCE_MAPPING_SHA256,
            "target_id": "1gpk",
            "source_evidence": {
                "rev7_rows": {
                    "path": "r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.rows.tsv",
                    "sha256": (
                        "0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a"
                    ),
                },
                "rev7_eligibility_rows": {
                    "path": "r7-evidence/r7-1a3b-rev7/selection/eligibility.rows.tsv",
                    "sha256": (
                        "21cde3350d29b6dff4b69cf6a27a2b45fb7fd6560d0d0242dda7e1b5947e9a18"
                    ),
                },
            },
        },
    )

    return {
        "inputs": inputs,
        "ligands": ligands,
        "pockets": pockets,
        "casf_shas": casf_shas,
        "complex_pdb": complex_pdb,
        "complex_sha": complex_sha,
        "frame_freeze": frame_freeze,
        "frame_freeze_sha": frame_freeze_sha,
        "reference_mapping": reference_mapping,
        "reference_mapping_sha": reference_mapping_sha,
        "rev7_mapping_shas": {
            candidate_id: SYNTHETIC_SHA for candidate_id in CANDIDATE_IDS
        },
    }


def write_full_approval(
    tmp_path: Path,
    fixtures: dict[str, Any],
    **overrides: Any,
) -> tuple[Path, str]:
    payload = approval_payload(
        tmp_path,
        casf_file_sha256_by_candidate=fixtures["casf_shas"],
        rev7_mapping_sha256_by_candidate=fixtures["rev7_mapping_shas"],
        frame_complex_sha256=fixtures["complex_sha"],
        frame_freeze_sha256=fixtures["frame_freeze_sha"],
        reference_mapping_sha256=REV7_REFERENCE_MAPPING_SHA256,
        reference_mapping_artifact_sha256=fixtures["reference_mapping_sha"],
        **overrides,
    )
    path = tmp_path / "approval.json"
    return path, write_approval(path, payload)


def full_cli_args(
    tmp_path: Path,
    approval: Path,
    digest: str,
    fixtures: dict[str, Any],
    *,
    claim: Path | None = None,
    output: Path | None = None,
) -> list[str]:
    return cli_args(
        tmp_path,
        approval,
        digest,
        claim=claim,
        output=output,
        inputs_dir=fixtures["inputs"],
        complex_pdb=fixtures["complex_pdb"],
        frame_freeze=fixtures["frame_freeze"],
        reference_mapping=fixtures["reference_mapping"],
    )


def error_json(completed: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    assert completed.stdout.strip(), completed.stderr
    return json.loads(completed.stdout)


# ---------------------------------------------------------------------------
# Approval gate: rejected before the runner or any loader is reached.
# ---------------------------------------------------------------------------


def test_cli_exposes_required_wave8_flags() -> None:
    completed = subprocess.run(
        [PYTHON, str(CLI), "--help"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
    for flag in (
        "--approval",
        "--approval-sha256",
        "--claim-path",
        "--output-dir",
        "--candidate-input-dir",
        "--complex-pdb",
        "--frame-freeze",
        "--reference-mapping",
    ):
        assert flag in completed.stdout


def test_missing_approval_is_rejected_before_any_output_or_claim(
    tmp_path: Path,
) -> None:
    approval = tmp_path / "missing-approval.json"
    output = tmp_path / "out"
    claim = tmp_path / "claim.json"
    completed = run_cli(
        *cli_args(
            tmp_path,
            approval,
            SYNTHETIC_SHA,
            claim=claim,
            output=output,
        )
    )
    assert completed.returncode == 3, (completed.stdout, completed.stderr)
    payload = error_json(completed)
    assert payload["status"] == "REJECTED"
    assert payload["error_code"] == "APPROVAL_INVALID"
    assert not output.exists()
    assert not claim.exists()


def test_approval_file_sha_mismatch_is_rejected(tmp_path: Path) -> None:
    approval, actual_sha = write_valid_approval(tmp_path)
    wrong = "0" * 64 if actual_sha != "0" * 64 else "1" * 64
    completed = run_cli(*cli_args(tmp_path, approval, wrong))
    assert completed.returncode == 3, (completed.stdout, completed.stderr)
    assert error_json(completed)["error_code"] == "APPROVAL_INVALID"


@pytest.mark.parametrize(
    ("status", "expected_code"),
    [
        ("PENDING", "APPROVAL_NOT_APPROVED"),
        ("REJECTED", "APPROVAL_NOT_APPROVED"),
        ("pending", "APPROVAL_NOT_APPROVED"),
        ("", "APPROVAL_INVALID"),
    ],
)
def test_non_approved_status_is_rejected(
    tmp_path: Path, status: str, expected_code: str
) -> None:
    approval = tmp_path / "approval.json"
    payload = approval_payload(tmp_path, status=status)
    digest = write_approval(approval, payload)
    completed = run_cli(*cli_args(tmp_path, approval, digest))
    assert completed.returncode == 3, (completed.stdout, completed.stderr)
    assert error_json(completed)["error_code"] == expected_code


def test_empty_nonce_is_rejected(tmp_path: Path) -> None:
    approval = tmp_path / "approval.json"
    digest = write_approval(approval, approval_payload(tmp_path, nonce="  "))
    completed = run_cli(*cli_args(tmp_path, approval, digest))
    assert completed.returncode == 3, (completed.stdout, completed.stderr)
    assert error_json(completed)["error_code"] == "APPROVAL_INVALID"


def test_empty_approval_message_id_is_rejected(tmp_path: Path) -> None:
    approval = tmp_path / "approval.json"
    digest = write_approval(approval, approval_payload(tmp_path, message_id=""))
    completed = run_cli(*cli_args(tmp_path, approval, digest))
    assert completed.returncode == 3, (completed.stdout, completed.stderr)
    assert error_json(completed)["error_code"] == "APPROVAL_INVALID"


def test_expired_approval_is_rejected(tmp_path: Path) -> None:
    approval = tmp_path / "approval.json"
    digest = write_approval(
        approval,
        approval_payload(
            tmp_path,
            issued_at="2020-01-01T00:00:00Z",
            expires_at="2021-01-01T00:00:00Z",
        ),
    )
    completed = run_cli(*cli_args(tmp_path, approval, digest))
    assert completed.returncode == 3, (completed.stdout, completed.stderr)
    assert error_json(completed)["error_code"] == "APPROVAL_EXPIRED"


def test_not_yet_valid_approval_is_rejected(tmp_path: Path) -> None:
    approval = tmp_path / "approval.json"
    digest = write_approval(
        approval,
        approval_payload(
            tmp_path,
            issued_at="2099-01-01T00:00:00Z",
            expires_at="2100-01-01T00:00:00Z",
        ),
    )
    completed = run_cli(*cli_args(tmp_path, approval, digest))
    assert completed.returncode == 3, (completed.stdout, completed.stderr)
    assert error_json(completed)["error_code"] == "APPROVAL_INVALID"


def test_claim_path_must_match_approval_binding(tmp_path: Path) -> None:
    approval, digest = write_valid_approval(tmp_path)
    unbound_claim = tmp_path / "other-claim.json"
    completed = run_cli(*cli_args(tmp_path, approval, digest, claim=unbound_claim))
    assert completed.returncode == 3, (completed.stdout, completed.stderr)
    assert error_json(completed)["error_code"] == "APPROVAL_INVALID"


def test_existing_claim_is_rejected_without_running(tmp_path: Path) -> None:
    approval, digest = write_valid_approval(tmp_path)
    claim = tmp_path / "claim.json"
    claim.write_text("already consumed\n", encoding="utf-8")
    completed = run_cli(*cli_args(tmp_path, approval, digest, claim=claim))
    assert completed.returncode == 3, (completed.stdout, completed.stderr)
    assert error_json(completed)["error_code"] == "CLAIM_ALREADY_CONSUMED"


# ---------------------------------------------------------------------------
# Full synthetic success path through the real CLI.
# ---------------------------------------------------------------------------


def test_full_synthetic_cli_success_path(tmp_path: Path) -> None:
    fixtures = write_synthetic_fixtures(tmp_path)
    approval, digest = write_full_approval(tmp_path, fixtures)
    completed = run_cli(*full_cli_args(tmp_path, approval, digest, fixtures))
    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    payload = error_json(completed)

    assert payload["status"] == "COMPLETED"
    assert payload["candidate_count"] == 4
    assert payload["completed_count"] == 4
    assert payload["failed_count"] == 0
    assert payload["not_run_count"] == 0
    assert payload["scorer_called"] is False
    assert payload["scorer_status"] == "BLOCKED"
    assert payload["evaluator_calls_before"] == 104
    assert payload["evaluator_calls_after"] == 104
    assert set(payload["candidate_statuses"]) == set(CANDIDATE_IDS)
    for candidate_id in CANDIDATE_IDS:
        row = payload["candidate_statuses"][candidate_id]
        assert row["status"] == "COMPLETED"
        assert row["failure_code"] is None
    binding_sha = payload["preparation_binding_sha256"]
    assert isinstance(binding_sha, str) and len(binding_sha) == 64

    output = Path(payload["output_dir"])
    assert (output / "result.json").is_file()
    assert (output / "receptor_reference.json").is_file()
    assert (output / "failure_ledger.json").is_file()
    assert (output / "claim_receipt.json").is_file()
    candidate_arrays = output / "candidate_arrays"
    assert candidate_arrays.is_dir()
    assert {path.stem for path in candidate_arrays.glob("*.json")} == set(CANDIDATE_IDS)
    assert not (output / "results.json").exists()
    assert not (output / "candidate_arrays.json").exists()

    # Independent reload: recompute the canonical result SHA and per-candidate
    # evidence digests without trusting the CLI's own success flag.
    from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep

    wrapper = json.loads((output / "result.json").read_text(encoding="utf-8"))
    assert wrapper["kind"] == "preparation-run-result"
    assert wrapper["scorer_status"] == "BLOCKED"
    assert wrapper["result_sha256"] == prep._canonical_sha256(wrapper["result"])
    assert wrapper["result"]["preparation_binding_sha256"] == binding_sha
    assert wrapper["result"]["status"] == "COMPLETED"
    for candidate_id in CANDIDATE_IDS:
        evidence = json.loads(
            (candidate_arrays / f"{candidate_id}.json").read_text(encoding="utf-8")
        )
        assert evidence["candidate_id"] == candidate_id
        assert len(evidence["raw_coordinates"]) == 37
        assert len(evidence["prepared_coordinates"]) == 37
        assert evidence["prepared_ligand_sha256"]
        assert evidence["preparation_policy"] == "r7-sf1a-preserve-explicit-h/1.0.0"


def test_claim_is_single_use_for_same_and_different_output_path(tmp_path: Path) -> None:
    fixtures = write_synthetic_fixtures(tmp_path)
    approval, digest = write_full_approval(tmp_path, fixtures)
    first_output = tmp_path / "out-first"
    first = run_cli(
        *full_cli_args(tmp_path, approval, digest, fixtures, output=first_output)
    )
    assert first.returncode == 0, (first.stdout, first.stderr)
    assert Path(first_output / "result.json").is_file()

    second = run_cli(
        *full_cli_args(
            tmp_path,
            approval,
            digest,
            fixtures,
            output=tmp_path / "out-second",
        )
    )
    assert second.returncode == 3, (second.stdout, second.stderr)
    assert error_json(second)["error_code"] == "CLAIM_ALREADY_CONSUMED"
    assert not (tmp_path / "out-second").exists()

    unbound = run_cli(
        *full_cli_args(
            tmp_path,
            approval,
            digest,
            fixtures,
            claim=tmp_path / "other-claim.json",
            output=tmp_path / "out-third",
        )
    )
    assert unbound.returncode == 3, (unbound.stdout, unbound.stderr)
    assert error_json(unbound)["error_code"] == "APPROVAL_INVALID"


# ---------------------------------------------------------------------------
# Input tampering, candidate-list manipulation and geometry failures.
# ---------------------------------------------------------------------------


def test_casf_sha_tamper_aborts_run_and_marks_remaining_not_run(
    tmp_path: Path,
) -> None:
    fixtures = write_synthetic_fixtures(tmp_path)
    approval, digest = write_full_approval(tmp_path, fixtures)
    tampered = fixtures["inputs"] / "1gpk_182"
    tampered.write_bytes(tampered.read_bytes() + b"\x00")
    completed = run_cli(*full_cli_args(tmp_path, approval, digest, fixtures))
    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    payload = error_json(completed)
    assert payload["status"] == "ABORTED"
    assert payload["abort_code"] == "CASF_FILE_SHA_MISMATCH"
    statuses = payload["candidate_statuses"]
    assert statuses["1gpk_159"]["status"] == "COMPLETED"
    assert statuses["1gpk_182"]["status"] == "FAILED"
    assert statuses["1gpk_182"]["failure_code"] == "CASF_FILE_SHA_MISMATCH"
    assert statuses["1gpk_194"]["status"] == "NOT_RUN"
    assert statuses["1gpk_231"]["status"] == "NOT_RUN"
    assert payload["attempted_count"] == 2
    assert payload["completed_count"] == 1
    assert payload["failed_count"] == 1
    assert payload["not_run_count"] == 2
    ledger = json.loads(
        (Path(payload["output_dir"]) / "failure_ledger.json").read_text(
            encoding="utf-8"
        )
    )
    assert ledger["no_automatic_regeneration"] is True


@pytest.mark.parametrize(
    "candidate_ids",
    [
        ("1gpk_231", "1gpk_194", "1gpk_182", "1gpk_159"),
        ("1gpk_159", "1gpk_182", "1gpk_194"),
        ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231", "1gpk_159"),
        ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_999"),
    ],
)
def test_candidate_order_or_list_manipulation_is_rejected(
    tmp_path: Path, candidate_ids: tuple[str, ...]
) -> None:
    fixtures = write_synthetic_fixtures(tmp_path)
    approval, digest = write_full_approval(
        tmp_path, fixtures, candidate_ids=list(candidate_ids)
    )
    output = tmp_path / "out"
    completed = run_cli(
        *full_cli_args(tmp_path, approval, digest, fixtures, output=output)
    )
    assert completed.returncode == 3, (completed.stdout, completed.stderr)
    assert error_json(completed)["error_code"] == "APPROVAL_INVALID"
    assert not output.exists()
    assert not (tmp_path / "claim.json").exists()


def _write_mutated_ligand(
    fixtures: dict[str, Any], candidate_id: str, mutation: str
) -> None:
    from rdkit import Chem

    ligand = Chem.Mol(fixtures["ligands"][candidate_id])
    went_to = Chem.RWMol(ligand)
    if mutation == "extra_hydrogen":
        positions = [
            tuple(ligand.GetConformer().GetAtomPosition(index))
            for index in range(ligand.GetNumAtoms())
        ]
        went_to.AddAtom(Chem.Atom(1))
        conformer = Chem.Conformer(went_to.GetNumAtoms())
        for index, (x, y, z) in enumerate(positions + [(0.0, 0.0, 0.0)]):
            conformer.SetAtomPosition(index, (x, y, z))
        went_to.AddConformer(conformer, assignId=True)
    elif mutation == "implicit_hydrogen":
        # Drop one explicit H so the heavy atom carries an implicit H: the
        # total count is 36, which must fail closed as an input-role error
        # before any preparation/geometry work.
        hydrogens = [
            atom.GetIdx() for atom in went_to.GetAtoms() if atom.GetAtomicNum() == 1
        ]
        assert hydrogens
        went_to.RemoveAtom(hydrogens[-1])
    elif mutation == "stretched_hydrogen_bond":
        conformer = went_to.GetConformer()
        for atom in went_to.GetAtoms():
            if atom.GetAtomicNum() != 1:
                continue
            parent = atom.GetBonds()[0].GetOtherAtom(atom)
            hydrogen_position = conformer.GetAtomPosition(atom.GetIdx())
            parent_position = conformer.GetAtomPosition(parent.GetIdx())
            vector = (
                hydrogen_position.x - parent_position.x,
                hydrogen_position.y - parent_position.y,
                hydrogen_position.z - parent_position.z,
            )
            norm = sum(component * component for component in vector) ** 0.5
            assert norm > 0.1
            scale = 3.0 / norm
            conformer.SetAtomPosition(
                atom.GetIdx(),
                (
                    parent_position.x + vector[0] * scale,
                    parent_position.y + vector[1] * scale,
                    parent_position.z + vector[2] * scale,
                ),
            )
            break
        else:  # pragma: no cover - synthetic ligand always has explicit H
            raise AssertionError("synthetic ligand has no explicit hydrogen")
    else:  # pragma: no cover - defensive
        raise AssertionError(mutation)
    mutated = went_to.GetMol()
    raw = pickle.dumps((mutated, fixtures["pockets"][candidate_id]), protocol=4)
    (fixtures["inputs"] / candidate_id).write_bytes(raw)
    fixtures["casf_shas"][candidate_id] = sha256_bytes(raw)


@pytest.mark.parametrize(
    ("mutation", "allowed_codes"),
    [
        ("extra_hydrogen", {"LIGAND_ROLE_INVALID", "ATOM_COUNT_MISMATCH"}),
        (
            "implicit_hydrogen",
            {"LIGAND_ROLE_INVALID", "ATOM_COUNT_MISMATCH"},
        ),
        (
            "stretched_hydrogen_bond",
            {
                "HYDROGEN_GEOMETRY_INVALID",
                "HYDROGEN_PARENT_MAP_INVALID",
                "HYDROGEN_ANGLE_INVALID",
            },
        ),
    ],
)
def test_bad_ligand_is_a_candidate_failure_not_a_run_abort(
    tmp_path: Path, mutation: str, allowed_codes: set[str]
) -> None:
    fixtures = write_synthetic_fixtures(tmp_path)
    bad_candidate = "1gpk_194"
    _write_mutated_ligand(fixtures, bad_candidate, mutation)
    approval, digest = write_full_approval(tmp_path, fixtures)
    completed = run_cli(*full_cli_args(tmp_path, approval, digest, fixtures))
    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    payload = error_json(completed)
    assert payload["status"] == "PARTIAL"
    statuses = payload["candidate_statuses"]
    for candidate_id in CANDIDATE_IDS:
        if candidate_id == bad_candidate:
            assert statuses[candidate_id]["status"] == "FAILED"
            assert statuses[candidate_id]["failure_code"] in allowed_codes
        else:
            assert statuses[candidate_id]["status"] == "COMPLETED"
    assert payload["completed_count"] == 3
    assert payload["failed_count"] == 1
    assert payload["not_run_count"] == 0
    assert payload["preparation_binding_sha256"] is None


def test_complex_pdb_swap_is_rejected(tmp_path: Path) -> None:
    fixtures = write_synthetic_fixtures(tmp_path)
    approval, digest = write_full_approval(tmp_path, fixtures)
    fixtures["complex_pdb"].write_bytes(
        fixtures["complex_pdb"].read_bytes().replace(b"ALA", b"GLY")
    )
    completed = run_cli(*full_cli_args(tmp_path, approval, digest, fixtures))
    assert completed.returncode == 4, (completed.stdout, completed.stderr)
    assert error_json(completed)["error_code"] == "FRAME_COMPLEX_SHA_MISMATCH"
    assert not (tmp_path / "out" / "result.json").exists()


@pytest.mark.parametrize("tampered", ["frame_freeze", "reference_mapping"])
def test_frame_or_mapping_tamper_is_rejected(tmp_path: Path, tampered: str) -> None:
    fixtures = write_synthetic_fixtures(tmp_path)
    approval, digest = write_full_approval(tmp_path, fixtures)
    path = fixtures[tampered]
    path.write_bytes(path.read_bytes().replace(b"1gpk", b"9xpk"))
    completed = run_cli(*full_cli_args(tmp_path, approval, digest, fixtures))
    assert completed.returncode == 4, (completed.stdout, completed.stderr)
    expected = (
        "FRAME_FREEZE_SHA_MISMATCH"
        if tampered == "frame_freeze"
        else "REFERENCE_MAPPING_SHA_MISMATCH"
    )
    assert error_json(completed)["error_code"] == expected


def test_persistence_failure_aborts_without_partial_result(tmp_path: Path) -> None:
    fixtures = write_synthetic_fixtures(tmp_path)
    approval, digest = write_full_approval(tmp_path, fixtures)
    output = tmp_path / "out"
    output.mkdir()
    output.chmod(0o555)
    try:
        completed = run_cli(
            *full_cli_args(tmp_path, approval, digest, fixtures, output=output)
        )
    finally:
        output.chmod(0o755)
    assert completed.returncode == 4, (completed.stdout, completed.stderr)
    assert error_json(completed)["error_code"] == "PERSISTENCE_FAILED"
    assert not (output / "result.json").exists()
    assert (tmp_path / "claim.json").is_file()


def test_full_run_never_calls_scoring_or_proposal_functions(tmp_path: Path) -> None:
    fixtures = write_synthetic_fixtures(tmp_path)
    approval, digest = write_full_approval(tmp_path, fixtures)
    spy_dir = tmp_path / "spy"
    spy_dir.mkdir()
    trace = tmp_path / "scoring-calls.txt"
    (spy_dir / "sitecustomize.py").write_text(
        "import importlib.abc, importlib.machinery, os, sys\n"
        "TRACE = os.environ['WAVE8_SCORING_TRACE']\n"
        "TARGETS = {\n"
        "    'betelgeuze_engine_v2.docking.scorer_v1': (\n"
        "        'run_authenticated_scorer_v1_guided_search',\n"
        "    ),\n"
        "    'betelgeuze_engine_v2.docking.proposals': (\n"
        "        'generate_bounded_docking_proposals',\n"
        "    ),\n"
        "    'betelgeuze_engine_v2.docking.external_real_scorer_entry': None,\n"
        "    'betelgeuze_engine_v2.docking.r7_sf1b_prepared_context': None,\n"
        "    'betelgeuze_engine_v2.docking.r7_search_scoring_handoff': None,\n"
        "}\n"
        "def _record(name):\n"
        "    def _blocked(*args, **kwargs):\n"
        "        with open(TRACE, 'a', encoding='utf-8') as handle:\n"
        "            handle.write(name + '\\n')\n"
        "        raise RuntimeError('SF-1A called a scoring/proposal function: ' + name)\n"
        "    return _blocked\n"
        "class _Finder(importlib.abc.MetaPathFinder):\n"
        "    def find_spec(self, fullname, path=None, target=None):\n"
        "        if fullname not in TARGETS:\n"
        "            return None\n"
        "        spec = importlib.machinery.PathFinder.find_spec(fullname, path, target)\n"
        "        if spec is None or spec.loader is None:\n"
        "            return None\n"
        "        original = spec.loader.exec_module\n"
        "        names = TARGETS[fullname]\n"
        "        def execute(module, _original=original, _names=names, _full=fullname):\n"
        "            _original(module)\n"
        "            if _names is None:\n"
        "                _names = [n for n, v in vars(module).items()\n"
        "                           if callable(v) and not isinstance(v, type)\n"
        "                           and not n.startswith('_')]\n"
        "            for name in _names:\n"
        "                setattr(module, name, _record(_full + '.' + name))\n"
        "            scorer = getattr(module, 'ChemistryPoseScorerV1', None)\n"
        "            if scorer is not None:\n"
        "                for name in ('score', 'score_batch', 'score_terms', 'score_terms_batch'):\n"
        "                    setattr(scorer, name, _record(_full + '.' + name))\n"
        "        spec.loader.exec_module = execute\n"
        "        return spec\n"
        "sys.meta_path.insert(0, _Finder())\n",
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(spy_dir) + os.pathsep + env.get("PYTHONPATH", "")
    env["WAVE8_SCORING_TRACE"] = str(trace)
    completed = run_cli(*full_cli_args(tmp_path, approval, digest, fixtures), env=env)
    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    assert not trace.exists() or trace.read_text(encoding="utf-8").strip() == ""
