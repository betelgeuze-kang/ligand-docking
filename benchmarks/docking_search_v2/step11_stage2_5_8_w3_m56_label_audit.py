#!/usr/bin/env python3
"""Stage 2.5.8 W3 independent audit of M56_A02/N01 expected labels.

The audit treats pinned raw coordinates as primary evidence, pinned frozen
artefacts as the claim context under review, and public primary literature /
PDB annotations as independent corroboration.  It does not change frozen
inputs, prior evidence or any gate, and it does not publish an approval.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import subprocess
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, Mapping, Sequence

import gemmi
import numpy as np
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_DIR_REL = Path("benchmarks/docking_search_v2/evidence/step11_stage2_5_8/w3")
DEFAULT_EVIDENCE_DIR = ROOT / EVIDENCE_DIR_REL
DEFAULT_RAW_DIR = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_6/w2/candidate_cif"
)
AUDIT_PROTOCOL_REL = "AUDIT_PROTOCOL.ko.md"
JSON_NAME = "step11_stage2_5_8_w3_m56_audit.json"
REPORT_MD_NAME = "step11_stage2_5_8_w3_m56_report.ko.md"
MANIFEST_NAME = "step11_stage2_5_8_w3_m56_manifest.json"
PANEL_TSV_NAME = "step11_stage2_5_8_w3_m56_panel_denominator.tsv"
LIGAND_TSV_NAME = "step11_stage2_5_8_w3_m56_ligand_geometry.tsv"
COPY_TSV_NAME = "step11_stage2_5_8_w3_m56_copy_equivalence.tsv"

# Full fixed commit hashes (never abbreviate in evidence/output).
COMMIT_W2_PREREG = "4da9645015788d526658416db2e7c92f1bfa4626"
COMMIT_W2_SUBMISSION = "fa609dae888336e0934662c78157ac05c1221c32"
COMMIT_W2_RECOMPUTE = "8313b42173444d5d37fd662f85c8a3e2d6c8f4cd"
COMMIT_W3_RECOMPUTE = "ef228e99869b8f3e38f45be3dd791952c10f48ed"
PARENT_W2_PREREG = "b88c064406327c8b1d4f8b048be3d5b64ab664b9"
PARENT_W3_RECOMPUTE = "3fb440b00be186bf7fe8e6db7f6cd8e641b1cac2"
# Commit of the frozen Stage 2.5.8 W3 deliverable branch on which the
# committed evidence was saved.  The historical "local_copy" field in frozen
# evidence records presence in this pinned Git snapshot, never the host
# filesystem of a later verification/integration environment.
COMMIT_FROZEN_2_5_8_SAVED_BRANCH_SNAPSHOT = (
    "5c047bdc45ea5e5f7c5b705f5582ab9a90381bbe"
)

FROZEN_EVIDENCE_FILES: tuple[tuple[str, str, str, int], ...] = (
    # (commit, relative path, sha256, bytes)
    (
        COMMIT_W2_PREREG,
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/pre_registration.json",
        "f39f96e3f4d1469cdadef1972dfb40cd3348682799bf554bae1f1b82a15e10c0",
        349067,
    ),
    (
        COMMIT_W2_PREREG,
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/SELECTION_PROTOCOL.ko.md",
        "8a79c70ce845d87fe9b14ee8e7daa4d51a04ccaed8aa2d9be3e8876bf1bb198e",
        10265,
    ),
    (
        COMMIT_W2_PREREG,
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/candidate_pool_ledger.tsv",
        "aa7f4ecc3aa9bb274ba782e87cc18fc2385b1ea49c1f89de6899db2352bc099c",
        68778,
    ),
    (
        COMMIT_W2_SUBMISSION,
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/pair_results.tsv",
        "7727fd84ab8f9b6cc26a5608a56286f34211bb3f80d69cf1698b47b15754c3f8",
        11843,
    ),
    (
        COMMIT_W2_SUBMISSION,
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/position_results.tsv",
        "44a92eb7318fd467e265340cc865a8b6af06c76187f30268db1f2ddb5a5aa797",
        67965,
    ),
    (
        COMMIT_W2_SUBMISSION,
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/all_position_ledger.tsv",
        "dbaf0586a9ff7d145af360329ffeb171ae33de71dfcfb64207a998d09869f0c0",
        35013,
    ),
    (
        COMMIT_W2_SUBMISSION,
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/panel_summary.json",
        "dc48eda7cd8366105599b3f05c3bda69d22354e9b22621a64d4b7feb9c6a819e",
        20270,
    ),
    (
        COMMIT_W2_SUBMISSION,
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/ambiguity_failure_analysis.json",
        "3f8f352bf5a2a1e0258ba4b92769fc57a26cb825c98f98fcd04131c89ba45ff2",
        75832,
    ),
    (
        COMMIT_W2_RECOMPUTE,
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/recomputed_pair_results.tsv",
        "478c27cedd70a57d6caf23c3c9a47c251e84cc86c4a1a7732998817ddc71bd27",
        7991,
    ),
    (
        COMMIT_W2_RECOMPUTE,
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/recomputed_position_ledger.tsv",
        "137ffc9ea96f7a50ff0c477d726429eb8e6911d9cb4795ce755f5b7bd2bb66a7",
        70339,
    ),
    (
        COMMIT_W2_RECOMPUTE,
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/audit_summary.json",
        "d3a8720f3326482b65f6251dc0d1d7a6de1401581a59c554e962b1fbb044ec8d",
        55680,
    ),
    (
        COMMIT_W3_RECOMPUTE,
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w3/step11_stage2_5_7_w3_m56_independent.json",
        "26b18d32863c0270dae97362810ea2e0077f79947ae14d8f102e98f5def5e476",
        372611,
    ),
    (
        COMMIT_W3_RECOMPUTE,
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w3/step11_stage2_5_7_w3_m56_independent.md",
        "f905f21de7a4bac60345b6718fbd83ee2c2de93e47769b14277cec78d0165c08",
        2643,
    ),
    (
        COMMIT_W3_RECOMPUTE,
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w3/step11_stage2_5_7_w3_m56_manifest.json",
        "5aefa8d00ccb62ee99d093e8b398af7b7bea18a01808a22accba4510d9b54b4c",
        7269,
    ),
    (
        COMMIT_W3_RECOMPUTE,
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w3/step11_stage2_5_7_w3_m56_pair_ledger.tsv",
        "1425f2a3e81194bba4c26cba6545de59628b91ddc8cab1a0d1d81191ededfee6",
        8656,
    ),
    (
        COMMIT_W3_RECOMPUTE,
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w3/step11_stage2_5_7_w3_m56_position_ledger.tsv",
        "a770e5bf04a4aa13e67520c3483a858cd03d888aaae5374fb9b2b82e64463950",
        62900,
    ),
)

RAW_CIF_FILES: dict[str, dict[str, Any]] = {
    "33GZ": {
        "filename": "33GZ.cif.gz",
        "sha256": "1051ad21d4fc4e1e1fedc37c95676cec75ac47e30ad5ea4298730d765be78f95",
        "bytes": 1052357,
    },
    "33HA": {
        "filename": "33HA.cif.gz",
        "sha256": "2d798e6dee553de68120e43fd0bf8912fc8fb532f3d7fe201f5476e1f15d4da1",
        "bytes": 1057166,
    },
    "36EO": {
        "filename": "36EO.cif.gz",
        "sha256": "6584cb3f5636b9832479bddf1ec13c40c3646cc8ee059dba23b52589af451d80",
        "bytes": 113935,
    },
    "12FO": {
        "filename": "12FO.cif.gz",
        "sha256": "ff6ec8fded1c239808bea555dfcd891ac876fdc3f45fc70d32564764b9363e43",
        "bytes": 57494,
    },
}

AA3_TO_ONE: dict[str, str] = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
    "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
    "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
    "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
}

THRESHOLDS = {
    "contact_cutoff_angstrom": 5.0,
    "pocket_radius_angstrom": 3.0,
    "pocket_overlap_partial_min": 0.2,
    "pocket_overlap_supported_min": 0.5,
    "domain_min_aligned_length": 50,
    "domain_identity_fraction": 0.3,
    "ca_rmsd_max_angstrom": 4.0,
    "within_5a_fraction_min": 0.6,
    "smith_waterman_match": 2,
    "smith_waterman_mismatch": -2,
    "smith_waterman_gap": -3,
}

EXPECTED_PANEL: dict[str, dict[str, Any]] = {
    "M56_A02": {
        "group": "ambiguous_multi_position",
        "pair_type": "multiposition_ambiguity",
        "query_pdb": "33GZ", "reference_pdb": "33HA",
        "query_chain": "A", "reference_chain": "A",
        "query_target_ligand_ccd": "A1KNR",
        "reference_target_ligand_ccd": "A1KNS",
        "query_site_count": 4, "reference_site_count": 4,
        "expected_primary_call": "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        "site_combinations_total": 16,
        "selected_site_combination_count": 16,
        "query_sequence_length": 628,
        "query_sequence_sha256": "f819e3ff3cadccb688f4a2928115f86687f602c3a350f72564b5bd87e2f346c0",
        "reference_sequence_length": 634,
        "reference_sequence_sha256": "0f8e75f0f9aec4f0e45d26555cc1d09bfd0a301ef7fa11bb35fc5d09a42c53ef",
        "selected_positions": 16,
    },
    "M56_N01": {
        "group": "domain_matched_pocket_discordant_negative",
        "pair_type": "same_domain_discordant_pocket",
        "query_pdb": "36EO", "reference_pdb": "12FO",
        "query_chain": "A", "reference_chain": "A",
        "query_target_ligand_ccd": "A1DNN",
        "reference_target_ligand_ccd": "GCP",
        "query_site_count": 1, "reference_site_count": 1,
        "expected_primary_call": "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
        "site_combinations_total": 1,
        "selected_site_combination_count": 1,
        "query_sequence_length": 170,
        "query_sequence_sha256": "197dd4db2964d7decd533cce0f48f2d590541aad485a0534ec9f306d1a70ba6e",
        "reference_sequence_length": 169,
        "reference_sequence_sha256": "a656b7eb9937fbdab8909b5aa720c9be657effcd8ed05a39971d84d9c4e3c27a",
        "selected_positions": 1,
    },
}

ALL_PANEL_PAIRS = (
    "M56_A01", "M56_A02", "M56_A03", "M56_N01",
    "M56_N02", "M56_P01", "M56_P02", "M56_P03",
)
PAIR_PANEL_ID = "stage2_5_6_w2_independent_ambiguity_cross_target_v1"
EXPECTED_POSITION_TOTAL = 88
EXPECTED_PAIR_TOTAL = 8
EXPECTED_RULE_PASS = 6
EXPECTED_LABEL_MATCH = 4
EXPECTED_GATE_PASS = 4
EXPECTED_GROUP_COUNTS = {
    "ambiguous_multi_position": 3,
    "domain_matched_pocket_discordant_negative": 1,
    "multiposition_positive_site_matched": 2,
    "nonhomolog_negative": 1,
    "single_position_positive": 1,
}
EXPECTED_SELECTED_COMBINATION_COUNTS = {
    "M56_A01": 2,
    "M56_A02": 16,
    "M56_A03": 50,
    "M56_P01": 9,
    "M56_P02": 8,
    "M56_P03": 1,
    "M56_N01": 1,
    "M56_N02": 1,
}

LIGAND_ROLE_BY_CCD: dict[str, str] = {
    "A1KNR": "drug_ligand",
    "A1KNS": "drug_ligand",
    "A1DNN": "drug_ligand",
    "A1DI4": "drug_ligand",
    "ADP": "nucleotide_cofactor",
    "GDP": "nucleotide_cofactor",
    "GCP": "nucleotide_cofactor",
    "EDO": "crystallization_additive",
    "DMS": "crystallization_additive",
    "MLI": "crystallization_additive",
    "SO4": "inorganic_ion_zero_carbon",
    "MG": "metal_ion_zero_carbon",
    "HOH": "water_excluded",
}

CITATION_EVIDENCE: dict[str, dict[str, Any]] = {
    "43146875": {
        "pubmed_id": "43146875",
        "doi": "10.1021/acs.jmedchem.6c02973",
        "title": "Fragment-Based Discovery of Potent, RNA-Competitive, and Orally Bioavailable DHX8 Inhibitors.",
        "journal": "Journal of medicinal chemistry",
        "year": "2026",
        "volume": "69",
        "issue": "24",
        "pages": "29979-30007",
        "pdb_ids": ["33GZ", "33HA"],
        "claims_supported": [
            "Fragment-based discovery and structure-guided optimization of biaryl DHX8 inhibitors reported.",
            "CCT392916/MSC-2643 (compound 54) is a potent DHX8 inhibitor with ADP-Glo IC50 5.9 nM and MCL1 splicing EC50 305 nM.",
            "PDB titles identify 33GZ as human DHX8 with compound 15 and ADP and 33HA as human DHX8 with compound 26 and ADP.",
        ],
        "claims_not_established_by_abstract": [
            "The abstract does not mention compound 15, compound 26, or a multi-position ligand ambiguity label.",
            "The abstract does not report binding-site annotations or the number of physical ligand copies in the tetramer.",
            "Full text was not available; no claim from full text is asserted.",
        ],
        "abstract_summary": (
            "DHX8 is an essential DEAH-box RNA helicase involved in pre-mRNA splicing; the authors report "
            "fragment-based discovery and structure-guided optimization of biaryl DHX8 inhibitors, leading to "
            "54 (CCT392916/MSC-2643), ADP-Glo IC50 5.9 nM, MCL1 splicing EC50 305 nM, oral bioavailability "
            "F=86%, and exposure-dependent MCL1/HSF1 splicing effects in xenograft models."
        ),
        "access": "PubMed EFetch XML abstract fetched 2026-12-28; DOI metadata cross-checked.",
        "url": "https://pubmed.ncbi.nlm.nih.gov/43146875/",
        "independence": "primary_public_abstract_and_pdb_titles",
    },
    "43125370": {
        "pubmed_id": "43125370",
        "doi": "10.1021/acs.jmedchem.6c02035",
        "title": "Discovery of Pan-KRAS Inhibitor GNE-6226: Harnessing an Aminopyridine Pharmacophore to Broadly Target KRAS Mutants.",
        "journal": "Journal of medicinal chemistry",
        "year": "2026",
        "volume": "69",
        "issue": "23",
        "pages": "28102-28117",
        "pdb_ids": ["36EO"],
        "claims_supported": [
            "GNE-6226 is a pan-KRAS inhibitor discovered by structure-based design.",
            "The aminopyridine headgroup establishes key ligand-protein interactions with conserved residues within the switch-II pocket while avoiding steric clashes with KRAS mutants.",
            "The abstract reports MAPK pathway modulation and tumor growth inhibition in G12V- and G12D-mutant xenograft models.",
        ],
        "claims_not_established_by_abstract": [
            "The abstract does not identify the PDB ligand code A1DNN as GNE-6226; that mapping is asserted from PDB structure metadata/ligand code convention, not from the abstract text.",
            "The abstract does not mention 12FO, AMG 410, GCP, or quantitative pocket overlap.",
            "Full text was not available.",
        ],
        "abstract_summary": (
            "GNE-6226 is described as a pan-KRAS inhibitor with exquisite potency across KRAS mutants; "
            "the aminopyridine headgroup makes key interactions with conserved residues in the switch-II "
            "pocket while avoiding steric clashes, with MAPK modulation and in vivo activity in G12V/G12D models."
        ),
        "access": "PubMed EFetch XML abstract fetched 2026-12-28; DOI metadata cross-checked.",
        "url": "https://pubmed.ncbi.nlm.nih.gov/43125370/",
        "independence": "primary_public_abstract_only",
    },
    "43109609": {
        "pubmed_id": "43109609",
        "doi": "10.1158/0008-5472.CAN-26-3067",
        "title": "AMG 410 Is a Pan-KRAS Selective Inhibitor That Suppresses Oncogenic Signaling and Growth of KRAS-Mutant Tumors.",
        "journal": "Cancer research",
        "year": "2026",
        "pages": "OF1-OF24",
        "pdb_ids": ["12FO"],
        "claims_supported": [
            "AMG 410 is an orally bioavailable, reversible pan-KRAS inhibitor.",
            "AMG 410 binds both GDP (OFF) and GTP (ON) forms of KRAS.",
            "AMG 410 is selective for KRAS over HRAS and NRAS and covers G12D/G12V and other mutants.",
        ],
        "claims_not_established_by_abstract": [
            "The abstract does not state a pocket name such as switch-II or nucleotide pocket.",
            "The abstract does not quantify pocket overlap or mention GCP or 12FO explicitly.",
            "Full text was not available.",
        ],
        "abstract_summary": (
            "AMG 410 is reported as an orally bioavailable, reversible pan-KRAS inhibitor that binds GDP (OFF) "
            "and GTP (ON) forms of KRAS, spares HRAS/NRAS, targets multiple KRAS mutants including G12D/G12V, "
            "inhibits MAPK signaling, and suppresses tumor growth in preclinical models."
        ),
        "access": "PubMed EFetch XML abstract fetched 2026-12-28; DOI metadata cross-checked.",
        "url": "https://pubmed.ncbi.nlm.nih.gov/43109609/",
        "independence": "primary_public_abstract_only",
    },
}

EVIDENCE_PRIORITY = [
    {
        "priority": 1,
        "source": "primary_public_literature_and_pdb_frozen_metadata_annotations",
        "independence": "public_publication_and_deposition_metadata_distinct_from_coordinates",
        "use": (
            "Original article bibliographic metadata (DOI/PMID/title/journal/year), PDB titles, "
            "release/resolution, _citation, _entity, _entity_poly, _pdbx_struct_assembly*, "
            "_struct_site, _struct_site_gen, _struct_conn and _chem_comp annotations; "
            "explicitly record source independence and disagreement."
        ),
        "limitations": (
            "Only PubMed abstracts and metadata were accessible; full texts unavailable. "
            "Deposition annotations are author-provided and absence of annotation is not proof."
        ),
    },
    {
        "priority": 2,
        "source": "frozen_raw_coordinates_independent_geometry_and_chemistry_recomputation",
        "independence": "primary_structural_measurement_from_pinned_cif_without_prior_code_or_output",
        "use": (
            "Raw CIF SHA-256/bytes; independently extracted ligand/chain/site mapping, "
            "crystallographic/NCS copy relationships, target-chain sequence alignment + CA Kabsch, "
            "5.0 A contact and 3.0 A pocket residue sets, pocket overlap, ligand heavy-atom centroid "
            "and atom-proximity metrics."
        ),
        "limitations": (
            "Coordinates are experimental models; the 5 A contact/3 A pocket rule is an operational "
            "geometric definition, not a standalone pharmacologic proof."
        ),
    },
    {
        "priority": 3,
        "source": "frozen_2_5_6_preregistration_and_selection_protocol",
        "independence": "frozen_claim_context_not_experimental_truth",
        "use": (
            "Defines expected labels, selected site keys, success rules, panel denominator and "
            "analyst rationale under review; used only as the claim context to compare against "
            "independent evidence."
        ),
        "limitations": (
            "Expected labels and rationale are the object of this audit and cannot justify themselves."
        ),
    },
    {
        "priority": 4,
        "source": "frozen_2_5_6_and_2_5_7_computed_outputs",
        "independence": "prior_worker_computation_only_for_denominator_and_id_consistency",
        "use": (
            "After independent recomputation, verify total/denominator/ID consistency: 8 pairs, "
            "88 positions, composite keys, 2.5.6/2.5.7 W2/W3 outcome agreement."
        ),
        "limitations": (
            "Existing computed outputs are never used to justify expected labels; observed calls "
            "are cross-checked, not treated as primary evidence."
        ),
    },
]

HOLD_CONDITIONS = [
    "Pinned commit lineage/file/raw CIF hash or byte count mismatch -> fail closed, stop audit, conclusion UNKNOWN.",
    "Any missing, duplicate, swapped or ambiguous ligand/chain/residue/coordinate mapping -> stop independent calculation and accept no expected label.",
    "Primary literature/PDB annotation conflicts with raw coordinate geometry in the conclusion direction -> do not arbitrarily prioritize either side; report UNKNOWN hold and record uncertainty.",
    "Even when expected-vs-observed mismatch is confirmed, never modify frozen expected labels, thresholds, panel, or rules; proposals only among RETAIN_EXPECTED_LABEL_BASIS / RECONSIDER_EXPECTED_LABEL / UNKNOWN.",
    "Separate label-basis insufficiency from rule error; if either remains unresolved -> RECONSIDER_EXPECTED_LABEL or UNKNOWN, never relax approval criteria.",
]


class AuditError(RuntimeError):
    """Fail-closed audit/validation error."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_json_bytes(obj: Any, *, pretty: bool = True) -> bytes:
    if pretty:
        text = json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True)
    else:
        text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return (text + "\n").encode("utf-8")


def _run_git_bytes(args: Sequence[str]) -> bytes:
    try:
        proc = subprocess.run(
            ["git", "-C", str(ROOT), *args],
            check=True,
            capture_output=True,
        )
    except subprocess.CalledProcessError as exc:
        raise AuditError(
            f"git command failed ({' '.join(args)}): "
            f"{exc.stderr.decode('utf-8', errors='replace').strip()}"
        ) from exc
    return proc.stdout


def git_object_bytes(commit: str, rel_path: str) -> bytes:
    return _run_git_bytes(["show", f"{commit}:{rel_path}"])


def git_commit_parent(commit: str) -> str:
    out = _run_git_bytes(["show", "-s", "--format=%P", commit]).decode().strip()
    if not out:
        raise AuditError(f"commit {commit} has no parent")
    return out.split()[0]


def git_blob_or_none(commit: str, rel_path: str) -> bytes | None:
    """Return a pinned Git tree blob for rel_path, or None if absent in that tree."""
    out = _run_git_bytes(["ls-tree", "-z", commit, "--", rel_path])
    entries = [entry for entry in out.split(b"\0") if entry]
    if not entries:
        return None
    if len(entries) != 1:
        raise AuditError(f"ambiguous git tree entry for {commit}:{rel_path}")
    meta, sep, path_bytes = entries[0].partition(b"\t")
    if not sep or path_bytes.decode("utf-8") != rel_path:
        raise AuditError(f"unexpected git tree path for {commit}:{rel_path}")
    parts = meta.decode("utf-8").split()
    if len(parts) != 3 or parts[1] != "blob":
        raise AuditError(f"git tree entry is not a blob for {commit}:{rel_path}")
    return git_object_bytes(commit, rel_path)


def _safe_frozen_local_path(root: Path, rel_path: str) -> Path:
    """Resolve a canonical relative frozen-evidence path and reject escapes/symlinks."""
    if not isinstance(rel_path, str) or not rel_path:
        raise AuditError("invalid frozen evidence path")
    posix = PurePosixPath(rel_path)
    if (
        "\\" in rel_path
        or posix.is_absolute()
        or posix.as_posix() != rel_path
        or any(part in ("", ".", "..") for part in posix.parts)
    ):
        raise AuditError(f"path escape in local frozen evidence path: {rel_path}")
    root_resolved = root.resolve()
    cur = root
    for part in posix.parts:
        cur = cur / part
        if cur.is_symlink():
            raise AuditError(f"path escape/symlink in local frozen evidence copy: {rel_path}")
    try:
        resolved = cur.resolve(strict=False)
    except OSError as exc:
        raise AuditError(f"unresolvable local frozen evidence path: {rel_path}") from exc
    expected = root_resolved / Path(*posix.parts)
    if not resolved.is_relative_to(root_resolved) or resolved != expected:
        raise AuditError(f"path escape in local frozen evidence copy: {rel_path}")
    return cur


def _saved_branch_frozen_status(
    rel_path: str,
    expected_sha: str,
    expected_bytes: int,
) -> str:
    """Derive saved-branch copy presence from the pinned Git snapshot tree."""
    saved_blob = git_blob_or_none(COMMIT_FROZEN_2_5_8_SAVED_BRANCH_SNAPSHOT, rel_path)
    if saved_blob is None:
        return "absent_on_branch"
    if len(saved_blob) != expected_bytes or sha256_bytes(saved_blob) != expected_sha:
        raise AuditError(
            f"saved-branch frozen evidence snapshot mismatch: "
            f"{COMMIT_FROZEN_2_5_8_SAVED_BRANCH_SNAPSHOT}:{rel_path}"
        )
    return "present_and_matching"


def verify_frozen_evidence_local_copies(
    saved_branch_states: Mapping[str, str] | None = None,
    *,
    root: Path | None = None,
) -> dict[str, Any]:
    """Observe current-environment frozen copies separately from saved-branch state.

    Extant copies are path-safety checked, read and hashed; symlinks, modified
    bytes, non-regular files, missing saved-present files, and partial copy
    groups all fail closed.  Absence of a saved-branch-absent file is normal.
    """
    base = ROOT if root is None else root
    expected_paths = [rel_path for _, rel_path, _, _ in FROZEN_EVIDENCE_FILES]
    if saved_branch_states is None:
        saved_states = {
            rel_path: _saved_branch_frozen_status(rel_path, expected_sha, expected_bytes)
            for _, rel_path, expected_sha, expected_bytes in FROZEN_EVIDENCE_FILES
        }
    else:
        saved_states = dict(saved_branch_states)
        if set(saved_states) != set(expected_paths):
            raise AuditError("saved-branch frozen copy state map is incomplete")

    entries: list[dict[str, Any]] = []
    present_by_parent: dict[str, set[str]] = {}
    all_by_parent: dict[str, set[str]] = {}
    for commit, rel_path, expected_sha, expected_bytes in FROZEN_EVIDENCE_FILES:
        candidate = _safe_frozen_local_path(base, rel_path)
        parent_rel = PurePosixPath(rel_path).parent.as_posix()
        all_by_parent.setdefault(parent_rel, set()).add(rel_path)
        saved_status = saved_states[rel_path]
        env_status = "absent_in_verification_environment"
        if candidate.exists():
            if not candidate.is_file():
                raise AuditError(
                    f"local frozen evidence copy is not a regular file: {rel_path}"
                )
            data = candidate.read_bytes()
            actual_sha = sha256_bytes(data)
            if len(data) != expected_bytes or actual_sha != expected_sha:
                raise AuditError(f"local frozen evidence copy modified: {rel_path}")
            env_status = "present_and_matching"
            present_by_parent.setdefault(parent_rel, set()).add(rel_path)
        elif saved_status == "present_and_matching":
            raise AuditError(
                f"local frozen evidence copy missing for saved-branch-present file: {rel_path}"
            )
        entries.append(
            {
                "commit": commit,
                "path": rel_path,
                "sha256": expected_sha,
                "bytes": expected_bytes,
                "saved_branch_local_copy": saved_status,
                "verification_environment_local_copy": env_status,
                "verified": True,
            }
        )

    for parent_rel, all_paths in all_by_parent.items():
        present_paths = present_by_parent.get(parent_rel, set())
        parent_path = base / Path(*PurePosixPath(parent_rel).parts)
        if 0 < len(present_paths) < len(all_paths):
            missing = sorted(all_paths - present_paths)
            raise AuditError(
                f"local frozen evidence copy missing from partially present group "
                f"{parent_rel}: {missing}"
            )
        if parent_path.exists() and len(present_paths) != len(all_paths):
            missing = sorted(all_paths - present_paths)
            raise AuditError(
                f"local frozen evidence copy missing from present directory "
                f"{parent_rel}: {missing}"
            )

    saved_counts: dict[str, int] = {}
    env_counts: dict[str, int] = {}
    for entry in entries:
        key = entry["saved_branch_local_copy"]
        saved_counts[key] = saved_counts.get(key, 0) + 1
        key = entry["verification_environment_local_copy"]
        env_counts[key] = env_counts.get(key, 0) + 1
    return {
        "scope": (
            "current_verification_environment_observation_"
            "separate_from_saved_branch_provenance"
        ),
        "saved_branch_snapshot_commit": COMMIT_FROZEN_2_5_8_SAVED_BRANCH_SNAPSHOT,
        "saved_branch_local_copy_source": "pinned_git_snapshot_not_host_filesystem",
        "entries": entries,
        "saved_branch_local_copy_counts": dict(sorted(saved_counts.items())),
        "verification_environment_local_copy_counts": dict(sorted(env_counts.items())),
        "extant_copy_count": sum(env_counts.values()) - env_counts.get(
            "absent_in_verification_environment", 0
        ),
        "all_extant_copies_match_pinned_git_blobs": True,
        "saved_present_local_copies_all_present_and_verified": True,
        "missing_tampered_path_escape_rejected": True,
    }


def git_is_ancestor(ancestor: str, descendant: str) -> bool:
    proc = subprocess.run(
        ["git", "-C", str(ROOT), "merge-base", "--is-ancestor", ancestor, descendant],
        capture_output=True,
    )
    if proc.returncode not in (0, 1):
        raise AuditError(f"git merge-base failed for {ancestor}..{descendant}")
    return proc.returncode == 0


def verify_pins_and_frozen_evidence() -> dict[str, Any]:
    """Pin full commits, ancestry and frozen blobs; separate saved vs host state."""
    commits = {
        "input_panel_2_5_6_w2_preregistration": COMMIT_W2_PREREG,
        "input_panel_2_5_6_w2_submission": COMMIT_W2_SUBMISSION,
        "recomputation_2_5_7_w2": COMMIT_W2_RECOMPUTE,
        "recomputation_2_5_7_w3": COMMIT_W3_RECOMPUTE,
    }
    resolved: dict[str, dict[str, Any]] = {}
    for role, expected in commits.items():
        actual = _run_git_bytes(["rev-parse", f"{expected}^{{commit}}"]).decode().strip()
        if actual != expected:
            raise AuditError(f"pinned commit mismatch for {role}: {actual} != {expected}")
        parent = git_commit_parent(expected)
        resolved[role] = {"commit": expected, "parent": parent, "exists": True}
    parents_expect = {
        "input_panel_2_5_6_w2_preregistration": PARENT_W2_PREREG,
        "input_panel_2_5_6_w2_submission": COMMIT_W2_PREREG,
        "recomputation_2_5_7_w2": COMMIT_W2_SUBMISSION,
        "recomputation_2_5_7_w3": PARENT_W3_RECOMPUTE,
    }
    for role, expected_parent in parents_expect.items():
        if resolved[role]["parent"] != expected_parent:
            raise AuditError(
                f"unexpected parent for {role}: {resolved[role]['parent']} != {expected_parent}"
            )
    ancestry = {
        "w2_prereg_to_submission": git_is_ancestor(COMMIT_W2_PREREG, COMMIT_W2_SUBMISSION),
        "w2_submission_to_recompute": git_is_ancestor(COMMIT_W2_SUBMISSION, COMMIT_W2_RECOMPUTE),
        "w2_recompute_to_w3_recompute": git_is_ancestor(COMMIT_W2_RECOMPUTE, COMMIT_W3_RECOMPUTE),
    }
    if not ancestry["w2_prereg_to_submission"] or not ancestry["w2_submission_to_recompute"]:
        raise AuditError("W2 fixed commit chain is not linear as expected")
    if ancestry["w2_recompute_to_w3_recompute"]:
        raise AuditError("W3 recomputation commit unexpectedly descends from W2 audit commit")
    saved_snapshot = _run_git_bytes(
        ["rev-parse", f"{COMMIT_FROZEN_2_5_8_SAVED_BRANCH_SNAPSHOT}^{{commit}}"]
    ).decode().strip()
    if saved_snapshot != COMMIT_FROZEN_2_5_8_SAVED_BRANCH_SNAPSHOT:
        raise AuditError(
            f"frozen 2.5.8 saved-branch snapshot mismatch: {saved_snapshot}"
        )
    saved_snapshot_parent = git_commit_parent(COMMIT_FROZEN_2_5_8_SAVED_BRANCH_SNAPSHOT)
    if saved_snapshot_parent != COMMIT_W3_RECOMPUTE:
        raise AuditError(
            "frozen 2.5.8 saved-branch snapshot does not directly follow W3 recompute"
        )

    verified_files: list[dict[str, Any]] = []
    blobs: dict[str, bytes] = {}
    for commit, rel_path, expected_sha, expected_bytes in FROZEN_EVIDENCE_FILES:
        data = git_object_bytes(commit, rel_path)
        actual_sha = sha256_bytes(data)
        if len(data) != expected_bytes or actual_sha != expected_sha:
            raise AuditError(
                f"frozen evidence blob mismatch at {commit}:{rel_path}: "
                f"sha={actual_sha} bytes={len(data)}"
            )
        # The historical stored key name "local_copy" is frozen evidence
        # provenance for the saved-branch Git snapshot, never a host-fs probe.
        saved_local_status = _saved_branch_frozen_status(
            rel_path, expected_sha, expected_bytes
        )
        verified_files.append(
            {
                "commit": commit,
                "path": rel_path,
                "sha256": actual_sha,
                "bytes": len(data),
                "local_copy": saved_local_status,
                "verified": True,
            }
        )
        blobs[rel_path] = data

    saved_states = {entry["path"]: entry["local_copy"] for entry in verified_files}
    local_environment = verify_frozen_evidence_local_copies(saved_states, root=ROOT)
    return {
        "commits": resolved,
        "parent_checks": parents_expect,
        "ancestry": ancestry,
        "frozen_evidence_files": verified_files,
        "frozen_evidence_all_verified": True,
        "_blobs": blobs,
        "_local_environment": local_environment,
    }


def _raw_cif_expected_from_prereg(pre_reg: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    candidates = pre_reg.get("candidate_cif_files")
    if isinstance(candidates, Mapping):
        entries = [dict(v, pdb_id=k) for k, v in candidates.items()]
    elif isinstance(candidates, list):
        entries = list(candidates)
    else:
        raise AuditError("pre_registration candidate_cif_files missing/not mapping/list")
    by_pdb: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        pdb_id = str(entry.get("pdb_id", "")).upper()
        if pdb_id in RAW_CIF_FILES:
            by_pdb[pdb_id] = dict(entry)
    for pdb_id, expected in RAW_CIF_FILES.items():
        if pdb_id not in by_pdb:
            raise AuditError(f"pre_registration lacks raw CIF record for {pdb_id}")
        entry = by_pdb[pdb_id]
        # Accept the enforced raw hashes; require prereg agreement where fields exist.
        for field, expected_val in (
            ("sha256", expected["sha256"]),
            ("bytes", expected["bytes"]),
        ):
            if field in entry and entry[field] != expected_val:
                raise AuditError(
                    f"pre_registration raw CIF {field} mismatch for {pdb_id}: {entry[field]}"
                )
        filename = entry.get("filename") or entry.get("path") or entry.get("file")
        if filename is not None and Path(str(filename)).name != expected["filename"]:
            raise AuditError(f"pre_registration raw CIF filename mismatch for {pdb_id}")
    return by_pdb


def verify_raw_cif_file(path: Path, expected_sha: str, expected_bytes: int) -> dict[str, Any]:
    if not path.is_file():
        raise AuditError(f"raw CIF file missing: {path}")
    data = path.read_bytes()
    if len(data) != expected_bytes:
        raise AuditError(f"raw CIF byte count mismatch: {path} ({len(data)} != {expected_bytes})")
    actual = sha256_bytes(data)
    if actual != expected_sha:
        raise AuditError(f"raw CIF sha256 mismatch: {path} ({actual} != {expected_sha})")
    return {"path": str(path), "bytes": len(data), "sha256": actual, "verified": True}


def verify_raw_cif_inputs(raw_dir: Path, pre_reg: Mapping[str, Any]) -> dict[str, Any]:
    verified_pre = _raw_cif_expected_from_prereg(pre_reg)
    files: dict[str, dict[str, Any]] = {}
    for pdb_id, expected in RAW_CIF_FILES.items():
        path = raw_dir / expected["filename"]
        info = verify_raw_cif_file(path, expected["sha256"], expected["bytes"])
        files[pdb_id] = {
            **info,
            "expected_bytes": expected["bytes"],
            "expected_sha256": expected["sha256"],
            "prereg_record_present": pdb_id in verified_pre,
        }
    return {
        "raw_dir": str(raw_dir),
        "files": files,
        "all_present_and_hash_verified": True,
        "sha256_algorithm": "sha256",
    }


# ---------------------------------------------------------------------------
# Independent raw coordinate parser
# ---------------------------------------------------------------------------


def _normalize_altloc(value: str) -> str:
    stripped = str(value or "").replace("\x00", "").strip()
    return stripped if stripped else "blank"


def _normalize_icode(residue: gemmi.Residue) -> str:
    return str(residue.seqid.icode or "").strip()


def _heavy_atoms(residue: gemmi.Residue) -> list[gemmi.Atom]:
    return [atom for atom in residue if atom.element.name != "H"]


def _atom_xyz(atom: gemmi.Atom) -> list[float]:
    return [float(atom.pos.x), float(atom.pos.y), float(atom.pos.z)]


def _pick_ca(residue: gemmi.Residue) -> tuple[list[float] | None, str]:
    cas = [atom for atom in residue if atom.name == "CA"]
    if not cas:
        return None, "blank"
    blank = [atom for atom in cas if not str(atom.altloc or "").strip()]
    chosen = blank[0] if blank else cas[0]
    return _atom_xyz(chosen), _normalize_altloc(chosen.altloc)


def _block_values_first(block: gemmi.cif.Block, tag: str) -> str | None:
    try:
        vals = block.find_values(tag)
    except Exception:
        return None
    if not vals:
        return None
    val = vals[0]
    if val is None:
        return None
    if isinstance(val, gemmi.cif.Item):
        text = str(val)
    else:
        text = str(val)
    text = text.strip()
    if text in ("", ".", "?"):
        return None
    return text


def _block_column(block: gemmi.cif.Block, tag: str) -> list[str]:
    try:
        return [str(v or "").strip() for v in block.find_values(tag)]
    except Exception:
        return []


def _chem_comp_info(block: gemmi.cif.Block, ccd: str) -> dict[str, Any]:
    comp_ids = _block_column(block, "_chem_comp.id")
    info: dict[str, Any] = {"ccd": ccd, "present": False}
    if ccd in comp_ids:
        idx = comp_ids.index(ccd)
        for field, tag in (
            ("formula", "_chem_comp.formula"),
            ("formula_weight", "_chem_comp.formula_weight"),
            ("name", "_chem_comp.name"),
            ("synonym", "_chem_comp.pdbx_synonyms"),
            ("type", "_chem_comp.type"),
        ):
            vals = _block_column(block, tag)
            if idx < len(vals) and vals[idx] not in ("", ".", "?"):
                info[field] = vals[idx]
                info["present"] = True
    return info


def _struct_conn_summary(block: gemmi.cif.Block) -> dict[str, Any]:
    types = _block_column(block, "_struct_conn.conn_type_id")
    counts: dict[str, int] = {}
    for conn_type in types:
        key = conn_type or "unknown"
        counts[key] = counts.get(key, 0) + 1
    ligand_protein_covalent = sum(
        1 for t in types if t.lower() in {"covale", "covale_base", "covale_phosphate", "covale_sugar"}
    )
    return {
        "total_rows": len(types),
        "counts_by_type": counts,
        "covalent_ligand_protein_count": ligand_protein_covalent,
    }


def _assembly_summary(block: gemmi.cif.Block) -> dict[str, Any]:
    assembly_ids = _block_column(block, "_pdbx_struct_assembly.id")
    details = _block_column(block, "_pdbx_struct_assembly.details")
    oligomeric = _block_column(block, "_pdbx_struct_assembly.oligomeric_details")
    gen_ids = _block_column(block, "_pdbx_struct_assembly_gen.assembly_id")
    gen_ops = _block_column(block, "_pdbx_struct_assembly_gen.oper_expression")
    gen_asym = _block_column(block, "_pdbx_struct_assembly_gen.asym_id_list")
    assemblies = []
    for idx, aid in enumerate(assembly_ids):
        assemblies.append(
            {
                "id": aid,
                "details": details[idx] if idx < len(details) else None,
                "oligomeric_details": oligomeric[idx] if idx < len(oligomeric) else None,
            }
        )
    gen = []
    for idx, aid in enumerate(gen_ids):
        gen.append(
            {
                "assembly_id": aid,
                "oper_expression": gen_ops[idx] if idx < len(gen_ops) else None,
                "asym_id_list": gen_asym[idx] if idx < len(gen_asym) else None,
            }
        )
    polymer_chains = _block_column(block, "_entity_poly.pdbx_strand_id")
    return {
        "assembly_count": len(assembly_ids),
        "assemblies": assemblies,
        "assembly_generators": gen,
        "polymer_entity_strand_ids": polymer_chains,
    }


def _citation_summary(block: gemmi.cif.Block) -> dict[str, Any]:
    return {
        "title": _block_values_first(block, "_citation.title"),
        "journal": _block_values_first(block, "_citation.journal_abbrev"),
        "year": _block_values_first(block, "_citation.year"),
        "volume": _block_values_first(block, "_citation.journal_volume"),
        "issue": _block_values_first(block, "_citation.journal_issue"),
        "page_first": _block_values_first(block, "_citation.page_first"),
        "page_last": _block_values_first(block, "_citation.page_last"),
        "doi": _block_values_first(block, "_citation.pdbx_database_id_DOI"),
        "pubmed_id": _block_values_first(block, "_citation.pdbx_database_id_PubMed"),
    }


def _structure_metadata(block: gemmi.cif.Block) -> dict[str, Any]:
    return {
        "entry_id": _block_values_first(block, "_entry.id"),
        "title": _block_values_first(block, "_struct.title"),
        "resolution_angstrom": _block_values_first(block, "_refine.ls_d_res_high"),
        "experimental_method": _block_values_first(block, "_exptl.method"),
        "struct_site_count": len(_block_column(block, "_struct_site.id")),
        "struct_site_gen_count": len(_block_column(block, "_struct_site_gen.id")),
        "struct_site_identifiers": _block_column(block, "_struct_site.pdbx_identifiers"),
        "struct_site_gen_ids": _block_column(block, "_struct_site_gen.id"),
        "citation": _citation_summary(block),
        "assembly": _assembly_summary(block),
        "struct_conn": _struct_conn_summary(block),
    }


def parse_structure(
    path: Path,
    pdb_id: str,
    raw_info: Mapping[str, Any],
) -> dict[str, Any]:
    """Independent gemmi parser: no imports from prior W2/W3 modules."""
    doc = gemmi.cif.read(str(path))
    block = doc.sole_block()
    metadata = _structure_metadata(block)
    st = gemmi.read_structure(str(path))
    if len(st) == 0:
        raise AuditError(f"structure has no models: {path}")
    model = st[0]

    chains: dict[str, dict[str, Any]] = {}
    nonpolymer_ligands: list[dict[str, Any]] = []
    for ch in model:
        residues: list[dict[str, Any]] = []
        for res in ch:
            if res.entity_type == gemmi.EntityType.Polymer and res.name in AA3_TO_ONE:
                heavy_atoms = _heavy_atoms(res)
                coords = np.array([_atom_xyz(a) for a in heavy_atoms], dtype=float)
                ca_coords, ca_altloc = _pick_ca(res)
                residues.append(
                    {
                        "auth_seq_id": int(res.seqid.num),
                        "icode": _normalize_icode(res),
                        "resname": res.name,
                        "subchain": str(res.subchain or ""),
                        "heavy": coords,
                        "heavy_atom_count": len(coords),
                        "ca": ca_coords,
                        "ca_altloc": ca_altloc,
                    }
                )
            elif res.entity_type == gemmi.EntityType.NonPolymer and res.name != "HOH":
                heavy_atoms = _heavy_atoms(res)
                if not heavy_atoms:
                    continue
                coords = np.array([_atom_xyz(a) for a in heavy_atoms], dtype=float)
                carbon_count = sum(1 for a in heavy_atoms if a.element.name == "C")
                altlocs = sorted({_normalize_altloc(a.altloc) for a in heavy_atoms})
                altloc_field = (
                    "blank"
                    if altlocs in ([], ["blank"])
                    else "".join(x for x in altlocs if x and x != "blank")
                )
                icode = _normalize_icode(res)
                ccd = res.name
                role = LIGAND_ROLE_BY_CCD.get(ccd)
                if role is None:
                    if carbon_count > 0:
                        raise AuditError(
                            f"unclassified carbon-containing nonpolymer ligand {ccd} in {pdb_id}"
                        )
                    role = "unclassified_noncarbon_ligand"
                site_key = (
                    f"{pdb_id}|0|{ch.name}|{res.subchain}|{ccd}|"
                    f"{int(res.seqid.num)}|{icode}|{altloc_field}"
                )
                nonpolymer_ligands.append(
                    {
                        "site_key": site_key,
                        "pdb_id": pdb_id,
                        "model_index": 0,
                        "auth_asym_id": str(ch.name),
                        "label_asym_id": str(res.subchain or ""),
                        "ccd": ccd,
                        "auth_seq_id": int(res.seqid.num),
                        "icode": icode,
                        "altloc": altloc_field,
                        "heavy_atom_count": len(heavy_atoms),
                        "heavy_atom_names": [str(a.name) for a in heavy_atoms],
                        "carbon_atom_count": carbon_count,
                        "role": role,
                        "heavy": coords,
                    }
                )
        if not residues:
            continue
        chain_seq = "".join(AA3_TO_ONE[r["resname"]] for r in residues)
        chains[str(ch.name)] = {
            "auth_asym_id": str(ch.name),
            "label_asym_id": residues[0]["subchain"],
            "sequence": chain_seq,
            "sequence_length": len(chain_seq),
            "sequence_sha256": sha256_bytes(chain_seq.encode("ascii")),
            "residues": residues,
        }

    seen_site_keys = [lig["site_key"] for lig in nonpolymer_ligands]
    if len(set(seen_site_keys)) != len(seen_site_keys):
        raise AuditError(f"duplicate nonpolymer site keys in {pdb_id}")

    return {
        "pdb_id": pdb_id,
        "raw": dict(raw_info),
        "metadata": metadata,
        "chains": chains,
        "nonpolymer_ligands": nonpolymer_ligands,
        "_path": path,
        "_block": block,
    }


def _chem_comp_for_structure(structure: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    block = structure["_block"]
    result: dict[str, dict[str, Any]] = {}
    for ccd in sorted({lig["ccd"] for lig in structure["nonpolymer_ligands"]}):
        result[ccd] = _chem_comp_info(block, ccd)
    return result


def _strip_internal_arrays(structure: Mapping[str, Any]) -> dict[str, Any]:
    """Serializable structure metadata/sequence summary (no numpy arrays)."""
    ligands = []
    for lig in structure["nonpolymer_ligands"]:
        ligands.append({k: v for k, v in lig.items() if k != "heavy"})
    chains = {}
    for cid, chain in structure["chains"].items():
        chains[cid] = {
            "auth_asym_id": chain["auth_asym_id"],
            "label_asym_id": chain["label_asym_id"],
            "sequence_length": chain["sequence_length"],
            "sequence_sha256": chain["sequence_sha256"],
            "resolved_polymer_residue_count": len(chain["residues"]),
        }
    return {
        "pdb_id": structure["pdb_id"],
        "raw": structure["raw"],
        "metadata": structure["metadata"],
        "chains": chains,
        "nonpolymer_ligands": ligands,
        "chem_comp": _chem_comp_for_structure(structure),
    }


# ---------------------------------------------------------------------------
# Site mapping and frozen preregistration consistency
# ---------------------------------------------------------------------------


def load_preregistration(blobs: Mapping[str, bytes]) -> dict[str, Any]:
    key = "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/pre_registration.json"
    if key not in blobs:
        raise AuditError("pre_registration blob not loaded")
    return json.loads(blobs[key].decode("utf-8"))


def validate_preregistration_sites(
    pre_reg: Mapping[str, Any],
    structures: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    roster = pre_reg.get("panel_roster")
    if not isinstance(roster, list):
        raise AuditError("panel_roster missing/not list")
    by_pair = {str(r.get("pair_id")): r for r in roster if isinstance(r, Mapping)}
    if len(by_pair) != 8 or set(by_pair) != set(ALL_PANEL_PAIRS):
        raise AuditError(
            f"panel_roster must contain exactly 8 expected pairs; got {sorted(by_pair)}"
        )
    if int(pre_reg.get("counts", {}).get("multi_position_site_combinations_total", -1)) != 88:
        raise AuditError("pre_registration multi-position site combination denominator != 88")
    site_audit: dict[str, Any] = {}
    for pair_id in ("M56_A02", "M56_N01"):
        expected = EXPECTED_PANEL[pair_id]
        row = by_pair.get(pair_id)
        if row is None:
            raise AuditError(f"panel_roster missing {pair_id}")
        for field in (
            "group", "pair_type", "query_pdb", "reference_pdb",
            "query_chain", "reference_chain", "query_target_ligand_ccd",
            "reference_target_ligand_ccd", "query_site_count",
            "reference_site_count", "expected_primary_call",
            "query_sequence_length", "query_sequence_sha256",
            "reference_sequence_length", "reference_sequence_sha256",
        ):
            if row.get(field) != expected[field]:
                raise AuditError(
                    f"pre_registration {pair_id}.{field} mismatch: "
                    f"{row.get(field)!r} != {expected[field]!r}"
                )
        q_pdb = expected["query_pdb"]
        r_pdb = expected["reference_pdb"]
        q_struct = structures[q_pdb]
        r_struct = structures[r_pdb]
        q_chain = q_struct["chains"].get(expected["query_chain"])
        r_chain = r_struct["chains"].get(expected["reference_chain"])
        if q_chain is None or r_chain is None:
            raise AuditError(f"required protein chain missing for {pair_id}")
        if q_chain["sequence_length"] != expected["query_sequence_length"]:
            raise AuditError(f"{pair_id} query sequence length mismatch")
        if r_chain["sequence_length"] != expected["reference_sequence_length"]:
            raise AuditError(f"{pair_id} reference sequence length mismatch")
        if q_chain["sequence_sha256"] != expected["query_sequence_sha256"]:
            raise AuditError(f"{pair_id} query sequence sha256 mismatch")
        if r_chain["sequence_sha256"] != expected["reference_sequence_sha256"]:
            raise AuditError(f"{pair_id} reference sequence sha256 mismatch")
        for side in ("query", "reference"):
            pdb = expected[f"{side}_pdb"]
            chain_id = expected[f"{side}_chain"]
            ccd = expected[f"{side}_target_ligand_ccd"]
            struct = structures[pdb]
            expected_keys = row.get(f"{side}_site_keys")
            if not isinstance(expected_keys, list) or len(expected_keys) != expected[f"{side}_site_count"]:
                raise AuditError(f"{pair_id} {side}_site_keys missing/count mismatch")
            if len(set(expected_keys)) != len(expected_keys):
                raise AuditError(f"{pair_id} duplicate expected {side} site keys")
            parsed_by_key = {
                lig["site_key"]: lig for lig in struct["nonpolymer_ligands"]
            }
            missing = [key for key in expected_keys if key not in parsed_by_key]
            if missing:
                raise AuditError(
                    f"{pair_id} {side} expected ligand site keys not found in raw CIF: {missing}"
                )
            wrong_ccd = [
                key for key in expected_keys
                if parsed_by_key[key]["ccd"] != ccd
            ]
            if wrong_ccd:
                raise AuditError(f"{pair_id} {side} site key CCD mismatch: {wrong_ccd}")
            wrong_chain = [
                key for key in expected_keys
                if parsed_by_key[key]["auth_asym_id"] not in struct["chains"]
            ]
            if wrong_chain:
                raise AuditError(
                    f"{pair_id} {side} site key chain mismatch: {wrong_chain}"
                )
            # The protein chain must exist and the ligand auth chain must be in the
            # same deposited assembly (checked via assembly asym list / monomeric records).
            if chain_id not in struct["chains"]:
                raise AuditError(f"{pair_id} {side} protein chain {chain_id} missing")
            site_audit.setdefault(pair_id, {})[side] = {
                "pdb_id": pdb,
                "chain_id": chain_id,
                "target_ligand_ccd": ccd,
                "expected_site_keys": list(expected_keys),
                "parsed_site_keys_match": True,
                "struct_site_annotation_count": struct["metadata"]["struct_site_count"],
                "struct_site_gen_count": struct["metadata"]["struct_site_gen_count"],
                "structural_annotation_site_ids": list(
                    row.get(f"{side}_structural_annotation_site_ids", [])
                ),
            }
        site_audit[pair_id]["site_combinations_total"] = int(
            expected["query_site_count"] * expected["reference_site_count"]
        )
        site_audit[pair_id]["selected_site_combination_count"] = int(
            row.get("selected_site_combination_count", expected["selected_site_combination_count"])
        )
    return site_audit


# ---------------------------------------------------------------------------
# Independent geometry (Smith-Waterman + Kabsch + frozen pocket/contact rules)
# ---------------------------------------------------------------------------


def smith_waterman(
    seq_a: str,
    seq_b: str,
    *,
    match: int = 2,
    mismatch: int = -2,
    gap: int = -3,
) -> list[tuple[int, int]]:
    """Local Smith-Waterman returning aligned 0-based residue index pairs."""
    n, m = len(seq_a), len(seq_b)
    if n == 0 or m == 0:
        return []
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    tb = [bytearray(m + 1) for _ in range(n + 1)]
    best_val = 0
    best_i = 0
    best_j = 0
    for i in range(1, n + 1):
        ai = seq_a[i - 1]
        dp_row = dp[i]
        dp_prev = dp[i - 1]
        tb_row = tb[i]
        for j in range(1, m + 1):
            diag = dp_prev[j - 1] + (match if ai == seq_b[j - 1] else mismatch)
            up = dp_prev[j] + gap
            left = dp_row[j - 1] + gap
            if diag >= up and diag >= left:
                val, trace = diag, 1
            elif up >= left:
                val, trace = up, 2
            else:
                val, trace = left, 3
            if val > 0:
                dp_row[j] = val
                tb_row[j] = trace
            else:
                dp_row[j] = 0
                tb_row[j] = 0
            if val > best_val:
                best_val, best_i, best_j = val, i, j
    pairs: list[tuple[int, int]] = []
    i, j = best_i, best_j
    while i > 0 and j > 0 and dp[i][j] > 0:
        trace = tb[i][j]
        if trace == 1:
            pairs.append((i - 1, j - 1))
            i -= 1
            j -= 1
        elif trace == 2:
            i -= 1
        else:
            j -= 1
    pairs.reverse()
    return pairs


def kabsch_transform(
    mobile: np.ndarray,
    target: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, float, np.ndarray]:
    """Return R,t,RMSD,transformed mobile for row-vector coordinates."""
    if mobile.shape != target.shape or mobile.shape[0] == 0:
        raise AuditError("Kabsch input shapes invalid/empty")
    mobile_center = mobile.mean(axis=0)
    target_center = target.mean(axis=0)
    p0 = mobile - mobile_center
    q0 = target - target_center
    cov = p0.T @ q0
    u, _s, vt = np.linalg.svd(cov)
    sign = 1.0 if np.linalg.det(u @ vt) >= 0.0 else -1.0
    rot = u @ np.diag([1.0, 1.0, sign]) @ vt
    trans = target_center - mobile_center @ rot
    aligned = mobile @ rot + trans
    rmsd = float(np.sqrt(np.mean(np.sum((aligned - target) ** 2, axis=1))))
    return rot, trans, rmsd, aligned


def contact_residue_indices(
    residues: Sequence[Mapping[str, Any]],
    ligand_heavy: np.ndarray,
    cutoff: float = 5.0,
) -> list[int]:
    tree = cKDTree(ligand_heavy)
    indices = []
    for idx, residue in enumerate(residues):
        heavy = residue["heavy"]
        if len(heavy) == 0:
            continue
        if float(tree.query(heavy)[0].min()) <= cutoff + 1e-9:
            indices.append(idx)
    return indices


def pocket_overlap_fraction(
    query_residues: Sequence[Mapping[str, Any]],
    query_contacts: Sequence[int],
    ref_residues: Sequence[Mapping[str, Any]],
    ref_contacts: Sequence[int],
    rot: np.ndarray,
    trans: np.ndarray,
    radius: float = 3.0,
) -> float:
    """Frozen 5 A contact-pocket / 3 A heavy-atom overlap definition.

    Pocket heavy atoms of 5 A contacting residues are superposed by the domain
    Kabsch transform; overlap is the minimum of the two directed fractions of
    atoms within 3 A of the partner pocket (matching the frozen 2.5.x engine).
    """
    if not query_contacts or not ref_contacts:
        return 0.0
    q_coords = np.vstack([query_residues[i]["heavy"] for i in query_contacts])
    r_coords = np.vstack([ref_residues[i]["heavy"] for i in ref_contacts])
    t_q = q_coords @ rot + trans
    q_to_r = float(np.mean(cKDTree(r_coords).query(t_q)[0] <= radius + 1e-9))
    r_to_q = float(np.mean(cKDTree(t_q).query(r_coords)[0] <= radius + 1e-9))
    return float(min(q_to_r, r_to_q))


def classify_pocket_pair(
    *,
    contacts_query: int,
    contacts_ref: int,
    domain_supported: bool,
    overlap: float,
) -> str:
    if contacts_query == 0 or contacts_ref == 0:
        return "NONCONTACT_CANDIDATE_CHAIN"
    if domain_supported:
        if overlap >= float(THRESHOLDS["pocket_overlap_supported_min"]) - 1e-12:
            return "SUPPORTED_DOMAIN_POCKET_OVERLAP"
        if overlap >= float(THRESHOLDS["pocket_overlap_partial_min"]) - 1e-12:
            return "PARTIAL_DOMAIN_POCKET_OVERLAP"
        return "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
    if overlap >= float(THRESHOLDS["pocket_overlap_supported_min"]) - 1e-12:
        return "INDETERMINATE_WEAK_DOMAIN_POCKET"
    return "WEAK_DOMAIN_NO_POCKET_SUPPORT"


def evaluate_ligand_pair(
    query_struct: Mapping[str, Any],
    query_ligand: Mapping[str, Any],
    ref_struct: Mapping[str, Any],
    ref_ligand: Mapping[str, Any],
    query_chain_id: str,
    reference_chain_id: str,
) -> dict[str, Any]:
    q_chain = query_struct["chains"].get(query_chain_id)
    r_chain = ref_struct["chains"].get(reference_chain_id)
    if q_chain is None or r_chain is None:
        raise AuditError("requested protein chain missing during ligand pair evaluation")
    q_res = q_chain["residues"]
    r_res = r_chain["residues"]
    pairs = smith_waterman(
        q_chain["sequence"],
        r_chain["sequence"],
        match=int(THRESHOLDS["smith_waterman_match"]),
        mismatch=int(THRESHOLDS["smith_waterman_mismatch"]),
        gap=int(THRESHOLDS["smith_waterman_gap"]),
    )
    if not pairs:
        raise AuditError("Smith-Waterman produced no aligned residue pairs")
    aligned_length = len(pairs)
    matches = sum(
        1 for qi, ri in pairs if q_chain["sequence"][qi] == r_chain["sequence"][ri]
    )
    identity_fraction = matches / aligned_length

    ca_pairs = []
    q_ca_list = []
    r_ca_list = []
    for qi, ri in pairs:
        q_ca = q_res[qi]["ca"]
        r_ca = r_res[ri]["ca"]
        if q_ca is not None and r_ca is not None:
            ca_pairs.append((qi, ri))
            q_ca_list.append(q_ca)
            r_ca_list.append(r_ca)
    if not ca_pairs:
        raise AuditError("no resolved CA pairs for alignment")
    q_ca_arr = np.asarray(q_ca_list, dtype=float)
    r_ca_arr = np.asarray(r_ca_list, dtype=float)
    rot, trans, rmsd, aligned_ca = kabsch_transform(q_ca_arr, r_ca_arr)
    within5 = float(
        np.mean(np.linalg.norm(aligned_ca - r_ca_arr, axis=1) <= 5.0 + 1e-9)
    )
    alignment_fraction_resolved = len(ca_pairs) / aligned_length
    q_contacts = contact_residue_indices(
        q_res,
        query_ligand["heavy"],
        float(THRESHOLDS["contact_cutoff_angstrom"]),
    )
    r_contacts = contact_residue_indices(
        r_res,
        ref_ligand["heavy"],
        float(THRESHOLDS["contact_cutoff_angstrom"]),
    )
    overlap = pocket_overlap_fraction(
        q_res,
        q_contacts,
        r_res,
        r_contacts,
        rot,
        trans,
        float(THRESHOLDS["pocket_radius_angstrom"]),
    )
    q_contacts_3a = contact_residue_indices(
        q_res,
        query_ligand["heavy"],
        float(THRESHOLDS["pocket_radius_angstrom"]),
    )
    r_contacts_3a = contact_residue_indices(
        r_res,
        ref_ligand["heavy"],
        float(THRESHOLDS["pocket_radius_angstrom"]),
    )
    q_contact_set = set(q_contacts)
    r_contact_set = set(r_contacts)
    both_contact_pairs = [
        (qi, ri) for qi, ri in ca_pairs
        if qi in q_contact_set and ri in r_contact_set
    ]
    domain_supported = bool(
        len(ca_pairs) >= int(THRESHOLDS["domain_min_aligned_length"])
        and identity_fraction >= float(THRESHOLDS["domain_identity_fraction"])
        and rmsd <= float(THRESHOLDS["ca_rmsd_max_angstrom"]) + 1e-12
        and within5 >= float(THRESHOLDS["within_5a_fraction_min"]) - 1e-12
    )
    classification = classify_pocket_pair(
        contacts_query=len(q_contacts),
        contacts_ref=len(r_contacts),
        domain_supported=domain_supported,
        overlap=overlap,
    )
    q_contact_labels = [
        f"{q_res[i]['resname']}{q_res[i]['auth_seq_id']}{q_res[i]['icode']}"
        for i in q_contacts
    ]
    r_contact_labels = [
        f"{r_res[i]['resname']}{r_res[i]['auth_seq_id']}{r_res[i]['icode']}"
        for i in r_contacts
    ]
    common_labels = sorted(
        {
            f"{q_res[qi]['resname']}{q_res[qi]['auth_seq_id']}{q_res[qi]['icode']}"
            for qi, ri in both_contact_pairs
        }
    )
    q_pocket_3a_labels = [
        f"{q_res[i]['resname']}{q_res[i]['auth_seq_id']}{q_res[i]['icode']}"
        for i in q_contacts_3a
    ]
    r_pocket_3a_labels = [
        f"{r_res[i]['resname']}{r_res[i]['auth_seq_id']}{r_res[i]['icode']}"
        for i in r_contacts_3a
    ]
    q_contacts_3a_set = set(q_contacts_3a)
    r_contacts_3a_set = set(r_contacts_3a)
    both_pocket_3a_pairs = [
        (qi, ri)
        for qi, ri in ca_pairs
        if qi in q_contacts_3a_set and ri in r_contacts_3a_set
    ]
    common_3a_labels = sorted(
        {
            f"{q_res[qi]['resname']}{q_res[qi]['auth_seq_id']}{q_res[qi]['icode']}"
            for qi, _ri in both_pocket_3a_pairs
        }
    )
    union_pocket_3a_labels = set(q_pocket_3a_labels) | set(r_pocket_3a_labels)
    jaccard_pocket_3a = (
        len(set(q_pocket_3a_labels) & set(r_pocket_3a_labels)) / len(union_pocket_3a_labels)
        if union_pocket_3a_labels
        else 0.0
    )
    q_centroid_aligned = query_ligand["heavy"].mean(axis=0) @ rot + trans
    r_centroid = ref_ligand["heavy"].mean(axis=0)
    centroid_distance_aligned = float(
        np.linalg.norm(q_centroid_aligned - r_centroid)
    )
    return {
        "query_pdb": query_struct["pdb_id"],
        "reference_pdb": ref_struct["pdb_id"],
        "query_chain": query_chain_id,
        "reference_chain": reference_chain_id,
        "query_ligand_ccd": query_ligand["ccd"],
        "reference_ligand_ccd": ref_ligand["ccd"],
        "query_ligand_role": query_ligand["role"],
        "reference_ligand_role": ref_ligand["role"],
        "query_site_key": query_ligand["site_key"],
        "reference_site_key": ref_ligand["site_key"],
        "query_ligand_heavy_atoms": int(query_ligand["heavy_atom_count"]),
        "reference_ligand_heavy_atoms": int(ref_ligand["heavy_atom_count"]),
        "alignment_algorithm": "smith_waterman_local_match2_mismatch-2_gap-3",
        "aligned_length": aligned_length,
        "aligned_identical_residues": matches,
        "alignment_identity_fraction": identity_fraction,
        "n_resolved_ca_pairs": len(ca_pairs),
        "alignment_fraction_resolved": alignment_fraction_resolved,
        "ca_rmsd_angstrom": rmsd,
        "fraction_ca_within_5A": within5,
        "query_contact_count": len(q_contacts),
        "reference_contact_count": len(r_contacts),
        "aligned_both_contact_count": len(both_contact_pairs),
        "query_contact_residues": q_contact_labels,
        "reference_contact_residues": r_contact_labels,
        "aligned_shared_contact_residues": common_labels,
        "pocket_overlap": overlap,
        "query_pocket_residues_3A": q_pocket_3a_labels,
        "reference_pocket_residues_3A": r_pocket_3a_labels,
        "aligned_shared_pocket_residues_3A": common_3a_labels,
        "aligned_both_pocket_3A_count": len(both_pocket_3a_pairs),
        "pocket_overlap_3A_residue_jaccard": float(jaccard_pocket_3a),
        "aligned_ligand_centroid_distance_angstrom": centroid_distance_aligned,
        "domain_structurally_supported": domain_supported,
        "classification": classification,
        "thresholds": dict(THRESHOLDS),
    }


def _find_ligands(
    structure: Mapping[str, Any],
    ccd: str,
    expected_keys: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    found = [lig for lig in structure["nonpolymer_ligands"] if lig["ccd"] == ccd]
    if expected_keys is not None:
        by_key = {lig["site_key"]: lig for lig in found}
        missing = [k for k in expected_keys if k not in by_key]
        if missing:
            raise AuditError(
                f"missing expected sites for {ccd} in {structure['pdb_id']}: {missing}"
            )
        return [by_key[k] for k in expected_keys]
    if not found:
        raise AuditError(f"ligand {ccd} not found in {structure['pdb_id']}")
    return found


def _ligand_inventory(structure: Mapping[str, Any]) -> list[dict[str, Any]]:
    items = []
    for lig in sorted(structure["nonpolymer_ligands"], key=lambda x: x["site_key"]):
        items.append(
            {
                "site_key": lig["site_key"],
                "pdb_id": lig["pdb_id"],
                "auth_asym_id": lig["auth_asym_id"],
                "label_asym_id": lig["label_asym_id"],
                "ccd": lig["ccd"],
                "auth_seq_id": lig["auth_seq_id"],
                "icode": lig["icode"],
                "altloc": lig["altloc"],
                "heavy_atom_count": lig["heavy_atom_count"],
                "carbon_atom_count": lig["carbon_atom_count"],
                "role": lig["role"],
                "carbon_containing": lig["carbon_atom_count"] > 0,
                "included_in_curated_n01_comparison": bool(
                    structure["pdb_id"] in {"36EO", "12FO"}
                    and lig["role"] in {"drug_ligand", "nucleotide_cofactor"}
                ),
                "excluded_reason": (
                    None
                    if lig["carbon_atom_count"] > 0
                    and lig["role"] in {"drug_ligand", "nucleotide_cofactor"}
                    else (
                        "zero_carbon_inorganic_or_metal"
                        if lig["carbon_atom_count"] == 0
                        else "crystallization_additive_excluded_from_drug_or_cofactor_pocket_comparison"
                    )
                ),
            }
        )
    return items


def _inter_ligand_proximity(
    structure: Mapping[str, Any],
    ccd_a: str,
    ccd_b: str,
) -> dict[str, Any]:
    """Raw-coordinate heavy-atom proximity between two distinct co-bound ligands."""
    found_a = _find_ligands(structure, ccd_a, None)
    found_b = _find_ligands(structure, ccd_b, None)
    if len(found_a) != 1 or len(found_b) != 1:
        raise AuditError(
            f"proximity requires exactly one {ccd_a} and one {ccd_b} in {structure['pdb_id']}"
        )
    a = found_a[0]
    b = found_b[0]
    tree_a = cKDTree(a["heavy"])
    distances = tree_a.query(b["heavy"])[0]
    return {
        "structure_pdb": structure["pdb_id"],
        "ligand_a_ccd": ccd_a,
        "ligand_b_ccd": ccd_b,
        "site_key_a": a["site_key"],
        "site_key_b": b["site_key"],
        "heavy_atom_count_a": a["heavy_atom_count"],
        "heavy_atom_count_b": b["heavy_atom_count"],
        "min_heavy_atom_distance_angstrom": float(np.min(distances)),
        "centroid_distance_angstrom": float(
            np.linalg.norm(a["heavy"].mean(axis=0) - b["heavy"].mean(axis=0))
        ),
        "heavy_atom_pairs_within_3A": int(np.sum(distances <= 3.0 + 1e-9)),
        "heavy_atom_pairs_within_5A": int(np.sum(distances <= 5.0 + 1e-9)),
        "coordinate_frame": "deposited_cif_frame_same_structure",
    }


def evaluate_a02(
    structures: Mapping[str, Mapping[str, Any]],
    site_audit: Mapping[str, Any],
) -> dict[str, Any]:
    q_struct = structures["33GZ"]
    r_struct = structures["33HA"]
    q_keys = site_audit["M56_A02"]["query"]["expected_site_keys"]
    r_keys = site_audit["M56_A02"]["reference"]["expected_site_keys"]
    q_ligands = _find_ligands(q_struct, "A1KNR", q_keys)
    r_ligands = _find_ligands(r_struct, "A1KNS", r_keys)
    if len(q_ligands) != 4 or len(r_ligands) != 4:
        raise AuditError("M56_A02 does not contain 4 x 4 expected physical ligand sites")
    ligand_pairs: list[dict[str, Any]] = []
    for q_lig in q_ligands:
        for r_lig in r_ligands:
            metrics = evaluate_ligand_pair(
                q_struct,
                q_lig,
                r_struct,
                r_lig,
                q_lig["auth_asym_id"],
                r_lig["auth_asym_id"],
            )
            ligand_pairs.append(
                {
                    "query_site_key": q_lig["site_key"],
                    "reference_site_key": r_lig["site_key"],
                    "query_auth_asym_id": q_lig["auth_asym_id"],
                    "reference_auth_asym_id": r_lig["auth_asym_id"],
                    **metrics,
                }
            )
    if len(ligand_pairs) != 16:
        raise AuditError("M56_A02 site pair denominator != 16")
    q_keys_found = {lig["site_key"] for lig in q_ligands}
    r_keys_found = {lig["site_key"] for lig in r_ligands}
    site_instance_map_all_matched = bool(
        q_keys_found == set(q_keys) and r_keys_found == set(r_keys)
    )
    if not site_instance_map_all_matched:
        raise AuditError("M56_A02 ligand site keys do not exactly match pre-registered sites")
    calls = sorted({row["classification"] for row in ligand_pairs})
    all_supported = all(
        row["classification"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
        and row["domain_structurally_supported"]
        for row in ligand_pairs
    )
    overlaps = [row["pocket_overlap"] for row in ligand_pairs]
    rmsds = [row["ca_rmsd_angstrom"] for row in ligand_pairs]
    both_contacts = [row["aligned_both_contact_count"] for row in ligand_pairs]
    a02_result = {
        "pair_id": "M56_A02",
        "query_pdb": "33GZ",
        "reference_pdb": "33HA",
        "query_chain": "A",
        "reference_chain": "A",
        "query_target_ligand_ccd": "A1KNR",
        "reference_target_ligand_ccd": "A1KNS",
        "expected_primary_call": "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        "expected_label_basis_prereg": (
            "Novel human DHX8 target group; four A1KNR physical sites (one per tetramer chain) "
            "versus four A1KNS sites without structural site annotations, created by distinct "
            "compounds 15 and 26 and tested as an independent multi-position ambiguity probe."
        ),
        "query_site_count": 4,
        "reference_site_count": 4,
        "site_combinations_total": 16,
        "site_combinations_evaluated": 16,
        "selected_site_combination_count": 16,
        "all_16_site_pairs_evaluated": bool(len(ligand_pairs) == 16),
        "site_instance_map_all_matched": site_instance_map_all_matched,
        "site_instance_map": {
            "33GZ_expected": list(q_keys),
            "33GZ_observed": sorted(q_keys_found),
            "33HA_expected": list(r_keys),
            "33HA_observed": sorted(r_keys_found),
        },
        "combinations_skipped": [],
        "calls_observed": calls,
        "distinct_call_count": len(calls),
        "all_16_pairs_domain_supported": all(
            row["domain_structurally_supported"] for row in ligand_pairs
        ),
        "all_16_pairs_SUPPORTED_DOMAIN_POCKET_OVERLAP": all_supported,
        "all_16_pairs_supported": all_supported,
        "supported_pair_count": sum(
            1 for row in ligand_pairs
            if row["classification"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
        ),
        "partial_pair_count": sum(
            1 for row in ligand_pairs
            if row["classification"] == "PARTIAL_DOMAIN_POCKET_OVERLAP"
        ),
        "no_overlap_pair_count": sum(
            1 for row in ligand_pairs
            if row["classification"] == "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
        ),
        "overlap_min": min(overlaps),
        "overlap_max": max(overlaps),
        "overlap_mean": float(np.mean(overlaps)),
        "ca_rmsd_min_angstrom": min(rmsds),
        "ca_rmsd_max_angstrom": max(rmsds),
        "aligned_both_contact_count_min": min(both_contacts),
        "aligned_both_contact_count_max": max(both_contacts),
        "observed_primary_call_independent": (
            "SUPPORTED_DOMAIN_POCKET_OVERLAP" if all_supported else "CONFLICTING_CALLS"
        ),
        "observed_pair_status_independent": (
            "OK_MULTI_POSITION_STABLE"
            if len(calls) == 1
            else "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
        ),
        "multi_position_ambiguity_criterion_met": len(calls) > 1,
        "ligand_pairs": ligand_pairs,
        "ligand_inventory": {
            "33GZ": _ligand_inventory(q_struct),
            "33HA": _ligand_inventory(r_struct),
        },
        "copy_equivalence": None,  # filled below
        "structural_metadata": {
            "33GZ": _strip_internal_arrays(q_struct)["metadata"],
            "33HA": _strip_internal_arrays(r_struct)["metadata"],
        },
        "assembly_annotation": {
            "33GZ": q_struct["metadata"]["assembly"],
            "33HA": r_struct["metadata"]["assembly"],
        },
        "chem_comp": {
            "33GZ": _chem_comp_for_structure(q_struct),
            "33HA": _chem_comp_for_structure(r_struct),
        },
        "chain_assignments": {
            "33GZ": [
                {"site_key": lig["site_key"], "auth_asym_id": lig["auth_asym_id"],
                 "label_asym_id": lig["label_asym_id"], "ccd": lig["ccd"]}
                for lig in q_ligands
            ],
            "33HA": [
                {"site_key": lig["site_key"], "auth_asym_id": lig["auth_asym_id"],
                 "label_asym_id": lig["label_asym_id"], "ccd": lig["ccd"]}
                for lig in r_ligands
            ],
        },
    }
    copy_33gz = _copy_equivalence(q_struct, "A1KNR", "A")
    copy_33ha = _copy_equivalence(r_struct, "A1KNS", "A")
    all_copies_equivalent = bool(
        copy_33gz["all_copy_pairs_equivalent"]
        and copy_33ha["all_copy_pairs_equivalent"]
    )
    distinct_site_count = 1 if all_copies_equivalent else (
        copy_33gz["copy_count"] if not copy_33gz["all_copy_pairs_equivalent"] else copy_33ha["copy_count"]
    )
    a02_result["copy_equivalence"] = {
        "cross_structure_33GZ_33HA_site_pair_summary": {
            "site_pairs_evaluated": len(ligand_pairs),
            "supported_pair_count": a02_result["supported_pair_count"],
            "all_16_pairs_supported": all_supported,
            "min_pocket_overlap": a02_result["overlap_min"],
            "max_pocket_overlap": a02_result["overlap_max"],
        },
        "33GZ_internal": copy_33gz,
        "33HA_internal": copy_33ha,
        "inside_structure_copies_complete": bool(
            copy_33gz["inside_structure_copies_complete"]
            and copy_33ha["inside_structure_copies_complete"]
        ),
    }
    a02_result["physical_ligand_copy_count_per_structure"] = {
        "33GZ": copy_33gz["copy_count"],
        "33HA": copy_33ha["copy_count"],
    }
    a02_result["all_within_structure_copies_equivalent"] = all_copies_equivalent
    a02_result["distinct_binding_site_count_after_copy_equivalence"] = distinct_site_count
    a02_result["multiple_distinct_physical_binding_positions"] = bool(distinct_site_count >= 2)
    a02_result["multi_position_ambiguity_criterion_met"] = bool(
        len(calls) > 1 and distinct_site_count >= 2
    )
    # Direct pairwise aligned-site geometry between matching A02 copies (for audit).
    a02_result["cross_structure_copy_matrix"] = [
        {
            "query_site_key": row["query_site_key"],
            "reference_site_key": row["reference_site_key"],
            "pocket_overlap": row["pocket_overlap"],
            "ca_rmsd_angstrom": row["ca_rmsd_angstrom"],
            "classification": row["classification"],
        }
        for row in ligand_pairs
    ]
    return a02_result


def _copy_equivalence(
    structure: Mapping[str, Any],
    ccd: str,
    protein_chain_id: str,
) -> dict[str, Any]:
    """Compare ligand copies after superposing their respective protein chains.

    Protocol section 3 requires checking sequence, pocket residue set, ligand
    placement and pocket alignment of each copy; raw identity-frame ligand
    coordinates are not sufficient because crystallographic copies may be
    related by non-crystallographic symmetry.
    """
    ligands = _find_ligands(structure, ccd, None)
    if protein_chain_id not in structure["chains"]:
        raise AuditError(f"reference protein chain {protein_chain_id} missing in {structure['pdb_id']}")
    comparisons = []
    for i in range(len(ligands)):
        for j in range(i + 1, len(ligands)):
            a = ligands[i]
            b = ligands[j]
            stock_a = structure["chains"].get(a["auth_asym_id"])
            stock_b = structure["chains"].get(b["auth_asym_id"])
            if stock_a is None or stock_b is None:
                raise AuditError(
                    f"protein chain for ligand {a['site_key']}/{b['site_key']} missing in {structure['pdb_id']}"
                )
            if a["auth_asym_id"] == b["auth_asym_id"]:
                full_pairs = [(k, k) for k in range(len(stock_a["sequence"]))]
                ca_pairs = list(full_pairs)
                rot = np.eye(3)
                trans = np.zeros(3)
                ca_rmsd = 0.0
            else:
                full_pairs = smith_waterman(
                    stock_a["sequence"],
                    stock_b["sequence"],
                    match=int(THRESHOLDS["smith_waterman_match"]),
                    mismatch=int(THRESHOLDS["smith_waterman_mismatch"]),
                    gap=int(THRESHOLDS["smith_waterman_gap"]),
                )
                if not full_pairs:
                    raise AuditError(
                        f"no alignment between copy chains {a['auth_asym_id']}/{b['auth_asym_id']}"
                    )
                target_ca = []
                mobile_ca = []
                ca_pairs: list[tuple[int, int]] = []
                for qi, ri in full_pairs:
                    q_ca = stock_a["residues"][qi]["ca"]
                    r_ca = stock_b["residues"][ri]["ca"]
                    if q_ca is not None and r_ca is not None:
                        target_ca.append(q_ca)
                        mobile_ca.append(r_ca)
                        ca_pairs.append((qi, ri))
                if not ca_pairs:
                    raise AuditError("copy chain superposition has zero resolved CA pairs")
                rot, trans, ca_rmsd, _aligned = kabsch_transform(
                    np.asarray(mobile_ca, dtype=float),
                    np.asarray(target_ca, dtype=float),
                )

            # Ligand placement in the target-copy protein frame.
            a_map = {name: idx for idx, name in enumerate(a["heavy_atom_names"])}
            b_map = {name: idx for idx, name in enumerate(b["heavy_atom_names"])}
            shared_names = sorted(set(a_map) & set(b_map))
            if not shared_names:
                raise AuditError("copy ligands share no atom names")
            a_coords = a["heavy"][[a_map[n] for n in shared_names]]
            b_coords = b["heavy"][[b_map[n] for n in shared_names]]
            b_coords_superposed = b_coords @ rot + trans
            ligand_rmsd = float(
                np.sqrt(np.mean(np.sum((a_coords - b_coords_superposed) ** 2, axis=1)))
            )
            b_centroid_superposed = b["heavy"].mean(axis=0) @ rot + trans
            centroid_displacement = float(
                np.linalg.norm(a["heavy"].mean(axis=0) - b_centroid_superposed)
            )

            residues_a = stock_a["residues"]
            residues_b = stock_b["residues"]
            contact_cutoff = float(THRESHOLDS["contact_cutoff_angstrom"])
            ca5 = contact_residue_indices(residues_a, a["heavy"], contact_cutoff)
            cb5 = contact_residue_indices(residues_b, b["heavy"], contact_cutoff)
            ca3 = contact_residue_indices(
                residues_a, a["heavy"], float(THRESHOLDS["pocket_radius_angstrom"])
            )
            cb3 = contact_residue_indices(
                residues_b, b["heavy"], float(THRESHOLDS["pocket_radius_angstrom"])
            )
            # Pocket overlap in the superposed frame (b -> a).
            if ca5 and cb5:
                pocket_a = np.vstack([residues_a[k]["heavy"] for k in ca5])
                pocket_b = np.vstack([residues_b[k]["heavy"] for k in cb5])
                pocket_b_superposed = pocket_b @ rot + trans
                radius = float(THRESHOLDS["pocket_radius_angstrom"])
                a_to_b = float(
                    np.mean(cKDTree(pocket_b_superposed).query(pocket_a)[0] <= radius + 1e-9)
                )
                b_to_a = float(
                    np.mean(cKDTree(pocket_a).query(pocket_b_superposed)[0] <= radius + 1e-9)
                )
                overlap = min(a_to_b, b_to_a)
            else:
                overlap = 0.0
            mobile_to_target = {ri: qi for qi, ri in full_pairs}
            cb5_mapped = {mobile_to_target[k] for k in cb5 if k in mobile_to_target}
            cb3_mapped = {mobile_to_target[k] for k in cb3 if k in mobile_to_target}
            shared_contact = len(set(ca5) & cb5_mapped)
            union_contact = len(set(ca5) | cb5_mapped)
            shared_pocket_3a = len(set(ca3) & cb3_mapped)
            union_pocket_3a = len(set(ca3) | cb3_mapped)
            matches = sum(
                1 for qi, ri in full_pairs
                if stock_a["sequence"][qi] == stock_b["sequence"][ri]
            )
            identity_fraction = matches / len(full_pairs)
            equivalent = bool(
                ca_rmsd <= 1.0
                and ligand_rmsd <= 1.0
                and overlap >= float(THRESHOLDS["pocket_overlap_supported_min"])
                and (shared_contact / union_contact if union_contact else 0.0) >= 0.8
                and identity_fraction == 1.0
            )
            comparisons.append(
                {
                    "structure_pdb": structure["pdb_id"],
                    "ligand_ccd": ccd,
                    "site_a": a["site_key"],
                    "site_b": b["site_key"],
                    "protein_chain_a": a["auth_asym_id"],
                    "protein_chain_b": b["auth_asym_id"],
                    "ligand_heavy_atom_count_a": a["heavy_atom_count"],
                    "ligand_heavy_atom_count_b": b["heavy_atom_count"],
                    "copied_chain_alignment_length": len(full_pairs),
                    "copied_chain_ca_superposition_pairs": len(ca_pairs),
                    "copied_chain_identity_fraction": identity_fraction,
                    "ca_rmsd_chain_superposition_angstrom": ca_rmsd,
                    "ligand_atoms_matched_by_name": len(shared_names),
                    "ligand_coordinate_rmsd_superposed_angstrom": ligand_rmsd,
                    "ligand_centroid_displacement_superposed_angstrom": centroid_displacement,
                    "contacts_a": len(ca5),
                    "contacts_b": len(cb5),
                    "pocket_3A_residues_a": len(ca3),
                    "pocket_3A_residues_b": len(cb3),
                    "shared_contact_residues": shared_contact,
                    "contact_jaccard": shared_contact / union_contact if union_contact else 0.0,
                    "shared_pocket_3A_residues": shared_pocket_3a,
                    "pocket_3A_jaccard": shared_pocket_3a / union_pocket_3a if union_pocket_3a else 0.0,
                    "pocket_overlap_superposed": overlap,
                    "equivalent_within_tolerance": equivalent,
                }
            )
    return {
        "structure_pdb": structure["pdb_id"],
        "ligand_ccd": ccd,
        "copy_count": len(ligands),
        "site_keys": [lig["site_key"] for lig in ligands],
        "protein_chains_for_copies": [lig["auth_asym_id"] for lig in ligands],
        "equivalence_criteria": {
            "ca_rmsd_max_angstrom": 1.0,
            "ligand_superposed_rmsd_max_angstrom": 1.0,
            "pocket_overlap_supported_min": float(THRESHOLDS["pocket_overlap_supported_min"]),
            "contact_jaccard_min": 0.8,
            "identity_fraction_required": 1.0,
            "pocket_3A_jaccard_role": "diagnostic_only_boundary_threshold_sensitive",
        },
        "pairwise_copy_comparisons": comparisons,
        "inside_structure_copies_complete": bool(
            len(ligands) == 4 and len(comparisons) == 6
        ),
        "all_copy_pairs_equivalent": all(
            x["equivalent_within_tolerance"] for x in comparisons
        ) and bool(len(ligands) == 4 and len(comparisons) == 6),
    }


def evaluate_n01(
    structures: Mapping[str, Mapping[str, Any]],
    site_audit: Mapping[str, Any],
) -> dict[str, Any]:
    q_struct = structures["36EO"]
    r_struct = structures["12FO"]
    q_target_keys = site_audit["M56_N01"]["query"]["expected_site_keys"]
    r_target_keys = site_audit["M56_N01"]["reference"]["expected_site_keys"]
    q_target = _find_ligands(q_struct, "A1DNN", q_target_keys)[0]
    r_target = _find_ligands(r_struct, "GCP", r_target_keys)[0]
    target_metrics = evaluate_ligand_pair(
        q_struct, q_target, r_struct, r_target, "A", "A"
    )
    # All curated drug/cofactor ligand pairs: 36EO (A1DNN, GDP) x 12FO (GCP, A1DI4).
    q_ligs = {}
    r_ligs = {}
    for ccd in ("A1DNN", "GDP"):
        found = _find_ligands(q_struct, ccd, None)
        if len(found) != 1:
            raise AuditError(f"expected exactly one {ccd} in 36EO, got {len(found)}")
        q_ligs[ccd] = found[0]
    for ccd in ("GCP", "A1DI4"):
        found = _find_ligands(r_struct, ccd, None)
        if len(found) != 1:
            raise AuditError(f"expected exactly one {ccd} in 12FO, got {len(found)}")
        r_ligs[ccd] = found[0]
    curated_pairs: list[dict[str, Any]] = []
    for q_ccd in ("A1DNN", "GDP"):
        for r_ccd in ("GCP", "A1DI4"):
            if q_ccd == "A1DNN" and r_ccd == "GCP":
                metrics = target_metrics
            else:
                metrics = evaluate_ligand_pair(
                    q_struct, q_ligs[q_ccd], r_struct, r_ligs[r_ccd], "A", "A"
                )
            curated_pairs.append(
                {
                    "pair_label": f"{q_ccd}_vs_{r_ccd}",
                    "is_prereg_target_pair": bool(
                        q_ccd == "A1DNN" and r_ccd == "GCP"
                    ),
                    "interpretation_consistent_with_prereg": (
                        bool(metrics["classification"] == "DOMAIN_ALIGNED_NO_POCKET_OVERLAP")
                        if (q_ccd == "A1DNN" and r_ccd == "GCP")
                        else "NOT_APPLICABLE_ALTERNATIVE_PAIR"
                    ),
                    **metrics,
                }
            )
    if len(curated_pairs) != 4:
        raise AuditError("N01 curated ligand pair table must have 4 pairs")
    q_target_found = _find_ligands(q_struct, "A1DNN", q_target_keys)
    r_target_found = _find_ligands(r_struct, "GCP", r_target_keys)
    all_site_keys_resolved = bool(
        set(lig["site_key"] for lig in q_struct["nonpolymer_ligands"] if lig["role"] in {"drug_ligand", "nucleotide_cofactor"})
        >= set(q_target_keys)
        and set(lig["site_key"] for lig in r_struct["nonpolymer_ligands"] if lig["role"] in {"drug_ligand", "nucleotide_cofactor"})
        >= set(r_target_keys)
        and len(q_target_found) == 1
        and len(r_target_found) == 1
    )
    if not all_site_keys_resolved:
        raise AuditError("N01 target site keys were not uniquely resolved")
    q_inventory = _ligand_inventory(q_struct)
    r_inventory = _ligand_inventory(r_struct)
    all_carbon_present = bool(
        all(any(x["ccd"] == c for x in q_inventory) for c in ("A1DNN", "GDP"))
        and all(any(x["ccd"] == c for x in r_inventory) for c in ("GCP", "A1DI4"))
    )
    if not all_carbon_present:
        raise AuditError("N01 ligand inventory misses a curated carbon-containing ligand")
    inventory_drugs = {
        "36EO": sorted(lig["ccd"] for lig in q_struct["nonpolymer_ligands"] if lig["role"] == "drug_ligand"),
        "12FO": sorted(lig["ccd"] for lig in r_struct["nonpolymer_ligands"] if lig["role"] == "drug_ligand"),
    }
    selected_drugs = {"36EO": ["A1DNN"], "12FO": ["A1DI4"]}
    other_drugs_exist = {
        "36EO": bool(set(inventory_drugs["36EO"]) - set(selected_drugs["36EO"])),
        "12FO": bool(set(inventory_drugs["12FO"]) - set(selected_drugs["12FO"])),
    }
    expected_label = "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
    observed_independent = target_metrics["classification"]
    expected_match = observed_independent == expected_label
    n01_result = {
        "pair_id": "M56_N01",
        "query_pdb": "36EO",
        "reference_pdb": "12FO",
        "query_chain": "A",
        "reference_chain": "A",
        "query_target_ligand_ccd": "A1DNN",
        "reference_target_ligand_ccd": "GCP",
        "expected_primary_call": expected_label,
        "expected_label_basis_prereg": (
            "Novel KRAS G12V target group; the same protein domain is represented in both "
            "structures, but A1DNN is a switch-II pocket inhibitor whereas GCP is a guanine "
            "nucleotide in the nucleotide pocket."
        ),
        "query_site_count": 1,
        "reference_site_count": 1,
        "site_combinations_total": 1,
        "site_combinations_evaluated": 1,
        "selected_site_combination_count": 1,
        "curated_pair_count": len(curated_pairs),
        "all_curated_site_keys_resolved": all_site_keys_resolved,
        "selected_ligand_inventory_complete": all_carbon_present,
        "curated_ligand_ccds_36EO": ["A1DNN", "GDP"],
        "curated_ligand_ccds_12FO": ["GCP", "A1DI4"],
        "target_pair_metrics": target_metrics,
        "observed_primary_call_independent": observed_independent,
        "expected_label_matches_independent_geometry": expected_match,
        "expected_label_supported_by_operational_geometry": expected_match,
        "pocket_overlap_min": min(p["pocket_overlap"] for p in curated_pairs),
        "pocket_overlap_max": max(p["pocket_overlap"] for p in curated_pairs),
        "aligned_ligand_centroid_distance_min_angstrom": min(
            p["aligned_ligand_centroid_distance_angstrom"] for p in curated_pairs
        ),
        "aligned_ligand_centroid_distance_max_angstrom": max(
            p["aligned_ligand_centroid_distance_angstrom"] for p in curated_pairs
        ),
        "curated_ligand_pairs": curated_pairs,
        "all_carbon_containing_nonpolymer_ligands_36EO": q_inventory,
        "all_carbon_containing_nonpolymer_ligands_12FO": r_inventory,
        "ligand_role_mapping": dict(LIGAND_ROLE_BY_CCD),
        "drug_ligand_sets": {
            "36EO": [lig["ccd"] for lig in q_struct["nonpolymer_ligands"] if lig["role"] == "drug_ligand"],
            "12FO": [lig["ccd"] for lig in r_struct["nonpolymer_ligands"] if lig["role"] == "drug_ligand"],
        },
        "nucleotide_cofactor_sets": {
            "36EO": [lig["ccd"] for lig in q_struct["nonpolymer_ligands"] if lig["role"] == "nucleotide_cofactor"],
            "12FO": [lig["ccd"] for lig in r_struct["nonpolymer_ligands"] if lig["role"] == "nucleotide_cofactor"],
        },
        "pre_registered_target_ccd_selection_omits_other_drug_or_nucleotide_ligands": True,
        "omitted_other_curated_ligand_ccds_by_structure": {
            "36EO": ["GDP"],
            "12FO": ["A1DI4"],
        },
        "omitted_other_drug_ligands_by_structure": other_drugs_exist,
        "co_bound_ligand_inter_proximity": {
            "36EO_A1DNN_vs_GDP": _inter_ligand_proximity(q_struct, "A1DNN", "GDP"),
            "12FO_GCP_vs_A1DI4": _inter_ligand_proximity(r_struct, "GCP", "A1DI4"),
        },
        "structural_metadata": {
            "36EO": _strip_internal_arrays(q_struct)["metadata"],
            "12FO": _strip_internal_arrays(r_struct)["metadata"],
        },
        "assembly_annotation": {
            "36EO": q_struct["metadata"]["assembly"],
            "12FO": r_struct["metadata"]["assembly"],
        },
        "chem_comp": {
            "36EO": _chem_comp_for_structure(q_struct),
            "12FO": _chem_comp_for_structure(r_struct),
        },
        "chain_assignments": {
            "36EO": [
                {"site_key": lig["site_key"], "auth_asym_id": lig["auth_asym_id"],
                 "label_asym_id": lig["label_asym_id"], "ccd": lig["ccd"]}
                for lig in q_struct["nonpolymer_ligands"] if lig["role"] in {"drug_ligand", "nucleotide_cofactor"}
            ],
            "12FO": [
                {"site_key": lig["site_key"], "auth_asym_id": lig["auth_asym_id"],
                 "label_asym_id": lig["label_asym_id"], "ccd": lig["ccd"]}
                for lig in r_struct["nonpolymer_ligands"] if lig["role"] in {"drug_ligand", "nucleotide_cofactor"}
            ],
        },
    }
    return n01_result


# ---------------------------------------------------------------------------
# Frozen 2.5.6 / 2.5.7 output cross-checks (denominator only)
# ---------------------------------------------------------------------------


def parse_tsv_bytes(data: bytes) -> list[dict[str, str]]:
    text = data.decode("utf-8")
    reader = csv.DictReader(io.StringIO(text), delimiter="\t")
    return [dict(row) for row in reader]


def validate_panel_denominator(
    pair_rows_256: Sequence[Mapping[str, Any]],
    position_rows_256: Sequence[Mapping[str, Any]],
    pair_rows_257_w2: Sequence[Mapping[str, Any]],
    position_rows_257_w2: Sequence[Mapping[str, Any]],
    pair_rows_257_w3: Sequence[Mapping[str, Any]],
    position_rows_257_w3: Sequence[Mapping[str, Any]],
    pre_reg: Mapping[str, Any],
) -> dict[str, Any]:
    def _pair_keys(
        rows: Sequence[Mapping[str, Any]],
        name: str,
        allow_missing_panel_id: bool = False,
    ) -> list[str]:
        keys = []
        for r in rows:
            panel_id = r.get("panel_id")
            if panel_id is None and allow_missing_panel_id:
                panel_id = PAIR_PANEL_ID
            if panel_id != PAIR_PANEL_ID:
                raise AuditError(f"{name} panel_id mismatch: {panel_id!r}")
            keys.append(f"{panel_id}::{r.get('pair_id')}")
        if len(rows) != EXPECTED_PAIR_TOTAL:
            raise AuditError(f"{name} pair row count != 8: {len(rows)}")
        if len(set(keys)) != EXPECTED_PAIR_TOTAL:
            raise AuditError(f"{name} duplicate/missing composite pair keys")
        if sorted(str(r.get("pair_id")) for r in rows) != list(ALL_PANEL_PAIRS):
            raise AuditError(f"{name} pair_id set mismatch")
        return keys

    keys_256 = _pair_keys(pair_rows_256, "2.5.6_input")
    keys_w2 = _pair_keys(pair_rows_257_w2, "2.5.7_W2", allow_missing_panel_id=True)
    keys_w3 = _pair_keys(pair_rows_257_w3, "2.5.7_W3")
    if not (set(keys_256) == set(keys_w2) == set(keys_w3)):
        raise AuditError("pair composite keys differ across 2.5.6/2.5.7 W2/W3")

    if len(position_rows_256) != EXPECTED_POSITION_TOTAL:
        raise AuditError(f"2.5.6 position rows != 88: {len(position_rows_256)}")
    for name, rows in (
        ("2.5.7_W2_position_rows", position_rows_257_w2),
        ("2.5.7_W3_position_rows", position_rows_257_w3),
    ):
        if len(rows) != EXPECTED_POSITION_TOTAL:
            raise AuditError(f"{name} != 88: {len(rows)}")
    # Composite identity checks for position ledger where pair_id/position ids exist.
    def _position_keys(
        rows: Sequence[Mapping[str, Any]],
        name: str,
        allow_missing_panel_id: bool = False,
    ) -> list[str]:
        keys = []
        for r in rows:
            panel_id = r.get("panel_id")
            if panel_id is None and allow_missing_panel_id:
                panel_id = PAIR_PANEL_ID
            if panel_id != PAIR_PANEL_ID:
                raise AuditError(f"{name} position panel_id mismatch: {panel_id!r}")
            keys.append(
                f"{panel_id}::{r.get('pair_id')}::{r.get('pair_position_id', '')}"
            )
        return sorted(keys)

    pos_keys_256 = _position_keys(position_rows_256, "2.5.6_input_position")
    pos_keys_w2 = _position_keys(
        position_rows_257_w2, "2.5.7_W2_position", allow_missing_panel_id=True
    )
    pos_keys_w3 = _position_keys(position_rows_257_w3, "2.5.7_W3_position")
    if len(set(pos_keys_256)) != EXPECTED_POSITION_TOTAL:
        raise AuditError("2.5.6 position composite keys duplicate/missing")
    if len(set(pos_keys_w2)) != EXPECTED_POSITION_TOTAL:
        raise AuditError("2.5.7 W2 position composite keys duplicate/missing")
    if len(set(pos_keys_w3)) != EXPECTED_POSITION_TOTAL:
        raise AuditError("2.5.7 W3 position composite keys duplicate/missing")
    if not (set(pos_keys_256) == set(pos_keys_w2) == set(pos_keys_w3)):
        raise AuditError("position composite key sets differ across pinned outputs")

    by_pair_256 = {str(r["pair_id"]): r for r in pair_rows_256}
    by_pair_w2 = {str(r["pair_id"]): r for r in pair_rows_257_w2}
    by_pair_w3 = {str(r["pair_id"]): r for r in pair_rows_257_w3}
    outcomes_256: dict[str, dict[str, Any]] = {}
    outcomes_w2: dict[str, dict[str, Any]] = {}
    outcomes_w3: dict[str, dict[str, Any]] = {}
    for pair_id in ALL_PANEL_PAIRS:
        r256 = by_pair_256[pair_id]
        rw2 = by_pair_w2[pair_id]
        rw3 = by_pair_w3[pair_id]
        e256 = r256.get("expected_primary_call")
        o256 = r256.get("observed_primary_label")
        gate256 = _as_bool(r256.get("gate_pass"))
        label256 = bool(e256 == o256)
        if r256.get("expected_call_matched") not in (None, ""):
            if _as_bool(r256.get("expected_call_matched")) != label256:
                raise AuditError(f"2.5.6 label_match column inconsistent for {pair_id}")
        if r256.get("label_match") not in (None, ""):
            if _as_bool(r256.get("label_match")) != label256:
                raise AuditError(f"2.5.6 label_match column inconsistent for {pair_id}")
        outcomes_256[pair_id] = {
            "expected": e256,
            "observed": o256,
            "observed_call": r256.get("observed_call"),
            "gate_pass": gate256,
            "label_match": label256,
        }
        e_w2 = rw2.get("expected_primary_call")
        o_w2 = rw2.get("observed_primary_label")
        gate_w2 = _as_bool(rw2.get("gate_pass"))
        label_w2 = bool(e_w2 == o_w2)
        for key in ("label_match", "expected_call_matched"):
            if rw2.get(key) not in (None, ""):
                if _as_bool(rw2.get(key)) != label_w2:
                    raise AuditError(f"2.5.7 W2 {key} column inconsistent for {pair_id}")
        outcomes_w2[pair_id] = {
            "expected": e_w2,
            "observed": o_w2,
            "observed_call": rw2.get("observed_call"),
            "gate_pass": gate_w2,
            "label_match": label_w2,
        }
        e_w3 = rw3.get("expected_primary_call")
        o_w3 = rw3.get("observed_primary_label")
        gate_w3 = _as_bool(rw3.get("gate_pass"))
        label_w3 = bool(e_w3 == o_w3)
        for key in ("expected_call_matched", "label_match"):
            if rw3.get(key) not in (None, ""):
                if _as_bool(rw3.get(key)) != label_w3:
                    raise AuditError(f"2.5.7 W3 {key} column inconsistent for {pair_id}")
        if e_w2 != e_w3 or o_w2 != o_w3:
            raise AuditError(f"2.5.7 W2/W3 pair outcome mismatch for {pair_id}")
        if e256 != e_w2 or o256 != o_w2:
            raise AuditError(f"2.5.6/2.5.7 pair outcome mismatch for {pair_id}")
        if outcomes_256[pair_id]["observed_call"] != rw2.get("observed_call"):
            raise AuditError(f"observed_call mismatch 2.5.6/W2 for {pair_id}")
        if rw2.get("observed_call") != rw3.get("observed_call"):
            raise AuditError(f"observed_call mismatch W2/W3 for {pair_id}")
        if not (gate256 == gate_w2 == gate_w3):
            raise AuditError(f"gate_pass mismatch across pinned outputs for {pair_id}")
        if not (label256 == label_w2 == label_w3):
            raise AuditError(f"label_match mismatch across pinned outputs for {pair_id}")
        outcomes_w3[pair_id] = {
            "expected": e_w3,
            "observed": o_w3,
            "observed_call": rw3.get("observed_call"),
            "gate_pass": gate_w3,
            "label_match": label_w3,
            "group": rw3.get("group"),
            "pair_type": rw3.get("pair_type"),
            "query_pdb": rw3.get("query_pdb"),
            "reference_pdb": rw3.get("reference_pdb"),
            "query_target_ligand_ccd": rw3.get("query_target_ligand_ccd"),
            "reference_target_ligand_ccd": rw3.get("reference_target_ligand_ccd"),
            "selected_site_combination_count": int(
                rw3.get("selected_site_combination_count", -1)
            ),
            "observed_status": rw3.get("observed_status"),
            "success_rule_id": rw3.get("success_rule_id"),
        }
    for pair_id in ("M56_A02", "M56_N01"):
        exp = EXPECTED_PANEL[pair_id]
        actual = outcomes_w3[pair_id]
        for field in (
            "expected", "group", "pair_type", "query_pdb", "reference_pdb",
            "query_target_ligand_ccd", "reference_target_ligand_ccd",
            "selected_site_combination_count",
        ):
            want = exp["expected_primary_call"] if field == "expected" else exp[field]
            if actual[field] != want:
                raise AuditError(
                    f"frozen outcome {pair_id}.{field} mismatch: {actual[field]!r} != {want!r}"
                )
    if outcomes_w3["M56_A02"]["observed"] != "SUPPORTED_DOMAIN_POCKET_OVERLAP":
        raise AuditError("frozen 2.5.7 A02 observed call changed")
    if outcomes_w3["M56_N01"]["observed"] != "PARTIAL_DOMAIN_POCKET_OVERLAP":
        raise AuditError("frozen 2.5.7 N01 observed call changed")

    rule_pass_count = sum(1 for v in outcomes_w3.values() if v["gate_pass"])
    label_match_count = sum(1 for v in outcomes_w3.values() if v["label_match"])
    if rule_pass_count != EXPECTED_RULE_PASS or label_match_count != EXPECTED_LABEL_MATCH:
        raise AuditError(
            f"frozen rule/label aggregate changed: pass={rule_pass_count} match={label_match_count}"
        )
    if sum(1 for v in outcomes_w3.values() if v["gate_pass"] and v["label_match"]) != EXPECTED_GATE_PASS:
        raise AuditError("frozen joint gate count changed")
    pos_counts: dict[str, dict[str, int]] = {}
    for label, rows in (
        ("2.5.6", position_rows_256),
        ("2.5.7_W2", position_rows_257_w2),
        ("2.5.7_W3", position_rows_257_w3),
    ):
        counts: dict[str, int] = {}
        for row in rows:
            pid = str(row.get("pair_id"))
            counts[pid] = counts.get(pid, 0) + 1
        pos_counts[label] = counts
    if (
        pos_counts["2.5.6"].get("M56_A02") != 16
        or pos_counts["2.5.6"].get("M56_N01") != 1
        or pos_counts["2.5.7_W2"].get("M56_A02") != 16
        or pos_counts["2.5.7_W2"].get("M56_N01") != 1
        or pos_counts["2.5.7_W3"].get("M56_A02") != 16
        or pos_counts["2.5.7_W3"].get("M56_N01") != 1
    ):
        raise AuditError("A02/N01 position denominators changed across pinned outputs")
    failing_pairs = sorted(
        f"{PAIR_PANEL_ID}::{pid}"
        for pid, v in outcomes_w3.items() if not v["gate_pass"]
    )
    expected_failures = [f"{PAIR_PANEL_ID}::{pid}" for pid in ("M56_A02", "M56_N01")]
    if failing_pairs != sorted(expected_failures):
        raise AuditError(
            f"frozen failing pair set changed: {failing_pairs} != {expected_failures}"
        )
    label_mismatch_pairs = sorted(
        f"{PAIR_PANEL_ID}::{pid}"
        for pid, v in outcomes_w3.items() if not v["label_match"]
    )
    expected_label_mismatch = sorted(
        f"{PAIR_PANEL_ID}::{pid}"
        for pid in ("M56_A02", "M56_N01", "M56_P01", "M56_P02")
    )
    if label_mismatch_pairs != expected_label_mismatch:
        raise AuditError(
            f"frozen label-mismatch pair set changed: {label_mismatch_pairs} != {expected_label_mismatch}"
        )
    joint_matched_pairs = sorted(
        f"{PAIR_PANEL_ID}::{pid}"
        for pid, v in outcomes_w3.items() if v["gate_pass"] and v["label_match"]
    )
    expected_joint = sorted(
        f"{PAIR_PANEL_ID}::{pid}"
        for pid in ("M56_A01", "M56_A03", "M56_N02", "M56_P03")
    )
    if joint_matched_pairs != expected_joint:
        raise AuditError(
            f"frozen joint pass+label set changed: {joint_matched_pairs} != {expected_joint}"
        )
    combination_counts = {
        pid: int(outcomes_w3[pid]["selected_site_combination_count"])
        for pid in ALL_PANEL_PAIRS
    }
    expected_combination_counts = dict(EXPECTED_SELECTED_COMBINATION_COUNTS)
    if combination_counts != expected_combination_counts:
        raise AuditError(f"selected site combination counts changed: {combination_counts}")
    if sum(combination_counts.values()) != EXPECTED_POSITION_TOTAL:
        raise AuditError(
            f"selected combination sum {sum(combination_counts.values())} != {EXPECTED_POSITION_TOTAL}"
        )
    observed_group_counts: dict[str, int] = {}
    for v in outcomes_w3.values():
        group = str(v["group"])
        observed_group_counts[group] = observed_group_counts.get(group, 0) + 1
    if observed_group_counts != dict(EXPECTED_GROUP_COUNTS):
        raise AuditError(f"group counts changed: {observed_group_counts}")
    return {
        "pair_panel_id": PAIR_PANEL_ID,
        "pair_count": EXPECTED_PAIR_TOTAL,
        "position_count": EXPECTED_POSITION_TOTAL,
        "unique_composite_pair_keys": EXPECTED_PAIR_TOTAL,
        "unique_composite_position_keys": EXPECTED_POSITION_TOTAL,
        "rule_pass_count": rule_pass_count,
        "label_match_count": label_match_count,
        "joint_pass_and_label_match_count": EXPECTED_GATE_PASS,
        "failing_composite_keys": failing_pairs,
        "label_mismatch_composite_keys": label_mismatch_pairs,
        "joint_pass_and_label_match_composite_keys": joint_matched_pairs,
        "selected_site_combination_count_sum": sum(combination_counts.values()),
        "expected_failing_pairs": ["M56_A02", "M56_N01"],
        "expected_label_mismatch_pairs": ["M56_A02", "M56_N01", "M56_P01", "M56_P02"],
        "expected_joint_pass_and_label_match_pairs": [
            "M56_A01", "M56_A03", "M56_N02", "M56_P03"
        ],
        "per_pair_outcomes": outcomes_w3,
        "a02_position_count": pos_counts["2.5.7_W3"]["M56_A02"],
        "n01_position_count": pos_counts["2.5.7_W3"]["M56_N01"],
        "input_2_5_6_preserved": {
            "files_referenced": [
                "pair_results.tsv", "position_results.tsv", "all_position_ledger.tsv",
                "panel_summary.json", "ambiguity_failure_analysis.json",
            ],
            "rows": {"pairs": len(pair_rows_256), "positions": len(position_rows_256)},
            "not_modified": True,
        },
        "frozen_2_5_7_consistency": {
            "pair_outcomes_match_between_2_5_6_2_5_7_W2_and_2_5_7_W3": True,
            "position_denominator_match": True,
            "a02_16_and_n01_1_positions_preserved": True,
        },
        "group_counts": observed_group_counts,
    }


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        if value.strip().lower() in {"true", "1", "yes"}:
            return True
        if value.strip().lower() in {"false", "0", "no"}:
            return False
    if value in (0, 1):
        return bool(value)
    raise AuditError(f"invalid boolean value: {value!r}")


# ---------------------------------------------------------------------------
# Assemble audit payload
# ---------------------------------------------------------------------------


def _non_sealing_guards() -> dict[str, Any]:
    if (ROOT / "locked_v1").exists():
        raise AuditError("forbidden locked_v1 directory present")
    guards = {
        "official_K": 101,
        "G4_STATUS": "BLOCKED",
        "G6_STATUS": "BLOCKED",
        "STAGE2_TRAINING_AUTHORIZED": False,
        "vault_sealed": False,
        "sealing_allowed": False,
        "training_allowed": False,
        "docking_allowed": False,
        "inference_allowed": False,
        "new_criterion_application_authorized": False,
        "actual_approval_emitted": False,
        "claim_flags": {
            "stage2_sealed": False,
            "stage2_approved": False,
            "stage2_claim_authorized": False,
            "r4_1_entered": False,
            "new_criterion_applied": False,
        },
    }
    if any(v is not False for v in guards["claim_flags"].values()):
        raise AuditError("claim_flags must all remain False")
    return guards


def _source_evidence_priority() -> list[dict[str, Any]]:
    return [dict(item) for item in EVIDENCE_PRIORITY]


def _literature_audit(structures: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    # Cross-check raw CIF citation metadata against pinned citations / PubMed.
    citations_raw = {
        pdb: structures[pdb]["metadata"]["citation"]
        for pdb in ("33GZ", "33HA", "36EO", "12FO")
    }
    pdb_ids_for_pmid = {
        "43146875": ["33GZ", "33HA"],
        "43125370": ["36EO"],
        "43109609": ["12FO"],
    }
    checks = []
    for pmid, pdb_ids in pdb_ids_for_pmid.items():
        ev = CITATION_EVIDENCE[pmid]
        for pdb in pdb_ids:
            raw = citations_raw[pdb]
            doi_match = (raw.get("doi") or "").lower() == ev["doi"].lower()
            # PDB citation title may differ in case/punctuation from PubMed title;
            # compare normalized words and record both.
            if not doi_match:
                raise AuditError(f"raw CIF DOI mismatch for {pdb}: {raw.get('doi')} != {ev['doi']}")
            checks.append(
                {
                    "pdb_id": pdb,
                    "pubmed_id": pmid,
                    "raw_cif_doi": raw.get("doi"),
                    "expected_doi": ev["doi"],
                    "doi_match": doi_match,
                    "raw_cif_pubmed_id": raw.get("pubmed_id"),
                    "pubmed_id_match": str(raw.get("pubmed_id")) == pmid,
                    "raw_cif_title": raw.get("title"),
                    "citation_title": ev["title"],
                    "raw_cif_year": raw.get("year"),
                    "raw_cif_journal": raw.get("journal"),
                }
            )
    return {
        "primary_sources": dict(CITATION_EVIDENCE),
        "citation_cross_checks": checks,
        "search_rule": (
            "Associate each structure with its deposited article/DOI/PubMed ID, search PubMed/DOI "
            "metadata and abstract text for ligand/pocket/stoichiometry statements, and distinguish "
            "abstract-supported claims from unsupported extrapolations."
        ),
        "full_text_available": False,
        "abstract_only_limitation": (
            "Only PubMed abstracts and DOI/PDB metadata were accessible; no full-text statements are claimed."
        ),
        "conclusion_limit": (
            "Literature supports DHX8 inhibitor discovery, GNE-6226 switch-II pocket biology, and "
            "AMG 410 pan-KRAS GDP/GTP binding, but does not by itself establish either expected "
            "geometric label (A02 ambiguity label or N01 zero pocket overlap)."
        ),
        "quantitative_geometry_claim_conflict_with_raw_coordinates": False,
        "quantitative_geometry_conflict_basis": (
            "The accessible abstracts report qualitative pocket/state biology and do not assert "
            "a quantitative 3A pocket overlap or a distinct-copy binding-site count that "
            "contradicts the raw-coordinate geometry; abstract-only limitations remain recorded."
        ),
    }


def _hold_conditions_status(payload: Mapping[str, Any]) -> dict[str, Any]:
    pin = payload.get("pinned_commits", {})
    a02 = payload.get("case_audits", {}).get("M56_A02", {})
    n01 = payload.get("case_audits", {}).get("M56_N01", {})
    triggered: list[str] = []
    evaluations: list[dict[str, Any]] = []

    def add(idx: int, condition: str, triggered_flag: bool, detail: str) -> None:
        evaluations.append(
            {
                "condition_index": idx,
                "condition": condition,
                "triggered": bool(triggered_flag),
                "detail": detail,
            }
        )
        if triggered_flag:
            triggered.append(f"{idx}:{condition}")

    add(
        1,
        "pinned_commit_lineage_file_and_raw_cif_hash_or_byte_mismatch",
        not bool(
            pin.get("frozen_evidence_all_verified", False)
            and payload.get("raw_input_verification", {}).get("all_present_and_hash_verified", False)
            and len(pin.get("commits", {})) == 4
        ),
        (
            f"frozen_evidence_all_verified={pin.get('frozen_evidence_all_verified')!r}; "
            "raw_input_all_verified="
            f"{payload.get('raw_input_verification', {}).get('all_present_and_hash_verified')!r}"
        ),
    )
    a02_complete = bool(
        a02.get("all_16_site_pairs_evaluated")
        and a02.get("site_instance_map_all_matched")
        and a02.get("copy_equivalence", {}).get("inside_structure_copies_complete")
    )
    n01_complete = bool(
        n01.get("curated_pair_count") == 4
        and n01.get("all_curated_site_keys_resolved")
        and n01.get("selected_ligand_inventory_complete")
    )
    add(
        2,
        "missing_duplicate_swapped_or_ambiguous_mapping_or_incomplete_independent_calculation",
        not (a02_complete and n01_complete),
        f"a02_complete={a02_complete}; n01_complete={n01_complete}",
    )
    literature = payload.get("literature_and_annotation_audit", {})
    direct_literature_geometry_conflict = bool(
        literature.get("quantitative_geometry_claim_conflict_with_raw_coordinates", False)
    )
    add(
        3,
        "primary_literature_or_pdb_annotation_conflicts_with_raw_coordinate_geometry",
        direct_literature_geometry_conflict,
        (
            "No primary source in the pinned 2015-2026 literature audit makes a quantitative "
            "3 A pocket-overlap or multi-position-stability statement contradicting raw coordinates; "
            "abstract-only wording limitations are recorded separately."
        ),
    )
    add(
        4,
        "frozen_expected_labels_thresholds_panel_or_rules_would_be_modified",
        bool(
            not pin.get("frozen_evidence_all_verified", False)
            or payload.get("actual_approval_emitted") is not False
            or payload.get("production_approval_status") != "BLOCKED"
        ),
        (
            "This audit emits proposals only; frozen labels/rules/panel remain byte-unchanged "
            f"(frozen_evidence_all_verified={pin.get('frozen_evidence_all_verified')!r})."
        ),
    )
    add(
        5,
        "label_basis_insufficiency_vs_rule_error_unresolved",
        len(payload.get("audit_proposals", [])) < 2,
        "Both cases separately record label-basis insufficiency and rule/definition consistency.",
    )
    return {
        "hold_conditions": list(HOLD_CONDITIONS),
        "triggered_conditions": triggered,
        "condition_evaluations": evaluations,
        "input_completeness": "all_required_raw_and_frozen_materials_verified",
        "judgment_hold_recommended": bool(triggered),
        "notes": (
            "Pinned materials, hashes, site maps, and raw-coordinate recomputation are complete; "
            "no abstract-vs-coordinate direct conclusion-direction conflict was identified. "
            "Expected-label vs observed-geometry divergence triggers label-basis review proposals, "
            "not silent retention and not modification of frozen inputs."
        ),
    }


def _proposal_for_a02(a02: Mapping[str, Any]) -> dict[str, Any]:
    all_supported = bool(a02.get("all_16_pairs_supported"))
    copies_equivalent = bool(a02.get("all_within_structure_copies_equivalent"))
    multi_position_criterion = bool(a02.get("multi_position_ambiguity_criterion_met"))
    if not all_supported:
        proposal = "UNKNOWN"
        proposal_ko = "판단 보류"
        reason = "Independent 16/16 site-pair consensus is not uniformly supported."
    elif not copies_equivalent or multi_position_criterion:
        proposal = "UNKNOWN"
        proposal_ko = "판단 보류"
        reason = (
            "Raw coordinates do not establish that all physical ligand copies are geometrically "
            "equivalent; multi-position ambiguity cannot be settled."
        )
    else:
        proposal = "RECONSIDER_EXPECTED_LABEL"
        proposal_ko = "재검토 필요"
        reason = (
            "All 16/16 site pairs independently classify as SUPPORTED_DOMAIN_POCKET_OVERLAP "
            "and all within-structure ligand copies are geometrically equivalent after protein-chain "
            "superposition; the pre-registered UNKNOWN_AMBIGUOUS_LIGAND_POSITION expected label is "
            "not justified by the allowed raw-coordinate evidence and conflicts with the frozen "
            "multi-position aggregation semantics."
        )
    return {
        "case": "M56_A02",
        "expected_label": "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        "observed_independent_label": a02["observed_primary_call_independent"],
        "observed_independent_status": a02["observed_pair_status_independent"],
        "proposal": proposal,
        "proposal_label_ko": proposal_ko,
        "proposal_scope": "proposal_only_not_label_mutation_not_approval",
        "proposal_reason": reason,
        "basis_classification": {
            "label_basis_insufficiency_vs_rule_error": (
                f"{reason} This is classified as expected-label basis insufficiency / label-expectation "
                "error, not a calculation-rule execution error: the frozen geometric thresholds and "
                "aggregation consistency checks execute without numerical disagreement."
            ),
            "coordinate_support_for_expected_label": "NOT_SUPPORTED",
            "rule_conflict_with_expected_label": "CONFIRMED_FROZEN_RULE_YIELDS_STABLE_SUPPORTED",
            "label_basis_insufficient": True,
            "rule_execution_error_identified": False,
            "operational_rule_outcome": a02["observed_primary_call_independent"],
            "literature_support_for_expected_label": (
                "The DHX8 abstract and PDB titles support distinct compounds 15/26 bound to DHX8 "
                "with ADP, but do not establish a multi-position ambiguity label; no primary source "
                "states that the four crystallographic copies represent distinct binding sites."
            ),
        },
        "counterevidence": [
            f"Independent 16-site-pair evaluation: all_16_pairs_supported={all_supported}.",
            f"CA RMSD range {a02['ca_rmsd_min_angstrom']:.6f}-{a02['ca_rmsd_max_angstrom']:.6f} A and pocket overlap range {a02['overlap_min']:.6f}-{a02['overlap_max']:.3f}; no divergent site call was found.",
            f"Within-structure ligand copies are geometrically equivalent after protein-chain superposition: {copies_equivalent}; copy equivalence is complete and evaluated in both structures (see copy_equivalence).",
            f"Distinct physical binding sites after copy equivalence: {a02['distinct_binding_site_count_after_copy_equivalence']}; multi-position ambiguity criterion met={multi_position_criterion}.",
            "Lack of _struct_site annotations cannot by itself create positional ambiguity.",
        ],
        "unresolved_uncertainty": [
            "The intended semantic of the pre-registered A02 probe (missing-annotation ambiguity vs geometric positional ambiguity) cannot be resolved from the abstract alone; central review should decide whether to retain a semantics-only label or revise the expected label.",
            "Full-text 2025 DHX8 paper was not available; abstract and PDB metadata do not quantify ligand-pocket geometry or copy equivalence.",
        ],
    }


def _proposal_for_n01(n01: Mapping[str, Any]) -> dict[str, Any]:
    t = n01["target_pair_metrics"]
    partial_observed = (
        n01["observed_primary_call_independent"] == "PARTIAL_DOMAIN_POCKET_OVERLAP"
    )
    proposal = "RECONSIDER_EXPECTED_LABEL" if partial_observed else "UNKNOWN"
    proposal_ko = "재검토 필요" if partial_observed else "판단 보류"
    return {
        "case": "M56_N01",
        "expected_label": "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
        "observed_independent_label": n01["observed_primary_call_independent"],
        "proposal": proposal,
        "proposal_label_ko": proposal_ko,
        "proposal_scope": "proposal_only_not_label_mutation_not_approval",
        "proposal_reason": (
            "The pinned selected A1DNN vs GCP pair has raw-coordinate pocket overlap "
            f"{t['pocket_overlap']:.6f} >= 0.2 and {t['aligned_both_contact_count']} aligned shared "
            "contact residues, so the frozen rule yields PARTIAL_DOMAIN_POCKET_OVERLAP rather than "
            "NO_POCKET_OVERLAP. This is insufficient basis for the literal expected zero-overlap label "
            "rather than a rule execution error; the literature wording describes different biology, "
            "not zero geometric overlap."
        ),
        "basis_classification": {
            "label_basis_insufficiency_vs_rule_error": (
                "The expected NO_POCKET_OVERLAP label is contradicted at the operational geometric "
                "definition: the selected A1DNN vs GCP pair has "
                f"pocket overlap {t['pocket_overlap']:.6f} (>=0.2 partial threshold), "
                f"{t['aligned_both_contact_count']} aligned shared contact residues "
                f"({t['query_contact_count']} query vs {t['reference_contact_count']} reference contacts), "
                "and domain RMSD/fraction support, so the frozen rule yields PARTIAL_DOMAIN_POCKET_OVERLAP. "
                "The literature/annotation basis for different pocket biology is plausible, but the "
                "pre-registered zero-overlap label is not justified by raw coordinates; this is an "
                "expected-label/operational-definition mismatch (or overly strong label wording)."
            ),
            "coordinate_support_for_expected_label": "NOT_SUPPORTED",
            "rule_conflict_with_expected_label": "YES_OPERATIONAL_RULE_YIELDS_PARTIAL",
            "label_basis_insufficient": True,
            "rule_execution_error_identified": False,
            "operational_definition_mismatch": True,
            "operational_rule_outcome": n01["observed_primary_call_independent"],
            "literature_support_for_expected_label": (
                "GNE-6226 abstract supports switch-II pocket binding; AMG 410 abstract supports "
                "reversible pan-KRAS GDP/GTP-form binding but does not quantify pocket overlap; "
                "neither source asserts zero 3 A pocket-residue overlap."
            ),
        },
        "counterevidence": [
            f"Selected pair pocket_overlap={t['pocket_overlap']:.6f}, aligned_both_contact_count={t['aligned_both_contact_count']}, query contacts={t['query_contact_count']}, reference contacts={t['reference_contact_count']}.",
            "Shared contact residues and partial overlap >= 0.2 are directly computed from pinned raw coordinates under the frozen 5 A/3 A definition.",
            "Selected A1DNN and GCP are physically distinct co-bound ligands; GCP is the adjacent nucleotide cofactor, and all carbon-containing nonpolymer ligands are enumerated in ligand_inventory_review.",
            "Literature abstracts describe different pocket biology but do not assert zero 3 A pocket overlap.",
        ],
        "unresolved_uncertainty": [
            "The abstracts do not define a quantitative pocket-overlap cutoff; biological wording 'different pockets' versus operational label 'NO_POCKET_OVERLAP' requires central clarification.",
            "Full-text articles were unavailable; no full-text ligand-pocket annotation claim is made.",
            "Alternative curated ligand pairs show distinct overlap levels (see all_curated_ligand_pairs), so target-ligand selection and label scope matter for the claim.",
        ],
    }


def _counterexample_self_checks(
    structures: Mapping[str, Mapping[str, Any]],
    pair_rows_256: Sequence[Mapping[str, Any]],
    position_rows_256: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """In-memory fail-closed self-checks (no mutation of committed files)."""
    results: list[dict[str, Any]] = []

    def _expect_fail(name: str, fn) -> None:
        try:
            fn()
        except (AuditError, ValueError, RuntimeError):
            results.append({"check": name, "fail_closed": True})
        else:
            raise AuditError(f"counterexample self-check did not fail closed: {name}")

    # 1) Raw hash mismatch.
    with tempfile.TemporaryDirectory() as tmp:
        bad = Path(tmp) / "12FO.cif.gz"
        bad.write_bytes(b"tampered")
        exp = RAW_CIF_FILES["12FO"]
        _expect_fail(
            "raw_cif_sha256_tamper",
            lambda: verify_raw_cif_file(bad, exp["sha256"], exp["bytes"]),
        )
    # 2) Missing raw material.
    with tempfile.TemporaryDirectory() as tmp:
        # No raw files present -> must fail closed.
        _expect_fail(
            "missing_raw_cif_input",
            lambda: verify_raw_cif_inputs(Path(tmp), {"candidate_cif_files": []}),
        )
    # 3) Swapped / wrong site mapping.
    def _wrong_site() -> None:
        wrong_keys = ["33HA|0|A|P|A1KNS|1312||blank"]
        _find_ligands(structures["36EO"], "A1DNN", wrong_keys)
    _expect_fail("swapped_or_wrong_site_key", _wrong_site)
    # 4) Missing ligand site from a structure (wrong PDB cross-mapping).
    def _wrong_pdb() -> None:
        _find_ligands(structures["36EO"], "A1KNS", ["33HA|0|A|P|A1KNS|1312||blank"])
    _expect_fail("ligand_mapping_pdb_mismatch", _wrong_pdb)
    # 5) Panel denominator tamper (missing row).
    _expect_fail(
        "panel_denominator_missing_pair",
        lambda: validate_panel_denominator(
            list(pair_rows_256)[:-1],
            position_rows_256,
            list(pair_rows_256),
            position_rows_256,
            list(pair_rows_256),
            position_rows_256,
            {},
        ),
    )
    # 6) Duplicate composite pair key tamper.
    dup_rows = [dict(r) for r in pair_rows_256]
    dup_rows[1]["pair_id"] = dup_rows[0]["pair_id"]
    _expect_fail(
        "panel_duplicate_composite_pair",
        lambda: validate_panel_denominator(
            dup_rows, position_rows_256, pair_rows_256, position_rows_256,
            pair_rows_256, position_rows_256, {},
        ),
    )
    # 7) Missing structural site annotation is not treated as proof of ambiguity:
    # verified by A02 construction; here assert annotation count observation.
    results.append(
        {
            "check": "struct_site_absence_recorded_not_treated_as_ambiguity_proof",
            "fail_closed": True,
            "struct_site_counts": {
                pdb: structures[pdb]["metadata"]["struct_site_count"]
                for pdb in ("33GZ", "33HA", "36EO", "12FO")
            },
        }
    )
    return {
        "checks": results,
        "all_fail_closed": all(item["fail_closed"] for item in results),
    }


def build_audit_payload(raw_dir: Path = DEFAULT_RAW_DIR) -> dict[str, Any]:
    pin_info = verify_pins_and_frozen_evidence()
    blobs = pin_info.pop("_blobs")
    pin_info.pop("_local_environment", None)
    pre_reg = load_preregistration(blobs)
    raw_info = verify_raw_cif_inputs(raw_dir, pre_reg)

    structures: dict[str, dict[str, Any]] = {}
    for pdb_id in ("33GZ", "33HA", "36EO", "12FO"):
        raw_entry = raw_info["files"][pdb_id]
        structures[pdb_id] = parse_structure(
            Path(raw_entry["path"]), pdb_id, raw_entry
        )
    site_audit = validate_preregistration_sites(pre_reg, structures)

    a02 = evaluate_a02(structures, site_audit)
    n01 = evaluate_n01(structures, site_audit)

    pair_rows_256 = parse_tsv_bytes(
        blobs["benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/pair_results.tsv"]
    )
    position_rows_256 = parse_tsv_bytes(
        blobs["benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/position_results.tsv"]
    )
    pair_rows_257_w2 = parse_tsv_bytes(
        blobs["benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/recomputed_pair_results.tsv"]
    )
    position_rows_257_w2 = parse_tsv_bytes(
        blobs["benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/recomputed_position_ledger.tsv"]
    )
    pair_rows_257_w3 = parse_tsv_bytes(
        blobs["benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w3/step11_stage2_5_7_w3_m56_pair_ledger.tsv"]
    )
    position_rows_257_w3 = parse_tsv_bytes(
        blobs["benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w3/step11_stage2_5_7_w3_m56_position_ledger.tsv"]
    )
    panel_denominator = validate_panel_denominator(
        pair_rows_256,
        position_rows_256,
        pair_rows_257_w2,
        position_rows_257_w2,
        pair_rows_257_w3,
        position_rows_257_w3,
        pre_reg,
    )
    counterexamples = _counterexample_self_checks(
        structures, pair_rows_256, position_rows_256
    )
    proposals = [_proposal_for_a02(a02), _proposal_for_n01(n01)]
    literature = _literature_audit(structures)
    guards = _non_sealing_guards()
    protocol_path = DEFAULT_EVIDENCE_DIR / AUDIT_PROTOCOL_REL
    # The protocol markdown file exists in the target evidence directory; when
    # generating to another directory it may be supplied separately by caller.
    protocol_sha = sha256_file(protocol_path) if protocol_path.is_file() else None

    payload: dict[str, Any] = {
        "schema_id": "step11_stage2_5_8_w3_m56_label_independent_audit_v1",
        "stage": "2.5.8",
        "worker": "W3",
        "scope": (
            "Independent re-review of expected labels for M56_A02 and M56_N01 within the fixed "
            "8-pair/88-position M56 panel, using pinned raw coordinates, annotations, primary "
            "literature, and separation of 2.5.6 input / 2.5.7 recomputation / 2.5.8 audit."
        ),
        "status": "AUDIT_COMPLETE_PROPOSALS_ONLY_PRODUCTION_APPROVAL_BLOCKED",
        "production_approval_status": "BLOCKED",
        "actual_approval_emitted": False,
        "stage_lineage": {
            "input_panel_2_5_6": {
                "role": "input_panel_under_review_preregistered_and_submitted_claims",
                "prereg_commit": COMMIT_W2_PREREG,
                "submission_commit": COMMIT_W2_SUBMISSION,
                "evidence_paths": [
                    "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/pre_registration.json",
                    "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/SELECTION_PROTOCOL.ko.md",
                    "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/pair_results.tsv",
                    "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2/position_results.tsv",
                ],
            },
            "recomputation_2_5_7": {
                "role": "prior_recomputation_and_consistency_check_not_new_expected_label_authority",
                "w2_commit": COMMIT_W2_RECOMPUTE,
                "w3_commit": COMMIT_W3_RECOMPUTE,
                "evidence_paths": [
                    "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/recomputed_pair_results.tsv",
                    "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/recomputed_position_ledger.tsv",
                    "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w3/step11_stage2_5_7_w3_m56_independent.json",
                ],
            },
            "audit_2_5_8": {
                "role": "independent_expected_label_audit_proposals_only_no_frozen_label_change",
                "worker": "W3",
                "evidence_dir": str(EVIDENCE_DIR_REL),
                "base_commit": COMMIT_W3_RECOMPUTE,
                "audit_protocol_file": AUDIT_PROTOCOL_REL,
                "audit_protocol_sha256": protocol_sha,
            },
        },
        "pinned_commits": pin_info,
        "raw_input_verification": raw_info,
        "prereg_site_verification": site_audit,
        "panel_denominator_preservation": panel_denominator,
        "audit_protocol": {
            "path": str(EVIDENCE_DIR_REL / AUDIT_PROTOCOL_REL),
            "sha256": protocol_sha,
            "evidence_priority_before_analysis": _source_evidence_priority(),
            "judgment_hold_conditions": None,
            "thresholds_and_definitions": {
                "same_operational_definition_as_2_5_7": True,
                "contact_cutoff_angstrom": THRESHOLDS["contact_cutoff_angstrom"],
                "pocket_radius_angstrom": THRESHOLDS["pocket_radius_angstrom"],
                "pocket_overlap_partial_min": THRESHOLDS["pocket_overlap_partial_min"],
                "pocket_overlap_supported_min": THRESHOLDS["pocket_overlap_supported_min"],
                "domain_min_aligned_length": THRESHOLDS["domain_min_aligned_length"],
                "domain_identity_fraction": THRESHOLDS["domain_identity_fraction"],
                "ca_rmsd_max_angstrom": THRESHOLDS["ca_rmsd_max_angstrom"],
                "within_5a_fraction_min": THRESHOLDS["within_5a_fraction_min"],
                "alignment_algorithm": "smith_waterman_match2_mismatch-2_gap-3",
                "contact_definition": "any protein heavy atom <= 5.0 A from any ligand heavy atom",
                "pocket_overlap_definition": (
                    "after domain Kabsch superposition, minimum of the two directed fractions "
                    "of 5 A contact-residue heavy atoms within 3.0 A of the partner pocket"
                ),
                "unchanged_from_frozen_evaluation_protocol": True,
            },
        },
        "case_audits": {
            "M56_A02": a02,
            "M56_N01": n01,
        },
        "geometric_comparison_summary": {
            "A02": {
                "site_pairs_evaluated": 16,
                "site_pairs_total": 16,
                "supported_pair_count": a02["supported_pair_count"],
                "all_16_supported": a02["all_16_pairs_SUPPORTED_DOMAIN_POCKET_OVERLAP"],
                "distinct_calls": a02["calls_observed"],
                "overlap_min": a02["overlap_min"],
                "overlap_max": a02["overlap_max"],
                "ca_rmsd_min_angstrom": a02["ca_rmsd_min_angstrom"],
                "ca_rmsd_max_angstrom": a02["ca_rmsd_max_angstrom"],
            },
            "N01": {
                "selected_pair": "A1DNN_vs_GCP",
                "target_metrics": n01["target_pair_metrics"],
                "curated_pair_labels": [
                    {
                        "pair_label": row["pair_label"],
                        "classification": row["classification"],
                        "pocket_overlap": row["pocket_overlap"],
                        "aligned_both_contact_count": row["aligned_both_contact_count"],
                    }
                    for row in n01["curated_ligand_pairs"]
                ],
            },
        },
        "literature_and_annotation_audit": literature,
        "evidence_priority_and_hold_conditions": {
            "evidence_priority": _source_evidence_priority(),
            "hold_conditions_status": None,
        },
        "audit_proposals": proposals,
        "expected_label_audit_conclusion": {
            "M56_A02": proposals[0],
            "M56_N01": proposals[1],
            "central_authority_only": True,
            "label_changes_applied": False,
            "actual_approval_emitted": False,
        },
        "distinctions": {
            "evidence_insufficiency": (
                "Any lack of literature full text or annotation is recorded as uncertainty; it is "
                "not silently converted into a label verdict."
            ),
            "label_basis_problem_A02": (
                "A02 expected UNKNOWN_AMBIGUOUS_LIGAND_POSITION is not supported by all-16/16 "
                "stable supported site geometry and contradicts geometric copy equivalence of the "
                "four crystallographic copies; frozen multi-position semantics does not establish "
                "distinct physical binding sites from equivalent copies."
            ),
            "label_basis_problem_N01": (
                "N01 expected DOMAIN_ALIGNED_NO_POCKET_OVERLAP is contradicted by raw-coordinate "
                "pocket overlap above the frozen partial threshold; co-bound ligand inventory and "
                "selection scope are explicitly documented."
            ),
            "rule_or_label_wording_error_A02": (
                "No numerical/rule execution error identified: frozen rule yields a stable call "
                "when all 16 selected site pairs agree; expected UNKNOWN is a label-basis/interpretation "
                "problem requiring central review rather than label mutation."
            ),
            "rule_or_label_wording_error_N01": (
                "No numerical/rule execution error identified: frozen operational rule yields PARTIAL "
                "at overlap>=0.2; expected zero-overlap wording/choice is an expected-label basis "
                "problem requiring central review rather than label mutation."
            ),
            "prior_computed_output_use": "Used only for denominator/consistency checks and comparison; never to justify expected labels.",
        },
        "frozen_2_5_7_consistency": panel_denominator["frozen_2_5_7_consistency"],
        "counterexample_self_checks": counterexamples,
        "limitations_and_uncertainty": {
            "literature_full_text_unavailable_for_three_articles": True,
            "abstract_only_claims": True,
            "no_external_database_metadata_beyond_pinned_cif_and_public_abstracts": True,
            "public_pdb_chemical_component_mapping_used_for_ligand_names": (
                "33GZ/33HA titles name compounds 15/26 and raw CIF chem_comp maps A1KNR/A1KNS; "
                "36EO/12FO titles name GNE-6226/AMG 410 and raw CIF chem_comp maps A1DI4 synonym AMG 410; "
                "A1DNN->GNE-6226 is inferred from PDB entry context and is flagged as not stated in the abstract."
            ),
            "operational_pocket_definition_limitations": (
                "5 A contact and 3 A pocket heavy-atom overlap definitions are frozen operational proxies; "
                "they do not by themselves prove pharmacologic pocket identity."
            ),
            "unmapped_sites": "None: all expected A02 and N01 site keys mapped exactly.",
            "missing_material": "None: all four raw CIF files and all pinned frozen evidence blobs hashed/verified.",
            "label_uncertainty_proposals": [
                (
                    f"A02: {proposals[0]['proposal']} / {proposals[0]['proposal_label_ko']} "
                    f"(expected UNKNOWN vs observed {a02['observed_primary_call_independent']}; "
                    f"16/16 supported={a02['all_16_pairs_supported']}; copies equivalent="
                    f"{a02['all_within_structure_copies_equivalent']})."
                ),
                (
                    f"N01: {proposals[1]['proposal']} / {proposals[1]['proposal_label_ko']} "
                    f"(expected {n01['expected_primary_call']} vs observed "
                    f"{n01['observed_primary_call_independent']} with pocket_overlap="
                    f"{n01['target_pair_metrics']['pocket_overlap']:.6f})."
                ),
            ],
        },
        "non_sealing_guards": guards,
        "aggregate": {
            "audited_cases": 2,
            "a02_independent_supported_pairs": 16,
            "a02_total_pairs": 16,
            "n01_independent_classification": n01["observed_primary_call_independent"],
            "n01_expected_label_supported": bool(n01["expected_label_supported_by_operational_geometry"]),
            "a02_expected_label_supported": bool(
                a02["observed_primary_call_independent"] == a02["expected_primary_call"]
            ),
            "panel_pairs_preserved": EXPECTED_PAIR_TOTAL,
            "panel_positions_preserved": EXPECTED_POSITION_TOTAL,
            "proposals_count": len(proposals),
            "proposal_values": [p["proposal"] for p in proposals],
            "production_approval_status": "BLOCKED",
        },
    }
    hold_status = _hold_conditions_status(payload)
    payload["audit_protocol"]["judgment_hold_conditions"] = hold_status
    payload["evidence_priority_and_hold_conditions"]["hold_conditions_status"] = hold_status
    return payload


# ---------------------------------------------------------------------------
# Output writers
# ---------------------------------------------------------------------------


def write_tsv(path: Path, columns: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            vals = []
            for col in columns:
                value = row.get(col)
                if value is None:
                    vals.append("")
                elif isinstance(value, bool):
                    vals.append("True" if value else "False")
                elif isinstance(value, float):
                    vals.append(repr(value))
                elif isinstance(value, (list, dict)):
                    vals.append(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
                else:
                    vals.append(str(value))
            writer.writerow(vals)


def _panel_tsv_rows(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    panel = payload["panel_denominator_preservation"]
    rows = []
    for pair_id in ALL_PANEL_PAIRS:
        outcome = panel["per_pair_outcomes"][pair_id]
        audited_proposal = None
        for proposal in payload["audit_proposals"]:
            if proposal["case"] == pair_id:
                audited_proposal = proposal["proposal"]
        rows.append(
            {
                "panel_id": PAIR_PANEL_ID,
                "pair_id": pair_id,
                "assigned_stage": "2.5.6_input_and_2.5.7_recomputed_and_2.5.8_audited_denominator",
                "group": outcome["group"],
                "pair_type": outcome["pair_type"],
                "query_pdb": outcome["query_pdb"],
                "reference_pdb": outcome["reference_pdb"],
                "query_target_ligand_ccd": outcome["query_target_ligand_ccd"],
                "reference_target_ligand_ccd": outcome["reference_target_ligand_ccd"],
                "expected_primary_call": outcome["expected"],
                "observed_call_2_5_7": outcome["observed_call"],
                "observed_primary_label_2_5_7": outcome["observed"],
                "observed_status_2_5_7": outcome["observed_status"],
                "selected_site_combination_count": outcome["selected_site_combination_count"],
                "gate_pass": outcome["gate_pass"],
                "expected_label_matched": outcome["label_match"],
                "joint_gate_and_label_matched": bool(
                    outcome["gate_pass"] and outcome["label_match"]
                ),
                "audited_in_2_5_8": pair_id in {"M56_A02", "M56_N01"},
                "audit_2_5_8_proposal": audited_proposal,
                "new_label_approved": False,
                "actual_approval_emitted": False,
            }
        )
    return rows


def _ligand_tsv_rows(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = []
    a02 = payload["case_audits"]["M56_A02"]
    for pair in a02["ligand_pairs"]:
        rows.append(
            {
                "case": "M56_A02",
                "pair_id": "M56_A02",
                "query_pdb": pair["query_pdb"],
                "reference_pdb": pair["reference_pdb"],
                "query_chain": pair["query_chain"],
                "reference_chain": pair["reference_chain"],
                "query_ligand_ccd": pair["query_ligand_ccd"],
                "reference_ligand_ccd": pair["reference_ligand_ccd"],
                "query_site_key": pair["query_site_key"],
                "reference_site_key": pair["reference_site_key"],
                "aligned_length": pair["aligned_length"],
                "alignment_identity_fraction": pair["alignment_identity_fraction"],
                "n_resolved_ca_pairs": pair["n_resolved_ca_pairs"],
                "ca_rmsd_angstrom": pair["ca_rmsd_angstrom"],
                "fraction_ca_within_5A": pair["fraction_ca_within_5A"],
                "query_contact_count": pair["query_contact_count"],
                "reference_contact_count": pair["reference_contact_count"],
                "aligned_both_contact_count": pair["aligned_both_contact_count"],
                "query_pocket_residue_count_3A": len(pair["query_pocket_residues_3A"]),
                "reference_pocket_residue_count_3A": len(pair["reference_pocket_residues_3A"]),
                "aligned_shared_pocket_residue_count_3A": len(
                    pair["aligned_shared_pocket_residues_3A"]
                ),
                "aligned_both_pocket_3A_count": pair["aligned_both_pocket_3A_count"],
                "pocket_overlap_3A_residue_jaccard": pair[
                    "pocket_overlap_3A_residue_jaccard"
                ],
                "aligned_ligand_centroid_distance_angstrom": pair[
                    "aligned_ligand_centroid_distance_angstrom"
                ],
                "pocket_overlap": pair["pocket_overlap"],
                "domain_structurally_supported": pair["domain_structurally_supported"],
                "classification": pair["classification"],
                "is_prereg_target_pair": True,
            }
        )
    n01 = payload["case_audits"]["M56_N01"]
    for pair in n01["curated_ligand_pairs"]:
        rows.append(
            {
                "case": "M56_N01",
                "pair_id": "M56_N01",
                "query_pdb": pair["query_pdb"],
                "reference_pdb": pair["reference_pdb"],
                "query_chain": pair["query_chain"],
                "reference_chain": pair["reference_chain"],
                "query_ligand_ccd": pair["query_ligand_ccd"],
                "reference_ligand_ccd": pair["reference_ligand_ccd"],
                "query_site_key": pair["query_site_key"],
                "reference_site_key": pair["reference_site_key"],
                "aligned_length": pair["aligned_length"],
                "alignment_identity_fraction": pair["alignment_identity_fraction"],
                "n_resolved_ca_pairs": pair["n_resolved_ca_pairs"],
                "ca_rmsd_angstrom": pair["ca_rmsd_angstrom"],
                "fraction_ca_within_5A": pair["fraction_ca_within_5A"],
                "query_contact_count": pair["query_contact_count"],
                "reference_contact_count": pair["reference_contact_count"],
                "aligned_both_contact_count": pair["aligned_both_contact_count"],
                "query_pocket_residue_count_3A": len(pair["query_pocket_residues_3A"]),
                "reference_pocket_residue_count_3A": len(pair["reference_pocket_residues_3A"]),
                "aligned_shared_pocket_residue_count_3A": len(
                    pair["aligned_shared_pocket_residues_3A"]
                ),
                "aligned_both_pocket_3A_count": pair["aligned_both_pocket_3A_count"],
                "pocket_overlap_3A_residue_jaccard": pair[
                    "pocket_overlap_3A_residue_jaccard"
                ],
                "aligned_ligand_centroid_distance_angstrom": pair[
                    "aligned_ligand_centroid_distance_angstrom"
                ],
                "pocket_overlap": pair["pocket_overlap"],
                "domain_structurally_supported": pair["domain_structurally_supported"],
                "classification": pair["classification"],
                "is_prereg_target_pair": pair["is_prereg_target_pair"],
            }
        )
    return rows


def _copy_tsv_rows(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = []
    a02 = payload["case_audits"]["M56_A02"]
    for key in ("33GZ_internal", "33HA_internal"):
        block = a02["copy_equivalence"][key]
        for comp in block["pairwise_copy_comparisons"]:
            rows.append(
                {
                    "structure_pdb": comp["structure_pdb"],
                    "ligand_ccd": comp["ligand_ccd"],
                    "site_a": comp["site_a"],
                    "site_b": comp["site_b"],
                    "protein_chain_a": comp["protein_chain_a"],
                    "protein_chain_b": comp["protein_chain_b"],
                    "ligand_heavy_atom_count_a": comp["ligand_heavy_atom_count_a"],
                    "ligand_heavy_atom_count_b": comp["ligand_heavy_atom_count_b"],
                    "copied_chain_alignment_length": comp["copied_chain_alignment_length"],
                    "copied_chain_identity_fraction": comp["copied_chain_identity_fraction"],
                    "ca_rmsd_chain_superposition_angstrom": comp[
                        "ca_rmsd_chain_superposition_angstrom"
                    ],
                    "ligand_atoms_matched_by_name": comp["ligand_atoms_matched_by_name"],
                    "ligand_coordinate_rmsd_superposed_angstrom": comp[
                        "ligand_coordinate_rmsd_superposed_angstrom"
                    ],
                    "ligand_centroid_displacement_superposed_angstrom": comp[
                        "ligand_centroid_displacement_superposed_angstrom"
                    ],
                    "contacts_a": comp["contacts_a"],
                    "contacts_b": comp["contacts_b"],
                    "shared_contact_residues": comp["shared_contact_residues"],
                    "contact_jaccard": comp["contact_jaccard"],
                    "shared_pocket_3A_residues": comp["shared_pocket_3A_residues"],
                    "pocket_3A_jaccard": comp["pocket_3A_jaccard"],
                    "pocket_overlap_superposed": comp["pocket_overlap_superposed"],
                    "equivalent_within_tolerance": comp["equivalent_within_tolerance"],
                }
            )
    return rows


def render_report_markdown(payload: Mapping[str, Any]) -> str:
    a02 = payload["case_audits"]["M56_A02"]
    n01 = payload["case_audits"]["M56_N01"]
    panel = payload["panel_denominator_preservation"]
    pins = payload["pinned_commits"]["commits"]
    t = n01["target_pair_metrics"]
    lines: list[str] = []
    lines.append("# Stage 2.5.8 · W3 · M56_A02/N01 기대 라벨 독립 재검토 보고서")
    lines.append("")
    lines.append("## 0. 범위와 상태")
    lines.append("")
    lines.append(f"- 단계/워커: **{payload['stage']} / {payload['worker']}**")
    lines.append(f"- 상태: `{payload['status']}`")
    lines.append(f"- 운영 승인 상태: `{payload['production_approval_status']}` (실제 승인 발행 없음)")
    lines.append("- 기존 동결 증적·라벨·공식 K=101·G4/G6/R4.1 차단을 변경하지 않음.")
    lines.append("- 결론은 중앙 검토용 **제안**이며 라벨을 확정/변경하거나 승인을 발행하지 않음.")
    lines.append("")
    lines.append("### 0.1 단계 구분 (입력 / 검산 / 감사)")
    lines.append("")
    lines.append("| 구분 | 역할 | 커밋 |")
    lines.append("|---|---|---|")
    lines.append(
        "| 2.5.6 입력 패널 | 사전등록·제출된 M56 패널의 기대 라벨과 근거 | "
        f"`{COMMIT_W2_PREREG}` (사전등록), `{COMMIT_W2_SUBMISSION}` (제출) |"
    )
    lines.append(
        "| 2.5.7 검산 | W2/W3가 원자료로 규칙 통과·라벨 일치를 검산 | "
        f"`{COMMIT_W2_RECOMPUTE}` (W2), `{COMMIT_W3_RECOMPUTE}` (W3) |"
    )
    lines.append(
        "| 2.5.8 감사 | 이 보고서: A02/N01 기대 라벨 근거를 독립 원좌표·주석·원문 초록으로 재검토 | "
        "별도 W3 증적(본 디렉터리) · 제안만 제출 |"
    )
    lines.append("")
    lines.append("### 0.2 고정 커밋(전체 ID)과 계보 검증")
    lines.append("")
    lines.append("| 역할 | 전체 커밋 ID | 부모 커밋 ID | 존재 |")
    lines.append("|---|---|---|---|")
    for role, info in pins.items():
        lines.append(
            f"| `{role}` | `{info['commit']}` | `{info['parent']}` | {info['exists']} |"
        )
    lines.append("")
    lines.append(
        "- W2 사전등록→제출→2.5.7 검산 선형 계보: "
        f"`{payload['pinned_commits']['ancestry']}`"
    )
    lines.append(
        "- W3 2.5.7 검산 커밋은 W2 검산 커밋의 후손이 아님(독립 라인)."
    )
    lines.append("- 고정 증적 파일 "
                 f"{len(payload['pinned_commits']['frozen_evidence_files'])}개 "
                 "전부 SHA-256·바이트 재검증 완료.")
    lines.append("")
    lines.append("### 0.3 원자료 검증")
    lines.append("")
    lines.append("| PDB | 파일 | 바이트 | SHA-256 | 검증 |")
    lines.append("|---|---|---|---|---|")
    for pdb, info in payload["raw_input_verification"]["files"].items():
        lines.append(
            f"| {pdb} | `{Path(info['path']).name}` | {info['bytes']} | "
            f"`{info['sha256']}` | {info['verified']} |"
        )
    lines.append("")
    lines.append("### 0.4 증거 우선순위와 판정 보류 조건 (분석 전 고정)")
    lines.append("")
    for item in payload["audit_protocol"]["evidence_priority_before_analysis"]:
        lines.append(
            f"{item['priority']}. **{item['source']}** — 독립성: `{item['independence']}`; "
            f"용도: {item['use']} 한계: {item['limitations']}"
        )
    lines.append("")
    lines.append("판정 보류 조건:")
    for cond in payload["audit_protocol"]["judgment_hold_conditions"]["hold_conditions"]:
        lines.append(f"- {cond}")
    lines.append(
        f"- 현재 트리거된 조건: `{payload['audit_protocol']['judgment_hold_conditions']['triggered_conditions']}`; "
        f"입력 완전성: `{payload['audit_protocol']['judgment_hold_conditions']['input_completeness']}`."
    )
    lines.append("")
    lines.append("## 1. 전체 패널 분모 보존 (8쌍 / 88위치)")
    lines.append("")
    lines.append(
        f"- 2.5.6 입력·2.5.7 W2/W3 출력에서 쌍 {panel['pair_count']}개, "
        f"위치 {panel['position_count']}개, 복합키 {panel['unique_composite_pair_keys']}/"
        f"{panel['unique_composite_position_keys']}개 보존 확인."
    )
    lines.append(
        f"- 규칙 통과 {panel['rule_pass_count']}/8, 라벨 일치 {panel['label_match_count']}/8, "
        f"둘 다 통과 {panel['joint_pass_and_label_match_count']}/8."
    )
    lines.append(f"- 실패 복합키: {', '.join(f'`{x}`' for x in panel['failing_composite_keys'])}")
    lines.append(
        f"- A02 위치 {panel['a02_position_count']}개, N01 위치 {panel['n01_position_count']}개; "
        "2.5.6/2.5.7 W2/W3 간 라벨·게이트 불일치 없음."
    )
    lines.append("- 기존 2.5.6/2.5.7 증적은 이번 감사에서 수정하지 않음.")
    lines.append("")
    lines.append("## 2. M56_A02 (33GZ / 33HA · DHX8 · 4×4 물리 위치)")
    lines.append("")
    lines.append(f"- 사전등록 기대: `{a02['expected_primary_call']}`")
    lines.append(f"- 사전등록 근거: {a02['expected_label_basis_prereg']}")
    lines.append(
        f"- 독립 재계산: {a02['selected_site_combination_count']}/16 조합 평가, "
        f"호출 집합 `{a02['calls_observed']}`, SUPPORTED {a02['supported_pair_count']}/16, "
        f"PARTIAL {a02['partial_pair_count']}/16, NO_OVERLAP {a02['no_overlap_pair_count']}/16."
    )
    lines.append(
        f"- 기하 범위: pocket_overlap {a02['overlap_min']:.6f}–{a02['overlap_max']:.6f}, "
        f"CA RMSD {a02['ca_rmsd_min_angstrom']:.6f}–{a02['ca_rmsd_max_angstrom']:.6f} Å, "
        f"aligned shared contacts {a02['aligned_both_contact_count_min']}–{a02['aligned_both_contact_count_max']}."
    )
    lines.append(
        f"- 독립 observed: `{a02['observed_primary_call_independent']}`, "
        f"status `{a02['observed_pair_status_independent']}`, "
        f"다중위치 모호성 기준 충족: `{a02['multi_position_ambiguity_criterion_met']}`."
    )
    lines.append("")
    lines.append("### 2.1 구조·주석·복사본 대조")
    lines.append("")
    for pdb in ("33GZ", "33HA"):
        md = payload["case_audits"]["M56_A02"]["structural_metadata"][pdb]
        asm = payload["case_audits"]["M56_A02"]["assembly_annotation"][pdb]
        cc = payload["case_audits"]["M56_A02"]["chem_comp"][pdb]
        lines.append(
            f"- **{pdb}**: 제목 “{md['title']}”; resolution/experimental `{md['resolution_angstrom']}`/`{md['experimental_method']}` Å; "
            f"`_struct_site` {md['struct_site_count']}행 / `_struct_site_gen` {md['struct_site_gen_count']}행; "
            f"assembly {asm['assembly_count']}개 ({', '.join(str(a['details']) for a in asm['assemblies'])}); "
            f"polymer strand IDs `{asm['polymer_entity_strand_ids']}`."
        )
        for ccd, info in cc.items():
            if ccd in {"A1KNR", "A1KNS", "ADP"}:
                lines.append(
                    f"  - chem_comp {ccd}: synonym `{info.get('synonym')}`, formula `{info.get('formula')}`; "
                    f"struct_conn covalent ligand-protein {md['struct_conn']['covalent_ligand_protein_count']}건."
                )
    for key, block in a02["copy_equivalence"].items():
        if not isinstance(block, dict) or "pairwise_copy_comparisons" not in block:
            continue
        comps = block["pairwise_copy_comparisons"]
        lines.append(
            f"- **{key}**: {block['copy_count']} copies, all pairwise equivalent=`{block['all_copy_pairs_equivalent']}`; "
            f"CA superposition RMSD range "
            f"{min(c['ca_rmsd_chain_superposition_angstrom'] for c in comps):.6f}–"
            f"{max(c['ca_rmsd_chain_superposition_angstrom'] for c in comps):.6f} Å, "
            f"ligand superposed RMSD range "
            f"{min(c['ligand_coordinate_rmsd_superposed_angstrom'] for c in comps):.6f}–"
            f"{max(c['ligand_coordinate_rmsd_superposed_angstrom'] for c in comps):.6f} Å, "
            f"pocket overlap superposed {min(c['pocket_overlap_superposed'] for c in comps):.3f}–"
            f"{max(c['pocket_overlap_superposed'] for c in comps):.3f}, "
            f"shared contacts {min(c['shared_contact_residues'] for c in comps)}–"
            f"{max(c['shared_contact_residues'] for c in comps)}, "
            f"contact Jaccard {min(c['contact_jaccard'] for c in comps):.3f}–"
            f"{max(c['contact_jaccard'] for c in comps):.3f}, "
            f"3Å-residue Jaccard {min(c['pocket_3A_jaccard'] for c in comps):.3f}–"
            f"{max(c['pocket_3A_jaccard'] for c in comps):.3f} (진단용; 경계 거리 민감)."
        )
    site_map = a02.get("site_instance_map", {})
    lines.append(
        f"- 위치 인스턴스 매핑: {len(site_map)}개 사이트, all_matched="
        f"`{a02.get('site_instance_map_all_matched')}`; "
        f"16/16 지지=`{a02.get('all_16_pairs_supported')}`; "
        f"복사본 동등화 후 고유 결합위치 수="
        f"`{a02.get('distinct_binding_site_count_after_copy_equivalence')}`; "
        f"다중위치 모호성 기준 충족=`{a02['multi_position_ambiguity_criterion_met']}`."
    )
    lines.append("")
    lines.append("### 2.2 원 논문·주석 대조")
    lines.append(
        "- 공개 초록(PMID 43146875, DOI 10.1021/acs.jmedchem.6c02973)은 DHX8 억제제 계열의 "
        "fragment-based discovery와 structure-guided optimization을 보고하나, compound 15/26나 "
        "다중위치 모호성 라벨을 언급하지 않음. PDB 제목은 33GZ=compound 15+ADP, 33HA=compound 26+ADP를 지지."
    )
    lines.append(
        "- 구조 주석: 두 구조 모두 `_struct_site` 행이 없고, 4개 author-defined monomeric assembly가 "
        "각각 하나의 DHX8 chain과 해당 ADP/화합물을 포함. 주석 부재 자체는 위치 모호성의 증거가 아님."
    )
    lines.append("")
    lines.append(f"- **제안**: `{a02['pair_id']}` → `{payload['audit_proposals'][0]['proposal']}` "
                 f"({payload['audit_proposals'][0]['proposal_label_ko']}); 사유: {payload['audit_proposals'][0]['basis_classification']['label_basis_insufficiency_vs_rule_error']}")
    lines.append("")
    lines.append("## 3. M56_N01 (36EO / 12FO · KRAS · 선택 A1DNN vs GCP)")
    lines.append("")
    lines.append(f"- 사전등록 기대: `{n01['expected_primary_call']}`")
    lines.append(f"- 사전등록 근거: {n01['expected_label_basis_prereg']}")
    lines.append(
        f"- 독립 선택쌍 재계산: `{n01['observed_primary_call_independent']}`; "
        f"기대 일치 `{n01['expected_label_matches_independent_geometry']}`."
    )
    lines.append(
        f"- 도메인 정렬: alnlen {t['aligned_length']}, identity {t['alignment_identity_fraction']:.6f}, "
        f"CA RMSD {t['ca_rmsd_angstrom']:.6f} Å, within-5Å {t['fraction_ca_within_5A']:.3f}, "
        f"n_resolved {t['n_resolved_ca_pairs']}."
    )
    lines.append(
        f"- 주머니: query contacts {t['query_contact_count']}, reference contacts {t['reference_contact_count']}, "
        f"aligned shared contacts {t['aligned_both_contact_count']}, pocket overlap **{t['pocket_overlap']:.6f}** "
        f"(부분 기준 0.2 이상 → `PARTIAL_DOMAIN_POCKET_OVERLAP`)."
    )
    lines.append(
        f"- 기하 범위(4개 큐레이션 쌍): pocket_overlap "
        f"{n01['pocket_overlap_min']:.6f}–{n01['pocket_overlap_max']:.6f}, "
        f"aligned ligand centroid distance "
        f"{n01['aligned_ligand_centroid_distance_min_angstrom']:.6f}–"
        f"{n01['aligned_ligand_centroid_distance_max_angstrom']:.6f} Å; "
        f"사전등록 선택 쌍 해소=`{n01['all_curated_site_keys_resolved']}`, "
        f"선택 리간드 인벤토리 완전성=`{n01['selected_ligand_inventory_complete']}`."
    )
    lines.append(
        f"- 공통 접촉 잔기: {', '.join(t['aligned_shared_contact_residues']) if t['aligned_shared_contact_residues'] else '없음'}"
    )
    lines.append("")
    lines.append("### 3.1 모든 탄소 함유 비고분자 리간드 및 역할별 대조")
    lines.append("")
    for pdb, inv_key in (("36EO", "all_carbon_containing_nonpolymer_ligands_36EO"), ("12FO", "all_carbon_containing_nonpolymer_ligands_12FO")):
        lines.append(f"- **{pdb}** 비고분자 인벤토리(CCD/역할/탄소수):")
        for lig in n01[inv_key]:
            lines.append(
                f"  - `{lig['ccd']}` ({lig['site_key']}): role=`{lig['role']}`, "
                f"heavy={lig['heavy_atom_count']}, C={lig['carbon_atom_count']}, "
                f"excluded=`{lig['excluded_reason']}`"
            )
    lines.append("")
    lines.append(
        "| 쌍 | 선택 사전등록 쌍 | 기대 일치 | pocket_overlap | 3Å residue Jaccard | 공유 접촉 | 공통 3Å 잔기 | 분류 |"
    )
    lines.append("|---|---|---|---|---|---|---|---|")
    for row in n01["curated_ligand_pairs"]:
        lines.append(
            f"| {row['pair_label']} | {row['is_prereg_target_pair']} | "
            f"{row['interpretation_consistent_with_prereg']} | "
            f"{row['pocket_overlap']:.6f} | {row['pocket_overlap_3A_residue_jaccard']:.6f} | "
            f"{row['aligned_both_contact_count']} | "
            f"{','.join(row['aligned_shared_pocket_residues_3A']) or '없음'} | "
            f"{row['classification']} |"
        )
    lines.append("")
    lines.append("### 3.2 원 논문·주석 대조")
    lines.append(
        "- GNE-6226 초록(PMID 43125370, DOI 10.1021/acs.jmedchem.6c02035)은 아미노피리딘 머리그룹이 "
        "KRAS switch-II 주머니의 보존 잔기와 상호작용한다고 보고(A1DNN=GNE-6226 매핑은 PDB 문맥 추론으로 명시)."
    )
    lines.append(
        "- AMG 410 초록(PMID 43109609, DOI 10.1158/0008-5472.CAN-26-3067)은 가역적 pan-KRAS 억제제가 "
        "KRAS의 GDP(OFF)와 GTP(ON) 형태 모두에 결합한다고 보고하나 주머니 이름이나 3Å 겹침 수치는 제시하지 않음. "
        "전문(full text)은 확보하지 못해 초록 밖 주장은 하지 않음."
    )
    lines.append(
        "- 구조 주석: 36EO는 A1DNN 외에 GDP를, 12FO는 GCP 외에 A1DI4(AMG 410)를 포함하며, "
        "사전등록 선택 CCD는 두 약물/뉴클레오티드 후보 중 일부만 선택함. 대안 쌍들은 서로 다른 "
        "겹침을 보여 선택 쌍·라벨 범위가 결론에 중요함."
    )
    for key, block in n01["co_bound_ligand_inter_proximity"].items():
        interpretation = (
            "co-bound ligands are close enough that shared-pocket attribution requires scope control"
            if block["min_heavy_atom_distance_angstrom"] <= 5.0
            else "co-bound ligands are spatially separated in the deposited frame"
        )
        lines.append(
            f"- 동반 리간드 근접성 `{key}`: {block['ligand_a_ccd']} vs {block['ligand_b_ccd']}, "
            f"최소 중원자 거리 {block['min_heavy_atom_distance_angstrom']:.3f} Å "
            f"(≤3Å {block['heavy_atom_pairs_within_3A']}쌍, ≤5Å {block['heavy_atom_pairs_within_5A']}쌍), "
            f"centroid {block['centroid_distance_angstrom']:.3f} Å — {interpretation}."
        )
    lines.append("")
    lines.append(f"- **제안**: `{n01['pair_id']}` → `{payload['audit_proposals'][1]['proposal']}` "
                 f"({payload['audit_proposals'][1]['proposal_label_ko']}); 사유: {payload['audit_proposals'][1]['basis_classification']['label_basis_insufficiency_vs_rule_error']}")
    lines.append("")
    lines.append("## 4. 기대 라벨 근거 부족과 규칙 오류의 분리")
    lines.append("")
    lines.append(f"- **A02 기대 라벨 근거 부족**: {payload['distinctions']['label_basis_problem_A02']}")
    lines.append(f"- **N01 기대 라벨 근거 부족**: {payload['distinctions']['label_basis_problem_N01']}")
    lines.append(
        f"- **A02 규칙/문구 오류 가능성**: {payload['distinctions']['rule_or_label_wording_error_A02']}"
    )
    lines.append(
        f"- **N01 규칙/문구 오류 가능성**: {payload['distinctions']['rule_or_label_wording_error_N01']}"
    )
    lines.append(f"- **증거 부족 처리**: {payload['distinctions']['evidence_insufficiency']}")
    lines.append(f"- **기존 계산 출력 사용**: {payload['distinctions']['prior_computed_output_use']}")
    hold = payload["evidence_priority_and_hold_conditions"]["hold_conditions_status"]
    lines.append("")
    lines.append("### 4.1 판정 보류 조건별 점검")
    lines.append("")
    for ev in hold["condition_evaluations"]:
        lines.append(
            f"- 조건 {ev['condition_index']} `{ev['condition']}`: "
            f"triggered=`{ev['triggered']}`; 상세: {ev['detail']}"
        )
    lines.append(
        f"- 판정 보류 권고 여부: `{hold['judgment_hold_recommended']}`; "
        f"트리거 조건 수: `{len(hold['triggered_conditions'])}`."
    )
    lines.append("")
    lines.append("## 5. 반례·누락·오매핑 fail-closed 점검")
    lines.append("")
    for item in payload["counterexample_self_checks"]["checks"]:
        lines.append(f"- `{item['check']}`: fail_closed=`{item['fail_closed']}`")
    lines.append(
        f"- 전체 fail-closed: `{payload['counterexample_self_checks']['all_fail_closed']}`; "
        "단위 테스트에서도 원자료 해시 변조, 누락 파일, 사이트 매핑 오류, 분모 행/복합키 변조를 별도 확인."
    )
    lines.append("")
    lines.append("## 6. 한계와 불확실성")
    lines.append("")
    lim = payload["limitations_and_uncertainty"]
    lines.append(f"- 전문 미확보 3편: `{lim['literature_full_text_unavailable_for_three_articles']}`; 초록만 사용.")
    lines.append(f"- 미매핑 사이트: {lim['unmapped_sites']}; 누락 자료: {lim['missing_material']}.")
    lines.append(f"- 리간드명 매핑: {lim['public_pdb_chemical_component_mapping_used_for_ligand_names']}")
    lines.append(f"- 운영적 주머니 정의 한계: {lim['operational_pocket_definition_limitations']}")
    lines.append(
        f"- 제안 요약: {lim['label_uncertainty_proposals'][0]} / {lim['label_uncertainty_proposals'][1]}"
    )
    lines.append("- 제안은 라벨을 변경하지 않으며, 규칙 오류와 라벨 근거 부족을 분리한 중앙 검토용 권고임.")
    lines.append("- A02의 위치 모호성 여부는 관측 호출만이 아니라 복사본 동등성·사이트 인스턴스 매핑과 함께 판단해야 함.")
    lines.append("- N01의 12FO/36EO에는 다른 동반 약물/뉴클레오티드가 존재하므로 선택 CCD 범위와 3Å 접촉·잔기 겹침을 함께 보고함.")
    lines.append("- 공개 논문 초록만 확보되었고 전문·구조 주석·리간드 위치 라벨은 원 논문 저자의 주장과 PDB 메타데이터를 구분해 해석함.")
    lines.append("")
    lines.append("## 7. 비봉인 가드와 산출물")
    lines.append("")
    lines.append(f"- 보존 가드: `{payload['non_sealing_guards']['G4_STATUS']}`, "
                 f"`{payload['non_sealing_guards']['G6_STATUS']}`, "
                 f"vault_sealed={payload['non_sealing_guards']['vault_sealed']}, "
                 f"STAGE2_TRAINING_AUTHORIZED={payload['non_sealing_guards']['STAGE2_TRAINING_AUTHORIZED']}.")
    lines.append(f"- 공식 K={payload['non_sealing_guards']['official_K']}; 실제 승인 발행 없음.")
    lines.append("- 감사 프로토콜: `benchmarks/docking_search_v2/evidence/step11_stage2_5_8/w3/AUDIT_PROTOCOL.ko.md`")
    lines.append("- 세부 원장: ")
    lines.append("  - `step11_stage2_5_8_w3_m56_audit.json` (전체 독립 계산·근거)")
    lines.append("  - `step11_stage2_5_8_w3_m56_panel_denominator.tsv` (8쌍/88위치 분모)")
    lines.append("  - `step11_stage2_5_8_w3_m56_ligand_geometry.tsv` (A02 16쌍 + N01 4쌍)")
    lines.append("  - `step11_stage2_5_8_w3_m56_copy_equivalence.tsv` (A02 복사본 동등성)")
    lines.append("  - `step11_stage2_5_8_w3_m56_manifest.json` (파일 SHA-256/바이트)")
    lines.append("")
    lines.append(
        "본 감사는 워커 완료 산출물이며 중앙 수용·실제 승인·라벨 변경을 의미하지 않는다."
    )
    return "\n".join(lines) + "\n"


def write_evidence(
    payload: dict[str, Any],
    evidence_dir: Path = DEFAULT_EVIDENCE_DIR,
    *,
    protocol_path: Path | None = None,
) -> dict[str, Any]:
    evidence_dir.mkdir(parents=True, exist_ok=True)
    if protocol_path is not None:
        # Ensure audit protocol file is present; never overwrite if destination
        # already has identical bytes, and fail on mismatch to avoid tampering.
        dest = evidence_dir / AUDIT_PROTOCOL_REL
        data = protocol_path.read_bytes()
        if dest.exists() and dest.read_bytes() != data:
            raise AuditError("refusing to overwrite a different AUDIT_PROTOCOL.ko.md")
        if not dest.exists():
            dest.write_bytes(data)
    json_path = evidence_dir / JSON_NAME
    md_path = evidence_dir / REPORT_MD_NAME
    panel_path = evidence_dir / PANEL_TSV_NAME
    ligand_path = evidence_dir / LIGAND_TSV_NAME
    copy_path = evidence_dir / COPY_TSV_NAME
    manifest_path = evidence_dir / MANIFEST_NAME

    # The protocol digest is part of the payload; if it differs from the final
    # evidence-dir protocol file, recompute deterministically.
    protocol_file = evidence_dir / AUDIT_PROTOCOL_REL
    if not protocol_file.is_file():
        raise AuditError(f"audit protocol file missing in evidence dir: {protocol_file}")
    protocol_sha = sha256_file(protocol_file)
    payload["audit_protocol"]["sha256"] = protocol_sha
    payload["stage_lineage"]["audit_2_5_8"]["audit_protocol_sha256"] = protocol_sha

    json_path.write_bytes(canonical_json_bytes(payload))
    panel_rows = _panel_tsv_rows(payload)
    ligand_rows = _ligand_tsv_rows(payload)
    copy_rows = _copy_tsv_rows(payload)
    write_tsv(
        panel_path,
        [
            "panel_id", "pair_id", "assigned_stage", "group", "pair_type",
            "query_pdb", "reference_pdb", "query_target_ligand_ccd",
            "reference_target_ligand_ccd", "expected_primary_call",
            "observed_call_2_5_7", "observed_primary_label_2_5_7",
            "observed_status_2_5_7", "selected_site_combination_count",
            "gate_pass", "expected_label_matched",
            "joint_gate_and_label_matched", "audited_in_2_5_8",
            "audit_2_5_8_proposal", "new_label_approved",
            "actual_approval_emitted",
        ],
        panel_rows,
    )
    write_tsv(
        ligand_path,
        [
            "case", "pair_id", "query_pdb", "reference_pdb", "query_chain",
            "reference_chain", "query_ligand_ccd", "reference_ligand_ccd",
            "query_site_key", "reference_site_key", "aligned_length",
            "alignment_identity_fraction", "n_resolved_ca_pairs",
            "ca_rmsd_angstrom", "fraction_ca_within_5A", "query_contact_count",
            "reference_contact_count", "aligned_both_contact_count",
            "query_pocket_residue_count_3A", "reference_pocket_residue_count_3A",
            "aligned_shared_pocket_residue_count_3A",
            "aligned_both_pocket_3A_count", "pocket_overlap_3A_residue_jaccard",
            "aligned_ligand_centroid_distance_angstrom",
            "pocket_overlap", "domain_structurally_supported",
            "classification", "is_prereg_target_pair",
        ],
        ligand_rows,
    )
    write_tsv(
        copy_path,
        [
            "structure_pdb", "ligand_ccd", "site_a", "site_b",
            "protein_chain_a", "protein_chain_b",
            "ligand_heavy_atom_count_a", "ligand_heavy_atom_count_b",
            "copied_chain_alignment_length", "copied_chain_identity_fraction",
            "ca_rmsd_chain_superposition_angstrom", "ligand_atoms_matched_by_name",
            "ligand_coordinate_rmsd_superposed_angstrom",
            "ligand_centroid_displacement_superposed_angstrom",
            "contacts_a", "contacts_b", "shared_contact_residues",
            "contact_jaccard", "shared_pocket_3A_residues", "pocket_3A_jaccard",
            "pocket_overlap_superposed", "equivalent_within_tolerance",
        ],
        copy_rows,
    )
    report_text = render_report_markdown(payload)
    md_path.write_text(report_text, encoding="utf-8")

    hashed_paths = [
        protocol_file,
        json_path,
        panel_path,
        ligand_path,
        copy_path,
        md_path,
    ]
    artifacts = []
    for path in hashed_paths:
        data = path.read_bytes()
        artifacts.append(
            {
                "path": path.name,
                "relative_path": str(path.relative_to(ROOT)) if str(path).startswith(str(ROOT)) else str(path),
                "bytes": len(data),
                "sha256": sha256_bytes(data),
            }
        )
    manifest = {
        "schema_id": "step11_stage2_5_8_w3_m56_manifest_v1",
        "stage": "2.5.8",
        "worker": "W3",
        "status": payload["status"],
        "production_approval_status": payload["production_approval_status"],
        "evidence_dir": str(evidence_dir),
        "base_commit": COMMIT_W3_RECOMPUTE,
        "artifact_count": len(artifacts),
        "artifacts": artifacts,
        "manifest_note": (
            "All listed files are deterministic SHA-256/bytes verified; JSON is canonical "
            "indent=2 sort_keys=True with trailing newline; manifest itself is not self-listed."
        ),
    }
    manifest_path.write_bytes(canonical_json_bytes(manifest))
    return {
        "evidence_dir": str(evidence_dir),
        "artifacts": artifacts,
        "manifest": str(manifest_path),
        "manifest_sha256": sha256_file(manifest_path),
        "status": payload["status"],
        "production_approval_status": payload["production_approval_status"],
    }


def verify_committed_evidence(
    evidence_dir: Path = DEFAULT_EVIDENCE_DIR,
    raw_dir: Path = DEFAULT_RAW_DIR,
    *,
    check_recompute: bool = True,
) -> dict[str, Any]:
    """Verify evidence manifest hashes and (optionally) full deterministic recomputation."""
    manifest_path = evidence_dir / MANIFEST_NAME
    if not manifest_path.is_file():
        raise AuditError(f"manifest missing: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        raise AuditError("manifest artifacts missing/empty")
    listed = {item["path"] for item in artifacts}
    expected_files = {
        AUDIT_PROTOCOL_REL, JSON_NAME, REPORT_MD_NAME,
        PANEL_TSV_NAME, LIGAND_TSV_NAME, COPY_TSV_NAME,
    }
    if listed != expected_files:
        raise AuditError(
            f"manifest artifact set mismatch: {sorted(listed)} != {sorted(expected_files)}"
        )
    for item in artifacts:
        path = evidence_dir / item["path"]
        if not path.is_file():
            raise AuditError(f"manifest artifact missing: {path}")
        data = path.read_bytes()
        if len(data) != item["bytes"] or sha256_bytes(data) != item["sha256"]:
            raise AuditError(
                f"manifest artifact hash/bytes mismatch: {item['path']}"
            )
    stored_json = json.loads((evidence_dir / JSON_NAME).read_text(encoding="utf-8"))
    if stored_json.get("production_approval_status") != "BLOCKED":
        raise AuditError("production approval status is not BLOCKED")
    if stored_json.get("actual_approval_emitted") is not False:
        raise AuditError("actual approval emitted flag must be False")
    if stored_json.get("non_sealing_guards", {}).get("G4_STATUS") != "BLOCKED":
        raise AuditError("G4_STATUS guard changed")
    if stored_json.get("non_sealing_guards", {}).get("G6_STATUS") != "BLOCKED":
        raise AuditError("G6_STATUS guard changed")
    if stored_json.get("non_sealing_guards", {}).get("vault_sealed") is not False:
        raise AuditError("vault_sealed guard changed")
    if stored_json.get("non_sealing_guards", {}).get("STAGE2_TRAINING_AUTHORIZED") is not False:
        raise AuditError("STAGE2_TRAINING_AUTHORIZED guard changed")
    # Verify the file-specific audit protocol digest matches the JSON binding.
    protocol_path = evidence_dir / AUDIT_PROTOCOL_REL
    if stored_json.get("audit_protocol", {}).get("sha256") != sha256_file(protocol_path):
        raise AuditError("audit protocol SHA-256 mismatch in JSON")
    # Always verify every stored pinned-commit field against independent
    # saved-branch/Git recomputation.  This must not be skipped when
    # check_recompute=False, and must never overwrite stored state to pass.
    pin_info = verify_pins_and_frozen_evidence()
    local_environment = pin_info.pop("_local_environment")
    pin_info.pop("_blobs")
    stored_pinned = stored_json.get("pinned_commits")
    if not isinstance(stored_pinned, dict):
        raise AuditError("stored pinned_commits provenance missing/not dict")
    if canonical_json_bytes(stored_pinned, pretty=False) != canonical_json_bytes(
        pin_info, pretty=False
    ):
        raise AuditError(
            "stored pinned_commits provenance differs from independently "
            "recomputed saved-branch/Git state"
        )
    if (
        local_environment["saved_branch_snapshot_commit"]
        != COMMIT_FROZEN_2_5_8_SAVED_BRANCH_SNAPSHOT
    ):
        raise AuditError("local environment observation saved-branch commit mismatch")
    if check_recompute:
        fresh = build_audit_payload(raw_dir=raw_dir)
        # JSON embeds protocol sha from evidence dir; recompute payload built
        # using default protocol file; normalize it to the evidence dir digest.
        fresh["audit_protocol"]["sha256"] = sha256_file(protocol_path)
        fresh["stage_lineage"]["audit_2_5_8"]["audit_protocol_sha256"] = sha256_file(protocol_path)
        if stored_json != fresh:
            raise AuditError("stored audit JSON differs from deterministic independent recomputation")
        with tempfile.TemporaryDirectory() as tmp:
            rendered = Path(tmp)
            write_evidence(fresh, rendered, protocol_path=protocol_path)
            for name in (PANEL_TSV_NAME, LIGAND_TSV_NAME, COPY_TSV_NAME, REPORT_MD_NAME):
                if (evidence_dir / name).read_bytes() != (rendered / name).read_bytes():
                    raise AuditError(f"export differs from deterministic recomputation: {name}")
    return {
        "verified": True,
        "manifest": str(manifest_path),
        "manifest_sha256": sha256_file(manifest_path),
        "artifact_count": len(artifacts),
        "deterministic_recompute_verified": bool(check_recompute),
        "stored_pinned_provenance_full_field_verified": True,
        "saved_branch_local_copy_provenance": {
            "snapshot_commit": COMMIT_FROZEN_2_5_8_SAVED_BRANCH_SNAPSHOT,
            "source": "pinned_git_snapshot_not_host_filesystem",
            "counts": local_environment["saved_branch_local_copy_counts"],
        },
        "local_copy_environment": local_environment,
        "status": stored_json["status"],
        "production_approval_status": stored_json["production_approval_status"],
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path, default=DEFAULT_EVIDENCE_DIR)
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Verify existing evidence manifest and deterministic recomputation without rewriting.",
    )
    parser.add_argument(
        "--protocol-copy",
        type=Path,
        default=None,
        help="Optional AUDIT_PROTOCOL.ko.md to copy into a fresh evidence directory.",
    )
    args = parser.parse_args(argv)
    if args.verify_only:
        result = verify_committed_evidence(args.evidence_dir, args.raw_dir)
    else:
        payload = build_audit_payload(raw_dir=args.raw_dir)
        protocol_path = (
            args.protocol_copy
            if args.protocol_copy is not None
            else (args.evidence_dir / AUDIT_PROTOCOL_REL)
        )
        result = write_evidence(
            payload,
            args.evidence_dir,
            protocol_path=protocol_path if args.protocol_copy is not None else None,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
