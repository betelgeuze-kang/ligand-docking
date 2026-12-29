"""Stage 2.7.1 C3 identity / fixture / fail-closed unit tests (no real model)."""

from __future__ import annotations

import copy
import json
import sys
import types
from pathlib import Path

import pytest

from betelgeuze_app import c3_runtime_verification as c3

REPO_ROOT = Path(__file__).resolve().parents[2]
RECEPTOR = REPO_ROOT / "tests/fixtures/prepared_peptide_v1/asg_heavy.pdb"
LIGAND = REPO_ROOT / "tests/fixtures/prepared_peptide_v1/ethanol_explicit.sdf"


def _ancestry_evidence(is_ancestor: bool) -> dict[str, object]:
    return {
        "expected_commit": c3.EXPECTED_MERGED_MAIN_COMMIT,
        "head": "new-commit-on-top",
        "is_ancestor": is_ancestor,
        "expected_commit_is_ancestor_of_head": is_ancestor,
        "available": True,
        "returncode": 0 if is_ancestor else 1,
        "source": "unit_test_mock",
        "command": "git merge-base --is-ancestor <expected> HEAD",
        "error": None,
    }


def _write_valid_approval(path: Path) -> None:
    payload = {
        "schema_id": "betelgeuze.stage2_7_0.owner_c3_runtime_approval/1.0.0",
        "target_merged_main_commit": c3.EXPECTED_MERGED_MAIN_COMMIT,
        "authorized_scope": {
            "c3_installed_version_identity_check": True,
            "c3_one_shot_python_real_path_runtime_validation": True,
            "cpu_only_no_network_no_gpu": True,
            "allowlisted_non_lock1_toy_fixture": {
                "receptor_sha256": c3.ALLOWLISTED_FIXTURES["receptor"]["sha256"],
                "ligand_sha256": c3.ALLOWLISTED_FIXTURES["ligand"]["sha256"],
                "reference_ligand_or_rmsd_access": False,
                "overlap_with_opt_v22_227_101": 0,
                "overlap_with_4pci_2nj": 0,
            },
            "frozen_r4_weights_file": {
                "sha256": c3.EXPECTED_WEIGHTS_SHA256,
                "weights_frozen_no_retraining": True,
            },
        },
        "predecessor_owner_decision_record": {
            "sha256": c3.EXPECTED_OWNER_DECISION_SHA256,
        },
        "preserved_blocks_and_non_authorizations": {
            "G4": "BLOCKED",
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_verify_installed_version_identity_matches_merged_main() -> None:
    result = c3.verify_installed_version_identity(repo_root=REPO_ROOT)
    assert result["schema_id"] == c3.IDENTITY_SCHEMA_ID
    assert result["installed_version_identity_confirmed"] is True
    assert result["all_core_hashes_match"] is True
    assert result["reasons"] == []
    assert len(result["core_hashes"]) == 5
    assert all(item["matches"] is True for item in result["core_hashes"].values())
    assert result["git_head"]["expected_commit_is_ancestor_of_head"] is True
    assert result["main_merged"] is True
    assert result["main_merged_evidence"]["is_ancestor"] is True


def test_verify_installed_version_identity_allows_descendant_head() -> None:
    result = c3.verify_installed_version_identity(
        repo_root=REPO_ROOT,
        git_head="1111111111111111111111111111111111111111",
        git_ancestor=True,
    )
    assert result["installed_version_identity_confirmed"] is True
    assert result["git_head"]["head"] != c3.EXPECTED_MERGED_MAIN_COMMIT
    assert result["git_head"]["matches_expected_commit"] is False
    assert result["git_head"]["expected_commit_is_ancestor_of_head"] is True
    assert result["reasons"] == []


def test_verify_installed_version_identity_rejects_non_ancestor() -> None:
    result = c3.verify_installed_version_identity(
        repo_root=REPO_ROOT,
        git_head="2222222222222222222222222222222222222222",
        git_ancestor=False,
    )
    assert result["installed_version_identity_confirmed"] is False
    assert result["all_core_hashes_match"] is True
    assert result["git_head"]["expected_commit_is_ancestor_of_head"] is False
    assert result["main_merged"] is False
    assert any(reason.startswith("not_ancestor_or_git_unavailable:") for reason in result["reasons"])


def test_verify_installed_version_identity_fails_closed_on_hash_tamper(
    tmp_path: Path,
) -> None:
    result = c3.verify_installed_version_identity(
        repo_root=REPO_ROOT,
        expected_hashes={
            "betelgeuze_app/docking_pipeline.py": "0" * 64,
        },
        git_ancestor=True,
    )
    assert result["installed_version_identity_confirmed"] is False
    assert result["all_core_hashes_match"] is False
    assert any(reason.startswith("hash_mismatch:") for reason in result["reasons"])
    tampered = tmp_path / "tampered_candidate_reevaluation.py"
    tampered.write_text("# tampered copy\n", encoding="utf-8")
    result2 = c3.verify_installed_version_identity(
        repo_root=REPO_ROOT,
        core_path_overrides={
            "betelgeuze_app/candidate_reevaluation.py": tampered,
        },
        git_ancestor=True,
    )
    assert result2["installed_version_identity_confirmed"] is False
    assert any(reason.startswith("hash_mismatch:") for reason in result2["reasons"])


def test_validate_non_lock1_smoke_fixture_allowlist_and_blocked_paths(
    tmp_path: Path,
) -> None:
    allowed = c3.validate_non_lock1_smoke_fixture(
        RECEPTOR, LIGAND, repo_root=REPO_ROOT
    )
    assert allowed["accepted"] is True
    assert allowed["allowlist_matched"] is True
    assert allowed["verification_scope"] == (
        "allowlisted_toy_fixture_filename_and_sha256_match_only"
    )
    assert allowed["runtime_full_227_101_inventory_scan_performed"] is False
    assert allowed["declared_non_overlap_source"] == (
        "static_allowlist_and_owner_approval_record"
    )
    assert "overlap_with_opt_v22_227_101" not in allowed
    assert "overlap_with_4pci_2nj" not in allowed
    assert allowed["reference_ligand_or_rmsd_access"] is False
    assert allowed["receptor"]["sha256_matches"] is True
    assert allowed["ligand"]["sha256_matches"] is True

    dummy = tmp_path / "dummy.sdf"
    dummy.write_text("dummy\n", encoding="utf-8")
    for receptor_path, ligand_path in (
        (tmp_path / "4PCI.pdb", LIGAND),
        (RECEPTOR, tmp_path / "2NJ.sdf"),
        (tmp_path / "1abc.pdb", LIGAND),
        (tmp_path / "lock1_candidate.pdb", LIGAND),
        (tmp_path / "opt_v22_primary.pdb", LIGAND),
        (RECEPTOR, dummy),
        (tmp_path / "missing.pdb", LIGAND),
    ):
        with pytest.raises(ValueError, match=c3.FIXTURE_GUARD_ERROR):
            c3.validate_non_lock1_smoke_fixture(receptor_path, ligand_path)

    tampered_name = tmp_path / "asg_heavy.pdb"
    tampered_name.write_bytes(RECEPTOR.read_bytes() + b"\nREMARK tampered\n")
    with pytest.raises(ValueError, match=c3.FIXTURE_GUARD_ERROR):
        c3.validate_non_lock1_smoke_fixture(tampered_name, LIGAND)

    tampered_ligand = tmp_path / "ethanol_explicit.sdf"
    tampered_ligand.write_bytes(LIGAND.read_bytes() + b"\n")
    with pytest.raises(ValueError, match=c3.FIXTURE_GUARD_ERROR):
        c3.validate_non_lock1_smoke_fixture(RECEPTOR, tampered_ligand)


def test_validate_owner_approval_explicit_path_valid_and_invalid(
    tmp_path: Path,
) -> None:
    valid_path = tmp_path / "approval.json"
    _write_valid_approval(valid_path)
    loaded = c3._load_owner_approval(approval_path=valid_path)
    assert loaded["valid"] is True
    assert loaded["approval_sha256"] == c3._sha256_file(valid_path)
    assert loaded["owner_decision_sha256"] == c3.EXPECTED_OWNER_DECISION_SHA256

    invalid_path = tmp_path / "invalid.json"
    invalid_path.write_text("{\"schema_id\": \"wrong\"}", encoding="utf-8")
    with pytest.raises(ValueError, match="c3_owner_approval_invalid"):
        c3._load_owner_approval(approval_path=invalid_path)
    with pytest.raises(ValueError, match="c3_owner_approval_missing"):
        c3._load_owner_approval(approval_path=None)


def test_default_run_is_fail_closed_without_real_path_calls(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[str] = []

    def spy_run_real_path_cases(**kwargs: object) -> dict[str, object]:
        calls.append("called")
        raise AssertionError("real path must not be called by default")

    monkeypatch.setattr(c3, "_run_real_path_cases", spy_run_real_path_cases)
    result = c3.run_c3_python_real_path_verification(tmp_dir=tmp_path)
    assert calls == []
    assert result["status"] == "FAIL"
    assert result["failure_reason"] == (
        "c3_real_path_execution_not_explicitly_authorized"
    )
    assert result["real_path_executed"] is False
    assert result["installed_version_identity_confirmed"] is True
    assert result["real_runtime_verified"] is False
    assert result["c3_satisfied"] is False
    assert result["G4"] == "BLOCKED"
    assert result["R4.1"] == "BLOCKED"
    assert result["claim_flags"] == {
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }
    assert result["authorized_independent_evaluation_units"] == 0


def test_approval_none_or_invalid_blocks_before_real_path_calls(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[str] = []

    def spy_run_real_path_cases(**kwargs: object) -> dict[str, object]:
        calls.append("called")
        return {"status": "PASS", "real_runtime_verified": True}

    monkeypatch.setattr(c3, "_run_real_path_cases", spy_run_real_path_cases)

    none_result = c3.run_c3_python_real_path_verification(
        allow_real_path_execution=True,
        approval_path=None,
        tmp_dir=tmp_path,
    )
    assert none_result["status"] == "FAIL"
    assert none_result["failure_reason"] == "c3_owner_approval_missing"
    assert none_result["real_path_executed"] is False

    invalid_path = tmp_path / "invalid_approval.json"
    invalid_path.write_text("{\"schema_id\": \"invalid\"}", encoding="utf-8")
    invalid_result = c3.run_c3_python_real_path_verification(
        allow_real_path_execution=True,
        approval_path=invalid_path,
        tmp_dir=tmp_path,
    )
    assert invalid_result["status"] == "FAIL"
    assert invalid_result["failure_reason"] == "c3_owner_approval_invalid"
    assert invalid_result["real_path_executed"] is False
    assert calls == []


def test_identity_mismatch_blocks_before_real_path_cases_exactly_once_zero(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[str] = []

    def spy_run_real_path_cases(**kwargs: object) -> dict[str, object]:
        calls.append("called")
        raise AssertionError("real path must not be called on identity mismatch")

    fake_identity = {
        "schema_id": c3.IDENTITY_SCHEMA_ID,
        "installed_version_identity_confirmed": False,
        "all_core_hashes_match": False,
        "core_hashes": {},
        "reasons": ["hash_mismatch:betelgeuze_app/docking_pipeline.py"],
        "main_merged": False,
        "main_merged_evidence": _ancestry_evidence(False),
    }
    monkeypatch.setattr(c3, "_run_real_path_cases", spy_run_real_path_cases)
    monkeypatch.setattr(
        c3, "verify_installed_version_identity", lambda **kwargs: fake_identity
    )
    result = c3.run_c3_python_real_path_verification(
        allow_real_path_execution=True,
        approval_path=tmp_path / "not_even_read.json",
        tmp_dir=tmp_path,
    )
    assert calls == []
    assert result["status"] == "FAIL"
    assert result["failure_reason"] == (
        "installed_version_identity_mismatch_blocked_before_real_path"
    )
    assert result["installed_version_identity_confirmed"] is False
    assert result["real_runtime_verified"] is False
    assert result["c3_satisfied"] is False
    assert result["real_path_executed"] is False
    assert result["main_merged"] is False
    assert result["main_merged_evidence"]["is_ancestor"] is False
    assert result["G4"] == "BLOCKED"
    assert result["G6"] == "BLOCKED"
    assert result["R4.1"] == "BLOCKED"
    assert result["G_POSE_DIAG"] is False
    assert result["lock1_sealing_allowed"] is False
    assert result["locked_v1_exists"] is False
    assert result["vault_sealed"] is False
    assert result["real_execution_authorized"] is False
    assert result["authorized_independent_evaluation_units"] == 0
    assert all(v is False for v in result["claim_flags"].values())


@pytest.mark.parametrize("is_ancestor", [True, False])
def test_main_merged_is_derived_dynamically_from_evidence(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    is_ancestor: bool,
) -> None:
    evidence = _ancestry_evidence(is_ancestor)
    fake_identity = {
        "schema_id": c3.IDENTITY_SCHEMA_ID,
        "installed_version_identity_confirmed": True,
        "all_core_hashes_match": True,
        "core_hashes": {},
        "reasons": [],
        "main_merged": is_ancestor,
        "main_merged_evidence": evidence,
    }
    fake_approval = {
        "valid": True,
        "approval_path": str(tmp_path / "approval.json"),
        "approval_sha256": "a" * 64,
        "owner_decision_sha256": c3.EXPECTED_OWNER_DECISION_SHA256,
    }
    fake_fixture = {
        "accepted": True,
        "allowlist_matched": True,
        "verification_scope": (
            "allowlisted_toy_fixture_filename_and_sha256_match_only"
        ),
        "runtime_full_227_101_inventory_scan_performed": False,
        "declared_non_overlap_source": (
            "static_allowlist_and_owner_approval_record"
        ),
    }
    calls: list[dict[str, object]] = []

    def fake_run_real_path_cases(**kwargs: object) -> dict[str, object]:
        calls.append(dict(kwargs))
        return {
            "status": "PASS",
            "real_runtime_verified": True,
            "python_opt_in_real_path": {
                "r4_pool_valid_candidates": 4,
                "layer_a_count": 4,
            },
            "mock_marker": "preserved",
        }

    monkeypatch.setattr(
        c3, "verify_installed_version_identity", lambda **kwargs: fake_identity
    )
    monkeypatch.setattr(c3, "_load_owner_approval", lambda **kwargs: fake_approval)
    monkeypatch.setattr(
        c3,
        "validate_non_lock1_smoke_fixture",
        lambda *a, **kwargs: fake_fixture,
    )
    monkeypatch.setattr(c3, "_run_real_path_cases", fake_run_real_path_cases)
    result = c3.run_c3_python_real_path_verification(
        allow_real_path_execution=True,
        approval_path=tmp_path / "approval.json",
        tmp_dir=tmp_path,
    )
    assert len(calls) == 1
    assert result["status"] == ("PASS" if is_ancestor else "FAIL")
    assert result["main_merged"] is is_ancestor
    assert result["main_merged_evidence"]["is_ancestor"] is is_ancestor
    assert result["installed_version_identity_confirmed"] is True
    assert result["real_runtime_verified"] is True
    assert result["c3_satisfied"] is is_ancestor
    assert result["real_path_executed"] is True
    assert result["schema_id"] == c3.SCHEMA_ID
    assert result["stage"] == "2.7.0_wave1"
    assert result["created_by"] == "central_s270_wave1"
    assert result["mock_marker"] == "preserved"
    assert result["owner_approval"]["valid"] is True
    assert result["fixture_guard"]["accepted"] is True
    assert result["G4"] == "BLOCKED"
    assert result["G6"] == "BLOCKED"
    assert result["R4.1"] == "BLOCKED"
    assert result["G_POSE_DIAG"] is False
    assert result["lock1_sealing_allowed"] is False
    assert result["locked_v1_exists"] is False
    assert result["vault_sealed"] is False
    assert result["real_execution_authorized"] is False
    assert result["authorized_independent_evaluation_units"] == 0
    assert result["R4_1_retraining_and_affinity_claims"] == (
        "PERMANENTLY_BLOCKED"
    )
    assert all(v is False for v in result["claim_flags"].values())


def test_no_real_pipeline_or_r4_weight_loading_in_guard_paths(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import betelgeuze_app.docking_pipeline as dp

    calls: list[str] = []

    def forbid(*args: object, **kwargs: object) -> object:
        calls.append("forbidden")
        raise AssertionError("real pipeline / R4 weight loading must not be called")

    monkeypatch.setattr(dp, "run_docking_pipeline", forbid)
    monkeypatch.setattr(dp, "_load_r4_rescorer_runtime", forbid)
    monkeypatch.setattr(
        c3, "_run_real_path_cases", lambda **kwargs: (_ for _ in ()).throw(AssertionError("no real path"))
    )
    default_result = c3.run_c3_python_real_path_verification(tmp_dir=tmp_path)
    missing_result = c3.run_c3_python_real_path_verification(
        allow_real_path_execution=True,
        approval_path=None,
        tmp_dir=tmp_path,
    )
    assert calls == []
    assert default_result["status"] == "FAIL"
    assert missing_result["status"] == "FAIL"


def test_cli_requires_explicit_execute_and_approval_flags(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[str] = []

    def spy_run_real_path_cases(**kwargs: object) -> dict[str, object]:
        calls.append("called")
        raise AssertionError("CLI guard must not execute real path")

    monkeypatch.setattr(c3, "_run_real_path_cases", spy_run_real_path_cases)

    no_flag_out = tmp_path / "no_flag.json"
    rc1 = c3.main(["--out", str(no_flag_out)])
    assert rc1 == 1
    assert calls == []
    data1 = json.loads(no_flag_out.read_text(encoding="utf-8"))
    assert data1["status"] == "FAIL"
    assert data1["failure_reason"] == (
        "c3_real_path_execution_not_explicitly_authorized"
    )
    assert data1["real_path_executed"] is False

    no_approval_out = tmp_path / "no_approval.json"
    rc2 = c3.main(
        ["--execute-real-path", "--out", str(no_approval_out)]
    )
    assert rc2 == 1
    assert calls == []
    data2 = json.loads(no_approval_out.read_text(encoding="utf-8"))
    assert data2["status"] == "FAIL"
    assert data2["failure_reason"] == "c3_owner_approval_missing"
    assert data2["real_path_executed"] is False


def test_resolve_docking_execution_seed_real_and_fake_modules() -> None:
    import betelgeuze_app.docking_pipeline as dp

    assert type(dp.SEARCH_SEED) is int
    assert dp.SEARCH_SEED == 7
    assert c3._resolve_docking_execution_seed(dp) == dp.SEARCH_SEED
    fake = types.SimpleNamespace(SEARCH_SEED=123)
    assert c3._resolve_docking_execution_seed(fake) == 123
    assert c3.build_c3_runtime_verification_context(fake)["seed"] == 123
    assert c3._resolve_docking_execution_seed({"SEARCH_SEED": 321}) == 321
    for bad_module in (
        types.SimpleNamespace(),
        types.SimpleNamespace(SEARCH_SEED=True),
        types.SimpleNamespace(SEARCH_SEED=False),
        types.SimpleNamespace(SEARCH_SEED=7.0),
        types.SimpleNamespace(SEARCH_SEED="7"),
        types.SimpleNamespace(SEARCH_SEED=None),
        {},
    ):
        with pytest.raises(ValueError, match="SEARCH_SEED"):
            c3._resolve_docking_execution_seed(bad_module)


def test_run_real_path_cases_context_seed_matches_dp_search_seed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import betelgeuze_app.docking_pipeline as real_dp

    def forbid(*args: object, **kwargs: object) -> object:
        raise AssertionError("real pipeline / weight loading must not run")

    monkeypatch.setattr(real_dp, "run_docking_pipeline", forbid)
    monkeypatch.setattr(real_dp, "_load_r4_rescorer_runtime", forbid)
    fake_dp = types.ModuleType("betelgeuze_app.docking_pipeline")
    fake_dp.SEARCH_SEED = 7
    monkeypatch.setitem(sys.modules, "betelgeuze_app.docking_pipeline", fake_dp)
    captured: list[dict[str, object]] = []

    def fake_call_real_pipeline(
        dp_module: object,
        receptor: object,
        ligand: object,
        out_dir: object,
        **kwargs: object,
    ) -> tuple[dict[str, object] | None, dict[str, object] | None]:
        captured.append(copy.deepcopy(kwargs))
        if kwargs.get("candidate_reevaluation_two_layer_logging") is True:
            raise RuntimeError("STOP_AFTER_CONTEXT_CAPTURE")
        return {"status": "failed", "error": "simulated"}, None

    monkeypatch.setattr(c3, "_call_real_pipeline", fake_call_real_pipeline)
    with pytest.raises(RuntimeError, match="STOP_AFTER_CONTEXT_CAPTURE"):
        c3._run_real_path_cases(
            root=tmp_path,
            identity={"installed_version_identity_confirmed": True},
            approval={},
            fixture_guard={"accepted": True},
            receptor=tmp_path / "receptor.pdb",
            ligand=tmp_path / "ligand.sdf",
            temp_root=tmp_path,
            receipt_path=None,
        )
    assert len(captured) == 2
    context = captured[1]["candidate_reevaluation_logging_context"]
    assert context["seed"] == 7
    assert context["run_id"] == "stage270_c3_real_smoke"
    assert context["target_id"] == "TOY_ASG_ETHANOL_NON_LOCK1"
    assert context["cluster_id"] == "TOY_CLUSTER_NON_LOCK1"
    legacy_seed = int("2026" + "01" + "01")
    assert context["seed"] != legacy_seed
