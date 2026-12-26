"""Step 11 Stage 1 W2: G4/G6 data-governance fail-closed policy tests.

Pure stdlib, zero-Torch, temp-directory fixtures only; no raw data or
binaries are written into the repository.
"""

from __future__ import annotations

from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "benchmarks" / "docking_search_v2"))
import step11_data_governance as governance  # noqa: E402


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_receipt(
    path: Path,
    *,
    binary_path: Path,
    sha256: str | None = None,
    version: str = "15-6f452",
    schema: str = "betelgeuze.step11_stage1_mmseqs_ready/1.0.0",
    extra: dict | None = None,
) -> Path:
    payload: dict = {
        "schema": schema,
        "binary_path": str(binary_path),
        "binary_sha256": sha256 if sha256 is not None else _sha256(binary_path.read_bytes()),
        "version": version,
    }
    if extra:
        payload.update(extra)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _make_manifest(
    manifest_path: Path,
    vault_dir: Path,
    files: dict[str, bytes],
    *,
    lock_state: str | None = "LOCK1_UNTOUCHED",
    runs: dict | None = None,
    file_mode: int = 0o400,
) -> Path:
    vault_dir.mkdir(parents=True, exist_ok=True)
    entries = []
    for name, content in files.items():
        target = vault_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        target.chmod(file_mode)
        entries.append(
            {
                "path": name,
                "sha256": _sha256(content),
                "bytes": len(content),
            }
        )
    payload: dict = {
        "schema": "betelgeuze.step11_stage1_sealed_r5_lock1/1.0.0",
        "files": entries,
        "runs": (
            {
                "docking_runs_executed": 0,
                "model_inferences_executed": 0,
                "rmsd_evaluations_executed": 0,
            }
            if runs is None
            else runs
        ),
    }
    if lock_state is not None:
        payload["lock_state"] = lock_state
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    return manifest_path


def test_module_imports_without_torch_and_exports_claim_flags() -> None:
    code = (
        "import importlib.util, sys\n"
        "sys.modules['torch'] = None\n"
        f"spec = importlib.util.spec_from_file_location('gov', {str(Path(governance.__file__))!r})\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(mod)\n"
        "assert sys.modules.get('torch') is None\n"
        "assert 'rdkit' not in sys.modules\n"
        "assert mod.CLAIM_FLAGS == {'claim_safe': False, 'calibrated': False, "
        "'scientifically_validated': False, 'scientific_validity_green': False, "
        "'product_qualified': False}\n"
        "print('OK')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=60,
        env={
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(ROOT),
        },
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "OK"


@pytest.mark.parametrize(
    ("source", "canonical", "license_name", "attribution"),
    [
        ("BindingDB_direct", "BindingDB_direct", "CC BY 4.0", True),
        ("BindingDB", "BindingDB_direct", "CC BY 4.0", True),
        ("bindingdb direct", "BindingDB_direct", "CC BY 4.0", True),
        ("RCSB_PDB", "RCSB_PDB", "CC0 1.0", False),
        ("RCSB_PDB_CC0", "RCSB_PDB", "CC0 1.0", False),
        ("rcsb pdb", "RCSB_PDB", "CC0 1.0", False),
    ],
)
def test_validate_source_license_whitelist_accepts_clean_sources(
    source: str,
    canonical: str,
    license_name: str,
    attribution: bool,
) -> None:
    result = governance.validate_source_license(source)
    assert result["ok"] is True
    assert result["whitelisted"] is True
    assert result["canonical_source"] == canonical
    assert result["license"] == license_name
    assert result["commercial_use"] is True
    assert result["attribution_required"] is attribution
    assert result["claim_safe"] is False
    assert result["calibrated"] is False
    assert result["scientifically_validated"] is False
    assert result["product_qualified"] is False
    if canonical == "BindingDB_direct":
        assert result["excluded_rows"] == ["ChEMBL-imported rows"]
        assert result["direct_curated_required"] is True


@pytest.mark.parametrize(
    ("source", "expected_codes"),
    [
        ("ChEMBL", {"license_sharealike_or_noncommercial", "license_not_whitelisted"}),
        ("ChEMBL-imported", {"license_sharealike_or_noncommercial", "license_not_whitelisted"}),
        ("BindingDB_ChEMBL_imported", {"license_sharealike_or_noncommercial", "license_not_whitelisted"}),
        ("BioLiP", {"license_sharealike_or_noncommercial", "license_not_whitelisted"}),
        ("BioLiP2", {"license_sharealike_or_noncommercial", "license_not_whitelisted"}),
        ("HiQBind", {"license_sharealike_or_noncommercial", "license_not_whitelisted"}),
        ("PDBbind", {"license_sharealike_or_noncommercial", "license_not_whitelisted"}),
        ("PubChem", {"license_not_whitelisted"}),
        ("PDSP", {"license_not_whitelisted"}),
        ("", {"license_not_whitelisted"}),
        ("   ", {"license_not_whitelisted"}),
        ("unknown", {"license_not_whitelisted"}),
        ("MysterySource", {"license_not_whitelisted"}),
    ],
)
def test_validate_source_license_rejects_quarantined_blank_unknown(
    source: str,
    expected_codes: set[str],
) -> None:
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.validate_source_license(source)
    error = exc_info.value
    assert error.error_code in expected_codes
    assert expected_codes.issubset(set(error.error_codes))
    assert error.to_dict()["claim_safe"] is False
    text = str(error).lower()
    assert (
        "license_sharealike_or_noncommercial" in text
        or "license_not_whitelisted" in text
    )


@pytest.mark.parametrize("source", [None, 123, ["BindingDB"], {"source": "BindingDB"}])
def test_validate_source_license_rejects_non_string(source: object) -> None:
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.validate_source_license(source)
    assert exc_info.value.error_code == "license_not_whitelisted"


def test_normalize_assay_type_aliases() -> None:
    assert governance.normalize_assay_type("Kd") == "Kd"
    assert governance.normalize_assay_type("K_d") == "Kd"
    assert governance.normalize_assay_type("kd") == "Kd"
    assert governance.normalize_assay_type("Ki") == "Ki"
    assert governance.normalize_assay_type("K_i") == "Ki"
    assert governance.normalize_assay_type("IC50") == "IC50"
    assert governance.normalize_assay_type("EC50") == "EC50"
    assert governance.normalize_assay_type("unknown") == "unknown"
    assert governance.normalize_assay_type("") == "unknown"
    assert governance.normalize_assay_type(None) == "unknown"


def test_validate_kd_ki_separation_accepts_separated_pools() -> None:
    kd = governance.validate_kd_ki_separation(
        [{"assay_type": "Kd", "value": 5.0}, {"assay_type": "K_d", "value": 6.0}]
    )
    assert kd["ok"] is True
    assert kd["pooled"] is False
    assert kd["assay_types"] == ["Kd"]
    assert kd["counts"] == {"Kd": 1, "Ki": 0}
    ki = governance.validate_kd_ki_separation([{"assay_type": "Ki", "value": 7.0}])
    assert ki["assay_types"] == ["Ki"]
    separate = governance.validate_kd_ki_separation(
        {
            "datasets": [
                {"assay_type": "Kd", "records": [{"assay_type": "Kd"}]},
                {"assay_type": "Ki", "records": [{"assay_type": "Ki"}]},
            ]
        }
    )
    assert separate["datasets_checked"] == 2
    assert separate["assay_types"] == ["Kd", "Ki"]
    assert separate["pooled"] is False
    keyed = governance.validate_kd_ki_separation({"Kd": [1.0, 2.0], "Ki": []})
    # Empty Ki list does not count as a populated Ki pool; only Kd present.
    assert keyed["assay_types"] == ["Kd"]


@pytest.mark.parametrize(
    ("records", "expected_code"),
    [
        (
            [{"assay_type": "Kd"}, {"assay_type": "Ki"}],
            "kd_ki_pooled",
        ),
        (
            {"Kd": [1.0], "Ki": [2.0]},
            "kd_ki_pooled",
        ),
        (
            {"assay_counts": {"Kd": 5, "Ki": 2}},
            "kd_ki_pooled",
        ),
        (
            {"datasets": [{"assay_type": "Kd", "records": [{"assay_type": "Ki"}]}]},
            "kd_ki_pooled",
        ),
        ([{"assay_type": "IC50"}], "prohibited_assay_type"),
        ([{"assay_type": "EC50"}], "prohibited_assay_type"),
        ([{"assay_type": "unknown"}], "prohibited_assay_type"),
        ([{"assay_type": ""}], "prohibited_assay_type"),
        ([{"assay_type": "Kd"}, {"assay_type": "IC50"}], "prohibited_assay_type"),
        ([{"value": 5.0}], "assay_type_missing"),
        ([], "kd_ki_separation_empty"),
        ({"datasets": []}, "kd_ki_separation_empty"),
        ("not-a-record-list", "kd_ki_separation_invalid"),
        (123, "kd_ki_separation_invalid"),
    ],
)
def test_validate_kd_ki_separation_rejects_pooling_and_bad_assays(
    records: object,
    expected_code: str,
) -> None:
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.validate_kd_ki_separation(records)
    assert exc_info.value.error_code == expected_code
    assert exc_info.value.to_dict()["claim_safe"] is False


def test_validate_no_surrogate_affinity_accepts_clean_manifest() -> None:
    clean = {
        "datasets": [
            {
                "name": "bindingdb-direct",
                "source": "BindingDB_direct",
                "assay_type": "Kd",
                "affinity_label": "Kd",
                "value": 5.2,
            }
        ],
        "surrogate_ban": True,
        "surrogate_fallback_allowed": False,
        "notes": "-e_v040 surrogate labels are prohibited",
    }
    result = governance.validate_no_surrogate_affinity(clean)
    assert result["ok"] is True
    assert result["surrogate_affinity_detected"] is False
    assert result["surrogate_fallback_allowed"] is False
    assert result["fallback_to_e_v040_surrogate_prohibited"] is True
    assert result["claim_safe"] is False


@pytest.mark.parametrize(
    "manifest",
    [
        {"affinity_label": "-e_v040"},
        {"affinity_label": "e_v040"},
        {"source": "docking_energy"},
        {"target_kind": "v040"},
        {"affinity_label": "docking score"},
        {"surrogate": True},
        {"surrogate_field": "affinity"},
        {"affinity_label": "surrogate"},
        {"datasets": [{"records": [{"affinity_label": "-e_v040"}]}]},
        {"docking_energy": -5.0},
        "manifest uses -e_v040",
        {"affinity_label": "-e_v040 prohibited"},
    ],
)
def test_validate_no_surrogate_affinity_rejects_surrogates(manifest: object) -> None:
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.validate_no_surrogate_affinity(manifest)
    assert exc_info.value.error_code == "surrogate_affinity_prohibited"
    assert "surrogate_affinity_detected" in exc_info.value.error_codes
    assert exc_info.value.details["findings"]
    assert exc_info.value.to_dict()["claim_safe"] is False


def test_verify_mmseqs2_attestation_success_and_nested_schema(tmp_path: Path) -> None:
    binary = tmp_path / "mmseqs"
    binary.write_bytes(b"fake-mmseqs-binary-bytes-for-attestation")
    binary.chmod(0o755)
    digest = _sha256(binary.read_bytes())
    receipt = _write_receipt(tmp_path / "receipt.json", binary_path=binary)
    result = governance.verify_mmseqs2_attestation(receipt)
    assert result["ok"] is True
    assert result["binary_exists"] is True
    assert result["binary_path"] == str(binary)
    assert result["binary_sha256"] == digest
    assert result["recorded_binary_sha256"] == digest
    assert result["version"] == "15-6f452"
    assert result["expected_version"] == "15-6f452"
    assert result["claim_safe"] is False
    nested = tmp_path / "nested_receipt.json"
    nested.write_text(
        json.dumps(
            {
                "schema_id": "betelgeuze.mmseqs_ready/1.0.0",
                "binary": {"path": str(binary), "sha256": digest},
                "mmseqs_version": "MMseqs2 Version: 15-6f452",
            }
        ),
        encoding="utf-8",
    )
    nested_result = governance.verify_mmseqs2_attestation(nested)
    assert nested_result["ok"] is True
    assert nested_result["binary_sha256"] == digest
    assert nested_result["version"] == "MMseqs2 Version: 15-6f452"
    # Real w1/w3 handoff shape: status/release/version(revision) fields
    # without a literal schema key are accepted via structural validation.
    handoff = tmp_path / "handoff_receipt.json"
    handoff.write_text(
        json.dumps(
            {
                "status": "ready",
                "release": "15-6f452",
                "version": "6f45232ac8daca14e354ae320a4359056ec524c2",
                "binary_path": str(binary),
                "binary_sha256": digest,
            }
        ),
        encoding="utf-8",
    )
    handoff_result = governance.verify_mmseqs2_attestation(handoff)
    assert handoff_result["ok"] is True
    assert handoff_result["binary_sha256"] == digest
    assert "15-6f452" in handoff_result["version"]
    bad_handoff = tmp_path / "bad_handoff_receipt.json"
    bad_handoff.write_text(
        json.dumps(
            {
                "status": "ready",
                "release": "14-7e284",
                "version": "14-revision",
                "binary_path": str(binary),
                "binary_sha256": digest,
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_mmseqs2_attestation(bad_handoff)
    assert exc_info.value.error_code == "mmseqs_attestation_schema_invalid"


def test_verify_mmseqs2_attestation_fail_closed_cases(tmp_path: Path) -> None:
    binary = tmp_path / "mmseqs"
    binary.write_bytes(b"binary-one")
    digest = _sha256(binary.read_bytes())
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_mmseqs2_attestation(tmp_path / "missing.json")
    assert exc_info.value.error_code == "mmseqs_attestation_missing"

    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not-json", encoding="utf-8")
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_mmseqs2_attestation(corrupt)
    assert exc_info.value.error_code == "mmseqs_attestation_corrupted"

    wrong_schema = _write_receipt(
        tmp_path / "wrong_schema.json", binary_path=binary, schema="wrong/schema"
    )
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_mmseqs2_attestation(wrong_schema)
    assert exc_info.value.error_code == "mmseqs_attestation_schema_invalid"

    missing_schema = tmp_path / "missing_schema.json"
    missing_schema.write_text(
        json.dumps(
            {
                "binary_path": str(binary),
                "binary_sha256": digest,
                "version": "15-6f452",
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_mmseqs2_attestation(missing_schema)
    assert exc_info.value.error_code == "mmseqs_attestation_schema_invalid"

    missing_binary = _write_receipt(
        tmp_path / "missing_binary.json",
        binary_path=tmp_path / "does_not_exist",
        sha256=digest,
    )
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_mmseqs2_attestation(missing_binary)
    assert exc_info.value.error_code == "mmseqs_binary_missing"

    wrong_sha = _write_receipt(
        tmp_path / "wrong_sha.json",
        binary_path=binary,
        sha256="0" * 64,
    )
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_mmseqs2_attestation(wrong_sha)
    assert exc_info.value.error_code == "mmseqs_binary_sha256_mismatch"

    bad_sha = _write_receipt(
        tmp_path / "bad_sha.json",
        binary_path=binary,
        sha256="not-a-sha",
    )
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_mmseqs2_attestation(bad_sha)
    assert exc_info.value.error_code == "mmseqs_attestation_schema_invalid"

    wrong_version = _write_receipt(
        tmp_path / "wrong_version.json",
        binary_path=binary,
        version="14-7e284",
    )
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_mmseqs2_attestation(wrong_version)
    assert exc_info.value.error_code == "mmseqs_version_mismatch"

    missing_version = tmp_path / "missing_version.json"
    missing_version.write_text(
        json.dumps(
            {
                "schema": "betelgeuze.step11_stage1_mmseqs_ready/1.0.0",
                "binary_path": str(binary),
                "binary_sha256": digest,
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_mmseqs2_attestation(missing_version)
    assert exc_info.value.error_code == "mmseqs_version_mismatch"

    non_mapping = tmp_path / "list.json"
    non_mapping.write_text("[1, 2, 3]", encoding="utf-8")
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_mmseqs2_attestation(non_mapping)
    assert exc_info.value.error_code == "mmseqs_attestation_schema_invalid"


def test_verify_sealed_r5_vault_lock1_success_and_variants(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    files = {
        "case_0001.pdb": b"HEADER    SYNTHETIC PDB LOCK1 FIXTURE\nEND\n",
        "case_0002.pdb": b"HEADER    SYNTHETIC PDB LOCK1 FIXTURE 2\nEND\n",
    }
    manifest = _make_manifest(
        tmp_path / "manifest.json", vault, files, file_mode=0o400
    )
    result = governance.verify_sealed_r5_vault_lock1(manifest, vault)
    assert result["ok"] is True
    assert result["lock_state"] == "LOCK1_UNTOUCHED"
    assert result["docking_runs_executed"] == 0
    assert result["model_inferences_executed"] == 0
    assert result["rmsd_evaluations_executed"] == 0
    assert result["files_checked"] == 2
    assert result["all_files_exist"] is True
    assert result["all_files_read_only"] is True
    assert result["all_sha256_match"] is True
    assert result["claim_safe"] is False
    assert result["calibrated"] is False
    assert result["scientifically_validated"] is False
    assert result["product_qualified"] is False
    detection = governance.detect_vault_tampering(manifest, vault)
    assert detection["ok"] is True
    assert detection["tampered"] is False
    assert detection["findings"] == []
    assert detection["error_codes"] == []

    # Mapping-form files and top-level run counters also supported.
    vault2 = tmp_path / "vault2"
    vault2.mkdir()
    content = b"LOCK1 CASE"
    target = vault2 / "case_a.pdb"
    target.write_bytes(content)
    target.chmod(0o400)
    manifest2 = tmp_path / "manifest_mapping.json"
    manifest2.write_text(
        json.dumps(
            {
                "lock": {"state": "LOCK1_UNTOUCHED"},
                "docking_runs_executed": 0,
                "model_inferences_executed": 0,
                "rmsd_evaluations_executed": 0,
                "files": {"case_a.pdb": _sha256(content)},
            }
        ),
        encoding="utf-8",
    )
    second = governance.verify_sealed_r5_vault_lock1(manifest2, vault2)
    assert second["ok"] is True
    assert second["files_checked"] == 1


def test_detect_vault_tampering_and_verify_fail_closed_each_kind(
    tmp_path: Path,
) -> None:
    base_files = {"a.pdb": b"alpha-data", "b.pdb": b"beta-data"}

    # Tampered byte.
    vault = tmp_path / "tampered"
    manifest = _make_manifest(tmp_path / "m_tampered.json", vault, base_files)
    target = vault / "a.pdb"
    target.chmod(0o600)
    target.write_bytes(b"alpha-TAMPERED")
    target.chmod(0o400)
    findings = governance.detect_vault_tampering(manifest, vault)
    assert findings["tampered"] is True
    assert findings["error_codes"] == ["tampered_byte"]
    assert findings["findings"][0]["path"] == "a.pdb"
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(manifest, vault)
    assert exc_info.value.error_code == "tampered_byte"

    # Writable file.
    vault = tmp_path / "writable"
    manifest = _make_manifest(tmp_path / "m_writable.json", vault, base_files)
    (vault / "b.pdb").chmod(0o640)
    findings = governance.detect_vault_tampering(manifest, vault)
    assert findings["tampered"] is True
    assert "writable_file" in findings["error_codes"]
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(manifest, vault)
    assert exc_info.value.error_code == "writable_file"

    # Extra file.
    vault = tmp_path / "extra"
    manifest = _make_manifest(tmp_path / "m_extra.json", vault, base_files)
    extra = vault / "extra.pdb"
    extra.write_bytes(b"extra")
    extra.chmod(0o400)
    findings = governance.detect_vault_tampering(manifest, vault)
    assert findings["tampered"] is True
    assert "extra_file" in findings["error_codes"]
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(manifest, vault)
    assert exc_info.value.error_code == "extra_file"

    # Missing file.
    vault = tmp_path / "missing"
    manifest = _make_manifest(tmp_path / "m_missing.json", vault, base_files)
    (vault / "a.pdb").unlink()
    findings = governance.detect_vault_tampering(manifest, vault)
    assert findings["tampered"] is True
    assert "missing_file" in findings["error_codes"]
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(manifest, vault)
    assert exc_info.value.error_code == "missing_file"

    # Combined tampering reports all finding kinds.
    vault = tmp_path / "combined"
    manifest = _make_manifest(tmp_path / "m_combined.json", vault, base_files)
    (vault / "a.pdb").chmod(0o600)
    (vault / "a.pdb").write_bytes(b"changed")
    (vault / "a.pdb").chmod(0o400)  # tampered byte, read-only
    (vault / "b.pdb").chmod(0o640)  # writable
    extra = vault / "extra.pdb"
    extra.write_bytes(b"extra")
    extra.chmod(0o400)
    many = governance.detect_vault_tampering(manifest, vault)
    assert {"tampered_byte", "writable_file", "extra_file"}.issubset(
        set(many["error_codes"])
    )
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(manifest, vault)
    assert {"tampered_byte", "writable_file", "extra_file"}.issubset(
        set(exc_info.value.error_codes)
    )


def test_vault_lock_state_run_counters_and_manifest_fail_closed(
    tmp_path: Path,
) -> None:
    files = {"case.pdb": b"lock1-content"}
    for lock_state, expected in (
        ("LOCK2_UNLOCKED", "vault_lock_state_invalid"),
        ("UNLOCKED", "vault_lock_state_invalid"),
    ):
        vault = tmp_path / f"vault_{lock_state}"
        manifest = _make_manifest(
            tmp_path / f"m_{lock_state}.json",
            vault,
            files,
            lock_state=lock_state,
        )
        with pytest.raises(governance.GovernanceError) as exc_info:
            governance.verify_sealed_r5_vault_lock1(manifest, vault)
        assert exc_info.value.error_code == expected

    vault = tmp_path / "vault_missing_lock"
    manifest = _make_manifest(
        tmp_path / "m_missing_lock.json", vault, files, lock_state=None
    )
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(manifest, vault)
    assert exc_info.value.error_code == "vault_lock_state_missing"

    for counter in governance.REQUIRED_VAULT_RUN_COUNTERS:
        vault = tmp_path / f"vault_{counter}"
        runs = {
            "docking_runs_executed": 0,
            "model_inferences_executed": 0,
            "rmsd_evaluations_executed": 0,
        }
        runs[counter] = 1
        manifest = _make_manifest(
            tmp_path / f"m_{counter}.json", vault, files, runs=runs
        )
        with pytest.raises(governance.GovernanceError) as exc_info:
            governance.verify_sealed_r5_vault_lock1(manifest, vault)
        assert exc_info.value.error_code == "vault_runs_nonzero"
        assert counter in str(exc_info.value)

    vault = tmp_path / "vault_missing_counter"
    manifest = _make_manifest(
        tmp_path / "m_missing_counter.json",
        vault,
        files,
        runs={"docking_runs_executed": 0, "model_inferences_executed": 0},
    )
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(manifest, vault)
    assert exc_info.value.error_code == "vault_run_counter_missing"

    vault = tmp_path / "vault_bad_counter"
    manifest = _make_manifest(
        tmp_path / "m_bad_counter.json",
        vault,
        files,
        runs={
            "docking_runs_executed": "0",
            "model_inferences_executed": 0,
            "rmsd_evaluations_executed": 0,
        },
    )
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(manifest, vault)
    assert exc_info.value.error_code == "vault_run_counter_invalid"

    # Missing/corrupt/non-mapping/traversal/bad-hash manifests.
    vault = tmp_path / "vault_bad_manifest"
    vault.mkdir()
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(
            tmp_path / "missing_manifest.json", vault
        )
    assert exc_info.value.error_code == "vault_manifest_missing"
    corrupt = tmp_path / "corrupt_manifest.json"
    corrupt.write_text("{bad", encoding="utf-8")
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(corrupt, vault)
    assert exc_info.value.error_code == "vault_manifest_invalid"
    non_mapping = tmp_path / "list_manifest.json"
    non_mapping.write_text("[]", encoding="utf-8")
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(non_mapping, vault)
    assert exc_info.value.error_code == "vault_manifest_invalid"
    no_files = tmp_path / "nofiles_manifest.json"
    no_files.write_text(
        json.dumps(
            {
                "lock_state": "LOCK1_UNTOUCHED",
                "docking_runs_executed": 0,
                "model_inferences_executed": 0,
                "rmsd_evaluations_executed": 0,
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(no_files, vault)
    assert exc_info.value.error_code == "vault_manifest_invalid"
    traversal = tmp_path / "traversal_manifest.json"
    traversal.write_text(
        json.dumps(
            {
                "lock_state": "LOCK1_UNTOUCHED",
                "docking_runs_executed": 0,
                "model_inferences_executed": 0,
                "rmsd_evaluations_executed": 0,
                "files": [{"path": "../escape", "sha256": "a" * 64}],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(traversal, vault)
    assert exc_info.value.error_code == "vault_manifest_invalid"
    bad_hash = tmp_path / "badhash_manifest.json"
    bad_hash.write_text(
        json.dumps(
            {
                "lock_state": "LOCK1_UNTOUCHED",
                "docking_runs_executed": 0,
                "model_inferences_executed": 0,
                "rmsd_evaluations_executed": 0,
                "files": [{"path": "x.pdb", "sha256": "nothex"}],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(bad_hash, vault)
    assert exc_info.value.error_code == "vault_manifest_invalid"
    # detect returns structured findings instead of raising on malformed.
    detection = governance.detect_vault_tampering(corrupt, vault)
    assert detection["tampered"] is True
    assert detection["fail_closed"] is True
    assert detection["findings"]
    assert "vault_manifest_invalid" in detection["error_codes"]

    # Missing vault directory.
    valid_manifest = _make_manifest(
        tmp_path / "m_missing_vault.json",
        tmp_path / "vault_for_missing",
        files,
    )
    missing_vault = tmp_path / "no_such_vault"
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(valid_manifest, missing_vault)
    assert exc_info.value.error_code == "vault_dir_missing"
    detection_missing_vault = governance.detect_vault_tampering(
        valid_manifest, missing_vault
    )
    assert detection_missing_vault["tampered"] is True
    assert "vault_dir_missing" in detection_missing_vault["error_codes"]


def test_vault_symlink_file_is_detected(tmp_path: Path) -> None:
    vault = tmp_path / "vault_symlink"
    vault.mkdir()
    real = tmp_path / "real.pdb"
    real.write_bytes(b"real")
    real.chmod(0o400)
    link = vault / "case.pdb"
    link.symlink_to(real)
    manifest = tmp_path / "symlink_manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "lock_state": "LOCK1_UNTOUCHED",
                "docking_runs_executed": 0,
                "model_inferences_executed": 0,
                "rmsd_evaluations_executed": 0,
                "files": [{"path": "case.pdb", "sha256": _sha256(b"real")}],
            }
        ),
        encoding="utf-8",
    )
    findings = governance.detect_vault_tampering(manifest, vault)
    assert findings["tampered"] is True
    assert "symlink_file" in findings["error_codes"]
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(manifest, vault)
    assert exc_info.value.error_code == "symlink_file"


def test_third_party_license_document_boundaries() -> None:
    path = ROOT / "docs" / "THIRD_PARTY_DATA_LICENSES.md"
    text = path.read_text(encoding="utf-8")
    lowered = text.lower()
    for token in (
        "bindingdb",
        "cc by 4.0",
        "rcsb pdb",
        "cc0 1.0",
        "mmseqs2",
        "15-6f452",
        "gpl-3.0",
        "subprocess",
        "chembl",
        "cc by-sa 3.0",
        "hiqbind",
        "pdbbind",
        "biolip",
        "biolip2",
        "pubchem",
        "pdsp",
        "quarantine",
        "claim_safe=false",
    ):
        assert token in lowered, token
    assert "not linked" in lowered or "not** imported, linked" in lowered
    assert "not distributed" in lowered or "not** distributed" in lowered
