"""Independent adversarial QA for the R7-1B4 REV7 identity/frame fixes.

Synthetic files, hashes and in-memory rows only: no CASF inputs, no pickle
deserialization, no RDKit import, no scoring.  The tests pin the fail-closed
behaviour of the coordinate-inspector identity, the complex-freeze validation
and the strict (pinned) selection decision.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from betelgeuze_engine_v2.docking import loader_identity as identity
from betelgeuze_engine_v2.docking import r7_correspondence_contract as correspondence
from betelgeuze_engine_v2.docking import r7_selection_rules as rules
from betelgeuze_engine_v2.docking.frozen_input_verifier import EXPECTED_TARGETS
from tools.r7 import run_coordinate_correspondence as runner

LIGAND_ELEMENTS = ("C", "C", "O")
LIGAND_COORDS = ((0.0, 0.0, 0.0), (1.5, 0.0, 0.0), (2.7, 0.0, 0.0))
PROTEIN_ELEMENTS = ("N", "N", "N")


# ---------------------------------------------------------------------------
# Coordinate inspector pin (REV7 P0-1 second half)
# ---------------------------------------------------------------------------


def test_coordinate_inspector_pin_matches_the_file_on_disk():
    actual = identity.verify_coordinate_inspector_pin(identity.COORDINATE_INSPECTOR_PATH)
    assert actual == identity.COORDINATE_INSPECTOR_PINNED
    assert actual["inspector_path"] == str(
        identity.COORDINATE_INSPECTOR_PATH.resolve()
    )
    assert actual["inspector_sha256"] == identity.COORDINATE_INSPECTOR_PINNED[
        "inspector_sha256"
    ]


def test_coordinate_inspector_substitution_and_sha_tamper_fail_closed(
    tmp_path, monkeypatch
):
    # A byte-identical copy at another path is still a substitution.
    copy = tmp_path / "coordinate_inspector.py"
    copy.write_bytes(identity.COORDINATE_INSPECTOR_PATH.read_bytes())
    with pytest.raises(identity.LoaderIdentityError, match="path"):
        identity.verify_coordinate_inspector_pin(copy)

    # Different bytes at the pinned path fail the SHA check.
    tampered = tmp_path / "coordinate_inspector_other.py"
    tampered.write_text("# tampered inspector\n", encoding="utf-8")
    monkeypatch.setattr(identity, "COORDINATE_INSPECTOR_PATH", tampered)
    monkeypatch.setattr(
        identity,
        "COORDINATE_INSPECTOR_PINNED",
        {
            "inspector_path": str(tampered.resolve()),
            "inspector_sha256": "0" * 64,
        },
    )
    with pytest.raises(identity.LoaderIdentityError, match="SHA256"):
        identity.verify_coordinate_inspector_pin(tampered)


def test_coordinate_inspector_runtime_report_must_match_disk_and_pin(tmp_path):
    disk = identity.verify_coordinate_inspector_pin(
        identity.COORDINATE_INSPECTOR_PATH
    )
    good = {
        "inspector_path": disk["inspector_path"],
        "inspector_sha256": disk["inspector_sha256"],
    }
    assert identity.validate_coordinate_inspector_runtime(good) == disk
    assert (
        identity.validate_coordinate_inspector_runtime(
            {"inspector_path": str(identity.COORDINATE_INSPECTOR_PATH), **good}
        )["inspector_sha256"]
        == disk["inspector_sha256"]
    )

    other = tmp_path / "other_inspector.py"
    other.write_text("# another file\n", encoding="utf-8")
    with pytest.raises(identity.LoaderIdentityError, match="different inspector path"):
        identity.validate_coordinate_inspector_runtime(
            {"inspector_path": str(other), "inspector_sha256": disk["inspector_sha256"]}
        )
    with pytest.raises(identity.LoaderIdentityError, match="different inspector SHA256"):
        identity.validate_coordinate_inspector_runtime(
            {"inspector_path": disk["inspector_path"], "inspector_sha256": "f" * 64}
        )
    with pytest.raises(identity.LoaderIdentityError, match="missing inspector_path"):
        identity.validate_coordinate_inspector_runtime(
            {"inspector_path": disk["inspector_path"]}
        )
    with pytest.raises(identity.LoaderIdentityError, match="did not report"):
        identity.validate_coordinate_inspector_runtime(None)


# ---------------------------------------------------------------------------
# Complex-freeze validation (REV7 P0-2)
# ---------------------------------------------------------------------------


def _write_freeze(tmp_path, *, extra_target: str | None = None, omit: str | None = None):
    pdb_dir = tmp_path / "pdb"
    pdb_dir.mkdir(exist_ok=True)
    artifacts = {}
    shas = {}
    for target in ("1gpk", "2xb8", "3b27", "3uo4", "4ivc"):
        if target == omit:
            continue
        pdb = pdb_dir / f"{target}_complex.pdb"
        text = f"HEADER    {target}\nATOM      1  N   ALA A   1       0.000   0.000   0.000\n"
        pdb.write_text(text, encoding="utf-8")
        digest = hashlib.sha256(pdb.read_bytes()).hexdigest()
        artifacts[str(pdb)] = {"sha256": digest}
        shas[target] = digest
    if extra_target:
        pdb = pdb_dir / f"{extra_target}_complex.pdb"
        pdb.write_text("HEADER    extra\n", encoding="utf-8")
        artifacts[str(pdb)] = {"sha256": hashlib.sha256(pdb.read_bytes()).hexdigest()}
    freeze = tmp_path / "complex-freeze.json"
    freeze.write_text(
        json.dumps(
            {
                "contract": runner.COMPLEX_FREEZE_CONTRACT,
                "artifacts": artifacts,
            }
        ),
        encoding="utf-8",
    )
    freeze_sha = hashlib.sha256(freeze.read_bytes()).hexdigest()
    return freeze, freeze_sha, shas, artifacts


def test_validate_complex_freeze_accepts_only_the_exact_approved_set(tmp_path):
    freeze, freeze_sha, shas, _ = _write_freeze(tmp_path)
    by_target = runner.validate_complex_freeze(
        freeze,
        approved_freeze_sha=freeze_sha,
        approved_complex_sha256=shas,
    )
    assert sorted(by_target) == ["1gpk", "2xb8", "3b27", "3uo4", "4ivc"]
    assert all(path.is_file() for path in by_target.values())

    # The freeze file's own SHA is pinned.
    with pytest.raises(runner.PreflightError, match="freeze SHA256"):
        runner.validate_complex_freeze(
            freeze,
            approved_freeze_sha="0" * 64,
            approved_complex_sha256=shas,
        )

    # An extra target in the freeze file is rejected even if its PDB exists.
    extra = tmp_path / "extra"
    extra.mkdir()
    freeze_extra, sha_extra, shas_extra, _ = _write_freeze(extra, extra_target="9xyz")
    with pytest.raises(runner.PreflightError, match="target set mismatch"):
        runner.validate_complex_freeze(
            freeze_extra,
            approved_freeze_sha=sha_extra,
            approved_complex_sha256=shas,
        )

    # A missing target is rejected.
    missing = tmp_path / "missing"
    missing.mkdir()
    freeze_missing, sha_missing, shas_missing, _ = _write_freeze(
        missing, omit="4ivc"
    )
    with pytest.raises(runner.PreflightError, match="target set mismatch"):
        runner.validate_complex_freeze(
            freeze_missing,
            approved_freeze_sha=sha_missing,
            approved_complex_sha256=shas,
        )


def test_validate_complex_freeze_detects_entry_and_file_tampering(tmp_path):
    freeze, freeze_sha, shas, artifacts = _write_freeze(tmp_path)
    # Entry SHA disagrees with the approved target SHA.
    wrong = dict(shas)
    wrong["1gpk"] = "1" * 64
    with pytest.raises(runner.PreflightError, match="approved complex sha256"):
        runner.validate_complex_freeze(
            freeze,
            approved_freeze_sha=freeze_sha,
            approved_complex_sha256=wrong,
        )

    # The PDB bytes differ from the approved (and declared) SHA.
    first = next(iter(artifacts))
    Path(first).write_text("TAMPERED PDB\n", encoding="utf-8")
    with pytest.raises(runner.PreflightError, match="complex PDB SHA256 mismatch"):
        runner.validate_complex_freeze(
            freeze,
            approved_freeze_sha=freeze_sha,
            approved_complex_sha256=shas,
        )

    # Two artifacts for the same target are rejected.
    dup_dir = tmp_path / "dup"
    dup_dir.mkdir()
    pdb_dir = dup_dir / "pdb"
    pdb_dir.mkdir()
    artifacts2 = {}
    for target in ("1gpk", "2xb8", "3b27", "3uo4", "4ivc"):
        for prefix in (("a", "b") if target == "1gpk" else ("a",)):
            pdb = pdb_dir / f"{prefix}_{target}_complex.pdb"
            # _freeze_target takes the part of the basename before the first "_",
            # so name files "<target>_complex.pdb" and put the duplicate in another
            # directory to map both to the same target.
            pdb = pdb_dir / f"{target}_complex.pdb"
            if prefix == "b":
                pdb = dup_dir / f"{target}_complex.pdb"
            pdb.write_text(f"HEADER    {prefix}\n", encoding="utf-8")
            artifacts2[str(pdb)] = {
                "sha256": hashlib.sha256(pdb.read_bytes()).hexdigest()
            }
    freeze2 = dup_dir / "complex-freeze.json"
    freeze2.write_text(
        json.dumps(
            {"contract": runner.COMPLEX_FREEZE_CONTRACT, "artifacts": artifacts2}
        ),
        encoding="utf-8",
    )
    shas2 = {
        target: hashlib.sha256(
            (pdb_dir / f"{target}_complex.pdb").read_bytes()
        ).hexdigest()
        for target in ("1gpk", "2xb8", "3b27", "3uo4", "4ivc")
    }
    with pytest.raises(runner.PreflightError, match="two PDBs"):
        runner.validate_complex_freeze(
            freeze2,
            approved_freeze_sha=hashlib.sha256(freeze2.read_bytes()).hexdigest(),
            approved_complex_sha256=shas2,
        )


# ---------------------------------------------------------------------------
# validate_inputs: the exact five-target manifest and no claim before check
# ---------------------------------------------------------------------------


def _manifest_rows(rows: int | None = None, *, replace_target: str | None = None):
    entries = []
    for target, (numbered, _alias) in EXPECTED_TARGETS.items():
        for index in range(numbered):
            entries.append(
                SimpleNamespace(
                    target=replace_target or target,
                    file_name=f"{target}_{index:04d}.pkl",
                    role="numbered_candidate",
                )
            )
    # The frozen manifest carries 370 rows (360 numbered + 10 alias rows).
    while len(entries) < 370:
        entries.append(
            SimpleNamespace(
                target=replace_target or "1gpk",
                file_name=f"1gpk_alias_{len(entries):04d}.pkl",
                role="ligand_alias",
            )
        )
    if rows is not None:
        entries = entries[:rows]
    return entries


def _patch_validation_dependencies(monkeypatch, rows):
    monkeypatch.setattr(runner, "load_frozen_manifest", lambda path: list(rows))
    monkeypatch.setattr(
        runner,
        "validate_complex_freeze",
        lambda path: {target: Path(f"/synthetic/{target}.pdb") for target in rows_targets(rows)},
    )
    monkeypatch.setattr(
        runner,
        "verify_default_identity",
        lambda: SimpleNamespace(
            as_dict=lambda: {"inspector_path": "pinned", "inspector_sha256": "a" * 64}
        ),
    )
    monkeypatch.setattr(
        runner,
        "verify_coordinate_inspector_pin",
        lambda path: {
            "inspector_path": str(path),
            "inspector_sha256": "b" * 64,
        },
    )
    monkeypatch.setattr(
        runner,
        "assert_runtime_matches",
        lambda user_site: {
            "rdkit_init_sha256": "c" * 64,
            "rdkit_rdchem_so_sha256": "d" * 64,
        },
    )
    monkeypatch.setattr(runner, "os_isolation_available", lambda: True)


def rows_targets(rows):
    return {row.target for row in rows}


def test_validate_inputs_manifest_sha_row_count_and_exact_target_set(
    tmp_path, monkeypatch
):
    manifest = tmp_path / "manifest.tsv"
    manifest.write_text("synthetic manifest\n", encoding="utf-8")
    manifest_sha = hashlib.sha256(manifest.read_bytes()).hexdigest()
    freeze = tmp_path / "complex-freeze.json"
    freeze.write_text("{}", encoding="utf-8")
    rows = _manifest_rows()
    _patch_validation_dependencies(monkeypatch, rows)

    result = runner.validate_inputs(
        manifest,
        freeze,
        "/synthetic/site",
        expected_manifest_sha=manifest_sha,
    )
    assert len(result["rows"]) == 370
    assert result["block"]["approved_targets"] == sorted(EXPECTED_TARGETS)
    assert result["block"]["frame_evidence_contract"] == correspondence.FRAME_EVIDENCE_CONTRACT
    assert result["block"]["complex_freeze_sha256"] == hashlib.sha256(
        freeze.read_bytes()
    ).hexdigest()

    # Manifest SHA pin.
    with pytest.raises(runner.PreflightError, match="manifest SHA256"):
        runner.validate_inputs(
            manifest, freeze, "/synthetic/site", expected_manifest_sha="0" * 64
        )

    # Row count pin (369 rows of the approved targets).
    monkeypatch.setattr(runner, "load_frozen_manifest", lambda path: list(rows[:369]))
    with pytest.raises(runner.PreflightError, match="must have 370 rows"):
        runner.validate_inputs(
            manifest,
            freeze,
            "/synthetic/site",
            expected_manifest_sha=manifest_sha,
        )

    # Extra / unknown target in the 370-row manifest.
    replaced = [
        SimpleNamespace(target="9xyz" if row.target == "4ivc" else row.target)
        for row in rows
    ]
    monkeypatch.setattr(runner, "load_frozen_manifest", lambda path: list(replaced))
    with pytest.raises(runner.PreflightError, match="target set mismatch"):
        runner.validate_inputs(
            manifest,
            freeze,
            "/synthetic/site",
            expected_manifest_sha=manifest_sha,
        )


def test_validate_inputs_uses_the_shared_complex_freeze_validator(tmp_path, monkeypatch):
    manifest = tmp_path / "manifest.tsv"
    manifest.write_text("x\n", encoding="utf-8")
    rows = _manifest_rows()
    _patch_validation_dependencies(monkeypatch, rows)

    def refuse(freeze_path):
        raise runner.PreflightError("synthetic freeze failure")

    monkeypatch.setattr(runner, "validate_complex_freeze", refuse)
    with pytest.raises(runner.PreflightError, match="synthetic freeze failure"):
        runner.preflight(
            manifest,
            tmp_path / "complex-freeze.json",
            "/synthetic/site",
            expected_manifest_sha=hashlib.sha256(manifest.read_bytes()).hexdigest(),
        )


# ---------------------------------------------------------------------------
# Strict selection: target -> approved complex SHA + approved freeze SHA
# ---------------------------------------------------------------------------


def _synthetic_frame() -> dict[str, str]:
    return correspondence.make_frame_evidence(
        kind=correspondence.FRAME_KIND_SYNTHETIC_FIXTURE,
        source=correspondence.FRAME_SOURCE_SYNTHETIC_FIXTURE,
        fixture_id="qa-fixture",
    )


def _frozen_frame(target: str) -> dict[str, str]:
    return correspondence.make_frame_evidence(
        kind=correspondence.FRAME_KIND_FROZEN_COMPLEX,
        source=correspondence.FRAME_SOURCE_FROZEN_COMPLEX,
        complex_sha256=rules.APPROVED_COMPLEX_SHA256[target],
        freeze_sha256=rules.APPROVED_FREEZE_SHA256,
    )


def _valid_row(target: str = "1gpk", frame: dict[str, str] | None = None) -> dict[str, str]:
    row = {
        "file": "1gpk_a.pdb",
        "target": target,
        "role": "numbered_candidate",
        "status": "PASS",
        "metric_contract": rules.CORRESPONDENCE_CONTRACT,
        "correspondence_status": correspondence.UNIQUE_MAPPING,
        "visited": "1",
        "total": "1",
        "exhaustive": "true",
        "best": "0.0",
        "second": "",
        "gap": "",
        "docking_rmsd_to_reference": "0.2",
        "mapping_sha256": "0" * 64,
        "ligand_status": "MATCHED_UNIQUE",
        "pocket_status": rules.POCKET_SUBSET_VERIFIED,
    }
    row.update(_frozen_frame(target) if frame is None else frame)
    return row


def test_pinned_selection_accepts_only_the_matching_approved_frame():
    assert rules.decide_with_pins(_valid_row("1gpk")).eligibility == rules.PRIMARY

    foreign = _valid_row("1gpk", _frozen_frame("2xb8"))
    decision = rules.decide_with_pins(foreign)
    assert decision.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING in decision.flags

    synthetic = _valid_row("1gpk", _synthetic_frame())
    decision = rules.decide_with_pins(synthetic)
    assert decision.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert decision.primary is False

    # An unapproved target has no complex SHA pin even if its frame digest is valid.
    unknown_sha = "9" * 64
    unknown_frame = correspondence.make_frame_evidence(
        kind=correspondence.FRAME_KIND_FROZEN_COMPLEX,
        source=correspondence.FRAME_SOURCE_FROZEN_COMPLEX,
        complex_sha256=unknown_sha,
        freeze_sha256=rules.APPROVED_FREEZE_SHA256,
    )
    decision = rules.decide_with_pins(_valid_row("9xyz", unknown_frame))
    assert decision.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert "no approved complex sha256 pin" in decision.reason


def test_pinned_selection_rejects_tampered_digest_and_freeze_sha():
    row = _valid_row("1gpk")
    row["frame_evidence_sha256"] = "0" * 64
    decision = rules.decide_with_pins(row)
    assert decision.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert "CONTRADICTORY" in decision.reason or "digest" in decision.reason

    row = _valid_row("1gpk")
    row["frame_freeze_sha256"] = "0" * 64
    # Recompute the digest so only the freeze pin mismatch remains.
    row.update(
        correspondence.make_frame_evidence(
            kind=correspondence.FRAME_KIND_FROZEN_COMPLEX,
            source=correspondence.FRAME_SOURCE_FROZEN_COMPLEX,
            complex_sha256=rules.APPROVED_COMPLEX_SHA256["1gpk"],
            freeze_sha256="0" * 64,
        )
    )
    decision = rules.decide_with_pins(row)
    assert decision.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING in decision.flags

    row = _valid_row("1gpk")
    row["frame_complex_sha256"] = rules.APPROVED_COMPLEX_SHA256["2xb8"]
    # Tampering a field without recomputing the digest is contradictory.
    decision = rules.decide_with_pins(row)
    assert decision.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE


def test_pinned_pins_must_be_well_formed_and_evaluate_rows_is_strict_when_asked():
    row = _valid_row("1gpk")
    synthetic = _valid_row("1gpk", _synthetic_frame())
    outcomes, _summary = rules.evaluate_rows(
        [row, synthetic], approved_pins=rules.APPROVED_FRAME_PINS
    )
    # Both rows share the same synthetic file name; evaluate_rows sorts by file
    # stably, so check the exact ordered eligibility outcomes.
    assert [outcome.eligibility for outcome in outcomes] == [
        rules.PRIMARY,
        rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE,
    ]

    # Unpinned/synthetic-check mode is the only mode that accepts a fixture frame.
    unpinned = rules.evaluate_rows([synthetic])[0][0]
    assert unpinned.eligibility == rules.PRIMARY

    # A malformed pin table is fail-closed rather than an exception or a pass.
    for bad in ({}, {"complex_sha256_by_target": {}, "freeze_sha256": "x"}):
        decision = rules.decide(row, approved_pins=bad)
        assert decision.eligibility != rules.PRIMARY
    bad_pins = {
        "complex_sha256_by_target": {"1gpk": rules.APPROVED_COMPLEX_SHA256["1gpk"]},
        "freeze_sha256": "0" * 64,
    }
    decision = rules.decide(row, approved_pins=bad_pins)
    assert decision.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE


# ---------------------------------------------------------------------------
# Runner evaluate_row: synthetic/fixture frame cannot reach a real target row
# ---------------------------------------------------------------------------


def _atom(record: str, serial: int, element: str, xyz) -> str:
    x, y, z = xyz
    return (
        f"{record:<6s}{serial:>5d} {element:>4s} LIG A   1    "
        f"{x:>8.3f}{y:>8.3f}{z:>8.3f}{1.00:>6.2f}{0.00:>6.2f}"
        f"          {element:>2s}"
    )


def _pdb() -> str:
    lines = [
        _atom("HETATM", index, element, xyz)
        for index, (element, xyz) in enumerate(
            zip(LIGAND_ELEMENTS, LIGAND_COORDS), start=1
        )
    ]
    lines += ["CONECT    1    2", "CONECT    2    1    3", "CONECT    3    2"]
    lines += [
        _atom("ATOM", 100 + index, element, xyz)
        for index, (element, xyz) in enumerate(
            zip(PROTEIN_ELEMENTS, LIGAND_COORDS), start=1
        )
    ]
    return "\n".join(lines) + "\n"


def _complex_data(frame: dict[str, str]) -> dict:
    from betelgeuze_engine_v2.docking.ligand_reference_connectivity import (
        parse_conect_bonds,
    )
    from betelgeuze_engine_v2.docking.ligand_residue_correspondence import (
        parse_protein_atoms,
        parse_residue_coords,
        parse_residues,
    )

    pdb = _pdb()
    return {
        "residues": parse_residues(pdb),
        "residue_coords": parse_residue_coords(pdb),
        "residue_bonds": parse_conect_bonds(pdb),
        "protein": parse_protein_atoms(pdb),
        "frame_evidence": frame,
    }


def _meta() -> dict:
    return {
        "shape": "mol_pair",
        "elements": [
            {
                "elements": list(LIGAND_ELEMENTS),
                "coords": [list(xyz) for xyz in LIGAND_COORDS],
                "bonds": [[0, 1], [1, 2]],
            },
            {
                "elements": list(PROTEIN_ELEMENTS),
                "coords": [list(xyz) for xyz in LIGAND_COORDS],
                "bonds": [],
            },
        ],
    }


def test_evaluate_row_rejects_synthetic_and_foreign_frame_for_real_targets():
    meta = _meta()
    # Target-less isolated mode (synthetic reachable only here).
    unpinned = runner.evaluate_row(meta, _complex_data(_synthetic_frame()))
    assert unpinned["status"] == "PASS"
    assert unpinned["reference_frame_status"] == rules.SHARED_REFERENCE_FRAME
    assert unpinned["eligibility"] == rules.PRIMARY

    synthetic = runner.evaluate_row(
        meta,
        _complex_data(_synthetic_frame()),
        target="1gpk",
        role="numbered_candidate",
        file_name="1gpk_a.pdb",
    )
    assert synthetic["status"] == "PASS"
    assert synthetic["reference_frame_status"] != rules.SHARED_REFERENCE_FRAME
    assert synthetic["eligibility"] == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE

    foreign = runner.evaluate_row(
        meta,
        _complex_data(_frozen_frame("2xb8")),
        target="1gpk",
        role="numbered_candidate",
        file_name="1gpk_a.pdb",
    )
    assert foreign["reference_frame_status"] == correspondence.FRAME_EVIDENCE_MISMATCH
    assert foreign["eligibility"] == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE

    own = runner.evaluate_row(
        meta,
        _complex_data(_frozen_frame("1gpk")),
        target="1gpk",
        role="numbered_candidate",
        file_name="1gpk_a.pdb",
    )
    assert own["reference_frame_status"] == rules.SHARED_REFERENCE_FRAME
    assert own["eligibility"] == rules.PRIMARY
    assert own["metric_contract"] == rules.CORRESPONDENCE_CONTRACT
