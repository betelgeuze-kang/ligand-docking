"""Step 11 Stage 1 W2: G4/G6 data-governance fail-closed policy tests.

Pure stdlib, zero-Torch, temp-directory fixtures only; no raw data or
binaries are written into the repository.
"""

from __future__ import annotations

from pathlib import Path
import hashlib
import inspect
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
    dir_mode: int = 0o500,
) -> Path:
    vault_dir.mkdir(parents=True, exist_ok=True)
    entries = []
    subdirs: set[Path] = set()
    for name, content in files.items():
        target = vault_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        cur = target.parent
        while cur != vault_dir and cur != cur.parent:
            subdirs.add(cur)
            cur = cur.parent
        target.write_bytes(content)
        target.chmod(file_mode)
        entries.append(
            {
                "path": name,
                "sha256": _sha256(content),
                "bytes": len(content),
            }
        )
    for sd in sorted(subdirs, key=lambda p: len(p.parts), reverse=True):
        sd.chmod(dir_mode)
    vault_dir.chmod(dir_mode)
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
    assert result["all_dirs_read_only"] is True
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
    vault2.chmod(0o500)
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
    assert second["all_dirs_read_only"] is True
    vault.chmod(0o700)
    vault2.chmod(0o700)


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
    vault.chmod(0o700)
    extra = vault / "extra.pdb"
    extra.write_bytes(b"extra")
    extra.chmod(0o400)
    vault.chmod(0o500)
    findings = governance.detect_vault_tampering(manifest, vault)
    assert findings["tampered"] is True
    assert "extra_file" in findings["error_codes"]
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(manifest, vault)
    assert exc_info.value.error_code == "extra_file"

    # Missing file.
    vault = tmp_path / "missing"
    manifest = _make_manifest(tmp_path / "m_missing.json", vault, base_files)
    vault.chmod(0o700)
    (vault / "a.pdb").unlink()
    vault.chmod(0o500)
    findings = governance.detect_vault_tampering(manifest, vault)
    assert findings["tampered"] is True
    assert "missing_file" in findings["error_codes"]
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(manifest, vault)
    assert exc_info.value.error_code == "missing_file"

    # Combined tampering reports all finding kinds.
    vault = tmp_path / "combined"
    manifest = _make_manifest(tmp_path / "m_combined.json", vault, base_files)
    vault.chmod(0o700)
    (vault / "a.pdb").chmod(0o600)
    (vault / "a.pdb").write_bytes(b"changed")
    (vault / "a.pdb").chmod(0o400)  # tampered byte, read-only
    (vault / "b.pdb").chmod(0o640)  # writable
    extra = vault / "extra.pdb"
    extra.write_bytes(b"extra")
    extra.chmod(0o400)
    vault.chmod(0o500)
    many = governance.detect_vault_tampering(manifest, vault)
    assert {"tampered_byte", "writable_file", "extra_file"}.issubset(
        set(many["error_codes"])
    )
    with pytest.raises(governance.GovernanceError) as exc_info:
        governance.verify_sealed_r5_vault_lock1(manifest, vault)
    assert {"tampered_byte", "writable_file", "extra_file"}.issubset(
        set(exc_info.value.error_codes)
    )
    for vdir in ("tampered", "writable", "extra", "missing", "combined"):
        (tmp_path / vdir).chmod(0o700)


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


# ---------------------------------------------------------------------------
# Step 11 Stage 1.1 governance functions (frozen contract v1.0.0)
# ---------------------------------------------------------------------------

CONTRACT_PATH = (
    ROOT
    / "benchmarks"
    / "docking_search_v2"
    / "evidence"
    / "step11_stage1_1_contract.json"
)
CLAIM_FLAG_KEYS = {
    "claim_safe",
    "calibrated",
    "scientifically_validated",
    "scientific_validity_green",
    "product_qualified",
}


def _stage1_1_contract() -> dict:
    return json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))


def _gov_record(
    group_id: str,
    split: str,
    *,
    pdbs: list[str] | None = None,
    inchikey: str | None = None,
    smiles: str | None = "CCO",
    seq_hashes: list[str] | None = None,
    tier: str = "Tier-A_Strict",
    assay_type: str = "Ki",
) -> dict:
    record = {
        "group_id": group_id,
        "split": split,
        "verified_pdb_ids": (
            [f"pdb_{group_id}"] if pdbs is None else pdbs
        ),
        "ligand_inchikey": (
            f"IK_{group_id}" if inchikey is None else inchikey
        ),
        "target_sequence_hashes": (
            [f"seq_{group_id}"] if seq_hashes is None else seq_hashes
        ),
        "tier": tier,
        "assay_type": assay_type,
    }
    if smiles is not None:
        record["ligand_canonical_smiles"] = smiles
    return record


def _stage1_1_base_g4() -> dict:
    return {
        "license_result": {"cleared": True, "rejected_leaked": 0},
        "mmseqs_attestation": {"ok": True},
        "leakage_audit_result": {
            "executed": True,
            "retained_violations": 0,
        },
        "unified_split_audit": {
            "pass": True,
            "violations": [],
            "unique_group_count": 500,
            "records_match_unique_groups": True,
            "unique_tier_a_eval_counts": {"Kd": 250, "Ki": 250},
            "records_split_digest_sha256": "1" * 64,
            "records_content_digest_sha256": "2" * 64,
            "audit_inputs_digest_sha256": "3" * 64,
            "audit_protocol_digest_sha256": governance.G4_OFFICIAL_AUDIT_PROTOCOL_DIGEST_SHA256,
        },
        "binding_site_coverage_status": "VERIFIED_3D_COMPLETE",
        "tier_a_eval_counts": {"Kd": 250, "Ki": 250},
        "min_eval_n": 200,
    }


def _stage1_1_base_g6() -> dict:
    return {
        "status": "BLOCKED",
        "vault": {"locked_v1_exists": False},
        "runs": {
            "docking_runs_executed": 0,
            "model_inferences_executed": 0,
            "rmsd_evaluations_executed": 0,
        },
        "claim_flags": {
            "claim_safe": False,
            "calibrated": False,
            "scientifically_validated": False,
            "scientific_validity_green": False,
            "product_qualified": False,
        },
    }


def test_stage1_1_functions_exported_with_frozen_signatures() -> None:
    for name in (
        "verify_unified_split_independence",
        "evaluate_g4_promotion_gate",
        "evaluate_g6_evidence_integrity",
    ):
        assert name in governance.__all__
        assert callable(getattr(governance, name))

    verify_sig = inspect.signature(
        governance.verify_unified_split_independence
    )
    assert list(verify_sig.parameters) == [
        "records",
        "sequence_edges",
        "site_edges",
        "ligand_tanimoto_edges",
        "min_tanimoto",
        "expected_group_ids",
    ]
    assert verify_sig.parameters["records"].kind is (
        inspect.Parameter.POSITIONAL_OR_KEYWORD
    )
    for name in (
        "sequence_edges",
        "site_edges",
        "ligand_tanimoto_edges",
    ):
        param = verify_sig.parameters[name]
        assert param.kind is inspect.Parameter.KEYWORD_ONLY
        assert param.default is inspect.Parameter.empty
    assert (
        verify_sig.parameters["min_tanimoto"].default == 0.85
    )
    assert verify_sig.parameters["expected_group_ids"].default is None

    gate_sig = inspect.signature(governance.evaluate_g4_promotion_gate)
    assert list(gate_sig.parameters) == [
        "license_result",
        "mmseqs_attestation",
        "leakage_audit_result",
        "unified_split_audit",
        "binding_site_coverage_status",
        "tier_a_eval_counts",
        "min_eval_n",
        "records",
    ]
    for param in gate_sig.parameters.values():
        assert param.kind is inspect.Parameter.KEYWORD_ONLY
        if param.name == "min_eval_n":
            assert param.default == 200
        elif param.name == "records":
            assert param.default is None
        else:
            assert param.default is inspect.Parameter.empty

    g6_sig = inspect.signature(governance.evaluate_g6_evidence_integrity)
    assert list(g6_sig.parameters) == ["evidence", "vault_verification"]
    assert g6_sig.parameters["vault_verification"].default is None


def test_stage1_1_verify_disjoint_records_contract_shape_and_determinism() -> None:
    contract = _stage1_1_contract()
    required_counts = contract["governance_functions"][
        "verify_unified_split_independence"
    ]["return"]["counts_by_type"]["required_keys"]
    records = [
        _gov_record("TRAIN_1", "train", pdbs=["3ufu"]),
        _gov_record(
            "EVAL_1", "independent_eval", pdbs=["4cx3"], smiles="CCN"
        ),
    ]
    first = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[],
    )
    second = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[],
    )
    assert first == second
    assert set(first) == {
        "pass",
        "violations",
        "counts_by_type",
        "split_pairs",
        "unique_group_count",
        "records_match_unique_groups",
        "unique_counts_by_split",
        "unique_tier_a_eval_counts",
        "records_split_digest_sha256",
        "records_content_digest_sha256",
        "audit_inputs_digest_sha256",
        "audit_protocol_digest_sha256",
        "claim_flags",
    }
    assert set(required_counts) <= set(first["counts_by_type"])
    assert {
        "duplicate_group_id",
        "empty_records_prohibited",
        "expected_group_id_mismatch",
    } <= set(first["counts_by_type"])
    assert first["pass"] is True
    assert first["violations"] == []
    assert first["split_pairs"] == [["train", "independent_eval"]]
    counts = first["counts_by_type"]
    assert counts["records_checked"] == 2
    assert counts["splits_present"] == 2
    assert counts["split_pairs_checked"] == 1
    assert counts["records_without_canonical_smiles"] == 0
    assert counts["violations_total"] == 0
    for key in required_counts:
        if key not in {
            "records_checked",
            "splits_present",
            "split_pairs_checked",
            "records_without_canonical_smiles",
            "violations_total",
        }:
            assert counts[key] == 0
    assert first["claim_flags"] == governance.CLAIM_FLAGS
    assert set(first["claim_flags"]) == CLAIM_FLAG_KEYS
    assert all(value is False for value in first["claim_flags"].values())


def test_stage1_1_verify_schema_fail_closed_and_optional_fields() -> None:
    valid = _gov_record("ONLY_TRAIN", "train")
    empty_pdbs = _gov_record("EMPTY_PDBS", "train", pdbs=[])
    result = governance.verify_unified_split_independence(
        [valid, empty_pdbs],
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[],
    )
    assert result["pass"] is True
    assert result["counts_by_type"]["record_schema_violation"] == 0

    fallback = {
        "group_id": "FALLBACK_HASH",
        "split": "train",
        "verified_pdb_ids": [],
        "ligand_inchikey": "IK_FALLBACK",
        "target_seq_sha256": "abc123",
    }
    fallback_result = governance.verify_unified_split_independence(
        [fallback],
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[],
    )
    assert fallback_result["pass"] is True
    assert (
        fallback_result["counts_by_type"][
            "records_without_canonical_smiles"
        ]
        == 1
    )

    malformed_cases = [
        [
            {
                "group_id": "X",
                "split": "train",
                "ligand_inchikey": "IK",
                "target_sequence_hashes": ["h"],
            }
        ],
        [
            {
                "group_id": "X",
                "split": "unknown_split",
                "verified_pdb_ids": [],
                "ligand_inchikey": "IK",
                "target_sequence_hashes": ["h"],
            }
        ],
        [
            {
                "group_id": "X",
                "split": "train",
                "verified_pdb_ids": [],
                "ligand_inchikey": "",
                "target_sequence_hashes": ["h"],
            }
        ],
        [
            {
                "group_id": "X",
                "split": "train",
                "verified_pdb_ids": [],
                "ligand_inchikey": "IK",
            }
        ],
        [
            {
                "group_id": " ",
                "split": "train",
                "verified_pdb_ids": [],
                "ligand_inchikey": "IK",
                "target_sequence_hashes": ["h"],
            }
        ],
        ["not-a-mapping"],
    ]
    for records in malformed_cases:
        malformed = governance.verify_unified_split_independence(
            records,
            sequence_edges=[],
            site_edges=[],
            ligand_tanimoto_edges=[],
        )
        assert malformed["pass"] is False
        assert (
            malformed["counts_by_type"]["record_schema_violation"] >= 1
        )
        assert malformed["violations"]
        for violation in malformed["violations"]:
            assert set(violation) >= {
                "type",
                "split_a",
                "split_b",
                "details",
            }

    for records in (None, "not-records", {"group_id": "X"}):
        bad_container = governance.verify_unified_split_independence(
            records,
            sequence_edges=[],
            site_edges=[],
            ligand_tanimoto_edges=[],
        )
        assert bad_container["pass"] is False
        assert (
            bad_container["counts_by_type"]["record_schema_violation"]
            == 1
        )

    for edges in (
        {"sequence_edges": None},
        {"sequence_edges": "bad"},
        {"sequence_edges": [("UNRESOLVED", "ONLY_TRAIN")]},
        {"site_edges": [{"source": "ONLY_TRAIN"}]},
        {
            "ligand_tanimoto_edges": [
                {"source": "ONLY_TRAIN", "target": "UNRESOLVED"}
            ]
        },
    ):
        args = {
            "sequence_edges": [],
            "site_edges": [],
            "ligand_tanimoto_edges": [],
        }
        args.update(edges)
        bad_edges = governance.verify_unified_split_independence(
            [valid], **args
        )
        assert bad_edges["pass"] is False
        assert (
            bad_edges["counts_by_type"]["unresolved_edge_violation"]
            >= 1
        )


def test_stage1_1_verify_exact_overlaps_across_tiers_and_assays() -> None:
    records = [
        _gov_record(
            "TRAIN_A",
            "train",
            pdbs=["3h0a"],
            inchikey="IK_SHARED",
            smiles="CC(=O)O",
            tier="Tier-B_Relaxed-Conditions",
            assay_type="Kd",
        ),
        _gov_record(
            "EVAL_B",
            "independent_eval",
            pdbs=["3H0A"],
            inchikey="IK_SHARED",
            smiles="CC(=O)O",
            tier="Tier-A_Strict",
            assay_type="Ki",
        ),
    ]
    result = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[],
    )
    assert result["pass"] is False
    counts = result["counts_by_type"]
    assert counts["pdb_id_overlap"] == 1
    assert counts["ligand_exact_inchikey_overlap"] == 1
    assert counts["ligand_exact_canonical_smiles_overlap"] == 1
    assert counts["records_without_canonical_smiles"] == 0
    by_type = {
        item["type"]: item for item in result["violations"]
    }
    for violation_type in (
        "pdb_id_overlap",
        "ligand_exact_inchikey_overlap",
        "ligand_exact_canonical_smiles_overlap",
    ):
        violation = by_type[violation_type]
        assert violation["split_a"] == "train"
        assert violation["split_b"] == "independent_eval"
        assert violation["details"]["group_ids"] == [
            "EVAL_B",
            "TRAIN_A",
        ]
        assert violation["details"]["tiers"] == [
            "Tier-A_Strict",
            "Tier-B_Relaxed-Conditions",
        ]
        assert violation["details"]["assay_types"] == ["Kd", "Ki"]
    assert by_type["pdb_id_overlap"]["details"]["pdb_id"] == "3h0a"
    assert (
        by_type["ligand_exact_inchikey_overlap"]["details"][
            "ligand_inchikey"
        ]
        == "IK_SHARED"
    )


def test_stage1_1_verify_components_conflicts_and_edge_resolution() -> None:
    records = [
        _gov_record(
            "TRAIN_SEQ",
            "train",
            pdbs=["3ufu"],
            inchikey="IK_T",
            smiles="CCO",
            seq_hashes=["seq_t"],
        ),
        _gov_record(
            "EVAL_SEQ",
            "independent_eval",
            pdbs=["4cx3"],
            inchikey="IK_E",
            smiles="CCN",
            seq_hashes=["seq_e"],
        ),
    ]
    sequence_result = governance.verify_unified_split_independence(
        records,
        sequence_edges=[{"source": "seq_t", "target": "seq_e"}],
        site_edges=[],
        ligand_tanimoto_edges=[],
    )
    assert sequence_result["pass"] is False
    assert (
        sequence_result["counts_by_type"]["sequence_component_overlap"]
        == 1
    )
    seq_violation = sequence_result["violations"][0]
    assert seq_violation["split_a"] == "train"
    assert seq_violation["split_b"] == "independent_eval"
    assert seq_violation["details"]["sequence_edges"] == [
        ["EVAL_SEQ", "TRAIN_SEQ"]
    ]

    conflict_records = [
        _gov_record("DUP_GROUP", "train", pdbs=["3ufu"]),
        _gov_record("DUP_GROUP", "independent_eval", pdbs=["4cx3"]),
    ]
    conflict = governance.verify_unified_split_independence(
        conflict_records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[],
    )
    assert conflict["pass"] is False
    assert conflict["counts_by_type"]["group_id_split_conflict"] == 1
    conflict_violation = [
        item
        for item in conflict["violations"]
        if item["type"] == "group_id_split_conflict"
    ][0]
    assert conflict_violation["split_a"] == "train"
    assert conflict_violation["split_b"] == "independent_eval"
    assert conflict_violation["details"]["group_id"] == "DUP_GROUP"
    assert conflict_violation["details"]["splits"] == [
        "train",
        "independent_eval",
    ]


def test_stage1_1_verify_binding_site_and_tanimoto_endpoints() -> None:
    records = [
        _gov_record(
            "TRAIN_S",
            "train",
            pdbs=["3ufu"],
            inchikey="IK_T",
            smiles="CCO",
            seq_hashes=["seq_t"],
        ),
        _gov_record(
            "EVAL_S",
            "independent_eval",
            pdbs=["4cx3"],
            inchikey="IK_E",
            smiles="CCN",
            seq_hashes=["seq_e"],
        ),
    ]
    records[0]["binding_site_sequence_hashes"] = ["site_t"]
    records[1]["binding_site_sequence_hashes"] = ["site_e"]
    site_result = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[("site_t", "site_e")],
        ligand_tanimoto_edges=[],
    )
    assert site_result["pass"] is False
    assert site_result["counts_by_type"]["binding_site_overlap"] == 1

    tanimoto_result = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[("IK_T", "IK_E", 0.90)],
    )
    assert tanimoto_result["pass"] is False
    assert (
        tanimoto_result["counts_by_type"]["ligand_ecfp4_tanimoto_overlap"]
        == 1
    )
    violation = tanimoto_result["violations"][0]
    assert violation["split_a"] == "train"
    assert violation["split_b"] == "independent_eval"
    assert violation["details"]["source"] == "IK_T"
    assert violation["details"]["target"] == "IK_E"
    assert violation["details"]["tanimoto"] == pytest.approx(0.90)

    allowed = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[("IK_T", "IK_E", 0.84)],
    )
    assert allowed["pass"] is True
    assert allowed["violations"] == []

    for bad_threshold in (None, True, "0.85", -0.01, 1.01, float("nan")):
        with pytest.raises((governance.GovernanceError, ValueError)):
            governance.verify_unified_split_independence(
                records,
                sequence_edges=[],
                site_edges=[],
                ligand_tanimoto_edges=[],
                min_tanimoto=bad_threshold,
            )

    bad_tanimoto = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[
            {"source": "IK_T", "target": "IK_E"}
        ],
    )
    assert bad_tanimoto["pass"] is False
    assert (
        bad_tanimoto["counts_by_type"]["unresolved_edge_violation"]
        == 1
    )


def test_stage1_1_verify_all_split_pairs_are_checked_globally() -> None:
    records = [
        _gov_record("T_TRAIN", "train", pdbs=["1aaa"], smiles="CCO"),
        _gov_record("T_DEV", "dev", pdbs=["2bbb"], smiles="CCN"),
        _gov_record(
            "T_CAL", "calibration", pdbs=["3ccc"], smiles="CCC"
        ),
        _gov_record(
            "T_EVAL", "independent_eval", pdbs=["4ddd"], smiles="CCCl"
        ),
    ]
    result = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[],
    )
    assert result["pass"] is True
    assert result["split_pairs"] == [
        ["train", "dev"],
        ["train", "calibration"],
        ["train", "independent_eval"],
        ["dev", "calibration"],
        ["dev", "independent_eval"],
        ["calibration", "independent_eval"],
    ]
    assert result["counts_by_type"]["split_pairs_checked"] == 6

    records[3]["verified_pdb_ids"] = ["1AAA"]
    records[2]["ligand_inchikey"] = records[0]["ligand_inchikey"]
    violated = governance.verify_unified_split_independence(
        records,
        sequence_edges=[],
        site_edges=[],
        ligand_tanimoto_edges=[],
    )
    assert violated["pass"] is False
    split_names = ("train", "dev", "calibration", "independent_eval")
    for violation in violated["violations"]:
        if (
            violation["split_a"] in split_names
            and violation["split_b"] in split_names
        ):
            assert split_names.index(violation["split_a"]) <= (
                split_names.index(violation["split_b"])
            )


def test_stage1_1_g4_gate_contract_keys_and_dynamic_fail_closed() -> None:
    contract = _stage1_1_contract()
    gate_spec = contract["governance_functions"][
        "evaluate_g4_promotion_gate"
    ]["return"]
    inputs = _stage1_1_base_g4()
    passed = governance.evaluate_g4_promotion_gate(**inputs)
    assert (set(gate_spec) - {"failed_check_codes"}) <= set(passed)
    assert {
        "recomputed_unique_tier_a_eval_counts",
        "allowed_assay_keys",
        "official_min_eval_n_floor",
    } <= set(passed)
    assert passed["verdict"] == "PASS"
    assert passed["G4_TIER_A_STRICT_PASS"] is True
    assert passed["passed"] is True
    expected_checks = set(gate_spec["checks"]) | {
        "tier_a_eval_assays_valid",
        "min_eval_n_official_valid",
        "tier_a_eval_unique_groups_consistent",
    }
    expected_failed_codes = set(gate_spec["failed_check_codes"]) | {
        "tier_a_eval_assays_invalid",
        "min_eval_n_below_official_floor",
        "tier_a_eval_unique_groups_inconsistent",
    }
    assert set(passed["checks"]) == expected_checks
    assert passed["failed_checks"] == []
    assert passed["claim_flags"] == governance.CLAIM_FLAGS
    assert passed["tier_a_eval_counts"] == inputs["tier_a_eval_counts"]
    assert passed["tier_a_eval_counts"] is not inputs["tier_a_eval_counts"]

    failing_variants = [
        {"license_result": {"cleared": False, "rejected_leaked": 0}},
        {"license_result": {"cleared": True, "rejected_leaked": 1}},
        {"mmseqs_attestation": {"ok": False}},
        {"leakage_audit_result": {"executed": False}},
        {
            "leakage_audit_result": {
                "executed": True,
                "retained_violations": 1,
            }
        },
        {"unified_split_audit": {"pass": False, "violations": []}},
        {
            "unified_split_audit": {
                "pass": True,
                "violations": [{"type": "x"}],
            }
        },
        {"binding_site_coverage_status": "PARTIAL_3D_SITE_UNVERIFIED"},
        {"binding_site_coverage_status": "UNKNOWN"},
        {"tier_a_eval_counts": {"Kd": 199, "Ki": 199}},
        {"tier_a_eval_counts": {"IC50": 250}},
        {"tier_a_eval_counts": {}},
        {"tier_a_eval_counts": {"Kd": True, "Ki": 250}},
        {"min_eval_n": True},
        {"min_eval_n": -1},
        {"min_eval_n": 0},
    ]
    for update in failing_variants:
        variant = dict(inputs)
        variant.update(update)
        result = governance.evaluate_g4_promotion_gate(**variant)
        assert result["verdict"] == "BLOCKED"
        assert result["G4_TIER_A_STRICT"] == "BLOCKED"
        assert result["G4_TIER_A_STRICT_PASS"] is False
        assert result["passed"] is False
        assert result["failed_checks"]
        assert set(result["failed_checks"]) <= expected_failed_codes
        assert len(result["blocking_reasons"]) == len(
            result["failed_checks"]
        )
        assert set(result["checks"]) == expected_checks
        assert result["claim_flags"] == governance.CLAIM_FLAGS

    malformed = governance.evaluate_g4_promotion_gate(
        license_result=None,
        mmseqs_attestation=None,
        leakage_audit_result=None,
        unified_split_audit=None,
        binding_site_coverage_status=None,
        tier_a_eval_counts=None,
        min_eval_n=None,
    )
    assert malformed["verdict"] == "BLOCKED"
    assert set(malformed["failed_checks"]) == expected_failed_codes
    assert malformed["tier_a_eval_counts"] == {}
    assert malformed["max_tier_a_eval_count"] is None
    assert malformed["unified_split_violations_count"] is None


def test_stage1_1_g6_integrity_contract_keys_and_fail_closed_rules() -> None:
    contract = _stage1_1_contract()
    g6_spec = contract["governance_functions"][
        "evaluate_g6_evidence_integrity"
    ]["return"]
    expected_keys = set(g6_spec) | {
        "observed_status",
        "sealed_manifest_sha256_valid",
        "vault_verified",
    }
    evidence = _stage1_1_base_g6()
    result = governance.evaluate_g6_evidence_integrity(evidence)
    assert set(result) == expected_keys
    assert result["ok"] is True
    assert result["integrity_ok"] is True
    assert result["status"] == "BLOCKED"
    assert result["blocked"] is True
    assert result["lock_state"] == "LOCK1_NOT_SEALED_BLOCKED"
    assert result["runs"] == evidence["runs"]
    assert result["runs_verified"] is True
    assert result["claim_flags"] == evidence["claim_flags"]
    assert result["claim_flags_all_false"] is True
    assert result["locked_v1_exists"] is False
    for flag in CLAIM_FLAG_KEYS:
        assert result[flag] is False

    missing_runs = dict(evidence)
    del missing_runs["runs"]
    missing_result = governance.evaluate_g6_evidence_integrity(missing_runs)
    assert missing_result["runs"] == {
        "docking_runs_executed": "UNKNOWN",
        "model_inferences_executed": "UNKNOWN",
        "rmsd_evaluations_executed": "UNKNOWN",
    }
    assert missing_result["missing_runs_keys"] == [
        "docking_runs_executed",
        "model_inferences_executed",
        "rmsd_evaluations_executed",
    ]
    assert missing_result["runs_verified"] is False
    assert missing_result["status"] == "BLOCKED"
    assert "runs" in missing_result["missing_fields"]

    bad_bool_run = _stage1_1_base_g6()
    bad_bool_run["runs"] = {
        "docking_runs_executed": False,
        "model_inferences_executed": 0,
        "rmsd_evaluations_executed": 0,
    }
    bool_result = governance.evaluate_g6_evidence_integrity(bad_bool_run)
    assert bool_result["runs"]["docking_runs_executed"] == "UNKNOWN"
    assert bool_result["runs_verified"] is False
    assert bool_result["status"] == "BLOCKED"

    nonzero_result = governance.evaluate_g6_evidence_integrity(
        {
            **evidence,
            "runs": {
                "docking_runs_executed": 1,
                "model_inferences_executed": 0,
                "rmsd_evaluations_executed": 0,
            },
        }
    )
    assert nonzero_result["runs"]["docking_runs_executed"] == 1
    assert nonzero_result["runs_verified"] is False
    assert nonzero_result["status"] == "BLOCKED"

    empty_claim = governance.evaluate_g6_evidence_integrity(
        {**evidence, "claim_flags": {}}
    )
    assert empty_claim["claim_flags_all_false"] is False
    assert empty_claim["claim_flags_missing_keys"] == sorted(
        CLAIM_FLAG_KEYS
    )
    assert empty_claim["status"] == "BLOCKED"

    partial_claim = governance.evaluate_g6_evidence_integrity(
        {
            **evidence,
            "claim_flags": {
                "claim_safe": False,
                "calibrated": True,
                "scientifically_validated": 0,
            },
        }
    )
    assert partial_claim["claim_flags_all_false"] is False
    assert partial_claim["claim_flags_invalid_keys"] == [
        "calibrated",
        "scientifically_validated",
    ]
    assert "product_qualified" in partial_claim[
        "claim_flags_missing_keys"
    ]

    non_mapping = governance.evaluate_g6_evidence_integrity(None)
    assert non_mapping["missing_fields"] == [
        "claim_flags",
        "runs",
        "status",
        "vault",
    ]
    assert non_mapping["status"] == "BLOCKED"
    assert non_mapping["integrity_ok"] is False
    assert set(non_mapping) == expected_keys

    # Without lock_state=LOCK1_UNTOUCHED, manifest SHA, and physical vault verification -> BLOCKED (P0-02).
    unverified_sealed = governance.evaluate_g6_evidence_integrity(
        {
            **evidence,
            "status": "SEALED",
            "vault": {"locked_v1_exists": True},
        }
    )
    assert unverified_sealed["status"] == "BLOCKED"
    assert unverified_sealed["blocked"] is True

    # Only fully verified SEALED + LOCK1_UNTOUCHED + matching 64-hex SHA + structured vault_verification -> SEALED.
    sealed = governance.evaluate_g6_evidence_integrity(
        {
            **evidence,
            "status": "SEALED",
            "lock_state": "LOCK1_UNTOUCHED",
            "vault": {
                "locked_v1_exists": True,
                "sealed_r5_manifest_sha256": "a" * 64,
                "vault_dir": "/tmp/mock_locked_v1",
            },
        },
        vault_verification={
            "ok": True,
            "lock_state": "LOCK1_UNTOUCHED",
            "runs": {
                "docking_runs_executed": 0,
                "model_inferences_executed": 0,
                "rmsd_evaluations_executed": 0,
            },
            "manifest_path": "/tmp/mock_locked_v1/manifest.json",
            "manifest_sha256": "a" * 64,
            "vault_dir": "/tmp/mock_locked_v1",
            "files_checked": 150,
            "all_files_exist": True,
            "all_files_read_only": True,
            "all_sha256_match": True,
            **governance.CLAIM_FLAGS,
        },
    )
    assert sealed["locked_v1_exists"] is True
    assert sealed["status"] == "SEALED"
    assert sealed["blocked"] is False


def test_stage1_1_governance_and_core_import_without_torch_or_rdkit() -> None:
    code = (
        "import importlib.util, sys\n"
        "sys.modules['torch'] = None\n"
        "sys.modules['rdkit'] = None\n"
        f"bench = {str(ROOT / 'benchmarks' / 'docking_search_v2')!r}\n"
        "sys.path.insert(0, bench)\n"
        "import step11_sequence_alignment_core as core\n"
        "import step11_data_governance as gov\n"
        "assert core.SCHEMA_ID == "
        "'betelgeuze.step11_stage1_1_sequence_alignment_core/1.0.0'\n"
        "assert sys.modules.get('torch') is None\n"
        "assert sys.modules.get('rdkit') is None\n"
        "assert callable(gov.verify_unified_split_independence)\n"
        "assert callable(gov.evaluate_g4_promotion_gate)\n"
        "assert callable(gov.evaluate_g6_evidence_integrity)\n"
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
