"""Independent Wave-9 QA fixtures: synthetic/static only.

This module builds every input used by the Wave-9 independent tests in a
temporary directory.  It never reads a real CASF file, never calls a scorer,
never runs docking/minimization, and never touches product code.  Candidate
input filenames are extensionless (``1gpk_159`` not ``1gpk_159.pickle``),
matching the frozen CASF filenames.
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

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI = REPO_ROOT / "tools" / "r7" / "run_sf1a_preparation.py"
PYTHON = sys.executable

CANDIDATE_IDS = ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231")
LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"
SYNTHETIC_SHA = "a" * 64
REV7_REFERENCE_MAPPING_SHA256 = (
    "5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645"
)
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


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def run_cli(
    *args: str,
    env: dict[str, str] | None = None,
    timeout: float = 180,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [PYTHON, str(CLI), *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=timeout,
    )


SPY_SITECUSTOMIZE = r"""
import builtins
import importlib.abc
import importlib.machinery
import importlib.util
import io
import os
import pathlib
import sys

_LOG = os.environ.get("SF1A_QA_SPY_LOG", "")
_GUARD = tuple(
    path for path in os.environ.get("SF1A_QA_GUARDED_DIRS", "").split(os.pathsep) if path
)
_TARGETS = {
    "betelgeuze_engine_v2.docking.r7_sf1b_prepared_context": None,
    "betelgeuze_engine_v2.docking.r7_search_scoring_handoff": None,
    "betelgeuze_engine_v2.docking.proposals": None,
    "betelgeuze_engine_v2.docking.scorer_v1": ["run_authenticated_scorer_v1_guided_search"],
    "betelgeuze_engine_v2.docking.external_real_scorer_entry": None,
}


_orig_os_open = os.open
_orig_open = builtins.open
_orig_io_open = io.open
_orig_path_open = pathlib.Path.open


def _log(line):
    if not _LOG:
        return
    fd = _orig_os_open(_LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, (line + "\n").encode("utf-8"))
    finally:
        os.close(fd)


def _check(path):
    try:
        text = os.fsdecode(path) if isinstance(path, (str, bytes, os.PathLike)) else None
    except Exception:
        text = None
    if text is None:
        return
    if not os.path.isabs(text):
        text = os.path.abspath(text)
    for guarded in _GUARD:
        prefix = guarded.rstrip(os.sep) + os.sep
        if text == guarded or text.startswith(prefix):
            _log("OPEN " + text)
            break


def _open(file, *args, **kwargs):
    _check(file)
    return _orig_open(file, *args, **kwargs)


def _io_open(file, *args, **kwargs):
    _check(file)
    return _orig_io_open(file, *args, **kwargs)


def _os_open(path, flags, mode=0o777, *, dir_fd=None):
    _check(path)
    if dir_fd is None:
        return _orig_os_open(path, flags, mode)
    return _orig_os_open(path, flags, mode, dir_fd=dir_fd)


def _path_open(self, *args, **kwargs):
    _check(str(self))
    return _orig_path_open(self, *args, **kwargs)


builtins.open = _open
io.open = _io_open
os.open = _os_open
pathlib.Path.open = _path_open


def _wrap(module, fullname, names):
    if names is None:
        names = [
            name
            for name, value in vars(module).items()
            if callable(value)
            and not isinstance(value, type)
            and not name.startswith("_")
        ]
    for name in names:
        function = getattr(module, name, None)
        if (
            not callable(function)
            or isinstance(function, type)
            or getattr(function, "_sf1a_qa_spy", False)
        ):
            continue

        def make(target, qualified):
            def wrapper(*args, **kwargs):
                _log("CALL " + qualified)
                return target(*args, **kwargs)

            wrapper.__name__ = getattr(target, "__name__", "wrapper")
            wrapper._sf1a_qa_spy = True
            return wrapper

        setattr(module, name, make(function, fullname + "." + name))


class _SpyFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname not in _TARGETS:
            return None
        _log("IMPORT " + fullname)
        spec = importlib.machinery.PathFinder.find_spec(fullname, path, target)
        if spec is None or spec.loader is None:
            return None
        original = spec.loader.exec_module
        names = _TARGETS[fullname]

        def exec_module(module):
            original(module)
            _wrap(module, fullname, names)

        spec.loader.exec_module = exec_module
        return spec


if _TARGETS:
    sys.meta_path.insert(0, _SpyFinder())
"""


def write_runtime_spy(tmp_path: Path) -> tuple[Path, Path]:
    """Install a sitecustomize spy for one CLI run.

    Returns ``(spy_dir, log_path)``.  The spy records ``OPEN <path>`` for any
    file under ``SF1A_QA_GUARDED_DIRS`` and ``CALL <module.function>`` for
    SF-1B / SF-1C / proposal / scorer entry points.  It never modifies product
    code.
    """

    spy_dir = tmp_path / "spy"
    spy_dir.mkdir(exist_ok=True)
    (spy_dir / "sitecustomize.py").write_text(SPY_SITECUSTOMIZE, encoding="utf-8")
    log_path = tmp_path / "spy.log"
    return spy_dir, log_path


def spy_env(
    spy_dir: Path,
    log_path: Path,
    guarded_dirs: tuple[Path, ...] = (),
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    env = dict(os.environ)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(spy_dir) + (os.pathsep + existing if existing else "")
    env["SF1A_QA_SPY_LOG"] = str(log_path)
    env["SF1A_QA_GUARDED_DIRS"] = os.pathsep.join(str(path) for path in guarded_dirs)
    if extra:
        env.update(extra)
    return env


def spy_lines(log_path: Path) -> list[str]:
    if not log_path.exists():
        return []
    return log_path.read_text(encoding="utf-8").splitlines()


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
    nonce: str = "nonce-wave9-synthetic-single-use-1",
    message_id: str = "msg-wave9-synthetic-approval-1",
    issued_at: Any = "2020-01-01T00:00:00Z",
    expires_at: Any = "2099-01-01T00:00:00Z",
    claim_path: Path | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    claim = claim_path if claim_path is not None else tmp_path / "claim.json"
    payload: dict[str, Any] = {
        "contract": "r7-sf1a-execution-approval/1.0.0",
        "approval_id": "sf1a-approval-wave9-synthetic",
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
        "reference_mapping_artifact_sha256": SYNTHETIC_SHA,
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
    synthetic_qa: bool = True,
    json_mode: bool = True,
    extra: tuple[str, ...] = (),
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
    ]
    if synthetic_qa:
        args.append("--synthetic-qa")
    if json_mode:
        args.append("--json")
    args.extend(extra)
    return args


# ---------------------------------------------------------------------------
# Synthetic geometry (independent of the product fixtures).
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


def write_synthetic_fixtures(
    tmp_path: Path,
    *,
    extensionless: bool = True,
) -> dict[str, Any]:
    """Build synthetic CASF pickles, complex PDB, freeze and mapping files."""

    inputs = tmp_path / "inputs"
    inputs.mkdir()
    ligands: dict[str, Any] = {}
    pockets: dict[str, Any] = {}
    casf_shas: dict[str, str] = {}
    candidate_paths: dict[str, Path] = {}
    for offset, candidate_id in enumerate(CANDIDATE_IDS):
        ligand = _ligand(17 + 2 * offset)
        pocket = _embed("CCO", 29)
        ligands[candidate_id] = ligand
        pockets[candidate_id] = pocket
        raw = pickle.dumps((ligand, pocket), protocol=4)
        filename = candidate_id if extensionless else f"{candidate_id}.pickle"
        path = inputs / filename
        path.write_bytes(raw)
        candidate_paths[candidate_id] = path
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
        "candidate_paths": candidate_paths,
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
    synthetic_qa: bool = True,
    extra: tuple[str, ...] = (),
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
        synthetic_qa=synthetic_qa,
        extra=extra,
    )


def error_json(completed: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    assert completed.stdout.strip(), (
        f"no stdout; rc={completed.returncode} stderr={completed.stderr!r}"
    )
    return json.loads(completed.stdout)
