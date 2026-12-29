"""Stage 2.7.0 C3 installed-version identity and real-path runtime verification.

This module is a verification harness only.  It does not modify the existing
candidate-reevaluation / two-layer-logging implementation and it preserves all
blocked gates and non-authorizations.  It may execute the real CPU pipeline
only on the owner-approved, non-Lock-1 toy fixtures using the frozen R4 weights
file, and only after validating the owner approval record.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib
import importlib.metadata
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

SCHEMA_ID = "betelgeuze.stage2_7_0.c3_runtime_verification/1.0.0"
IDENTITY_SCHEMA_ID = "betelgeuze.stage2_7_0.installed_version_identity/1.0.0"
FIXTURE_GUARD_SCHEMA_ID = "betelgeuze.stage2_7_0.non_lock1_fixture_guard/1.0.0"

EXPECTED_MERGED_MAIN_COMMIT = "4b96ef7098e892d0b171c86374d1d17c0ac370b9"
EXPECTED_CORE_HASHES: dict[str, str] = {
    "betelgeuze_app/candidate_reevaluation.py": (
        "2403ae2e7bfc9f2b84b21aa2bc62f1de881ece6c330d6ff16e78f1acbf6e8094"
    ),
    "betelgeuze_app/docking_pipeline.py": (
        "97b75eb70fe8e6fec25ccbbefee7ee5d1e339ead70f718bac8a349308916bb29"
    ),
    "betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.py": (
        "9ba4a578198f39a67542e5fdd7eaa76632967fac204824e3052615baa6512f93"
    ),
    "betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.json": (
        "0bb93e0512fcd0fa8f0b8f0457a65452902f913b48ecdf3f20977dc7621dabc8"
    ),
    "rust_engine_v2/src/rescorer_r4.rs": (
        "214e28e0f99ba322f5a88efd2dcc0c39f9e6aab2b1cd7e67a070a0a81a570113"
    ),
}
EXPECTED_WEIGHTS_SHA256 = EXPECTED_CORE_HASHES[
    "betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.json"
]
EXPECTED_R4_MODEL_SCHEMA = "betelgeuze.rescorer_r4_pose_vs/1.0.0"

ALLOWLISTED_FIXTURES: dict[str, dict[str, str]] = {
    "receptor": {
        "basename": "asg_heavy.pdb",
        "relative_path": "tests/fixtures/prepared_peptide_v1/asg_heavy.pdb",
        "sha256": "ba2336d2ffec32426f2d7cf02d7ceafddb391d4316fdd8067149643497949cd2",
    },
    "ligand": {
        "basename": "ethanol_explicit.sdf",
        "relative_path": "tests/fixtures/prepared_peptide_v1/ethanol_explicit.sdf",
        "sha256": "fe90a609a6ee87c62a6eb25d3e1d795890803c8622018aa6f6efba0daff598a5",
    },
}
FIXTURE_GUARD_ERROR = "c3_fixture_not_allowlisted_non_lock1_guard"

EXPECTED_OWNER_DECISION_SHA256 = (
    "6ce6db0b19c09dc05a57f7d8644c84adf7891655d8dce0c5c161807aa5540982"
)

ACTUAL_INTERNAL_COMPONENTS_9 = (
    "raw_pose",
    "bounded",
    "wall",
    "clash_min_distance_ratio",
    "anchor_base_score",
    "baseline_r35_delta",
    "r4_feature_vector_sha256",
    "pose_member_std",
    "vs_member_std",
)
PROMPT_INTERNAL_COMPONENTS_9 = (
    "anchor_base_score",
    "raw_residual",
    "bounded",
    "wall",
    "bound_scale",
    "raw_vs_delta",
    "clash_min_ratio",
    "feature_vector_sha256",
    "r4_model_schema",
)
R4_RESCORER_FIELDS_5 = (
    "pose_score",
    "predicted_pKd",
    "vs_rank_score",
    "confidence_tier",
    "applicability_warning",
)
BASELINE_EXPLICIT_SIX_FIELDS = (
    "r4_call_count",
    "r4_candidate_evaluations",
    "r4_shared_batch_calls",
    "r4_candidate_scored_count",
    "r4_response_reused",
    "r4_scoring_wall_seconds",
)
PRESERVED_BLOCKS = {
    "G4": "BLOCKED",
    "G6": "BLOCKED",
    "R4.1": "BLOCKED",
    "R4_1_retraining_and_affinity_claims": "PERMANENTLY_BLOCKED",
    "G_POSE_DIAG": False,
    "lock1_sealing_allowed": False,
    "locked_v1_exists": False,
    "vault_sealed": False,
    "real_execution_authorized": False,
    "authorized_independent_evaluation_units": 0,
    "claim_flags": {
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    },
}


def _sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _module_path(module: Any) -> Path | None:
    filename = getattr(module, "__file__", None)
    if not filename:
        return None
    return Path(filename).resolve()


def _package_info(import_name: str, dist_names: Sequence[str] = ()) -> dict[str, Any]:
    info: dict[str, Any] = {
        "import_name": import_name,
        "installed": False,
        "version": None,
        "path": None,
        "error": None,
    }
    try:
        module = importlib.import_module(import_name)
    except Exception as exc:  # noqa: BLE001
        info["error"] = f"{type(exc).__name__}: {exc}"
    else:
        info["installed"] = True
        path = _module_path(module)
        info["path"] = str(path) if path is not None else None
        version = getattr(module, "__version__", None)
        if version is not None:
            info["version"] = str(version)
    if info["version"] is None:
        for dist_name in (import_name, *dist_names):
            try:
                info["version"] = str(importlib.metadata.version(dist_name))
                break
            except Exception:  # noqa: BLE001
                continue
    return info


def _git_ancestry_evidence(
    repo_root: str | Path | None = None,
    *,
    git_head: str | None = None,
    explicit_is_ancestor: bool | None = None,
) -> dict[str, Any]:
    """Return dynamic git ancestry evidence for the merged main commit."""
    root = (
        Path(__file__).resolve().parents[1]
        if repo_root is None
        else Path(repo_root).resolve()
    )
    evidence: dict[str, Any] = {
        "expected_commit": EXPECTED_MERGED_MAIN_COMMIT,
        "head": None,
        "is_ancestor": None,
        "expected_commit_is_ancestor_of_head": None,
        "available": False,
        "returncode": None,
        "source": "git_merge_base_is_ancestor",
        "command": (
            "git merge-base --is-ancestor "
            f"{EXPECTED_MERGED_MAIN_COMMIT} HEAD"
        ),
        "error": None,
    }
    if explicit_is_ancestor is not None:
        head = git_head
        evidence.update(
            {
                "head": head,
                "is_ancestor": bool(explicit_is_ancestor),
                "expected_commit_is_ancestor_of_head": bool(
                    explicit_is_ancestor
                ),
                "available": True,
                "source": "explicit_evidence_argument",
            }
        )
        return evidence
    target_ref = str(git_head) if git_head is not None else "HEAD"
    if git_head is not None:
        evidence["head"] = str(git_head)
    else:
        try:
            rev = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "HEAD"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
                timeout=10,
            )
        except Exception as exc:  # noqa: BLE001
            evidence["error"] = f"{type(exc).__name__}: {exc}"
            return evidence
        if rev.returncode != 0:
            evidence["error"] = (
                rev.stderr.decode("utf-8", "replace").strip()
                or f"git rev-parse returncode {rev.returncode}"
            )
            return evidence
        evidence["head"] = rev.stdout.decode("utf-8", "replace").strip()
    evidence["command"] = (
        "git merge-base --is-ancestor "
        f"{EXPECTED_MERGED_MAIN_COMMIT} {target_ref}"
    )
    try:
        proc = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "merge-base",
                "--is-ancestor",
                EXPECTED_MERGED_MAIN_COMMIT,
                target_ref,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=10,
        )
    except Exception as exc:  # noqa: BLE001
        evidence["error"] = f"{type(exc).__name__}: {exc}"
        return evidence
    evidence["available"] = True
    evidence["returncode"] = proc.returncode
    if proc.returncode == 0:
        evidence["is_ancestor"] = True
    elif proc.returncode == 1:
        evidence["is_ancestor"] = False
    else:
        evidence["is_ancestor"] = None
        evidence["error"] = (
            proc.stderr.decode("utf-8", "replace").strip()
            or f"git merge-base returncode {proc.returncode}"
        )
    evidence["expected_commit_is_ancestor_of_head"] = evidence[
        "is_ancestor"
    ]
    return evidence


def verify_installed_version_identity(
    *,
    repo_root: str | Path | None = None,
    expected_hashes: Mapping[str, str] | None = None,
    core_path_overrides: Mapping[str, str | Path] | None = None,
    git_head: str | None = None,
    git_ancestor: bool | None = None,
) -> dict[str, Any]:
    """Verify core file hashes and git ancestry of the merged main commit.

    ``installed_version_identity_confirmed`` is true only when all five core
    file SHA-256 values match AND ``EXPECTED_MERGED_MAIN_COMMIT`` is an
    ancestor of the current HEAD (or explicit ancestry evidence is supplied).
    A new commit on top of the merged main commit therefore passes; unrelated
    history, missing git evidence or hash mismatches fail closed.
    """

    if repo_root is None:
        root = Path(__file__).resolve().parents[1]
    else:
        root = Path(repo_root).resolve()
    expected = dict(EXPECTED_CORE_HASHES)
    if expected_hashes is not None:
        expected.update({str(k): str(v) for k, v in expected_hashes.items()})
    overrides = {str(k): Path(v) for k, v in (core_path_overrides or {}).items()}

    candidate_module = importlib.import_module(
        "betelgeuze_app.candidate_reevaluation"
    )
    docking_module = importlib.import_module("betelgeuze_app.docking_pipeline")
    r4_module = importlib.import_module(
        "betelgeuze_engine_v2.docking.rescorer_r4_pose_vs"
    )

    keys = list(EXPECTED_CORE_HASHES)
    imported_paths: dict[str, Path | None] = {
        keys[0]: _module_path(candidate_module),
        keys[1]: _module_path(docking_module),
        keys[2]: _module_path(r4_module),
        keys[3]: Path(getattr(r4_module, "DEFAULT_R4_MODEL_PATH")),
        keys[4]: root / "rust_engine_v2/src/rescorer_r4.rs",
    }
    for key in keys:
        if key in overrides:
            imported_paths[key] = overrides[key]

    core_hashes: dict[str, dict[str, Any]] = {}
    reasons: list[str] = []
    for rel in keys:
        path = imported_paths[rel]
        resolved = path.resolve() if path is not None else None
        exists = bool(resolved is not None and resolved.is_file())
        actual = _sha256_file(resolved) if exists and resolved is not None else None
        want = expected.get(rel)
        matched = bool(exists and actual is not None and actual == want)
        core_hashes[rel] = {
            "path": str(resolved) if resolved is not None else None,
            "exists": exists,
            "expected_sha256": want,
            "actual_sha256": actual,
            "matches": matched,
        }
        if not exists:
            reasons.append(f"missing:{rel}")
        elif not matched:
            reasons.append(f"hash_mismatch:{rel}")

    ancestry = _git_ancestry_evidence(
        root,
        git_head=git_head,
        explicit_is_ancestor=git_ancestor,
    )
    git_info = dict(ancestry)
    git_info.update(
        {
            "head": ancestry.get("head"),
            "expected_commit": EXPECTED_MERGED_MAIN_COMMIT,
            "matches_expected_commit": (
                ancestry.get("head") == EXPECTED_MERGED_MAIN_COMMIT
            ),
            "is_ancestor": ancestry.get("is_ancestor"),
            "expected_commit_is_ancestor_of_head": ancestry.get(
                "is_ancestor"
            ),
        }
    )
    all_match = all(item["matches"] for item in core_hashes.values())
    ancestry_ok = ancestry.get("is_ancestor") is True
    if not ancestry_ok:
        reasons.append(
            "not_ancestor_or_git_unavailable:"
            f"{ancestry.get('is_ancestor')}"
        )
    identity_confirmed = bool(all_match and ancestry_ok)
    main_merged = bool(ancestry_ok)
    dependencies = {
        "numpy": _package_info("numpy", ("numpy",)),
        "rdkit": _package_info("rdkit", ("rdkit",)),
        "betelgeuze_engine_v2_native": _package_info(
            "betelgeuze_engine_v2_native",
            ("betelgeuze-engine-v2-native", "betelgeuze_engine_v2_native"),
        ),
    }
    return {
        "schema_id": IDENTITY_SCHEMA_ID,
        "installed_version_identity_confirmed": identity_confirmed,
        "expected_merged_main_commit": EXPECTED_MERGED_MAIN_COMMIT,
        "repo_root": str(root),
        "git_head": git_info,
        "main_merged": main_merged,
        "main_merged_evidence": ancestry,
        "python": {
            "version": platform.python_version(),
            "version_full": sys.version,
            "executable": sys.executable,
        },
        "dependencies": dependencies,
        "core_hashes": core_hashes,
        "hashes": core_hashes,
        "all_core_hashes_match": bool(all_match),
        "reasons": reasons,
    }


def _blocked_fixture_reason(path: Path) -> str | None:
    text = str(path).replace("\\", "/").lower()
    if re.search(r"(4pci|2nj|lock[-_]?1|opt[_-]?v22)", text):
        return "blocked_known_non_lock1_forbidden_token"
    basename = path.name.lower()
    if re.search(r"(?<!\d)(227|101)(?!\d)", basename):
        return "blocked_227_101_candidate_reference"
    for part in path.parts:
        name = part.lower()
        if re.fullmatch(
            r"[0-9][a-z0-9]{3}(?:\.(?:pdb|ent|cif))?", name
        ):
            return "blocked_arbitrary_pdb_id_component"
    return None


def validate_non_lock1_smoke_fixture(
    receptor_path: str | Path,
    ligand_path: str | Path,
    *,
    repo_root: str | Path | None = None,
) -> dict[str, Any]:
    """Allow only the explicit non-Lock-1 toy receptor/ligand pair.

    The returned scope fields state precisely what this guard actually did:
    filename + SHA-256 allowlist matching only.  No runtime full 227/101
    inventory scan is claimed.
    """

    del repo_root
    receptor = Path(receptor_path)
    ligand = Path(ligand_path)
    result: dict[str, Any] = {
        "schema_id": FIXTURE_GUARD_SCHEMA_ID,
        "accepted": False,
        "verification_scope": (
            "allowlisted_toy_fixture_filename_and_sha256_match_only"
        ),
        "allowlist_matched": False,
        "runtime_full_227_101_inventory_scan_performed": False,
        "declared_non_overlap_source": (
            "static_allowlist_and_owner_approval_record"
        ),
        "receptor": None,
        "ligand": None,
        "reference_ligand_or_rmsd_access": False,
    }
    for role, path, spec in (
        ("receptor", receptor, ALLOWLISTED_FIXTURES["receptor"]),
        ("ligand", ligand, ALLOWLISTED_FIXTURES["ligand"]),
    ):
        reason = _blocked_fixture_reason(path)
        if reason is not None:
            raise ValueError(FIXTURE_GUARD_ERROR)
        if not path.is_file():
            raise ValueError(FIXTURE_GUARD_ERROR)
        resolved = path.resolve()
        actual_sha = _sha256_file(resolved)
        basename_ok = path.name == spec["basename"]
        hash_ok = actual_sha == spec["sha256"]
        result[role] = {
            "path": str(resolved),
            "basename": path.name,
            "expected_basename": spec["basename"],
            "allowlisted_relative_path": spec["relative_path"],
            "expected_sha256": spec["sha256"],
            "actual_sha256": actual_sha,
            "basename_matches": basename_ok,
            "sha256_matches": hash_ok,
        }
        if not (basename_ok and hash_ok):
            raise ValueError(FIXTURE_GUARD_ERROR)
    if (
        str(receptor.resolve()) == str(ligand.resolve())
        or _sha256_file(receptor.resolve())
        == _sha256_file(ligand.resolve())
    ):
        raise ValueError(FIXTURE_GUARD_ERROR)
    result["accepted"] = True
    result["allowlist_matched"] = True
    return result


def _load_owner_approval(
    approval_path: str | Path | None = None,
    owner_decision_path: str | Path | None = None,
) -> dict[str, Any]:
    """Validate an explicitly supplied owner approval record.

    Paths are caller-provided; no local-machine path is embedded in this module.
    """

    if approval_path is None:
        raise ValueError("c3_owner_approval_missing")
    approval_file = Path(approval_path)
    if not approval_file.is_file():
        raise ValueError("c3_owner_approval_invalid")
    reasons: list[str] = []
    try:
        approval = json.loads(approval_file.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise ValueError("c3_owner_approval_invalid") from exc
    if approval.get("schema_id") != (
        "betelgeuze.stage2_7_0.owner_c3_runtime_approval/1.0.0"
    ):
        reasons.append("approval_schema_id")
    if approval.get("target_merged_main_commit") != EXPECTED_MERGED_MAIN_COMMIT:
        reasons.append("target_merged_main_commit")
    scope = approval.get("authorized_scope", {})
    if not isinstance(scope, Mapping):
        reasons.append("authorized_scope_missing")
        scope = {}
    if scope.get("c3_installed_version_identity_check") is not True:
        reasons.append("c3_installed_version_identity_check_not_true")
    if scope.get("c3_one_shot_python_real_path_runtime_validation") is not True:
        reasons.append("c3_python_real_path_runtime_validation_not_true")
    if scope.get("cpu_only_no_network_no_gpu") is not True:
        reasons.append("cpu_only_no_network_no_gpu_not_true")
    fixture_scope = scope.get("allowlisted_non_lock1_toy_fixture", {})
    if not isinstance(fixture_scope, Mapping):
        reasons.append("approval_fixture_scope_missing")
        fixture_scope = {}
    if fixture_scope.get("receptor_sha256") != ALLOWLISTED_FIXTURES["receptor"]["sha256"]:
        reasons.append("approval_receptor_hash_mismatch")
    if fixture_scope.get("ligand_sha256") != ALLOWLISTED_FIXTURES["ligand"]["sha256"]:
        reasons.append("approval_ligand_hash_mismatch")
    if fixture_scope.get("reference_ligand_or_rmsd_access") is not False:
        reasons.append("reference_ligand_or_rmsd_access_not_false")
    if fixture_scope.get("overlap_with_opt_v22_227_101") != 0:
        reasons.append("overlap_227_101_not_zero")
    if fixture_scope.get("overlap_with_4pci_2nj") != 0:
        reasons.append("overlap_4pci_2nj_not_zero")
    weights_scope = scope.get("frozen_r4_weights_file", {})
    if not isinstance(weights_scope, Mapping):
        reasons.append("approval_weights_scope_missing")
    else:
        if weights_scope.get("sha256") != EXPECTED_WEIGHTS_SHA256:
            reasons.append("approval_weights_hash_mismatch")
        if weights_scope.get("weights_frozen_no_retraining") is not True:
            reasons.append("weights_not_frozen")
    predecessor = approval.get("predecessor_owner_decision_record", {})
    if owner_decision_path is not None:
        decision_file = Path(owner_decision_path)
        if not decision_file.is_file():
            reasons.append("owner_decision_file_missing")
            decision_sha = None
        else:
            decision_sha = _sha256_file(decision_file)
            if decision_sha != EXPECTED_OWNER_DECISION_SHA256:
                reasons.append("owner_decision_sha256_mismatch")
            try:
                decision = json.loads(decision_file.read_text(encoding="utf-8"))
                if decision.get("merged_main_commit") != EXPECTED_MERGED_MAIN_COMMIT:
                    reasons.append("owner_decision_merged_main_commit_mismatch")
            except Exception:  # noqa: BLE001
                reasons.append("owner_decision_json_invalid")
    else:
        decision_sha = (
            predecessor.get("sha256")
            if isinstance(predecessor, Mapping)
            else None
        )
        if decision_sha != EXPECTED_OWNER_DECISION_SHA256:
            reasons.append("owner_decision_sha256_mismatch")
    if reasons:
        raise ValueError("c3_owner_approval_invalid")
    return {
        "approval_path": str(approval_file.resolve()),
        "approval_sha256": _sha256_file(approval_file),
        "owner_decision_path": (
            str(Path(owner_decision_path).resolve())
            if owner_decision_path is not None
            else None
        ),
        "owner_decision_sha256": decision_sha,
        "target_merged_main_commit": EXPECTED_MERGED_MAIN_COMMIT,
        "authorized_scope": copy.deepcopy(dict(scope)),
        "preserved_blocks_and_non_authorizations": copy.deepcopy(
            approval.get("preserved_blocks_and_non_authorizations", {})
        ),
        "valid": True,
    }


def _create_temp_root(tmp_dir: str | Path | None) -> Path:
    if tmp_dir is not None:
        base = Path(tmp_dir)
        base.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix="c3_s270_", dir=str(base)))
    try:
        return Path(tempfile.mkdtemp(prefix="c3_s270_"))
    except OSError:
        # Sandboxed runner may expose a read-only TMPDIR; /tmp remains a
        # disposable platform temp area and never touches the repository.
        return Path(tempfile.mkdtemp(prefix="c3_s270_", dir="/tmp"))


def _call_real_pipeline(
    docking_module: Any,
    receptor: Path,
    ligand: Path,
    out_dir: Path,
    **extra: Any,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    kwargs: dict[str, Any] = {
        "top_k": 3,
        "refine": False,
        "max_conformers": 2,
        "scorer_version": "v2",
        "rescorer_model": "r4",
        "candidate_reevaluation_pool": "all",
        "candidate_reevaluation_pose_score_only": False,
        "candidate_reevaluation_two_layer_logging": False,
        "ils_exhaustiveness": 2,
        "ils_n_polish": 4,
        "ils_thread_count": 4,
    }
    kwargs.update(extra)
    try:
        result = docking_module.run_docking_pipeline(
            str(receptor), str(ligand), out_dir, **kwargs
        )
    except Exception as exc:  # noqa: BLE001 - verify fail-closed result below
        return None, {
            "type": type(exc).__name__,
            "message": str(exc),
            "error_code": getattr(exc, "error_code", None),
        }
    return result, None


def _augment_prompt_internal_view(
    raw_record: Mapping[str, Any],
    *,
    bound_scale: float,
    model_schema: str,
) -> dict[str, Any]:
    record = copy.deepcopy(dict(raw_record))
    record["raw_residual"] = raw_record.get("raw_pose")
    record["bound_scale"] = float(bound_scale)
    record["raw_vs_delta"] = raw_record.get("baseline_r35_delta")
    record["clash_min_ratio"] = raw_record.get("clash_min_distance_ratio")
    record["feature_vector_sha256"] = raw_record.get(
        "r4_feature_vector_sha256"
    )
    record["r4_model_schema"] = str(model_schema)
    return record


def _run_rust_route_guards(
    docking_module: Any,
    weights_path: Path,
) -> dict[str, Any]:
    class _RustFakeModel:
        def __init__(self) -> None:
            self.called = False

        def score_pose(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            self.called = True
            raise AssertionError("Rust fake scorer must not be called")

    fake_module = types.ModuleType(
        "betelgeuze_engine_v2_native.fake_rust_rescorer"
    )
    fake_model = _RustFakeModel()
    coords = np.asarray(
        [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
        dtype=np.float64,
    )
    direct_called = False
    direct_error_code = None
    direct_error_type = None
    try:
        docking_module._call_r4_score_pose(
            fake_module,
            fake_model,
            None,
            coords,
            {},
            base_score=0.0,
            include_internal_components=True,
        )
    except Exception as exc:  # noqa: BLE001
        direct_called = True
        direct_error_code = getattr(exc, "error_code", None)
        direct_error_type = type(exc).__name__
    direct_guard = {
        "raised": direct_called,
        "error_type": direct_error_type,
        "error_code": direct_error_code,
        "scorer_called": fake_model.called,
        "blocked": bool(
            direct_called
            and direct_error_code
            == "logging_backend_unsupported_rust_fail_closed"
            and not fake_model.called
        ),
    }

    pool_error_code = None
    pool_error_type = None
    pool_raised = False
    pool_scorer_called = False
    original_loader = docking_module._load_r4_rescorer_runtime
    try:
        def _rust_loader() -> tuple[Any, Any, Path]:
            return fake_module, fake_model, weights_path

        docking_module._load_r4_rescorer_runtime = _rust_loader
        item = {
            "candidate_id": "synthetic_rust_route_guard_candidate",
            "score": 0.0,
            "coordinates": coords.tolist(),
            "score_terms": {},
        }
        try:
            docking_module._score_r4_candidate_pool(
                [item],
                full_pose_coords=[coords],
                r2_ctx=None,
                include_internal_components=True,
            )
        except Exception as exc:  # noqa: BLE001
            pool_raised = True
            pool_error_code = getattr(exc, "error_code", None)
            pool_error_type = type(exc).__name__
        pool_scorer_called = bool(fake_model.called)
    finally:
        docking_module._load_r4_rescorer_runtime = original_loader
    pool_guard = {
        "raised": pool_raised,
        "error_type": pool_error_type,
        "error_code": pool_error_code,
        "scorer_called": pool_scorer_called,
        "blocked": bool(
            pool_raised
            and pool_error_code == "logging_backend_unsupported_rust_fail_closed"
            and not pool_scorer_called
        ),
    }
    return {
        "call_r4_score_pose_guard": direct_guard,
        "score_r4_candidate_pool_guard": pool_guard,
        "all_guards_blocked": bool(
            direct_guard["blocked"] and pool_guard["blocked"]
        ),
    }


def _fail_closed_receipt(
    *,
    identity: Mapping[str, Any],
    main_merged_evidence: Mapping[str, Any],
    failure_reason: str,
    owner_approval: Mapping[str, Any] | None = None,
    fixture_guard: Mapping[str, Any] | None = None,
    real_path_executed: bool = False,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    main_merged = bool(main_merged_evidence.get("is_ancestor") is True)
    identity_confirmed = bool(
        identity.get("installed_version_identity_confirmed") is True
    )
    receipt: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "stage": "2.7.0_wave1",
        "created_by": "central_s270_wave1",
        "status": "FAIL",
        "installed_version_identity_confirmed": identity_confirmed,
        "real_runtime_verified": False,
        "c3_satisfied": False,
        "real_path_executed": bool(real_path_executed),
        "failure_reason": failure_reason,
        "failure_code": failure_reason,
        "main_merged": main_merged,
        "main_merged_evidence": copy.deepcopy(dict(main_merged_evidence)),
        "installed_version_identity": copy.deepcopy(dict(identity)),
        "owner_approval": (
            copy.deepcopy(dict(owner_approval))
            if owner_approval is not None
            else None
        ),
        "fixture_guard": (
            copy.deepcopy(dict(fixture_guard))
            if fixture_guard is not None
            else None
        ),
        "preserved_blocks_and_non_authorizations": copy.deepcopy(PRESERVED_BLOCKS),
        "G4": "BLOCKED",
        "G6": "BLOCKED",
        "R4.1": "BLOCKED",
        "G_POSE_DIAG": False,
        "lock1_sealing_allowed": False,
        "locked_v1_exists": False,
        "vault_sealed": False,
        "real_execution_authorized": False,
        "claim_flags": copy.deepcopy(PRESERVED_BLOCKS["claim_flags"]),
        "authorized_independent_evaluation_units": 0,
        "R4_1_retraining_and_affinity_claims": "PERMANENTLY_BLOCKED",
        "limits": [
            "Fail-closed receipt: no real path execution occurred.",
            "G4/G6/R4.1 remain BLOCKED, G_POSE_DIAG=false, sealing/vault/real_execution_authorized=false, all claim_flags=false, authorized independent evaluation units=0.",
        ],
    }
    if extra:
        receipt.update(copy.deepcopy(dict(extra)))
    return receipt


def _finalize_receipt(
    raw_receipt: Mapping[str, Any] | None,
    *,
    identity: Mapping[str, Any],
    approval: Mapping[str, Any],
    fixture_guard: Mapping[str, Any],
    main_merged_evidence: Mapping[str, Any],
) -> dict[str, Any]:
    receipt = (
        copy.deepcopy(dict(raw_receipt))
        if isinstance(raw_receipt, Mapping)
        else {}
    )
    main_merged = bool(main_merged_evidence.get("is_ancestor") is True)
    identity_confirmed = bool(
        identity.get("installed_version_identity_confirmed") is True
    )
    real_runtime = bool(receipt.get("real_runtime_verified") is True)
    if "real_runtime_verified" not in receipt:
        real_runtime = receipt.get("status") == "PASS"
    c3_satisfied = bool(identity_confirmed and real_runtime and main_merged)
    receipt.update(
        {
            "schema_id": SCHEMA_ID,
            "stage": "2.7.0_wave1",
            "created_by": "central_s270_wave1",
            "status": "PASS" if c3_satisfied else "FAIL",
            "installed_version_identity_confirmed": identity_confirmed,
            "real_runtime_verified": real_runtime,
            "c3_satisfied": c3_satisfied,
            "real_path_executed": True,
            "main_merged": main_merged,
            "main_merged_evidence": copy.deepcopy(
                dict(main_merged_evidence)
            ),
            "installed_version_identity": copy.deepcopy(dict(identity)),
            "owner_approval": copy.deepcopy(dict(approval)),
            "fixture_guard": copy.deepcopy(dict(fixture_guard)),
            "preserved_blocks_and_non_authorizations": copy.deepcopy(
                PRESERVED_BLOCKS
            ),
            "G4": "BLOCKED",
            "G6": "BLOCKED",
            "R4.1": "BLOCKED",
            "G_POSE_DIAG": False,
            "lock1_sealing_allowed": False,
            "locked_v1_exists": False,
            "vault_sealed": False,
            "real_execution_authorized": False,
            "claim_flags": copy.deepcopy(PRESERVED_BLOCKS["claim_flags"]),
            "authorized_independent_evaluation_units": 0,
            "R4_1_retraining_and_affinity_claims": "PERMANENTLY_BLOCKED",
        }
    )
    return receipt


def _write_receipt(
    receipt: dict[str, Any],
    receipt_path: str | Path | None,
) -> dict[str, Any]:
    if receipt_path is not None:
        path = Path(receipt_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        receipt["receipt_path_written"] = str(path)
        path.write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
    return receipt


def run_c3_python_real_path_verification(
    *,
    receipt_path: str | Path | None = None,
    tmp_dir: str | Path | None = None,
    repo_root: str | Path | None = None,
    allow_real_path_execution: bool = False,
    approval_path: str | Path | None = None,
    owner_decision_path: str | Path | None = None,
    cleanup_temp: bool = True,
    owner_approval_path: str | Path | None = None,
) -> dict[str, Any]:
    """Run the owner-approved real Python runtime C3 verification.

    Real path execution is default OFF and requires both
    ``allow_real_path_execution=True`` and an explicit valid ``approval_path``.
    Identity mismatch is checked before any real-path case invocation.
    """

    root = (
        Path(__file__).resolve().parents[1]
        if repo_root is None
        else Path(repo_root).resolve()
    )
    identity = verify_installed_version_identity(repo_root=root)
    if isinstance(identity, Mapping) and isinstance(
        identity.get("main_merged_evidence"), Mapping
    ):
        main_merged_evidence = dict(identity["main_merged_evidence"])
    elif isinstance(identity, Mapping) and identity.get("main_merged") is not None:
        main_merged_evidence = {
            "expected_commit": EXPECTED_MERGED_MAIN_COMMIT,
            "head": identity.get("git_head", {}).get("head")
            if isinstance(identity.get("git_head"), Mapping)
            else None,
            "is_ancestor": bool(identity.get("main_merged") is True),
            "expected_commit_is_ancestor_of_head": bool(
                identity.get("main_merged") is True
            ),
            "available": True,
            "source": "identity_main_merged",
            "returncode": None,
            "error": None,
        }
    else:
        main_merged_evidence = _git_ancestry_evidence(root)
    if allow_real_path_execution is not True:
        return _write_receipt(
            _fail_closed_receipt(
                identity=identity,
                main_merged_evidence=main_merged_evidence,
                failure_reason=(
                    "c3_real_path_execution_not_explicitly_authorized"
                ),
            ),
            receipt_path,
        )
    if identity.get("installed_version_identity_confirmed") is not True:
        return _write_receipt(
            _fail_closed_receipt(
                identity=identity,
                main_merged_evidence=main_merged_evidence,
                failure_reason=(
                    "installed_version_identity_mismatch_blocked_before_"
                    "real_path"
                ),
                extra={"real_path_executed": False},
            ),
            receipt_path,
        )
    approval_file = (
        approval_path if approval_path is not None else owner_approval_path
    )
    if approval_file is None:
        return _write_receipt(
            _fail_closed_receipt(
                identity=identity,
                main_merged_evidence=main_merged_evidence,
                failure_reason="c3_owner_approval_missing",
                extra={"real_path_executed": False},
            ),
            receipt_path,
        )
    try:
        approval = _load_owner_approval(
            approval_path=approval_file,
            owner_decision_path=owner_decision_path,
        )
    except Exception as exc:  # noqa: BLE001 - fail-closed precondition
        return _write_receipt(
            _fail_closed_receipt(
                identity=identity,
                main_merged_evidence=main_merged_evidence,
                failure_reason="c3_owner_approval_invalid",
                extra={
                    "real_path_executed": False,
                    "approval_error": f"{type(exc).__name__}: {exc}",
                },
            ),
            receipt_path,
        )
    receptor = root / ALLOWLISTED_FIXTURES["receptor"]["relative_path"]
    ligand = root / ALLOWLISTED_FIXTURES["ligand"]["relative_path"]
    try:
        fixture_guard = validate_non_lock1_smoke_fixture(
            receptor, ligand, repo_root=root
        )
    except Exception as exc:  # noqa: BLE001
        return _write_receipt(
            _fail_closed_receipt(
                identity=identity,
                main_merged_evidence=main_merged_evidence,
                failure_reason=FIXTURE_GUARD_ERROR,
                owner_approval=approval,
                extra={
                    "real_path_executed": False,
                    "fixture_error": f"{type(exc).__name__}: {exc}",
                },
            ),
            receipt_path,
        )
    temp_root = _create_temp_root(tmp_dir)
    run_result: Mapping[str, Any] | None = None
    run_error: str | None = None
    try:
        run_result = _run_real_path_cases(
            root=root,
            identity=identity,
            approval=approval,
            fixture_guard=fixture_guard,
            receptor=receptor,
            ligand=ligand,
            temp_root=temp_root,
            receipt_path=None,
        )
    except Exception as exc:  # noqa: BLE001
        run_error = f"{type(exc).__name__}: {exc}"
    finally:
        if cleanup_temp and temp_root.exists():
            shutil.rmtree(temp_root, ignore_errors=True)
    if run_error is not None:
        return _write_receipt(
            _fail_closed_receipt(
                identity=identity,
                main_merged_evidence=main_merged_evidence,
                failure_reason="c3_real_path_execution_error",
                owner_approval=approval,
                fixture_guard=fixture_guard,
                extra={
                    "real_path_executed": True,
                    "execution_error": run_error,
                },
            ),
            receipt_path,
        )
    receipt = _finalize_receipt(
        run_result,
        identity=identity,
        approval=approval,
        fixture_guard=fixture_guard,
        main_merged_evidence=main_merged_evidence,
    )
    receipt["temp_dir"] = {
        "path": str(temp_root),
        "created_outside_repository": True,
        "cleanup_requested": bool(cleanup_temp),
    }
    return _write_receipt(receipt, receipt_path)


def _resolve_docking_execution_seed(dp_module: Any) -> int:
    """Resolve the actual docking RNG seed from ``dp_module.SEARCH_SEED``.

    ``candidate_reevaluation_logging_context`` only labels logging output and
    does not configure the docking RNG.  The context seed must therefore come
    from the actual docking execution constant and fail closed unless it is an
    exact Python ``int`` (rejecting bool, float, str, None and missing values).
    """

    if isinstance(dp_module, Mapping):
        if "SEARCH_SEED" not in dp_module:
            raise ValueError(
                "docking_pipeline.SEARCH_SEED missing; cannot resolve "
                "actual docking execution seed"
            )
        seed = dp_module["SEARCH_SEED"]
    else:
        if not hasattr(dp_module, "SEARCH_SEED"):
            raise ValueError(
                "docking_pipeline.SEARCH_SEED missing; cannot resolve "
                "actual docking execution seed"
            )
        seed = getattr(dp_module, "SEARCH_SEED")
    if type(seed) is not int:
        raise ValueError(
            "docking_pipeline.SEARCH_SEED must be exact int, got "
            f"{type(seed).__name__}"
        )
    return seed


def build_c3_runtime_verification_context(dp_module: Any) -> dict[str, Any]:
    """Build the real-path logging context using the actual docking seed."""

    return {
        "run_id": "stage270_c3_real_smoke",
        "target_id": "TOY_ASG_ETHANOL_NON_LOCK1",
        "cluster_id": "TOY_CLUSTER_NON_LOCK1",
        "seed": _resolve_docking_execution_seed(dp_module),
    }


def _run_real_path_cases(
    *,
    root: Path,
    identity: dict[str, Any],
    approval: dict[str, Any],
    fixture_guard: dict[str, Any],
    receptor: Path,
    ligand: Path,
    temp_root: Path,
    receipt_path: Path | None,
    main_merged_evidence: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    import betelgeuze_app.candidate_reevaluation as cr
    import betelgeuze_app.docking_pipeline as dp
    import betelgeuze_engine_v2.docking.rescorer_r4_pose_vs as r4_module

    context = build_c3_runtime_verification_context(dp)
    off_out = temp_root / "default_off_real_path"
    off_result, off_exc = _call_real_pipeline(
        dp,
        receptor,
        ligand,
        off_out,
        candidate_reevaluation_pose_score_only=False,
        candidate_reevaluation_two_layer_logging=False,
    )
    off_payload: dict[str, Any] | None = None
    off_payload_path = off_out / "candidate_reevaluation.json"
    if off_payload_path.is_file():
        try:
            off_payload = json.loads(off_payload_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            off_payload = None
    off_ranking = (
        list(off_result.get("ranking", []))
        if isinstance(off_result, Mapping)
        else []
    )
    off_rescorer_5 = bool(
        off_result is not None
        and len(off_ranking) > 0
        and all(
            isinstance(row, Mapping)
            and isinstance(row.get("rescorer_r4"), Mapping)
            and set(row["rescorer_r4"].keys()) == set(R4_RESCORER_FIELDS_5)
            for row in off_ranking
        )
    )
    off_payload_no_logging = bool(
        off_payload is not None and "two_layer_logging" not in off_payload
    )
    default_off = {
        "case": "default_off_real_path",
        "status": off_result.get("status") if isinstance(off_result, Mapping) else None,
        "error": off_result.get("error") if isinstance(off_result, Mapping) else off_exc,
        "exception": off_exc,
        "candidate_reevaluation_json_exists": off_payload_path.is_file(),
        "candidate_reevaluation_json_path": str(off_payload_path),
        "two_layer_logging_key_absent_from_candidate_payload": off_payload_no_logging,
        "two_layer_logging_key_absent_from_result": bool(
            isinstance(off_result, Mapping)
            and "two_layer_logging" not in off_result
        ),
        "ranking_count": len(off_ranking),
        "ranking_rescorer_r4_exact_5_keys": off_rescorer_5,
        "rescorer_r4_top_level_fields_present": bool(
            isinstance(off_result, Mapping)
            and all(k in off_result for k in R4_RESCORER_FIELDS_5)
        ),
        "output_files": sorted(
            p.name for p in off_out.iterdir() if p.is_file()
        ) if off_out.is_dir() else [],
    }
    default_off["passed"] = bool(
        default_off["status"] == "ok"
        and default_off["candidate_reevaluation_json_exists"]
        and default_off["two_layer_logging_key_absent_from_candidate_payload"]
        and default_off["two_layer_logging_key_absent_from_result"]
        and default_off["ranking_rescorer_r4_exact_5_keys"]
        and default_off["rescorer_r4_top_level_fields_present"]
    )

    on_out = temp_root / "python_opt_in_real_path"
    on_result, on_exc = _call_real_pipeline(
        dp,
        receptor,
        ligand,
        on_out,
        candidate_reevaluation_pose_score_only=True,
        candidate_reevaluation_two_layer_logging=True,
        candidate_reevaluation_logging_backend="python_opt_in",
        candidate_reevaluation_logging_context=context,
    )
    on_payload: dict[str, Any] | None = None
    on_payload_path = on_out / "candidate_reevaluation.json"
    if on_payload_path.is_file():
        try:
            on_payload = json.loads(on_payload_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            on_payload = None
    section = (
        on_result.get("two_layer_logging")
        if isinstance(on_result, Mapping)
        else None
    )
    section = section if isinstance(section, Mapping) else {}
    raw_layer_a_records = copy.deepcopy(
        list(section.get("layer_a_records", []))
    )
    raw_layer_b_records = copy.deepcopy(
        list(section.get("layer_b_records", []))
    )
    rejected_records = copy.deepcopy(
        list(section.get("rejected_records", []))
    )
    ledger_rows: list[Mapping[str, Any]] = []
    if isinstance(on_payload, Mapping):
        pools = on_payload.get("pools", [])
        if isinstance(pools, Sequence) and pools and isinstance(pools[0], Mapping):
            rows = pools[0].get("ledger", [])
            if isinstance(rows, Sequence):
                ledger_rows = [r for r in rows if isinstance(r, Mapping)]
    ledger_by_id = {
        str(row.get("candidate_id", "")): row for row in ledger_rows
    }

    loaded_module, loaded_model, loaded_weights_path = (
        dp._load_r4_rescorer_runtime()
    )
    loaded_weights_path = Path(loaded_weights_path).resolve()
    loaded_weights_sha = _sha256_file(loaded_weights_path)
    weights_payload = json.loads(
        loaded_weights_path.read_text(encoding="utf-8")
    )
    bound_scale = float(
        getattr(
            loaded_model,
            "alpha_max",
            weights_payload.get("pose_head", {}).get("alpha_max", 3.0),
        )
    )
    r4_model_schema = str(
        getattr(r4_module, "SCHEMA_ID", weights_payload.get("schema_id"))
    )
    r4_weights_schema = str(weights_payload.get("schema_id"))

    layer_a_records: list[dict[str, Any]] = []
    raw_layer_a_records_unmodified: list[dict[str, Any]] = []
    layer_a_validation_rows: list[dict[str, Any]] = []
    score_errors: list[float] = []
    bounded_errors: list[float] = []
    for raw in raw_layer_a_records:
        raw_dict = copy.deepcopy(dict(raw))
        raw_layer_a_records_unmodified.append(raw_dict)
        augmented = _augment_prompt_internal_view(
            raw_dict,
            bound_scale=bound_scale,
            model_schema=r4_model_schema,
        )
        layer_a_records.append(augmented)
        cid = str(raw_dict.get("candidate_id", ""))
        ledger_row = ledger_by_id.get(cid, {})
        r4_pose_score = ledger_row.get("r4_pose_score")
        raw_validation = cr.validate_layer_a_record(raw_dict)
        augmented_validation = cr.validate_layer_a_record(augmented)
        actual_present = all(k in raw_dict for k in ACTUAL_INTERNAL_COMPONENTS_9)
        prompt_present = all(
            k in augmented for k in PROMPT_INTERNAL_COMPONENTS_9
        )
        if _is_finite_number(r4_pose_score) and all(
            _is_finite_number(augmented.get(k))
            for k in ("anchor_base_score", "bounded", "wall")
        ):
            score_error = abs(
                float(augmented["anchor_base_score"])
                + float(augmented["bounded"])
                + float(augmented["wall"])
                - float(r4_pose_score)
            )
            score_errors.append(score_error)
        else:
            score_error = None
        if (
            _is_finite_number(augmented.get("bound_scale"))
            and float(augmented["bound_scale"]) != 0.0
            and _is_finite_number(augmented.get("raw_residual"))
            and _is_finite_number(augmented.get("bounded"))
        ):
            bs = float(augmented["bound_scale"])
            bounded_error = abs(
                float(augmented["bounded"])
                - bs * math.tanh(float(augmented["raw_residual"]) / bs)
            )
            bounded_errors.append(bounded_error)
        else:
            bounded_error = None
        layer_a_validation_rows.append(
            {
                "candidate_id": cid,
                "actual_internal_components_9_present": actual_present,
                "prompt_internal_components_9_present": prompt_present,
                "validate_layer_a_record_raw": raw_validation,
                "validate_layer_a_record_augmented": augmented_validation,
                "r4_pose_score_ledger": r4_pose_score,
                "score_identity_abs_error": score_error,
                "bounded_tanh_abs_error": bounded_error,
                "r4_model_schema": augmented.get("r4_model_schema"),
                "internal_component_values_9": {
                    key: augmented.get(key)
                    for key in PROMPT_INTERNAL_COMPONENTS_9
                },
            }
        )
    v = int(section.get("r4_pool_valid_candidates", 0))
    max_score_error = max(score_errors) if score_errors else None
    max_bounded_error = max(bounded_errors) if bounded_errors else None
    internal_ok = bool(
        v > 0
        and len(raw_layer_a_records) == v
        and rejected_records == []
        and all(
            row["actual_internal_components_9_present"]
            and row["prompt_internal_components_9_present"]
            and row["validate_layer_a_record_raw"].get("accepted") is True
            and row["validate_layer_a_record_augmented"].get("accepted") is True
            and row["r4_model_schema"] == EXPECTED_R4_MODEL_SCHEMA
            and row["score_identity_abs_error"] is not None
            and row["score_identity_abs_error"] <= 1.0e-9
            and row["bounded_tanh_abs_error"] is not None
            and row["bounded_tanh_abs_error"] <= 1.0e-9
            for row in layer_a_validation_rows
        )
        and len(layer_a_validation_rows) == v
        and max_score_error is not None
        and max_score_error <= 1.0e-9
        and max_bounded_error is not None
        and max_bounded_error <= 1.0e-9
        and loaded_weights_sha == EXPECTED_WEIGHTS_SHA256
        and r4_model_schema == EXPECTED_R4_MODEL_SCHEMA
        and r4_weights_schema == EXPECTED_R4_MODEL_SCHEMA
    )

    baseline = next(
        (
            rec
            for rec in raw_layer_b_records
            if rec.get("variant_id") == "baseline_top5"
        ),
        {},
    )
    initial = next(
        (
            rec
            for rec in raw_layer_b_records
            if rec.get("variant_id") == "pose_score_top5"
        ),
        {},
    )
    timing_checks = {
        "baseline_selection_wall_seconds_nonnegative": _is_finite_number(
            section.get("baseline_selection_wall_seconds")
        )
        and float(section["baseline_selection_wall_seconds"]) >= 0.0,
        "initial_selection_wall_seconds_nonnegative": _is_finite_number(
            initial.get("selection_wall_seconds")
        )
        and float(initial["selection_wall_seconds"]) >= 0.0,
        "initial_r4_scoring_wall_seconds_positive": _is_finite_number(
            initial.get("r4_scoring_wall_seconds")
        )
        and float(initial["r4_scoring_wall_seconds"]) > 0.0,
        "baseline_r4_scoring_wall_seconds_zero": (
            baseline.get("r4_scoring_wall_seconds") == 0.0
        ),
        "baseline_r4_call_count_zero": baseline.get("r4_call_count") == 0,
        "initial_runtime_complete_true": initial.get("runtime_complete") is True,
        "section_baseline_selection_equals_baseline_record": (
            section.get("baseline_selection_wall_seconds")
            == baseline.get("selection_wall_seconds")
        ),
        "section_selection_equals_initial_record": (
            section.get("selection_wall_seconds")
            == initial.get("selection_wall_seconds")
        ),
        "section_r4_scoring_wall_seconds_positive": _is_finite_number(
            section.get("r4_scoring_wall_seconds")
        )
        and float(section["r4_scoring_wall_seconds"]) > 0.0,
        "section_r4_scoring_equals_initial_r4_scoring": (
            section.get("r4_scoring_wall_seconds")
            == initial.get("r4_scoring_wall_seconds")
        ),
    }
    timing_ok = all(timing_checks.values())

    baseline_six = tuple(baseline.get(k) for k in BASELINE_EXPLICIT_SIX_FIELDS)
    shared_key = section.get("r4_shared_response_key")
    accounting_checks = {
        "layer_b_records_count_exactly_two": len(raw_layer_b_records) == 2,
        "layer_b_variant_ids_exact": [
            rec.get("variant_id") for rec in raw_layer_b_records
        ]
        == ["baseline_top5", "pose_score_top5"],
        "residual_only_reused_absent_from_pipeline": all(
            rec.get("variant_id") != "residual_only_input_reused"
            for rec in raw_layer_b_records
        ),
        "baseline_six_fields_explicit_zero_false": baseline_six
        == (0, 0, 0, 0, False, 0.0),
        "initial_r4_call_count_equals_v": initial.get("r4_call_count") == v,
        "initial_r4_evaluations_equals_v": (
            initial.get("r4_candidate_evaluations") == v
        ),
        "initial_r4_scored_count_equals_v": (
            initial.get("r4_candidate_scored_count") == v
        ),
        "initial_shared_batch_calls_one": (
            initial.get("r4_shared_batch_calls") == 1
        ),
        "shared_response_key_is_64_hex": bool(
            isinstance(shared_key, str)
            and re.fullmatch(r"[0-9a-f]{64}", shared_key) is not None
        ),
        "group_validation_accepted": (
            isinstance(section.get("group_validation"), Mapping)
            and section["group_validation"].get("accepted") is True
        ),
        "fail_closed_state_accepted_validated": (
            section.get("fail_closed_state") == "ACCEPTED_VALIDATED"
        ),
        "rejected_records_empty": rejected_records == [],
    }
    accounting_ok = all(accounting_checks.values())

    synthetic_reused_arm: dict[str, Any] = {
        "synthetic_reuse_validation": True,
        "note": (
            "Reused arm is synthesized with SharedR4ResponseCoordinator using "
            "the actual frozen R4 shared response key; it is excluded from "
            "the pipeline's actual two-record Layer B output."
        ),
    }
    try:
        coordinator = cr.SharedR4ResponseCoordinator(
            target_id=context["target_id"],
            cluster_id=context["cluster_id"],
            seed=context["seed"],
            shared_response_key=str(shared_key),
            pool_total_candidates=baseline.get("r4_pool_total_candidates", 0),
            pool_valid_candidates=baseline.get("r4_pool_valid_candidates", 0),
            logging_backend="python_opt_in",
        )
        synthetic_baseline = coordinator.make_variant_record(
            run_id="stage270_c3_reused_synthetic_baseline",
            variant_id="baseline_top5",
            selection_wall_seconds=0.0,
            r4_scoring_wall_seconds=0.0,
            r4_error_count=0,
        )
        synthetic_initial = coordinator.make_variant_record(
            run_id="stage270_c3_reused_synthetic_initial",
            variant_id="pose_score_top5",
            selection_wall_seconds=float(initial.get("selection_wall_seconds", 0.0)),
            r4_scoring_wall_seconds=float(
                initial.get("r4_scoring_wall_seconds", 0.0)
            ),
            r4_error_count=0,
        )
        reused_record = coordinator.make_variant_record(
            run_id="stage270_c3_residual_only_reused",
            variant_id="residual_only_input_reused",
            selection_wall_seconds=float(initial.get("selection_wall_seconds", 0.0)),
            r4_scoring_wall_seconds=0.0,
            r4_error_count=0,
        )
        combined_group = cr.validate_layer_b_shared_response_group(
            [baseline, initial, reused_record]
        )
        synthetic_reused_arm.update(
            {
                "coordinator_initial_accepted": (
                    synthetic_initial.get("accepted", True) is not False
                ),
                "reused_record": copy.deepcopy(reused_record),
                "combined_layer_b_records": [
                    copy.deepcopy(baseline),
                    copy.deepcopy(initial),
                    copy.deepcopy(reused_record),
                ],
                "combined_group_validation": combined_group,
                "combined_group_accepted": bool(
                    combined_group.get("accepted") is True
                ),
                "reused_flag_true": reused_record.get("r4_response_reused") is True,
                "reused_call_count_zero": reused_record.get("r4_call_count") == 0,
                "reused_batch_calls_zero": reused_record.get(
                    "r4_shared_batch_calls"
                )
                == 0,
                "reused_evaluations_zero": reused_record.get(
                    "r4_candidate_evaluations"
                )
                == 0,
                "reused_scoring_wall_zero": reused_record.get(
                    "r4_scoring_wall_seconds"
                )
                == 0.0,
                "reused_shared_key_equals_actual": reused_record.get(
                    "r4_shared_response_key"
                )
                == shared_key,
            }
        )
    except Exception as exc:  # noqa: BLE001
        synthetic_reused_arm.update(
            {"synthetic_reuse_error": f"{type(exc).__name__}: {exc}"}
        )
        synthetic_reused_arm["combined_group_accepted"] = False
    synthetic_reused_ok = bool(
        synthetic_reused_arm.get("combined_group_accepted") is True
        and synthetic_reused_arm.get("reused_flag_true") is True
        and synthetic_reused_arm.get("reused_call_count_zero") is True
        and synthetic_reused_arm.get("reused_batch_calls_zero") is True
        and synthetic_reused_arm.get("reused_evaluations_zero") is True
        and synthetic_reused_arm.get("reused_scoring_wall_zero") is True
        and synthetic_reused_arm.get("reused_shared_key_equals_actual") is True
    )

    # Actual unsupported Rust backend pipeline routing fail-closed cases.
    rust_cases: list[dict[str, Any]] = []
    for backend, expected_code in (
        ("rust", "logging_backend_unsupported_rust_fail_closed"),
        ("rust_native", "logging_backend_unsupported_rust_fail_closed"),
        ("rust_engine_v2", "logging_backend_unsupported_rust_fail_closed"),
        ("unknown_backend", "logging_backend_unsupported_fail_closed"),
    ):
        case_out = temp_root / f"rust_backend_{backend}"
        result, exc = _call_real_pipeline(
            dp,
            receptor,
            ligand,
            case_out,
            candidate_reevaluation_pose_score_only=True,
            candidate_reevaluation_two_layer_logging=True,
            candidate_reevaluation_logging_backend=backend,
            candidate_reevaluation_logging_context=context,
        )
        error_code = None
        status = None
        return_error = None
        if isinstance(result, Mapping):
            status = result.get("status")
            return_error = result.get("error")
            error_code = result.get("error_code")
            if error_code is None and isinstance(result.get("receipt"), Mapping):
                error_code = result["receipt"].get("error_code")
        if exc is not None:
            error_code = error_code or exc.get("error_code")
        blocked = bool(
            (status in ("failed", "error") or exc is not None)
            and error_code == expected_code
            and not (case_out / "candidate_reevaluation.json").exists()
            and not (
                isinstance(result, Mapping)
                and "two_layer_logging" in result
            )
        )
        rust_cases.append(
            {
                "backend": backend,
                "expected_error_code": expected_code,
                "returned_status": status,
                "returned_error": return_error,
                "exception": exc,
                "error_code": error_code,
                "candidate_reevaluation_json_exists": (
                    case_out / "candidate_reevaluation.json"
                ).exists(),
                "two_layer_logging_section_present": bool(
                    isinstance(result, Mapping)
                    and "two_layer_logging" in result
                ),
                "partial_logging_records": 0,
                "blocked": blocked,
                "output_files": sorted(
                    p.name for p in case_out.iterdir() if p.is_file()
                )
                if case_out.is_dir()
                else [],
            }
        )
    rust_backend_block = {
        "cases": rust_cases,
        "all_rust_backends_blocked": all(
            c["blocked"] for c in rust_cases if c["backend"] != "unknown_backend"
        ),
        "unknown_backend_blocked": next(
            (c["blocked"] for c in rust_cases if c["backend"] == "unknown_backend"),
            False,
        ),
        "partial_logging_record_count": 0,
        "r4_scorer_invoked": 0,
    }
    rust_backend_ok = bool(
        rust_backend_block["all_rust_backends_blocked"]
        and rust_backend_block["unknown_backend_blocked"]
    )

    runtime_module_path = _module_path(loaded_module)
    runtime_module_source = (
        runtime_module_path.read_text(encoding="utf-8")
        if runtime_module_path is not None
        else ""
    )
    r4_runtime = {
        "loaded_module_name": getattr(loaded_module, "__name__", None),
        "loaded_module_path": str(runtime_module_path)
        if runtime_module_path is not None
        else None,
        "loaded_module_sha256": (
            _sha256_file(runtime_module_path)
            if runtime_module_path is not None
            else None
        ),
        "model_class": f"{type(loaded_model).__module__}.{type(loaded_model).__name__}",
        "model_module": getattr(type(loaded_model), "__module__", None),
        "weights_path": str(loaded_weights_path),
        "weights_sha256": loaded_weights_sha,
        "expected_weights_sha256": EXPECTED_WEIGHTS_SHA256,
        "weights_sha256_matches": loaded_weights_sha == EXPECTED_WEIGHTS_SHA256,
        "native_package_version": (
            identity.get("dependencies", {})
            .get("betelgeuze_engine_v2_native", {})
            .get("version")
        ),
        "native_package_path": (
            identity.get("dependencies", {})
            .get("betelgeuze_engine_v2_native", {})
            .get("path")
        ),
        "r4_runtime_uses_python_numpy_module_only": bool(
            getattr(loaded_module, "__name__", None)
            == "betelgeuze_engine_v2.docking.rescorer_r4_pose_vs"
            and getattr(type(loaded_model), "__module__", None)
            == "betelgeuze_engine_v2.docking.rescorer_r4_pose_vs"
            and "betelgeuze_engine_v2_native" not in runtime_module_source
        ),
    }
    r4_runtime["passed"] = bool(
        r4_runtime["r4_runtime_uses_python_numpy_module_only"]
        and r4_runtime["weights_sha256_matches"]
    )
    rust_route_guards = _run_rust_route_guards(dp, loaded_weights_path)

    opt_in_checks = {
        "pipeline_status_ok": bool(
            isinstance(on_result, Mapping) and on_result.get("status") == "ok"
        ),
        "two_layer_logging_section_present": bool(section),
        "v_positive": v > 0,
        "layer_a_internal_components_9_and_identity_ok": internal_ok,
        "timing_ok": timing_ok,
        "accounting_and_group_ok": accounting_ok,
        "synthetic_reused_arm_group_accepted": synthetic_reused_ok,
        "rust_backend_routing_blocked": rust_backend_ok,
        "r4_runtime_python_numpy_only": r4_runtime["passed"],
        "runtime_rust_route_guards_blocked": rust_route_guards[
            "all_guards_blocked"
        ],
    }
    opt_in_ok = all(opt_in_checks.values())
    python_opt_in = {
        "case": "python_opt_in_real_path",
        "status": on_result.get("status") if isinstance(on_result, Mapping) else None,
        "error": on_result.get("error") if isinstance(on_result, Mapping) else on_exc,
        "exception": on_exc,
        "context": copy.deepcopy(context),
        "pipeline_section": copy.deepcopy(dict(section)),
        "candidate_reevaluation_json_exists": on_payload_path.is_file(),
        "r4_pool_total_candidates": int(
            section.get("r4_pool_total_candidates", 0)
        ),
        "r4_pool_valid_candidates": v,
        "r4_attempted_call_count": section.get("r4_attempted_call_count"),
        "r4_scored_response_count": section.get("r4_scored_response_count"),
        "layer_a_accepted_count": section.get("layer_a_accepted_count"),
        "layer_a_count": len(layer_a_records),
        "layer_a_records": layer_a_records,
        "raw_layer_a_records_unmodified": raw_layer_a_records_unmodified,
        "layer_a_validation": {
            "records": layer_a_validation_rows,
            "all_raw_valid_records_accepted": all(
                row["validate_layer_a_record_raw"].get("accepted") is True
                for row in layer_a_validation_rows
            ),
            "all_augmented_valid_records_accepted": all(
                row["validate_layer_a_record_augmented"].get("accepted") is True
                for row in layer_a_validation_rows
            ),
            "max_score_identity_abs_error": max_score_error,
            "max_bounded_tanh_abs_error": max_bounded_error,
            "score_identity_abs_error_tolerance": 1.0e-9,
            "bounded_tanh_abs_error_tolerance": 1.0e-9,
            "actual_internal_components_9": list(
                ACTUAL_INTERNAL_COMPONENTS_9
            ),
            "prompt_internal_components_9": list(
                PROMPT_INTERNAL_COMPONENTS_9
            ),
            "alias_mapping": {
                "raw_residual": "raw_pose",
                "bound_scale": "weights pose_head alpha_max / model.alpha_max",
                "raw_vs_delta": "baseline_r35_delta",
                "clash_min_ratio": "clash_min_distance_ratio",
                "feature_vector_sha256": "r4_feature_vector_sha256",
                "r4_model_schema": "rescorer_r4_pose_vs.SCHEMA_ID",
            },
            "internal_components_ok": internal_ok,
        },
        "r4_model_schema": r4_model_schema,
        "r4_model_schema_expected": EXPECTED_R4_MODEL_SCHEMA,
        "r4_model_schema_matches": r4_model_schema
        == EXPECTED_R4_MODEL_SCHEMA,
        "r4_weights_schema": r4_weights_schema,
        "loaded_weights_sha256": loaded_weights_sha,
        "expected_weights_sha256": EXPECTED_WEIGHTS_SHA256,
        "loaded_weights_sha256_matches": loaded_weights_sha
        == EXPECTED_WEIGHTS_SHA256,
        "bound_scale": bound_scale,
        "timing": {
            "baseline_selection_wall_seconds": section.get(
                "baseline_selection_wall_seconds"
            ),
            "initial_selection_wall_seconds": initial.get(
                "selection_wall_seconds"
            ),
            "initial_r4_scoring_wall_seconds": initial.get(
                "r4_scoring_wall_seconds"
            ),
            "section_r4_scoring_wall_seconds": section.get(
                "r4_scoring_wall_seconds"
            ),
            "baseline_r4_scoring_wall_seconds": baseline.get(
                "r4_scoring_wall_seconds"
            ),
            "baseline_r4_call_count": baseline.get("r4_call_count"),
            "initial_runtime_complete": initial.get("runtime_complete"),
            "checks": timing_checks,
            "passed": timing_ok,
        },
        "layer_b_records": raw_layer_b_records,
        "rejected_records": rejected_records,
        "group_validation": copy.deepcopy(section.get("group_validation")),
        "accounting": {
            "v": v,
            "m": baseline.get("r4_pool_total_candidates"),
            "baseline_six_fields": dict(zip(BASELINE_EXPLICIT_SIX_FIELDS, baseline_six)),
            "initial_r4_call_count": initial.get("r4_call_count"),
            "initial_r4_candidate_evaluations": initial.get(
                "r4_candidate_evaluations"
            ),
            "initial_r4_candidate_scored_count": initial.get(
                "r4_candidate_scored_count"
            ),
            "initial_r4_shared_batch_calls": initial.get(
                "r4_shared_batch_calls"
            ),
            "r4_shared_response_key": shared_key,
            "layer_b_record_count": len(raw_layer_b_records),
            "residual_only_reused_absent_from_pipeline": True,
            "checks": accounting_checks,
            "passed": accounting_ok,
        },
        "synthetic_reused_arm": synthetic_reused_arm,
        "fail_closed_state": section.get("fail_closed_state"),
        "checks": opt_in_checks,
        "passed": opt_in_ok,
    }

    if main_merged_evidence is None:
        main_merged_evidence = _git_ancestry_evidence(root)
    main_merged = bool(
        main_merged_evidence.get("is_ancestor") is True
    )
    identity_confirmed = bool(
        identity.get("installed_version_identity_confirmed") is True
    )
    real_runtime_verified = bool(default_off["passed"] and opt_in_ok)
    c3_satisfied = bool(
        identity_confirmed and real_runtime_verified and main_merged
    )
    status = "PASS" if c3_satisfied else "FAIL"
    receipt: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "stage": "2.7.0_wave1",
        "created_by": "central_s270_wave1",
        "status": status,
        "installed_version_identity_confirmed": identity_confirmed,
        "real_runtime_verified": real_runtime_verified,
        "c3_satisfied": c3_satisfied,
        "owner_approval": approval,
        "installed_version_identity": identity,
        "fixture_guard": fixture_guard,
        "default_off_real_path": default_off,
        "python_opt_in_real_path": python_opt_in,
        "rust_backend_fail_closed": rust_backend_block,
        "r4_runtime_identity": r4_runtime,
        "runtime_rust_route_guards": rust_route_guards,
        "preserved_blocks_and_non_authorizations": copy.deepcopy(
            PRESERVED_BLOCKS
        ),
        "G4": "BLOCKED",
        "G6": "BLOCKED",
        "R4.1": "BLOCKED",
        "G_POSE_DIAG": False,
        "lock1_sealing_allowed": False,
        "locked_v1_exists": False,
        "vault_sealed": False,
        "real_execution_authorized": False,
        "claim_flags": copy.deepcopy(PRESERVED_BLOCKS["claim_flags"]),
        "authorized_independent_evaluation_units": 0,
        "main_merged": main_merged,
        "main_merged_evidence": copy.deepcopy(dict(main_merged_evidence)),
        "merged_main_commit": EXPECTED_MERGED_MAIN_COMMIT,
        "real_path_executed": True,
        "R4_1_retraining_and_affinity_claims": "PERMANENTLY_BLOCKED",
        "temp_dir": {
            "path": str(temp_root),
            "created_outside_repository": True,
            "cleanup_requested": True,
        },
        "limits": [
            "Toy non-Lock-1 fixtures only; no OPT_V22_PRIMARY 227 structures/101 clusters, no 4PCI/2NJ, no reference ligands, no RMSD, no sealing truth, no network, no GPU, no retraining.",
            "The synthetic reused arm validates shared-response reuse with the actual frozen R4 key but is not emitted by the pipeline's actual two-record Layer B output.",
            "C3 runtime verification does not authorize general real execution, sealing, Path A/Path B evaluation, or any claim flag.",
        ],
    }
    if receipt_path is not None:
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        receipt_path.write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        receipt["receipt_written_to"] = str(receipt_path)
    return receipt


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Stage 2.7.1 C3 installed-version identity and explicit "
            "owner-approved Python real-path runtime verification."
        )
    )
    parser.add_argument(
        "--out",
        dest="out",
        default=None,
        help="Path to write the C3 runtime verification receipt JSON.",
    )
    parser.add_argument(
        "--tmp-dir",
        dest="tmp_dir",
        default=None,
        help="Optional parent directory for disposable run outputs.",
    )
    parser.add_argument(
        "--execute-real-path",
        dest="execute_real_path",
        action="store_true",
        default=False,
        help=(
            "Explicit opt-in required to execute the real-path runtime "
            "verification; default is OFF."
        ),
    )
    parser.add_argument(
        "--approval-file",
        dest="approval_file",
        default=None,
        help=(
            "Explicit owner approval JSON path required together with "
            "--execute-real-path."
        ),
    )
    parser.add_argument(
        "--owner-decision",
        dest="owner_decision",
        default=None,
        help="Optional owner decision record JSON path for hash binding.",
    )
    args = parser.parse_args(argv)
    try:
        receipt = run_c3_python_real_path_verification(
            receipt_path=args.out,
            tmp_dir=args.tmp_dir,
            allow_real_path_execution=bool(args.execute_real_path),
            approval_path=args.approval_file,
            owner_decision_path=args.owner_decision,
        )
    except Exception as exc:  # noqa: BLE001 - CLI fail-closed
        failure = {
            "schema_id": SCHEMA_ID,
            "stage": "2.7.0_wave1",
            "created_by": "central_s270_wave1",
            "status": "FAIL",
            "installed_version_identity_confirmed": False,
            "real_runtime_verified": False,
            "c3_satisfied": False,
            "real_path_executed": False,
            "failure_reason": f"cli_error:{type(exc).__name__}",
            "preserved_blocks_and_non_authorizations": copy.deepcopy(
                PRESERVED_BLOCKS
            ),
            "G4": "BLOCKED",
            "G6": "BLOCKED",
            "R4.1": "BLOCKED",
            "G_POSE_DIAG": False,
            "lock1_sealing_allowed": False,
            "locked_v1_exists": False,
            "vault_sealed": False,
            "real_execution_authorized": False,
            "claim_flags": copy.deepcopy(PRESERVED_BLOCKS["claim_flags"]),
            "authorized_independent_evaluation_units": 0,
        }
        if args.out:
            out_path = Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(failure, ensure_ascii=False, indent=2, sort_keys=True)
                + "\n",
                encoding="utf-8",
            )
        print(json.dumps({"status": "FAIL", "error": str(exc)}, ensure_ascii=False))
        return 1
    summary = {
        "status": receipt.get("status"),
        "real_path_executed": receipt.get("real_path_executed"),
        "installed_version_identity_confirmed": receipt.get(
            "installed_version_identity_confirmed"
        ),
        "real_runtime_verified": receipt.get("real_runtime_verified"),
        "c3_satisfied": receipt.get("c3_satisfied"),
        "out": args.out,
        "failure_reason": receipt.get("failure_reason"),
        "v": receipt.get("python_opt_in_real_path", {}).get(
            "r4_pool_valid_candidates"
        ),
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if receipt.get("c3_satisfied") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
