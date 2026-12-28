#!/usr/bin/env python3
"""Stage 2.5.5 W1 follow-up audit: P0-03 path portability and P1-02 source strategy.

This script is deterministic, stdlib-only (zero torch, zero network calls), and
writes a machine-verifiable non-sealing audit under:
  benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/
It never edits frozen Stage 2.5.3 evidence. Historical absolute paths remain
historical provenance; current-checkout validation uses trusted repo-relative
paths and actual SHA-256 comparison (P0-03).
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[2]
EVIDENCE_DIR = REPO_ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1"
CACHE_ROOT = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_5/w1")
SOURCES_DIR = CACHE_ROOT / "sources"

BRANCH = "codex/step11-s25-w1-g4"
TASK_START_HEAD = "0b0e940c7c09f5017cce0f776f2afa90296a1995"
P0_COMMIT = "ee449428fbcf4f75d89bf061da1951b8974c50d2"
SCHEMA_ID = "betelgeuze.stage11_stage2_5_5_w1_p0_p1_followup_audit/1.0.0"

FROZEN_JSON = {
    "baseline": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/"
        "step11_stage2_5_w1_g4_affinity_audit.json",
        "8e2923cee8e202514e5e1cbf03ce2b197b0ea76d201d6955932044f9c5c7f58e",
    ),
    "chembl": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/"
        "step11_stage2_5_1_w1_chembl_g4_audit.json",
        "35fc008929bdca908f73ed8df47821de11e1ebe2c2d58c1f234ce6acfb85a91b",
    ),
    "recovery": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w1/"
        "step11_stage2_5_2_w1_g4_recovery_audit.json",
        "ca62461fb6d06040541e277a64b60f9a48af0a8ffccd4d36e6ef12582c5733df",
    ),
    "stage253": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w1/"
        "step11_stage2_5_3_w1_p0_p1_audit.json",
        "2b1c3dc643875cb85b4f0b65e027640f04486ca22c308c3bfb88ef4552e6b693",
    ),
    "stage254": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w1/"
        "step11_stage2_5_4_w1_p1_source_verification_audit.json",
        "497fd96da074ffc131caca2710134b13b020de0f1cd4545b69c4fc90b7362a89",
    ),
}

FROZEN_FILE_HASHES = {
    "benchmarks/docking_search_v2/step11_stage2_5_3_w1_p0_p1_audit.py": (
        "88e4ed8fdce6465b3b7ef327a47427d8a7fd5ccc62f775fd338bab2a2fbbfcd1"
    ),
    "benchmarks/docking_search_v2/step11_stage2_5_4_w1_p1_source_verification_audit.py": (
        "30c084078fb854dc97700aaba727eeb2abe1e3458fccdd39cad408592cc212d5"
    ),
    "tests/unit/test_step11_stage2_5_3_w1_p0_p1_audit.py": (
        "5a5868a562ed9df8ec544eea17bddafb640e1796ec06b2def49fc7435190a1dd"
    ),
}

OUTPUT_BASENAMES = {
    "json": "step11_stage2_5_5_w1_p0_p1_followup_audit.json",
    "md": "step11_stage2_5_5_w1_p0_p1_followup_audit.md",
    "two_row_csv": "p1_two_row_evidence.csv",
    "access_csv": "p1_additional_access_attempts.csv",
    "source_strategy_csv": "p1_source_strategy.csv",
    "denominator_ledger_csv": "p1_denominator_ledger.csv",
    "contract_proposal_md": "step11_stage2_5_5_w1_contract_change_proposal.md",
}

EXPECTED_NEW_ACCESS_NAMES = {
    "paper2012_landing_full",
    "paper2012_landing_abs",
    "paper2012_supplementary",
}

P0_HELPER_FUNCTIONS = [
    "sha256_path",
    "_repo_relative_parts",
    "resolve_repo_artifact",
    "resolve_evidence_output",
]
P0_REGRESSION_TESTS = [
    "test_path_resolver_passes_for_relocated_checkout_with_provenance",
    "test_path_resolver_rejects_same_filename_in_other_directory",
    "test_path_resolver_rejects_changed_current_or_historical_content",
    "test_path_resolver_rejects_missing_artifact",
    "test_path_resolver_rejects_escape_and_symlink_outside_repo",
]

EXPECTED_SOURCE_IDS = [
    "BindingDB_direct",
    "RCSB_PDB",
    "ChEMBL_37",
    "LIT-PCBA",
    "Guide_to_Pharmacology_GtoPdb",
    "DrugBank",
    "BioLiP",
    "PubChem",
    "PDSP",
    "Binding_MOAD",
    "HiQBind",
    "PDBbind",
]

EXPECTED_TWO_ROWS = {
    410527: {
        "raw_line": 410528,
        "raw_sha256": "669b1ec63b22832ebb4744dc40205dd100ce969ddd7cc9161b40dffb3418dc23",
        "doi": "10.3109/14756366.2011.573480",
        "pmid": "21740101",
        "ki_nm": 145000.0,
        "pdb_id": "3I4A",
        "comp_id": "LN5",
        "pdb_doi": "10.1021/bi9007098",
        "pdb_pmid": "19663506",
        "pdb_year": "2009",
        "provided_inchikey": "ZYIBCZWVLDODOL-UHFFFAOYSA-N",
        "structure_inchikey": "ZYIBCZWVLDODOL-LURJTMIESA-N",
        "opposite_inchikey": "ZYIBCZWVLDODOL-ZCFIWIBFSA-N",
        "reported_labels": ["1d", "(8)"],
        "label_status": "UNKNOWN",
        "label_basis": (
            "BindingDB raw ligand label and PubChem synonym give 1d/(8), but the 2012 article "
            "full text is inaccessible; the 2009 paper numbering (13=L-IPO, 16=L-257) does not "
            "establish 2012 compound 1d/(8)."
        ),
        "label_abstract_or_patent_support": False,
        "label_primary_fulltext_confirmed": False,
        "contacts": 39,
        "structure_name": "N5-(1-iminopropyl)-L-ornithine",
    },
    410529: {
        "raw_line": 410530,
        "raw_sha256": "a46d15a535abdebd757d0ea7d1ea43270e7ce1e12839a71b1bffd05766b79e2b",
        "doi": "10.3109/14756366.2011.573480",
        "pmid": "21740101",
        "ki_nm": 13000.0,
        "pdb_id": "2JAJ",
        "comp_id": "D20",
        "pdb_doi": "10.1038/nm1543",
        "pdb_pmid": "17273169",
        "pdb_year": "2007",
        "provided_inchikey": "XMBSMMCPKFDGEO-UHFFFAOYSA-N",
        "structure_inchikey": "XMBSMMCPKFDGEO-ZETCQYMHSA-N",
        "opposite_inchikey": "XMBSMMCPKFDGEO-SSDOTTSWSA-N",
        "reported_labels": ["2a", "L-257"],
        "label_status": "MATCH",
        "label_basis": (
            "Accessible 2012 abstract explicitly identifies 2a = N(omega)-(2-methoxyethyl)-"
            "L-arginine (L-257); patent US8921421 and PubChem synonyms agree; primary 2012 full "
            "text remains unavailable."
        ),
        "label_abstract_or_patent_support": True,
        "label_primary_fulltext_confirmed": False,
        "contacts": 40,
        "structure_name": "N5-{imino[(2-methoxyethyl)amino]methyl}-L-ornithine",
    },
}

SOURCE_STRATEGY_CONFIG: dict[str, dict[str, Any]] = {
    "BindingDB_direct": {
        "priority_rank": 1,
        "route_class": "FROZEN_WHITELIST_ALLOWED_CURRENT_SNAPSHOT_AUDITED",
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_dev_only_Ki": 2,
        "confirmed_dev_only_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "diagnostic_not_counted": (
            "Frozen snapshot 2026-12: 93,088 direct rows -> 568 strict rows -> 381 groups -> "
            "6 clean = 4 baseline overlaps + 2 new rows (410527, 410529), both CONFLICT/dev-only."
        ),
        "quantitative_kd_ki_route": (
            "Only direct numeric binding affinities are usable; no IC50 substitution. Current "
            "snapshot yields 0 formal-eval increments; 2 dev-only Ki rows (145,000 and 13,000 nM)."
        ),
        "original_to_3d_correspondence": (
            "2/2 dev rows map to RCSB 3D S-coordinate ligands (3I4A-LN5, 2JAJ-D20; 39/40 contact "
            "residues); provided InChIKey has unspecified stereo (UHFFFAOYSA-N), not opposite R."
        ),
        "dedup_exposure_independent_split_requirement": (
            "Frozen baseline/recovery dedup and leakage scans retained; independent split is frozen "
            "in baseline, so the 2 new rows are never counted as formal eval. Any future release "
            "requires the same source-invariant, leakage, dedup, and pre-registered split checks."
        ),
        "existing_selection_recounted_as_new": False,
        "route_basis": (
            "Stage 2.5.2/2.5.4 observed funnel and frozen Stage 2.5 baseline; license allowed "
            "for direct curated records (CC BY 4.0)."
        ),
        "decision": "KEEP_FROZEN_SNAPSHOT; 0 new formal-eval rows; keep 2 rows DEV_ONLY",
        "next_action": (
            "No new acquisition on this snapshot. Re-audit only a future release or owner-approved "
            "protocol with source-invariant, original-label, 3D, leakage, and split checks."
        ),
    },
    "ChEMBL_37": {
        "priority_rank": 2,
        "route_class": "FROZEN_CONTRACT_REJECTED_LICENSE_AND_LEAKAGE",
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_dev_only_Ki": 0,
        "confirmed_dev_only_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "diagnostic_not_counted": (
            "2,064 activities/48 assays -> 406 strict Kd records -> 37 strict-3D valid records / "
            "18 PDBs / 18 groups; 3 conflicts; 15 kept groups all binding-site flagged and license-rejected."
        ),
        "quantitative_kd_ki_route": (
            "Strict Kd numeric diagnostic 406; Ki accepted 0; IC50 substitution 0. None are "
            "contract-eligible because license CC BY-SA 3.0 is rejected and all 15 kept groups leak."
        ),
        "original_to_3d_correspondence": (
            "Tested diagnostically: 37 valid records mapped to 18 PDBs; not usable under frozen "
            "contract due license and binding-site leakage; no clean groups."
        ),
        "dedup_exposure_independent_split_requirement": (
            "Dedup 37 records -> 18 groups (3 conflicts, 15 kept); leakage clean 0; split not advanced "
            "because no contract-eligible groups."
        ),
        "existing_selection_recounted_as_new": False,
        "route_basis": (
            "Frozen G4 whitelist rejects CC BY-SA 3.0; Stage 2.5.1/2.5.2 evidence shows 0 clean groups."
        ),
        "decision": "DO_NOT_ADOPT_UNDER_FROZEN_CONTRACT",
        "next_action": (
            "Close for current contract. Only a separate owner-approved contract change could reopen; "
            "even then current evidence gives 0 clean groups."
        ),
    },
    "RCSB_PDB": {
        "priority_rank": 3,
        "route_class": "STRUCTURE_ONLY_SUPPORT_NOT_AFFINITY_SOURCE",
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_dev_only_Ki": 0,
        "confirmed_dev_only_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "diagnostic_not_counted": "565 candidate PDBs; affinity source count 0; 3D support only.",
        "quantitative_kd_ki_route": "Kd 0, Ki 0; RCSB supplies structures/citations, not affinity values.",
        "original_to_3d_correspondence": (
            "CC0 1.0 3D source under frozen contract; supports 3I4A and 2JAJ coordinate identity "
            "(S configuration in all ligand copies)."
        ),
        "dedup_exposure_independent_split_requirement": (
            "PDB structures are used only after affinity rows exist; 565 candidate PDBs already "
            "screened in recovery/dedup pipeline; not counted as samples."
        ),
        "existing_selection_recounted_as_new": False,
        "route_basis": "Frozen whitelist allows RCSB_PDB (CC0 1.0) but strict Tier-A forbids 3D-only entries.",
        "decision": "KEEP_AS_3D_EVIDENCE_ONLY",
        "next_action": "Retain for 3D corroboration and citation checks; do not count as affinity source.",
    },
    "LIT-PCBA": {
        "priority_rank": 4,
        "route_class": "LEAKAGE_REFERENCE_ONLY_NOT_AFFINITY_SOURCE",
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_dev_only_Ki": 0,
        "confirmed_dev_only_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "diagnostic_not_counted": (
            "10 targets/20 files/1,565,523 ligands scanned for leakage; no affinity rows imported."
        ),
        "quantitative_kd_ki_route": "Kd 0, Ki 0; library compounds only, no curated Kd/Ki entries.",
        "original_to_3d_correspondence": "Not an affinity/structure mapping source; used for ligand exposure only.",
        "dedup_exposure_independent_split_requirement": (
            "Used in leakage scans: new2 ChEMBL/ligand exact overlap 0 and Tanimoto<0.85; recovered "
            "scan found overlaps that are already flagged in leakage audit."
        ),
        "existing_selection_recounted_as_new": False,
        "route_basis": "Stage 2.5.1/2.5.2/2.5.4 exposure scans; public benchmark cache, no confirmed commercial license.",
        "decision": "KEEP_AS_LEAKAGE_REFERENCE_ONLY",
        "next_action": "Never count as affinity samples; continue using for leakage/exposure checks.",
    },
    "Guide_to_Pharmacology_GtoPdb": {
        "priority_rank": 5,
        "route_class": "OUTSIDE_WHITELIST_POTENTIAL_KG_KI_ROUTE_UNACQUIRED",
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_dev_only_Ki": 0,
        "confirmed_dev_only_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "diagnostic_not_counted": "0 records acquired; outside frozen whitelist; UNKNOWN.",
        "quantitative_kd_ki_route": (
            "Potential curated quantitative Kd/Ki route; not yet verified or acquired; UNKNOWN count."
        ),
        "original_to_3d_correspondence": (
            "Would need PDB/3D ligand-to-target mapping and original-label checks before any count."
        ),
        "dedup_exposure_independent_split_requirement": (
            "No acquisition under frozen contract. If approved, pre-register dedup, leakage, and "
            "independent split before counting."
        ),
        "existing_selection_recounted_as_new": False,
        "route_basis": "Stage 2.5.4 terms check: ODbL 1.0/CC BY-SA 4.0, registration/agreement, commercial fees; no data acquired.",
        "decision": "OWNER_DECISION_REQUIRED; PROPOSAL_ONLY_NO_ACQUISITION",
        "next_action": (
            "First owner/license review if outside-whitelist expansion is desired; only after explicit "
            "approval run a bounded pilot: original-to-3D mapping, Kd/Ki separation, IC50 exclusion, "
            "dedup/exposure/split audit."
        ),
    },
    "PDBbind": {
        "priority_rank": 6,
        "route_class": "OUTSIDE_WHITELIST_POTENTIAL_3D_KG_KI_ROUTE_UNACQUIRED",
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_dev_only_Ki": 0,
        "confirmed_dev_only_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "diagnostic_not_counted": "0 records acquired; outside frozen whitelist; UNKNOWN.",
        "quantitative_kd_ki_route": (
            "Potential structure-linked Kd/Ki source; license/registration not verified in this run; "
            "must exclude IC50 and separate Kd vs Ki before counting."
        ),
        "original_to_3d_correspondence": (
            "Normally 3D-linked, but binding-site identity, ligand stereochemistry, and target "
            "sequence mapping must be independently verified; UNKNOWN until audited."
        ),
        "dedup_exposure_independent_split_requirement": (
            "No acquisition under frozen contract. If approved, run source-invariant, leakage, "
            "dedup, and pre-registered independent split checks before any count."
        ),
        "existing_selection_recounted_as_new": False,
        "route_basis": "Stage 2.5.4: terms not verified; historically academic registration/commercial licensing; no data acquired.",
        "decision": "OWNER_DECISION_REQUIRED; PROPOSAL_ONLY_NO_ACQUISITION",
        "next_action": (
            "Owner/license/cost review first; if approved, bounded pilot with strict Tier-A filters "
            "and no counting until clean Kd/Ki samples pass dedup, leakage, and split."
        ),
    },
    "HiQBind": {
        "priority_rank": 7,
        "route_class": "OUTSIDE_WHITELIST_UNVERIFIED_NO_ACQUISITION",
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_dev_only_Ki": 0,
        "confirmed_dev_only_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "diagnostic_not_counted": "0 records acquired; terms/data schema unverified; UNKNOWN.",
        "quantitative_kd_ki_route": "Potential source but count and Kd/Ki availability UNKNOWN.",
        "original_to_3d_correspondence": "Not audited; must verify original-to-3D mapping before use.",
        "dedup_exposure_independent_split_requirement": (
            "No acquisition; dedup/exposure/split audit required if ever approved."
        ),
        "existing_selection_recounted_as_new": False,
        "route_basis": "Stage 2.5.4: not verified in this run; outside frozen whitelist uncertainty.",
        "decision": "OWNER_DECISION_REQUIRED; PROPOSAL_ONLY_NO_ACQUISITION",
        "next_action": "Verify official license/terms and schema only under owner-approved contract process; do not acquire or count now.",
    },
    "DrugBank": {
        "priority_rank": 8,
        "route_class": "OUTSIDE_WHITELIST_LICENSE_RESTRICTED_UNACQUIRED",
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_dev_only_Ki": 0,
        "confirmed_dev_only_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "diagnostic_not_counted": "0 records acquired; license restrictions; UNKNOWN.",
        "quantitative_kd_ki_route": "Potential drug/affinity metadata but exact Kd/Ki coverage UNKNOWN; license restricted.",
        "original_to_3d_correspondence": "Not audited; would require PDB mapping and original-label validation.",
        "dedup_exposure_independent_split_requirement": "No acquisition; pre-registered dedup/exposure/split required if ever approved.",
        "existing_selection_recounted_as_new": False,
        "route_basis": "Stage 2.5.4: academic eligibility restrictions, paid commercial license, mixed CC BY-NC/CC0 subset.",
        "decision": "LOWER_PRIORITY_OWNER_DECISION_ONLY",
        "next_action": "Do not acquire; consider only if GtoPdb/PDBbind are declined or owner approves paid/eligible license.",
    },
    "BioLiP": {
        "priority_rank": 9,
        "route_class": "OUTSIDE_WHITELIST_SECONDARY_AGGREGATOR_UNACQUIRED",
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_dev_only_Ki": 0,
        "confirmed_dev_only_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "diagnostic_not_counted": "0 records acquired; secondary aggregator; UNKNOWN.",
        "quantitative_kd_ki_route": "Secondary aggregator metadata; original source and Kd/Ki quantities UNKNOWN.",
        "original_to_3d_correspondence": "Not audited; must trace to primary source and 3D evidence before any use.",
        "dedup_exposure_independent_split_requirement": "No acquisition; original-source dedup/exposure/split required if ever approved.",
        "existing_selection_recounted_as_new": False,
        "route_basis": "Stage 2.5.4: free for non-commercial research, aggregates other DBs; not a primary affinity source.",
        "decision": "LOWER_PRIORITY_OWNER_DECISION_ONLY",
        "next_action": "Do not acquire; prefer primary sources with explicit licenses if owner approves expansion.",
    },
    "PubChem": {
        "priority_rank": 10,
        "route_class": "AUXILIARY_METADATA_IDENTITY_ONLY",
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_dev_only_Ki": 0,
        "confirmed_dev_only_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "diagnostic_not_counted": "2 CIDs verified for P0 metadata; affinity count 0.",
        "quantitative_kd_ki_route": "Kd 0, Ki 0 as independent samples; PubChem mirrors BindingDB/other sources.",
        "original_to_3d_correspondence": "Used for CID/SID/stereo metadata checks only; not independent 3D proof.",
        "dedup_exposure_independent_split_requirement": "Auxiliary only; never count as independent samples due mirroring.",
        "existing_selection_recounted_as_new": False,
        "route_basis": "Stage 2.5.4: US Gov content public domain with attribution, third-party restrictions; auxiliary metadata only.",
        "decision": "AUXILIARY_METADATA_ONLY_NO_WHITELIST_CHANGE",
        "next_action": "Use only for identity/metadata cross-checks; never as new independent affinity rows.",
    },
    "PDSP": {
        "priority_rank": 11,
        "route_class": "UNAVAILABLE_ANOMALY_UNVERIFIED",
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_dev_only_Ki": 0,
        "confirmed_dev_only_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "diagnostic_not_counted": "0 records acquired; prior 404/16-byte anomaly; UNKNOWN.",
        "quantitative_kd_ki_route": "Kd/Ki availability UNKNOWN; endpoint anomaly unresolved.",
        "original_to_3d_correspondence": "Not audited due unavailable endpoint.",
        "dedup_exposure_independent_split_requirement": "No acquisition; all checks required if endpoint later verified.",
        "existing_selection_recounted_as_new": False,
        "route_basis": "Stage 2.5.4: access page unavailable/anomalous; not verified.",
        "decision": "REJECT_OR_KEEP_UNVERIFIED_NO_RETRY",
        "next_action": "Keep UNKNOWN; do not retry without a verified official endpoint and owner-approved route.",
    },
    "Binding_MOAD": {
        "priority_rank": 12,
        "route_class": "UNAVAILABLE_ANOMALY_UNVERIFIED",
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_dev_only_Ki": 0,
        "confirmed_dev_only_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "diagnostic_not_counted": "0 records acquired; prior wrong-site/endpoint anomaly; UNKNOWN.",
        "quantitative_kd_ki_route": "Kd/Ki availability UNKNOWN; site identity unverified.",
        "original_to_3d_correspondence": "Not audited due unavailable/wrong-site endpoint.",
        "dedup_exposure_independent_split_requirement": "No acquisition; all checks required if endpoint later verified.",
        "existing_selection_recounted_as_new": False,
        "route_basis": "Stage 2.5.4: endpoint anomaly/wrong site; not verified.",
        "decision": "REJECT_OR_KEEP_UNVERIFIED_NO_RETRY",
        "next_action": "Keep UNKNOWN; do not retry without verifying official site identity and owner-approved route.",
    },
}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object in {path}")
    return value


def load_frozen_json_sources(repo_root: Path = REPO_ROOT) -> dict[str, dict[str, Any]]:
    loaded: dict[str, dict[str, Any]] = {}
    for name, (relative_path, expected_sha) in FROZEN_JSON.items():
        path = repo_root / relative_path
        if not path.is_file():
            raise FileNotFoundError(f"frozen source missing: {relative_path}")
        actual_sha = sha256_path(path)
        if actual_sha != expected_sha:
            raise ValueError(
                f"frozen source SHA mismatch for {relative_path}: "
                f"expected {expected_sha}, got {actual_sha}"
            )
        loaded[name] = {
            "relative_path": relative_path,
            "absolute_path": str(path),
            "sha256": actual_sha,
            "bytes": path.stat().st_size,
            "payload": _read_json(path),
        }
    return loaded


def verify_frozen_file_hashes(repo_root: Path = REPO_ROOT) -> dict[str, str]:
    checked: dict[str, str] = {}
    for relative_path, expected_sha in FROZEN_FILE_HASHES.items():
        path = repo_root / relative_path
        if not path.is_file():
            raise FileNotFoundError(f"frozen file missing: {relative_path}")
        actual_sha = sha256_path(path)
        if actual_sha != expected_sha:
            raise ValueError(
                f"frozen file SHA mismatch for {relative_path}: "
                f"expected {expected_sha}, got {actual_sha}"
            )
        checked[relative_path] = actual_sha
    return checked


def load_additional_access_attempts(
    sources_dir: Path = SOURCES_DIR,
    stage254_access_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Read the three additional publisher access attempts from the local cache."""
    tsv_path = sources_dir / "access_attempts.tsv"
    if not tsv_path.is_file():
        raise FileNotFoundError(f"additional access attempt manifest missing: {tsv_path}")
    prior_urls = {str(entry.get("url", "")) for entry in (stage254_access_log or [])}
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line in tsv_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) != 4:
            raise ValueError(f"malformed access_attempts.tsv row: {line!r}")
        name, status_text, url, size_text = parts
        if name in seen:
            raise ValueError(f"duplicate access attempt name: {name}")
        seen.add(name)
        status = int(status_text)
        expected_size = int(size_text)
        body_path = sources_dir / f"{name}.body"
        err_path = sources_dir / f"{name}.curl_err"
        if not body_path.is_file():
            raise FileNotFoundError(f"access attempt body missing: {body_path}")
        body = body_path.read_bytes()
        if len(body) != expected_size:
            raise ValueError(
                f"access attempt size mismatch for {name}: expected {expected_size}, got {len(body)}"
            )
        body_text = body.decode("utf-8", errors="replace")
        lowered = body_text.lower()
        cloudflare_challenge = "just a moment" in lowered or "cf-chl" in lowered
        content_is_article = (
            status == 200
            and not cloudflare_challenge
            and len(body) > 1024
            and ("<article" in lowered or "<main" in lowered)
        )
        if cloudflare_challenge:
            observed = "HTTP 403 Cloudflare 'Just a moment...' challenge HTML; no article text"
        elif status == 403:
            observed = "HTTP 403 response; no article text"
        elif content_is_article:
            observed = "HTTP 200 page body; article markers present (requires manual verification)"
        else:
            observed = f"HTTP {status} response; no verified article or supplement content"
        repeated = url in prior_urls
        rows.append(
            {
                "artifact_id": name,
                "url": url,
                "http_status": status,
                "observed_content": observed,
                "full_text_obtained": bool(content_is_article),
                "body_bytes": len(body),
                "body_sha256": sha256_bytes(body),
                "local_cache_path": str(body_path),
                "curl_err_path": str(err_path),
                "curl_err_sha256": sha256_path(err_path) if err_path.is_file() else None,
                "checked_at_utc_date": datetime.fromtimestamp(
                    body_path.stat().st_mtime, timezone.utc
                ).strftime("%Y-%m-%d"),
                "repeated_previous_failed_url": repeated,
                "license_or_terms": "Public publisher landing page; no article content obtained",
                "notes": (
                    "New untried route (not an exact URL previously in Stage 2.5.4 log); "
                    "Cloudflare block, no full text/supplement."
                ),
            }
        )
    names = {row["artifact_id"] for row in rows}
    if names != EXPECTED_NEW_ACCESS_NAMES:
        raise ValueError(
            f"additional access attempts mismatch: expected {sorted(EXPECTED_NEW_ACCESS_NAMES)}, "
            f"got {sorted(names)}"
        )
    repeated_urls = sorted(row["url"] for row in rows if row["repeated_previous_failed_url"])
    if repeated_urls:
        raise ValueError(f"repeated previously failed URLs: {repeated_urls}")
    full_text_rows = [row["artifact_id"] for row in rows if row["full_text_obtained"]]
    status_counts: dict[str, int] = {}
    for row in rows:
        key = str(row["http_status"])
        status_counts[key] = status_counts.get(key, 0) + 1
    return {
        "attempt_manifest_path": str(tsv_path),
        "attempt_manifest_sha256": sha256_path(tsv_path),
        "stage254_access_log_existing_entries": len(stage254_access_log or []),
        "existing_failed_urls_retried": bool(repeated_urls),
        "repeated_urls": repeated_urls,
        "attempts": rows,
        "summary": {
            "attempted_count": len(rows),
            "http_status_counts": status_counts,
            "full_text_obtained_count": len(full_text_rows),
            "full_text_obtained_artifact_ids": full_text_rows,
            "supplement_obtained": False,
            "author_manuscript_obtained": False,
            "new_urls_overlap_stage254_log": [],
            "new_routes_not_exact_prior_failures": True,
            "label_unknown_preserved_for_410527": True,
            "additional_label_evidence_for_410527": None,
            "conclusion": (
                "Three new publisher routes attempted once each; all HTTP 403 Cloudflare challenge "
                "HTML. No full text, supplement, or author manuscript obtained. Existing failed URLs "
                "were not retried. 410527 label 1d/(8) remains UNKNOWN."
            ),
        },
    }


def classify_key_relation(provided_key: str, structure_key: str) -> str:
    """Classify the relationship without treating unspecified stereo as opposite proof."""
    if not provided_key or not structure_key:
        raise ValueError("InChIKey values must be non-empty")
    if provided_key == structure_key:
        return "MATCH"
    if provided_key.endswith("-UHFFFAOYSA-N") and not structure_key.endswith("-UHFFFAOYSA-N"):
        return "CONFLICT_UNSPECIFIED_VS_STRUCTURE_STEREO"
    if structure_key.endswith("-UHFFFAOYSA-N"):
        return "CONFLICT_STRUCTURE_UNSPECIFIED"
    return "CONFLICT_DISTINCT_STEREO_KEYS"


def validate_two_row_evidence(rows: list[dict[str, Any]]) -> None:
    """Fail closed if the two-row evidence lacks a required distinction."""
    if len(rows) != 2:
        raise ValueError(f"expected exactly 2 rows, got {len(rows)}")
    by_row = {int(row["row_number"]): row for row in rows}
    if set(by_row) != set(EXPECTED_TWO_ROWS):
        raise ValueError(f"unexpected row numbers: {sorted(by_row)}")
    for row_number, expected in EXPECTED_TWO_ROWS.items():
        row = by_row[row_number]
        checks = [
            (row["provided_vs_structure_key_mismatch"], "CONFLICT_UNSPECIFIED_VS_STRUCTURE_STEREO"),
            (row["provided_stereo_status"], "UNSPECIFIED"),
            (row["structure_stereo"], "S"),
            (row["opposite_enantiomer_experimentally_proven"], False),
            (row["structure_inchikey"], expected["structure_inchikey"]),
            (row["provided_inchikey"], expected["provided_inchikey"]),
            (row["opposite_enantiomer_inchikey"], expected["opposite_inchikey"]),
            (row["compound_number_label_status"], expected["label_status"]),
            (row["experimental_stereochemistry_confirmation"], "UNCONFIRMED"),
            (row["disposition"], "DEV_ONLY_NOT_PROMOTED"),
            (row["g4_eligible"], False),
            (row["formal_eval_increment_ki"], 0),
            (row["formal_eval_increment_kd"], 0),
        ]
        for actual, wanted in checks:
            if actual != wanted:
                raise ValueError(
                    f"row {row_number} validation failed for {wanted!r}: got {actual!r}"
                )
        for key in ("doi", "pmid", "pdb_id", "pdb_citation_doi", "pdb_citation_pmid"):
            if not row.get(key):
                raise ValueError(f"row {row_number} missing required identifier {key}")
        if row["key_relation_rule"] not in {
            "CONFLICT_UNSPECIFIED_VS_STRUCTURE_STEREO",
            "MATCH",
            "CONFLICT_DISTINCT_STEREO_KEYS",
            "CONFLICT_STRUCTURE_UNSPECIFIED",
        }:
            raise ValueError(f"row {row_number} has invalid key relation rule")


def build_two_row_evidence(stage254_payload: dict[str, Any]) -> dict[str, Any]:
    primary_rows = {
        int(row["row_number"]): row
        for row in stage254_payload.get("primary_rows", [])
        if isinstance(row, dict) and "row_number" in row
    }
    if set(primary_rows) != set(EXPECTED_TWO_ROWS):
        raise ValueError(f"Stage 2.5.4 primary rows mismatch: {sorted(primary_rows)}")
    rows: list[dict[str, Any]] = []
    for row_number in sorted(EXPECTED_TWO_ROWS):
        expected = EXPECTED_TWO_ROWS[row_number]
        source_row = primary_rows[row_number]
        identifiers = source_row["identifiers"]
        affinity = source_row["bindingdb_affinity_row"]
        labels = source_row["bindingdb_ligand_labels"]
        stereo = source_row["stereochemistry_layers"]
        structure = source_row["independent_structure_layers"]
        pdb_3d = structure["pdb_3d"]
        ccd = structure["ccd"]
        citation = source_row["pdb_citation_cross_checks"]
        cross = source_row["primary_source_cross_checks"]
        raw = source_row["raw_extraction"]
        if identifiers["article_doi"] != expected["doi"]:
            raise ValueError(f"row {row_number} DOI mismatch")
        if identifiers["pmid"] != expected["pmid"]:
            raise ValueError(f"row {row_number} PMID mismatch")
        if float(affinity["ki_nm_parsed"]) != expected["ki_nm"]:
            raise ValueError(f"row {row_number} Ki mismatch")
        if affinity["assay_type"] != "Ki" or affinity["relative_relation"] != "=":
            raise ValueError(f"row {row_number} is not direct numeric '=' Ki")
        if not affinity["not_ic50_substitution"]:
            raise ValueError(f"row {row_number} flagged IC50 substitution")
        if raw["raw_tsv_row_sha256"] != expected["raw_sha256"]:
            raise ValueError(f"row {row_number} raw row SHA mismatch")
        if raw["file_line_number"] != expected["raw_line"]:
            raise ValueError(f"row {row_number} raw line mismatch")
        if pdb_3d["pdb_id"] != expected["pdb_id"] or ccd["comp_id"] != expected["comp_id"]:
            raise ValueError(f"row {row_number} structure mapping mismatch")
        if citation["pdb_cif_citation"]["doi"] != expected["pdb_doi"]:
            raise ValueError(f"row {row_number} PDB citation DOI mismatch")
        if citation["pdb_cif_citation"]["pmid"] != expected["pdb_pmid"]:
            raise ValueError(f"row {row_number} PDB citation PMID mismatch")
        if stereo["provided_inchikey"] != expected["provided_inchikey"]:
            raise ValueError(f"row {row_number} provided InChIKey mismatch")
        if stereo["rdkit_inchikey"] != expected["structure_inchikey"]:
            raise ValueError(f"row {row_number} structure InChIKey mismatch")
        if stereo["opposite_enantiomer_inchikey"] != expected["opposite_inchikey"]:
            raise ValueError(f"row {row_number} opposite enantiomer key mismatch")
        if ccd["ideal_coordinate_inchikey"] != expected["structure_inchikey"]:
            raise ValueError(f"row {row_number} CCD ideal key mismatch")
        if labels["reported_labels"] != expected["reported_labels"]:
            raise ValueError(f"row {row_number} reported labels mismatch")
        if labels["label_status"] != expected["label_status"]:
            raise ValueError(f"row {row_number} label status mismatch")
        if int(identifiers["mapped_active_site_residue_count_5A"]) != expected["contacts"]:
            raise ValueError(f"row {row_number} contact count mismatch")
        if source_row["verdict"] != "CONFLICT" or source_row["disposition"] != "DEV_ONLY_NOT_PROMOTED":
            raise ValueError(f"row {row_number} not marked CONFLICT/dev-only")
        key_relation = classify_key_relation(
            expected["provided_inchikey"], expected["structure_inchikey"]
        )
        key_relation_opposite = classify_key_relation(
            expected["opposite_inchikey"], expected["structure_inchikey"]
        )
        rows.append(
            {
                "row_number": row_number,
                "bindingdb_record_id": source_row["bdb_record_id"],
                "raw_tsv_line_number": expected["raw_line"],
                "raw_tsv_row_sha256": expected["raw_sha256"],
                "doi": expected["doi"],
                "pmid": expected["pmid"],
                "publication_date_raw": identifiers["publication_date"],
                "provided_bindingdb_snapshot": "BindingDB_All_202612",
                "assay_type": "Ki",
                "ki_nm": expected["ki_nm"],
                "unit": "nM",
                "relative_relation": "=",
                "ic50_substitution": False,
                "ph": affinity["ph"],
                "temperature_c_raw": affinity["temperature_c_raw"],
                "pdb_id": expected["pdb_id"],
                "comp_id": expected["comp_id"],
                "structure_name": expected["structure_name"],
                "pdb_citation_doi": expected["pdb_doi"],
                "pdb_citation_pmid": expected["pdb_pmid"],
                "pdb_citation_year": expected["pdb_year"],
                "provided_inchikey": expected["provided_inchikey"],
                "provided_stereo_status": "UNSPECIFIED",
                "raw_cxsmiles_relative_flag": "|r|",
                "structure_inchikey": expected["structure_inchikey"],
                "structure_stereo": "S",
                "opposite_enantiomer_inchikey": expected["opposite_inchikey"],
                "opposite_enantiomer_experimentally_proven": False,
                "key_relation_rule": key_relation,
                "opposite_key_relation_rule": key_relation_opposite,
                "provided_vs_structure_key_mismatch": key_relation,
                "unspecified_stereo_interpretation": (
                    "Provided InChIKey has no stereo layer and is NOT proof of the opposite R "
                    "enantiomer; S key is supported by independent 3D/CCD/PubChem/patent layers; "
                    "experimental stereochemistry of the 2012 solution sample remains UNCONFIRMED."
                ),
                "reported_labels": expected["reported_labels"],
                "compound_number_label_status": expected["label_status"],
                "compound_number_evidence": expected["label_basis"],
                "compound_number_abstract_or_patent_support": expected["label_abstract_or_patent_support"],
                "compound_number_primary_fulltext_confirmed": expected["label_primary_fulltext_confirmed"],
                "experimental_stereochemistry_confirmation": "UNCONFIRMED",
                "experimental_stereochemistry_note": (
                    "3D/CCD/PubChem/patent layers support the S structure; 2012 publisher full "
                    "text/supplement unavailable, so original experimental stereo statement is UNCONFIRMED."
                ),
                "structure_mapping_sources_agreeing": [
                    "rdkit_cxsmiles",
                    "ccd_ideal",
                    "pdb_3d_coordinates",
                    "pubchem_cid",
                ],
                "structure_mapping_source_count": 4,
                "pdb_3d_ligand_copy_count": len(pdb_3d["copies"]),
                "pdb_coordinate_stereo": cross["pdb_coordinate_verdict"],
                "mapped_contact_residues_5a": expected["contacts"],
                "mapping_status": "MATCH_S_STRUCTURE_BUT_SOURCE_INVARIANT_CONFLICT",
                "disposition": "DEV_ONLY_NOT_PROMOTED",
                "formal_eval_increment_ki": 0,
                "formal_eval_increment_kd": 0,
                "g4_eligible": False,
                "promotion_blockers": [
                    "provided_vs_structure_key_conflict",
                    "experimental_stereochemistry_unconfirmed",
                    *(["compound_number_label_unknown"] if expected["label_status"] == "UNKNOWN" else []),
                    "primary_2012_fulltext_unavailable",
                ],
            }
        )
    validate_two_row_evidence(rows)
    summary = {
        "total_rows": 2,
        "ki_rows": 2,
        "kd_rows": 0,
        "ic50_rows": 0,
        "provided_inchikey_unspecified_rows": 2,
        "provided_vs_structure_key_conflict_rows": 2,
        "structure_s_independently_confirmed_rows": 2,
        "experimental_stereochemistry_confirmed_rows": 0,
        "experimental_stereochemistry_unconfirmed_rows": 2,
        "opposite_enantiomer_experimentally_proven_rows": 0,
        "compound_number_label_match_rows": 1,
        "compound_number_label_unknown_rows": 1,
        "compound_number_abstract_or_patent_supported_rows": 1,
        "compound_number_primary_fulltext_confirmed_rows": 0,
        "dev_only_rows": 2,
        "g4_eligible_rows": 0,
        "formal_eval_increment_ki": 0,
        "formal_eval_increment_kd": 0,
        "unconfirmed_quantity_summary": {
            "label_unknown_rows": 1,
            "experimental_stereochemistry_unconfirmed_rows": 2,
            "primary_2012_fulltext_unavailable_rows": 2,
            "opposite_enantiomer_is_not_proven": True,
            "new_formal_eval_samples_confirmed": 0,
        },
    }
    return {
        "rows": rows,
        "summary": summary,
        "key_rule_note": (
            "Unspecified InChIKey (UHFFFAOYSA-N) is separated from the S structure key; it is not "
            "evidence for the opposite R enantiomer. Opposite keys shown are synthetic "
            "counterexamples only; no experimental opposite-enantiomer claim is made."
        ),
    }


def build_p0_path_portability_regression(
    stage253_payload: dict[str, Any],
    repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    test_path = repo_root / "tests/unit/test_step11_stage2_5_3_w1_p0_p1_audit.py"
    test_text = test_path.read_text(encoding="utf-8")
    missing_helpers = [name for name in P0_HELPER_FUNCTIONS if name not in test_text]
    missing_regressions = [name for name in P0_REGRESSION_TESTS if f"def {name}(" not in test_text]
    if missing_helpers or missing_regressions:
        raise ValueError(
            f"P0 helpers missing={missing_helpers}; regression tests missing={missing_regressions}"
        )
    test_names = sorted(re.findall(r"^def (test_[A-Za-z0-9_]+)\(", test_text, flags=re.MULTILINE))
    absolute_paths: list[str] = []
    for entry in stage253_payload.get("source_provenance", []):
        if (
            isinstance(entry, dict)
            and isinstance(entry.get("local_path"), str)
            and entry["local_path"]
        ):
            absolute_paths.append(entry["local_path"])
    for value in stage253_payload.get("evidence_outputs", {}).values():
        if isinstance(value, str):
            absolute_paths.append(value)
    if not absolute_paths or not all(Path(value).is_absolute() for value in absolute_paths):
        raise ValueError("frozen Stage 2.5.3 historical absolute provenance is not intact")
    return {
        "p0_commit": P0_COMMIT,
        "p0_commit_subject": "Fix W1 P0-03 portable repo-relative provenance path validation",
        "task_start_head": TASK_START_HEAD,
        "branch": BRANCH,
        "modified_file": "tests/unit/test_step11_stage2_5_3_w1_p0_p1_audit.py",
        "modified_file_sha256": sha256_path(test_path),
        "frozen_stage253_evidence_sha256": FROZEN_JSON["stage253"][1],
        "frozen_historical_absolute_path_count": len(absolute_paths),
        "frozen_historical_absolute_paths_preserved": True,
        "helper_functions_added": P0_HELPER_FUNCTIONS,
        "regression_tests_added": P0_REGRESSION_TESTS,
        "test_function_count": len(test_names),
        "test_function_names": test_names,
        "original_checkout_reproduction": {
            "path_schema_before_fix": "joins historical absolute path under current checkout",
            "central_report": {
                "passed": 224,
                "total": 225,
                "failure": (
                    "AssertionError at test_step11_stage2_5_3_w1_p0_p1_audit.py:472 comparing "
                    "historical absolute path string with relocated checkout path"
                ),
            },
            "instantiated_old_failure_on_temp_copy": {
                "temp_copy_path": "/tmp/w255_p0_copy",
                "result_before_fix": "1 failed, 11 passed",
                "failure_line": 472,
                "error": "AssertionError: historical absolute path != copied-root resolved path",
            },
        },
        "relocated_checkout_after_fix": {
            "temp_copy_path": "/tmp/w255_p0_copy",
            "command": (
                "python3 -m pytest -q "
                "/tmp/w255_p0_copy/tests/unit/test_step11_stage2_5_3_w1_p0_p1_audit.py"
            ),
            "result": "17 passed",
            "passed": 17,
            "failed": 0,
        },
        "original_checkout_after_fix": {
            "command": (
                "python3 -m pytest -q "
                "tests/unit/test_step11_stage2_5_3_w1_p0_p1_audit.py"
            ),
            "result": "17 passed",
            "passed": 17,
            "failed": 0,
        },
        "path_policy": (
            "Frozen historical absolute paths are kept only as provenance; current artifacts are "
            "located through a trusted repo-relative path, resolved against the current checkout, "
            "confined under repo root (no escape/symlink), verified by actual SHA-256, and checked "
            "that the recorded provenance path suffix and content SHA agree."
        ),
        "fail_closed_cases_covered": [
            "original checkout passes",
            "temp copied checkout passes",
            "same filename in another directory fails",
            "current or historical content changed fails",
            "missing artifact fails",
            "absolute-path escape and symlink escape fail",
        ],
    }


def build_source_strategy(
    stage254_sources: list[dict[str, Any]],
) -> dict[str, Any]:
    by_source = {str(source["source_id"]): source for source in stage254_sources}
    if sorted(by_source) != sorted(EXPECTED_SOURCE_IDS):
        raise ValueError(
            f"Stage 2.5.4 source set mismatch: expected {sorted(EXPECTED_SOURCE_IDS)}, "
            f"got {sorted(by_source)}"
        )
    rows: list[dict[str, Any]] = []
    for source_id in sorted(EXPECTED_SOURCE_IDS, key=lambda x: SOURCE_STRATEGY_CONFIG[x]["priority_rank"]):
        source = by_source[source_id]
        config = SOURCE_STRATEGY_CONFIG[source_id]
        formal_ki = int(config["confirmed_new_formal_Ki"])
        formal_kd = int(config["confirmed_new_formal_Kd"])
        dev_ki = int(config["confirmed_dev_only_Ki"])
        dev_kd = int(config["confirmed_dev_only_Kd"])
        total_formal = formal_ki + formal_kd
        rows.append(
            {
                "priority_rank": int(config["priority_rank"]),
                "source_id": source_id,
                "route_class": config["route_class"],
                "license_or_terms": source.get("license_or_terms"),
                "cost_effort": source.get("cost_effort"),
                "commercial_use": source.get("commercial_use"),
                "contract_whitelist_status_stage254": source.get("contract_whitelist_status"),
                "affinity_evidence_status_stage254": source.get("affinity_evidence_status"),
                "observed_denominator_stage254": source.get("observed_denominator"),
                "stage254_decision": source.get("decision"),
                "stage254_recommendation": source.get("recommendation"),
                "confirmed_new_formal_Ki": formal_ki,
                "confirmed_new_formal_Kd": formal_kd,
                "confirmed_dev_only_Ki": dev_ki,
                "confirmed_dev_only_Kd": dev_kd,
                "confirmed_new_eligible_samples_total": total_formal,
                "new_eligible_samples_total_is_zero": total_formal == 0,
                "diagnostic_not_counted": config["diagnostic_not_counted"],
                "quantitative_kd_ki_route": config["quantitative_kd_ki_route"],
                "original_to_3d_correspondence": config["original_to_3d_correspondence"],
                "dedup_exposure_independent_split_requirement": config[
                    "dedup_exposure_independent_split_requirement"
                ],
                "existing_selection_recounted_as_new": bool(
                    config["existing_selection_recounted_as_new"]
                ),
                "route_basis": config["route_basis"],
                "decision": config["decision"],
                "next_action": config["next_action"],
            }
        )
    summary = {
        "total_sources_compared": len(rows),
        "ranked_order_for_actual_new_samples": [row["source_id"] for row in rows],
        "frozen_whitelist_allowed_sources": ["BindingDB_direct", "RCSB_PDB"],
        "sources_with_confirmed_new_formal_eval_samples": [
            row["source_id"] for row in rows if row["confirmed_new_eligible_samples_total"] > 0
        ],
        "sources_with_confirmed_dev_only_candidates": [
            row["source_id"] for row in rows if row["confirmed_dev_only_Ki"] + row["confirmed_dev_only_Kd"] > 0
        ],
        "total_confirmed_new_formal_Ki": sum(row["confirmed_new_formal_Ki"] for row in rows),
        "total_confirmed_new_formal_Kd": sum(row["confirmed_new_formal_Kd"] for row in rows),
        "total_confirmed_dev_only_Ki": sum(row["confirmed_dev_only_Ki"] for row in rows),
        "total_confirmed_dev_only_Kd": sum(row["confirmed_dev_only_Kd"] for row in rows),
        "confirmed_new_eligible_samples_total": sum(
            row["confirmed_new_eligible_samples_total"] for row in rows
        ),
        "existing_selection_recounted_as_new": False,
        "no_new_samples_found_statement": (
            "Across all 12 sources, confirmed new contract-eligible formal-evaluation samples = 0. "
            "The only new records are 2 BindingDB DEV_ONLY Ki rows (410527, 410529), both CONFLICT "
            "and unpromoted; existing clean 6 are a re-analysis of the frozen snapshot and are not "
            "counted as new."
        ),
    }
    if summary["confirmed_new_eligible_samples_total"] != 0:
        raise ValueError("source strategy cannot report positive new eligible samples under frozen contract")
    return {"summary": summary, "sources": rows}


def _ledger_row(
    section: str,
    metric: str,
    numerator: int | None,
    denominator: int | None,
    value: int | float | None,
    drop_reason: str,
    notes: str,
) -> dict[str, Any]:
    return {
        "section": section,
        "metric": metric,
        "numerator": "" if numerator is None else numerator,
        "denominator": "" if denominator is None else denominator,
        "value": "" if value is None else value,
        "drop_reason": drop_reason,
        "notes": notes,
    }


def build_denominator_ledger(
    frozen: dict[str, dict[str, Any]],
    access: dict[str, Any],
    two_row_summary: dict[str, Any],
) -> list[dict[str, Any]]:
    access_summary = access["summary"]
    recovery = frozen["recovery"]["payload"]
    bdb = recovery["bindingdb_recovered_audit"]
    chembl_funnel = recovery["chembl_funnel"]
    chembl_1 = frozen["chembl"]["payload"]
    strict_1 = chembl_1["strict_3d_ligand_target_audit"]
    gate_1 = chembl_1["g4_gate_result"]
    ledger: list[dict[str, Any]] = []

    def add(*args: Any, **kwargs: Any) -> None:
        ledger.append(_ledger_row(*args, **kwargs))

    # Official evaluation baseline and current increment.
    add(
        "official_eval",
        "baseline_official_Ki",
        2,
        200,
        2,
        "shortfall_198_of_200",
        "Frozen Stage 2.5 official baseline Ki count; not changed by this audit.",
    )
    add(
        "official_eval",
        "baseline_official_Kd",
        0,
        200,
        0,
        "shortfall_200_of_200",
        "Frozen Stage 2.5 official baseline Kd count; not changed by this audit.",
    )
    add(
        "official_eval",
        "new_formal_eval_increment_Ki",
        0,
        None,
        0,
        "none_eligible",
        "No new eligible Tier-A Ki sample in Stage 2.5.5.",
    )
    add(
        "official_eval",
        "new_formal_eval_increment_Kd",
        0,
        None,
        0,
        "none_eligible",
        "No new eligible Tier-A Kd sample in Stage 2.5.5.",
    )
    add(
        "official_eval",
        "total_formal_eval_Ki_after_audit",
        2,
        200,
        2,
        "shortfall_198_of_200",
        "Unchanged 2/200; G4 remains BLOCKED.",
    )
    add(
        "official_eval",
        "total_formal_eval_Kd_after_audit",
        0,
        200,
        0,
        "shortfall_200_of_200",
        "Unchanged 0/200; G4 remains BLOCKED.",
    )

    # BindingDB recovery funnel from frozen Stage 2.5.2 evidence.
    add(
        "bindingdb_recovery_funnel",
        "direct_rows_input",
        None,
        None,
        chembl_1["chembl_source_and_provenance"].get("raw_bindingdb_rows_for_context", 93088),
        "not_all_rows_are_strict_tier_a",
        "Stage 2.5.2 recovery input scope (93,088 direct rows); funnel below.",
    )
    add(
        "bindingdb_recovery_funnel",
        "tier_a_numeric_rdkit_valid_rows",
        None,
        None,
        bdb["tier_a_numeric_rdkit_valid_rows"],
        "rdkit_invalid_rows_dropped_32",
        f"Raw numeric Tier-A rows={bdb['tier_a_numeric_rows_raw']}; RDKit invalid={bdb['tier_a_rdkit_invalid_rows']}.",
    )
    add(
        "bindingdb_recovery_funnel",
        "strict_synth_records",
        None,
        None,
        bdb["strict_synth_records"],
        "not_all_records_map_to_3d",
        "Synthetic records sent to strict 3D audit.",
    )
    add(
        "bindingdb_recovery_funnel",
        "strict_valid_records",
        None,
        None,
        bdb["strict_valid_records"],
        "strict_invalid_records_28",
        "Strict-3D valid records among candidate rows; 548 valid rows/540 PDBs/329 IKs.",
    )
    add(
        "bindingdb_recovery_funnel",
        "strict_valid_rows",
        None,
        None,
        bdb["strict_valid_rows"],
        "duplicate_or_nonunique_rows",
        "Unique strict-valid rows entering dedup.",
    )
    add(
        "bindingdb_recovery_funnel",
        "dedup_kept_groups",
        None,
        None,
        bdb["dedup_kept_groups"],
        "conflicts_14_and_duplicates",
        f"Unique groups={bdb['dedup_unique_groups']}; conflict groups={bdb['dedup_conflict_groups']}.",
    )
    add(
        "bindingdb_recovery_funnel",
        "clean_groups",
        None,
        None,
        bdb["clean_group_count"],
        "baseline_overlap_4_and_new_conflict_2",
        "Clean 6 = 4 already in baseline + 2 new DEV_ONLY rows.",
    )
    add(
        "bindingdb_recovery_funnel",
        "new_clean_groups_new_rows",
        None,
        None,
        2,
        "both_conflict_dev_only_not_promoted",
        "410527 and 410529 are new clean groups only diagnostically; disposition DEV_ONLY_NOT_PROMOTED.",
    )
    add(
        "bindingdb_recovery_funnel",
        "new_formal_eval_eligible_groups",
        None,
        None,
        0,
        "source_invariant_conflict_and_no_formal_promotion",
        "New eligible formal-eval samples = 0.",
    )
    add(
        "bindingdb_recovery_funnel",
        "existing_clean_groups_recounted_as_new",
        None,
        None,
        0,
        "existing_selection_not_counted_as_new",
        "4 baseline-overlap clean groups are not recounted; all 6 clean groups are from the existing snapshot.",
    )

    # Strict invalid reason occurrences.
    reason_labels = {
        "no_target_sequence_match_in_cif": "drop_no_target_sequence_match_in_cif",
        "no_ligand_contacting_chain_sequence_match": "drop_no_ligand_contacting_chain_sequence_match",
        "ligand_comp_not_present_in_cif": "drop_ligand_comp_not_present_in_cif",
        "ligand_element_composition_mismatch": "drop_ligand_element_composition_mismatch",
    }
    for reason, count in sorted(bdb.get("strict_invalid_reason_occurrences", {}).items()):
        add(
            "strict_invalid_reasons",
            reason,
            None,
            None,
            count,
            reason_labels.get(reason, f"drop_{reason}"),
            "Occurrence count, not mutually exclusive row count; invalid records=28.",
        )

    # Leakage / overlap flags (non-exclusive counts across candidate groups).
    add(
        "leakage_flags_nonexclusive",
        "full_chain_identity_ge_0.30",
        None,
        None,
        bdb["leakage_flag_counts"]["full_chain_identity_ge_0.30"],
        "leakage_flag_full_chain_identity",
        f"{bdb['dedup_kept_groups']} kept groups; flags are non-exclusive counts.",
    )
    add(
        "leakage_flags_nonexclusive",
        "binding_site_identity_ge_0.40",
        None,
        None,
        bdb["leakage_flag_counts"]["binding_site_identity_ge_0.40"],
        "leakage_flag_binding_site_identity",
        "Contact-set identity >=0.40; non-exclusive group flag count.",
    )
    add(
        "leakage_flags_nonexclusive",
        "ligand_exact_inchikey_overlap",
        None,
        None,
        bdb["leakage_flag_counts"]["ligand_exact_inchikey_overlap"],
        "leakage_flag_ligand_identity",
        "Exact InChIKey overlap flag; non-exclusive.",
    )
    add(
        "leakage_flags_nonexclusive",
        "ligand_exact_canonical_smiles_overlap",
        None,
        None,
        bdb["leakage_flag_counts"]["ligand_exact_canonical_smiles_overlap"],
        "leakage_flag_ligand_smiles",
        "Exact canonical SMILES overlap flag; non-exclusive.",
    )
    add(
        "leakage_flags_nonexclusive",
        "ligand_tanimoto_ge_0.85",
        None,
        None,
        bdb["leakage_flag_counts"]["ligand_tanimoto_ge_0.85"],
        "leakage_flag_ligand_similarity",
        "ECFP4 Tanimoto >=0.85 flag; non-exclusive.",
    )
    add(
        "leakage_flags_nonexclusive",
        "pdb_id_overlap_raw_cell",
        None,
        None,
        bdb["leakage_flag_counts"]["pdb_id_overlap_raw_cell"],
        "leakage_flag_pdb_overlap",
        "PDB ID overlap in raw BindingDB cell; non-exclusive.",
    )
    add(
        "leakage_flags_nonexclusive",
        "binding_site_contact_set_missing_for_some_target_seq",
        None,
        None,
        bdb["leakage_flag_counts"]["binding_site_contact_set_missing_for_some_target_seq"],
        "leakage_flag_missing_contact_set",
        "Contact-set missing for some target sequence; non-exclusive.",
    )
    add(
        "leakage_flags_nonexclusive",
        "lit_pcba_ligand_exact_canonical_smiles_overlap",
        None,
        None,
        bdb["leakage_flag_counts"]["lit_pcba_ligand_exact_canonical_smiles_overlap"],
        "leakage_flag_lit_exact_smiles",
        "LIT-PCBA exact canonical SMILES overlap; non-exclusive.",
    )
    add(
        "leakage_flags_nonexclusive",
        "lit_pcba_ligand_tanimoto_ge_0.85",
        None,
        None,
        bdb["leakage_flag_counts"]["lit_pcba_ligand_tanimoto_ge_0.85"],
        "leakage_flag_lit_tanimoto",
        "LIT-PCBA Tanimoto >=0.85; non-exclusive.",
    )

    # P1 two-row evidence denominators and unconfirmed counts.
    add(
        "p1_two_row_evidence",
        "total_rows",
        None,
        None,
        two_row_summary["total_rows"],
        "no_row_dropped",
        "Both Stage 2.5.2 dev rows audited; neither promoted.",
    )
    add(
        "p1_two_row_evidence",
        "provided_key_unspecified_rows",
        None,
        two_row_summary["total_rows"],
        two_row_summary["provided_inchikey_unspecified_rows"],
        "unspecified_not_opposite",
        "UHFFFAOYSA-N lacks stereo; not proof of opposite R.",
    )
    add(
        "p1_two_row_evidence",
        "key_conflict_rows",
        None,
        two_row_summary["total_rows"],
        two_row_summary["provided_vs_structure_key_conflict_rows"],
        "key_conflict_dev_only",
        "Provided unspecified key conflicts with S structure key for both rows.",
    )
    add(
        "p1_two_row_evidence",
        "structure_s_confirmed_rows",
        None,
        two_row_summary["total_rows"],
        two_row_summary["structure_s_independently_confirmed_rows"],
        "3d_3d_ccd_confirmed",
        "S configuration corroborated across 3D/CCD/PubChem/RDKit layers.",
    )
    add(
        "p1_two_row_evidence",
        "label_match_rows",
        None,
        two_row_summary["total_rows"],
        two_row_summary["compound_number_label_match_rows"],
        "only_410529_abstract_patent_supported",
        "410529 label status MATCH (abstract + patent); primary fulltext not accessible.",
    )
    add(
        "p1_two_row_evidence",
        "label_unknown_rows",
        None,
        two_row_summary["total_rows"],
        two_row_summary["compound_number_label_unknown_rows"],
        "410527_label_unknown",
        "410527 label 1d/(8) remains UNKNOWN; 2009 numbering not mixed with 2012.",
    )
    add(
        "p1_two_row_evidence",
        "experimental_stereochemistry_unconfirmed_rows",
        None,
        two_row_summary["total_rows"],
        two_row_summary["experimental_stereochemistry_unconfirmed_rows"],
        "2012_fulltext_supplement_unavailable",
        "Original experimental stereo statements not obtained.",
    )
    add(
        "p1_two_row_evidence",
        "dev_only_not_promoted_rows",
        None,
        two_row_summary["total_rows"],
        two_row_summary["dev_only_rows"],
        "dev_only_no_formal_increment",
        "Both rows DEV_ONLY_NOT_PROMOTED; formal increment 0.",
    )
    add(
        "p1_two_row_evidence",
        "g4_eligible_rows",
        None,
        two_row_summary["total_rows"],
        two_row_summary["g4_eligible_rows"],
        "no_eligible_rows",
        "G4 remains BLOCKED.",
    )

    # ChEMBL rejected diagnostic funnel (not counted).
    add(
        "chembl_rejected_diagnostic",
        "raw_activities",
        None,
        None,
        chembl_funnel["raw_activities"],
        "rejected_license_cc_by_sa_and_leakage",
        "Diagnostic only; not contract-eligible.",
    )
    add(
        "chembl_rejected_diagnostic",
        "raw_assays",
        None,
        None,
        chembl_funnel["raw_assays"],
        "rejected_license_cc_by_sa_and_leakage",
        "B assays from frozen funnel.",
    )
    add(
        "chembl_rejected_diagnostic",
        "strict_kd_numeric_records",
        None,
        None,
        chembl_funnel["accepted_strict_kd_nm_equality"],
        "rejected_license_and_leakage",
        "Strict numeric Kd diagnostic 406; Ki accepted 0; IC50 substitution 0.",
    )
    add(
        "chembl_rejected_diagnostic",
        "strict_3d_valid_records",
        None,
        None,
        chembl_funnel["strict_3d_valid_records"],
        "license_rejected_and_leakage",
        f"Strict valid PDBs={chembl_funnel['strict_3d_valid_pdbs']}; valid IKs={chembl_funnel['strict_3d_valid_ligand_inchikeys']}.",
    )
    add(
        "chembl_rejected_diagnostic",
        "dedup_kept_groups",
        None,
        None,
        chembl_funnel["dedup_kept_groups"],
        "all_15_binding_site_flagged_and_license_rejected",
        f"Unique groups={chembl_funnel['dedup_unique_groups']}; conflicts={chembl_funnel['dedup_conflict_groups']}.",
    )
    add(
        "chembl_rejected_diagnostic",
        "leakage_clean_groups",
        None,
        None,
        chembl_funnel["leakage_clean_group_count"],
        "zero_clean_groups",
        "All kept groups flagged by binding-site identity >=0.40; CC BY-SA 3.0 rejected.",
    )
    add(
        "chembl_rejected_diagnostic",
        "license_eligible_new_groups",
        None,
        None,
        chembl_funnel["license_eligible_new_groups"],
        "license_rejected",
        "No contract change applied.",
    )
    add(
        "chembl_strict_funnel_diagnostic",
        "all_activity_reason_occurrences_no_target_sequence_match",
        None,
        None,
        strict_1["all_hit_reason_counts"].get("no_target_sequence_match_in_cif", 0),
        "activity_vs_hit_denominator_separate",
        "All activities occurrence count; do not equate with invalid-only summary occurrences.",
    )
    add(
        "chembl_strict_funnel_diagnostic",
        "valid_record_reason_occurrences_no_target_sequence_match",
        None,
        None,
        strict_1["record_reason_counts"].get("no_target_sequence_match_in_cif", 0),
        "valid_record_denominator",
        "Valid records 37; invalid 369; all activity occurrences separate.",
    )

    # Additional lawful access attempts (new since Stage 2.5.4, no repeated failed URL).
    add(
        "additional_access",
        "stage254_existing_access_log_entries",
        None,
        None,
        access["stage254_access_log_existing_entries"],
        "prior_failed_urls_not_repeated",
        "Reused as history only; new URLs distinct.",
    )
    add(
        "additional_access",
        "new_access_attempts",
        None,
        None,
        access_summary["attempted_count"],
        "all_403_cloudflare",
        "Three new untried T&F routes; existing failed URLs not repeated.",
    )
    add(
        "additional_access",
        "new_access_full_text_obtained",
        None,
        access_summary["attempted_count"],
        access_summary["full_text_obtained_count"],
        "http_403_blocked",
        "No full text/supplement/author manuscript obtained; unknown preserved.",
    )
    add(
        "additional_access",
        "repeated_previously_failed_urls",
        None,
        None,
        1 if access["existing_failed_urls_retried"] else 0,
        "none",
        "Existing failed downloads were not retried.",
    )

    # P0 regression caveat denominator.
    add(
        "p0_path_regression",
        "frozen_stage253_absolute_paths_preserved",
        None,
        None,
        1,
        "historical_provenance_retained",
        "Current-checkout checks use repo-relative + SHA; old evidence untouched.",
    )
    return ledger


def build_actual_increment_and_unconfirmed(
    two_row_summary: dict[str, Any],
    source_summary: dict[str, Any],
    access_summary: dict[str, Any],
) -> dict[str, Any]:
    return {
        "official_eval_baseline": {
            "Ki": {"numerator": 2, "denominator": 200, "shortfall": 198},
            "Kd": {"numerator": 0, "denominator": 200, "shortfall": 200},
        },
        "formal_eval_increment_this_run": {"Ki": 0, "Kd": 0},
        "formal_eval_total_after_this_run": {
            "Ki": {"numerator": 2, "denominator": 200, "shortfall": 198},
            "Kd": {"numerator": 0, "denominator": 200, "shortfall": 200},
        },
        "new_eligible_groups_under_frozen_whitelist": 0,
        "new_eligible_samples_from_source_strategy": source_summary["confirmed_new_eligible_samples_total"],
        "existing_selection_recounted_as_new": False,
        "hypothetical_best_case_not_claimed": {
            "if_both_dev_rows_later_promoted": {
                "additional_Ki": 2,
                "Ki_numerator": 4,
                "Ki_shortfall_remaining": 196,
                "Kd_shortfall_remaining": 200,
            },
            "note": "Illustrative upper bound only; neither dev row meets frozen eligibility.",
        },
        "unconfirmed_quantities": {
            "row_label_unknown_count": two_row_summary["compound_number_label_unknown_rows"],
            "experimental_stereochemistry_unconfirmed_rows": two_row_summary[
                "experimental_stereochemistry_unconfirmed_rows"
            ],
            "primary_2012_fulltext_confirmed_rows": two_row_summary[
                "compound_number_primary_fulltext_confirmed_rows"
            ],
            "primary_2012_fulltext_unavailable_rows": 2,
            "opposite_enantiomer_experimentally_proven": False,
            "new_out_of_whitelist_samples_acquired": 0,
            "outside_source_possible_counts": "UNKNOWN_NOT_ACQUIRED",
            "additional_access_full_text_obtained_count": access_summary["full_text_obtained_count"],
            "repeated_previous_failed_urls": False,
        },
    }


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fieldnames})


def _two_row_csv_fields() -> list[str]:
    return [
        "row_number",
        "bindingdb_record_id",
        "doi",
        "pmid",
        "assay_type",
        "ki_nm",
        "unit",
        "relative_relation",
        "ic50_substitution",
        "pdb_id",
        "comp_id",
        "pdb_citation_doi",
        "pdb_citation_pmid",
        "provided_inchikey",
        "provided_stereo_status",
        "structure_inchikey",
        "structure_stereo",
        "provided_vs_structure_key_mismatch",
        "opposite_enantiomer_inchikey",
        "opposite_enantiomer_experimentally_proven",
        "reported_labels",
        "compound_number_label_status",
        "compound_number_evidence",
        "compound_number_abstract_or_patent_support",
        "compound_number_primary_fulltext_confirmed",
        "experimental_stereochemistry_confirmation",
        "experimental_stereochemistry_note",
        "mapped_contact_residues_5a",
        "mapping_status",
        "disposition",
        "formal_eval_increment_ki",
        "formal_eval_increment_kd",
        "g4_eligible",
    ]


def _markdown_two_rows(rows: list[dict[str, Any]]) -> str:
    lines = [
        "| row | DOI / PMID | Ki (nM) | PDB / citation | provided key | structure key | key mismatch | compound number evidence | experimental stereo | disposition | formal increment |",
        "|---:|---|---:|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(
            "| {row} | {doi} / {pmid} | {ki:g} | {pdb} / {pdb_doi} / PMID {pdb_pmid} | "
            "{provided} | {structure} (S) | {mismatch} | {label} ({label_status}): {basis} | "
            "{stereo} | {disposition} | Ki 0, Kd 0 |".format(
                row=row["row_number"],
                doi=row["doi"],
                pmid=row["pmid"],
                ki=row["ki_nm"],
                pdb=row["pdb_id"],
                pdb_doi=row["pdb_citation_doi"],
                pdb_pmid=row["pdb_citation_pmid"],
                provided=row["provided_inchikey"],
                structure=row["structure_inchikey"],
                mismatch=row["provided_vs_structure_key_mismatch"],
                label=", ".join(row["reported_labels"]),
                label_status=row["compound_number_label_status"],
                basis=row["compound_number_evidence"],
                stereo=row["experimental_stereochemistry_confirmation"],
                disposition=row["disposition"],
            )
        )
    return "\n".join(lines)


def _markdown_source_strategy(sources: list[dict[str, Any]]) -> str:
    lines = [
        "| rank | source | route class | license/terms | confirmed new formal (Ki/Kd) | dev-only Ki/Kd | decision | next action |",
        "|---:|---|---|---|---:|---:|---|---|",
    ]
    for row in sources:
        license_text = str(row["license_or_terms"]).replace("|", "/")
        decision = str(row["decision"]).replace("|", "/")
        next_action = str(row["next_action"]).replace("|", "/")
        lines.append(
            f"| {row['priority_rank']} | {row['source_id']} | {row['route_class']} | "
            f"{license_text} | {row['confirmed_new_formal_Ki']} / {row['confirmed_new_formal_Kd']} | "
            f"{row['confirmed_dev_only_Ki']} / {row['confirmed_dev_only_Kd']} | {decision} | {next_action} |"
        )
    return "\n".join(lines)


def build_contract_change_proposal_markdown(
    source_strategy: dict[str, Any],
    generated_at: str,
) -> str:
    sources = source_strategy["sources"]
    outside = [
        row
        for row in sources
        if "OUTSIDE_WHITELIST" in row["route_class"]
    ]
    lines = [
        "# Stage 2.5.5 W1 — Protocol/Contract Change Proposal (NOT APPROVED)",
        "",
        f"- Generated: `{generated_at}`",
        f"- Branch: `{BRANCH}`; task start `{TASK_START_HEAD}`; P0 commit `{P0_COMMIT}`",
        "- **Status: PROPOSAL ONLY — NO CONTRACT CHANGE APPLIED — NO WHITELIST CHANGE — NO ACQUISITION.**",
        "- Frozen invariants unchanged: `K=101`, official G4/Ki `2/200`, Kd `0/200`, G4 BLOCKED, G6 BLOCKED, R4.1 BLOCKED, `locked_v1` absent.",
        "",
        "## Scope",
        "This document is a separate policy proposal, not evidence of owner approval. It proposes conditions for considering curated public affinity sources outside the frozen G4 whitelist (`BindingDB_direct` CC BY 4.0 and `RCSB_PDB` CC0 1.0 only). It does not acquire data, alter the frozen contract, promote dev rows, count existing clean groups as new, or unblock sealing.",
        "",
        "## Why a contract decision is needed",
        "- Frozen whitelist allows only `BindingDB_direct` (direct curated records, CC BY 4.0) and `RCSB_PDB` (CC0 1.0, 3D only).",
        "- Current snapshot yields 0 new eligible formal-eval samples; the only 2 new BindingDB rows are CONFLICT/DEV_ONLY.",
        "- ChEMBL (`ChEMBL_37`) is rejected under frozen terms (CC BY-SA 3.0) and also has 15/15 kept groups binding-site leaked and 0 clean groups; it is not recommended for reopening.",
        "- Outside-whitelist sources below have not been acquired; their actual new-sample count is `UNKNOWN`.",
        "",
        "## Outside-whitelist sources considered (no acquisition)",
        "| source | license / terms | cost | potential route | status | approval needed |",
        "|---|---|---|---|---|---|",
    ]
    for row in outside:
        lines.append(
            "| {source} | {license} | {cost} | {quant} | {decision} | explicit owner decision + written license/terms review before any access |".format(
                source=row["source_id"],
                license=str(row["license_or_terms"]).replace("|", "/"),
                cost=str(row["cost_effort"]).replace("|", "/"),
                quant=str(row["quantitative_kd_ki_route"]).replace("|", "/"),
                decision=str(row["decision"]).replace("|", "/"),
            )
        )
    lines += [
        "",
        "## Mandatory conditions for any future amendment",
        "1. Explicit owner-approved contract amendment document that names each added source, license/terms, permitted commercial/research use, and any registration/fee; no implicit or test-only expansion.",
        "2. No acquisition of new sources before approval. Any approved access must respect license, registration, fee, rate limits, and redistribution terms.",
        "3. Preserve all frozen Stage 2.5/2.5.1/2.5.2/2.5.3/2.5.4 evidence and hashes; add a new versioned evidence set only.",
        "4. Tier-A strict rules remain: direct numeric Kd or Ki with relation `=`, pH 5–9, temperature 4–45 C; no IC50 substitution; no docking/model inference as evidence; 3D/CCD ligand-target mapping required.",
        "5. Separate Kd and Ki counts; keep Kd/Ki quantities, source DOI/PMID/patent, compound number, stereochemistry, and 3D mapping in separate fields.",
        "6. Require source-invariant identity check (provided key vs structure key vs original experimental evidence), original compound-number evidence, and explicit UNKNOWN when primary text/supplement is unavailable.",
        "7. Require dedup, leakage/exposure scan, and a pre-registered independent train/eval split before counting any sample; existing selection re-analysis is never counted as new.",
        "8. Keep `DEV_ONLY_NOT_PROMOTED` until all checks pass; no automatic promotion; no G4/G6/R4.1 unblocking until official thresholds are met (>=200 per assay type).",
        "9. Report denominators and drop reasons for every funnel step and publish a separate table of unconfirmed quantities.",
        "",
        "## Decision options for the owner",
        "- **Option A (default):** Keep frozen whitelist; accept 0 new public samples from this route and preserve G4 BLOCKED. No new acquisition.",
        "- **Option B:** Approve license/terms/cost review for the highest-priority outside sources only (GtoPdb first; then PDBbind; others lower priority). A bounded, approved pilot must pass all mandatory conditions before any sample is counted.",
        "- **Option C:** Decline outside-whitelist expansion and pursue new prospective experiments under a separate protocol; not part of this audit and not authorized here.",
        "",
        "## Explicit non-claims",
        "- This proposal is not owner approval; it does not change `contract_whitelist_status` or the G4 gate.",
        "- The 2 dev rows (410527, 410529) remain unpromoted; hypothetical best case is still only 4/200 Ki and 0/200 Kd (far below 200), and is not a claim.",
        "- No full text/supplement was obtained from the 3 additional T&F routes (all 403 Cloudflare); 410527 label `1d/(8)` remains UNKNOWN.",
        "",
    ]
    return "\n".join(lines)


def build_evidence_markdown(
    payload: dict[str, Any],
    rows: list[dict[str, Any]],
    access: dict[str, Any],
    source_strategy: dict[str, Any],
    ledger: list[dict[str, Any]],
    proposal_path: str,
) -> str:
    increment = payload["p1_actual_increment_and_unconfirmed"]
    lines = [
        "# Stage 2.5.5 W1 — P0-03 Path Portability + P1-02 Source Strategy Follow-up Audit",
        "",
        f"- Generated: `{payload['generated_at_utc']}`",
        f"- Branch: `{BRANCH}`; task start `{TASK_START_HEAD}`; P0 commit `{P0_COMMIT}`",
        f"- `G4_STATUS = {payload['g4_status']}`, `G6_STATUS = {payload['g6_status']}`, `R4_1_STATUS = {payload['r41_status']}`",
        f"- Frozen invariants: `K=101`, official Ki `2/200`, Kd `0/200`, `locked_v1` absent, `vault_sealed=False`, `STAGE2_TRAINING_AUTHORIZED=False`",
        "- Non-sealing, zero-torch (stdlib only), zero-network script; existing frozen evidence untouched.",
        "",
        "## Executive summary",
        "- **P0-03 (completed in separate commit `ee449428f`):** fixed `tests/unit/test_step11_stage2_5_3_w1_p0_p1_audit.py:472` to validate trusted repo-relative provenance paths + actual SHA-256 instead of comparing historical absolute paths with relocated checkout paths. Historical absolute paths in frozen Stage 2.5.3 evidence were preserved untouched. Original and relocated-copy tests pass 17/17; same-name wrong-dir, content change, missing, and escape/symlink cases fail closed.",
        "- **P1-02 (this evidence):** 410527 and 410529 remain `CONFLICT` / `DEV_ONLY_NOT_PROMOTED`; provided `UHFFFAOYSA-N` is stereo-unspecified and is NOT proof of opposite R; S structure is confirmed by 3D/CCD/PubChem/RDKit layers, but experimental stereochemistry remains `UNCONFIRMED` and 2012 primary full text is inaccessible.",
        "- **Label evidence separated:** 410527 `1d/(8)` = `UNKNOWN`; 410529 `2a/L-257` = `MATCH` via 2012 abstract + patent; 2009 numbering (`13=L-IPO`, `16=L-257`) is not mixed with 2012 numbering.",
        "- **Additional lawful access:** 3 new untried T&F routes attempted once each, all HTTP 403 Cloudflare; no full text/supplement obtained; existing failed URLs not retried.",
        "- **Actual new eligible samples = 0.** The only new rows are 2 dev-only BindingDB Ki rows; existing clean 6 are a frozen-snapshot re-analysis, not new. Official increment: Ki 0, Kd 0; totals remain Ki 2/200, Kd 0/200; G4 BLOCKED.",
        f"- Separate proposal (not approved): `{proposal_path}`; no contract/whitelist change applied.",
        "",
        "## 1. Frozen invariants and claim flags",
        "```json",
        json.dumps(
            {
                "frozen_invariants": payload["frozen_invariants"],
                "claim_flags": payload["claim_flags"],
            },
            ensure_ascii=False,
            indent=2,
        ),
        "```",
        "",
        "## 2. P0-03 path portability regression results",
        f"- P0 commit: `{P0_COMMIT}` (`{payload['p0_path_portability_regression']['p0_commit_subject']}`)",
        f"- Modified file: `{payload['p0_path_portability_regression']['modified_file']}` SHA-256 `{payload['p0_path_portability_regression']['modified_file_sha256']}`",
        f"- Frozen Stage 2.5.3 evidence SHA-256 unchanged: `{payload['p0_path_portability_regression']['frozen_stage253_evidence_sha256']}`; historical absolute path count `{payload['p0_path_portability_regression']['frozen_historical_absolute_path_count']}` preserved.",
        f"- Helpers added: `{', '.join(payload['p0_path_portability_regression']['helper_functions_added'])}`",
        f"- Regression tests added ({len(payload['p0_path_portability_regression']['regression_tests_added'])}): `{', '.join(payload['p0_path_portability_regression']['regression_tests_added'])}`",
        "- Central-reported pre-fix result: 224/225 pass with line-472 absolute-path failure in relocated copy. Local temp-copy reproduction: 1 failed, 11 passed before fix; 17 passed after fix; original checkout 17 passed.",
        "- Fail-closed cases covered: original checkout pass, relocated copy pass, same filename in other directory, changed current/historical content, missing artifact, absolute-path escape and symlink escape.",
        "",
        "## 3. P1-02 two-row experimental evidence",
        _markdown_two_rows(rows),
        "",
        "Key distinctions:",
        "- **Provided vs structure key mismatch** and **compound-number label evidence** and **experimental stereochemistry confirmation** are separate columns/fields above, not collapsed into a single verdict.",
        "- Both rows: `provided_inchikey` ends `-UHFFFAOYSA-N` (stereo unspecified, NOT opposite R); independently supported structure key ends S (`-LURJTMIESA-N` / `-ZETCQYMHSA-N`); opposite enantiomer keys are synthetic counterexamples only (`...-ZCFIWIBFSA-N` / `...-SSDOTTSWSA-N`), `opposite_enantiomer_experimentally_proven = false`.",
        "- 410527: reported label `1d/(8)`, status `UNKNOWN`; 2009 paper numbering is different; 2012 full text unavailable.",
        "- 410529: reported label `2a/L-257`, status `MATCH` via 2012 abstract (`2a = N(omega)-(2-methoxyethyl)-L-arginine (L-257)`) and patent US8921421; primary 2012 full text still unavailable.",
        "- Both rows are `Ki` with relation `=`, pH 7.4, 37 C, no IC50 substitution; they remain `DEV_ONLY_NOT_PROMOTED` with formal increment 0.",
        "",
        "## 4. Additional lawful access attempts (no repeated failed downloads)",
        f"- Existing Stage 2.5.4 access-log entries: {access['stage254_access_log_existing_entries']}; new URLs distinct: {access['summary']['new_routes_not_exact_prior_failures']}; repeated prior failed URLs: {access['existing_failed_urls_retried']}.",
        "- All 3 new routes returned HTTP 403 Cloudflare `Just a moment...` challenge HTML; full text/supplement/author manuscript obtained: 0.",
        "",
        "| artifact | URL | HTTP | full text obtained | bytes | body SHA-256 |",
        "|---|---|---:|---|---:|---|",
    ]
    for row in access["attempts"]:
        lines.append(
            f"| {row['artifact_id']} | {row['url']} | {row['http_status']} | "
            f"{row['full_text_obtained']} | {row['body_bytes']} | `{row['body_sha256']}` |"
        )
    lines += [
        "",
        f"- Result: {access['summary']['conclusion']}",
        "",
        "## 5. Source-by-source strategy (Kd/Ki, 3D, dedup/exposure/split, license/cost separated)",
        _markdown_source_strategy(source_strategy["sources"]),
        "",
        f"- Summary: {source_strategy['summary']['no_new_samples_found_statement']}",
        f"- Ranked order for actual new-sample route: {', '.join(source_strategy['summary']['ranked_order_for_actual_new_samples'])}.",
        "- No source has confirmed new formal-eval samples; BindingDB has 2 dev-only Ki candidates; ChEMBL remains rejected (license + leakage); outside sources are proposal-only with 0 acquired and UNKNOWN counts.",
        "- Existing selection re-counted as new: `false`.",
        "",
        "## 6. Denominators and drop reasons",
        f"- Ledger rows: {len(ledger)}. Full machine-readable table: `{OUTPUT_BASENAMES['denominator_ledger_csv']}`.",
        "- BindingDB recovery funnel (frozen Stage 2.5.2): 9,967 RDKit-valid Tier-A rows -> 568 strict candidate rows -> 553 valid records / 28 invalid -> 548 valid rows / 540 PDBs / 329 IKs -> 381 kept groups (14 conflicts) -> 6 clean = 4 baseline overlaps + 2 dev-only; new eligible = 0.",
        "- Strict invalid reason occurrences (not mutually exclusive): no target match 51, no ligand-contacting chain sequence match 24, ligand comp not present 18, element composition mismatch 16.",
        "- Leakage flags (non-exclusive): full-chain >=0.30: 244; binding-site >=0.40: 370; exact InChIKey: 63; exact canonical SMILES: 59; Tanimoto >=0.85: 81; raw PDB overlap: 38; missing contact set: 6; LIT exact SMILES: 80; LIT Tanimoto >=0.85: 89.",
        "- ChEMBL rejected diagnostic: 2,064 activities / 48 assays -> 406 strict Kd numeric -> 37 valid records / 18 PDBs / 18 groups -> 15 kept / 3 conflicts; 0 clean; 0 license-eligible; `IC50 substitution = 0`.",
        "- P1 two rows: 2 total / 2 Ki / 2 unspecified-key / 2 key conflicts / 2 S structure confirmed / 2 experimental-stereo unconfirmed / 1 label UNKNOWN / 1 label MATCH / 2 dev-only / 0 G4-eligible.",
        "- Additional access: 38 existing log entries; 3 new attempts; 0 full text; 0 repeated failed URLs.",
        "",
        "## 7. Actual increment and unconfirmed quantities",
        "```json",
        json.dumps(increment, ensure_ascii=False, indent=2),
        "```",
        "",
        "## 8. Source hashes and verifiable freezing",
        "```json",
        json.dumps(payload["source_hash_checks"], ensure_ascii=False, indent=2),
        "```",
        "",
        "## 9. Next decision for owner",
        "- Keep frozen Contract v2 / G4 BLOCKED as default. No automatic expansion.",
        "- If outside-whitelist expansion is desired, review the separate proposal only (licenses/terms, registration/fees, source-invariant checks, Kd/Ki separation, 3D mapping, leakage/dedup/split) before any acquisition or counting.",
        "- For the two current dev rows: no promotion without primary 2012 full-text/supplement or other legally obtained experimental evidence; 410527 label remains UNKNOWN; both experimental stereo statements remain UNCONFIRMED.",
        "- No further download attempt was made after all 3 new routes returned 403; do not retry failed URLs.",
        "",
        "## 10. Verification commands",
        "- `python3 benchmarks/docking_search_v2/step11_stage2_5_5_w1_p0_p1_followup_audit.py`",
        "- `python3 -m pytest -q tests/unit/test_step11_stage2_5_5_w1_p0_p1_followup_audit.py`",
        "- `python3 -m ruff check benchmarks/docking_search_v2/step11_stage2_5_5_w1_p0_p1_followup_audit.py tests/unit/test_step11_stage2_5_5_w1_p0_p1_followup_audit.py`",
        "- `python3 -m pytest -q tests/unit/test_step11_stage2_5_3_w1_p0_p1_audit.py`",
        "",
    ]
    return "\n".join(lines)


def generate_evidence(
    repo_root: Path = REPO_ROOT,
    output_dir: Path = EVIDENCE_DIR,
    sources_dir: Path = SOURCES_DIR,
) -> dict[str, Any]:
    if sys.modules.get("torch") is not None:
        raise RuntimeError(
            "Stage 2.5.5 audit requires zero-torch mode; import only with torch absent/blocked"
        )
    frozen = load_frozen_json_sources(repo_root)
    script_file_hashes = verify_frozen_file_hashes(repo_root)
    stage253 = frozen["stage253"]["payload"]
    stage254 = frozen["stage254"]["payload"]
    recovery = frozen["recovery"]["payload"]
    chembl = frozen["chembl"]["payload"]

    locked_v1_path = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1")
    if locked_v1_path.exists():
        raise RuntimeError("locked_v1 must remain absent for non-sealing audit")
    if str(chembl["g4_gate_result"].get("G4_STATUS")) != "BLOCKED":
        raise ValueError("frozen G4 gate is not BLOCKED")
    if str(recovery.get("g4_gate_result", {}).get("G4_STATUS")) != "BLOCKED":
        raise ValueError("frozen recovery G4 gate is not BLOCKED")
    if int(stage253["frozen_invariants"].get("official_K", -1)) != 101:
        raise ValueError("frozen official K is not 101")

    access = load_additional_access_attempts(
        sources_dir=sources_dir,
        stage254_access_log=stage254["source_access_log"],
    )
    two_row = build_two_row_evidence(stage254)
    p0 = build_p0_path_portability_regression(stage253, repo_root=repo_root)
    source_strategy = build_source_strategy(stage254["alternative_source_comparison"])
    ledger = build_denominator_ledger(
        frozen=frozen,
        access=access,
        two_row_summary=two_row["summary"],
    )
    increment = build_actual_increment_and_unconfirmed(
        two_row_summary=two_row["summary"],
        source_summary=source_strategy["summary"],
        access_summary=access["summary"],
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    two_row_csv = output_dir / OUTPUT_BASENAMES["two_row_csv"]
    access_csv = output_dir / OUTPUT_BASENAMES["access_csv"]
    strategy_csv = output_dir / OUTPUT_BASENAMES["source_strategy_csv"]
    ledger_csv = output_dir / OUTPUT_BASENAMES["denominator_ledger_csv"]
    md_path = output_dir / OUTPUT_BASENAMES["md"]
    proposal_path = output_dir / OUTPUT_BASENAMES["contract_proposal_md"]
    json_path = output_dir / OUTPUT_BASENAMES["json"]

    two_row_rows = []
    for row in two_row["rows"]:
        flat = dict(row)
        flat["reported_labels"] = ";".join(row["reported_labels"])
        two_row_rows.append(flat)
    _write_csv(two_row_csv, _two_row_csv_fields(), two_row_rows)
    _write_csv(
        access_csv,
        [
            "artifact_id",
            "url",
            "http_status",
            "observed_content",
            "full_text_obtained",
            "body_bytes",
            "body_sha256",
            "local_cache_path",
            "curl_err_path",
            "curl_err_sha256",
            "checked_at_utc_date",
            "repeated_previous_failed_url",
            "license_or_terms",
            "notes",
        ],
        access["attempts"],
    )
    _write_csv(
        strategy_csv,
        [
            "priority_rank",
            "source_id",
            "route_class",
            "license_or_terms",
            "cost_effort",
            "commercial_use",
            "contract_whitelist_status_stage254",
            "affinity_evidence_status_stage254",
            "observed_denominator_stage254",
            "stage254_decision",
            "stage254_recommendation",
            "confirmed_new_formal_Ki",
            "confirmed_new_formal_Kd",
            "confirmed_dev_only_Ki",
            "confirmed_dev_only_Kd",
            "confirmed_new_eligible_samples_total",
            "quantitative_kd_ki_route",
            "original_to_3d_correspondence",
            "dedup_exposure_independent_split_requirement",
            "route_basis",
            "decision",
            "next_action",
        ],
        source_strategy["sources"],
    )
    _write_csv(
        ledger_csv,
        ["section", "metric", "numerator", "denominator", "value", "drop_reason", "notes"],
        ledger,
    )

    generated_at = utc_now()
    proposal_text = build_contract_change_proposal_markdown(source_strategy, generated_at)
    proposal_path.write_text(proposal_text, encoding="utf-8")

    payload: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "kind": "stage11_stage2_5_5_w1_p0_p1_followup_audit",
        "task": {
            "task_id": "m07141",
            "title": "Stage 2.5.5 W1 P0-03 path portability and P1-02 two-row/source strategy follow-up",
        },
        "stage": "2.5.5",
        "worker": "W1",
        "generated_at_utc": generated_at,
        "branch": BRANCH,
        "task_start_head": TASK_START_HEAD,
        "p0_commit": P0_COMMIT,
        "audit_status": "COMPLETED_NON_SEALING_NO_NEW_ELIGIBLE_SAMPLES",
        "g4_status": "BLOCKED",
        "g6_status": "BLOCKED",
        "r41_status": "BLOCKED",
        "non_sealing_zero_torch_zero_network": {
            "non_sealing": True,
            "zero_torch": True,
            "zero_network": True,
            "stdlib_only": True,
            "locked_v1_exists": False,
        },
        "claim_flags": {
            "new_formal_eval_sample_added": False,
            "contract_whitelist_changed": False,
            "g4_gate_passed": False,
            "g6_gate_passed": False,
            "r41_gate_passed": False,
            "sealed_r5_unlocked": False,
            "dev_rows_promoted": False,
            "existing_selection_recounted_as_new": False,
        },
        "frozen_invariants": {
            "official_K": 101,
            "official_eval_Ki_numerator": 2,
            "official_eval_Ki_denominator": 200,
            "official_eval_Ki_shortfall": 198,
            "official_eval_Kd_numerator": 0,
            "official_eval_Kd_denominator": 200,
            "official_eval_Kd_shortfall": 200,
            "G4_STATUS": "BLOCKED",
            "G6_STATUS": "BLOCKED",
            "R4_1_STATUS": "BLOCKED",
            "locked_v1_exists": False,
            "vault_sealed": False,
            "STAGE2_TRAINING_AUTHORIZED": False,
            "frozen_contract_whitelist": ["BindingDB_direct", "RCSB_PDB"],
        },
        "p0_path_portability_regression": p0,
        "p1_two_row_evidence": two_row,
        "p1_additional_access": access,
        "p1_source_strategy": source_strategy,
        "p1_denominator_ledger": ledger,
        "p1_actual_increment_and_unconfirmed": increment,
        "p1_contract_change_proposal": {
            "status": "PROPOSAL_ONLY_NOT_APPROVED",
            "path": str(proposal_path.relative_to(repo_root)),
            "sha256": sha256_path(proposal_path),
            "contract_change_applied": False,
            "whitelist_changed": False,
        },
        "source_hash_checks": {
            "frozen_json_sources": {
                name: {
                    "path": info["relative_path"],
                    "sha256": info["sha256"],
                    "bytes": info["bytes"],
                }
                for name, info in frozen.items()
            },
            "frozen_file_hashes": script_file_hashes,
            "new_access_attempt_manifest": {
                "path": access["attempt_manifest_path"],
                "sha256": access["attempt_manifest_sha256"],
            },
            "new_access_attempt_bodies": [
                {
                    "artifact_id": row["artifact_id"],
                    "path": row["local_cache_path"],
                    "sha256": row["body_sha256"],
                    "bytes": row["body_bytes"],
                }
                for row in access["attempts"]
            ],
            "script_sha256": sha256_path(SCRIPT_PATH),
            "evidence_json_self_hash_note": (
                "JSON self-hash cannot be embedded; output_files lists CSV/MD/proposal hashes. "
                "Test verifies script_sha256 and all listed output file hashes."
            ),
        },
        "verification_commands": [
            "python3 benchmarks/docking_search_v2/step11_stage2_5_5_w1_p0_p1_followup_audit.py",
            "python3 -m pytest -q tests/unit/test_step11_stage2_5_5_w1_p0_p1_followup_audit.py",
            (
                "python3 -m ruff check "
                "benchmarks/docking_search_v2/step11_stage2_5_5_w1_p0_p1_followup_audit.py "
                "tests/unit/test_step11_stage2_5_5_w1_p0_p1_followup_audit.py"
            ),
            "python3 -m pytest -q tests/unit/test_step11_stage2_5_3_w1_p0_p1_audit.py",
        ],
        "limitations": [
            "2012 T&F article full text/supplement remains inaccessible (403 Cloudflare); primary experimental statement unavailable.",
            "410527 compound number 1d/(8) remains UNKNOWN; 410529 2a/L-257 supported only by abstract + patent.",
            "Provided InChIKey unspecified stereo is not proof of opposite R; S structure evidence does not prove original solution stereo.",
            "Outside-whitelist source licenses/terms/registrations not verified beyond Stage 2.5.4 desk checks; 0 records acquired; possible counts UNKNOWN.",
            "Best-case hypothetical 4/200 Ki if both dev rows were promoted is still far below 200 and is not claimed.",
            "No new work on frozen scheduler/other branches; contract proposal is not approval.",
        ],
    }

    md_text = build_evidence_markdown(
        payload,
        two_row["rows"],
        access,
        source_strategy,
        ledger,
        str(proposal_path.relative_to(repo_root)),
    )
    md_path.write_text(md_text, encoding="utf-8")

    output_files = {
        "json": {"path": str(json_path.relative_to(repo_root)), "sha256": None},
        "md": {"path": str(md_path.relative_to(repo_root)), "sha256": sha256_path(md_path)},
        "two_row_csv": {
            "path": str(two_row_csv.relative_to(repo_root)),
            "sha256": sha256_path(two_row_csv),
        },
        "access_csv": {
            "path": str(access_csv.relative_to(repo_root)),
            "sha256": sha256_path(access_csv),
        },
        "source_strategy_csv": {
            "path": str(strategy_csv.relative_to(repo_root)),
            "sha256": sha256_path(strategy_csv),
        },
        "denominator_ledger_csv": {
            "path": str(ledger_csv.relative_to(repo_root)),
            "sha256": sha256_path(ledger_csv),
        },
        "contract_proposal_md": {
            "path": str(proposal_path.relative_to(repo_root)),
            "sha256": sha256_path(proposal_path),
        },
    }
    payload["output_files"] = output_files
    payload["script_sha256"] = sha256_path(SCRIPT_PATH)
    payload["source_hash_checks"]["script_sha256"] = payload["script_sha256"]
    json_text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
    if len(json_text.encode("utf-8")) >= 2 * 1024 * 1024:
        raise ValueError("committed JSON evidence exceeds 2 MiB limit")
    json_path.write_text(json_text, encoding="utf-8")
    return payload


def main() -> int:
    try:
        payload = generate_evidence()
    except Exception as exc:  # noqa: BLE001 - CLI should report failure and nonzero exit
        print(f"Stage 2.5.5 W1 audit FAILED: {exc}", file=sys.stderr)
        return 1
    print(
        "Stage 2.5.5 W1 audit written:",
        payload["output_files"]["json"]["path"],
        f"({len(payload['p1_denominator_ledger'])} ledger rows)",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
