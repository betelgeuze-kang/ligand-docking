#!/usr/bin/env python3
"""Static verification of the R7-1B REV7 contracts (synthetic fixtures only).

Verifies, without loading any CASF input or calling any scorer:

* P0-1: the coordinate inspector executed by the correspondence runner is
  pinned by path AND SHA256; the pinned file/stem check and the runtime report
  check both fail closed for missing, swapped, mismatched or non-pinned values;
* P0-2: the complex freeze file's own SHA256 is pinned, the freeze contract is
  checked, the target set is exactly the approved five (missing/extra
  rejected), every artifact SHA matches the approved target -> complex map, and
  the shared input validation is called by both ``--preflight-only`` and real
  execution before the run claim is created;
* P0-3: the strict pinned selection path (``rules.decide_with_pins`` /
  ``rules.decide(row, approved_pins=...)``) accepts frozen frame evidence only
  when the target's approved complex SHA, the approved freeze SHA and the
  frozen kind all match; synthetic fixtures, transplanted or tampered evidence
  and unknown targets are excluded; the runner's target-aware row path records
  the pinned eligibility.

Every fixture is constructed in memory from constants in this file. No file
under ``data/`` is read and no molecule is deserialised. The only files hashed
are the frozen manifest bytes, the existing complex-freeze metadata JSON and
the coordinate inspector source, all static provenance files.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import inspect
import json
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.docking import (  # noqa: E402
    isolated_pickle_loader,
    loader_identity,
    r7_correspondence_contract as contract,
)
from betelgeuze_engine_v2.docking import r7_selection_rules as rules  # noqa: E402
from tools.r7 import run_coordinate_correspondence as runner  # noqa: E402

VERIFICATION_CONTRACT = "r7-1b7-verification/1.0.0"
DEFAULT_OUT_DIR = ROOT / "r7-evidence" / "r7-1b7"
MANIFEST_SHA256 = (
    "182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c"
)
SYNTHETIC_TARGETS = ("1gpk", "2xb8", "3b27", "3uo4", "4ivc")


# ---------------------------------------------------------------------------
# Small synthetic fixtures (in memory; no I/O, no deserialisation)
# ---------------------------------------------------------------------------


def _atom_line(record, serial, name, element, xyz):
    x, y, z = xyz
    atom_name = f" {name:<3s}"[:4]
    return (
        f"{record:<6s}{serial:>5d} {atom_name} LIG A   1    "
        f"{x:>8.3f}{y:>8.3f}{z:>8.3f}{1.00:>6.2f}{0.00:>6.2f}          "
        f"{element:>2s}"
    )


def _carboxylate(carbons: int = 14, symmetric: bool = False):
    elements = ["C"] * carbons + ["O", "O"]
    coords = [(float(index), 0.0, 0.0) for index in range(carbons)]
    coords += [
        (float(carbons - 1), 1.0, 0.0),
        (float(carbons - 1), -1.0, 0.0)
        if symmetric
        else (float(carbons - 3), -1.2, 0.4),
    ]
    return elements, coords


def _ligand_pdb(elements, coords):
    lines = [
        _atom_line("HETATM", serial, element, element, xyz)
        for serial, (element, xyz) in enumerate(zip(elements, coords), start=1)
    ]
    for index in range(len(elements) - 1):
        a, b = index + 1, index + 2
        lines.append(f"CONECT{a:>5d}{b:>5d}")
        lines.append(f"CONECT{b:>5d}{a:>5d}")
    return "\n".join(lines) + "\n"


def _protein_pdb(elements, coords):
    return (
        "\n".join(
            _atom_line("ATOM", serial, element, element, xyz)
            for serial, (element, xyz) in enumerate(zip(elements, coords), start=101)
        )
        + "\n"
    )


def _meta(elements, coords):
    return {
        "shape": "mol_pair",
        "elements": [
            {
                "atoms": len(elements),
                "heavy_atoms": len(elements),
                "elements": list(elements),
                "coords": [list(xyz) for xyz in coords],
                "bonds": [[i, i + 1] for i in range(len(elements) - 1)],
                "has_hydrogens": False,
            },
            {
                "atoms": len(elements),
                "heavy_atoms": len(elements),
                "elements": list(elements),
                "coords": [list(xyz) for xyz in coords],
                "bonds": [],
                "has_hydrogens": False,
            },
        ],
    }


def _complex_data(pdb_text, *, evidence=None):
    from betelgeuze_engine_v2.docking.ligand_reference_connectivity import (
        parse_conect_bonds,
    )
    from betelgeuze_engine_v2.docking.ligand_residue_correspondence import (
        parse_protein_atoms,
        parse_residue_coords,
        parse_residues,
    )

    data = {
        "residues": parse_residues(pdb_text),
        "residue_coords": parse_residue_coords(pdb_text),
        "residue_bonds": parse_conect_bonds(pdb_text),
        "protein": parse_protein_atoms(pdb_text),
    }
    if evidence is not None:
        data["frame_evidence"] = evidence
    return data


def _synthetic_evidence(fixture_id: str) -> dict[str, str]:
    return contract.make_frame_evidence(
        kind=contract.FRAME_KIND_SYNTHETIC_FIXTURE,
        source=contract.FRAME_SOURCE_SYNTHETIC_FIXTURE,
        fixture_id=fixture_id,
    )


def _frozen_evidence(
    target: str = "1gpk",
    *,
    complex_sha256: str | None = None,
    freeze_sha256: str | None = None,
) -> dict[str, str]:
    return contract.make_frame_evidence(
        kind=contract.FRAME_KIND_FROZEN_COMPLEX,
        source=contract.FRAME_SOURCE_FROZEN_COMPLEX,
        coordinate_frame=contract.FRAME_COORDINATE_CARTESIAN,
        complex_sha256=complex_sha256
        if complex_sha256 is not None
        else rules.APPROVED_COMPLEX_SHA256[target],
        freeze_sha256=freeze_sha256
        if freeze_sha256 is not None
        else rules.APPROVED_FREEZE_SHA256,
    )


def _base_row(**overrides: str) -> dict[str, str]:
    row = {
        "target": "1gpk",
        "file": "synthetic-row",
        "role": "numbered_candidate",
        "status": "PASS",
        "ligand_status": "MATCHED_UNIQUE",
        "copy_status": "NOT_APPLICABLE",
        "pocket_status": "SUBSET_VERIFIED",
        "metric_contract": rules.CORRESPONDENCE_CONTRACT,
        "correspondence_status": "UNIQUE_MAPPING",
        "mapping_gap_angstrom": "0.0500",
        "docking_rmsd_to_reference": "0.3000",
        "best": "0.100000",
        "second": "",
        "gap": "",
        "visited": "1",
        "total": "1",
        "exhaustive": "true",
    }
    row.update(overrides)
    return row


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _case(name, description, passed, observed, expected=""):
    return {
        "case": name,
        "description": description,
        "expected": expected,
        "observed": observed,
        "passed": bool(passed),
    }


@contextlib.contextmanager
def _patched(obj, **attrs):
    saved = {name: getattr(obj, name) for name in attrs}
    for name, value in attrs.items():
        setattr(obj, name, value)
    try:
        yield
    finally:
        for name, value in saved.items():
            setattr(obj, name, value)


class _DummyIdentity:
    def as_dict(self) -> dict[str, str]:
        return {
            "inspector_path": "synthetic-rdkit-inspector.py",
            "inspector_sha256": "a" * 64,
            "rdkit_init_sha256": "b" * 64,
            "rdkit_rdchem_so_sha256": "c" * 64,
        }


# ---------------------------------------------------------------------------
# P0-1: coordinate inspector pin + runtime report
# ---------------------------------------------------------------------------


def _inspector_cases() -> list[dict]:
    cases: list[dict] = []
    real = loader_identity.coordinate_inspector_identity()
    pinned = loader_identity.verify_coordinate_inspector_pin()
    expected_pin = loader_identity.COORDINATE_INSPECTOR_PINNED

    cases.append(
        _case(
            "inspector-pin-matches-disk",
            "verify_coordinate_inspector_pin() checks the on-disk coordinate inspector against the pinned path+sha256",
            pinned["inspector_path"] == expected_pin["inspector_path"]
            and pinned["inspector_sha256"] == expected_pin["inspector_sha256"]
            and Path(pinned["inspector_path"]).resolve()
            == Path(loader_identity.COORDINATE_INSPECTOR_PATH).resolve(),
            pinned,
            expected_pin,
        )
    )

    validated = loader_identity.validate_coordinate_inspector_runtime(real)
    cases.append(
        _case(
            "inspector-runtime-report-matches",
            "a child runtime report that equals the pinned path+sha256 is accepted",
            validated == loader_identity.coordinate_inspector_identity(),
            validated,
            real,
        )
    )

    def _rejected(reported, disk_path=None):
        try:
            loader_identity.validate_coordinate_inspector_runtime(reported, disk_path=disk_path)
        except loader_identity.LoaderIdentityError as exc:
            return str(exc)
        return ""

    variants = [
        ("inspector-runtime-report-missing", None, "did not report the coordinate inspector"),
        ("inspector-runtime-report-empty", {}, "missing inspector_path/inspector_sha256"),
        (
            "inspector-runtime-report-sha-swapped",
            {"inspector_path": real["inspector_path"], "inspector_sha256": "0" * 64},
            "different inspector SHA256",
        ),
        (
            "inspector-runtime-report-path-swapped",
            {
                "inspector_path": str(ROOT / "tools" / "r7" / "verify_rev6_contract.py"),
                "inspector_sha256": real["inspector_sha256"],
            },
            "different inspector path",
        ),
        (
            "inspector-runtime-report-partial",
            {"inspector_path": real["inspector_path"]},
            "missing inspector_path/inspector_sha256",
        ),
    ]
    for name, reported, needle in variants:
        error = _rejected(reported)
        cases.append(
            _case(
                name,
                "a missing/swapped/partial runtime inspector report is rejected",
                bool(error) and needle in error,
                {"reported": reported, "error": error},
                f"LoaderIdentityError containing {needle!r}",
            )
        )

    other = ROOT / "tools" / "r7" / "verify_rev6_contract.py"
    try:
        loader_identity.verify_coordinate_inspector_pin(other)
        disk_error = ""
    except loader_identity.LoaderIdentityError as exc:
        disk_error = str(exc)
    cases.append(
        _case(
            "inspector-pin-rejects-other-file",
            "the pin check rejects a different existing file (path/sha256 swap)",
            bool(disk_error),
            {"path": str(other), "error": disk_error},
            "LoaderIdentityError",
        )
    )

    child_source = isolated_pickle_loader._CHILD
    reports = 'meta["inspector_path"]' in child_source and 'meta["inspector_sha256"]' in child_source
    hashes = "hashlib.sha256" in child_source
    cases.append(
        _case(
            "inspector-child-reports-path-and-sha",
            "the isolated child reports both inspector_path and inspector_sha256 for the executed inspector file",
            reports and hashes,
            {"reports_path": 'meta["inspector_path"]' in child_source,
             "reports_sha": 'meta["inspector_sha256"]' in child_source,
             "hashes": hashes},
            "both keys present and hashed from the loaded file",
        )
    )

    source = inspect.getsource(runner.load_coordinate_metadata)
    before = "verify_coordinate_inspector_pin(INSPECTOR_PATH)" in source
    after = "validate_coordinate_inspector_runtime(meta, disk_path=INSPECTOR_PATH)" in source
    load_index = source.find("load_pickle_metadata(")
    before_index = source.find("verify_coordinate_inspector_pin(INSPECTOR_PATH)")
    after_index = source.find("validate_coordinate_inspector_runtime(meta, disk_path=INSPECTOR_PATH)")
    cases.append(
        _case(
            "inspector-runner-verifies-before-and-after-child",
            "load_coordinate_metadata verifies the pin before the child and validates the child report+disk pin after it",
            before and after and 0 <= before_index < load_index < after_index,
            {"before": before, "after": after,
             "order_ok": 0 <= before_index < load_index < after_index},
            "pin check -> child -> runtime+disk validation",
        )
    )

    pin_identity = loader_identity.verify_coordinate_inspector_pin()
    cases.append(
        _case(
            "inspector-pin-constant-format",
            "the pinned coordinate inspector identity is a full sha256 and an absolute path under tools/r7",
            len(pin_identity["inspector_sha256"]) == 64
            and all(ch in "0123456789abcdef" for ch in pin_identity["inspector_sha256"])
            and pin_identity["inspector_path"].endswith("tools/r7/coordinate_inspector.py"),
            pin_identity,
            "64 hex chars + tools/r7/coordinate_inspector.py",
        )
    )
    return cases


# ---------------------------------------------------------------------------
# P0-2: complex freeze pin, exact targets, shared validation ordering
# ---------------------------------------------------------------------------


def _make_synthetic_freeze(
    workdir: Path,
    name: str,
    *,
    targets=SYNTHETIC_TARGETS,
    contract_id: str | None = None,
    extra_artifacts: int = 0,
    duplicate_target: bool = False,
    mutate_entry: bool = False,
    flip_pdb: str | None = None,
    remove_pdb: str | None = None,
    bad_json: bool = False,
):
    """Build a synthetic freeze + synthetic PDBs; return freeze, sha, approved map."""
    root = workdir / name
    data_dir = root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    canonical: dict[str, tuple[Path, str]] = {}
    for target in SYNTHETIC_TARGETS:
        path = data_dir / f"{target}_synthetic-complex.pdb"
        path.write_text(f"SYNTHETIC COMPLEX {target}\n", encoding="utf-8")
        canonical[target] = (path, _sha256_file(path))
    approved = {target: canonical[target][1] for target in SYNTHETIC_TARGETS}
    artifacts = {}
    for target in targets:
        path, sha = canonical[target]
        artifacts[str(path)] = {"sha256": sha, "bytes": path.stat().st_size}
    if extra_artifacts:
        for index in range(extra_artifacts):
            path = data_dir / f"9zz{index}_extra.pdb"
            path.write_text(f"SYNTHETIC EXTRA {index}\n", encoding="utf-8")
            artifacts[str(path)] = {"sha256": _sha256_file(path), "bytes": path.stat().st_size}
    if duplicate_target:
        path = data_dir / "1gpk_duplicate.pdb"
        path.write_text("SYNTHETIC DUPLICATE 1gpk\n", encoding="utf-8")
        artifacts[str(path)] = {"sha256": _sha256_file(path), "bytes": path.stat().st_size}
    payload = {
        "contract": runner.COMPLEX_FREEZE_CONTRACT if contract_id is None else contract_id,
        "artifacts": artifacts,
    }
    if mutate_entry:
        key = str(canonical["3b27"][0])
        payload["artifacts"][key] = {"sha256": "f" * 64, "bytes": 1}
    if flip_pdb is not None:
        path = canonical[flip_pdb][0]
        path.write_text(f"TAMPERED COMPLEX {flip_pdb}\n", encoding="utf-8")
    if remove_pdb is not None:
        canonical[remove_pdb][0].unlink()
    freeze = root / "complex-freeze.json"
    if bad_json:
        raw = b"{not json"
    else:
        raw = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
    freeze.write_bytes(raw)
    return freeze, _sha256_bytes(raw), approved


def _freeze_error(call) -> tuple[bool, str]:
    try:
        call()
    except runner.PreflightError as exc:
        return True, str(exc)
    return False, ""


def _freeze_cases(workdir: Path) -> list[dict]:
    cases: list[dict] = []

    freeze, sha, approved = _make_synthetic_freeze(workdir, "complete")
    by_target = runner.validate_complex_freeze(
        freeze, approved_freeze_sha=sha, approved_complex_sha256=approved
    )
    cases.append(
        _case(
            "freeze-complete-target-set",
            "all five approved targets with matching PDB SHAs validate against injected synthetic pins",
            set(by_target) == set(SYNTHETIC_TARGETS) and len(by_target) == 5,
            {"targets": sorted(by_target), "freeze_sha256": sha},
            "five targets",
        )
    )

    error = _freeze_error(lambda: runner.validate_complex_freeze(freeze))
    cases.append(
        _case(
            "freeze-default-pin-rejects-synthetic",
            "without injected pins the module's approved freeze SHA pin is enforced",
            error[0] and "approved freeze pin" in error[1],
            {"rejected": error[0], "error": error[1]},
            "PreflightError: approved freeze pin",
        )
    )

    error = _freeze_error(
        lambda: runner.validate_complex_freeze(
            freeze, approved_freeze_sha="0" * 64, approved_complex_sha256=approved
        )
    )
    cases.append(
        _case(
            "freeze-sha-mismatch-rejected",
            "a freeze file whose own SHA differs from the approved freeze pin is rejected",
            error[0] and "approved freeze pin" in error[1],
            {"rejected": error[0], "error": error[1]},
            "PreflightError: approved freeze pin",
        )
    )

    for name, needle, kwargs in [
        ("freeze-contract-mismatch-rejected", "unexpected complex freeze contract",
         {"contract_id": "r7-1a3b-correspondence/9.9.9"}),
        ("freeze-missing-target-rejected", "missing=['4ivc']", {"targets": SYNTHETIC_TARGETS[:-1]}),
        ("freeze-extra-target-rejected", "extra=['9zz0']", {"extra_artifacts": 1}),
        ("freeze-duplicate-target-rejected", "two PDBs for target 1gpk", {"duplicate_target": True}),
        ("freeze-entry-sha-mismatch-rejected", "does not match the approved complex sha256",
         {"mutate_entry": True}),
        ("freeze-pdb-sha-mismatch-rejected", "complex PDB SHA256 mismatch for target 2xb8",
         {"flip_pdb": "2xb8"}),
        ("freeze-missing-pdb-rejected", "complex PDB is missing", {"remove_pdb": "3uo4"}),
        ("freeze-invalid-json-rejected", "not valid JSON", {"bad_json": True}),
    ]:
        freeze_case, freeze_sha, approved_case = _make_synthetic_freeze(
            workdir, name, **kwargs
        )
        error = _freeze_error(
            lambda: runner.validate_complex_freeze(
                freeze_case,
                approved_freeze_sha=freeze_sha,
                approved_complex_sha256=approved_case,
            )
        )
        cases.append(
            _case(
                name,
                "the complex freeze validator fails closed on the malformed fixture",
                error[0] and needle in error[1],
                {"rejected": error[0], "error": error[1]},
                f"PreflightError containing {needle!r}",
            )
        )

    missing_freeze = workdir / "does-not-exist-freeze.json"
    error = _freeze_error(
        lambda: runner.validate_complex_freeze(
            missing_freeze, approved_freeze_sha="a" * 64, approved_complex_sha256=approved
        )
    )
    cases.append(
        _case(
            "freeze-missing-file-rejected",
            "a missing complex freeze file is rejected",
            error[0] and "missing" in error[1],
            {"rejected": error[0], "error": error[1]},
            "PreflightError: complex freeze file is missing",
        )
    )

    source = inspect.getsource(runner.validate_inputs)
    uses_default = "validate_complex_freeze(complex_freeze_path)" in source
    manifest_check = "frozen manifest SHA256" in source
    target_check = "frozen manifest target set mismatch" in source
    cases.append(
        _case(
            "unified-validation-uses-approved-freeze-defaults",
            "validate_inputs calls validate_complex_freeze with the module's approved pins and checks manifest SHA+target set",
            uses_default and manifest_check and target_check,
            {"uses_default_freeze_validation": uses_default,
             "manifest_sha_check": manifest_check,
             "manifest_target_set_check": target_check},
            "all true",
        )
    )

    preflight_source = inspect.getsource(runner.preflight)
    batch_source = inspect.getsource(runner.run_coordinate_batch)
    validate_index = batch_source.find("validate_inputs(")
    claim_index = batch_source.find("claim_run(")
    cases.append(
        _case(
            "preflight-and-run-share-validation-before-claim",
            "preflight() delegates to validate_inputs() and run_coordinate_batch validates inputs before claim_run()",
            "validate_inputs(" in preflight_source
            and 0 <= validate_index < claim_index,
            {"preflight_delegates": "validate_inputs(" in preflight_source,
             "validate_index": validate_index, "claim_index": claim_index},
            "validate_inputs before claim_run",
        )
    )

    manifest = ROOT / "docs" / "r7" / "R7-0-INPUT-MANIFEST-FROZEN.tsv"
    manifest_ok = (
        manifest.is_file()
        and _sha256_file(manifest) == MANIFEST_SHA256
        and runner.FROZEN_MANIFEST_SHA256 == MANIFEST_SHA256
    )
    cases.append(
        _case(
            "frozen-manifest-sha-pinned",
            "the frozen manifest file's SHA256 equals the pinned 182f37... value used by the runner",
            manifest_ok,
            {"sha256": _sha256_file(manifest) if manifest.is_file() else "missing"},
            MANIFEST_SHA256,
        )
    )

    freeze_file = ROOT / "r7-evidence" / "r7-1a3b" / "complex-freeze.json"
    try:
        freeze_sha = _sha256_file(freeze_file)
        payload = json.loads(freeze_file.read_text(encoding="utf-8"))
        artifacts = payload.get("artifacts") if isinstance(payload, dict) else None
        targets_from_freeze = {
            runner._freeze_target(key) for key in (artifacts or {})
        }
        entries_ok = isinstance(artifacts, dict) and all(
            isinstance(artifact, dict)
            and artifact.get("sha256")
            == rules.APPROVED_COMPLEX_SHA256.get(runner._freeze_target(key))
            for key, artifact in artifacts.items()
        )
        provenance_ok = (
            freeze_sha == rules.APPROVED_FREEZE_SHA256
            and payload.get("contract") == runner.COMPLEX_FREEZE_CONTRACT
            and targets_from_freeze == set(rules.APPROVED_TARGETS)
            and entries_ok
        )
        observed = {
            "sha256": freeze_sha,
            "contract": payload.get("contract"),
            "targets": sorted(targets_from_freeze),
            "entries_match_approved_map": entries_ok,
        }
    except (OSError, ValueError) as exc:
        provenance_ok = False
        observed = {"error": str(exc)}
    cases.append(
        _case(
            "freeze-provenance-matches-approved-pins",
            "the existing complex-freeze metadata hashes to the approved freeze pin, names the contract and carries exactly the five approved targets with approved SHAs",
            provenance_ok,
            observed,
            {
                "sha256": rules.APPROVED_FREEZE_SHA256,
                "contract": runner.COMPLEX_FREEZE_CONTRACT,
                "targets": sorted(rules.APPROVED_TARGETS),
            },
        )
    )
    return cases


# ---------------------------------------------------------------------------
# P0-3: pinned frame cross-check in selection rules
# ---------------------------------------------------------------------------


def _decide_observed(outcome) -> dict:
    return {
        "eligibility": outcome.eligibility,
        "primary": outcome.primary,
        "flags": list(outcome.flags),
        "reason": outcome.reason,
    }


def _selection_cases() -> list[dict]:
    cases: list[dict] = []

    def add(
        name,
        description,
        row,
        expected,
        *,
        pins="default",
        flag=None,
        reason_contains="",
        unpinned_primary=None,
    ):
        if pins == "default":
            pinned_outcome = rules.decide_with_pins(row)
        else:
            pinned_outcome = rules.decide(row, approved_pins=pins)
        unpinned_outcome = rules.decide(row)
        observed = _decide_observed(pinned_outcome) | {
            "unpinned_eligibility": unpinned_outcome.eligibility,
        }
        passed = (
            pinned_outcome.eligibility == expected
            and pinned_outcome.primary is (expected == rules.PRIMARY)
        )
        if flag is not None:
            passed = passed and flag in pinned_outcome.flags
        if reason_contains:
            passed = passed and reason_contains in pinned_outcome.reason
        if unpinned_primary is not None:
            passed = passed and (unpinned_outcome.primary is unpinned_primary)
        cases.append(_case(name, description, passed, observed, expected))

    valid = _base_row() | _frozen_evidence("1gpk")
    add(
        "pinned-primary-control",
        "valid frozen evidence for the approved target passes the pinned cross-check and stays PRIMARY",
        valid,
        rules.PRIMARY,
        unpinned_primary=True,
    )

    cross = _base_row() | _frozen_evidence("2xb8")
    add(
        "pinned-cross-target-transplant-rejected",
        "evidence carrying another target's approved complex SHA is excluded by the pinned cross-check (unpinned validation alone would pass)",
        cross,
        rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE,
        flag=rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING,
        reason_contains="FRAME_EVIDENCE_MISMATCH",
        unpinned_primary=True,
    )

    add(
        "pinned-freeze-sha-mismatch-rejected",
        "evidence carrying a freeze SHA other than the approved freeze pin is excluded by the pinned cross-check",
        _base_row() | _frozen_evidence("1gpk", freeze_sha256="0" * 64),
        rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE,
        flag=rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING,
        reason_contains="FRAME_EVIDENCE_MISMATCH",
        unpinned_primary=True,
    )

    add(
        "pinned-synthetic-fixture-rejected",
        "self-consistent synthetic-fixture evidence is rejected in pinned mode (required kind is FROZEN_COMPLEX_FREEZE)",
        _base_row() | _synthetic_evidence("rev7-fixture"),
        rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE,
        flag=rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING,
        reason_contains="FRAME_EVIDENCE_INVALID",
        unpinned_primary=True,
    )

    add(
        "pinned-missing-evidence-rejected",
        "missing evidence columns are excluded in pinned mode",
        _base_row(),
        rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE,
        flag=rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING,
        reason_contains="FRAME_EVIDENCE_MISSING",
        unpinned_primary=False,
    )

    tampered = _base_row() | _frozen_evidence("1gpk") | {
        "frame_evidence_sha256": "0" * 64
    }
    add(
        "pinned-tampered-digest-rejected",
        "frozen evidence with a tampered digest is excluded in pinned mode",
        tampered,
        rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE,
        flag=rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING,
        reason_contains="FRAME_EVIDENCE_CONTRADICTORY",
        unpinned_primary=False,
    )

    add(
        "pinned-unknown-target-rejected",
        "a target absent from the approved sha256 table is excluded even when its evidence is otherwise valid",
        _base_row(target="9zzz") | _frozen_evidence("1gpk"),
        rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE,
        flag=rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING,
        reason_contains="no approved complex sha256 pin",
        unpinned_primary=True,
    )

    add(
        "pinned-malformed-pins-rejected",
        "malformed approved-pin data fails closed",
        valid,
        rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE,
        pins={"complex_sha256_by_target": {}, "freeze_sha256": ""},
        flag=rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING,
        reason_contains="approved frame pins",
    )

    add(
        "pinned-incompatible-pins-contract-rejected",
        "pins naming a different frame-evidence contract fail closed",
        valid,
        rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE,
        pins={
            **rules.APPROVED_FRAME_PINS,
            "frame_evidence_contract": "r7-1b6-frame-evidence/9.9.9",
        },
        flag=rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING,
    )

    add(
        "pinned-legacy-correspondence-not-primary",
        "a legacy r7-1b6 correspondence contract row is diagnostic only, never PRIMARY",
        _base_row() | _frozen_evidence("1gpk") | {
            "metric_contract": "r7-1b6-correspondence/1.0.0"
        },
        rules.LEGACY_DIAGNOSTIC,
    )

    add(
        "pinned-contract-mismatch-not-primary",
        "a row with an unknown correspondence contract ID is legacy diagnostic only, never PRIMARY",
        _base_row() | _frozen_evidence("1gpk") | {
            "metric_contract": "r7-1b7-correspondence/9.9.9"
        },
        rules.LEGACY_DIAGNOSTIC,
    )

    add(
        "pinned-non-numbered-role-not-primary",
        "a non-numbered-candidate role never reaches PRIMARY even with verified frame evidence",
        _base_row(role="ligand_alias") | _frozen_evidence("1gpk"),
        rules.EXCLUDED_REFERENCE_ALIAS,
    )

    add(
        "pinned-partial-pocket-not-primary",
        "PARTIAL_SUBSET pocket evidence never reaches PRIMARY",
        _base_row(pocket_status="PARTIAL_SUBSET") | _frozen_evidence("1gpk"),
        rules.EXCLUDED_POCKET_EVIDENCE,
    )

    exhaustive_observed = {}
    for value in ("", "TRUE", "1", "false"):
        outcome = rules.decide_with_pins(
            _base_row(exhaustive=value) | _frozen_evidence("1gpk")
        )
        exhaustive_observed[repr(value)] = outcome.eligibility
    cases.append(
        _case(
            "pinned-exhaustive-malformed-variants",
            "only the literal exhaustive=='true' with valid counts permits UNIQUE_MAPPING; empty/TRUE/1/false are UNIQUENESS_UNVERIFIED",
            all(value == rules.UNIQUENESS_UNVERIFIED for value in exhaustive_observed.values()),
            exhaustive_observed,
            rules.UNIQUENESS_UNVERIFIED,
        )
    )

    numeric_observed = {}
    for name, overrides in {
        "visited-alpha": {"visited": "abc", "total": "1"},
        "visited-negative": {"visited": "-1", "total": "1"},
        "total-nonnumeric": {"visited": "1", "total": "x"},
        "total-zero": {"visited": "0", "total": "0"},
        "visited-below-total": {"visited": "2", "total": "12"},
        "second-not-numeric": {"second": "n/a"},
        "best-negative": {"best": "-0.1"},
    }.items():
        outcome = rules.decide_with_pins(
            _base_row(**overrides) | _frozen_evidence("1gpk")
        )
        numeric_observed[name] = outcome.eligibility
    cases.append(
        _case(
            "pinned-malformed-numeric-variants",
            "non-numeric, negative, zero and visited<total enumeration fields fail closed to UNIQUENESS_UNVERIFIED",
            all(value == rules.UNIQUENESS_UNVERIFIED for value in numeric_observed.values()),
            numeric_observed,
            rules.UNIQUENESS_UNVERIFIED,
        )
    )

    rows = [valid, cross]
    pinned_rows, _pinned_summary = rules.evaluate_rows(
        rows, approved_pins=rules.APPROVED_FRAME_PINS
    )
    unpinned_rows, _unpinned_summary = rules.evaluate_rows(rows)
    cases.append(
        _case(
            "evaluate-rows-pinned-flag",
            "evaluate_rows(rows, approved_pins=...) applies the pinned cross-check; without pins it keeps the unpinned behaviour",
            [item.eligibility for item in pinned_rows]
            == [rules.PRIMARY, rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE]
            and [item.eligibility for item in unpinned_rows]
            == [rules.PRIMARY, rules.PRIMARY],
            {
                "pinned": [item.eligibility for item in pinned_rows],
                "unpinned": [item.eligibility for item in unpinned_rows],
            },
            [rules.PRIMARY, rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE],
        )
    )

    direct = rules.decide(valid, approved_pins=rules.APPROVED_FRAME_PINS)
    via_helper = rules.decide_with_pins(valid)
    cases.append(
        _case(
            "decide-approved-pins-equals-decide-with-pins",
            "decide(row, approved_pins=APPROVED_FRAME_PINS) and decide_with_pins(row) return the same decision",
            direct.as_dict() == via_helper.as_dict(),
            {"direct": direct.as_dict(), "helper": via_helper.as_dict()},
            "identical",
        )
    )
    return cases


# ---------------------------------------------------------------------------
# Runner cases: target-aware rows, TSV round-trip, validation-before-claim
# ---------------------------------------------------------------------------


def _runner_row_fixture():
    elements, coords = _carboxylate(14, symmetric=False)
    pdb_text = _ligand_pdb(elements, coords) + _protein_pdb(elements, coords)
    return elements, coords, pdb_text, _meta(elements, coords)


def _runner_full_row(row: dict, target: str = "1gpk") -> dict[str, str]:
    return {"target": target, "file": "synthetic-row.pdb", "role": "numbered_candidate", **row}


def _runner_cases(workdir: Path) -> list[dict]:
    cases: list[dict] = []
    elements, coords, pdb_text, meta = _runner_row_fixture()
    base_complex = _complex_data(pdb_text)

    def evaluated(evidence=None, *, target="1gpk"):
        data = dict(base_complex)
        if evidence is not None:
            data["frame_evidence"] = evidence
        return runner.evaluate_row(
            meta,
            data,
            target=target,
            role="numbered_candidate",
            file_name="synthetic-row.pdb",
        )

    row_primary = evaluated(_frozen_evidence("1gpk"))
    outcome = rules.decide_with_pins(_runner_full_row(row_primary))
    cases.append(
        _case(
            "runner-target-frozen-approved-primary",
            "the target-aware runner row with approved frozen evidence records SHARED_COMPLEX_FRAME and pinned PRIMARY eligibility",
            row_primary["reference_frame_status"] == contract.SHARED_COMPLEX_FRAME
            and row_primary["eligibility"] == rules.PRIMARY
            and outcome.eligibility == rules.PRIMARY
            and row_primary["metric_contract"] == contract.CONTRACT_ID,
            {
                "reference_frame_status": row_primary["reference_frame_status"],
                "eligibility": row_primary["eligibility"],
                "pinned_decision": outcome.eligibility,
                "metric_contract": row_primary["metric_contract"],
            },
            {"frame": contract.SHARED_COMPLEX_FRAME, "eligibility": rules.PRIMARY},
        )
    )

    row_fixture = evaluated(_synthetic_evidence("rev7-fixture"))
    outcome_fixture = rules.decide_with_pins(_runner_full_row(row_fixture))
    cases.append(
        _case(
            "runner-target-fixture-evidence-rejected",
            "synthetic-fixture evidence is never accepted on the target-aware runner row",
            row_fixture["reference_frame_status"] == contract.FRAME_EVIDENCE_INVALID
            and row_fixture["reference_frame_status"] != contract.SHARED_COMPLEX_FRAME
            and row_fixture["eligibility"] == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
            and outcome_fixture.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
            and outcome_fixture.primary is False,
            {
                "reference_frame_status": row_fixture["reference_frame_status"],
                "eligibility": row_fixture["eligibility"],
                "pinned_decision": outcome_fixture.eligibility,
                "flags": list(outcome_fixture.flags),
            },
            {"frame": contract.FRAME_EVIDENCE_INVALID,
             "eligibility": rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE},
        )
    )

    row_cross = evaluated(_frozen_evidence("2xb8"))
    outcome_cross = rules.decide_with_pins(_runner_full_row(row_cross))
    cases.append(
        _case(
            "runner-target-cross-target-evidence-rejected",
            "evidence carrying another target's approved complex SHA is recorded as FRAME_EVIDENCE_MISMATCH and excluded",
            row_cross["reference_frame_status"] == contract.FRAME_EVIDENCE_MISMATCH
            and row_cross["eligibility"] == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
            and outcome_cross.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
            and outcome_cross.primary is False,
            {
                "reference_frame_status": row_cross["reference_frame_status"],
                "eligibility": row_cross["eligibility"],
                "pinned_decision": outcome_cross.eligibility,
                "flags": list(outcome_cross.flags),
            },
            {"frame": contract.FRAME_EVIDENCE_MISMATCH,
             "eligibility": rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE},
        )
    )

    row_missing = evaluated(None)
    cases.append(
        _case(
            "runner-target-missing-evidence-excluded",
            "a target-aware runner row without frame evidence is FRAME_EVIDENCE_MISSING and excluded",
            row_missing["reference_frame_status"] == contract.FRAME_EVIDENCE_MISSING
            and row_missing["eligibility"] == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE,
            {
                "reference_frame_status": row_missing["reference_frame_status"],
                "eligibility": row_missing["eligibility"],
            },
            {"frame": contract.FRAME_EVIDENCE_MISSING,
             "eligibility": rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE},
        )
    )

    row_legacy = evaluated(_synthetic_evidence("rev7-legacy"), target=None)
    cases.append(
        _case(
            "runner-no-target-legacy-fixture-preserved",
            "without a target the REV6 synthetic-fixture behaviour for static tests is preserved",
            row_legacy["reference_frame_status"] == contract.SHARED_COMPLEX_FRAME
            and row_legacy["eligibility"] == rules.PRIMARY,
            {
                "reference_frame_status": row_legacy["reference_frame_status"],
                "eligibility": row_legacy["eligibility"],
            },
            {"frame": contract.SHARED_COMPLEX_FRAME, "eligibility": rules.PRIMARY},
        )
    )

    tsv = workdir / "roundtrip.rows.tsv"
    writer = runner._RowWriter(tsv)
    writer.write(_runner_full_row(row_primary))
    writer.close()
    with tsv.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        header = list(reader.fieldnames or [])
        read_primary = next(reader)
    read_outcome = rules.decide_with_pins(read_primary)
    tsv_missing = workdir / "roundtrip-missing.rows.tsv"
    writer = runner._RowWriter(tsv_missing)
    writer.write(_runner_full_row(row_missing))
    writer.close()
    with tsv_missing.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        read_missing = next(reader)
    missing_outcome = rules.decide_with_pins(read_missing)
    cases.append(
        _case(
            "runner-tsv-roundtrip-pinned",
            "writer -> reader -> decide_with_pins preserves all frame columns and the eligibility column",
            all(column in header for column in contract.FRAME_EVIDENCE_COLUMNS)
            and "eligibility" in header
            and len(header) == len(runner.ROW_COLUMNS)
            and read_primary["reference_frame_status"] == contract.SHARED_COMPLEX_FRAME
            and read_outcome.eligibility == rules.PRIMARY
            and read_missing["reference_frame_status"] == contract.FRAME_EVIDENCE_MISSING
            and missing_outcome.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE,
            {
                "header_columns": len(header),
                "expected_columns": len(runner.ROW_COLUMNS),
                "frame_columns_present": all(
                    column in header for column in contract.FRAME_EVIDENCE_COLUMNS
                ),
                "eligibility_column": "eligibility" in header,
                "primary_eligibility": read_outcome.eligibility,
                "missing_eligibility": missing_outcome.eligibility,
            },
            {"columns": len(runner.ROW_COLUMNS), "primary": rules.PRIMARY,
             "missing": rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE},
        )
    )

    # -- synthetic batch: invalid freeze target set aborts BEFORE the claim ----
    invalid_root = workdir / "batch-invalid"
    invalid_root.mkdir(parents=True, exist_ok=True)
    freeze_bad, freeze_bad_sha, approved_bad = _make_synthetic_freeze(
        invalid_root, "freeze", targets=SYNTHETIC_TARGETS, extra_artifacts=1
    )
    manifest_bad = invalid_root / "manifest.tsv"
    manifest_bad.write_text("synthetic manifest\n", encoding="utf-8")
    manifest_bad_sha = _sha256_file(manifest_bad)
    out_bad = invalid_root / "out"
    synthetic_pins = {
        "1gpk": approved_bad["1gpk"],
    }
    fake_row = types.SimpleNamespace(
        target="1gpk",
        file_name="1gpk_synthetic.pkl",
        role="numbered_candidate",
        sha256="a" * 64,
    )
    with _patched(
        runner,
        APPROVED_COMPLEX_SHA256=synthetic_pins,
        APPROVED_FREEZE_SHA256=freeze_bad_sha,
        APPROVED_TARGETS=frozenset({"1gpk"}),
        EXPECTED_ROWS=1,
        load_frozen_manifest=lambda path: [fake_row],
    ):
        record_bad = runner.run_coordinate_batch(
            manifest_path=manifest_bad,
            data_dir=invalid_root,
            out_dir=out_bad,
            run_id="rev7-invalid",
            user_site=str(invalid_root),
            complex_freeze_path=freeze_bad,
            budget_seconds=60,
            expected_manifest_sha=manifest_bad_sha,
            loader=lambda *a, **k: meta,
        )
    claim_bad = out_bad / "run-rev7-invalid.claim"
    rows_bad = out_bad / "run-rev7-invalid.rows.tsv"
    cases.append(
        _case(
            "runner-batch-invalid-freeze-aborts-before-claim",
            "an extra freeze target aborts with ABORTED_PREFLIGHT and creates no claim file or rows TSV",
            record_bad.get("status") == "ABORTED_PREFLIGHT"
            and "complex freeze target set mismatch" in str(record_bad.get("abort_reason", ""))
            and not claim_bad.exists()
            and not rows_bad.exists(),
            {
                "status": record_bad.get("status"),
                "abort_reason": record_bad.get("abort_reason"),
                "claim_exists": claim_bad.exists(),
                "rows_exists": rows_bad.exists(),
            },
            {"status": "ABORTED_PREFLIGHT", "claim_exists": False, "rows_exists": False},
        )
    )

    # -- synthetic batch: full target-aware real row path reaches pinned PRIMARY
    ok_root = workdir / "batch-ok"
    ok_data = ok_root / "data"
    ok_data.mkdir(parents=True, exist_ok=True)
    complex_path = ok_data / "1gpk_synthetic-complex.pdb"
    complex_path.write_text(pdb_text, encoding="utf-8")
    complex_sha = _sha256_file(complex_path)
    freeze_payload = {
        "contract": runner.COMPLEX_FREEZE_CONTRACT,
        "artifacts": {
            str(complex_path): {"sha256": complex_sha, "bytes": complex_path.stat().st_size}
        },
    }
    freeze_ok = ok_root / "complex-freeze.json"
    freeze_raw = json.dumps(freeze_payload, indent=2, sort_keys=True).encode("utf-8")
    freeze_ok.write_bytes(freeze_raw)
    freeze_ok_sha = _sha256_bytes(freeze_raw)
    manifest_ok = ok_root / "manifest.tsv"
    manifest_ok.write_text("synthetic manifest ok\n", encoding="utf-8")
    manifest_ok_sha = _sha256_file(manifest_ok)
    out_ok = ok_root / "out"
    synthetic_pins = {"1gpk": complex_sha}
    synthetic_frame_pins = {
        "complex_sha256_by_target": synthetic_pins,
        "freeze_sha256": freeze_ok_sha,
        "frame_evidence_contract": contract.FRAME_EVIDENCE_CONTRACT,
        "required_kind": contract.FRAME_KIND_FROZEN_COMPLEX,
    }

    def _fake_approved(user_site):
        return {
            "rdkit_init_path": "synthetic/rdkit/__init__.py",
            "rdkit_init_sha256": "b" * 64,
            "rdkit_rdchem_so_path": "synthetic/rdkit/Chem/rdchem.so",
            "rdkit_rdchem_so_sha256": "c" * 64,
        }

    with _patched(
        runner,
        APPROVED_COMPLEX_SHA256=synthetic_pins,
        APPROVED_FREEZE_SHA256=freeze_ok_sha,
        APPROVED_TARGETS=frozenset({"1gpk"}),
        APPROVED_FRAME_PINS=synthetic_frame_pins,
        EXPECTED_ROWS=1,
        load_frozen_manifest=lambda path: [fake_row],
        verify_default_identity=lambda: _DummyIdentity(),
        assert_runtime_matches=_fake_approved,
        os_isolation_available=lambda: True,
        verify_coordinate_inspector_pin=lambda path=None: {
            "inspector_path": "synthetic-coordinate-inspector.py",
            "inspector_sha256": "d" * 64,
        },
    ), _patched(rules, APPROVED_FRAME_PINS=synthetic_frame_pins):
        record_ok = runner.run_coordinate_batch(
            manifest_path=manifest_ok,
            data_dir=ok_root,
            out_dir=out_ok,
            run_id="rev7-ok",
            user_site=str(ok_root),
            complex_freeze_path=freeze_ok,
            budget_seconds=60,
            expected_manifest_sha=manifest_ok_sha,
            loader=lambda *a, **k: meta,
        )
    claim_ok = out_ok / "run-rev7-ok.claim"
    rows_ok = out_ok / "run-rev7-ok.rows.tsv"
    read_ok = {}
    if rows_ok.is_file():
        with rows_ok.open(newline="", encoding="utf-8") as handle:
            read_ok = next(csv.DictReader(handle, delimiter="\t"))
    outcome_ok = (
        rules.decide(read_ok, approved_pins=synthetic_frame_pins) if read_ok else None
    )
    cases.append(
        _case(
            "runner-batch-real-row-path-pinned-primary",
            "the synthetic batch reaches the target-aware evaluate_row path, writes a pinned PRIMARY row and creates the claim only after validation",
            record_ok.get("status") == "COMPLETED"
            and claim_ok.is_file()
            and read_ok.get("reference_frame_status") == contract.SHARED_COMPLEX_FRAME
            and read_ok.get("eligibility") == rules.PRIMARY
            and outcome_ok is not None
            and outcome_ok.eligibility == rules.PRIMARY
            and read_ok.get("metric_contract") == contract.CONTRACT_ID,
            {
                "status": record_ok.get("status"),
                "claim_exists": claim_ok.is_file(),
                "reference_frame_status": read_ok.get("reference_frame_status"),
                "eligibility": read_ok.get("eligibility"),
                "pinned_decision": outcome_ok.eligibility if outcome_ok else "",
                "metric_contract": read_ok.get("metric_contract"),
            },
            {"status": "COMPLETED", "frame": contract.SHARED_COMPLEX_FRAME,
             "eligibility": rules.PRIMARY},
        )
    )

    return cases


# ---------------------------------------------------------------------------
# Report + Markdown
# ---------------------------------------------------------------------------


def _status_counts(cases: list[dict]) -> dict:
    return {
        "total": len(cases),
        "passed": sum(1 for case in cases if case.get("passed")),
        "failed": sum(1 for case in cases if not case.get("passed")),
    }


def _md_observed(observed) -> str:
    text = json.dumps(observed, ensure_ascii=False, sort_keys=True)
    return text if len(text) <= 360 else text[:357] + "..."


def render_markdown(report: dict) -> str:
    lines = [
        "# R7-1B REV7 static verification",
        "",
        f"- verification contract: `{report['verification_contract']}`",
        f"- verdict: **{report['verdict']}**",
        f"- cases: **{report['summary']['passed']}/{report['summary']['total']} passed** "
        f"({report['summary']['failed']} failed)",
        f"- frozen manifest SHA256: `{report['manifest_sha256']}`",
        "",
        "## Contracts",
        "",
        "| role | contract |",
        "| --- | --- |",
    ]
    for role, value in report["contracts"].items():
        lines.append(f"| {role} | `{value}` |")
    lines += [
        "",
        "## Approved pins",
        "",
        f"- complex freeze SHA256: `{report['approved_pins']['freeze_sha256']}`",
        f"- targets: `{', '.join(report['approved_pins']['targets'])}`",
        f"- coordinate inspector SHA256: `{report['approved_pins']['coordinate_inspector_sha256']}`",
        "",
        "## Cases",
        "",
    ]
    sections = [
        ("P0-1 coordinate inspector pin and runtime validation", report["inspector_cases"]),
        ("P0-2 freeze pin, exact targets and shared validation", report["freeze_cases"]),
        ("P0-3 pinned frame cross-check in selection rules", report["selection_cases"]),
        ("Runner target-aware rows, TSV round-trip and claim ordering", report["runner_cases"]),
    ]
    for title, cases in sections:
        counts = _status_counts(cases)
        lines += [
            f"### {title}",
            "",
            f"{counts['passed']}/{counts['total']} passed",
            "",
        ]
        for case in cases:
            mark = "PASS" if case.get("passed") else "FAIL"
            lines.append(
                f"- [{mark}] `{case['case']}` — {case['description']} "
                f"(expected: `{case.get('expected', '')}`; observed: `{_md_observed(case.get('observed', ''))}`)"
            )
        lines.append("")
    lines += [
        "## Evidence notes",
        "",
        "- Synthetic fixtures only: no CASF pickle was loaded, deserialised or scored; "
        "the only files hashed are the frozen manifest, the existing complex-freeze "
        "metadata JSON and the coordinate inspector source.",
        "- `r7-evidence/r7-1b7/verification.json` and `.md` are produced by "
        "`tools/r7/verify_rev7_contract.py`; the tool exits non-zero on any failed case.",
        "- `r7-evidence/r7-1b6/` and `r7-evidence/r7-1a3b/` were read-only inputs and "
        "were not modified.",
        "",
    ]
    return "\n".join(lines)


def build_report(out_dir: Path) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix=".verify-rev7-", dir=out_dir))
    try:
        inspector_cases = _inspector_cases()
        freeze_cases = _freeze_cases(workdir)
        selection_cases = _selection_cases()
        runner_cases = _runner_cases(workdir)
    finally:
        import shutil

        shutil.rmtree(workdir, ignore_errors=True)
    cases = inspector_cases + freeze_cases + selection_cases + runner_cases
    summary = _status_counts(cases)
    report = {
        "verification_contract": VERIFICATION_CONTRACT,
        "verdict": "VERIFIED" if summary["failed"] == 0 else "FAILED",
        "summary": summary,
        "manifest_sha256": MANIFEST_SHA256,
        "contracts": {
            "correspondence": contract.CONTRACT_ID,
            "selection": rules.CONTRACT_ID,
            "run": runner.RUN_CONTRACT,
            "frame_evidence": contract.FRAME_EVIDENCE_CONTRACT,
            "complex_freeze": runner.COMPLEX_FREEZE_CONTRACT,
            "verification": VERIFICATION_CONTRACT,
        },
        "approved_pins": {
            "freeze_sha256": rules.APPROVED_FREEZE_SHA256,
            "targets": sorted(rules.APPROVED_TARGETS),
            "complex_sha256": dict(rules.APPROVED_COMPLEX_SHA256),
            "coordinate_inspector_sha256": loader_identity.COORDINATE_INSPECTOR_PINNED[
                "inspector_sha256"
            ],
            "coordinate_inspector_path": loader_identity.COORDINATE_INSPECTOR_PINNED[
                "inspector_path"
            ],
        },
        "inspector_cases": inspector_cases,
        "freeze_cases": freeze_cases,
        "selection_cases": selection_cases,
        "runner_cases": runner_cases,
        "cases": cases,
        "inputs": {
            "synthetic_fixtures_only": True,
            "casf_pickles_loaded": 0,
            "molecule_deserialization": False,
            "scoring_calls": 0,
            "files_hashed": [
                "docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv",
                "r7-evidence/r7-1a3b/complex-freeze.json",
                "tools/r7/coordinate_inspector.py",
            ],
        },
    }
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    args = parser.parse_args(argv)
    out_dir = Path(args.out_dir)
    report = build_report(out_dir)
    (out_dir / "verification.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (out_dir / "verification.md").write_text(render_markdown(report), encoding="utf-8")
    print(
        json.dumps(
            {
                "verdict": report["verdict"],
                "passed": report["summary"]["passed"],
                "total": report["summary"]["total"],
                "failed": report["summary"]["failed"],
                "out_dir": str(out_dir),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0 if report["verdict"] == "VERIFIED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
