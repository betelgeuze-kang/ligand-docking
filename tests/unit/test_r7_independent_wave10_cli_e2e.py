"""Independent Wave-10 QA: SF-1A artifact handoff -> SF-1B reentry CLI.

All inputs are synthetic files under ``tmp_path``.  Real CASF files are never
opened, no docking/minimization/scoring is run, and no product file is modified
by this module.  The SF-1A CLI is the existing preparation entry point; the
SF-1B CLI under test is ``tools/r7/run_sf1b_prepared_reentry.py``.
"""

from __future__ import annotations

import ast
import json
import os
import pickle
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_worker as worker
from betelgeuze_engine_v2.docking import r7_sf1a_artifact_store as store
from betelgeuze_engine_v2.docking import r7_sf1b_prepared_context as sf1b
from betelgeuze_engine_v2.molecular.models import StructureProvenance
from betelgeuze_engine_v2.molecular.serialization import canonical_system_sha256

from .test_r7_independent_wave9_fixtures import (
    CANDIDATE_IDS,
    _complex_pdb,
    _embed,
    _ligand,
    full_cli_args,
    run_cli,
    sha256_bytes,
    sha256_file,
    write_full_approval,
    write_synthetic_fixtures,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SF1B_CLI = REPO_ROOT / "tools" / "r7" / "run_sf1b_prepared_reentry.py"
REENTRY_CONTRACT = "r7-sf1b-reentry/1.0.0"
CONTEXT_CONTRACT = "r7-sf1b-prepared-context/1.1.0"
SF1A_ARTIFACT_CONTRACT = "r7-sf1a-molecule-artifact/1.0.0"
SF1A_MANIFEST_CONTRACT = "r7-sf1a-artifact-manifest/1.0.0"
SF1A_STORE_CONTRACT = "r7-sf1a-artifact-store/1.0.0"

# Native scorer symbols that must never be called by the SF-1A or SF-1B paths.
NATIVE_SCORER_SYMBOLS = (
    "run_authenticated_scorer_v1_guided_search",
    "ChemistryPoseScorerV1",
)

W10_SPY_SITECUSTOMIZE = r"""
import builtins
import importlib.abc
import importlib.machinery
import io
import os
import pathlib
import sys

_LOG = os.environ.get("R7_W10_SPY_LOG", "")
_GUARD = tuple(
    path for path in os.environ.get("R7_W10_GUARDED_DIRS", "").split(os.pathsep) if path
)
_TARGETS = {
    "betelgeuze_engine_v2.docking.scorer_v1": {
        "functions": ["run_authenticated_scorer_v1_guided_search"],
        "classes": {
            "ChemistryPoseScorerV1": [
                "__init__",
                "score",
                "score_batch",
                "score_terms",
                "score_terms_batch",
                "_score_terms_python",
                "_score_batch_rust",
            ]
        },
    },
}
_WATCH_IMPORTS = {
    "betelgeuze_engine_v2.docking.external_real_scorer_entry",
    "betelgeuze_engine_v2.docking.external_real_scorer_worker",
    "betelgeuze_engine_v2.docking.external_real_scorer_adapter",
    "betelgeuze_engine_v2.docking.external_scoring_runner",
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


def _wrap_function(target, qualified):
    def wrapper(*args, **kwargs):
        _log("CALL " + qualified)
        return target(*args, **kwargs)

    wrapper.__name__ = getattr(target, "__name__", "wrapper")
    wrapper.__qualname__ = getattr(target, "__qualname__", wrapper.__name__)
    wrapper._r7_w10_spy = True
    return wrapper


def _wrap_class_methods(cls, qualified, names):
    for name in names:
        original = getattr(cls, name, None)
        if original is None or not callable(original):
            continue
        setattr(
            cls,
            name,
            _wrap_function(original, qualified + "." + name),
        )


def _wrap_module(module, fullname, spec):
    for name in spec.get("functions") or []:
        function = getattr(module, name, None)
        if callable(function) and not isinstance(function, type):
            setattr(
                module,
                name,
                _wrap_function(function, fullname + "." + name),
            )
    for cls_name, method_names in (spec.get("classes") or {}).items():
        cls = getattr(module, cls_name, None)
        if isinstance(cls, type):
            _wrap_class_methods(cls, fullname + "." + cls_name, method_names)


class _SpyFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in _WATCH_IMPORTS:
            _log("IMPORT_WATCH " + fullname)
            return None
        if fullname not in _TARGETS:
            return None
        _log("IMPORT " + fullname)
        spec = importlib.machinery.PathFinder.find_spec(fullname, path, target)
        if spec is None or spec.loader is None:
            return None
        original = spec.loader.exec_module
        target_spec = _TARGETS[fullname]

        def exec_module(module):
            original(module)
            _wrap_module(module, fullname, target_spec)

        spec.loader.exec_module = exec_module
        return spec


sys.meta_path.insert(0, _SpyFinder())
"""


def _write_spy(directory: Path) -> tuple[Path, Path]:
    spy_dir = directory / "spy"
    spy_dir.mkdir(exist_ok=True)
    (spy_dir / "sitecustomize.py").write_text(W10_SPY_SITECUSTOMIZE, encoding="utf-8")
    return spy_dir, directory / "spy.log"


def _spy_env(
    spy_dir: Path,
    log_path: Path,
    guarded_dirs: tuple[Path, ...] = (),
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    env = dict(os.environ)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(spy_dir) + (os.pathsep + existing if existing else "")
    env["R7_W10_SPY_LOG"] = str(log_path)
    env["R7_W10_GUARDED_DIRS"] = os.pathsep.join(str(path) for path in guarded_dirs)
    env[worker.SYNTHETIC_DELAY_ENV] = "0"
    if extra:
        env.update(extra)
    return env


def _spy_lines(log_path: Path) -> list[str]:
    if not log_path.exists():
        return []
    return log_path.read_text(encoding="utf-8").splitlines()


def _assert_no_native_scorer_calls(lines: list[str]) -> None:
    calls = [
        line
        for line in lines
        if line.startswith("CALL ")
        and any(
            ".docking.scorer_v1" in line and symbol in line
            for symbol in NATIVE_SCORER_SYMBOLS
        )
    ]
    assert calls == [], f"native scorer called: {calls}"


def _run_sf1a_cli(
    stage: Path,
    *,
    env: dict[str, str] | None = None,
    fixtures: dict[str, Any] | None = None,
    approval: Path | None = None,
    digest: str | None = None,
) -> tuple[dict[str, Any], subprocess.CompletedProcess[str], dict[str, Any]]:
    stage.mkdir(parents=True, exist_ok=True)
    if fixtures is None:
        fixtures = write_synthetic_fixtures(stage)
    if approval is None or digest is None:
        approval, digest = write_full_approval(stage, fixtures)
    completed = run_cli(
        *full_cli_args(stage, approval, digest, fixtures),
        env=env if env is not None else {**os.environ, worker.SYNTHETIC_DELAY_ENV: "0"},
        timeout=180,
    )
    assert completed.returncode == 0, completed.stderr
    summary = json.loads(completed.stdout)
    assert summary["status"] == "COMPLETED"
    assert summary["completed_count"] == len(CANDIDATE_IDS)
    assert summary["failed_count"] == 0
    return fixtures, completed, summary


def _run_sf1b_cli(
    run_dir: Path,
    out_path: Path,
    *,
    env: dict[str, str] | None = None,
    extra_args: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(SF1B_CLI),
            "--run-dir",
            str(run_dir),
            "--out",
            str(out_path),
            *extra_args,
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=180,
    )


def _copy_run(base_out: Path, tmp_path: Path) -> Path:
    dest = tmp_path / "sf1a-run"
    shutil.copytree(base_out, dest)
    return dest


def _assert_blocked(
    completed: subprocess.CompletedProcess[str], out_path: Path
) -> None:
    assert completed.returncode == 2, (
        f"expected exit 2, got {completed.returncode}; "
        f"stdout={completed.stdout!r} stderr={completed.stderr!r}"
    )
    stderr = completed.stderr.strip()
    assert stderr, "blocked SF-1B run must print a reason to stderr"
    assert re.match(r"^[A-Z][A-Z0-9_]+: \S", stderr.splitlines()[0]), (
        f"blocked SF-1B stderr lacks stable CODE: message: {stderr!r}"
    )
    assert not out_path.exists(), "blocked SF-1B run must not write --out"


def _bump_first_numeric_molecule(run_dir: Path, molecule_id: str, kind: str) -> None:
    """Change one topology value without touching any manifest digest."""

    topology_path = run_dir / kind / molecule_id / "topology.json"
    document = json.loads(topology_path.read_text(encoding="utf-8"))
    if kind == "ligands":
        # Change a real bond order (a graph-semantic tamper, not a digest edit).
        for bond in document["bonds"]:
            if bond["order"] == "SINGLE" and not bond["aromatic"]:
                bond["order"] = "DOUBLE"
                break
        else:  # pragma: no cover - synthetic ligand always has a single bond
            raise AssertionError("ligand has no non-aromatic single bond to tamper")
    else:  # pragma: no cover - not used for receptor
        raise AssertionError(kind)
    topology_path.write_text(
        json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def _flip_one_bit(path: Path) -> None:
    raw = bytearray(path.read_bytes())
    raw[-1] ^= 1
    path.write_bytes(bytes(raw))


@pytest.fixture(scope="module")
def sf1a_run(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """One clean SF-1A CLI run (synthetic sources) for all tamper/copy tests."""

    stage = tmp_path_factory.mktemp("wave10-cli-base")
    spy_dir, log_path = _write_spy(stage)
    fixtures, completed, summary = _run_sf1a_cli(stage, env=_spy_env(spy_dir, log_path))
    lines = _spy_lines(log_path)
    _assert_no_native_scorer_calls(lines)
    assert summary["scorer_called"] is False
    assert summary["evaluator_calls_before"] == summary["evaluator_calls_after"] == 104
    out = stage / "out"
    manifest_path = out / "artifact_manifest.json"
    assert manifest_path.is_file(), "SF-1A must publish artifact_manifest.json"
    return {
        "stage": stage,
        "fixtures": fixtures,
        "out": out,
        "summary": summary,
        "completed": completed,
        "spy_lines": lines,
    }


def _assert_artifact_layout(run_dir: Path) -> None:
    required = [
        "approval.json",
        "claim_receipt.json",
        "result.json",
        "failure_ledger.json",
        "artifact_manifest.json",
        "receptor/topology.json",
        "receptor/coordinates.npy",
        "receptor/record.json",
        "reference/topology.json",
        "reference/coordinates.npy",
        "reference/record.json",
    ]
    for cid in CANDIDATE_IDS:
        required.extend(
            [
                f"ligands/{cid}/topology.json",
                f"ligands/{cid}/coordinates.npy",
                f"ligands/{cid}/record.json",
            ]
        )
    missing = [name for name in required if not (run_dir / name).is_file()]
    assert missing == [], f"missing SF-1A artifact files: {missing}"
    manifest = json.loads((run_dir / "artifact_manifest.json").read_text("utf-8"))
    assert manifest["contract"] == SF1A_MANIFEST_CONTRACT
    assert manifest["store_contract"] == SF1A_STORE_CONTRACT
    assert manifest["complete"] is True
    assert manifest["status"] == "COMPLETED"
    assert manifest["required_candidate_ids"] == list(CANDIDATE_IDS)
    assert manifest["receptor"]["artifact_directory"] == "receptor"
    assert manifest["reference"]["artifact_directory"] == "reference"
    for cid in CANDIDATE_IDS:
        entry = manifest["candidates"][cid]
        assert entry["status"] == "COMPLETED"
        assert entry["artifact_directory"] == f"ligands/{cid}"
        assert entry["artifact"] is not None
        assert entry["artifact"]["contract"] == SF1A_ARTIFACT_CONTRACT
    for cid in CANDIDATE_IDS:
        topology = json.loads(
            (run_dir / "ligands" / cid / "topology.json").read_text("utf-8")
        )
        assert topology["atom_count"] == 37


def test_01_artifact_only_sf1b_reentry_survives_source_removal(tmp_path):
    """Matrix 1: full CLI handoff in a new process with source CASF removed."""

    stage = tmp_path / "stage"
    fixtures, completed, summary = _run_sf1a_cli(stage)
    assert summary["status"] == "COMPLETED"
    source_out = stage / "out"
    _assert_artifact_layout(source_out)

    # Keep only the SF-1A artifact directory; remove every source input and the
    # original stage (including approval/claim files outside the run dir).
    artifact_run = tmp_path / "artifact-only" / "sf1a-run"
    artifact_run.parent.mkdir()
    shutil.copytree(source_out, artifact_run)
    source_paths = tuple(
        p
        for p in (
            fixtures["inputs"],
            fixtures["complex_pdb"],
            fixtures["frame_freeze"],
            fixtures["reference_mapping"],
            stage / "approval.json",
            stage / "claim.json",
            source_out,
            stage,
        )
    )
    shutil.rmtree(stage)
    assert not any(path.exists() for path in (fixtures["inputs"], stage))

    spy_dir, log_path = _write_spy(tmp_path)
    env = _spy_env(spy_dir, log_path, guarded_dirs=source_paths)
    out_path = tmp_path / "reentry.json"
    reentry = _run_sf1b_cli(artifact_run, out_path, env=env)
    assert reentry.returncode == 0, (
        f"SF-1B CLI failed: rc={reentry.returncode} "
        f"stdout={reentry.stdout!r} stderr={reentry.stderr!r}"
    )
    assert out_path.is_file()
    payload = json.loads(out_path.read_text(encoding="utf-8"))

    # Exact top-level contract from the lead-approved SF-1B reentry spec.
    expected_keys = {
        "contract",
        "target_id",
        "source_manifest_sha256",
        "context",
        "proposal_identities",
        "artifact_digests",
        "worker_dry_run",
        "scorer_called",
        "evaluator_calls",
        "status",
    }
    assert expected_keys <= set(payload)
    assert payload["contract"] == REENTRY_CONTRACT
    assert payload["target_id"] == "1gpk"
    assert payload["status"] == "PREPARED_CONTEXT_ONLY"
    assert payload["source_manifest_sha256"] == sha256_file(
        artifact_run / "artifact_manifest.json"
    )
    assert payload["scorer_called"] is False
    assert payload["evaluator_calls"] == 0

    context = payload["context"]
    assert context["contract"] == CONTEXT_CONTRACT
    assert context["target_id"] == "1gpk"
    assert [row[0] for row in context["candidate_bindings"]] == list(CANDIDATE_IDS)
    assert [row[0] for row in context["ligand_system_sha256"]] == list(CANDIDATE_IDS)
    for row in context["candidate_bindings"]:
        assert len(row) == 3 and all(isinstance(value, str) for value in row)
    for row in context["ligand_system_sha256"]:
        assert len(row) == 2 and all(isinstance(value, str) for value in row)
    assert len(context["artifact_sha256"]) == 64
    assert len(context["reference_coordinates_sha256"]) == 64

    assert [row[0] for row in payload["proposal_identities"]] == list(CANDIDATE_IDS)
    for row in payload["proposal_identities"]:
        assert len(row) == 2
        assert isinstance(row[1], str) and len(row[1]) == 64
    artifact_digests = payload["artifact_digests"]
    assert set(artifact_digests) == {
        "receptor_system_sha256",
        "receptor_coordinates_sha256",
        "reference_coordinates_sha256",
        "reference_mapping_sha256",
    }
    assert (
        artifact_digests["receptor_coordinates_sha256"]
        == context["receptor_coordinates_sha256"]
    )
    assert (
        artifact_digests["reference_coordinates_sha256"]
        == context["reference_coordinates_sha256"]
    )

    # Independent artifact-only reconstruction: the source CASF directory and
    # every approval/claim/frame/mapping file are already deleted, so these
    # molecules and systems can come only from the persisted SF-1A artifacts.
    loaded = store.load_sf1a_run(artifact_run)
    assert loaded.status == "COMPLETED"
    assert loaded.complete is True
    assert loaded.manifest_sha256 == payload["source_manifest_sha256"]

    receptor_molecule = loaded.receptor_record.molecule
    receptor_system = sf1b.receptor_to_all_atom_system(loaded.receptor_record)
    receptor_positions = prep._positions(receptor_molecule)
    receptor_rows = tuple(
        tuple(float(value) for value in row)
        for row in receptor_system.coordinates[0].tolist()
    )
    assert receptor_rows == receptor_positions
    assert [atom.element.upper() for atom in receptor_system.atoms] == list(
        loaded.receptor_record.receptor_atom_order
    )
    assert tuple(
        int(atom.formal_charge) for atom in receptor_system.atoms
    ) == prep._formal_charges(receptor_molecule)
    assert (
        prep._coordinates_digest(receptor_positions)
        == context["receptor_coordinates_sha256"]
        == artifact_digests["receptor_coordinates_sha256"]
    )
    assert (
        canonical_system_sha256(receptor_system) == context["receptor_identity_sha256"]
    )
    assert (
        artifact_digests["receptor_system_sha256"]
        == loaded.receptor_record.receptor_system_sha256
    )

    ligand_shas = dict(context["ligand_system_sha256"])
    candidate_bindings = {row[0]: row for row in context["candidate_bindings"]}
    for candidate_id in CANDIDATE_IDS:
        record = loaded.ligand_records[candidate_id]
        system = sf1b.prepared_ligand_to_all_atom_system(record)
        positions = prep._positions(record.molecule)
        rows = tuple(
            tuple(float(value) for value in row)
            for row in system.coordinates[0].tolist()
        )
        assert rows == positions
        assert [atom.element.upper() for atom in system.atoms] == list(
            record.atom_order
        )
        assert tuple(int(atom.formal_charge) for atom in system.atoms) == tuple(
            record.formal_charges
        )
        assert prep._coordinates_digest(positions) == record.prepared_coordinate_sha256
        assert canonical_system_sha256(system) == ligand_shas[candidate_id]
        assert candidate_bindings[candidate_id][1] == record.topology_sha256
        assert candidate_bindings[candidate_id][2] == record.charge_sha256

    reference_record = loaded.reference_record
    reference_molecule = loaded.reference_molecule
    reference_system = sf1b.rdkit_molecule_to_all_atom_system(
        reference_molecule,
        system_id=f"reference:{reference_record.ligand_key}",
        provenance=StructureProvenance(
            source_format="sf1a_reference_artifact",
            source_id=reference_record.ligand_key,
            source_sha256=loaded.reference_coordinate_sha256,
            source_digest_verified=True,
        ),
        residue_name="REF",
        chain_id="A",
        hetero=True,
    )
    reference_positions = prep._positions(reference_molecule)
    reference_rows = tuple(
        tuple(float(value) for value in row)
        for row in reference_system.coordinates[0].tolist()
    )
    assert reference_rows == reference_positions
    assert (
        prep._coordinates_digest(reference_positions)
        == context["reference_coordinates_sha256"]
        == loaded.reference_coordinate_sha256
        == artifact_digests["reference_coordinates_sha256"]
    )
    assert reference_system.atom_count == reference_record.atom_count
    assert len(reference_positions) == reference_record.atom_count
    assert all(symbol != "H" for symbol in prep._atom_element_order(reference_molecule))
    assert (
        canonical_system_sha256(reference_system)
        == context["reference_identity_sha256"]
    )
    assert (
        artifact_digests["reference_mapping_sha256"]
        == loaded.approval.reference_mapping_sha256
    )

    worker_dry_run = payload["worker_dry_run"]
    assert isinstance(worker_dry_run, dict)
    assert worker_dry_run["candidate_ids"] == list(CANDIDATE_IDS)
    assert worker_dry_run["scorer_called"] is False
    assert worker_dry_run["evaluator_calls"] == 0

    # No source CASF/complex/mapping file was opened and no native scorer called.
    lines = _spy_lines(log_path)
    opens = [line for line in lines if line.startswith("OPEN ")]
    assert opens == [], f"SF-1B reentry opened removed source paths: {opens}"
    _assert_no_native_scorer_calls(lines)


def test_02_coordinate_one_bit_tamper_rejected(tmp_path, sf1a_run):
    run_dir = _copy_run(sf1a_run["out"], tmp_path)
    target = run_dir / "ligands" / CANDIDATE_IDS[0] / "coordinates.npy"
    before = sha256_file(target)
    _flip_one_bit(target)
    assert sha256_file(target) != before
    completed = _run_sf1b_cli(run_dir, tmp_path / "reentry.json")
    _assert_blocked(completed, tmp_path / "reentry.json")


def test_03_bond_order_tamper_rejected(tmp_path, sf1a_run):
    run_dir = _copy_run(sf1a_run["out"], tmp_path)
    _bump_first_numeric_molecule(run_dir, CANDIDATE_IDS[0], "ligands")
    completed = _run_sf1b_cli(run_dir, tmp_path / "reentry.json")
    _assert_blocked(completed, tmp_path / "reentry.json")


def test_04_formal_charge_tamper_rejected(tmp_path, sf1a_run):
    run_dir = _copy_run(sf1a_run["out"], tmp_path)
    topology_path = run_dir / "ligands" / CANDIDATE_IDS[0] / "topology.json"
    document = json.loads(topology_path.read_text(encoding="utf-8"))
    atom = next(a for a in document["atoms"] if a["formal_charge"] != 0)
    atom["formal_charge"] = int(atom["formal_charge"]) + 1
    topology_path.write_text(
        json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    completed = _run_sf1b_cli(run_dir, tmp_path / "reentry.json")
    _assert_blocked(completed, tmp_path / "reentry.json")


def test_05_hydrogen_parent_mapping_tamper_rejected(tmp_path, sf1a_run):
    run_dir = _copy_run(sf1a_run["out"], tmp_path)
    topology_path = run_dir / "ligands" / CANDIDATE_IDS[0] / "topology.json"
    document = json.loads(topology_path.read_text(encoding="utf-8"))
    atoms = document["atoms"]
    hydrogen = next(
        a
        for a in atoms
        if a["atomic_number"] == 1 and a["hydrogen_parent_index"] is not None
    )
    heavy_indices = [a["index"] for a in atoms if a["atomic_number"] > 1]
    old_parent = hydrogen["hydrogen_parent_index"]
    hydrogen["hydrogen_parent_index"] = next(
        index for index in heavy_indices if index != old_parent
    )
    topology_path.write_text(
        json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    completed = _run_sf1b_cli(run_dir, tmp_path / "reentry.json")
    _assert_blocked(completed, tmp_path / "reentry.json")


def test_06_ligand_candidate_swap_same_atom_count_rejected(tmp_path, sf1a_run):
    run_dir = _copy_run(sf1a_run["out"], tmp_path)
    first, second = CANDIDATE_IDS[0], CANDIDATE_IDS[1]
    counts = []
    for cid in (first, second):
        topology = json.loads(
            (run_dir / "ligands" / cid / "topology.json").read_text("utf-8")
        )
        counts.append(topology["atom_count"])
    assert counts[0] == counts[1] == 37
    shutil.rmtree(run_dir / "ligands" / first)
    shutil.copytree(run_dir / "ligands" / second, run_dir / "ligands" / first)
    completed = _run_sf1b_cli(run_dir, tmp_path / "reentry.json")
    _assert_blocked(completed, tmp_path / "reentry.json")


def test_07_receptor_swap_same_atom_count_rejected(tmp_path, sf1a_run):
    run_dir = _copy_run(sf1a_run["out"], tmp_path)
    base_count = json.loads(
        (run_dir / "receptor" / "topology.json").read_text("utf-8")
    )["atom_count"]
    assert base_count == 3

    # Build a second complete SF-1A run whose receptor is CCC (same 3 heavy
    # atoms) with the same reference ligand chemistry.
    stage = tmp_path / "alt-stage"
    stage.mkdir()
    fixtures = write_synthetic_fixtures(stage)
    receptor = _embed("CCC", 23)
    fixtures["complex_pdb"].write_text(
        _complex_pdb(receptor, _ligand(17)), encoding="utf-8"
    )
    fixtures["complex_sha"] = sha256_file(fixtures["complex_pdb"])
    frame_freeze = json.loads(fixtures["frame_freeze"].read_text("utf-8"))
    frame_freeze["artifacts"][str(fixtures["complex_pdb"])] = {
        "sha256": fixtures["complex_sha"],
        "bytes": fixtures["complex_pdb"].stat().st_size,
    }
    fixtures["frame_freeze"].write_text(
        json.dumps(frame_freeze, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    fixtures["frame_freeze_sha"] = sha256_file(fixtures["frame_freeze"])
    mapping = json.loads(fixtures["reference_mapping"].read_text("utf-8"))
    mapping["frame_complex_sha256"] = fixtures["complex_sha"]
    mapping["frame_freeze_sha256"] = fixtures["frame_freeze_sha"]
    fixtures["reference_mapping"].write_text(
        json.dumps(mapping, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    fixtures["reference_mapping_sha"] = sha256_file(fixtures["reference_mapping"])
    approval, digest = write_full_approval(stage, fixtures)
    alt_env = {**os.environ, worker.SYNTHETIC_DELAY_ENV: "0"}
    alt = run_cli(
        *full_cli_args(stage, approval, digest, fixtures), env=alt_env, timeout=180
    )
    assert alt.returncode == 0, alt.stderr
    assert json.loads(alt.stdout)["status"] == "COMPLETED"
    alt_receptor = stage / "out" / "receptor"
    alt_count = json.loads((alt_receptor / "topology.json").read_text("utf-8"))[
        "atom_count"
    ]
    assert alt_count == base_count

    shutil.rmtree(run_dir / "receptor")
    shutil.copytree(alt_receptor, run_dir / "receptor")
    completed = _run_sf1b_cli(run_dir, tmp_path / "reentry.json")
    _assert_blocked(completed, tmp_path / "reentry.json")


def test_08_reference_coordinate_change_rejected(tmp_path, sf1a_run):
    run_dir = _copy_run(sf1a_run["out"], tmp_path)
    target = run_dir / "reference" / "coordinates.npy"
    before = sha256_file(target)
    _flip_one_bit(target)
    assert sha256_file(target) != before
    completed = _run_sf1b_cli(run_dir, tmp_path / "reentry.json")
    _assert_blocked(completed, tmp_path / "reentry.json")


def test_09a_partial_sf1a_run_blocks_sf1b_entry(tmp_path):
    """Matrix 9: a genuinely partial SF-1A run must not reach SF-1B."""

    stage = tmp_path / "partial-stage"
    stage.mkdir()
    fixtures = write_synthetic_fixtures(stage)
    bad = CANDIDATE_IDS[0]
    # A valid synthetic pickle whose ligand has the wrong heavy-atom count: the
    # CASF pins still verify, but this one candidate fails preparation while the
    # other three complete, producing a genuine PARTIAL run (not an ABORTED one).
    wrong_ligand = _embed("CCCC", 13)
    raw = pickle.dumps((wrong_ligand, fixtures["pockets"][bad]), protocol=4)
    (fixtures["inputs"] / bad).write_bytes(raw)
    fixtures["casf_shas"][bad] = sha256_bytes(raw)
    approval, digest = write_full_approval(stage, fixtures)
    completed = run_cli(
        *full_cli_args(stage, approval, digest, fixtures),
        env={**os.environ, worker.SYNTHETIC_DELAY_ENV: "0"},
        timeout=180,
    )
    assert completed.returncode == 0, completed.stderr
    summary = json.loads(completed.stdout)
    assert summary["status"] == "PARTIAL"
    assert summary["failed_count"] == 1
    assert summary["completed_count"] == len(CANDIDATE_IDS) - 1
    run_dir = stage / "out"
    manifest = json.loads((run_dir / "artifact_manifest.json").read_text("utf-8"))
    assert manifest["complete"] is False
    reentry = tmp_path / "reentry.json"
    sf1b = _run_sf1b_cli(run_dir, reentry)
    _assert_blocked(sf1b, reentry)


def test_09b_missing_artifact_file_blocks_sf1b_entry(tmp_path, sf1a_run):
    run_dir = _copy_run(sf1a_run["out"], tmp_path)
    (run_dir / "ligands" / CANDIDATE_IDS[0] / "record.json").unlink()
    reentry = tmp_path / "reentry.json"
    sf1b = _run_sf1b_cli(run_dir, reentry)
    _assert_blocked(sf1b, reentry)


def test_10_native_scorer_calls_zero_static_and_runtime(tmp_path, sf1a_run):
    # SF-1A runtime spy: no native scorer call, output flags explicitly zero.
    _assert_no_native_scorer_calls(sf1a_run["spy_lines"])
    assert sf1a_run["summary"]["scorer_called"] is False
    assert (
        sf1a_run["summary"]["evaluator_calls_before"]
        == sf1a_run["summary"]["evaluator_calls_after"]
        == 104
    )

    # SF-1B runtime spy on the clean artifact-only run: success but zero calls.
    run_dir = _copy_run(sf1a_run["out"], tmp_path)
    spy_dir, log_path = _write_spy(tmp_path)
    env = _spy_env(
        spy_dir,
        log_path,
        guarded_dirs=tuple(
            p
            for p in (
                sf1a_run["fixtures"]["inputs"],
                sf1a_run["fixtures"]["complex_pdb"],
                sf1a_run["fixtures"]["frame_freeze"],
                sf1a_run["fixtures"]["reference_mapping"],
            )
        ),
    )
    reentry = tmp_path / "reentry.json"
    completed = _run_sf1b_cli(run_dir, reentry, env=env)
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(reentry.read_text("utf-8"))
    assert payload["scorer_called"] is False
    assert payload["evaluator_calls"] == 0
    lines = _spy_lines(log_path)
    _assert_no_native_scorer_calls(lines)

    # Static AST evidence: the entry points and SF-1A/SF-1B handoff modules
    # neither import nor name the native scorer entry points.
    files = [
        REPO_ROOT / "tools" / "r7" / "run_sf1a_preparation.py",
        REPO_ROOT / "tools" / "r7" / "run_sf1b_prepared_reentry.py",
        REPO_ROOT / "betelgeuze_engine_v2" / "docking" / "r7_sf1a_molecule_artifact.py",
        REPO_ROOT / "betelgeuze_engine_v2" / "docking" / "r7_sf1a_artifact_store.py",
        REPO_ROOT / "betelgeuze_engine_v2" / "docking" / "r7_sf1b_prepared_context.py",
        REPO_ROOT / "betelgeuze_engine_v2" / "docking" / "r7_sf1b_prepared_run.py",
        REPO_ROOT
        / "betelgeuze_engine_v2"
        / "docking"
        / "r7_1gpk_preparation_runner.py",
        REPO_ROOT
        / "betelgeuze_engine_v2"
        / "docking"
        / "r7_1gpk_preparation_worker.py",
    ]
    for path in files:
        assert path.is_file(), f"missing execution-path file: {path}"
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)} | {
            node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)
        }
        assert not (names & set(NATIVE_SCORER_SYMBOLS)), (
            f"{path} names a native scorer entry point"
        )
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert "scorer_v1" not in node.module, (
                    f"{path} imports native scorer module {node.module}"
                )
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "scorer_v1" not in alias.name, (
                        f"{path} imports native scorer module {alias.name}"
                    )
