"""R7-1B REV7: loader pin, freeze pin, shared validation and pinned eligibility.

Static and synthetic only: no CASF input is loaded, no molecule is
deserialised, no scorer is called. All rows and freeze fixtures are built in
memory (or as tiny synthetic files under pytest's tmp_path).
"""

from __future__ import annotations

import contextlib
import csv
import hashlib
import json
import re
import types

import pytest

from betelgeuze_engine_v2.docking import (
    isolated_pickle_loader,
    loader_identity,
    r7_correspondence_contract as contract,
)
from betelgeuze_engine_v2.docking import r7_selection_rules as rules
from tools.r7 import run_coordinate_correspondence as runner
from tools.r7 import verify_rev7_contract as verify_rev7


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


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


class _Identity:
    def as_dict(self):
        return {
            "inspector_path": "synthetic-rdkit-inspector.py",
            "inspector_sha256": "a" * 64,
            "rdkit_init_sha256": "b" * 64,
            "rdkit_rdchem_so_sha256": "c" * 64,
        }


_APPROVED_RUNTIME = {
    "rdkit_init_path": "synthetic/rdkit/__init__.py",
    "rdkit_init_sha256": "b" * 64,
    "rdkit_rdchem_so_path": "synthetic/rdkit/Chem/rdchem.so",
    "rdkit_rdchem_so_sha256": "c" * 64,
}


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fake_loader_env(monkeypatch, tmp_path, mutate=None):
    """Patch runner.load_coordinate_metadata collaborators; return calls and meta."""
    inspector = loader_identity.coordinate_inspector_identity()
    runtime_dir = tmp_path / "site"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    calls = []

    def _load(path, **kwargs):
        calls.append(kwargs)
        meta = {
            "shape": "mol_pair",
            "runtime": {
                "rdkit_file": str(runtime_dir.resolve() / "rdkit" / "__init__.py"),
                "rdkit_sha256": "b" * 64,
                "rdkit_rdchem_sha256": "c" * 64,
                "rdkit_rdchem_file": str(
                    runtime_dir.resolve() / "rdkit" / "Chem" / "rdchem.so"
                ),
            },
            **inspector,
        }
        if mutate is not None:
            mutate(meta)
        return meta

    monkeypatch.setattr(runner, "verify_default_identity", lambda: _Identity())
    monkeypatch.setattr(
        runner, "assert_runtime_matches", lambda user_site: dict(_APPROVED_RUNTIME)
    )
    monkeypatch.setattr(runner, "load_pickle_metadata", _load)
    return calls, runtime_dir


# ---------------------------------------------------------------------------
# Contract IDs and pins
# ---------------------------------------------------------------------------


def test_rev7_contract_ids_are_bumped_once():
    assert contract.CONTRACT_ID == "r7-1b7-correspondence/1.0.0"
    assert rules.CONTRACT_ID == "r7-1b7-selection-rules/1.0.0"
    assert runner.RUN_CONTRACT == "r7-1b7-run/3.1.0"
    assert contract.FRAME_EVIDENCE_CONTRACT == "r7-1b6-frame-evidence/1.0.0"
    assert rules.CORRESPONDENCE_CONTRACT == contract.CONTRACT_ID
    assert runner.COMPLEX_CONTRACT == contract.CONTRACT_ID
    assert "r7-1b6-correspondence/1.0.0" in rules.LEGACY_CORRESPONDENCE_CONTRACTS
    assert "r7-1b6-selection-rules/1.0.0" in rules.LEGACY_CORRESPONDENCE_CONTRACTS


def test_approved_real_population_pins_are_exact():
    assert rules.APPROVED_FREEZE_SHA256 == (
        "a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30"
    )
    assert rules.APPROVED_TARGETS == {"1gpk", "2xb8", "3b27", "3uo4", "4ivc"}
    assert rules.APPROVED_COMPLEX_SHA256 == {
        "1gpk": "e4efd937f39279557144d91ea773da1b695c02611d6bc955e6ab6160ee575d08",
        "2xb8": "72cf49407f23d6649d7f67c505cc0a5f6ea774a059b9265a8faba331bbb8d652",
        "3b27": "27c68d5b56c8dc62c91dd057b8c4bff3cb405aac35a9165caada7b1ff1324361",
        "3uo4": "c3d819db7b24e3be4306cec4ce15b2765c9eaad350fdd6b7f14ccb29f693d372",
        "4ivc": "c1a395e4f3d53078b1ac56dd93fd09dd83db35f9a18637e05717a918e60a8d6f",
    }
    assert rules.APPROVED_FRAME_PINS["complex_sha256_by_target"] == (
        rules.APPROVED_COMPLEX_SHA256
    )
    assert rules.APPROVED_FRAME_PINS["freeze_sha256"] == rules.APPROVED_FREEZE_SHA256
    assert rules.APPROVED_FRAME_PINS["frame_evidence_contract"] == (
        contract.FRAME_EVIDENCE_CONTRACT
    )
    assert rules.APPROVED_FRAME_PINS["required_kind"] == contract.FRAME_KIND_FROZEN_COMPLEX
    assert runner.APPROVED_FREEZE_SHA256 == rules.APPROVED_FREEZE_SHA256
    assert runner.APPROVED_TARGETS == rules.APPROVED_TARGETS


def test_row_columns_carry_frame_evidence_and_eligibility():
    assert "eligibility" in runner.ROW_COLUMNS
    assert all(column in runner.ROW_COLUMNS for column in contract.FRAME_EVIDENCE_COLUMNS)
    # REV8 appends the five enumeration-accounting columns: 35 + 5 == 40.
    assert all(column in runner.ROW_COLUMNS for column in contract.COUNTER_COLUMNS)
    assert len(runner.ROW_COLUMNS) == 40


# ---------------------------------------------------------------------------
# P0-1: coordinate inspector pin + runtime report validation
# ---------------------------------------------------------------------------


def test_coordinate_inspector_pin_matches_disk():
    pin = loader_identity.verify_coordinate_inspector_pin()
    assert pin == loader_identity.COORDINATE_INSPECTOR_PINNED
    assert pin["inspector_sha256"] == (
        "d3df496836a54474223335d3517bc5e174361db0307b9c37f5e6088b756651e8"
    )
    assert pin["inspector_path"].endswith("tools/r7/coordinate_inspector.py")


@pytest.mark.parametrize(
    ("reported", "needle"),
    [
        (None, "did not report the coordinate inspector"),
        ({}, "missing inspector_path/inspector_sha256"),
        (
            {"inspector_path": loader_identity.COORDINATE_INSPECTOR_PATH, "inspector_sha256": "0" * 64},
            "different inspector SHA256",
        ),
        (
            {
                "inspector_path": str(loader_identity.COORDINATE_INSPECTOR_PATH.parent / "verify_rev6_contract.py"),
                "inspector_sha256": loader_identity.COORDINATE_INSPECTOR_PINNED["inspector_sha256"],
            },
            "different inspector path",
        ),
        (
            {"inspector_path": loader_identity.COORDINATE_INSPECTOR_PATH},
            "missing inspector_path/inspector_sha256",
        ),
    ],
)
def test_runtime_inspector_report_fails_closed(reported, needle):
    with pytest.raises(loader_identity.LoaderIdentityError, match=needle):
        loader_identity.validate_coordinate_inspector_runtime(reported)


def test_runtime_inspector_report_matching_pin_is_accepted():
    identity = loader_identity.coordinate_inspector_identity()
    assert loader_identity.validate_coordinate_inspector_runtime(identity) == identity


def test_pin_verification_rejects_another_existing_file():
    other = loader_identity.COORDINATE_INSPECTOR_PATH.parent / "verify_rev6_contract.py"
    with pytest.raises(loader_identity.LoaderIdentityError):
        loader_identity.verify_coordinate_inspector_pin(other)


def test_child_reports_executed_inspector_path_and_sha():
    child = isolated_pickle_loader._CHILD
    assert 'meta["inspector_path"]' in child
    assert 'meta["inspector_sha256"]' in child
    assert "hashlib.sha256" in child


def test_load_coordinate_metadata_verifies_pin_and_runtime(monkeypatch, tmp_path):
    calls, runtime_dir = _fake_loader_env(monkeypatch, tmp_path)
    meta = runner.load_coordinate_metadata(
        tmp_path / "synthetic.pkl",
        expected_sha256="a" * 64,
        user_site=str(runtime_dir),
        timeout_seconds=5,
    )
    assert len(calls) == 1
    kwargs = calls[0]
    assert kwargs["inspect_file"] == runner.INSPECTOR_PATH
    assert kwargs["isolation"] == "bwrap"
    assert kwargs["report_runtime"] is True
    assert kwargs["allowed"] == runner.REAL_INPUT_ALLOWLIST
    assert kwargs["expected_sha256"] == "a" * 64
    assert kwargs["extra_paths"] == (str(runtime_dir),)
    assert meta["identity"]["coordinate_inspector_sha256"] == (
        loader_identity.COORDINATE_INSPECTOR_PINNED["inspector_sha256"]
    )
    assert meta["identity"]["coordinate_inspector_path"] == str(
        loader_identity.COORDINATE_INSPECTOR_PATH
    )


@pytest.mark.parametrize(
    ("mutate", "needle"),
    [
        (lambda meta: meta.pop("inspector_path"), "missing inspector_path/inspector_sha256"),
        (lambda meta: meta.pop("inspector_sha256"), "missing inspector_path/inspector_sha256"),
        (lambda meta: meta.update(inspector_sha256="0" * 64), "different inspector SHA256"),
        (
            lambda meta: meta.update(
                inspector_path=str(
                    loader_identity.COORDINATE_INSPECTOR_PATH.parent / "verify_rev6_contract.py"
                )
            ),
            "different inspector path",
        ),
    ],
)
def test_load_coordinate_metadata_rejects_bad_child_inspector_report(
    monkeypatch, tmp_path, mutate, needle
):
    _fake_loader_env(monkeypatch, tmp_path, mutate=mutate)
    with pytest.raises(loader_identity.LoaderIdentityError, match=needle):
        runner.load_coordinate_metadata(
            tmp_path / "synthetic.pkl",
            expected_sha256="a" * 64,
            user_site=str(tmp_path / "site"),
            timeout_seconds=5,
        )


def test_load_coordinate_metadata_rejects_pin_change_before_child(monkeypatch, tmp_path):
    calls, runtime_dir = _fake_loader_env(monkeypatch, tmp_path)

    def _raise(path=None):
        raise loader_identity.LoaderIdentityError("pin changed before child")

    monkeypatch.setattr(runner, "verify_coordinate_inspector_pin", _raise)
    with pytest.raises(loader_identity.LoaderIdentityError, match="pin changed before child"):
        runner.load_coordinate_metadata(
            tmp_path / "synthetic.pkl",
            expected_sha256="a" * 64,
            user_site=str(runtime_dir),
            timeout_seconds=5,
        )
    assert calls == []


def test_load_coordinate_metadata_rechecks_disk_pin_after_child(monkeypatch, tmp_path):
    calls, runtime_dir = _fake_loader_env(monkeypatch, tmp_path)

    def _raise(path=None):
        raise loader_identity.LoaderIdentityError("pin changed after child")

    monkeypatch.setattr(loader_identity, "verify_coordinate_inspector_pin", _raise)
    with pytest.raises(loader_identity.LoaderIdentityError, match="pin changed after child"):
        runner.load_coordinate_metadata(
            tmp_path / "synthetic.pkl",
            expected_sha256="a" * 64,
            user_site=str(runtime_dir),
            timeout_seconds=5,
        )
    assert len(calls) == 1


def test_load_coordinate_metadata_still_rejects_rdkit_runtime_swap(monkeypatch, tmp_path):
    _fake_loader_env(
        monkeypatch,
        tmp_path,
        mutate=lambda meta: meta["runtime"].update(rdkit_sha256="0" * 64),
    )
    with pytest.raises(loader_identity.LoaderIdentityError, match="rdkit __init__.py"):
        runner.load_coordinate_metadata(
            tmp_path / "synthetic.pkl",
            expected_sha256="a" * 64,
            user_site=str(tmp_path / "site"),
            timeout_seconds=5,
        )


# ---------------------------------------------------------------------------
# P0-2: freeze pin, exact target set, shared validation before claim
# ---------------------------------------------------------------------------


def test_complex_freeze_validates_with_injected_synthetic_pins(tmp_path):
    freeze, sha, approved = verify_rev7._make_synthetic_freeze(tmp_path, "ok")
    by_target = runner.validate_complex_freeze(
        freeze, approved_freeze_sha=sha, approved_complex_sha256=approved
    )
    assert set(by_target) == set(verify_rev7.SYNTHETIC_TARGETS)
    assert all(path.is_file() for path in by_target.values())


def test_complex_freeze_enforces_default_approved_pin(tmp_path):
    freeze, _sha, _approved = verify_rev7._make_synthetic_freeze(tmp_path, "default-pin")
    with pytest.raises(runner.PreflightError, match="approved freeze pin"):
        runner.validate_complex_freeze(freeze)


def test_complex_freeze_rejects_wrong_freeze_sha(tmp_path):
    freeze, _sha, approved = verify_rev7._make_synthetic_freeze(tmp_path, "wrong-sha")
    with pytest.raises(runner.PreflightError, match="approved freeze pin"):
        runner.validate_complex_freeze(
            freeze, approved_freeze_sha="0" * 64, approved_complex_sha256=approved
        )


@pytest.mark.parametrize(
    ("name", "kwargs", "needle"),
    [
        ("contract", {"contract_id": "r7-1a3b-correspondence/9.9.9"}, "unexpected complex freeze contract"),
        ("missing", {"targets": verify_rev7.SYNTHETIC_TARGETS[:-1]}, "missing=['4ivc']"),
        ("extra", {"extra_artifacts": 1}, "extra=['9zz0']"),
        ("duplicate", {"duplicate_target": True}, "two PDBs for target 1gpk"),
        ("entry", {"mutate_entry": True}, "does not match the approved complex sha256"),
        ("pdb", {"flip_pdb": "2xb8"}, "complex PDB SHA256 mismatch for target 2xb8"),
        ("missing-pdb", {"remove_pdb": "3uo4"}, "complex PDB is missing"),
        ("json", {"bad_json": True}, "not valid JSON"),
    ],
)
def test_complex_freeze_rejects_malformed_fixtures(tmp_path, name, kwargs, needle):
    freeze, sha, approved = verify_rev7._make_synthetic_freeze(tmp_path, name, **kwargs)
    with pytest.raises(runner.PreflightError, match=re.escape(needle)):
        runner.validate_complex_freeze(
            freeze, approved_freeze_sha=sha, approved_complex_sha256=approved
        )


def test_complex_freeze_rejects_missing_file(tmp_path):
    with pytest.raises(runner.PreflightError, match="missing"):
        runner.validate_complex_freeze(
            tmp_path / "nope.json",
            approved_freeze_sha="a" * 64,
            approved_complex_sha256={t: "b" * 64 for t in verify_rev7.SYNTHETIC_TARGETS},
        )


def _prepare_inputs(monkeypatch, tmp_path, *, extra_freeze_target=False, manifest_rows=None):
    name = "inputs-extra" if extra_freeze_target else "inputs"
    freeze, sha, approved = verify_rev7._make_synthetic_freeze(
        tmp_path, name, extra_artifacts=1 if extra_freeze_target else 0
    )
    manifest = tmp_path / f"{name}.tsv"
    manifest.write_text("synthetic manifest\n", encoding="utf-8")
    manifest_sha = _sha(manifest)
    if manifest_rows is None:
        manifest_rows = [
            types.SimpleNamespace(
                target=target,
                file_name=f"{target}_pose.pkl",
                role="numbered_candidate",
                sha256="a" * 64,
            )
            for target in approved
        ]
    monkeypatch.setattr(runner, "load_frozen_manifest", lambda path: list(manifest_rows))
    monkeypatch.setattr(runner, "EXPECTED_ROWS", len(manifest_rows))
    monkeypatch.setattr(runner, "APPROVED_COMPLEX_SHA256", approved)
    monkeypatch.setattr(runner, "APPROVED_FREEZE_SHA256", sha)
    monkeypatch.setattr(runner, "APPROVED_TARGETS", frozenset(approved))
    monkeypatch.setattr(runner, "verify_default_identity", lambda: _Identity())
    monkeypatch.setattr(
        runner, "assert_runtime_matches", lambda user_site: dict(_APPROVED_RUNTIME)
    )
    monkeypatch.setattr(runner, "os_isolation_available", lambda: True)
    monkeypatch.setattr(
        runner,
        "verify_coordinate_inspector_pin",
        lambda path=None: loader_identity.coordinate_inspector_identity(),
    )
    return freeze, sha, approved, manifest, manifest_sha, manifest_rows


def test_validate_inputs_checks_all_pinned_inputs(monkeypatch, tmp_path):
    freeze, sha, approved, manifest, manifest_sha, rows = _prepare_inputs(
        monkeypatch, tmp_path
    )
    validated = runner.validate_inputs(
        manifest, freeze, str(tmp_path), expected_manifest_sha=manifest_sha
    )
    assert [row.target for row in validated["rows"]] == [row.target for row in rows]
    block = validated["block"]
    assert block["complexes"] == 5
    assert block["complex_freeze_sha256"] == sha
    assert block["approved_freeze_sha256"] == sha
    assert block["approved_targets"] == sorted(approved)
    assert block["frame_evidence_contract"] == contract.FRAME_EVIDENCE_CONTRACT
    assert block["identity"]["coordinate_inspector_sha256"] == (
        loader_identity.COORDINATE_INSPECTOR_PINNED["inspector_sha256"]
    )
    assert set(validated["complex_by_target"]) == set(approved)


def test_validate_inputs_rejects_manifest_sha_mismatch(monkeypatch, tmp_path):
    freeze, _sha, _approved, manifest, _manifest_sha, _rows = _prepare_inputs(
        monkeypatch, tmp_path
    )
    with pytest.raises(runner.PreflightError, match="frozen manifest SHA256"):
        runner.validate_inputs(
            manifest, freeze, str(tmp_path), expected_manifest_sha="0" * 64
        )


def test_validate_inputs_rejects_manifest_target_set_mismatch(monkeypatch, tmp_path):
    bad_rows = [
        types.SimpleNamespace(
            target=target,
            file_name=f"{target}_pose.pkl",
            role="numbered_candidate",
            sha256="a" * 64,
        )
        for target in ("1gpk", "2xb8", "3b27", "3uo4", "9zzz")
    ]
    freeze, _sha, _approved, manifest, manifest_sha, _rows = _prepare_inputs(
        monkeypatch, tmp_path, manifest_rows=bad_rows
    )
    with pytest.raises(runner.PreflightError, match="frozen manifest target set mismatch"):
        runner.validate_inputs(
            manifest, freeze, str(tmp_path), expected_manifest_sha=manifest_sha
        )


def test_validate_inputs_rejects_freeze_target_set_mismatch(monkeypatch, tmp_path):
    freeze, _sha, _approved, manifest, manifest_sha, _rows = _prepare_inputs(
        monkeypatch, tmp_path, extra_freeze_target=True
    )
    with pytest.raises(runner.PreflightError, match="complex freeze target set mismatch"):
        runner.validate_inputs(
            manifest, freeze, str(tmp_path), expected_manifest_sha=manifest_sha
        )


def test_run_batch_aborts_before_claim_on_invalid_freeze(monkeypatch, tmp_path):
    freeze, _sha, _approved, manifest, manifest_sha, _rows = _prepare_inputs(
        monkeypatch, tmp_path, extra_freeze_target=True
    )
    calls = []

    def _loader(*args, **kwargs):
        calls.append(args)
        raise AssertionError("loader must not run after failed validation")

    out = tmp_path / "out"
    record = runner.run_coordinate_batch(
        manifest_path=manifest,
        data_dir=tmp_path,
        out_dir=out,
        run_id="rev7-bad",
        user_site=str(tmp_path),
        complex_freeze_path=freeze,
        budget_seconds=30,
        expected_manifest_sha=manifest_sha,
        loader=_loader,
    )
    assert record["status"] == "ABORTED_PREFLIGHT"
    assert "complex freeze target set mismatch" in record["abort_reason"]
    assert not (out / "run-rev7-bad.claim").exists()
    assert not (out / "run-rev7-bad.rows.tsv").exists()
    assert calls == []


def test_run_batch_real_row_path_records_pinned_primary(monkeypatch, tmp_path):
    target = "1gpk"
    elements, coords = verify_rev7._carboxylate(14, symmetric=False)
    pdb_text = verify_rev7._ligand_pdb(elements, coords) + verify_rev7._protein_pdb(
        elements, coords
    )
    meta = verify_rev7._meta(elements, coords)
    root = tmp_path / "batch"
    data_dir = root / "data"
    data_dir.mkdir(parents=True)
    complex_path = data_dir / f"{target}_synthetic-complex.pdb"
    complex_path.write_text(pdb_text, encoding="utf-8")
    complex_sha = _sha(complex_path)
    freeze_payload = {
        "contract": runner.COMPLEX_FREEZE_CONTRACT,
        "artifacts": {
            str(complex_path): {
                "sha256": complex_sha,
                "bytes": complex_path.stat().st_size,
            }
        },
    }
    freeze = root / "complex-freeze.json"
    freeze_raw = json.dumps(freeze_payload, sort_keys=True).encode("utf-8")
    freeze.write_bytes(freeze_raw)
    freeze_sha = hashlib.sha256(freeze_raw).hexdigest()
    manifest = root / "manifest.tsv"
    manifest.write_text("synthetic manifest\n", encoding="utf-8")
    manifest_sha = _sha(manifest)
    fake_row = types.SimpleNamespace(
        target=target,
        file_name="1gpk_pose.pkl",
        role="numbered_candidate",
        sha256="a" * 64,
    )
    pins = {target: complex_sha}
    frame_pins = {
        "complex_sha256_by_target": pins,
        "freeze_sha256": freeze_sha,
        "frame_evidence_contract": contract.FRAME_EVIDENCE_CONTRACT,
        "required_kind": contract.FRAME_KIND_FROZEN_COMPLEX,
    }
    out = root / "out"
    with _patched(
        runner,
        APPROVED_COMPLEX_SHA256=pins,
        APPROVED_FREEZE_SHA256=freeze_sha,
        APPROVED_TARGETS=frozenset({target}),
        APPROVED_FRAME_PINS=frame_pins,
        EXPECTED_ROWS=1,
        load_frozen_manifest=lambda path: [fake_row],
        verify_default_identity=lambda: _Identity(),
        assert_runtime_matches=lambda user_site: dict(_APPROVED_RUNTIME),
        os_isolation_available=lambda: True,
        verify_coordinate_inspector_pin=lambda path=None: {
            "inspector_path": "synthetic-coordinate-inspector.py",
            "inspector_sha256": "d" * 64,
        },
    ), _patched(rules, APPROVED_FRAME_PINS=frame_pins):
        record = runner.run_coordinate_batch(
            manifest_path=manifest,
            data_dir=root,
            out_dir=out,
            run_id="rev7-ok",
            user_site=str(root),
            complex_freeze_path=freeze,
            budget_seconds=30,
            expected_manifest_sha=manifest_sha,
            loader=lambda *args, **kwargs: meta,
        )
    assert record["status"] == "COMPLETED"
    assert record["pass"] == 1
    assert (out / "run-rev7-ok.claim").is_file()
    with (out / "run-rev7-ok.rows.tsv").open(newline="", encoding="utf-8") as handle:
        row = next(csv.DictReader(handle, delimiter="\t"))
    assert row["reference_frame_status"] == contract.SHARED_COMPLEX_FRAME
    assert row["eligibility"] == rules.PRIMARY
    assert row["metric_contract"] == contract.CONTRACT_ID
    assert rules.decide(row, approved_pins=frame_pins).eligibility == rules.PRIMARY


# ---------------------------------------------------------------------------
# P0-3: pinned eligibility in selection rules
# ---------------------------------------------------------------------------


def _valid_row(**overrides):
    row = verify_rev7._base_row() | verify_rev7._frozen_evidence("1gpk")
    row.update(overrides)
    return row


def test_pinned_primary_control_and_entry_points_agree():
    row = _valid_row()
    pinned = rules.decide_with_pins(row)
    direct = rules.decide(row, approved_pins=rules.APPROVED_FRAME_PINS)
    unpinned = rules.decide(row)
    assert pinned.eligibility == rules.PRIMARY
    assert pinned.primary is True
    assert pinned.flags == ()
    assert pinned.as_dict() == direct.as_dict()
    assert unpinned.eligibility == rules.PRIMARY


def test_pinned_cross_target_transplant_is_rejected():
    row = _valid_row() | verify_rev7._frozen_evidence("2xb8")
    assert rules.decide(row).eligibility == rules.PRIMARY  # unpinned legacy path
    pinned = rules.decide_with_pins(row)
    assert pinned.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert pinned.primary is False
    assert rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING in pinned.flags
    assert "FRAME_EVIDENCE_MISMATCH" in pinned.reason


def test_pinned_freeze_sha_mismatch_is_rejected():
    row = _valid_row() | verify_rev7._frozen_evidence("1gpk", freeze_sha256="0" * 64)
    pinned = rules.decide_with_pins(row)
    assert pinned.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert pinned.primary is False
    assert rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING in pinned.flags
    assert "FRAME_EVIDENCE_MISMATCH" in pinned.reason


def test_pinned_synthetic_fixture_is_rejected():
    row = verify_rev7._base_row() | verify_rev7._synthetic_evidence("rev7-fixture")
    assert rules.decide(row).eligibility == rules.PRIMARY  # unpinned fixture path
    pinned = rules.decide_with_pins(row)
    assert pinned.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert pinned.primary is False
    assert rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING in pinned.flags
    assert "FRAME_EVIDENCE_INVALID" in pinned.reason


def test_pinned_missing_evidence_is_rejected():
    row = verify_rev7._base_row()
    pinned = rules.decide_with_pins(row)
    assert pinned.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert pinned.primary is False
    assert rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING in pinned.flags
    assert "FRAME_EVIDENCE_MISSING" in pinned.reason


def test_pinned_tampered_evidence_is_rejected():
    row = _valid_row(frame_evidence_sha256="0" * 64)
    assert rules.decide(row).eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    pinned = rules.decide_with_pins(row)
    assert pinned.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert pinned.primary is False
    assert rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING in pinned.flags
    assert "FRAME_EVIDENCE_CONTRADICTORY" in pinned.reason


def test_pinned_unknown_target_is_rejected():
    row = _valid_row(target="9zzz")
    assert rules.decide(row).eligibility == rules.PRIMARY
    pinned = rules.decide_with_pins(row)
    assert pinned.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert pinned.primary is False
    assert "no approved complex sha256 pin" in pinned.reason


@pytest.mark.parametrize(
    "pins",
    [
        {},
        {"complex_sha256_by_target": {}, "freeze_sha256": "a" * 64},
        {"complex_sha256_by_target": {"1gpk": "a" * 64}, "freeze_sha256": ""},
        {"complex_sha256_by_target": {"1gpk": 123}, "freeze_sha256": "a" * 64},
        {
            **rules.APPROVED_FRAME_PINS,
            "frame_evidence_contract": "r7-1b6-frame-evidence/9.9.9",
        },
    ],
)
def test_pinned_malformed_or_incompatible_pins_fail_closed(pins):
    pinned = rules.decide(_valid_row(), approved_pins=pins)
    assert pinned.eligibility == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    assert pinned.primary is False
    assert rules.FLAG_REFERENCE_FRAME_EVIDENCE_MISSING in pinned.flags


def test_pinned_legacy_and_unknown_contracts_are_not_primary():
    legacy = _valid_row(metric_contract="r7-1b6-correspondence/1.0.0")
    unknown = _valid_row(metric_contract="r7-1b7-correspondence/9.9.9")
    assert rules.decide_with_pins(legacy).eligibility == rules.LEGACY_DIAGNOSTIC
    assert rules.decide_with_pins(unknown).eligibility == rules.LEGACY_DIAGNOSTIC


def test_pinned_requires_pass_role_and_verified_pocket():
    alias = _valid_row(role="ligand_alias")
    partial = _valid_row(pocket_status="PARTIAL_SUBSET")
    assert rules.decide_with_pins(alias).eligibility == rules.EXCLUDED_REFERENCE_ALIAS
    assert rules.decide_with_pins(partial).eligibility == rules.EXCLUDED_POCKET_EVIDENCE
    assert rules.decide_with_pins(partial).primary is False


@pytest.mark.parametrize("exhaustive", ["", "TRUE", "1", "false"])
def test_pinned_malformed_exhaustive_never_primary(exhaustive):
    pinned = rules.decide_with_pins(_valid_row(exhaustive=exhaustive))
    assert pinned.eligibility == rules.UNIQUENESS_UNVERIFIED
    assert pinned.primary is False


@pytest.mark.parametrize(
    "overrides",
    [
        {"visited": "abc", "total": "1"},
        {"visited": "-1", "total": "1"},
        {"visited": "1", "total": "x"},
        {"visited": "0", "total": "0"},
        {"visited": "2", "total": "12"},
        {"second": "n/a"},
        {"best": "-0.1"},
    ],
)
def test_pinned_malformed_numeric_evidence_never_primary(overrides):
    pinned = rules.decide_with_pins(_valid_row(**overrides))
    assert pinned.eligibility == rules.UNIQUENESS_UNVERIFIED
    assert pinned.primary is False


def test_evaluate_rows_pinned_and_unpinned_behaviour():
    valid = _valid_row(file="a-valid")
    cross = _valid_row(file="b-cross") | verify_rev7._frozen_evidence("2xb8")
    pinned_outcomes, _summary = rules.evaluate_rows(
        [valid, cross], approved_pins=rules.APPROVED_FRAME_PINS
    )
    unpinned_outcomes, _summary = rules.evaluate_rows([valid, cross])
    assert [item.eligibility for item in pinned_outcomes] == [
        rules.PRIMARY,
        rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE,
    ]
    assert [item.eligibility for item in unpinned_outcomes] == [
        rules.PRIMARY,
        rules.PRIMARY,
    ]


# ---------------------------------------------------------------------------
# Runner evaluate_row target-aware row path + TSV round-trip
# ---------------------------------------------------------------------------


def _runner_fixture():
    elements, coords = verify_rev7._carboxylate(14, symmetric=False)
    pdb_text = verify_rev7._ligand_pdb(elements, coords) + verify_rev7._protein_pdb(
        elements, coords
    )
    return verify_rev7._meta(elements, coords), verify_rev7._complex_data(pdb_text)


def test_evaluate_row_target_frozen_approved_evidence_is_primary():
    meta, complex_data = _runner_fixture()
    row = runner.evaluate_row(
        meta,
        complex_data | {"frame_evidence": verify_rev7._frozen_evidence("1gpk")},
        target="1gpk",
        role="numbered_candidate",
        file_name="1gpk_row.pdb",
    )
    assert row["reference_frame_status"] == contract.SHARED_COMPLEX_FRAME
    assert row["eligibility"] == rules.PRIMARY
    assert row["metric_contract"] == contract.CONTRACT_ID
    full = {
        "target": "1gpk",
        "file": "1gpk_row.pdb",
        "role": "numbered_candidate",
        **row,
    }
    assert rules.decide_with_pins(full).eligibility == rules.PRIMARY


def test_evaluate_row_target_rejects_fixture_cross_target_and_missing():
    meta, complex_data = _runner_fixture()
    fixture = runner.evaluate_row(
        meta,
        complex_data | {"frame_evidence": verify_rev7._synthetic_evidence("rev7")},
        target="1gpk",
    )
    assert fixture["reference_frame_status"] == contract.FRAME_EVIDENCE_INVALID
    assert fixture["reference_frame_status"] != contract.SHARED_COMPLEX_FRAME
    assert fixture["eligibility"] == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE

    cross = runner.evaluate_row(
        meta,
        complex_data | {"frame_evidence": verify_rev7._frozen_evidence("2xb8")},
        target="1gpk",
    )
    assert cross["reference_frame_status"] == contract.FRAME_EVIDENCE_MISMATCH
    assert cross["eligibility"] == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE

    missing = runner.evaluate_row(meta, dict(complex_data), target="1gpk")
    assert missing["reference_frame_status"] == contract.FRAME_EVIDENCE_MISSING
    assert missing["eligibility"] == rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE


def test_evaluate_row_without_target_preserves_rev6_fixture_path():
    meta, complex_data = _runner_fixture()
    legacy = runner.evaluate_row(
        meta,
        complex_data | {"frame_evidence": verify_rev7._synthetic_evidence("rev6")},
    )
    assert legacy["reference_frame_status"] == contract.SHARED_COMPLEX_FRAME
    assert legacy["eligibility"] == rules.PRIMARY


def test_tsv_roundtrip_with_pinned_eligibility(tmp_path):
    meta, complex_data = _runner_fixture()
    valid_row = runner.evaluate_row(
        meta,
        complex_data | {"frame_evidence": verify_rev7._frozen_evidence("1gpk")},
        target="1gpk",
        role="numbered_candidate",
        file_name="1gpk_row.pdb",
    )
    missing_row = runner.evaluate_row(
        meta, dict(complex_data), target="1gpk", role="numbered_candidate", file_name="x.pdb"
    )
    path = tmp_path / "rev7.rows.tsv"
    writer = runner._RowWriter(path)
    writer.write(
        {"target": "1gpk", "file": "1gpk_row.pdb", "role": "numbered_candidate", **valid_row}
    )
    writer.close()
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        header = list(reader.fieldnames or [])
        read_valid = next(reader)
    assert "eligibility" in header
    assert all(column in header for column in contract.FRAME_EVIDENCE_COLUMNS)
    assert read_valid["reference_frame_status"] == contract.SHARED_COMPLEX_FRAME
    assert rules.decide_with_pins(read_valid).eligibility == rules.PRIMARY

    missing_path = tmp_path / "rev7-missing.rows.tsv"
    writer = runner._RowWriter(missing_path)
    writer.write(
        {"target": "1gpk", "file": "x.pdb", "role": "numbered_candidate", **missing_row}
    )
    writer.close()
    with missing_path.open(newline="", encoding="utf-8") as handle:
        read_missing = next(csv.DictReader(handle, delimiter="\t"))
    assert read_missing["reference_frame_status"] == contract.FRAME_EVIDENCE_MISSING
    assert rules.decide_with_pins(read_missing).eligibility == (
        rules.EXCLUDED_REFERENCE_FRAME_EVIDENCE
    )


# ---------------------------------------------------------------------------
# Static verification tool
# ---------------------------------------------------------------------------


def test_verify_rev7_tool_reports_verified(tmp_path):
    assert verify_rev7.main(["--out-dir", str(tmp_path)]) == 0
    report = json.loads((tmp_path / "verification.json").read_text(encoding="utf-8"))
    assert report["verdict"] == "VERIFIED"
    assert report["summary"]["failed"] == 0
    assert report["summary"]["passed"] == report["summary"]["total"]
    assert report["contracts"] == {
        "correspondence": "r7-1b7-correspondence/1.0.0",
        "selection": "r7-1b7-selection-rules/1.0.0",
        "run": "r7-1b7-run/3.1.0",
        "frame_evidence": "r7-1b6-frame-evidence/1.0.0",
        "complex_freeze": "r7-1a3b-correspondence/1.0.0",
        "verification": "r7-1b7-verification/1.0.0",
    }
    assert report["manifest_sha256"] == (
        "182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c"
    )
    names = {case["case"] for case in report["cases"]}
    for required in (
        "inspector-pin-matches-disk",
        "inspector-pin-rejects-other-file",
        "inspector-child-reports-path-and-sha",
        "freeze-default-pin-rejects-synthetic",
        "freeze-missing-target-rejected",
        "freeze-extra-target-rejected",
        "freeze-provenance-matches-approved-pins",
        "unified-validation-uses-approved-freeze-defaults",
        "pinned-primary-control",
        "pinned-cross-target-transplant-rejected",
        "pinned-synthetic-fixture-rejected",
        "runner-target-frozen-approved-primary",
        "runner-target-fixture-evidence-rejected",
        "runner-batch-invalid-freeze-aborts-before-claim",
        "runner-batch-real-row-path-pinned-primary",
    ):
        assert required in names
    markdown = (tmp_path / "verification.md").read_text(encoding="utf-8")
    assert "VERIFIED" in markdown
    assert "r7-1b7-run/3.1.0" in markdown
    assert (tmp_path / "verification.json").stat().st_size > 0
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "verification.json",
        "verification.md",
    ]
