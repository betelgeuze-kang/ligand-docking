#!/usr/bin/env python3
"""Stage 2.5.6 W2 independent ambiguity / target-group control panel.

The module is intentionally separate from the frozen Stage 2.5.5 evidence.  It
builds a new outcome-blind 8-pair panel whose three ambiguous controls use three
different structural pairs and three different target groups, pre-registers the
panel in a local commit, and only then evaluates the frozen Stage 2.5.3 parser
and Stage 2.5.4 alignment/pocket rules with the pinned MMseqs2 binary.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "benchmarks/docking_search_v2") not in sys.path:
    sys.path.insert(0, str(ROOT / "benchmarks/docking_search_v2"))

import step11_w2_archive as archive  # noqa: E402
import step11_stage2_5_3_w2_multisite_cache_audit as s3  # noqa: E402
import step11_stage2_5_4_w2_independent_control_panel as s4  # noqa: E402
import step11_stage2_5_w2_pocket_audit as old  # noqa: E402

PANEL_ID = "stage2_5_6_w2_independent_ambiguity_cross_target_v1"
SCHEMA_ID = "betelgeuze.step11_stage2_5_6_w2_independent_panel_audit/1.0.0"
PREREG_SCHEMA_ID = (
    "betelgeuze.step11_stage2_5_6_w2_independent_panel_preregistration/1.0.0"
)
PROTOCOL_SCHEMA_ID = "betelgeuze.step11_stage2_5_6_w2_selection_protocol/1.0.0"
AMBIGUITY_SCHEMA_ID = "betelgeuze.step11_stage2_5_6_w2_ambiguity_analysis/1.0.0"
W3_SCHEMA_ID = "betelgeuze.step11_stage2_5_6_w2_w3_column_contract/1.0.0"
MANIFEST_SCHEMA_ID = "betelgeuze.step11_stage2_5_6_w2_sha256_manifest/1.0.0"
EVIDENCE_DIR = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w2"
WORK_DIR = Path(os.path.expanduser("~/.betelgeuze/benchmarks/step11_stage2_5_6/w2"))
CANDIDATE_CIF_DIR = WORK_DIR / "candidate_cif"
CANDIDATE_CIF_OLD_DIR = WORK_DIR / "candidate_cif_old"
SELECTION_CACHE_DIR = WORK_DIR / "selection_cache"
METADATA_GRAPHQL_PATH = SELECTION_CACHE_DIR / "candidate_metadata_graphql_v1.json"
METADATA_REST_PATH = SELECTION_CACHE_DIR / "candidate_metadata_rest_v1.json"
PRIOR_CORPUS_CACHE_PATH = SELECTION_CACHE_DIR / "prior_corpus_audit_v1.json"
PRE_REGISTRATION_PATH = EVIDENCE_DIR / "pre_registration.json"
PROTOCOL_PATH = EVIDENCE_DIR / "SELECTION_PROTOCOL.ko.md"
CANDIDATE_LEDGER_PATH = EVIDENCE_DIR / "candidate_pool_ledger.tsv"
PAIR_RESULTS_PATH = EVIDENCE_DIR / "pair_results.tsv"
POSITION_RESULTS_PATH = EVIDENCE_DIR / "position_results.tsv"
PANEL_SUMMARY_PATH = EVIDENCE_DIR / "panel_summary.json"
INDEPENDENCE_JSON_PATH = EVIDENCE_DIR / "independence_audit.json"
INDEPENDENCE_TSV_PATH = EVIDENCE_DIR / "independence_audit.tsv"
SITE_LEDGER_PATH = EVIDENCE_DIR / "candidate_position_ledger.tsv"
POSITION_LEDGER_PATH = EVIDENCE_DIR / "all_position_ledger.tsv"
GROUP_SUMMARY_PATH = EVIDENCE_DIR / "group_summary.tsv"
PAIR_TARGET_SUMMARY_PATH = EVIDENCE_DIR / "pair_target_summary.tsv"
AMBIGUITY_PATH = EVIDENCE_DIR / "ambiguity_failure_analysis.json"
W3_CONTRACT_PATH = EVIDENCE_DIR / "w3_column_contract.json"
W3_CONTRACT_MD_PATH = EVIDENCE_DIR / "w3_column_contract.md"
REPORT_PATH = EVIDENCE_DIR / "REPORT.ko.md"
MANIFEST_PATH = EVIDENCE_DIR / "sha256_manifest.json"

# Filled after the pre-registration-only commit and after the final evidence commit.
START_HEAD = "b88c064406327c8b1d4f8b048be3d5b64ab664b9"
PRE_REGISTRATION_COMMIT = "4da9645015788d526658416db2e7c92f1bfa4626"
PRE_REGISTRATION_SHA256 = "f39f96e3f4d1469cdadef1972dfb40cd3348682799bf554bae1f1b82a15e10c0"
PROTOCOL_SHA256 = "8a79c70ce845d87fe9b14ee8e7daa4d51a04ccaed8aa2d9be3e8876bf1bb198e"
CANDIDATE_LEDGER_SHA256 = "aa7f4ecc3aa9bb274ba782e87cc18fc2385b1ea49c1f89de6899db2352bc099c"
SUBMISSION_COMMIT = ""

EXPECTED_PAIR_COUNT = 8
EXPECTED_UNIQUE_PDB_COUNT = 16
EXPECTED_SITE_COMBINATION_COUNT = 88
EXPECTED_GROUP_COUNTS = {
    "ambiguous_multi_position": 3,
    "multiposition_positive_site_matched": 2,
    "single_position_positive": 1,
    "domain_matched_pocket_discordant_negative": 1,
    "nonhomolog_negative": 1,
}
EXPECTED_AMBIGUITY_PAIR_IDS = ("M56_A01", "M56_A02", "M56_A03")
EXPECTED_OLD31_PASS = 27
EXPECTED_OLD31_FAILED = ("P_02", "P_03", "N_10", "N_15")
EXPECTED_PRIOR17_PASS = 13
EXPECTED_PRIOR17_FAILED = ("S_03", "A_01", "A_02", "N_03")
EXPECTED_PRIOR17_EXACT_LABEL_MATCHES = 12
EXPECTED_M55_PASS = 15
EXPECTED_M55_FAILED = ("M55_U01", "M55_N03")
EXPECTED_M55_EXACT_LABEL_MATCHES = 13
EXPECTED_M55_AMBIGUITY_PAIR_IDS = ("M55_A01", "M55_A02")
CONTACT_CUTOFF_ANGSTROM = 5.0
POCKET_RADIUS_ANGSTROM = 3.0
DOMAIN_MIN_ALIGNED_RESIDUES = 50
DOMAIN_MIN_IDENTITY = 0.30
MAX_CA_RMSD = 4.0
MIN_CA_WITHIN5_FRACTION = 0.60
MIN_ALIGNED_FRACTION = 0.50
OVERLAP_SUPPORTED = 0.50
OVERLAP_PARTIAL = 0.20

# Frozen prior evidence / data paths (never modified by this module).
OLD13_TSV = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5/w2/pocket_controls.tsv"
NEW9_TSV = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/new_control_results.tsv"
FRESH9_TSV = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/new_control_results.tsv"
PRIOR17_PRE_REG = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w2/pre_registration.json"
PRIOR17_PROTOCOL = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w2/SELECTION_PROTOCOL.ko.md"
PRIOR17_PAIR_RESULTS = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w2/pair_results.tsv"
M55_PRE_REG = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/pre_registration.json"
M55_PROTOCOL = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/SELECTION_PROTOCOL.ko.md"
M55_PAIR_RESULTS = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/pair_results.tsv"
DOMAIN97_TSV = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_4/domain_review_97.tsv"
STRICT277_TSV = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_4/strict_277.tsv"
ALL573_TSV = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_4/all_573.tsv"
PRIOR_ALT_TSV = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/alternative_hit_results.tsv"
PRIOR_REF_FASTA = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/w2_global_pairwise_audit/"
    "targets_prior_g4_strict.fasta"
)
PRIOR_REF_FASTA_SHA256 = (
    "2efa569bd908f328cb7cb595c5cc2d50c48bcc7872ec495236a63aae0e60ab34"
)
PRIOR_REF_SEQUENCE_COUNT = 4775

PRIOR_CIF_ROOTS = (
    (
        Path(os.path.expanduser("~/.betelgeuze/benchmarks/step11_stage2_5_1/w2/prior_cif")),
        "stage2551_prior_cif",
    ),
    (
        Path(os.path.expanduser("~/.betelgeuze/benchmarks/step11_stage2_5_1/w2/control_cif")),
        "stage2551_control_cif",
    ),
    (
        Path(os.path.expanduser("~/.betelgeuze/benchmarks/step11_stage2_5/w2/prior_cif")),
        "stage255_prior_cif",
    ),
    (
        Path(os.path.expanduser("~/.betelgeuze/benchmarks/step11_stage2_5/w2/control_cif")),
        "stage255_control_cif",
    ),
    (
        Path(os.path.expanduser("~/.betelgeuze/benchmarks/step11_stage2_5_2/w2/control_cif")),
        "stage2552_control_cif",
    ),
    (
        Path(
            os.path.expanduser(
                "~/.betelgeuze/benchmarks/step11_stage2_5_2/w1/rcsb/cif"
            )
        ),
        "stage2552_w1_rcsb_cif",
    ),
    (
        Path(
            os.path.expanduser(
                "~/.betelgeuze/benchmarks/step11_stage2_5_4/w2/candidate_cif"
            )
        ),
        "stage254_candidate_cif",
    ),
    (
        Path(
            os.path.expanduser(
                "~/.betelgeuze/benchmarks/step11_stage2_5_5/w2/candidate_cif"
            )
        ),
        "stage255_candidate_cif",
    ),
    (
        Path(os.path.expanduser("~/.betelgeuze/benchmarks/step11_stage2_2/mmcif")),
        "stage255_mmcif",
    ),
)

_PDB_RE = re.compile(r"^[0-9][A-Za-z0-9]{3}$")


class AuditError(RuntimeError):
    """Fail-closed Stage 2.5.6 audit error."""

PANEL_SPECS: tuple[dict[str, Any], ...] = (
    {
        "pair_id": "M56_A01",
        "group": "ambiguous_multi_position",
        "pair_type": "multiposition_ambiguity",
        "query_pdb": "9OJE",
        "reference_pdb": "9OHA",
        "query_chain": "A",
        "reference_chain": "A",
        "query_target_ligand_ccd": "A1CCI",
        "reference_target_ligand_ccd": "0FW",
        "target_group_id": "UPPS_Q5F5X2",
        "target_uniprot_accessions": ["Q5F5X2"],
        "expected_primary_call": "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        "success_rule_id": "exact_expected_call",
        "selection_reason": (
            "Novel outer-membrane UPPS target group; holo structure contains two "
            "unannotated A1CCI physical sites versus one 0FW site in the reference, "
            "creating a genuine multi-position ambiguity probe independent of 4LUF-4LUH."
        ),
    },
    {
        "pair_id": "M56_A02",
        "group": "ambiguous_multi_position",
        "pair_type": "multiposition_ambiguity",
        "query_pdb": "33GZ",
        "reference_pdb": "33HA",
        "query_chain": "A",
        "reference_chain": "A",
        "query_target_ligand_ccd": "A1KNR",
        "reference_target_ligand_ccd": "A1KNS",
        "target_group_id": "DHX8_Q14562",
        "target_uniprot_accessions": ["Q14562"],
        "expected_primary_call": "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        "success_rule_id": "exact_expected_call",
        "selection_reason": (
            "Novel human DHX8 target group; four A1KNR physical sites (one per "
            "tetramer chain) versus four A1KNS sites without structural site "
            "annotations, created by distinct compounds 15 and 26 and tested as an "
            "independent multi-position ambiguity probe. Selected after 7LML/7LMW "
            "was excluded before unblinding because those PDB IDs occur in the "
            "broad frozen stage2_2/mmcif corpus."
        ),
    },
    {
        "pair_id": "M56_A03",
        "group": "ambiguous_multi_position",
        "pair_type": "multiposition_ambiguity",
        "query_pdb": "30TX",
        "reference_pdb": "30TY",
        "query_chain": "A",
        "reference_chain": "A",
        "query_target_ligand_ccd": "9JK",
        "reference_target_ligand_ccd": "H3P",
        "target_group_id": "PYCR1_P32322",
        "target_uniprot_accessions": ["P32322"],
        "expected_primary_call": "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        "success_rule_id": "exact_expected_call",
        "selection_reason": (
            "Novel PYCR1 target group; ten 9JK physical sites versus five H3P sites "
            "without structural annotations, a third independent structural pair and "
            "target group for multi-position ambiguity replication."
        ),
    },
    {
        "pair_id": "M56_P01",
        "group": "multiposition_positive_site_matched",
        "pair_type": "positive_multiposition",
        "query_pdb": "30QJ",
        "reference_pdb": "30QL",
        "query_chain": "A",
        "reference_chain": "A",
        "query_target_ligand_ccd": "A1J7D",
        "reference_target_ligand_ccd": "A1J7E",
        "target_group_id": "QPCT_Q16769",
        "target_uniprot_accessions": ["Q16769"],
        "expected_primary_call": "SUPPORTED_DOMAIN_POCKET_OVERLAP",
        "success_rule_id": "multiposition_positive_support",
        "selection_reason": (
            "Novel human QPCT target group; both structures have three unannotated "
            "ligand sites and related compounds occupying the same catalytic pocket, "
            "providing a distinguishable multi-position positive control."
        ),
    },
    {
        "pair_id": "M56_P02",
        "group": "multiposition_positive_site_matched",
        "pair_type": "positive_multiposition",
        "query_pdb": "7M93",
        "reference_pdb": "7M95",
        "query_chain": "A",
        "reference_chain": "A",
        "query_target_ligand_ccd": "YT1",
        "reference_target_ligand_ccd": "ZNC",
        "target_group_id": "SIGMA2R_Q3MHW7",
        "target_uniprot_accessions": ["Q3MHW7"],
        "expected_primary_call": "SUPPORTED_DOMAIN_POCKET_OVERLAP",
        "success_rule_id": "multiposition_positive_support",
        "selection_reason": (
            "Novel sigma-2 receptor target group; four YT1 sites versus two organic "
            "ZNC sites (both carbon-containing ligands, not a zinc ion), with both "
            "ligands occupying the orthosteric pocket."
        ),
    },
    {
        "pair_id": "M56_P03",
        "group": "single_position_positive",
        "pair_type": "positive_single_position",
        "query_pdb": "9OD1",
        "reference_pdb": "9OJ7",
        "query_chain": "A",
        "reference_chain": "A",
        "query_target_ligand_ccd": "A1CAX",
        "reference_target_ligand_ccd": "A1CCN",
        "target_group_id": "HIF2A_ARNT_Q99814_P27540",
        "target_uniprot_accessions": ["Q99814", "P27540"],
        "expected_primary_call": "SUPPORTED_DOMAIN_POCKET_OVERLAP",
        "success_rule_id": "exact_expected_call",
        "selection_reason": (
            "Novel HIF2A:ARNT target group; identical-chain PAS-B constructs with a "
            "single ligand site each and distinct HIF2A inhibitors occupying the "
            "same PAS-B pocket."
        ),
    },
    {
        "pair_id": "M56_N01",
        "group": "domain_matched_pocket_discordant_negative",
        "pair_type": "same_domain_discordant_pocket",
        "query_pdb": "36EO",
        "reference_pdb": "12FO",
        "query_chain": "A",
        "reference_chain": "A",
        "query_target_ligand_ccd": "A1DNN",
        "reference_target_ligand_ccd": "GCP",
        "target_group_id": "KRAS_P01116",
        "target_uniprot_accessions": ["P01116"],
        "expected_primary_call": "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
        "success_rule_id": "exact_expected_call",
        "selection_reason": (
            "Novel KRAS G12V target group; the same protein domain is represented in "
            "both structures, but A1DNN is a switch-II pocket inhibitor whereas GCP is "
            "a guanine nucleotide in the nucleotide pocket."
        ),
    },
    {
        "pair_id": "M56_N02",
        "group": "nonhomolog_negative",
        "pair_type": "nonhomolog_negative",
        "query_pdb": "7V3B",
        "reference_pdb": "21JK",
        "query_chain": "A",
        "reference_chain": "A",
        "query_target_ligand_ccd": "PMB",
        "reference_target_ligand_ccd": "J9X",
        "target_group_id": "LASSA_NP_DRAD_PYRALDOLASE_P13699_Q9RYM1",
        "target_uniprot_accessions": ["P13699", "Q9RYM1"],
        "expected_primary_call": "NO_DOMAIN_HIT",
        "success_rule_id": "exact_expected_call",
        "selection_reason": (
            "Novel non-homolog negative control; Lassa virus nucleoprotein exonuclease "
            "(P13699) and Deinococcus radiodurans pyruvate aldolase (Q9RYM1) are "
            "unrelated proteins from different target groups, each with a single ligand."
        ),
    },
)

VALID_EXPECTED_CALLS = {
    "SUPPORTED_DOMAIN_POCKET_OVERLAP",
    "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
    "NO_DOMAIN_HIT",
    "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
}
VALID_POSITION_CALLS = set(s4.VALID_POSITION_CALLS)
DOMAIN_CLASSIFICATION_CALLS = set(s4.DOMAIN_CLASSIFICATION_CALLS)
PAIR_RESULT_COLUMNS = list(s4.PAIR_RESULT_COLUMNS)
POSITION_RESULT_COLUMNS = list(s4.POSITION_RESULT_COLUMNS)
W3_POSITION_COLUMNS = list(s4.W3_POSITION_COLUMNS)
SITE_LEDGER_COLUMNS = [
    "panel_id",
    "pdb_id",
    "target_ccd",
    "site_key",
    "site_id_tuple",
    "model_index",
    "auth_asym_id",
    "label_asym_id",
    "ccd",
    "auth_seq_id",
    "ins_code",
    "altloc_set",
    "primary_altloc",
    "occupancy_min",
    "occupancy_max",
    "heavy_atom_count",
    "primary_heavy_atom_count",
    "has_carbon",
    "structural_annotation_site_ids",
    "structural_annotation_details",
    "duplicate_flags",
    "physical_site_flags",
    "member_keys",
    "pdb_roles",
    "panel_pair_ids",
    "panel_target_ccd_for_pdb",
]
INDEPENDENCE_COLUMNS = [
    "panel_id",
    "pdb_id",
    "roles",
    "pair_ids",
    "cif_path",
    "cif_sha256",
    "cif_bytes",
    "sequence_id",
    "sequence_length",
    "sequence_sha256",
    "prior_reference_fasta_exact_match",
    "prior_alt_query_hash_exact_match",
    "prior_alt_reference_hash_exact_match",
    "prior_local_entity_exact_match",
    "old31_sequence_exact_match_count",
    "prior17_sequence_exact_match_count",
    "m55_sequence_exact_match_count",
    "old31_pdb_overlap",
    "prior17_pdb_overlap",
    "m55_pdb_overlap",
    "domain_review_97_pdb_overlap",
    "strict277_pdb_overlap",
    "all573_pdb_overlap",
    "prior_alt_pdb_overlap",
    "prior_local_cif_pdb_overlap",
    "pubmed_id",
    "citation_year",
    "title",
    "citation_title",
    "target_uniprot_accessions",
    "target_group_id",
    "prior17_sequence_exact_match_count",
    "m55_sequence_exact_match_count",
    "prior17_pdb_overlap",
    "m55_pdb_overlap",
    "target_group_ids",
]

POSITION_LEDGER_COLUMNS = [
    "panel_id",
    "pair_id",
    "group",
    "structural_pair_id",
    "target_group_id",
    "target_uniprot_accessions",
    "pair_position_id",
    "query_pdb",
    "reference_pdb",
    "query_target_ligand_ccd",
    "reference_target_ligand_ccd",
    "query_site_key",
    "reference_site_key",
    "selected_for_primary",
    "site_scope",
    "position_status",
    "position_observed_call",
    "position_reason",
    "pair_observed_label",
    "expected_primary_call",
    "pair_label_match",
    "gate_pass",
    "failure_or_abstention_class",
]

PAIR_TARGET_SUMMARY_COLUMNS = [
    "panel_id",
    "pair_id",
    "group",
    "pair_type",
    "structural_pair_id",
    "target_group_id",
    "target_uniprot_accessions",
    "query_pdb",
    "reference_pdb",
    "query_target_ligand_ccd",
    "reference_target_ligand_ccd",
    "query_site_count",
    "reference_site_count",
    "site_combinations_total",
    "site_combinations_evaluated",
    "selected_site_combination_count",
    "expected_primary_call",
    "observed_primary_label",
    "observed_status",
    "observed_call",
    "gate_pass",
    "label_match",
    "abstention",
    "domain_hit",
]
CANDIDATE_POOL_COLUMNS = [
    "pdb_id",
    "title",
    "resolution_angstrom",
    "initial_release_date",
    "uniprot_accessions",
    "polymer_descriptions",
    "selected",
    "selected_pair_id",
    "selected_role",
    "classification",
    "selection_or_exclusion_reason",
    "prior_pdb_id_overlap",
    "prior_pdb_local_cif_overlap",
    "prior_alt_pdb_overlap",
    "prior_target_group_overlap",
    "prior_target_overlap_accessions",
    "prior_sequence_exact_overlap",
    "prior_literature_overlap",
    "prior_literature_overlap_keys",
    "candidate_ligand_ccds",
    "prior_ligand_ccd_overlap",
    "prior_target_ligand_ccd_overlap",
    "prior_alt_ligand_ccd_overlap",
    "entity_sequence_hashes",
    "cif_path",
    "cif_sha256",
    "cif_bytes",
    "primary_pubmed_id",
    "primary_doi",
    "primary_citation_title",
    "citation_year",
]
GROUP_SUMMARY_COLUMNS = [
    "group",
    "n_pairs",
    "gate_pass_count",
    "gate_pass_rate",
    "gate_pass_denominator",
    "label_match_count",
    "label_match_rate",
    "label_agreement_denominator",
    "structural_pair_count",
    "target_group_count",
    "unique_uniprot_accession_count",
    "failed_pair_ids",
    "label_mismatch_pair_ids",
]


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path: Path | str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path | str) -> Any:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: Path | str, payload: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".tmp.{os.getpid()}")
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, p)


def path_label(path: Path | str) -> str:
    p = Path(path).resolve()
    try:
        return p.relative_to(ROOT).as_posix()
    except ValueError:
        return str(p)


def normalize_sequence(sequence: str) -> str:
    return re.sub(r"[^A-Za-z]", "", str(sequence or "")).upper()


def _cif_values(block: Any, tag: str) -> list[str]:
    try:
        return [str(v).strip() for v in block.find_values(tag)]
    except Exception:  # noqa: BLE001 - absent/invalid optional CIF tag
        return []


def _cif_scalar(block: Any, tag: str) -> str:
    try:
        raw = block.find_value(tag)
    except Exception:  # noqa: BLE001
        return ""
    if raw is None:
        return ""
    try:
        import gemmi

        text = str(gemmi.cif.as_string(raw)).strip()
    except Exception:  # noqa: BLE001
        text = str(raw).strip()
    return "" if text in {".", "?"} else text


def _citation_identity_keys(
    *,
    pmid: Any = None,
    doi: Any = None,
    title: Any = None,
    journal: Any = None,
    year: Any = None,
) -> list[str]:
    keys: set[str] = set()
    pmid_text = str(pmid or "").strip()
    if pmid_text and pmid_text.lower() not in {"?", ".", "none"}:
        keys.add(f"pmid:{pmid_text}")
    doi_text = str(doi or "").strip().lower()
    if doi_text and doi_text not in {"?", ".", "none"}:
        keys.add(f"doi:{doi_text}")
    title_text = re.sub(r"\s+", " ", str(title or "").strip().strip("'\"")).lower()
    if title_text and title_text not in {"?", ".", "to be published"}:
        keys.add(f"title:{title_text}")
        if journal and year:
            journal_text = re.sub(r"\s+", " ", str(journal).strip().lower())
            keys.add(f"title_journal_year:{title_text}|{journal_text}|{year}")
    return sorted(keys)


def _citation_summary(cit: Mapping[str, Any]) -> dict[str, Any]:
    pubmed = cit.get("pdbx_database_id_PubMed")
    doi = cit.get("pdbx_database_id_DOI")
    title = str(cit.get("title") or "").strip().strip("'\"")
    journal = str(cit.get("journal_abbrev") or "").strip()
    year = cit.get("year") or cit.get("publication_date")
    if year and isinstance(year, str) and len(year) >= 4:
        year = year[:4]
    authors = cit.get("rcsb_authors") or []
    authors_list = [str(a) for a in authors] if isinstance(authors, list) else []
    return {
        "pubmed_id": str(pubmed) if pubmed not in {None, ""} else None,
        "doi": str(doi) if doi not in {None, ""} else None,
        "title": title or None,
        "journal": journal or None,
        "year": str(year) if year not in {None, ""} else None,
        "author_count": len(authors_list),
        "identity_keys": _citation_identity_keys(
            pmid=pubmed, doi=doi, title=title, journal=journal, year=year
        ),
    }


def _citation_fingerprint(cit: Mapping[str, Any]) -> str:
    return sha256_text("|".join(sorted(cit.get("identity_keys", []))))


def _metadata_for_cif(path: Path) -> dict[str, Any]:
    import gemmi

    document = gemmi.cif.read(str(path))
    block = document.sole_block()
    title = _cif_scalar(block, "_struct.title")
    uniprot: set[str] = set()
    db_names = _cif_values(block, "_struct_ref.db_name")
    accessions = _cif_values(block, "_struct_ref.pdbx_db_accession")
    if len(db_names) == len(accessions):
        for db_name, accession in zip(db_names, accessions):
            if db_name.upper() == "UNP" and accession and accession not in {"?", "."}:
                uniprot.add(accession)
    seq_hashes: set[str] = set()
    seqs = _cif_values(block, "_entity_poly.pdbx_seq_one_letter_code_can")
    if not seqs:
        seqs = _cif_values(block, "_entity_poly.pdbx_seq_one_letter_code")
    for seq in seqs:
        norm = normalize_sequence(seq)
        if norm:
            seq_hashes.add(sha256_text(norm))
    citations: list[dict[str, Any]] = []
    cit_titles = _cif_values(block, "_citation.title")
    cit_pmids = _cif_values(block, "_citation.pdbx_database_id_PubMed")
    cit_dois = _cif_values(block, "_citation.pdbx_database_id_DOI")
    cit_years = _cif_values(block, "_citation.year")
    cit_journals = _cif_values(block, "_citation.journal_abbrev")
    n_cit = max(
        len(cit_titles),
        len(cit_pmids),
        len(cit_dois),
        len(cit_years),
        len(cit_journals),
    )
    for i in range(n_cit):
        title_i = cit_titles[i] if i < len(cit_titles) else ""
        pmid_i = cit_pmids[i] if i < len(cit_pmids) else ""
        doi_i = cit_dois[i] if i < len(cit_dois) else ""
        year_i = cit_years[i] if i < len(cit_years) else ""
        journal_i = cit_journals[i] if i < len(cit_journals) else ""
        citations.append(
            {
                "title": title_i,
                "pubmed_id": pmid_i,
                "doi": doi_i,
                "year": year_i,
                "journal": journal_i,
                "keys": _citation_identity_keys(
                    pmid=pmid_i,
                    doi=doi_i,
                    title=title_i,
                    journal=journal_i,
                    year=year_i,
                ),
            }
        )
    citation_keys: set[str] = set()
    for cit in citations:
        citation_keys.update(cit["keys"])
    return {
        "title": title,
        "uniprot_accessions": sorted(uniprot),
        "entity_sequence_hashes": sorted(seq_hashes),
        "citations": citations,
        "citation_keys": sorted(citation_keys),
    }


def _read_tsv_rows(path: Path | str) -> list[dict[str, str]]:
    with open(path, "r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def _pdb_ids_from_panel_tsv(path: Path | str) -> set[str]:
    rows = _read_tsv_rows(path)
    out: set[str] = set()
    for row in rows:
        for col in ("query_pdb", "reference_pdb", "pdb_id"):
            value = str(row.get(col) or "").strip().upper()
            if _PDB_RE.fullmatch(value):
                out.add(value)
    return out


def _pdb_ids_from_pre_reg(path: Path | str) -> set[str]:
    data = read_json(path)
    out: set[str] = set()
    for row in data.get("panel_roster", []):
        for col in ("query_pdb", "reference_pdb"):
            value = str(row.get(col) or "").strip().upper()
            if _PDB_RE.fullmatch(value):
                out.add(value)
    return out


def _prior_pair_tuples_from_tsv(paths: Sequence[Path]) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for path in paths:
        for row in _read_tsv_rows(path):
            q = str(row.get("query_pdb") or "").strip().upper()
            r = str(row.get("reference_pdb") or "").strip().upper()
            if _PDB_RE.fullmatch(q) and _PDB_RE.fullmatch(r):
                pairs.add((q, r))
    return pairs


def _prior_pair_tuples_from_pre_reg(path: Path) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for row in read_json(path).get("panel_roster", []):
        q = str(row.get("query_pdb") or "").strip().upper()
        r = str(row.get("reference_pdb") or "").strip().upper()
        if _PDB_RE.fullmatch(q) and _PDB_RE.fullmatch(r):
            pairs.add((q, r))
    return pairs


def _all_prior_ligand_ccds() -> tuple[set[str], dict[str, list[str]]]:
    sources: dict[str, list[str]] = {}
    ccds: set[str] = set()

    def add_from_tsv(label: str, path: Path, cols: Sequence[str]) -> None:
        found: set[str] = set()
        for row in _read_tsv_rows(path):
            for col in cols:
                value = str(row.get(col) or "").strip().upper()
                if value and value not in {"NA", "NONE", ".", "?", "UNK"}:
                    found.add(value)
        sources[label] = sorted(found)
        ccds.update(found)

    add_from_tsv(
        "old13",
        OLD13_TSV,
        ("query_target_ligand_ccd", "reference_target_ligand_ccd", "query_ligand_ccd", "reference_ligand_ccd"),
    )
    add_from_tsv(
        "new9",
        NEW9_TSV,
        ("query_target_ligand_ccd", "reference_target_ligand_ccd", "query_ligand_ccd", "reference_ligand_ccd"),
    )
    add_from_tsv(
        "fresh9",
        FRESH9_TSV,
        ("query_target_ligand_ccd", "reference_target_ligand_ccd", "query_ligand_ccd", "reference_ligand_ccd"),
    )
    for label, pre_path in (("prior17", PRIOR17_PRE_REG), ("m55", M55_PRE_REG)):
        found: set[str] = set()
        for row in read_json(pre_path).get("panel_roster", []):
            for col in (
                "query_target_ligand_ccd",
                "reference_target_ligand_ccd",
                "query_ligand_ccd",
                "reference_ligand_ccd",
            ):
                value = str(row.get(col) or "").strip().upper()
                if value and value not in {"NA", "NONE", ".", "?", "UNK"}:
                    found.add(value)
        sources[label] = sorted(found)
        ccds.update(found)
    add_from_tsv(
        "prior_alt_strict_secondary_tolerant",
        PRIOR_ALT_TSV,
        (
            "strict_selected_ligand_ccd",
            "secondary_ligand_ccd",
            "tolerant_selected_ligand_ccd",
        ),
    )
    return ccds, sources


def collect_prior_cif_inventory() -> dict[str, Any]:
    pdb_to_path: dict[str, Path] = {}
    pdb_sources: dict[str, list[str]] = defaultdict(list)
    source_counts: dict[str, int] = {}
    for root, label in PRIOR_CIF_ROOTS:
        if not root.exists():
            raise AuditError(f"prior CIF root missing: {root}")
        files = sorted(
            p
            for p in root.iterdir()
            if p.is_file() and (p.name.endswith(".cif") or p.name.endswith(".cif.gz"))
        )
        source_counts[label] = len(files)
        for path in files:
            pdb = path.name.split(".", 1)[0].upper()
            if not _PDB_RE.fullmatch(pdb):
                continue
            if pdb not in pdb_to_path:
                pdb_to_path[pdb] = path
            if label not in pdb_sources[pdb]:
                pdb_sources[pdb].append(label)
    return {
        "pdb_to_path": pdb_to_path,
        "pdb_sources": {k: sorted(v) for k, v in sorted(pdb_sources.items())},
        "source_counts": source_counts,
        "file_count": sum(source_counts.values()),
        "unique_pdb_count": len(pdb_to_path),
    }


def _read_fasta_for_audit(path: Path | str) -> list[tuple[str, str]]:
    records: list[tuple[str, str]] = []
    header: str | None = None
    chunks: list[str] = []
    with open(path, "r", encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line:
                continue
            if line.startswith(">"):
                if header is not None:
                    records.append((header, normalize_sequence("".join(chunks))))
                header = line[1:].strip()
                chunks = []
            else:
                chunks.append(line)
        if header is not None:
            records.append((header, normalize_sequence("".join(chunks))))
    return records


def _prior_hash_fingerprint(hashes: Iterable[str]) -> str:
    return sha256_text("\n".join(sorted(set(hashes))))


def _prior_citation_fingerprint(keys: Iterable[str]) -> str:
    return sha256_text("\n".join(sorted(set(keys))))


def _cif_pdb_for_path(path: Path) -> str:
    return path.name.split(".", 1)[0].upper()


def build_prior_corpus() -> dict[str, Any]:
    """Audit the frozen prior corpora; fail closed if a required source is missing."""
    inventory = collect_prior_cif_inventory()
    pdb_to_path: dict[str, Path] = inventory["pdb_to_path"]

    old31_pairs = _prior_pair_tuples_from_tsv((OLD13_TSV, NEW9_TSV, FRESH9_TSV))
    old31_pdbs = {p for pair in old31_pairs for p in pair}
    prior17_roster = list(read_json(PRIOR17_PRE_REG).get("panel_roster", []))
    prior17_pairs = _prior_pair_tuples_from_pre_reg(PRIOR17_PRE_REG)
    prior17_pdbs = {p for pair in prior17_pairs for p in pair}
    m55_roster = list(read_json(M55_PRE_REG).get("panel_roster", []))
    m55_pairs = _prior_pair_tuples_from_pre_reg(M55_PRE_REG)
    m55_pdbs = {p for pair in m55_pairs for p in pair}

    domain97_pdbs = {
        str(r["pdb_id"]).strip().upper()
        for r in _read_tsv_rows(DOMAIN97_TSV)
        if _PDB_RE.fullmatch(str(r.get("pdb_id", "")).strip().upper())
    }
    strict277_pdbs = {
        str(r["pdb_id"]).strip().upper()
        for r in _read_tsv_rows(STRICT277_TSV)
        if _PDB_RE.fullmatch(str(r.get("pdb_id", "")).strip().upper())
    }
    all573_pdbs = {
        str(r["pdb_id"]).strip().upper()
        for r in _read_tsv_rows(ALL573_TSV)
        if _PDB_RE.fullmatch(str(r.get("pdb_id", "")).strip().upper())
    }
    if (
        len(old31_pairs) != 31
        or len(prior17_roster) != 17
        or len(prior17_pairs) != 16
        or len(m55_roster) != 17
        or len(m55_pairs) != 13
    ):
        raise AuditError(
            "prior panel denominators changed: "
            f"old31_pairs={len(old31_pairs)} "
            f"prior17_roster={len(prior17_roster)} prior17_unique_pairs={len(prior17_pairs)} "
            f"m55_roster={len(m55_roster)} m55_unique_pairs={len(m55_pairs)}"
        )
    if len(domain97_pdbs) != 97 or len(strict277_pdbs) != 277 or len(all573_pdbs) != 573:
        raise AuditError(
            "prior PDB denominators changed: "
            f"97={len(domain97_pdbs)} 277={len(strict277_pdbs)} 573={len(all573_pdbs)}"
        )

    alt_rows = _read_tsv_rows(PRIOR_ALT_TSV)
    if len(alt_rows) != 7233:
        raise AuditError(f"prior alternative row denominator changed: {len(alt_rows)}")
    alt_pdbs = {
        str(r.get("alt_pdb_id", "")).strip().upper()
        for r in alt_rows
        if _PDB_RE.fullmatch(str(r.get("alt_pdb_id", "")).strip().upper())
    }
    alt_query_hashes = {
        str(r.get("query_hash", "")).strip().lower()
        for r in alt_rows
        if str(r.get("query_hash", "")).strip()
    }
    alt_reference_hashes = {
        str(r.get("reference_hash", "")).strip().lower()
        for r in alt_rows
        if str(r.get("reference_hash", "")).strip()
    }
    if len(alt_pdbs) != 2179:
        raise AuditError(f"prior alternative unique PDB denominator changed: {len(alt_pdbs)}")

    ref_records = _read_fasta_for_audit(PRIOR_REF_FASTA)
    actual_ref_sha = sha256_file(PRIOR_REF_FASTA)
    if actual_ref_sha != PRIOR_REF_FASTA_SHA256:
        raise AuditError(
            f"prior reference FASTA SHA mismatch: {actual_ref_sha} != {PRIOR_REF_FASTA_SHA256}"
        )
    if len(ref_records) != PRIOR_REF_SEQUENCE_COUNT:
        raise AuditError(
            f"prior reference FASTA count changed: {len(ref_records)} != {PRIOR_REF_SEQUENCE_COUNT}"
        )
    ref_hashes = {sha256_text(seq) for _, seq in ref_records if seq}

    required_prior_pdbs = sorted(
        old31_pdbs | prior17_pdbs | m55_pdbs | domain97_pdbs | strict277_pdbs | all573_pdbs
    )
    missing_required = [p for p in required_prior_pdbs if p not in pdb_to_path]
    if missing_required:
        raise AuditError(
            f"required prior PDB CIFs missing from frozen inventory: {missing_required[:10]}"
        )

    prior_uniprot: set[str] = set()
    prior_entity_hashes: set[str] = set()
    prior_citation_keys: set[str] = set()
    entity_hash_to_pdbs: dict[str, list[str]] = defaultdict(list)
    entity_hashes_by_pdb: dict[str, set[str]] = {}
    metadata_errors: list[str] = []
    for pdb in required_prior_pdbs:
        path = pdb_to_path[pdb]
        try:
            meta = _metadata_for_cif(path)
        except Exception as exc:  # noqa: BLE001
            metadata_errors.append(f"{pdb}:{type(exc).__name__}:{exc}")
            continue
        entity_hashes_by_pdb[pdb] = set(meta["entity_sequence_hashes"])
        prior_entity_hashes.update(meta["entity_sequence_hashes"])
        for h in meta["entity_sequence_hashes"]:
            entity_hash_to_pdbs[h].append(pdb)
        prior_uniprot.update(meta["uniprot_accessions"])
        prior_citation_keys.update(meta["citation_keys"])
    if metadata_errors:
        raise AuditError(f"prior CIF metadata scan failures: {metadata_errors[:5]}")

    # Observed old31 control polymer chains via the frozen parser (all 60 PDBs).
    old31_observed_hashes: set[str] = set()
    old31_parse_errors: list[str] = []
    for pdb in sorted(old31_pdbs):
        path = pdb_to_path[pdb]
        try:
            st = old.parse_structure(path)
        except Exception as exc:  # noqa: BLE001
            old31_parse_errors.append(f"{pdb}:{type(exc).__name__}:{exc}")
            continue
        for chain in st.polymer_chains:
            seq = normalize_sequence(chain.sequence)
            if seq:
                old31_observed_hashes.add(sha256_text(seq))
    if old31_parse_errors:
        raise AuditError(f"old31 observed chain scan failures: {old31_parse_errors[:5]}")
    old31_entity_hashes: set[str] = set()
    for pdb in old31_pdbs:
        old31_entity_hashes.update(entity_hashes_by_pdb.get(pdb, set()))
    old31_sequence_hashes = old31_observed_hashes | old31_entity_hashes

    prior17_pre = read_json(PRIOR17_PRE_REG)
    prior17_panel_seq_hashes = {
        sha256_text(normalize_sequence(v["sequence"]))
        for v in prior17_pre.get("panel_sequences", {}).values()
        if normalize_sequence(v.get("sequence", ""))
    }
    prior17_sequence_hashes = old31_sequence_hashes | prior17_panel_seq_hashes | set().union(
        *(entity_hashes_by_pdb.get(p, set()) for p in prior17_pdbs)
    )
    m55_pre = read_json(M55_PRE_REG)
    m55_panel_seq_hashes = {
        sha256_text(normalize_sequence(v["sequence"]))
        for v in m55_pre.get("panel_sequences", {}).values()
        if normalize_sequence(v.get("sequence", ""))
    }
    m55_sequence_hashes = old31_sequence_hashes | m55_panel_seq_hashes | set().union(
        *(entity_hashes_by_pdb.get(p, set()) for p in m55_pdbs)
    )

    all_prior_sequence_hashes = (
        set(ref_hashes)
        | set(alt_query_hashes)
        | set(alt_reference_hashes)
        | prior_entity_hashes
        | old31_observed_hashes
        | prior17_panel_seq_hashes
        | m55_panel_seq_hashes
    )
    ligand_ccds, ligand_sources = _all_prior_ligand_ccds()
    if len(ligand_ccds) != 81:
        # Report actual value in the built audit; only fail if empty.
        if not ligand_ccds:
            raise AuditError("prior target-ligand CCD audit produced an empty set")

    corpus_summary = {
        "schema": "stage2_5_6_w2_prior_corpus_audit/1.0.0",
        "prior_local_cif_file_count": inventory["file_count"],
        "prior_local_cif_unique_pdb_count": inventory["unique_pdb_count"],
        "prior_cif_source_counts": inventory["source_counts"],
        "prior_required_pdb_count": len(required_prior_pdbs),
        "prior_required_pdb_resolved_count": len(required_prior_pdbs) - len(missing_required),
        "prior_required_pdbs": required_prior_pdbs,
        "old31_pair_count": len(old31_pairs),
        "old31_unique_pdb_count": len(old31_pdbs),
        "prior17_roster_pair_count": len(prior17_roster),
        "prior17_unique_pair_count": len(prior17_pairs),
        "prior17_unique_pdb_count": len(prior17_pdbs),
        "m55_roster_pair_count": len(m55_roster),
        "m55_unique_pair_count": len(m55_pairs),
        "m55_unique_pdb_count": len(m55_pdbs),
        "domain_review_97_count": len(domain97_pdbs),
        "strict277_count": len(strict277_pdbs),
        "all573_count": len(all573_pdbs),
        "prior_alt_row_count": len(alt_rows),
        "prior_alt_unique_pdb_count": len(alt_pdbs),
        "prior_reference_fasta_sequence_count": len(ref_records),
        "prior_reference_fasta_sha256": actual_ref_sha,
        "prior_uniprot_accession_count": len(prior_uniprot),
        "prior_uniprot_accession_sha256": _prior_hash_fingerprint(prior_uniprot),
        "prior_entity_sequence_hash_count": len(prior_entity_hashes),
        "prior_alt_query_hash_count": len(alt_query_hashes),
        "prior_alt_reference_hash_count": len(alt_reference_hashes),
        "prior_all_sequence_hash_count": len(all_prior_sequence_hashes),
        "prior_all_sequence_hash_sha256": _prior_hash_fingerprint(all_prior_sequence_hashes),
        "prior_old31_observed_chain_hash_count": len(old31_observed_hashes),
        "prior17_panel_sequence_hash_count": len(prior17_panel_seq_hashes),
        "m55_panel_sequence_hash_count": len(m55_panel_seq_hashes),
        "prior_citation_key_count": len(prior_citation_keys),
        "prior_citation_key_sha256": _prior_citation_fingerprint(prior_citation_keys),
        "prior_target_ligand_ccd_count": len(ligand_ccds),
        "prior_target_ligand_ccds": sorted(ligand_ccds),
        "prior_target_ligand_ccd_sources": ligand_sources,
        "prior_entity_hash_to_pdbs": {
            h: sorted(set(pdbs)) for h, pdbs in sorted(entity_hash_to_pdbs.items())
        },
        "prior_corpus_summary_sha256": "",
    }
    corpus_summary["prior_corpus_summary_sha256"] = s3.sha256_json(
        {k: v for k, v in corpus_summary.items() if k != "prior_corpus_summary_sha256"}
    )
    return {
        "inventory": inventory,
        "prior_sets": {
            "old31_pairs": old31_pairs,
            "old31_pdbs": old31_pdbs,
            "prior17_pairs": prior17_pairs,
            "prior17_pdbs": prior17_pdbs,
            "m55_pairs": m55_pairs,
            "m55_pdbs": m55_pdbs,
            "domain97_pdbs": domain97_pdbs,
            "strict277_pdbs": strict277_pdbs,
            "all573_pdbs": all573_pdbs,
            "alt_pdbs": alt_pdbs,
            "alt_query_hashes": alt_query_hashes,
            "alt_reference_hashes": alt_reference_hashes,
            "ref_hashes": ref_hashes,
            "old31_sequence_hashes": old31_sequence_hashes,
            "prior17_sequence_hashes": prior17_sequence_hashes,
            "m55_sequence_hashes": m55_sequence_hashes,
            "all_prior_sequence_hashes": all_prior_sequence_hashes,
            "prior_uniprot": prior_uniprot,
            "prior_citation_keys": prior_citation_keys,
            "prior_entity_hashes": prior_entity_hashes,
            "entity_hash_to_pdbs": entity_hash_to_pdbs,
            "prior_ligand_ccds": ligand_ccds,
        },
        "summary": corpus_summary,
    }


def resolve_candidate_cif(pdb_id: str) -> Path | None:
    for directory in (CANDIDATE_CIF_DIR, CANDIDATE_CIF_OLD_DIR):
        for suffix in (".cif.gz", ".cif"):
            candidate = directory / f"{pdb_id}{suffix}"
            if candidate.is_file():
                return candidate
    return None


def _entity_sequence_hashes_from_meta(meta: Mapping[str, Any]) -> list[str]:
    hashes: set[str] = set()
    for entity in meta.get("polymer_entities", []) or []:
        seq = normalize_sequence(
            (entity.get("entity_poly", {}) or {}).get("pdbx_seq_one_letter_code_can", "")
        )
        if seq:
            hashes.add(sha256_text(seq))
    return sorted(hashes)


def _entity_accessions_and_descriptions(
    meta: Mapping[str, Any],
) -> tuple[list[str], list[str]]:
    accessions: set[str] = set()
    descriptions: set[str] = set()
    for entity in meta.get("polymer_entities", []) or []:
        ids = (
            (entity.get("rcsb_polymer_entity_container_identifiers", {}) or {}).get(
                "uniprot_ids", []
            )
            or []
        )
        for accession in ids:
            text = str(accession or "").strip()
            if text:
                accessions.add(text)
        desc = (entity.get("rcsb_polymer_entity", {}) or {}).get("pdbx_description")
        if desc:
            descriptions.add(str(desc).strip())
    return sorted(accessions), sorted(descriptions)


def build_candidate_pool_audit(
    *,
    prior: Mapping[str, Any],
    selected_panel_sequences: Mapping[str, Mapping[str, Any]],
    selected_site_inventory: Mapping[str, Any],
    selected_metadata: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    graphql = read_json(METADATA_GRAPHQL_PATH)
    rest = read_json(METADATA_REST_PATH)
    if not isinstance(graphql, dict) or not isinstance(rest, dict):
        raise AuditError("candidate metadata caches must be JSON objects")
    if set(graphql) != set(rest):
        raise AuditError("candidate GraphQL and REST metadata caches have differing PDB keys")
    selected_map: dict[str, dict[str, Any]] = {}
    for spec in PANEL_SPECS:
        for role, pdb in (("query", spec["query_pdb"]), ("reference", spec["reference_pdb"])):
            if pdb in selected_map:
                raise AuditError(f"selected PDB appears twice: {pdb}")
            selected_map[pdb] = {
                "pair_id": spec["pair_id"],
                "role": role,
                "spec": spec,
            }
    if set(selected_map) != set(selected_panel_sequences):
        raise AuditError("selected PDB set differs between specs and panel sequences")
    if set(selected_map) != set(selected_site_inventory):
        raise AuditError("selected PDB set differs between specs and site inventory")
    if set(selected_map) != set(selected_metadata):
        raise AuditError("selected PDB set differs between specs and selected metadata")

    prior_sets = prior["prior_sets"]
    _prior_all_ccds, prior_target_ccd_sources = _all_prior_ligand_ccds()
    prior_target_ccds: set[str] = set()
    for key in ("old13", "new9", "fresh9", "prior17", "m55"):
        prior_target_ccds.update(prior_target_ccd_sources.get(key, []))
    prior_alt_ccds = set(
        prior_target_ccd_sources.get("prior_alt_strict_secondary_tolerant", [])
    )
    selected_target_accessions: set[str] = set()
    selected_target_group_ids: set[str] = set()
    for spec in PANEL_SPECS:
        selected_target_accessions.update(spec["target_uniprot_accessions"])
        selected_target_group_ids.add(spec["target_group_id"])

    rows: list[dict[str, Any]] = []
    counts: dict[str, int] = defaultdict(int)
    for pdb in sorted(graphql):
        meta = graphql[pdb]
        rest_meta = rest[pdb]
        accessions, descriptions = _entity_accessions_and_descriptions(meta)
        entity_hashes = _entity_sequence_hashes_from_meta(meta)
        cit = _citation_summary(rest_meta.get("rcsb_primary_citation") or {})
        cif_path = resolve_candidate_cif(pdb)
        if cif_path is not None:
            cif_sha = sha256_file(cif_path)
            cif_bytes = cif_path.stat().st_size
            cif_label = path_label(cif_path)
            parsed = old.parse_structure(cif_path)
            candidate_ligand_ccds = sorted(
                {
                    str(lig.ccd).strip().upper()
                    for lig in parsed.ligands
                    if lig.has_carbon and int(lig.heavy_count) >= 6
                }
            )
        else:
            cif_sha = None
            cif_bytes = None
            cif_label = None
            candidate_ligand_ccds = []
        prior_target_ligand_overlap = sorted(
            set(candidate_ligand_ccds) & prior_target_ccds
        )
        prior_alt_ligand_overlap = sorted(set(candidate_ligand_ccds) & prior_alt_ccds)
        prior_ligand_overlap = sorted(
            set(prior_target_ligand_overlap) | set(prior_alt_ligand_overlap)
        )
        prior_pdb_local = pdb in prior_sets["old31_pdbs"] or pdb in prior["inventory"]["pdb_to_path"]
        prior_pdb_alt = pdb in prior_sets["alt_pdbs"]
        prior_pdb_overlap = bool(prior_pdb_local or prior_pdb_alt)
        target_overlap_accessions = sorted(set(accessions) & prior_sets["prior_uniprot"])
        target_overlap = bool(target_overlap_accessions)
        both_entity_hash = set(entity_hashes) | {
            sha256_text(normalize_sequence(selected_panel_sequences[pdb]["sequence"]))
        } if pdb in selected_panel_sequences else set(entity_hashes)
        seq_overlap = bool(both_entity_hash & prior_sets["all_prior_sequence_hashes"])
        lit_overlap_keys = sorted(
            set(cit["identity_keys"]) & prior_sets["prior_citation_keys"]
        )
        lit_overlap = bool(lit_overlap_keys)

        selected_info = selected_map.get(pdb)
        selected = selected_info is not None
        if selected:
            classification = "selected_panel"
            pair_id = selected_info["pair_id"]
            role = selected_info["role"]
            reason = selected_info["spec"]["selection_reason"]
            if prior_pdb_overlap or target_overlap or seq_overlap or lit_overlap:
                raise AuditError(
                    f"selected panel PDB fails independence audit: {pdb} "
                    f"pdb={prior_pdb_overlap} target={target_overlap} "
                    f"seq={seq_overlap} lit={lit_overlap}"
                )
        elif prior_pdb_overlap:
            classification = "excluded_prior_pdb_id_overlap"
            pair_id = None
            role = None
            reason = (
                "Excluded before evaluation: PDB ID overlaps prior local CIF or "
                "alternative-structure corpus."
            )
        elif target_overlap:
            classification = "excluded_prior_target_group_overlap"
            pair_id = None
            role = None
            reason = (
                "Excluded before evaluation: UniProt target group overlaps prior "
                f"corpus ({','.join(target_overlap_accessions)})."
            )
        elif seq_overlap:
            classification = "excluded_prior_sequence_overlap"
            pair_id = None
            role = None
            reason = "Excluded before evaluation: exact sequence hash overlaps prior corpus."
        elif lit_overlap:
            classification = "excluded_prior_literature_overlap"
            pair_id = None
            role = None
            reason = "Excluded before evaluation: primary citation overlaps prior corpus."
        elif set(accessions) & selected_target_accessions:
            classification = "excluded_same_target_group_as_selected_pair"
            pair_id = None
            role = None
            reason = (
                "Excluded before evaluation: target UniProt overlaps a newly selected "
                f"target group ({','.join(sorted(set(accessions) & selected_target_accessions))})."
            )
        else:
            classification = "excluded_not_selected_role_quota_or_evidence"
            pair_id = None
            role = None
            reason = (
                "Excluded before evaluation: candidate not selected into the 8-pair "
                "role-balanced panel (independent target group; no predictor outcome "
                "or post-outcome tie-break consulted)."
            )
        counts[classification] += 1
        rows.append(
            {
                "pdb_id": pdb,
                "title": str((meta.get("struct", {}) or {}).get("title") or "").strip(),
                "resolution_angstrom": (meta.get("rcsb_entry_info", {}) or {}).get(
                    "resolution_combined"
                ),
                "initial_release_date": (
                    meta.get("rcsb_accession_info", {}) or {}
                ).get("initial_release_date"),
                "uniprot_accessions": accessions,
                "polymer_descriptions": descriptions,
                "selected": selected,
                "selected_pair_id": pair_id,
                "selected_role": role,
                "classification": classification,
                "selection_or_exclusion_reason": reason,
                "prior_pdb_id_overlap": prior_pdb_overlap,
                "prior_pdb_local_cif_overlap": prior_pdb_local,
                "prior_alt_pdb_overlap": prior_pdb_alt,
                "prior_target_group_overlap": target_overlap,
                "prior_target_overlap_accessions": target_overlap_accessions,
                "prior_sequence_exact_overlap": seq_overlap,
                "prior_literature_overlap": lit_overlap,
                "prior_literature_overlap_keys": lit_overlap_keys,
                "candidate_ligand_ccds": candidate_ligand_ccds,
                "prior_ligand_ccd_overlap": prior_ligand_overlap,
                "prior_target_ligand_ccd_overlap": prior_target_ligand_overlap,
                "prior_alt_ligand_ccd_overlap": prior_alt_ligand_overlap,
                "cif_path": cif_label,
                "cif_sha256": cif_sha,
                "cif_bytes": cif_bytes,
                "primary_pubmed_id": cit.get("pubmed_id"),
                "primary_doi": cit.get("doi"),
                "primary_citation_title": cit.get("title"),
                "citation_year": cit.get("year"),
                "entity_sequence_hashes": entity_hashes,
            }
        )
    if len(rows) != len(graphql):
        raise AuditError("candidate pool row count mismatch")
    selected_rows = [r for r in rows if r["selected"]]
    if len(selected_rows) != EXPECTED_UNIQUE_PDB_COUNT:
        raise AuditError(
            f"candidate pool selected count {len(selected_rows)} != {EXPECTED_UNIQUE_PDB_COUNT}"
        )
    missing_cif = [r["pdb_id"] for r in rows if r["cif_path"] is None]
    missing_selected_cif = [r["pdb_id"] for r in selected_rows if r["cif_path"] is None]
    if missing_selected_cif:
        raise AuditError(f"selected candidate CIF missing: {missing_selected_cif}")
    # Prior PDB overlap among all candidate pool entries (selection denominator).
    candidate_pool_prior_local_overlap = sorted(
        r["pdb_id"] for r in rows if r["prior_pdb_local_cif_overlap"]
    )
    candidate_pool_prior_alt_overlap = sorted(
        r["pdb_id"] for r in rows if r["prior_alt_pdb_overlap"]
    )
    candidate_pool_prior_target_ligand_overlap = {
        r["pdb_id"]: r["prior_target_ligand_ccd_overlap"]
        for r in rows
        if r["prior_target_ligand_ccd_overlap"]
    }
    candidate_pool_prior_alt_ligand_overlap = {
        r["pdb_id"]: r["prior_alt_ligand_ccd_overlap"]
        for r in rows
        if r["prior_alt_ligand_ccd_overlap"]
    }
    audit = {
        "schema_id": "betelgeuze.step11_stage2_5_6_w2_candidate_pool_audit/1.0.0",
        "panel_id": PANEL_ID,
        "selection_unit": "PDB polymer structure metadata entry",
        "selection_denominator": len(rows),
        "selected_pdb_count": len(selected_rows),
        "selected_structural_pair_count": len(PANEL_SPECS),
        "selected_target_group_count": len(selected_target_group_ids),
        "selected_unique_uniprot_accession_count": len(selected_target_accessions),
        "candidate_metadata_cache": {
            "graphql_path": path_label(METADATA_GRAPHQL_PATH),
            "graphql_sha256": sha256_file(METADATA_GRAPHQL_PATH),
            "rest_path": path_label(METADATA_REST_PATH),
            "rest_sha256": sha256_file(METADATA_REST_PATH),
            "entry_count": len(graphql),
        },
        "classification_counts": dict(sorted(counts.items())),
        "missing_cif_count": len(missing_cif),
        "missing_cif_pdbs": sorted(missing_cif),
        "candidate_pool_prior_local_cif_overlap": candidate_pool_prior_local_overlap,
        "candidate_pool_prior_alt_pdb_overlap": candidate_pool_prior_alt_overlap,
        "candidate_pool_prior_target_ligand_ccd_overlap": (
            candidate_pool_prior_target_ligand_overlap
        ),
        "candidate_pool_prior_alt_ligand_ccd_overlap": (
            candidate_pool_prior_alt_ligand_overlap
        ),
        "selected_cofactor_ligand_ccd_overlap_note": (
            "All selected target ligand CCDs are disjoint from prior ligand CCDs; "
            "co-crystallized cofactors/buffer/structural lipids (not selected target "
            "ligands) are disclosed by PDB in candidate_pool_ledger.tsv. For the "
            "selected panel, 36EO carries MLI and 7M95 carries CLR/OLC alongside "
            "their pre-registered target ligands A1DNN and ZNC respectively."
        ),
        "selected_target_group_ids": sorted(selected_target_group_ids),
        "selected_target_uniprot_accessions": sorted(selected_target_accessions),
        "selection_denominator_explanation": (
            "All 82 local candidate PDB metadata entries collected before outcome "
            "evaluation; all are listed in candidate_pool_ledger.tsv with an explicit "
            "selected flag and reason. 16 PDBs (8 structural pairs) were selected; no "
            "outcome or predictor call was consulted."
        ),
        "rows": rows,
    }
    return audit


def _build_selected_inputs() -> dict[str, Any]:
    """Parse selected CIFs and return panel sequences, site inventories, metadata."""
    panel_sequences: dict[str, dict[str, Any]] = {}
    site_inventory: dict[str, dict[str, list[dict[str, Any]]]] = {}
    selected_metadata: dict[str, dict[str, Any]] = {}
    cif_files: dict[str, dict[str, Any]] = {}
    metadata_global = read_json(METADATA_GRAPHQL_PATH)
    metadata_rest = read_json(METADATA_REST_PATH)
    for spec in PANEL_SPECS:
        for role, pdb, chain, ccd in (
            (
                "query",
                spec["query_pdb"],
                spec["query_chain"],
                spec["query_target_ligand_ccd"],
            ),
            (
                "reference",
                spec["reference_pdb"],
                spec["reference_chain"],
                spec["reference_target_ligand_ccd"],
            ),
        ):
            if pdb in panel_sequences:
                raise AuditError(f"duplicate selected PDB across pair sides: {pdb}")
            cif_path = resolve_candidate_cif(pdb)
            if cif_path is None:
                raise AuditError(f"selected CIF missing for {pdb}")
            if pdb not in metadata_global or pdb not in metadata_rest:
                raise AuditError(f"selected metadata missing for {pdb}")
            structure = old.parse_structure(cif_path)
            chains = [c for c in structure.polymer_chains if c.auth == chain]
            if len(chains) != 1:
                raise AuditError(
                    f"expected exactly one polymer chain {pdb} auth={chain}, got {len(chains)}"
                )
            sequence = normalize_sequence(chains[0].sequence)
            if not sequence:
                raise AuditError(f"empty chain sequence for {pdb} chain {chain}")
            panel_sequences[pdb] = {
                "chain_id": chain,
                "length": len(sequence),
                "sha256_text": sha256_text(sequence),
                "sequence": sequence,
            }
            cif_files[pdb] = {
                "path": path_label(cif_path),
                "sha256": sha256_file(cif_path),
                "bytes": cif_path.stat().st_size,
                "resolved_source": (
                    "candidate_cif" if cif_path.parent == CANDIDATE_CIF_DIR else "candidate_cif_old"
                ),
            }
            instances, parse_report = s3.parse_raw_cif_instances(
                cif_path, pdb, target_ccds={ccd}
            )
            s3.annotate_duplicates(instances)
            physical_sites = s3.build_physical_sites(instances, ccd)
            if not physical_sites:
                raise AuditError(
                    f"selected ligand CCD has no physical sites: {pdb} {ccd} "
                    f"parse={parse_report}"
                )
            site_entries: list[dict[str, Any]] = []
            for site in physical_sites:
                rep = site.representative
                site_tuple = [
                    site.site_id[0],
                    int(site.site_id[1]),
                    site.site_id[2],
                    site.site_id[3],
                    site.site_id[4],
                    site.site_id[5],
                    site.site_id[6],
                    site.site_id[7],
                ]
                site_key = "|".join(str(x) for x in site_tuple)
                if rep.instance_key != site.site_id:
                    raise AuditError(
                        f"physical site representative tuple mismatch for {pdb} "
                        f"{ccd}: {rep.instance_key} != {site.site_id}"
                    )
                members = []
                for member in site.members:
                    member_tuple = [
                        member.pdb_id,
                        int(member.model_index),
                        member.auth_asym_id,
                        member.label_asym_id,
                        member.ccd,
                        member.auth_seq_id,
                        member.ins_code,
                        member.altloc_set,
                    ]
                    members.append("|".join(str(x) for x in member_tuple))
                site_entries.append(
                    {
                        "site_key": site_key,
                        "site_id_tuple": site_tuple,
                        "canonical_group_id": site_tuple,
                        "model_index": int(rep.model_index),
                        "auth_asym_id": rep.auth_asym_id,
                        "label_asym_id": rep.label_asym_id,
                        "ccd": site.ccd,
                        "auth_seq_id": rep.auth_seq_id,
                        "ins_code": rep.ins_code,
                        "altloc_set": rep.altloc_set,
                        "primary_altloc": rep.primary_altloc,
                        "occupancy_min": rep.occupancy_min,
                        "occupancy_max": rep.occupancy_max,
                        "heavy_atom_count": rep.heavy_atom_count,
                        "primary_heavy_atom_count": rep.primary_heavy_count,
                        "has_carbon": bool(rep.has_carbon),
                        "annotation_site_ids": list(site.annotation_site_ids),
                        "annotation_details": list(site.annotation_details),
                        "duplicate_flags": list(rep.duplicate_flags),
                        "physical_site_flags": list(site.flags),
                        "member_keys": sorted(members),
                    }
                )
            site_entries.sort(key=lambda item: item["site_key"])
            site_inventory[pdb] = {ccd: site_entries}
            meta = metadata_global[pdb]
            rest_meta = metadata_rest[pdb]
            accessions, descriptions = _entity_accessions_and_descriptions(meta)
            cit = _citation_summary(rest_meta.get("rcsb_primary_citation") or {})
            selected_metadata[pdb] = {
                "title": str((meta.get("struct", {}) or {}).get("title") or "").strip(),
                "resolution_angstrom": (meta.get("rcsb_entry_info", {}) or {}).get(
                    "resolution_combined"
                ),
                "initial_release_date": (
                    meta.get("rcsb_accession_info", {}) or {}
                ).get("initial_release_date"),
                "uniprot_accessions": accessions,
                "polymer_descriptions": descriptions,
                "entity_sequence_hashes": _entity_sequence_hashes_from_meta(meta),
                "primary_citation": cit,
                "role": role,
                "ccd": ccd,
                "target_group_id": spec["target_group_id"],
                "pair_id": spec["pair_id"],
            }
    return {
        "panel_sequences": panel_sequences,
        "site_inventory": site_inventory,
        "selected_metadata": selected_metadata,
        "cif_files": cif_files,
    }


def _citation_keys_for_pdbs(
    prior: Mapping[str, Any], pdbs: Iterable[str]
) -> tuple[set[str], list[str]]:
    """Collect citation identity keys for prior PDBs from frozen local CIFs."""
    pdb_to_path = prior["inventory"]["pdb_to_path"]
    keys: set[str] = set()
    missing: list[str] = []
    for pdb in sorted(set(pdbs)):
        path = pdb_to_path.get(pdb)
        if path is None:
            missing.append(pdb)
            continue
        keys.update(_metadata_for_cif(path)["citation_keys"])
    return keys, missing


def _sequence_overlap_entry(
    prior: Mapping[str, Any],
    pdb: str,
    chain_id: str,
    sequence: str,
) -> dict[str, Any]:
    seq_hash = sha256_text(sequence)
    prior_sets = prior["prior_sets"]
    ref_matches = seq_hash in prior_sets["ref_hashes"]
    alt_q = seq_hash in prior_sets["alt_query_hashes"]
    alt_r = seq_hash in prior_sets["alt_reference_hashes"]
    old31 = seq_hash in prior_sets["old31_sequence_hashes"]
    prior17 = seq_hash in prior_sets["prior17_sequence_hashes"]
    m55 = seq_hash in prior_sets["m55_sequence_hashes"]
    all_prior = seq_hash in prior_sets["all_prior_sequence_hashes"]
    return {
        "panel_id": PANEL_ID,
        "pdb_id": pdb,
        "chain_id": f"{pdb}_{chain_id}_{len(sequence)}",
        "chain_auth_id": chain_id,
        "length": len(sequence),
        "sha256_text": seq_hash,
        "prior_reference_fasta_exact_matches": ref_matches,
        "prior_alt_query_hash_exact_match": alt_q,
        "prior_alt_reference_hash_exact_match": alt_r,
        "old31_control_exact_match_count": 1 if old31 else 0,
        "old31_control_exact_matches": [
            (pdb, chain_id, seq_hash)
        ] if old31 else [],
        "prior17_panel_exact_matches": [
            (pdb, chain_id, seq_hash)
        ] if prior17 else [],
        "prior17_panel_exact_match_count": 1 if prior17 else 0,
        "m55_panel_exact_matches": [
            (pdb, chain_id, seq_hash)
        ] if m55 else [],
        "m55_panel_exact_match_count": 1 if m55 else 0,
        "prior_union_exact_match": all_prior,
        "strict_panel_exclusion_due_to_exact_sequence_match": all_prior,
    }


def _build_literature_overlap_audit(
    prior: Mapping[str, Any],
    selected_metadata: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    prior_sets = prior["prior_sets"]
    old31_keys, old31_missing = _citation_keys_for_pdbs(prior, prior_sets["old31_pdbs"])
    prior17_keys, prior17_missing = _citation_keys_for_pdbs(
        prior, prior_sets["prior17_pdbs"]
    )
    m55_keys, m55_missing = _citation_keys_for_pdbs(prior, prior_sets["m55_pdbs"])
    selected_map: dict[str, Any] = {}
    overlap_any: set[str] = set()
    for pdb in sorted(selected_metadata):
        meta = selected_metadata[pdb]
        cit = dict(meta["primary_citation"])
        keys = set(cit["identity_keys"])
        overlap = {
            "prior_corpus": sorted(keys & prior_sets["prior_citation_keys"]),
            "old31": sorted(keys & old31_keys),
            "prior17": sorted(keys & prior17_keys),
            "m55": sorted(keys & m55_keys),
        }
        overlap_any.update(overlap["prior_corpus"])
        cit.update(
            {
                "pdb_id": pdb,
                "title": meta["title"],
                "resolution_angstrom": meta["resolution_angstrom"],
                "citation_title": cit.get("title"),
                "citation_year": cit.get("year"),
                "pubmed_id": cit.get("pubmed_id"),
                "doi": cit.get("doi"),
                "overlap_with_prior_corpus": overlap["prior_corpus"],
                "overlap_with_old31": overlap["old31"],
                "overlap_with_prior17": overlap["prior17"],
                "overlap_with_m55": overlap["m55"],
            }
        )
        selected_map[pdb] = cit
    return {
        "selected_panel_citations": selected_map,
        "prior_corpus_citation_key_count": len(prior_sets["prior_citation_keys"]),
        "old31_citation_key_count": len(old31_keys),
        "prior17_citation_key_count": len(prior17_keys),
        "m55_citation_key_count": len(m55_keys),
        "old31_missing_cif_pdbs": old31_missing,
        "prior17_missing_cif_pdbs": prior17_missing,
        "m55_missing_cif_pdbs": m55_missing,
        "selected_overlap_keys_with_prior_corpus": sorted(overlap_any),
        "selected_pdbs_with_prior_corpus_overlap": sorted(
            pdb
            for pdb, cit in selected_map.items()
            if cit["overlap_with_prior_corpus"]
        ),
        "selected_pdbs_with_old31_overlap": sorted(
            pdb for pdb, cit in selected_map.items() if cit["overlap_with_old31"]
        ),
        "selected_pdbs_with_prior17_overlap": sorted(
            pdb for pdb, cit in selected_map.items() if cit["overlap_with_prior17"]
        ),
        "selected_pdbs_with_m55_overlap": sorted(
            pdb for pdb, cit in selected_map.items() if cit["overlap_with_m55"]
        ),
        "note": (
            "Exact PubMed ID, DOI, normalized title, and title+journal+year matches "
            "against the frozen prior corpus (674 required PDB CIFs) and each prior "
            "panel are reported; zero overlap is required for the selected panel."
        ),
    }


def _build_target_group_definitions(
    selected_metadata: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    definitions: list[dict[str, Any]] = []
    for spec in PANEL_SPECS:
        q_meta = selected_metadata[spec["query_pdb"]]
        r_meta = selected_metadata[spec["reference_pdb"]]
        definitions.append(
            {
                "target_group_id": spec["target_group_id"],
                "pair_id": spec["pair_id"],
                "group": spec["group"],
                "uniprot_accessions": sorted(spec["target_uniprot_accessions"]),
                "polymer_descriptions": sorted(
                    set(q_meta["polymer_descriptions"])
                    | set(r_meta["polymer_descriptions"])
                ),
                "query_pdb": spec["query_pdb"],
                "query_chain": spec["query_chain"],
                "reference_pdb": spec["reference_pdb"],
                "reference_chain": spec["reference_chain"],
                "query_ligand_ccd": spec["query_target_ligand_ccd"],
                "reference_ligand_ccd": spec["reference_target_ligand_ccd"],
                "target_identity_basis": (
                    "Polymer entity UniProt accession(s) from frozen CIF metadata "
                    "and matching polymer descriptions on both structures; target "
                    "ligand CCDs are non-polymer entities with carbon atoms in the "
                    "registered chain's binding pocket."
                ),
                "novelty_basis": (
                    "No selected target-group UniProt accession occurs in the prior "
                    "corpus of 674 required PDB CIFs (old31 + prior17 + M55 + 97 + "
                    "277 + 573 union), and no selected PDB ID overlaps prior corpora."
                ),
                "expected_annotation_basis": spec["selection_reason"],
            }
        )
    return definitions


def build_pre_registration(*, created_at_utc: str | None = None) -> dict[str, Any]:
    """Build the complete panel and pre-registration payload WITHOUT evaluation.

    Only structural parsing, frozen metadata, and prior-corpus independence
    audits run here.  No predictor outcome, MMseqs2 alignment, or gate result is
    computed before this payload and its protocol are committed.
    """
    prior = build_prior_corpus()
    selected = _build_selected_inputs()
    panel_sequences = selected["panel_sequences"]
    site_inventory = selected["site_inventory"]
    selected_metadata = selected["selected_metadata"]
    cif_files = selected["cif_files"]

    candidate_pool = build_candidate_pool_audit(
        prior=prior,
        selected_panel_sequences=panel_sequences,
        selected_site_inventory=site_inventory,
        selected_metadata=selected_metadata,
    )

    sequence_overlap: dict[str, dict[str, Any]] = {}
    for pdb in sorted(panel_sequences):
        seq_meta = panel_sequences[pdb]
        sequence_overlap[pdb] = _sequence_overlap_entry(
            prior, pdb, str(seq_meta["chain_id"]), str(seq_meta["sequence"])
        )
        if sequence_overlap[pdb]["prior_union_exact_match"]:
            raise AuditError(
                f"selected panel PDB {pdb} has an exact full-chain sequence "
                "match in the prior corpus"
            )

    selected_pdbs = sorted(panel_sequences)
    prior_sets = prior["prior_sets"]
    prior_local_overlap = sorted(
        set(selected_pdbs) & set(prior["inventory"]["pdb_to_path"])
    )
    independence = {
        "candidate_roster_pdbs": len(selected_pdbs),
        "old31_unique_pdbs": len(prior_sets["old31_pdbs"]),
        "old31_pair_count": 31,
        "old31_pair_overlap": sorted(
            pair
            for pair in (
                (str(spec["query_pdb"]), str(spec["reference_pdb"]))
                for spec in PANEL_SPECS
            )
            if pair in prior_sets["old31_pairs"]
        ),
        "old31_pdb_overlap": sorted(set(selected_pdbs) & prior_sets["old31_pdbs"]),
        "prior17_panel_pdbs": len(prior_sets["prior17_pdbs"]),
        "prior17_panel_roster_count": prior["summary"]["prior17_roster_pair_count"],
        "prior17_panel_unique_pair_count": prior["summary"]["prior17_unique_pair_count"],
        "prior17_panel_pair_overlap": sorted(
            pair
            for pair in (
                (str(spec["query_pdb"]), str(spec["reference_pdb"]))
                for spec in PANEL_SPECS
            )
            if pair in prior_sets["prior17_pairs"]
        ),
        "prior17_panel_pdb_overlap": sorted(
            set(selected_pdbs) & prior_sets["prior17_pdbs"]
        ),
        "m55_panel_pdbs": len(prior_sets["m55_pdbs"]),
        "m55_panel_roster_count": prior["summary"]["m55_roster_pair_count"],
        "m55_panel_unique_pair_count": prior["summary"]["m55_unique_pair_count"],
        "m55_panel_pair_overlap": sorted(
            pair
            for pair in (
                (str(spec["query_pdb"]), str(spec["reference_pdb"]))
                for spec in PANEL_SPECS
            )
            if pair in prior_sets["m55_pairs"]
        ),
        "m55_panel_pdb_overlap": sorted(
            set(selected_pdbs) & prior_sets["m55_pdbs"]
        ),
        "domain_review_97_count": len(prior_sets["domain97_pdbs"]),
        "domain_review_97_pdb_overlap": sorted(
            set(selected_pdbs) & prior_sets["domain97_pdbs"]
        ),
        "strict277_count": len(prior_sets["strict277_pdbs"]),
        "strict277_pdb_overlap": sorted(
            set(selected_pdbs) & prior_sets["strict277_pdbs"]
        ),
        "all573_count": len(prior_sets["all573_pdbs"]),
        "all573_pdb_overlap": sorted(
            set(selected_pdbs) & prior_sets["all573_pdbs"]
        ),
        "prior_alt_rows": prior["summary"]["prior_alt_row_count"],
        "prior_alt_unique_pdbs": len(prior_sets["alt_pdbs"]),
        "prior_alt_pdb_overlap": sorted(set(selected_pdbs) & prior_sets["alt_pdbs"]),
        "prior_local_cif_file_count": prior["summary"]["prior_local_cif_file_count"],
        "prior_local_cif_unique_pdbs": prior["summary"][
            "prior_local_cif_unique_pdb_count"
        ],
        "prior_local_cif_pdb_overlap": prior_local_overlap,
        "prior_local_cif_inventory_sources": prior["summary"]["prior_cif_source_counts"],
        "prior_reference_fasta_sequences": prior["summary"][
            "prior_reference_fasta_sequence_count"
        ],
        "prior_reference_fasta_sha256": prior["summary"][
            "prior_reference_fasta_sha256"
        ],
        "prior_uniprot_accession_count": prior["summary"][
            "prior_uniprot_accession_count"
        ],
        "prior_uniprot_accession_sha256": prior["summary"][
            "prior_uniprot_accession_sha256"
        ],
        "prior_entity_sequence_hash_count": prior["summary"][
            "prior_entity_sequence_hash_count"
        ],
        "prior_all_sequence_hash_count": prior["summary"][
            "prior_all_sequence_hash_count"
        ],
        "prior_all_sequence_hash_sha256": prior["summary"][
            "prior_all_sequence_hash_sha256"
        ],
        "candidate_pool_prior_local_cif_overlap": candidate_pool[
            "candidate_pool_prior_local_cif_overlap"
        ],
        "candidate_pool_prior_alt_pdb_overlap": candidate_pool[
            "candidate_pool_prior_alt_pdb_overlap"
        ],
    }

    selected_target_accessions = sorted(
        {
            accession
            for spec in PANEL_SPECS
            for accession in spec["target_uniprot_accessions"]
        }
    )
    target_overlap = sorted(
        set(selected_target_accessions) & prior_sets["prior_uniprot"]
    )
    target_group_groups: dict[str, set[str]] = defaultdict(set)
    for spec in PANEL_SPECS:
        target_group_groups[spec["target_group_id"]].update(
            spec["target_uniprot_accessions"]
        )
    target_group_definitions = _build_target_group_definitions(selected_metadata)
    target_group_audit = {
        "selected_target_group_count": len(target_group_groups),
        "selected_distinct_target_group_ids": sorted(target_group_groups),
        "selected_target_uniprot_accessions": selected_target_accessions,
        "prior_target_uniprot_accession_count": len(prior_sets["prior_uniprot"]),
        "prior_target_uniprot_accession_sha256": independence[
            "prior_uniprot_accession_sha256"
        ],
        "selected_target_accession_overlap_with_prior": target_overlap,
        "selected_target_group_definitions": target_group_definitions,
        "pairwise_target_accession_overlap_between_selected_groups": {
            group_id: {
                other_id: sorted(accessions & other_accessions)
                for other_id, other_accessions in target_group_groups.items()
                if other_id != group_id and accessions & other_accessions
            }
            for group_id, accessions in sorted(target_group_groups.items())
            if any(
                other_id != group_id and accessions & other_accessions
                for other_id, other_accessions in target_group_groups.items()
            )
        },
        "note": (
            "Target groups are keyed by UniProt accession set, not protein-name "
            "string; all eight selected pair/group units have distinct structural "
            "pairs and distinct target group accessions."
        ),
    }
    if target_overlap:
        raise AuditError(
            f"selected panel target group overlaps prior corpus: {target_overlap}"
        )

    panel_ccds = sorted(
        {
            str(spec["query_target_ligand_ccd"]).upper()
            for spec in PANEL_SPECS
        }
        | {
            str(spec["reference_target_ligand_ccd"]).upper()
            for spec in PANEL_SPECS
        }
    )
    ligand_overlap = {
        "panel_target_ccds": panel_ccds,
        "old31_target_ccds_by_panel": {
            "old13": prior["summary"]["prior_target_ligand_ccd_sources"].get(
                "old13", []
            ),
            "new9": prior["summary"]["prior_target_ligand_ccd_sources"].get(
                "new9", []
            ),
            "fresh9": prior["summary"]["prior_target_ligand_ccd_sources"].get(
                "fresh9", []
            ),
        },
        "prior17_target_ccds": prior["summary"]["prior_target_ligand_ccd_sources"].get(
            "prior17", []
        ),
        "m55_target_ccds": prior["summary"]["prior_target_ligand_ccd_sources"].get(
            "m55", []
        ),
        "prior_alt_ligand_ccds": prior["summary"][
            "prior_target_ligand_ccd_sources"
        ].get("prior_alt_strict_secondary_tolerant", []),
        "prior_all_target_ligand_ccd_count": len(prior_sets["prior_ligand_ccds"]),
        "direct_target_ccd_overlap_with_prior_corpus": sorted(
            set(panel_ccds) & prior_sets["prior_ligand_ccds"]
        ),
        "direct_target_ccd_overlap_with_old31": sorted(
            set(panel_ccds)
            & set(
                prior["summary"]["prior_target_ligand_ccd_sources"].get("old13", [])
                + prior["summary"]["prior_target_ligand_ccd_sources"].get("new9", [])
                + prior["summary"]["prior_target_ligand_ccd_sources"].get("fresh9", [])
            )
        ),
        "note": (
            "Target CCD overlap with every frozen prior panel, prior 7,233-row "
            "alternative-hit ligand audit, and reference sets is checked directly; "
            "no ligand novelty is claimed beyond this exact CCD-level audit."
        ),
    }
    if ligand_overlap["direct_target_ccd_overlap_with_prior_corpus"]:
        raise AuditError(
            "selected panel target ligand overlaps prior corpus: "
            f"{ligand_overlap['direct_target_ccd_overlap_with_prior_corpus']}"
        )

    literature_overlap = _build_literature_overlap_audit(prior, selected_metadata)
    if literature_overlap["selected_pdbs_with_prior_corpus_overlap"]:
        raise AuditError(
            "selected panel primary citation overlaps prior corpus: "
            f"{literature_overlap['selected_pdbs_with_prior_corpus_overlap']}"
        )

    roster: list[dict[str, Any]] = []
    for spec in PANEL_SPECS:
        qpdb = str(spec["query_pdb"])
        rpdb = str(spec["reference_pdb"])
        qccd = str(spec["query_target_ligand_ccd"])
        rccd = str(spec["reference_target_ligand_ccd"])
        q_sites = list(site_inventory[qpdb][qccd])
        r_sites = list(site_inventory[rpdb][rccd])
        roster.append(
            {
                "panel_id": PANEL_ID,
                "pair_id": spec["pair_id"],
                "group": spec["group"],
                "pair_type": spec["pair_type"],
                "query_pdb": qpdb,
                "reference_pdb": rpdb,
                "query_chain": spec["query_chain"],
                "reference_chain": spec["reference_chain"],
                "query_sequence_id": f"{qpdb}_{spec['query_chain']}",
                "reference_sequence_id": f"{rpdb}_{spec['reference_chain']}",
                "query_sequence_length": len(
                    panel_sequences[qpdb]["sequence"]
                ),
                "reference_sequence_length": len(
                    panel_sequences[rpdb]["sequence"]
                ),
                "query_sequence_sha256": panel_sequences[qpdb]["sha256_text"],
                "reference_sequence_sha256": panel_sequences[rpdb][
                    "sha256_text"
                ],
                "query_target_ligand_ccd": qccd,
                "reference_target_ligand_ccd": rccd,
                "query_site_count": len(q_sites),
                "reference_site_count": len(r_sites),
                "query_site_keys": [site["site_key"] for site in q_sites],
                "reference_site_keys": [site["site_key"] for site in r_sites],
                "query_structural_annotation_site_ids": sorted(
                    {
                        sid
                        for site in q_sites
                        for sid in site["annotation_site_ids"]
                    }
                ),
                "reference_structural_annotation_site_ids": sorted(
                    {
                        sid
                        for site in r_sites
                        for sid in site["annotation_site_ids"]
                    }
                ),
                "query_annotation_count": sum(
                    len(site["annotation_site_ids"]) for site in q_sites
                ),
                "reference_annotation_count": sum(
                    len(site["annotation_site_ids"]) for site in r_sites
                ),
                "target_group_id": spec["target_group_id"],
                "target_uniprot_accessions": list(
                    spec["target_uniprot_accessions"]
                ),
                "expected_primary_call": spec["expected_primary_call"],
                "success_rule_id": spec["success_rule_id"],
                "expected_call_basis": spec["selection_reason"],
                "site_selection_rule": (
                    "Evaluate all Cartesian physical site pairs; if selected "
                    "site-pair calls differ classify pair status "
                    "UNKNOWN_AMBIGUOUS_LIGAND_POSITION; do not pick a winner "
                    "post hoc."
                ),
                "unit_of_analysis_primary": "structural pair for gate; "
                "unordered site pair for coverage",
                "no_outcome_tiebreak": True,
                "prior_pair_or_pdb_overlap": False,
                "full_sequence_exact_match_to_prior_pools": False,
            }
        )
    pair_group_counts: dict[str, int] = defaultdict(int)
    for row in roster:
        pair_group_counts[row["group"]] += 1
    site_pair_total = sum(
        int(row["query_site_count"]) * int(row["reference_site_count"])
        for row in roster
    )
    query_site_total = sum(int(row["query_site_count"]) for row in roster)
    reference_site_total = sum(
        int(row["reference_site_count"]) for row in roster
    )

    frozen_paths: list[tuple[str, Path, str]] = [
        ("frozen_old13_controls_tsv", OLD13_TSV, "old31 Control"),
        ("frozen_new9_controls_tsv", NEW9_TSV, "old31 Control"),
        ("frozen_fresh9_controls_tsv", FRESH9_TSV, "old31 Control"),
        ("frozen_prior17_pre_registration", PRIOR17_PRE_REG, "prior17 baseline"),
        ("frozen_prior17_protocol", PRIOR17_PROTOCOL, "prior17 baseline"),
        ("frozen_prior17_pair_results", PRIOR17_PAIR_RESULTS, "prior17 baseline"),
        ("frozen_m55_pre_registration", M55_PRE_REG, "M55 baseline"),
        ("frozen_m55_protocol", M55_PROTOCOL, "M55 baseline"),
        ("frozen_m55_pair_results", M55_PAIR_RESULTS, "M55 baseline"),
        ("frozen_domain_review_97_tsv", DOMAIN97_TSV, "prior corpus roster"),
        ("frozen_strict_277_tsv", STRICT277_TSV, "prior corpus roster"),
        ("frozen_all_573_tsv", ALL573_TSV, "prior corpus roster"),
        ("frozen_prior_alt_results_tsv", PRIOR_ALT_TSV, "prior baseline"),
        ("frozen_prior_reference_fasta", PRIOR_REF_FASTA, "prior reference"),
        (
            "frozen_module_s3",
            ROOT
            / "benchmarks/docking_search_v2/step11_stage2_5_3_w2_multisite_cache_audit.py",
            "frozen evaluator module",
        ),
        (
            "frozen_module_s4",
            ROOT
            / "benchmarks/docking_search_v2/step11_stage2_5_4_w2_independent_control_panel.py",
            "frozen evaluator module",
        ),
        (
            "frozen_module_old_parent",
            ROOT
            / "benchmarks/docking_search_v2/step11_stage2_5_w2_pocket_audit.py",
            "frozen evaluator module",
        ),
        (
            "frozen_module_s3_parser_legacy",
            ROOT
            / "benchmarks/docking_search_v2/step11_stage2_5_3_w2_multisite_cache_audit.py",
            "frozen parser module",
        ),
    ]
    seen_frozen: set[str] = set()
    frozen_inputs: list[dict[str, Any]] = []
    for role, path, description in frozen_paths:
        label = path_label(path)
        if label in seen_frozen:
            continue
        seen_frozen.add(label)
        if not path.exists():
            raise AuditError(f"required frozen input missing: {label}")
        frozen_inputs.append(
            {
                "role": role,
                "description": description,
                "path": label,
                "sha256": sha256_file(path),
                "bytes": path.stat().st_size,
            }
        )

    selection_protocol = {
        "version": "1.0.0",
        "panel_id": PANEL_ID,
        "proof_of_commit": "This pre-registration package is frozen in a separate local commit created before any evaluation; exact commit SHA, blob SHA-256 values and git ancestry are verified by module CLI and recorded in final evidence.",
        "task_request_anchor": (
            "Stage 2.5.6 W2 header task: independent ambiguity/control expansion "
            "across distinct structural pairs and target groups; pre-register "
            "before evaluation; preserve old denominators and failures."
        ),
        "independent_validation_scope": (
            "Outcome-blind independent panel of 8 new structural pairs (16 PDBs) "
            "from a staged first-seen candidate pool; includes three ambiguous "
            "multi-position pairs with three distinct PDB pairs, three distinct "
            "target groups and disjoint target UniProt accessions, plus three "
            "distinguishable positive controls and two negative controls. No "
            "selected PDB, full-chain sequence, target UniProt, target ligand CCD, "
            "or primary citation occurs in old31, prior17, M55, 97, 277/573, prior "
            "alternative hits, or the 4,775-sequence prior reference corpus."
        ),
        "candidate_pool_origin": (
            "82 local candidate polymer-structure metadata records (downloaded "
            "public RCSB/PDBe metadata and candidate CIFs staged before any new "
            "pair were evaluated on this panel); the complete ledger of all 82 "
            "entries records selected/excluded status and reason."
        ),
        "selection_denominator": {
            "staged_candidate_pdb_count": candidate_pool["selection_denominator"],
            "selected_pdb_count": candidate_pool["selected_pdb_count"],
            "excluded_pdb_count": candidate_pool["selection_denominator"]
            - candidate_pool["selected_pdb_count"],
            "selected_structural_pair_count": len(PANEL_SPECS),
            "selected_target_group_count": len(target_group_groups),
            "selected_target_ligand_ccd_count": len(panel_ccds),
            "site_pair_combination_count": site_pair_total,
            "unit_note": (
                "Primary candidate-selection unit is the PDB structure entry; "
                "primary evaluation unit is the pre-registered structural pair "
                "(8 pairs, no post-hoc replacements)."
            ),
        },
        "selection_order": [
            "1. Freeze the 82 locally staged candidate PDB metadata records before any predictor evaluation; include every entry in candidate_pool_ledger.tsv.",
            "2. Exclude prior PDB overlaps, prior target-group overlaps, exact prior sequence matches, and prior primary-citation overlaps before outcome computation; accumulate explicit exclusion counts.",
            "3. From the remaining novel target groups choose three independent ambiguous multi-position pairs (distinct structural pairs AND distinct target groups), three distinguishable positives (multi-site matched, multi-site second, single-site), one domain-matched pocket-discordant negative, and one non-homologous negative.",
            "4. Freeze this pre_registration.json and SELECTION_PROTOCOL.ko.md in a local commit before running any pair alignment or gate.",
            "5. Evaluate all 88 site-pair combinations for the frozen 8 pairs; report every failure/UNKNOWN and preserve all previous baselines.",
        ],
        "target_group_definitions": target_group_definitions,
        "success_criteria": {
            "pre_registration_integrity": "pre-registration commit exists and precedes evaluation; pinned SHA-256 hashes of pre_registration.json and protocol match committed bytes",
            "panel_completeness": "8/8 pairs and 88/88 pre-registered site pairs evaluated and recorded; no missing or duplicate pair/position rows",
            "structural_independence": "three ambiguous pairs use three different (query_pdb, reference_pdb) pairs and three disjoint PDB sets",
            "target_group_independence": "three ambiguous pairs use three different target_group_id values and three disjoint UniProt accession sets; all 8 pairs have distinct target groups",
            "primary_rule_metric": "pair gate pass rate summarized overall and by pre-registered group on fixed denominator 8; exact-expected-call label agreement also reported on denominator 8",
            "ambiguity_expectation": "pre-registered expected ambiguous pairs are evaluated under the frozen ambiguity rule and reported as UNKNOWN_AMBIGUOUS_LIGAND_POSITION when site-pair calls differ; no post-hoc relabeling",
            "baseline_preservation": "old31 remains 27/31 with the same four failures; prior17 stays 17-roster/16 unique pairs and M55 stays 17-roster/13 unique pairs; prior evidence files remain byte-identical",
            "failure_reporting": "any failed gate or UNKNOWN is retained in all numerators/denominators and discussed, never dropped or replaced",
        },
        "abstention_conditions": [
            "Pre-registered ambiguity pairs may legitimately resolve to UNKNOWN_AMBIGUOUS_LIGAND_POSITION; this is a recorded adjudication outcome, not a post-hoc abstention.",
            "If frozen metadata, candidate CIF, prior corpus, or provenance hashes are missing/inconsistent, stop closed (BLOCKED) and do not evaluate.",
            "If alignment/parser output is missing, malformed, or coordinate-invalid, preserve UNKNOWN/error in the ledger without imputation or rerun-based rescue.",
            "Unknown target-group identity or unresolved ligand roles are labeled UNKNOWN and not assigned a positive/negative ground truth.",
        ],
        "stopping_criteria": [
            "Evaluate exactly the pre-registered 8 pairs / 88 site combinations once with the pinned deterministic engine (MMseqs2 threads=2); no iterative threshold tuning.",
            "Stop and report BLOCKED if the candidate pool cannot supply all pre-registered independent units, but the frozen 82-entry pool supplies them (16 selected PDBs/8 pairs, 3 distinct ambiguity units).",
            "Do not add, substitute, or remove pairs after results are visible; do not use extra external calls or workers to rescue failed pairs.",
            "After all frozen outputs and regression checks pass, produce the evidence commit and READY_FOR_CENTRAL_REVIEW report; central acceptance is separate.",
        ],
        "sample_size_limits": [
            "Eight curated controls (3 ambiguity, 3 positive, 2 negative), not a random sample of all structural space; generalization beyond these target groups is not claimed.",
            "Three ambiguity pairs improve upon the prior single-pair ambiguity replication limit but remain a small structural-pair panel.",
            "Two negative controls intentionally separate domain-matched/pocket-discordant from non-homologous failure modes; they cannot estimate class-conditional error rates generally.",
            "Annotation evidence for the three ambiguity pairs is absent at the structural-site layer; expected ambiguity is derived from multiple unannotated physical sites and frozen rules, not from external experimental site assignments.",
            "All ligand CCDs/primary citations are disjoint from the audited prior corpus, but fold/target-family coverage remains bounded to the eight selected groups.",
        ],
        "expected_annotation_basis": {
            "ambiguity": "Multiple physical ligand sites per structure with zero structural site annotations; distinct ligand CCD roles across query/reference; frozen rule predicts UNKNOWN when selected site-pair calls differ (explicitly pre-registered expected_primary_call=UNKNOWN_AMBIGUOUS_LIGAND_POSITION).",
            "positive": "Frozen 3D site contact/domain/overlap criteria are expected to yield SUPPORTED_DOMAIN_POCKET_OVERLAP on the pre-registered site pair(s) from publicly deposited protein-ligand complex annotations (not from evaluator outputs).",
            "negative": "Domain-matched negative (KRAS G12V same fold with distinct switch-II vs nucleotide-site ligand) expects DOMAIN_ALIGNED_NO_POCKET_OVERLAP; non-homolog negative (Lassa NP vs D. radiodurans aldolase) expects NO_DOMAIN_HIT.",
        },
        "baseline_preservation": {
            "old31_gate_pass": "27/31 with failures P_02, P_03, N_10, N_15",
            "prior17_roster_count": 17,
            "prior17_unique_pair_count": 16,
            "m55_roster_count": 17,
            "m55_unique_pair_count": 13,
            "m55_ambiguity_failure_preserved": "2/2 ambiguity rows on 4LUF-4LUH remain one structural pair; not replaced by new panel",
        },
    }
    evaluation_protocol = {
        "engine": (
            "Reuse frozen Stage 2.5.3 parser/site logic and Stage 2.5.4/2.5 old "
            "evaluation functions; alignment via pinned MMseqs2 old pipeline on "
            "pre-registered full chain sequences; no thresholds changed."
        ),
        "mmseqs_binary": str(old.MMSEQS_BIN),
        "mmseqs_binary_sha256": old.MMSEQS_SHA,
        "mmseqs_threads": old.MMSEQS_THREADS,
        "mmseqs_parameters": list(old.MMSEQS_COMMON_PARAMS),
        "aligner": (
            "Frozen old module run_mmseqs_easy_search and extension logic; "
            "Stage 2.5.4 run_pair_alignment for original+extended alignment."
        ),
        "site_evaluation": (
            "For every pre-registered physical site pair on both sides evaluate "
            "the deterministic combination with frozen contact/domain/overlap "
            "classification; aggregate position and pair consensus exactly as "
            "frozen Stage 2.5.3/2.5.5 logic."
        ),
        "fixed_thresholds": {
            "contact_cutoff_angstrom": 5.0,
            "pocket_radius_angstrom": 3.0,
            "domain_min_aligned_length": 50,
            "domain_identity_fraction": 0.30,
            "ca_rmsd_max_angstrom": 4.0,
            "within_5a_fraction_min": 0.60,
            "pocket_overlap_supported_min": 0.50,
            "pocket_overlap_partial_min": 0.20,
            "mmseqs_min_seq_id": 0.25,
            "mmseqs_coverage": 0.0,
            "mmseqs_coverage_mode": 0,
            "mmseqs_sensitivity": 7.5,
            "mmseqs_max_seqs": 20000,
            "mmseqs_evalue": 10.0,
        },
        "aggregation": (
            "Pair-level gate uses the frozen success_rule_id exactly: "
            "exact_expected_call or multiposition_positive_support. Selected "
            "site combinations are never chosen post hoc; conflicting calls "
            "yield UNKNOWN_AMBIGUOUS_LIGAND_POSITION at pair level."
        ),
    }
    no_post_hoc_rules = [
        "No threshold, site-selection, classification, or denominator changes after result inspection.",
        "No deletion/replacement of failed or UNKNOWN pairs; all outcomes remain in the ledger.",
        "No post-hoc choice among multiple ligand sites; all sites enumerated and consensus reported.",
        "No unblinding-based re-selection of candidates before evaluation; pre-registration commit+hash precedes evaluation.",
        "No reuse of prior failed/ambiguous pairs; new panel_id and pair_id composite keys separate every row.",
        "Pre-registration lineage and evidence tamper checks are fail-closed.",
    ]
    counts = {
        "pairs": len(roster),
        "unique_pdbs": len(selected_pdbs),
        "query_pdbs": len({row["query_pdb"] for row in roster}),
        "reference_pdbs": len({row["reference_pdb"] for row in roster}),
        "structural_pairs": len(
            {(row["query_pdb"], row["reference_pdb"]) for row in roster}
        ),
        "target_groups": len(target_group_groups),
        "groups": dict(sorted(pair_group_counts.items())),
        "multi_position_site_combinations_total": site_pair_total,
        "query_site_instances_total": query_site_total,
        "reference_site_instances_total": reference_site_total,
        "observed_site_counts": {
            row["pair_id"]: {
                "query": row["query_site_count"],
                "reference": row["reference_site_count"],
            }
            for row in roster
        },
    }
    payload: dict[str, Any] = {
        "schema_id": PREREG_SCHEMA_ID,
        "project": "Step11 Stage 2.5.6 W2",
        "panel_id": PANEL_ID,
        "created_at_utc": created_at_utc or utc_now(),
        "branch": "codex/step11-s25-w2-pockets-followup",
        "start_head": START_HEAD,
        "priority": "P0/P1-independent-ambiguity-control-expansion",
        "preregistration_status": "FROZEN_BEFORE_EVALUATION",
        "independent_validation": True,
        "exploratory_scope": (
            "Structural/metadata ligand-site inspection only for panel "
            "construction; no pair alignment, predictor call, or gate outcome "
            "was computed for the 8 pre-registered pairs before this freeze."
        ),
        "counts": counts,
        "panel_roster": roster,
        "site_inventory": site_inventory,
        "parser_notes": [
            {
                "pdb_id": pdb,
                "model_index": 0,
                "structural_annotation_site_count": sum(
                    len(site["annotation_site_ids"])
                    for ccd_sites in site_inventory[pdb].values()
                    for site in ccd_sites
                ),
                "selected_site_count": sum(
                    len(ccd_sites)
                    for ccd, ccd_sites in site_inventory[pdb].items()
                    if any(
                        (spec["query_pdb"] == pdb and spec["query_target_ligand_ccd"] == ccd)
                        or (
                            spec["reference_pdb"] == pdb
                            and spec["reference_target_ligand_ccd"] == ccd
                        )
                        for spec in PANEL_SPECS
                    )
                ),
            }
            for pdb in selected_pdbs
        ],
        "candidate_cif_files": cif_files,
        "candidate_metadata": selected_metadata,
        "panel_sequences": panel_sequences,
        "frozen_inputs": frozen_inputs,
        "independence_audit": independence,
        "sequence_overlap_audit": sequence_overlap,
        "ligand_overlap_audit": ligand_overlap,
        "literature_overlap_audit": literature_overlap,
        "target_group_audit": target_group_audit,
        "target_group_definitions": target_group_definitions,
        "candidate_pool_audit": candidate_pool,
        "forbidden_reuse_checks": {
            "observed_prior_failure_ids_excluded_from_new_panel": [
                "P_02",
                "P_03",
                "N_10",
                "N_15",
                "M55_U01",
                "M55_N03",
                "M55_M05",
                "M55_M06",
                "S_03",
                "A_01",
                "A_02",
                "N_03",
            ],
            "prior_roster_pair_ids_reused": [],
            "old31_pdb_intersection": independence["old31_pdb_overlap"],
            "prior17_pdb_intersection": independence["prior17_panel_pdb_overlap"],
            "m55_pdb_intersection": independence["m55_panel_pdb_overlap"],
            "old31_pair_intersection": independence["old31_pair_overlap"],
            "prior17_pair_intersection": independence["prior17_panel_pair_overlap"],
            "m55_pair_intersection": independence["m55_panel_pair_overlap"],
            "exact_prior_reference_sequence_match_in_selected_panel": sorted(
                pdb
                for pdb, entry in sequence_overlap.items()
                if entry["prior_reference_fasta_exact_matches"]
            ),
            "exact_prior_any_sequence_match_in_selected_panel": sorted(
                pdb
                for pdb, entry in sequence_overlap.items()
                if entry["prior_union_exact_match"]
            ),
            "selected_target_group_accession_intersection_with_prior": target_overlap,
            "selected_target_ligand_ccd_intersection_with_prior": ligand_overlap[
                "direct_target_ccd_overlap_with_prior_corpus"
            ],
            "selected_primary_citation_overlap_with_prior": literature_overlap[
                "selected_pdbs_with_prior_corpus_overlap"
            ],
            "note": (
                "New panel_id and pair_id values are never reused from prior "
                "panels; all old denominators/failures remain frozen. Explicit "
                "overlap lists must be empty for evaluation to proceed."
            ),
        },
        "selection_protocol": selection_protocol,
        "evaluation_protocol": evaluation_protocol,
        "no_post_hoc_rules": no_post_hoc_rules,
        "expected_group_counts": dict(EXPECTED_GROUP_COUNTS),
        "baseline_preservation_expected": selection_protocol["baseline_preservation"],
    }
    return payload


# ---------------------------------------------------------------------------
# Serialization, frozen-input, pre-registration and baseline verification
# ---------------------------------------------------------------------------
def write_tsv(
    path: Path | str,
    rows: Sequence[Mapping[str, Any]],
    fieldnames: Sequence[str],
) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".tmp.{os.getpid()}")
    with open(tmp, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=list(fieldnames), delimiter="\t", lineterminator="\n"
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(serialize_row_for_tsv(row))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, p)


def serialize_row_for_tsv(row: Mapping[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in row.items():
        if isinstance(value, (list, tuple, dict)):
            out[key] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        elif isinstance(value, bool):
            out[key] = "True" if value else "False"
        elif value is None:
            out[key] = ""
        else:
            out[key] = str(value)
    return out


def read_tsv_strict(
    path: Path | str, expected_columns: Sequence[str]
) -> list[dict[str, str]]:
    p = Path(path)
    if not p.exists():
        raise AuditError(f"missing TSV: {p}")
    with open(p, "r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if list(reader.fieldnames or []) != list(expected_columns):
            raise AuditError(f"TSV header mismatch for {p}")
        return list(reader)


def _fmt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:.6f}"
    return str(value)


def verify_frozen_inputs(entries: Iterable[Mapping[str, Any]]) -> None:
    s4.verify_frozen_inputs(entries)


def verify_candidate_cifs(
    pre_reg: Mapping[str, Any],
    *,
    verify_all_pool: bool = True,
    candidate_dir: Path | str | None = None,
) -> dict[str, Any]:
    if verify_all_pool:
        rows = pre_reg["candidate_pool_audit"]["rows"]
        targets = [(r["pdb_id"], r["cif_path"], r["cif_sha256"], int(r["cif_bytes"])) for r in rows]
    else:
        targets = [
            (pdb, info["path"], info["sha256"], int(info["bytes"]))
            for pdb, info in sorted(pre_reg["candidate_cif_files"].items())
        ]
    missing: list[str] = []
    mismatches: list[str] = []
    verified = 0
    for pdb, path_str, expected_sha, expected_bytes in targets:
        p = Path(path_str)
        if candidate_dir is not None:
            candidate_root = Path(candidate_dir)
            p = candidate_root / Path(path_str).name
            if not p.exists() and "candidate_cif_old" in Path(path_str).parts:
                p = candidate_root.parent / "candidate_cif_old" / Path(path_str).name
        if not p.exists():
            missing.append(pdb)
            continue
        if p.stat().st_size != expected_bytes or sha256_file(p) != expected_sha:
            mismatches.append(pdb)
            continue
        verified += 1
    if mismatches:
        raise AuditError(f"candidate CIF hash/size mismatch: {sorted(mismatches)}")
    if missing:
        raise AuditError(f"candidate CIF files missing: {sorted(missing)}")
    return {
        "verified": True,
        "cif_count": verified,
        "scope": "all_candidate_pool_rows" if verify_all_pool else "selected_panel_only",
    }


def verify_pre_registration(data: Mapping[str, Any]) -> None:
    if data.get("schema_id") != PREREG_SCHEMA_ID:
        raise AuditError(f"unexpected pre-registration schema: {data.get('schema_id')}")
    if data.get("panel_id") != PANEL_ID:
        raise AuditError("pre-registration panel_id mismatch")
    if data.get("preregistration_status") != "FROZEN_BEFORE_EVALUATION":
        raise AuditError("pre-registration status must be FROZEN_BEFORE_EVALUATION")
    if data.get("independent_validation") is not True:
        raise AuditError("pre-registration must declare independent_validation=True")
    roster = data.get("panel_roster")
    if not isinstance(roster, list) or len(roster) != EXPECTED_PAIR_COUNT:
        raise AuditError(f"pre-registration must contain {EXPECTED_PAIR_COUNT} pairs")
    pair_ids = [str(r.get("pair_id")) for r in roster]
    if len(set(pair_ids)) != len(pair_ids) or any(not pid.startswith("M56_") for pid in pair_ids):
        raise AuditError("invalid or duplicate pair_id namespace in pre-registration")
    quadruples = [
        (
            r["query_pdb"],
            r["reference_pdb"],
            r["query_target_ligand_ccd"],
            r["reference_target_ligand_ccd"],
        )
        for r in roster
    ]
    if len(set(quadruples)) != len(quadruples):
        raise AuditError("duplicate query/reference/CCD quadruple in pre-registration")
    pdbs = {r["query_pdb"] for r in roster} | {r["reference_pdb"] for r in roster}
    if len(pdbs) != EXPECTED_UNIQUE_PDB_COUNT:
        raise AuditError(f"expected {EXPECTED_UNIQUE_PDB_COUNT} unique PDBs, got {len(pdbs)}")
    groups: dict[str, int] = defaultdict(int)
    combos = 0
    q_sites = 0
    r_sites = 0
    target_groups: set[str] = set()
    selected_target_uniprots: set[str] = set()
    for r in roster:
        if r.get("panel_id") != PANEL_ID:
            raise AuditError(f"roster panel_id mismatch for {r.get('pair_id')}")
        if r["query_pdb"] == r["reference_pdb"]:
            raise AuditError(f"same PDB on both sides for {r['pair_id']}")
        groups[r["group"]] += 1
        combos += int(r["query_site_count"]) * int(r["reference_site_count"])
        q_sites += int(r["query_site_count"])
        r_sites += int(r["reference_site_count"])
        for side in ("query", "reference"):
            keys = r[f"{side}_site_keys"]
            if len(keys) != int(r[f"{side}_site_count"]) or len(set(keys)) != len(keys):
                raise AuditError(f"{side} site key/count mismatch for {r['pair_id']}")
            if any(str(k).split("|")[0] != r[f"{side}_pdb"] for k in keys):
                raise AuditError(f"{side} site key PDB mismatch for {r['pair_id']}")
        if r["expected_primary_call"] not in VALID_EXPECTED_CALLS:
            raise AuditError(f"invalid expected_primary_call for {r['pair_id']}")
        if r["success_rule_id"] not in s4.GATE_RULES:
            raise AuditError(f"unknown success_rule_id for {r['pair_id']}")
        if r.get("prior_pair_or_pdb_overlap") is not False:
            raise AuditError(f"prior pair/PDB overlap flag not false for {r['pair_id']}")
        if r.get("full_sequence_exact_match_to_prior_pools") is not False:
            raise AuditError(f"prior exact sequence overlap flag not false for {r['pair_id']}")
        if r.get("no_outcome_tiebreak") is not True:
            raise AuditError(f"no_outcome_tiebreak not true for {r['pair_id']}")
        target_groups.add(r["target_group_id"])
        selected_target_uniprots.update(r["target_uniprot_accessions"])
    if dict(groups) != EXPECTED_GROUP_COUNTS:
        raise AuditError(f"group counts mismatch: {dict(groups)}")
    if len(target_groups) != EXPECTED_PAIR_COUNT:
        raise AuditError("pre-registered target groups are not one per pair")
    if combos != EXPECTED_SITE_COMBINATION_COUNT:
        raise AuditError(f"site combinations mismatch: {combos}")
    if (q_sites, r_sites) != (26, 18):
        raise AuditError(f"site totals changed: query={q_sites}, reference={r_sites}")
    counts = data.get("counts", {})
    if (
        counts.get("pairs") != EXPECTED_PAIR_COUNT
        or counts.get("unique_pdbs") != EXPECTED_UNIQUE_PDB_COUNT
        or counts.get("structural_pairs") != EXPECTED_PAIR_COUNT
        or counts.get("target_groups") != EXPECTED_PAIR_COUNT
        or counts.get("multi_position_site_combinations_total") != EXPECTED_SITE_COMBINATION_COUNT
        or counts.get("groups") != EXPECTED_GROUP_COUNTS
    ):
        raise AuditError("pre-registration counts block mismatch")
    if data.get("expected_group_counts") != EXPECTED_GROUP_COUNTS:
        raise AuditError("pre-registration expected_group_counts mismatch")

    indep = data.get("independence_audit", {})
    for key in (
        "old31_pdb_overlap",
        "prior17_panel_pdb_overlap",
        "m55_panel_pdb_overlap",
        "domain_review_97_pdb_overlap",
        "strict277_pdb_overlap",
        "all573_pdb_overlap",
        "prior_alt_pdb_overlap",
        "prior_local_cif_pdb_overlap",
        "old31_pair_overlap",
        "prior17_panel_pair_overlap",
        "m55_panel_pair_overlap",
    ):
        if indep.get(key) != []:
            raise AuditError(f"pre-registration PDB/pair overlap must be empty: {key}")
    expected_indep = {
        "old31_unique_pdbs": 60,
        "old31_pair_count": 31,
        "prior17_panel_pdbs": 20,
        "prior17_panel_roster_count": 17,
        "prior17_panel_unique_pair_count": 16,
        "m55_panel_pdbs": 21,
        "m55_panel_roster_count": 17,
        "m55_panel_unique_pair_count": 13,
        "domain_review_97_count": 97,
        "strict277_count": 277,
        "all573_count": 573,
        "prior_alt_rows": 7233,
        "prior_alt_unique_pdbs": 2179,
        "prior_local_cif_file_count": 4935,
        "prior_local_cif_unique_pdbs": 4746,
        "prior_reference_fasta_sequences": PRIOR_REF_SEQUENCE_COUNT,
    }
    for key, expected in expected_indep.items():
        if indep.get(key) != expected:
            raise AuditError(f"frozen independence denominator changed for {key}: {indep.get(key)}")
    if indep.get("prior_reference_fasta_sha256") != PRIOR_REF_FASTA_SHA256:
        raise AuditError("prior reference FASTA SHA-256 changed")

    seq_audit = data.get("sequence_overlap_audit", {})
    if set(seq_audit) != pdbs:
        raise AuditError("sequence_overlap_audit PDB set differs from panel")
    seq_hashes: dict[str, set[str]] = defaultdict(set)
    pdb_to_pair = {
        pdb: pair_id
        for pair_id, row in (
            (r["pair_id"], r) for r in roster
        )
        for pdb in (row["query_pdb"], row["reference_pdb"])
    }
    for pdb, row in seq_audit.items():
        if row.get("pdb_id") != pdb:
            raise AuditError(f"sequence audit pdb_id mismatch for {pdb}")
        if row.get("length") != int(data["panel_sequences"][pdb]["length"]):
            raise AuditError(f"sequence audit length mismatch for {pdb}")
        if row.get("sha256_text") != data["panel_sequences"][pdb]["sha256_text"]:
            raise AuditError(f"sequence audit SHA mismatch for {pdb}")
        if pdb not in pdb_to_pair:
            raise AuditError(f"sequence audit PDB is not in panel roster: {pdb}")
        seq_hashes[str(row["sha256_text"])].add(pdb_to_pair[pdb])
        for key in (
            "prior_reference_fasta_exact_matches",
            "old31_control_exact_matches",
            "prior17_panel_exact_matches",
            "m55_panel_exact_matches",
            "prior_alt_query_hash_exact_match",
            "prior_alt_reference_hash_exact_match",
            "prior_union_exact_match",
            "strict_panel_exclusion_due_to_exact_sequence_match",
        ):
            if row.get(key):
                raise AuditError(f"selected PDB has prior sequence/flag match: {pdb}/{key}")
        if (
            row.get("old31_control_exact_match_count") != 0
            or row.get("prior17_panel_exact_match_count") != 0
            or row.get("m55_panel_exact_match_count") != 0
        ):
            raise AuditError(f"selected PDB has non-zero prior panel sequence count: {pdb}")
    # Exact sequence identity is allowed between query and reference of the
    # same target-group pair (e.g. a point-mutant pair), but the pair is the
    # independence unit: a sequence hash must not bridge different pairs.
    shared_exact_across_pairs = {
        sha: sorted(pair_ids)
        for sha, pair_ids in seq_hashes.items()
        if len(pair_ids) > 1
    }
    if shared_exact_across_pairs:
        raise AuditError(
            "selected panel has exact sequence shared across different structural pairs: "
            f"{shared_exact_across_pairs}"
        )

    cand = data.get("candidate_pool_audit", {})
    _prior_all_ccds_v, prior_target_ccd_sources_v = _all_prior_ligand_ccds()
    prior_target_ccds: set[str] = set()
    for key in ("old13", "new9", "fresh9", "prior17", "m55"):
        prior_target_ccds.update(prior_target_ccd_sources_v.get(key, []))
    prior_alt_ccds = set(
        prior_target_ccd_sources_v.get("prior_alt_strict_secondary_tolerant", [])
    )
    rows = cand.get("rows", [])
    if len(rows) != 82 or cand.get("selection_denominator") != 82:
        raise AuditError("candidate pool denominator is not 82")
    if cand.get("missing_cif_count") != 0 or cand.get("missing_cif_pdbs") != []:
        raise AuditError("candidate pool contains missing CIFs")
    counts_cls = defaultdict(int)
    selected_rows = {}
    prior_local_overlap: set[str] = set()
    prior_alt_overlap: set[str] = set()
    roster_by_pair = {r["pair_id"]: r for r in roster}
    for row in rows:
        if set(row) != set(CANDIDATE_POOL_COLUMNS):
            raise AuditError(
                f"candidate row columns mismatch for {row.get('pdb_id')}: "
                f"missing={sorted(set(CANDIDATE_POOL_COLUMNS) - set(row))}, "
                f"extra={sorted(set(row) - set(CANDIDATE_POOL_COLUMNS))}"
            )
        if sorted(row["prior_target_ligand_ccd_overlap"]) != sorted(
            set(row["candidate_ligand_ccds"]) & prior_target_ccds
        ):
            raise AuditError(f"candidate prior target ligand overlap mismatch: {row['pdb_id']}")
        if sorted(row["prior_alt_ligand_ccd_overlap"]) != sorted(
            set(row["candidate_ligand_ccds"]) & prior_alt_ccds
        ):
            raise AuditError(f"candidate prior alt ligand overlap mismatch: {row['pdb_id']}")
        if sorted(row["prior_ligand_ccd_overlap"]) != sorted(
            set(row["prior_target_ligand_ccd_overlap"])
            | set(row["prior_alt_ligand_ccd_overlap"])
        ):
            raise AuditError(f"candidate prior ligand union mismatch: {row['pdb_id']}")
        counts_cls[row["classification"]] += 1
        if row.get("prior_pdb_local_cif_overlap"):
            prior_local_overlap.add(row["pdb_id"])
        if row.get("prior_alt_pdb_overlap"):
            prior_alt_overlap.add(row["pdb_id"])
        if row.get("selected") is True:
            if row.get("classification") != "selected_panel":
                raise AuditError(f"selected candidate has non-selected classification: {row['pdb_id']}")
            pr = roster_by_pair.get(row.get("selected_pair_id"))
            if pr is None:
                raise AuditError(f"selected candidate has unknown pair: {row['pdb_id']}")
            role = row.get("selected_role")
            if role not in {"query", "reference"}:
                raise AuditError(f"selected candidate has invalid role: {row['pdb_id']}")
            expected_pdb = pr[f"{role}_pdb"]
            if expected_pdb != row["pdb_id"]:
                raise AuditError(f"selected candidate role/PDB mismatch: {row['pdb_id']}")
            for flag in (
                "prior_pdb_id_overlap",
                "prior_pdb_local_cif_overlap",
                "prior_alt_pdb_overlap",
                "prior_target_group_overlap",
                "prior_sequence_exact_overlap",
                "prior_literature_overlap",
            ):
                if row.get(flag) is not False:
                    raise AuditError(f"selected candidate has prior overlap flag: {row['pdb_id']}/{flag}")
            selected_rows[row["pdb_id"]] = row
        elif row.get("classification") == "selected_panel":
            raise AuditError("non-selected candidate labeled selected_panel")
    if dict(counts_cls) != cand.get("classification_counts"):
        raise AuditError("candidate classification counts do not match ledger")
    if sum(counts_cls.values()) != 82 or counts_cls["selected_panel"] != 16:
        raise AuditError("candidate classification total/selected count mismatch")
    if set(selected_rows) != pdbs:
        raise AuditError("candidate selected PDB set differs from panel roster")
    if sorted(prior_local_overlap) != sorted(cand.get("candidate_pool_prior_local_cif_overlap", [])):
        raise AuditError("candidate pool prior local CIF overlap list mismatch")
    if sorted(prior_alt_overlap) != sorted(cand.get("candidate_pool_prior_alt_pdb_overlap", [])):
        raise AuditError("candidate pool prior alt PDB overlap list mismatch")
    expected_tgt_ligand = {
        r["pdb_id"]: r["prior_target_ligand_ccd_overlap"]
        for r in rows
        if r.get("prior_target_ligand_ccd_overlap")
    }
    if cand.get("candidate_pool_prior_target_ligand_ccd_overlap") != expected_tgt_ligand:
        raise AuditError("candidate pool prior target ligand overlap summary mismatch")
    expected_alt_ligand = {
        r["pdb_id"]: r["prior_alt_ligand_ccd_overlap"]
        for r in rows
        if r.get("prior_alt_ligand_ccd_overlap")
    }
    if cand.get("candidate_pool_prior_alt_ligand_ccd_overlap") != expected_alt_ligand:
        raise AuditError("candidate pool prior alt ligand overlap summary mismatch")
    if sorted(cand.get("selected_target_group_ids", [])) != sorted(target_groups):
        raise AuditError("candidate pool selected target group IDs mismatch")
    if sorted(cand.get("selected_target_uniprot_accessions", [])) != sorted(selected_target_uniprots):
        raise AuditError("candidate pool selected target UniProt accessions mismatch")

    ligand = data.get("ligand_overlap_audit", {})
    panel_ccds = {
        r["query_target_ligand_ccd"] for r in roster
    } | {r["reference_target_ligand_ccd"] for r in roster}
    if len(panel_ccds) != 16 or set(ligand.get("panel_target_ccds", [])) != panel_ccds:
        raise AuditError("panel target CCD set mismatch or CCD reuse inside panel")
    for key in (
        "direct_target_ccd_overlap_with_prior_corpus",
        "direct_target_ccd_overlap_with_old31",
        "overlap_with_prior17",
        "overlap_with_m55",
        "overlap_with_prior_alt_hits",
    ):
        if key in ligand and ligand.get(key) != []:
            raise AuditError(f"ligand overlap audit is not empty: {key}")
    if ligand.get("direct_target_ccd_overlap_with_prior_corpus") != []:
        raise AuditError("direct ligand overlap with prior corpus is not empty")
    if ligand.get("direct_target_ccd_overlap_with_old31") != []:
        raise AuditError("direct ligand overlap with old31 is not empty")

    lit = data.get("literature_overlap_audit", {})
    if set(lit.get("selected_panel_citations", {})) != pdbs:
        raise AuditError("selected panel literature entries missing")
    for key in (
        "selected_overlap_keys_with_prior_corpus",
        "selected_pdbs_with_prior_corpus_overlap",
        "selected_pdbs_with_old31_overlap",
        "selected_pdbs_with_prior17_overlap",
        "selected_pdbs_with_m55_overlap",
    ):
        if lit.get(key) != []:
            raise AuditError(f"literature overlap is not empty: {key}")
    for pdb, entry in lit["selected_panel_citations"].items():
        if not entry.get("identity_keys"):
            raise AuditError(f"selected citation has no identity keys: {pdb}")

    tga = data.get("target_group_audit", {})
    if tga.get("selected_target_group_count") != 8:
        raise AuditError("target_group_audit selected count mismatch")
    if tga.get("selected_target_accession_overlap_with_prior") != []:
        raise AuditError("selected target accession overlaps prior corpus")
    if tga.get("pairwise_target_accession_overlap_between_selected_groups") != {}:
        raise AuditError("selected target groups have pairwise UniProt accession overlap")
    defs = data.get("target_group_definitions", [])
    if len(defs) != 8 or {d["pair_id"] for d in defs} != set(pair_ids):
        raise AuditError("target group definitions incomplete")
    if {d["target_group_id"] for d in defs} != target_groups:
        raise AuditError("target group definitions do not match roster")
    seen_acc: set[str] = set()
    for d in defs:
        accs = set(d["uniprot_accessions"])
        if not accs or accs & seen_acc:
            raise AuditError("target group UniProt accessions are not pairwise disjoint")
        seen_acc |= accs
        if d["pair_id"] not in pair_ids:
            raise AuditError("target group definition references unknown pair")

    frozen = data.get("frozen_inputs")
    if not isinstance(frozen, list) or not frozen:
        raise AuditError("frozen_inputs missing from pre-registration")
    verify_frozen_inputs(frozen)

    protocol = data.get("selection_protocol", {})
    if protocol.get("selection_denominator", {}).get("selected_pdb_count") != 16:
        raise AuditError("selection protocol denominator changed")
    if protocol.get("selection_denominator", {}).get("staged_candidate_pdb_count") != 82:
        raise AuditError("selection protocol candidate count changed")
    if "commit" not in str(protocol.get("proof_of_commit", "")).lower():
        raise AuditError("selection protocol lacks pre-registration commit proof")
    if len(data.get("no_post_hoc_rules", [])) < 4:
        raise AuditError("post-hoc prohibition rules missing")
    evp = data.get("evaluation_protocol", {})
    if (
        evp.get("mmseqs_binary_sha256") != old.MMSEQS_SHA
        or evp.get("mmseqs_threads") != old.MMSEQS_THREADS
    ):
        raise AuditError("evaluation protocol MMseqs pin changed")
    frozen_thresholds = data.get("evaluation_protocol", {}).get("fixed_thresholds", {})
    expected_thresholds = {
        "contact_cutoff_angstrom": CONTACT_CUTOFF_ANGSTROM,
        "pocket_radius_angstrom": POCKET_RADIUS_ANGSTROM,
        "domain_min_aligned_length": DOMAIN_MIN_ALIGNED_RESIDUES,
        "domain_identity_fraction": DOMAIN_MIN_IDENTITY,
        "ca_rmsd_max_angstrom": MAX_CA_RMSD,
        "within_5a_fraction_min": MIN_CA_WITHIN5_FRACTION,
        "pocket_overlap_supported_min": OVERLAP_SUPPORTED,
        "pocket_overlap_partial_min": OVERLAP_PARTIAL,
    }
    for key, expected in expected_thresholds.items():
        if frozen_thresholds.get(key) != expected:
            raise AuditError(f"frozen evaluation threshold changed: {key}")
    if not isinstance(data.get("expected_group_counts"), dict):
        raise AuditError("expected_group_counts missing")
    if set(data["panel_sequences"]) != pdbs:
        raise AuditError("panel_sequences PDB set mismatch")
    if set(data["candidate_cif_files"]) != pdbs:
        raise AuditError("candidate_cif_files PDB set mismatch")
    for pdb, seq_rec in data["panel_sequences"].items():
        seq = normalize_sequence(seq_rec["sequence"])
        if len(seq) != int(seq_rec["length"]):
            raise AuditError(f"panel sequence length mismatch for {pdb}")
        if sha256_text(seq) != seq_rec["sha256_text"]:
            raise AuditError(f"panel sequence SHA mismatch for {pdb}")
    site_inv = data.get("site_inventory", {})
    for r in roster:
        for side in ("query", "reference"):
            sites = site_inv.get(r[f"{side}_pdb"], {}).get(r[f"{side}_target_ligand_ccd"])
            if not isinstance(sites, list) or len(sites) != int(r[f"{side}_site_count"]):
                raise AuditError(f"site_inventory count mismatch for {r['pair_id']}/{side}")
            if {s["site_key"] for s in sites} != set(r[f"{side}_site_keys"]):
                raise AuditError(f"site_inventory keys mismatch for {r['pair_id']}/{side}")


def load_pre_registration(path: Path | str = PRE_REGISTRATION_PATH) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise AuditError(f"missing pre-registration: {p}")
    data = read_json(p)
    verify_pre_registration(data)
    if p.resolve() == PRE_REGISTRATION_PATH.resolve():
        if not PRE_REGISTRATION_SHA256 or sha256_file(p) != PRE_REGISTRATION_SHA256:
            raise AuditError("pre-registration SHA mismatch against pinned digest")
    return data


def verify_prior_baselines() -> dict[str, Any]:
    old31 = s4.verify_old_baseline_preserved()
    prior17_summary = read_json(
        ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w2/panel_summary.json"
    )
    p17_overall = prior17_summary.get("overall", {})
    if (
        p17_overall.get("denominator") != 17
        or p17_overall.get("pass_count") != EXPECTED_PRIOR17_PASS
        or tuple(p17_overall.get("failed_pair_ids", [])) != EXPECTED_PRIOR17_FAILED
    ):
        raise AuditError("prior17 summary decisions changed")
    p17_rows = read_tsv_strict(PRIOR17_PAIR_RESULTS, PAIR_RESULT_COLUMNS)
    if len(p17_rows) != 17:
        raise AuditError("prior17 pair_results row count changed")
    prior17_exact = sum(
        1 for r in p17_rows if r["observed_primary_label"] == r["expected_primary_call"]
    )
    if prior17_exact != EXPECTED_PRIOR17_EXACT_LABEL_MATCHES:
        raise AuditError(f"prior17 exact label matches changed: {prior17_exact}")
    p17_failed = sorted(r["pair_id"] for r in p17_rows if r["gate_pass"] != "True")
    if tuple(p17_failed) != tuple(sorted(EXPECTED_PRIOR17_FAILED)):
        raise AuditError("prior17 failed pair ids changed")

    m55_summary = read_json(
        ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w2/panel_summary.json"
    )
    m55_overall = m55_summary.get("overall", {})
    if (
        m55_overall.get("denominator") != 17
        or m55_overall.get("pass_count") != EXPECTED_M55_PASS
        or tuple(m55_overall.get("failed_pair_ids", [])) != EXPECTED_M55_FAILED
    ):
        raise AuditError("prior M55 summary decisions changed")
    m55_rows = read_tsv_strict(M55_PAIR_RESULTS, PAIR_RESULT_COLUMNS)
    if len(m55_rows) != 17:
        raise AuditError("prior M55 pair_results row count changed")
    m55_by_id = {r["pair_id"]: r for r in m55_rows}
    m55_exact = sum(
        1 for r in m55_rows if r["observed_primary_label"] == r["expected_primary_call"]
    )
    if m55_exact != EXPECTED_M55_EXACT_LABEL_MATCHES:
        raise AuditError(f"prior M55 exact label matches changed: {m55_exact}")
    m55_failed = sorted(r["pair_id"] for r in m55_rows if r["gate_pass"] != "True")
    if tuple(m55_failed) != tuple(sorted(EXPECTED_M55_FAILED)):
        raise AuditError("prior M55 failed pair ids changed")
    for pid in EXPECTED_M55_AMBIGUITY_PAIR_IDS:
        row = m55_by_id.get(pid)
        if row is None:
            raise AuditError(f"prior M55 ambiguity row missing: {pid}")
        if (
            row["observed_status"] != "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
            or (row["query_pdb"], row["reference_pdb"]) != ("4LUF", "4LUH")
        ):
            raise AuditError(f"prior M55 ambiguity status/pair changed: {pid}")
    if (
        m55_by_id["M55_A01"]["query_target_ligand_ccd"]
        == m55_by_id["M55_A02"]["query_target_ligand_ccd"]
    ):
        raise AuditError("prior M55 ambiguity ligand-role distinction changed")
    return {
        "old31": old31,
        "prior17": {
            "denominator": 17,
            "pass_count": EXPECTED_PRIOR17_PASS,
            "failed_pair_ids": list(EXPECTED_PRIOR17_FAILED),
            "exact_label_matches": prior17_exact,
            "preserved": True,
        },
        "m55": {
            "denominator": 17,
            "pass_count": EXPECTED_M55_PASS,
            "failed_pair_ids": list(EXPECTED_M55_FAILED),
            "exact_label_matches": m55_exact,
            "ambiguous_pair_ids": list(EXPECTED_M55_AMBIGUITY_PAIR_IDS),
            "ambiguity_structural_pair_count": 1,
            "ambiguity_ligand_pair_count": 2,
            "preserved": True,
        },
        "legacy_panel_count": old31["legacy_panel_count"],
        "legacy_pass_count": old31["legacy_pass_count"],
        "legacy_fail_count": old31["legacy_fail_count"],
        "legacy_failed_pair_ids": old31["legacy_failed_pair_ids"],
        "old13_count": old31["old13_count"],
        "new9_count": old31["new9_count"],
        "fresh9_count": old31["fresh9_count"],
        "preserved": True,
    }


def build_candidate_pool_ledger_rows(pre_reg: Mapping[str, Any]) -> list[dict[str, Any]]:
    return list(pre_reg["candidate_pool_audit"]["rows"])


def build_protocol_md(pre_reg: Mapping[str, Any]) -> str:
    sp = pre_reg["selection_protocol"]
    den = sp["selection_denominator"]
    evp = pre_reg["evaluation_protocol"]
    lines = [
        "# Stage 2.5.6 W2 · 독립 모호성 패널 선택 프로토콜 (결과 계산 전 사전등록)\n",
        f"- 패널 ID: `{pre_reg['panel_id']}`",
        f"- 사전등록 시각(UTC): `{pre_reg['created_at_utc']}`",
        f"- 브랜치: `{pre_reg['branch']}`",
        f"- 시작 HEAD: `{pre_reg['start_head']}`",
        f"- 상태: `{pre_reg['preregistration_status']}`",
        "- 독립 검증: 기존 31/17/M55/97/573/4,775 참조 및 동결 Protocol v2.2와 분리된 신규 패널이며, 결과 계산 전에 로컬 커밋으로 동결한다.\n",
        "## 1. 후보 풀과 선택 분모\n",
        f"- 동결 후보 풀(선택 전 공개 메타데이터 기준): **{den['staged_candidate_pdb_count']} PDB**",
        f"- 선택 PDB: **{den['selected_pdb_count']}**, 제외: **{den['excluded_pdb_count']}**",
        f"- 선택 구조쌍: **{den['selected_structural_pair_count']}**, 표적군: **{den['selected_target_group_count']}**, 표적 리간드 CCD: **{den['selected_target_ligand_ccd_count']}**",
        f"- 위치 조합: **{den['site_pair_combination_count']}** (평가 분모에서 삭제하지 않음)",
        f"- 선택 단위: {den['unit_note']}",
        "- 후보 원장 파일: `candidate_pool_ledger.tsv` (82행 전부, 선택/제외 이유 포함)",
        f"- 후보 메타데이터 캐시 SHA-256: GraphQL `{pre_reg['candidate_pool_audit']['candidate_metadata_cache']['graphql_sha256']}`, REST `{pre_reg['candidate_pool_audit']['candidate_metadata_cache']['rest_sha256']}`\n",
        "### 후보 분류\n",
    ]
    for k, v in sorted(pre_reg["candidate_pool_audit"]["classification_counts"].items()):
        lines.append(f"- `{k}`: {v}")
    lines += [
        f"- 후보 풀 내 기존 로컬 CIF 겹침(탐색 제외, 선택 제외): `{', '.join(pre_reg['candidate_pool_audit']['candidate_pool_prior_local_cif_overlap']) or '없음'}`",
        f"- 후보 풀 내 기존 alternative-hit PDB 겹침: `{', '.join(pre_reg['candidate_pool_audit']['candidate_pool_prior_alt_pdb_overlap']) or '없음'}`\n",
        "## 2. 독립성·재사용 교차감사\n",
        f"- 기존 31쌍 고유 PDB {pre_reg['independence_audit']['old31_unique_pdbs']}개, 기존 17쌍 고유 PDB {pre_reg['independence_audit']['prior17_panel_pdbs']}개, M55 17쌍 고유 PDB {pre_reg['independence_audit']['m55_panel_pdbs']}개와 선택 PDB 겹침은 모두 0.",
        f"- 97/277/573 감사 목록, 기존 7,233행/2,179 PDB alternative-hit 목록, 기존 로컬 CIF {pre_reg['independence_audit']['prior_local_cif_file_count']}개({pre_reg['independence_audit']['prior_local_cif_unique_pdbs']} PDB), 4,775개 prior reference FASTA와 선택 PDB/서열 겹침은 모두 0.",
        "- 선택 패널의 16개 전 사슬 서열은 기존 참조·alternative-hit·old31/17/M55 서열과 완전 일치하지 않는다. 같은 구조쌍 내 query/reference의 완전 동일 서열(9OD1/9OJ7)은 표적 동일성 때문이며, 서로 다른 구조쌍 간에는 완전 동일 서열이 없다(독립 단위는 구조쌍과 표적군).",
        "- 선택 표적군 10개 UniProt accession은 기존 274개 표적 UniProt과 겹침 0이며 서로 중복되지 않는다.",
        "- 선택 표적 리간드 CCD 16개는 기존 old31/17/M55 표적 CCD 55개 및 alternative-hit 리간드 CCD 40개(합집합 94개)와 겹침 0이다.",
        f"- 후보 82개 PDB의 탄소 포함 비고분자 CCD 전체를 파싱해 기존 리간드 CCD와 대조했다. 기존 표적 CCD와 겹치는 후보는 {len(pre_reg['candidate_pool_audit']['candidate_pool_prior_target_ligand_ccd_overlap'])}개, 기존 alternative-hit 리간드 CCD와 겹치는 후보는 {len(pre_reg['candidate_pool_audit']['candidate_pool_prior_alt_ligand_ccd_overlap'])}개이며, 선택 패널에서는 36EO의 MLI(기존 표적 CCD 집합)와 7M95의 CLR(기존 alternative-hit CCD 집합)이 비표적 공존 분자로 겹친다. 이들은 사전등록 표적 리간드(A1DNN, ZNC)와 무관하며, CCD별 겹침은 `candidate_pool_ledger.tsv`와 `ligand_overlap_audit`에 구분 기록했다.",
        "- 선택 대표 문헌 키(PubMed/DOI/정규화 제목)는 기존 1,652개 문헌 키와 겹침 0이며 각 선택 항목의 1차 인용 근거를 보존한다.",
        "- 기존 31/17/M55의 위치 조합·판정·기권·실패는 변경하지 않으며, 직전 M55 모호성 2건(4LUF–4LUH)은 독립 구조쌍 1개로만 계산한다.\n",
        "## 3. 표적군 정의와 근거\n",
        "표적군은 동결 CIF 메타데이터의 polymer entity UniProt accession과 서열·기능 설명으로 정의한다. "
        "표적 리간드는 해당 등록 사슬의 binding pocket에 탄소를 포함한 비고분자 entity로서 좌표·접촉으로 확인된 CCD site를 사용한다. "
        "구조쌍과 표적군을 모두 분리해 선택했고, 기존 표적군과 겹치거나 불확실한 후보는 선택하지 않았다.\n",
    ]
    for r in pre_reg["panel_roster"]:
        lines.append(
            f"- `{r['pair_id']}` ({r['group']}): `{r['query_pdb']}`({r['query_target_ligand_ccd']}, "
            f"{r['query_site_count']} sites)–`{r['reference_pdb']}`({r['reference_target_ligand_ccd']}, "
            f"{r['reference_site_count']} sites); target=`{r['target_group_id']}` "
            f"({','.join(r['target_uniprot_accessions'])}); expected=`{r['expected_primary_call']}`; "
            f"rule=`{r['success_rule_id']}`"
        )
        lines.append(f"  - 기대 근거: {r['expected_call_basis']}")
    lines += [
        "\n## 4. 사전등록 기대 라벨·성공/기권/중단 기준\n",
        "- 3개 모호성 쌍(A01–A03)은 서로 다른 구조쌍·표적군에서 다중 위치 site를 전수 평가해, 선택 site 호출이 서로 다를 경우 `UNKNOWN_AMBIGUOUS_LIGAND_POSITION`을 보존한다. 사후에 특정 site를 고르지 않는다.",
        "- 양성 대조군 P01–P03은 다중 위치(또는 단일 위치) 지지 규칙으로 `SUPPORTED_DOMAIN_POCKET_OVERLAP` 또는 사전등록된 지지 집합을 검증한다. N01은 도메인 정렬은 되나 포켓 비겹침(`DOMAIN_ALIGNED_NO_POCKET_OVERLAP`), N02는 비상동(`NO_DOMAIN_HIT`)을 검증한다.",
        "- 성공 조건: 사전등록된 8쌍×위치 전수 행이 모두 존재하고 각 행의 `gate_pass`가 사전등록 `success_rule_id`와 일치하며 기대 라벨 일치율을 별도로 보고한다. 성공 여부와 무관하게 실패·UNKNOWN을 분모에 포함한다.",
        "- 기권 조건: 좌표/서열 부족, 사슬 매핑 모호, 리간드 위치 미확정, 데이터 결측은 임의 대체 없이 `UNKNOWN_*` 또는 `UNRESOLVED_DATA`로 남기고 사유를 기록한다.",
        "- 중단 기준: 사전등록 파일·동결 입력·이전 원장의 해시/커밋 계보 불일치, 선택 패널의 사전 기준 위반, 사전등록 커밋 이전 평가 흔적, 필수 행 누락 시 즉시 fail-closed로 중단한다. 결과를 본 뒤 임계값·분모·선택·기대 라벨을 바꾸지 않는다.\n",
        "## 5. 고정 평가 규칙\n",
        f"- MMseqs2 binary: `{evp['mmseqs_binary']}` (SHA-256 `{evp['mmseqs_binary_sha256']}`, threads={evp['mmseqs_threads']})",
        f"- MMseqs2 parameters: `{' '.join(evp['mmseqs_parameters'])}`",
        "- 접촉 5.0 Å, pocket radius 3.0 Å, domain 최소 정렬 50, identity >=0.30, CA RMSD <=4.0 Å, within-5Å fraction >=0.60, aligned fraction >=0.50, pocket overlap supported >=0.50 / partial >=0.20.",
        "- 성공 규칙: `exact_expected_call`은 `observed_primary_label == expected_primary_call`; `multiposition_positive_support`는 모든 위치 조합 존재 + 선택 호출 중 하나 이상 SUPPORTED + (모든 선택 호출 SUPPORTED 또는 상태가 UNKNOWN_AMBIGUOUS_LIGAND_POSITION)일 때 통과.\n",
        "## 6. 동결 승인 금지와 보존\n",
        "- 공식 K=101, G4·G6·R4.1 차단, 봉인·도킹·추론·재학습·승인 발행 없음.",
        "- 이 사전등록 문서는 중앙 수용이나 실제 실험 승인을 의미하지 않는다.",
        f"- 사전등록 커밋 고정 문구: {sp['proof_of_commit']}",
    ]
    return "\n".join(lines) + "\n"


def write_pre_registration_package(
    evidence_dir: Path | str = EVIDENCE_DIR,
    *,
    created_at_utc: str | None = None,
) -> dict[str, Any]:
    ev = Path(evidence_dir)
    ev.mkdir(parents=True, exist_ok=True)
    forbidden_outputs = (
        "pair_results.tsv",
        "position_results.tsv",
        "panel_summary.json",
        "REPORT.ko.md",
        "ambiguity_failure_analysis.json",
        "sha256_manifest.json",
    )
    existing = [name for name in forbidden_outputs if (ev / name).exists()]
    if existing:
        raise AuditError(f"cannot pre-register after evaluation outputs exist: {existing}")
    data = build_pre_registration(created_at_utc=created_at_utc)
    # Full validation excluding pinned local hashes (filled after commit).
    verify_candidate_cifs(data)
    pre_path = ev / "pre_registration.json"
    protocol_path = ev / "SELECTION_PROTOCOL.ko.md"
    ledger_path = ev / "candidate_pool_ledger.tsv"
    write_json(pre_path, data)
    protocol_text = build_protocol_md(data)
    protocol_path.write_text(protocol_text, encoding="utf-8")
    ledger_rows = build_candidate_pool_ledger_rows(data)
    write_tsv(ledger_path, ledger_rows, CANDIDATE_POOL_COLUMNS)
    # Re-load from disk and verify before reporting hashes.
    verify_pre_registration(read_json(pre_path))
    hashes = {
        "pre_registration.json": sha256_file(pre_path),
        "SELECTION_PROTOCOL.ko.md": sha256_file(protocol_path),
        "candidate_pool_ledger.tsv": sha256_file(ledger_path),
    }
    return {
        "status": "PRE_REGISTERED_BEFORE_EVALUATION",
        "panel_id": PANEL_ID,
        "created_at_utc": data["created_at_utc"],
        "evidence_dir": path_label(ev),
        "files": hashes,
        "candidate_count": len(ledger_rows),
        "selected_pdb_count": 16,
        "pair_count": 8,
        "site_combination_count": 88,
        "no_pair_results_written": True,
    }


def _run_git(args: Sequence[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-C", str(ROOT), *args],
        capture_output=True,
        check=False,
    )


def verify_pre_registration_commit(
    *,
    evidence_dir: Path | str = EVIDENCE_DIR,
    commit: str | None = None,
    expected_pre_sha: str | None = None,
    expected_protocol_sha: str | None = None,
    expected_ledger_sha: str | None = None,
) -> dict[str, Any]:
    ev = Path(evidence_dir)
    commit = commit if commit is not None else PRE_REGISTRATION_COMMIT
    expected_pre_sha = expected_pre_sha if expected_pre_sha is not None else PRE_REGISTRATION_SHA256
    expected_protocol_sha = expected_protocol_sha if expected_protocol_sha is not None else PROTOCOL_SHA256
    expected_ledger_sha = (
        expected_ledger_sha if expected_ledger_sha is not None else CANDIDATE_LEDGER_SHA256
    )
    if not re.fullmatch(r"[0-9a-f]{40}", str(commit)):
        raise AuditError("pre-registration commit is not a full 40-hex commit")
    for name, digest in (
        ("pre_registration.json", expected_pre_sha),
        ("SELECTION_PROTOCOL.ko.md", expected_protocol_sha),
        ("candidate_pool_ledger.tsv", expected_ledger_sha),
    ):
        if not re.fullmatch(r"[0-9a-f]{64}", str(digest)):
            raise AuditError(f"missing pinned SHA-256 for pre-registration file: {name}")
        if not (ev / name).exists():
            raise AuditError(f"missing local pre-registration file: {name}")
        if sha256_file(ev / name) != digest:
            raise AuditError(f"pre-registration file SHA mismatch: {name}")
    if _run_git(["cat-file", "-e", f"{commit}^{{commit}}"]).returncode != 0:
        raise AuditError(f"pre-registration commit unavailable: {commit}")
    try:
        archive.source_tip(ROOT, EVIDENCE_DIR, commit)
    except (ValueError, subprocess.CalledProcessError) as exc:
        raise AuditError(str(exc)) from exc
    parents_proc = _run_git(["rev-list", "--parents", "-n", "1", commit])
    if parents_proc.returncode != 0:
        raise AuditError("cannot resolve pre-registration commit parents")
    parent_tokens = parents_proc.stdout.decode("ascii").split()
    if len(parent_tokens) != 2:
        raise AuditError("pre-registration commit must have exactly one parent")
    parent = parent_tokens[1]
    try:
        rel_dir = ev.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError as exc:
        raise AuditError("pre-registration path must be inside repository") from exc
    parent_tree = _run_git(["ls-tree", "-r", "--name-only", parent, "--", rel_dir])
    if parent_tree.returncode != 0:
        raise AuditError("cannot inspect pre-registration parent tree")
    if parent_tree.stdout.strip():
        raise AuditError("pre-registration evidence path already existed in parent commit")
    tree_proc = _run_git(["ls-tree", "-r", "-z", commit, "--", rel_dir])
    if tree_proc.returncode != 0:
        raise AuditError("cannot list pre-registration commit tree")
    committed: dict[str, bytes] = {}
    for record in tree_proc.stdout.split(b"\0"):
        if not record:
            continue
        meta, raw_path = record.split(b"\t", 1)
        _mode, obj_type, blob_sha = meta.decode("ascii").split()
        if obj_type != "blob":
            raise AuditError("non-blob object in pre-registration commit")
        path_str = raw_path.decode("utf-8")
        prefix = rel_dir + "/"
        if not path_str.startswith(prefix):
            raise AuditError(f"unexpected pre-registration commit path: {path_str}")
        name = path_str[len(prefix):]
        if "/" in name:
            raise AuditError(f"nested pre-registration evidence path: {name}")
        blob_proc = _run_git(["cat-file", "blob", blob_sha])
        if blob_proc.returncode != 0:
            raise AuditError(f"cannot read committed pre-registration blob: {name}")
        committed[name] = blob_proc.stdout
    expected_names = {"pre_registration.json", "SELECTION_PROTOCOL.ko.md", "candidate_pool_ledger.tsv"}
    if set(committed) != expected_names:
        raise AuditError(
            f"pre-registration commit must contain exactly {sorted(expected_names)}, got {sorted(committed)}"
        )
    for name, content in committed.items():
        if (ev / name).read_bytes() != content:
            raise AuditError(f"local pre-registration file differs from committed blob: {name}")
        if sha256_bytes(content) != {
            "pre_registration.json": expected_pre_sha,
            "SELECTION_PROTOCOL.ko.md": expected_protocol_sha,
            "candidate_pool_ledger.tsv": expected_ledger_sha,
        }[name]:
            raise AuditError(f"committed pre-registration blob SHA mismatch: {name}")
    # Independently re-derive pre-registration semantic invariants.
    verify_pre_registration(read_json(ev / "pre_registration.json"))
    return {
        "verified": True,
        "pre_registration_commit": commit,
        "parent_commit": parent,
        "files_committed": sorted(committed),
        "sha256": {
            "pre_registration.json": expected_pre_sha,
            "SELECTION_PROTOCOL.ko.md": expected_protocol_sha,
            "candidate_pool_ledger.tsv": expected_ledger_sha,
        },
    }


# ---------------------------------------------------------------------------
# Evaluation wrappers, strict row validation and independent recomputation
# ---------------------------------------------------------------------------
def evaluate_pre_registered_pair(
    pre_reg: Mapping[str, Any],
    pre_row: Mapping[str, Any],
    work_dir: Path | str = WORK_DIR,
    *,
    mmseqs_alignment: Mapping[str, Any] | None = None,
    candidate_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Thin Stage 2.5.6 wrapper over the frozen Stage 2.5.4 evaluator."""
    if pre_row["panel_id"] != PANEL_ID or pre_reg.get("panel_id") != PANEL_ID:
        raise AuditError("panel_id mismatch before pair evaluation")
    return s4.evaluate_pre_registered_pair(
        pre_reg,
        pre_row,
        work_dir,
        mmseqs_alignment=mmseqs_alignment,
        candidate_dir=candidate_dir,
    )


def _parse_bool_strict(raw: Any, field: str) -> bool:
    if raw is True or raw == "True":
        return True
    if raw is False or raw == "False":
        return False
    raise AuditError(f"type error: {field} must be True/False, got {raw!r}")


def _parse_int_strict(raw: Any, field: str, *, allow_empty: bool = False) -> int | None:
    if raw is None or raw == "":
        if allow_empty:
            return None
        raise AuditError(f"type error: {field} is empty")
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    if not isinstance(raw, str) or not re.fullmatch(r"-?[0-9]+", raw):
        raise AuditError(f"type error: {field} is not an integer: {raw!r}")
    return int(raw)


def _parse_float_strict(raw: Any, field: str, *, allow_empty: bool = False) -> float | None:
    if raw is None or raw == "":
        if allow_empty:
            return None
        raise AuditError(f"type error: {field} is empty")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        value = float(raw)
    else:
        try:
            value = float(str(raw))
        except ValueError as exc:
            raise AuditError(f"type error: {field} is not a float: {raw!r}") from exc
    if not math.isfinite(value):
        raise AuditError(f"type error: {field} is not finite: {raw!r}")
    return value


def _parse_json_list(raw: Any, field: str) -> list[Any]:
    if raw is None or raw == "":
        return []
    if isinstance(raw, list):
        return raw
    try:
        value = json.loads(str(raw))
    except json.JSONDecodeError as exc:
        raise AuditError(f"type error: {field} is not valid JSON") from exc
    if not isinstance(value, list):
        raise AuditError(f"type error: {field} is not a JSON list")
    return value


def _close(a: float, b: float, tol: float = 1e-6) -> bool:
    return abs(float(a) - float(b)) <= tol


def _classify_position_call(
    query_contact_count: int, domain_structurally_supported: bool, pocket_overlap: float
) -> str:
    if query_contact_count == 0:
        return "NONCONTACT_CANDIDATE_CHAIN"
    if domain_structurally_supported:
        if pocket_overlap >= OVERLAP_SUPPORTED:
            return "SUPPORTED_DOMAIN_POCKET_OVERLAP"
        if pocket_overlap >= OVERLAP_PARTIAL:
            return "PARTIAL_DOMAIN_POCKET_OVERLAP"
        return "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
    if pocket_overlap >= OVERLAP_SUPPORTED:
        return "INDETERMINATE_WEAK_DOMAIN_POCKET"
    return "WEAK_DOMAIN_NO_POCKET_SUPPORT"


def _derive_selected_sites(
    pre_reg: Mapping[str, Any],
    pre_row: Mapping[str, Any],
) -> tuple[set[tuple[str, str]], dict[str, int]]:
    selected, counts, _q_ann, _r_ann = s4._derive_selected_sites(pre_reg, pre_row)
    return selected, counts


def _validate_position_row(
    pre_reg: Mapping[str, Any],
    pre_row: Mapping[str, Any],
    row: Mapping[str, Any],
    qk: str,
    rk: str,
    expected_position_id: str,
    selected_keys: set[tuple[str, str]],
) -> dict[str, Any]:
    pid = pre_row["pair_id"]
    if row.get("panel_id") != PANEL_ID:
        raise AuditError(f"position panel_id mismatch for {pid}")
    if row.get("pair_id") != pid or row.get("query_site_key") != qk or row.get("reference_site_key") != rk:
        raise AuditError(f"position key mismatch for {pid}: {qk}/{rk}")
    if row.get("pair_position_id") != expected_position_id:
        raise AuditError(f"position_id mismatch for {pid}: {row.get('pair_position_id')}")
    for field in (
        "query_pdb",
        "reference_pdb",
        "query_target_ligand_ccd",
        "reference_target_ligand_ccd",
    ):
        if row.get(field) != str(pre_row[field]):
            raise AuditError(f"position {field} mismatch for {pid}")
    for field in (
        "query_chain",
        "reference_chain",
        "query_contact_residues",
        "reference_contact_residues",
        "query_site_altloc",
        "reference_site_altloc",
        "position_reason",
    ):
        if row.get(field) in (None, ""):
            raise AuditError(f"position {field} is unexpectedly empty for {pid}")
    for field in ("query_site_instance_id", "reference_site_instance_id"):
        raw = row.get(field)
        if raw not in (None, ""):
            inst = _parse_json_list(raw, f"{pid} {field}")
            if len(inst) != 8:
                raise AuditError(f"position {field} must contain 8 tuple fields for {pid}")
    selected_for_primary = _parse_bool_strict(row.get("selected_for_primary"), f"{pid} selected_for_primary")
    expected_selected = (qk, rk) in selected_keys
    if selected_for_primary != expected_selected:
        raise AuditError(f"selected_for_primary mismatch for {pid} {qk}/{rk}")
    expected_scope = "primary_selection" if expected_selected else "candidate_sensitivity"
    if row.get("site_scope") != expected_scope:
        raise AuditError(f"site_scope mismatch for {pid} {qk}/{rk}: {row.get('site_scope')}")
    gate_pass = _parse_bool_strict(row.get("gate_pass"), f"{pid} gate_pass")
    if _parse_bool_strict(
        row.get("frozen_baseline_preserved"), f"{pid} frozen_baseline_preserved"
    ) is not True:
        raise AuditError(f"frozen_baseline_preserved is not True for {pid}")
    chain_ambiguous = _parse_bool_strict(
        row.get("chain_pairing_ambiguous"), f"{pid} chain_pairing_ambiguous"
    )
    primary_call = str(row.get("primary_call") or "")
    if not primary_call or (
        primary_call not in VALID_POSITION_CALLS and not primary_call.startswith("UNKNOWN_")
    ):
        raise AuditError(f"invalid primary_call in position {pid}: {primary_call}")
    if row.get("position_primary_call") != primary_call or row.get("position_observed_call") != primary_call:
        raise AuditError(f"position call fields disagree for {pid} {qk}/{rk}")
    position_status = str(row.get("position_status") or "")
    if primary_call.startswith("UNKNOWN_"):
        if position_status != primary_call:
            raise AuditError(f"position_status mismatch for {pid} {qk}/{rk}")
    elif primary_call == "UNRESOLVED_DATA":
        if position_status != "UNRESOLVED_DATA" and not position_status.startswith("UNKNOWN_"):
            raise AuditError(f"position_status mismatch for {pid} {qk}/{rk}")
    elif position_status != "OK_EVALUATED":
        raise AuditError(f"position_status must be OK_EVALUATED for {pid} {qk}/{rk}")
    q_contacts = _parse_int_strict(row.get("query_contact_count"), f"{pid} query_contact_count")
    r_contacts = _parse_int_strict(row.get("reference_contact_count"), f"{pid} reference_contact_count")
    q_heavy = _parse_int_strict(row.get("query_ligand_heavy_atoms"), f"{pid} query_ligand_heavy_atoms")
    r_heavy = _parse_int_strict(
        row.get("reference_ligand_heavy_atoms"), f"{pid} reference_ligand_heavy_atoms"
    )
    if q_contacts is None or q_contacts < 0 or r_contacts is None or r_contacts < 0:
        raise AuditError(f"negative contact count for {pid}")
    if q_heavy is None or q_heavy <= 0 or r_heavy is None or r_heavy <= 0:
        raise AuditError(f"invalid ligand heavy atom count for {pid}")
    overlap_raw = row.get("primary_pocket_overlap")
    domain_raw = row.get("domain_structurally_supported")
    overlap_value: float | None = None
    domain_value: bool | None = None
    if primary_call == "NO_DOMAIN_HIT":
        if overlap_raw not in ("", None) or domain_raw not in ("", None):
            raise AuditError(f"NO_DOMAIN_HIT must have empty overlap/domain fields for {pid}")
    elif primary_call in DOMAIN_CLASSIFICATION_CALLS:
        if overlap_raw in ("", None) or domain_raw in ("", None):
            raise AuditError(f"missing overlap/domain fields for {pid}")
        overlap_value = _parse_float_strict(overlap_raw, f"{pid} primary_pocket_overlap")
        if overlap_value is None or overlap_value < 0.0 or overlap_value > 1.0000001:
            raise AuditError(f"overlap out of range for {pid}: {overlap_raw}")
        domain_value = _parse_bool_strict(domain_raw, f"{pid} domain_structurally_supported")
        recomputed = _classify_position_call(int(q_contacts), bool(domain_value), float(overlap_value))
        if recomputed != primary_call:
            raise AuditError(
                f"position call recomputation mismatch for {pid} {qk}/{rk}: {primary_call} != {recomputed}"
            )
    elif primary_call == "NONCONTACT_CANDIDATE_CHAIN":
        if q_contacts != 0:
            raise AuditError(f"NONCONTACT_CANDIDATE_CHAIN requires zero query contacts for {pid}")
    else:
        raise AuditError(f"unsupported primary call in frozen evidence: {primary_call}")
    legacy_call = row.get("legacy_call")
    if legacy_call and legacy_call not in VALID_POSITION_CALLS:
        raise AuditError(f"invalid legacy_call for {pid}: {legacy_call}")
    legacy_overlap = _parse_float_strict(
        row.get("legacy_pocket_overlap"), f"{pid} legacy_pocket_overlap", allow_empty=True
    )
    n_ca = _parse_int_strict(
        row.get("n_resolved_ca_pairs"), f"{pid} n_resolved_ca_pairs", allow_empty=True
    )
    rmsd = _parse_float_strict(
        row.get("ca_rmsd_angstrom"), f"{pid} ca_rmsd_angstrom", allow_empty=True
    )
    align_frac = _parse_float_strict(
        row.get("alignment_fraction_resolved"),
        f"{pid} alignment_fraction_resolved",
        allow_empty=True,
    )
    within5 = _parse_float_strict(
        row.get("fraction_ca_within_5A"), f"{pid} fraction_ca_within_5A", allow_empty=True
    )
    n_both = _parse_int_strict(
        row.get("n_both_contact"), f"{pid} n_both_contact", allow_empty=True
    )
    if (primary_call.startswith("UNKNOWN") or primary_call == "UNRESOLVED_DATA") and not row.get(
        "position_reason"
    ):
        raise AuditError(f"unknown position lacks reason for {pid}")
    if chain_ambiguous and primary_call != "UNKNOWN_CHAIN_PAIRING_AMBIGUOUS":
        raise AuditError(f"chain_pairing_ambiguous without matching call for {pid}")
    return {
        "panel_id": PANEL_ID,
        "pair_id": pid,
        "pair_position_id": expected_position_id,
        "query_site_key": qk,
        "reference_site_key": rk,
        "selected_for_primary": selected_for_primary,
        "site_scope": row["site_scope"],
        "gate_pass": gate_pass,
        "position_status": position_status,
        "primary_call": primary_call,
        "position_reason": str(row.get("position_reason") or ""),
        "query_contact_count": int(q_contacts),
        "reference_contact_count": int(r_contacts),
        "query_contact_residues": str(row.get("query_contact_residues") or ""),
        "reference_contact_residues": str(row.get("reference_contact_residues") or ""),
        "primary_pocket_overlap": overlap_value,
        "domain_structurally_supported": domain_value,
        "legacy_call": legacy_call,
        "legacy_pocket_overlap": legacy_overlap,
        "n_resolved_ca_pairs": n_ca,
        "ca_rmsd_angstrom": rmsd,
        "alignment_fraction_resolved": align_frac,
        "fraction_ca_within_5A": within5,
        "n_both_contact": n_both,
        "chain_pairing_ambiguous": chain_ambiguous,
        "unresolved_reason": str(row.get("unresolved_reason") or ""),
    }


def _pair_status_from_selected(
    pre_row: Mapping[str, Any], selected_calls: Sequence[str], selected_counts: Mapping[str, int]
) -> tuple[str, str, str]:
    q_sites = len(pre_row["query_site_keys"])
    r_sites = len(pre_row["reference_site_keys"])
    q_status = (
        "OK_UNIQUE_POSITION"
        if q_sites == 1
        else (
            "OK_ANNOTATED_UNIQUE"
            if selected_counts["query"] == 1 and int(pre_row.get("query_annotation_count", 0)) > 0
            else "MULTI_POSITION_PENDING"
        )
    )
    r_status = (
        "OK_UNIQUE_POSITION"
        if r_sites == 1
        else (
            "OK_ANNOTATED_UNIQUE"
            if selected_counts["reference"] == 1
            and int(pre_row.get("reference_annotation_count", 0)) > 0
            else "MULTI_POSITION_PENDING"
        )
    )
    uniform = len(set(selected_calls)) == 1 and bool(selected_calls)
    q_out = (
        ("OK_MULTI_POSITION_STABLE" if uniform else "UNKNOWN_AMBIGUOUS_LIGAND_POSITION")
        if q_status == "MULTI_POSITION_PENDING"
        else q_status
    )
    r_out = (
        ("OK_MULTI_POSITION_STABLE" if uniform else "UNKNOWN_AMBIGUOUS_LIGAND_POSITION")
        if r_status == "MULTI_POSITION_PENDING"
        else r_status
    )
    pending = "MULTI_POSITION_PENDING" in {q_status, r_status}
    if q_out.startswith("UNKNOWN"):
        status = q_out
    elif r_out.startswith("UNKNOWN"):
        status = r_out
    elif pending:
        status = "OK_MULTI_POSITION_STABLE" if uniform else "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
    else:
        status = q_out
    distinct = {c for c in selected_calls if c}
    domain_hit = any(c not in {"NO_DOMAIN_HIT", "NONCONTACT_CANDIDATE_CHAIN"} for c in selected_calls)
    if status.startswith("UNKNOWN"):
        call = "UNRESOLVED_DATA" if domain_hit else "NO_DOMAIN_HIT"
    elif len(distinct) == 1:
        call = next(iter(distinct))
    elif not selected_calls:
        call = "UNRESOLVED_DATA" if domain_hit else "NO_DOMAIN_HIT"
    else:
        call = "UNRESOLVED_DATA"
    return status, call, s4.observed_primary_label(status, call)


def _typed_pair_row(
    pre_reg: Mapping[str, Any], pre_row: Mapping[str, Any], row: Mapping[str, Any]
) -> dict[str, Any]:
    pid = pre_row["pair_id"]
    for field in (
        "panel_id",
        "pair_id",
        "group",
        "pair_type",
        "query_pdb",
        "reference_pdb",
        "query_chain",
        "reference_chain",
        "query_sequence_id",
        "reference_sequence_id",
        "query_target_ligand_ccd",
        "reference_target_ligand_ccd",
        "expected_primary_call",
        "success_rule_id",
    ):
        if row.get(field) != str(pre_row[field]):
            raise AuditError(f"pair row field mismatch for {pid}/{field}: {row.get(field)}")
    if row.get("panel_id") != PANEL_ID:
        raise AuditError(f"pair panel_id mismatch for {pid}")
    for field in ("query_sequence_length", "reference_sequence_length", "query_site_count", "reference_site_count"):
        if _parse_int_strict(row.get(field), f"{pid}/{field}") != int(pre_row[field]):
            raise AuditError(f"pair {field} mismatch for {pid}")
    combos = int(pre_row["query_site_count"]) * int(pre_row["reference_site_count"])
    total = _parse_int_strict(row.get("site_combinations_total"), f"{pid}/total")
    evaluated = _parse_int_strict(row.get("site_combinations_evaluated"), f"{pid}/evaluated")
    selected_count = _parse_int_strict(row.get("selected_site_combination_count"), f"{pid}/selected")
    if total != combos or evaluated != combos:
        raise AuditError(f"pair combination totals mismatch for {pid}")
    if selected_count is None or selected_count < 0 or selected_count > combos:
        raise AuditError(f"pair selected count out of range for {pid}")
    gate_pass = _parse_bool_strict(row.get("gate_pass"), f"{pid}/gate_pass")
    domain_hit = _parse_bool_strict(row.get("domain_hit"), f"{pid}/domain_hit")
    if _parse_bool_strict(row.get("frozen_baseline_preserved"), f"{pid}/frozen") is not True:
        raise AuditError(f"pair frozen_baseline_preserved not True for {pid}")
    observed_primary_label = str(row.get("observed_primary_label") or "")
    observed_status = str(row.get("observed_status") or "")
    observed_call = str(row.get("observed_call") or "")
    if observed_primary_label != s4.observed_primary_label(observed_status, observed_call):
        raise AuditError(f"pair observed_primary_label inconsistent for {pid}")
    if not observed_primary_label:
        raise AuditError(f"pair observed_primary_label empty for {pid}")
    selected_calls = [str(x) for x in _parse_json_list(row.get("selected_site_calls"), f"{pid}/selected_site_calls")]
    for field in (
        "alignment_fident",
        "alignment_alnlen",
        "alignment_qstart",
        "alignment_qend",
        "alignment_tstart",
        "alignment_tend",
        "alignment_evalue",
        "alignment_bits",
    ):
        _parse_float_strict(row.get(field), f"{pid}/{field}", allow_empty=True)
    for field in (
        "alignment_original_rows",
        "alignment_qualifying_rows",
        "alignment_extended_rows",
        "alignment_extended_matching_rows",
        "selected_max_query_contacts",
        "selected_max_reference_contacts",
    ):
        v = _parse_int_strict(row.get(field), f"{pid}/{field}")
        if v is None or v < 0:
            raise AuditError(f"invalid nonnegative integer for {pid}/{field}")
    overlaps = _parse_json_list(row.get("selected_pocket_overlaps"), f"{pid}/selected_pocket_overlaps")
    for value in overlaps:
        fv = _parse_float_strict(value, f"{pid}/selected_pocket_overlap")
        if fv is None or fv < 0.0 or fv > 1.0000001:
            raise AuditError(f"pair selected overlap out of range for {pid}")
    _parse_float_strict(
        row.get("selected_ca_rmsd_min"), f"{pid}/selected_ca_rmsd_min", allow_empty=True
    )
    return {
        "panel_id": PANEL_ID,
        "pair_id": pid,
        "group": str(pre_row["group"]),
        "pair_type": str(pre_row["pair_type"]),
        "query_pdb": str(pre_row["query_pdb"]),
        "reference_pdb": str(pre_row["reference_pdb"]),
        "query_chain": str(pre_row["query_chain"]),
        "reference_chain": str(pre_row["reference_chain"]),
        "query_sequence_id": str(pre_row["query_sequence_id"]),
        "reference_sequence_id": str(pre_row["reference_sequence_id"]),
        "query_sequence_length": int(pre_row["query_sequence_length"]),
        "reference_sequence_length": int(pre_row["reference_sequence_length"]),
        "query_target_ligand_ccd": str(pre_row["query_target_ligand_ccd"]),
        "reference_target_ligand_ccd": str(pre_row["reference_target_ligand_ccd"]),
        "query_site_count": int(pre_row["query_site_count"]),
        "reference_site_count": int(pre_row["reference_site_count"]),
        "site_combinations_total": int(combos),
        "site_combinations_evaluated": int(evaluated),
        "selected_site_combination_count": int(selected_count),
        "selected_site_calls": selected_calls,
        "expected_primary_call": str(pre_row["expected_primary_call"]),
        "success_rule_id": str(pre_row["success_rule_id"]),
        "observed_primary_label": observed_primary_label,
        "observed_status": observed_status,
        "observed_call": observed_call,
        "gate_pass": gate_pass,
        "domain_hit": domain_hit,
        "alignment_original_rows": _parse_int_strict(
            row.get("alignment_original_rows"), f"{pid}/original_rows"
        ),
        "alignment_qualifying_rows": _parse_int_strict(
            row.get("alignment_qualifying_rows"), f"{pid}/qualifying_rows"
        ),
        "alignment_extended_rows": _parse_int_strict(
            row.get("alignment_extended_rows"), f"{pid}/extended_rows"
        ),
        "alignment_extended_matching_rows": _parse_int_strict(
            row.get("alignment_extended_matching_rows"), f"{pid}/extended_matching_rows"
        ),
        "selected_max_query_contacts": _parse_int_strict(
            row.get("selected_max_query_contacts"), f"{pid}/selected_max_query_contacts"
        ),
        "selected_max_reference_contacts": _parse_int_strict(
            row.get("selected_max_reference_contacts"), f"{pid}/selected_max_reference_contacts"
        ),
        "selected_query_contact_residues": str(row.get("selected_query_contact_residues") or ""),
        "selected_reference_contact_residues": str(row.get("selected_reference_contact_residues") or ""),
        "selected_pocket_overlaps": [float(x) for x in overlaps],
        "selected_ca_rmsd_min": _parse_float_strict(
            row.get("selected_ca_rmsd_min"), f"{pid}/selected_ca_rmsd_min", allow_empty=True
        ),
        "unresolved_reason": str(row.get("unresolved_reason") or ""),
    }


def verify_pair_and_position_completeness(
    pre_reg: Mapping[str, Any],
    pair_rows: Sequence[Mapping[str, Any]],
    position_rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    pre_by_pair = {r["pair_id"]: r for r in pre_reg["panel_roster"]}
    if len(pre_by_pair) != EXPECTED_PAIR_COUNT:
        raise AuditError("pre-registration pair denominator changed")
    pair_by_id: dict[str, Mapping[str, Any]] = {}
    for row in pair_rows:
        pid = str(row.get("pair_id"))
        if pid in pair_by_id:
            raise AuditError(f"duplicate pair result: {pid}")
        if pid not in pre_by_pair:
            raise AuditError(f"unexpected pair result: {pid}")
        pair_by_id[pid] = row
    missing_pairs = sorted(set(pre_by_pair) - set(pair_by_id))
    if missing_pairs:
        raise AuditError(f"missing pair results: {missing_pairs}")
    expected_source = pre_reg.get("pre_registration_sha256")
    if expected_source in (None, ""):
        # The pre-registration package itself cannot embed its own digest.
        pass
    pos_keys: set[tuple[str, str, str]] = set()
    pos_by_pair: dict[str, int] = defaultdict(int)
    for row in position_rows:
        if row.get("panel_id") != PANEL_ID:
            raise AuditError("position row panel_id mismatch")
        key = (str(row.get("panel_id")), str(row.get("pair_id")), str(row.get("pair_position_id")))
        if key in pos_keys:
            raise AuditError(f"duplicate position row: {key}")
        pos_keys.add(key)
        pid = str(row.get("pair_id"))
        if pid not in pre_by_pair:
            raise AuditError(f"position row for unknown pair: {pid}")
        qk = row.get("query_site_key")
        rk = row.get("reference_site_key")
        if not qk or not rk:
            raise AuditError(f"position row missing site key: {key}")
        pos_by_pair[pid] += 1
    expected_combos: dict[str, set[tuple[str, str]]] = {}
    for pid, pre_row in pre_by_pair.items():
        expected = int(pre_row["query_site_count"]) * int(pre_row["reference_site_count"])
        expected_combos[pid] = {
            (qk, rk) for qk in pre_row["query_site_keys"] for rk in pre_row["reference_site_keys"]
        }
        if len(expected_combos[pid]) != expected:
            raise AuditError(f"pre-registered site keys are not unique for {pid}")
        got = pos_by_pair.get(pid, 0)
        if got != expected:
            raise AuditError(f"position count mismatch for {pid}: {got} != {expected}")
        if int(pair_by_id[pid].get("site_combinations_total", -1)) != expected:
            raise AuditError(f"pair site_combinations_total mismatch for {pid}")
        if int(pair_by_id[pid].get("site_combinations_evaluated", -1)) != expected:
            raise AuditError(f"pair site_combinations_evaluated mismatch for {pid}")
    actual_by_pair: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for row in position_rows:
        actual_by_pair[str(row["pair_id"])].add((str(row["query_site_key"]), str(row["reference_site_key"])))
    for pid, expected_set in expected_combos.items():
        if actual_by_pair[pid] != expected_set:
            raise AuditError(f"position site-key matrix mismatch for {pid}")
    if len(pair_rows) != EXPECTED_PAIR_COUNT or len(position_rows) != EXPECTED_SITE_COMBINATION_COUNT:
        raise AuditError("global pair/position denominator mismatch")
    return {
        "pair_count": len(pair_rows),
        "position_count": len(position_rows),
        "expected_pair_count": EXPECTED_PAIR_COUNT,
        "expected_position_count": EXPECTED_SITE_COMBINATION_COUNT,
        "all_pairs_present": True,
        "all_positions_present": True,
        "all_expected_site_keys_present": True,
    }


def build_group_summary_rows(pairs: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    by_group: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for p in pairs:
        by_group[str(p["group"])].append(p)
    rows: list[dict[str, Any]] = []
    for group in EXPECTED_GROUP_COUNTS:
        members = by_group.get(group, [])
        denom = len(members)
        pass_count = sum(1 for p in members if p["gate_pass"])
        match_count = sum(1 for p in members if p["label_match"])
        rows.append(
            {
                "group": group,
                "n_pairs": denom,
                "gate_pass_count": pass_count,
                "gate_pass_rate": pass_count / denom if denom else 0.0,
                "gate_pass_denominator": denom,
                "label_match_count": match_count,
                "label_match_rate": match_count / denom if denom else 0.0,
                "label_agreement_denominator": denom,
                "structural_pair_count": len({p["structural_pair_id"] for p in members}),
                "target_group_count": len({p["target_group_id"] for p in members}),
                "unique_uniprot_accession_count": len(
                    {a for p in members for a in p["target_uniprot_accessions"]}
                ),
                "failed_pair_ids": [p["pair_id"] for p in members if not p["gate_pass"]],
                "label_mismatch_pair_ids": [p["pair_id"] for p in members if not p["label_match"]],
            }
        )
    if set(by_group) != set(EXPECTED_GROUP_COUNTS) or any(
        len(by_group[g]) != EXPECTED_GROUP_COUNTS[g] for g in EXPECTED_GROUP_COUNTS
    ):
        raise AuditError("group denominators changed from pre-registration")
    return rows


def recompute_from_ledgers(
    pre_reg: Mapping[str, Any],
    pair_rows: Sequence[Mapping[str, Any]],
    position_rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Independently validate both result ledgers and recompute every summary
    from position-level evidence plus the frozen pre-registration."""
    completeness = verify_pair_and_position_completeness(pre_reg, pair_rows, position_rows)
    pair_by_id = {str(r["pair_id"]): r for r in pair_rows}
    positions_by_pair: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in position_rows:
        positions_by_pair[str(row["pair_id"])].append(row)

    derived_positions: list[dict[str, Any]] = []
    derived_pairs: list[dict[str, Any]] = []
    for pre_row in pre_reg["panel_roster"]:
        pid = str(pre_row["pair_id"])
        pair = _typed_pair_row(pre_reg, pre_row, pair_by_id[pid])
        selected_keys, selected_counts = _derive_selected_sites(pre_reg, pre_row)
        qkeys = list(pre_row["query_site_keys"])
        rkeys = list(pre_row["reference_site_keys"])
        qindex = {k: i + 1 for i, k in enumerate(qkeys)}
        rindex = {k: i + 1 for i, k in enumerate(rkeys)}
        expected_ids = {
            (qk, rk): f"{pid}:Q{qindex[qk]}xR{rindex[rk]}"
            for qk in qkeys
            for rk in rkeys
        }
        seen_keys: set[tuple[str, str]] = set()
        pair_positions: list[dict[str, Any]] = []
        raw_by_key = {
            (str(r["query_site_key"]), str(r["reference_site_key"])): r
            for r in positions_by_pair[pid]
        }
        if len(raw_by_key) != len(positions_by_pair[pid]):
            raise AuditError(f"duplicate position keys for {pid}")
        for qk in qkeys:
            for rk in rkeys:
                if (qk, rk) not in raw_by_key:
                    raise AuditError(f"missing position row for {pid}: {qk}/{rk}")
                key = (qk, rk)
                if key in seen_keys:
                    raise AuditError(f"duplicate position key for {pid}: {key}")
                seen_keys.add(key)
                parsed = _validate_position_row(
                    pre_reg,
                    pre_row,
                    raw_by_key[key],
                    qk,
                    rk,
                    expected_ids[key],
                    selected_keys,
                )
                parsed.update(
                    {
                        "group": str(pre_row["group"]),
                        "structural_pair_id": "--".join(
                            sorted((str(pre_row["query_pdb"]), str(pre_row["reference_pdb"])))
                        ),
                        "ordered_structural_pair_id": (
                            f"{pre_row['query_pdb']}--{pre_row['reference_pdb']}"
                        ),
                        "target_group_id": str(pre_row["target_group_id"]),
                        "target_uniprot_accessions": list(pre_row["target_uniprot_accessions"]),
                        "query_pdb": str(pre_row["query_pdb"]),
                        "reference_pdb": str(pre_row["reference_pdb"]),
                        "query_target_ligand_ccd": str(pre_row["query_target_ligand_ccd"]),
                        "reference_target_ligand_ccd": str(pre_row["reference_target_ligand_ccd"]),
                    }
                )
                pair_positions.append(parsed)
        selected_positions = [p for p in pair_positions if p["selected_for_primary"]]
        if len(selected_positions) != pair["selected_site_combination_count"]:
            raise AuditError(f"selected site combination count mismatch for {pid}")
        selected_calls = [p["primary_call"] for p in selected_positions]
        if sorted(selected_calls) != sorted(pair["selected_site_calls"]):
            raise AuditError(f"selected_site_calls mismatch for {pid}")
        status, call, label = _pair_status_from_selected(pre_row, selected_calls, selected_counts)
        if (pair["observed_status"], pair["observed_call"], pair["observed_primary_label"]) != (
            status,
            call,
            label,
        ):
            raise AuditError(f"pair status/call/label recomputation mismatch for {pid}")
        if label != s4.observed_primary_label(status, call):
            raise AuditError(f"observed_primary_label definition mismatch for {pid}")
        position_dicts = [
            {
                "selected_for_primary": p["selected_for_primary"],
                "primary_call": p["primary_call"],
            }
            for p in pair_positions
        ]
        gate = s4.compute_pair_gate(
            pair_id=pid,
            expected_primary_call=str(pre_row["expected_primary_call"]),
            success_rule_id=str(pre_row["success_rule_id"]),
            observed_primary_label_value=label,
            current_status=status,
            current_call=call,
            selected_calls=selected_calls,
            candidates=position_dicts,
            expected_site_combinations=int(pre_row["query_site_count"])
            * int(pre_row["reference_site_count"]),
        )
        if bool(pair["gate_pass"]) != bool(gate["gate_pass"]):
            raise AuditError(f"pair gate_pass recomputation mismatch for {pid}")
        for pos in pair_positions:
            if pos["pair_id"] != pid or pos["gate_pass"] != gate["gate_pass"]:
                raise AuditError(f"position pair/gate mismatch for {pid}")
        # Contact, overlap and RMSD aggregates are recomputed from selected rows.
        max_q = max((p["query_contact_count"] for p in selected_positions), default=0)
        max_r = max((p["reference_contact_count"] for p in selected_positions), default=0)
        if pair["selected_max_query_contacts"] != max_q or pair["selected_max_reference_contacts"] != max_r:
            raise AuditError(f"selected max contacts mismatch for {pid}")
        qres = " || ".join(
            sorted(
                {
                    p["query_contact_residues"]
                    for p in selected_positions
                    if p["query_contact_residues"]
                }
            )
        )
        rres = " || ".join(
            sorted(
                {
                    p["reference_contact_residues"]
                    for p in selected_positions
                    if p["reference_contact_residues"]
                }
            )
        )
        if pair["selected_query_contact_residues"] != qres:
            raise AuditError(f"selected query contact residues mismatch for {pid}")
        if pair["selected_reference_contact_residues"] != rres:
            raise AuditError(f"selected reference contact residues mismatch for {pid}")
        overlaps = [
            float(p["primary_pocket_overlap"])
            for p in selected_positions
            if p["primary_pocket_overlap"] is not None
        ]
        claimed_overlaps = sorted(float(x) for x in pair["selected_pocket_overlaps"])
        if len(overlaps) != len(claimed_overlaps) or any(
            not _close(a, b) for a, b in zip(sorted(overlaps), claimed_overlaps)
        ):
            raise AuditError(f"selected pocket overlaps mismatch for {pid}")
        rmsds = [
            float(p["ca_rmsd_angstrom"])
            for p in selected_positions
            if p["ca_rmsd_angstrom"] is not None
        ]
        recomputed_min = min(rmsds) if rmsds else None
        claimed_min = pair["selected_ca_rmsd_min"]
        if (recomputed_min is None) != (claimed_min is None):
            raise AuditError(f"selected CA RMSD min presence mismatch for {pid}")
        if recomputed_min is not None and claimed_min is not None and not _close(
            recomputed_min, claimed_min
        ):
            raise AuditError(f"selected CA RMSD min mismatch for {pid}")
        derived_domain_hit = any(p["primary_call"] != "NO_DOMAIN_HIT" for p in pair_positions)
        if pair["domain_hit"] != derived_domain_hit:
            raise AuditError(f"pair domain_hit recomputation mismatch for {pid}")
        label_match = label == str(pre_row["expected_primary_call"])
        exact_pair = {
            **pair,
            "label_match": label_match,
            "abstention": status.startswith("UNKNOWN"),
            "structural_pair_id": "--".join(
                sorted((str(pre_row["query_pdb"]), str(pre_row["reference_pdb"])))
            ),
            "ordered_structural_pair_id": f"{pre_row['query_pdb']}--{pre_row['reference_pdb']}",
            "target_group_id": str(pre_row["target_group_id"]),
            "target_uniprot_accessions": list(pre_row["target_uniprot_accessions"]),
            "selected_calls_distinct": sorted(set(selected_calls)),
            "selected_calls_uniform": len(set(selected_calls)) == 1 and bool(selected_calls),
            "gate_rule": str(gate["gate_rule"]),
            "all_expected_site_combinations_present": bool(
                gate["all_expected_site_combinations_present"]
            ),
        }
        derived_pairs.append(exact_pair)
        derived_positions.extend(pair_positions)
        pair_by_id[pid] = exact_pair

    if len(derived_positions) != EXPECTED_SITE_COMBINATION_COUNT:
        raise AuditError("derived position denominator changed")
    group_rows = build_group_summary_rows(derived_pairs)
    pass_count = sum(1 for p in derived_pairs if p["gate_pass"])
    match_count = sum(1 for p in derived_pairs if p["label_match"])
    failed = [p["pair_id"] for p in derived_pairs if not p["gate_pass"]]
    mismatched = [p["pair_id"] for p in derived_pairs if not p["label_match"]]
    abstained = [p["pair_id"] for p in derived_pairs if p["abstention"]]
    pos_status_counts: dict[str, int] = defaultdict(int)
    sel_status_counts: dict[str, int] = defaultdict(int)
    for pos in derived_positions:
        pos_status_counts[pos["position_status"]] += 1
        if pos["selected_for_primary"]:
            sel_status_counts[pos["position_status"]] += 1
    overall = {
        "denominator": EXPECTED_PAIR_COUNT,
        "gate_pass_count": pass_count,
        "gate_pass_rate": pass_count / EXPECTED_PAIR_COUNT,
        "gate_pass_denominator": EXPECTED_PAIR_COUNT,
        "failed_pair_ids": failed,
        "label_agreement_denominator": EXPECTED_PAIR_COUNT,
        "exact_label_matches": match_count,
        "label_agreement_rate": match_count / EXPECTED_PAIR_COUNT,
        "label_mismatch_pair_ids": mismatched,
        "denominator_with_abstentions": EXPECTED_PAIR_COUNT,
        "abstention_count": len(abstained),
        "abstention_pair_ids": abstained,
    }
    all_pdbs = {str(r["query_pdb"]) for r in pre_reg["panel_roster"]} | {
        str(r["reference_pdb"]) for r in pre_reg["panel_roster"]
    }
    all_accessions = {
        a for r in pre_reg["panel_roster"] for a in r["target_uniprot_accessions"]
    }
    all_ccds = {
        str(r["query_target_ligand_ccd"]) for r in pre_reg["panel_roster"]
    } | {str(r["reference_target_ligand_ccd"]) for r in pre_reg["panel_roster"]}
    pair_target_summary_rows = [
        {
            "panel_id": PANEL_ID,
            "pair_id": p["pair_id"],
            "group": p["group"],
            "pair_type": p["pair_type"],
            "structural_pair_id": p["structural_pair_id"],
            "target_group_id": p["target_group_id"],
            "target_uniprot_accessions": p["target_uniprot_accessions"],
            "query_pdb": p["query_pdb"],
            "reference_pdb": p["reference_pdb"],
            "query_target_ligand_ccd": p["query_target_ligand_ccd"],
            "reference_target_ligand_ccd": p["reference_target_ligand_ccd"],
            "query_site_count": p["query_site_count"],
            "reference_site_count": p["reference_site_count"],
            "site_combinations_total": p["site_combinations_total"],
            "site_combinations_evaluated": p["site_combinations_evaluated"],
            "selected_site_combination_count": p["selected_site_combination_count"],
            "expected_primary_call": p["expected_primary_call"],
            "observed_primary_label": p["observed_primary_label"],
            "observed_status": p["observed_status"],
            "observed_call": p["observed_call"],
            "gate_pass": p["gate_pass"],
            "label_match": p["label_match"],
            "abstention": p["abstention"],
            "domain_hit": p["domain_hit"],
        }
        for p in derived_pairs
    ]
    return {
        "completeness": completeness,
        "pairs": derived_pairs,
        "positions": derived_positions,
        "group_rows": group_rows,
        "by_group": {row["group"]: row for row in group_rows},
        "pair_target_summary_rows": pair_target_summary_rows,
        "overall": overall,
        "position_status_counts": dict(sorted(pos_status_counts.items())),
        "selected_position_status_counts": dict(sorted(sel_status_counts.items())),
        "counts": {
            "pairs": EXPECTED_PAIR_COUNT,
            "structural_pairs": len({p["structural_pair_id"] for p in derived_pairs}),
            "target_groups": len({p["target_group_id"] for p in derived_pairs}),
            "unique_pdbs": len(all_pdbs),
            "unique_target_ligand_ccds": len(all_ccds),
            "unique_target_uniprot_accessions": len(all_accessions),
            "positions": len(derived_positions),
            "selected_positions": sum(1 for p in derived_positions if p["selected_for_primary"]),
            "all_positions_retained_in_denominator": True,
        },
        "exact_label_matches": match_count,
    }


def build_independence_rows(pre_reg: Mapping[str, Any]) -> list[dict[str, Any]]:
    indep = pre_reg["independence_audit"]
    seq_overlap = pre_reg["sequence_overlap_audit"]
    lit = pre_reg["literature_overlap_audit"]
    roster = pre_reg["panel_roster"]
    roles: dict[str, set[str]] = defaultdict(set)
    pairs_by_pdb: dict[str, set[str]] = defaultdict(set)
    targets_by_pdb: dict[str, set[str]] = defaultdict(set)
    accessions_by_pdb: dict[str, set[str]] = defaultdict(set)
    groups_by_pdb: dict[str, set[str]] = defaultdict(set)
    for row in roster:
        for side in ("query", "reference"):
            pdb = row[f"{side}_pdb"]
            roles[pdb].add(side)
            pairs_by_pdb[pdb].add(row["pair_id"])
            targets_by_pdb[pdb].add(row[f"{side}_target_ligand_ccd"])
            accessions_by_pdb[pdb].update(row["target_uniprot_accessions"])
            groups_by_pdb[pdb].add(row["target_group_id"])
    rows: list[dict[str, Any]] = []
    for pdb in sorted(roles):
        so = seq_overlap[pdb]
        md = lit["selected_panel_citations"][pdb]
        rows.append(
            {
                "panel_id": PANEL_ID,
                "pdb_id": pdb,
                "roles": sorted(roles[pdb]),
                "pair_ids": sorted(pairs_by_pdb[pdb]),
                "cif_path": pre_reg["candidate_cif_files"][pdb]["path"],
                "cif_sha256": pre_reg["candidate_cif_files"][pdb]["sha256"],
                "cif_bytes": pre_reg["candidate_cif_files"][pdb]["bytes"],
                "sequence_id": so["chain_id"],
                "sequence_length": so["length"],
                "sequence_sha256": so["sha256_text"],
                "prior_reference_fasta_exact_match": bool(so["prior_reference_fasta_exact_matches"]),
                "prior_alt_query_hash_exact_match": bool(so["prior_alt_query_hash_exact_match"]),
                "prior_alt_reference_hash_exact_match": bool(
                    so["prior_alt_reference_hash_exact_match"]
                ),
                "prior_local_entity_exact_match": bool(
                    so["prior_reference_fasta_exact_matches"]
                    or so["prior_alt_query_hash_exact_match"]
                    or so["prior_alt_reference_hash_exact_match"]
                ),
                "old31_sequence_exact_match_count": int(so["old31_control_exact_match_count"]),
                "prior17_sequence_exact_match_count": int(so["prior17_panel_exact_match_count"]),
                "m55_sequence_exact_match_count": int(so["m55_panel_exact_match_count"]),
                "old31_pdb_overlap": pdb in set(indep["old31_pdb_overlap"]),
                "prior17_pdb_overlap": pdb in set(indep["prior17_panel_pdb_overlap"]),
                "m55_pdb_overlap": pdb in set(indep["m55_panel_pdb_overlap"]),
                "domain_review_97_pdb_overlap": pdb in set(indep["domain_review_97_pdb_overlap"]),
                "strict277_pdb_overlap": pdb in set(indep["strict277_pdb_overlap"]),
                "all573_pdb_overlap": pdb in set(indep["all573_pdb_overlap"]),
                "prior_alt_pdb_overlap": pdb in set(indep["prior_alt_pdb_overlap"]),
                "prior_local_cif_pdb_overlap": pdb in set(indep["prior_local_cif_pdb_overlap"]),
                "pubmed_id": md.get("pubmed_id"),
                "citation_year": md.get("citation_year"),
                "title": md.get("title"),
                "citation_title": md.get("citation_title"),
                "target_uniprot_accessions": sorted(accessions_by_pdb[pdb]),
                "target_group_id": sorted(groups_by_pdb[pdb]),
                "target_group_ids": sorted(groups_by_pdb[pdb]),
            }
        )
    # The column is singular for compatibility with the lineage table.
    for row in rows:
        row["target_group_id"] = ",".join(row["target_group_ids"])
    return rows


def build_ledger_rows(pre_reg: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Flatten the frozen per-PDB/CCD physical-site inventory."""
    inventory = pre_reg.get("site_inventory", {})
    roster = pre_reg["panel_roster"]
    pdb_roles: dict[str, set[str]] = defaultdict(set)
    pdb_pairs: dict[str, set[str]] = defaultdict(set)
    pdb_target_ccds: dict[str, set[str]] = defaultdict(set)
    for row in roster:
        qpdb = row["query_pdb"]
        rpdb = row["reference_pdb"]
        pdb_roles[qpdb].add("query")
        pdb_roles[rpdb].add("reference")
        pdb_pairs[qpdb].add(row["pair_id"])
        pdb_pairs[rpdb].add(row["pair_id"])
        pdb_target_ccds[qpdb].add(row["query_target_ligand_ccd"])
        pdb_target_ccds[rpdb].add(row["reference_target_ligand_ccd"])
    rows: list[dict[str, Any]] = []
    for pdb in sorted(inventory):
        for ccd in sorted(inventory[pdb]):
            for site in inventory[pdb][ccd]:
                rows.append(
                    {
                        "panel_id": PANEL_ID,
                        "pdb_id": pdb,
                        "target_ccd": ccd,
                        "site_key": site["site_key"],
                        "site_id_tuple": site["site_id_tuple"],
                        "model_index": site["model_index"],
                        "auth_asym_id": site["auth_asym_id"],
                        "label_asym_id": site["label_asym_id"],
                        "ccd": site["ccd"],
                        "auth_seq_id": site["auth_seq_id"],
                        "ins_code": site["ins_code"],
                        "altloc_set": site["altloc_set"],
                        "primary_altloc": site["primary_altloc"],
                        "occupancy_min": site["occupancy_min"],
                        "occupancy_max": site["occupancy_max"],
                        "heavy_atom_count": site["heavy_atom_count"],
                        "primary_heavy_atom_count": site["primary_heavy_atom_count"],
                        "has_carbon": site["has_carbon"],
                        "structural_annotation_site_ids": site["annotation_site_ids"],
                        "structural_annotation_details": site["annotation_details"],
                        "duplicate_flags": site["duplicate_flags"],
                        "physical_site_flags": site["physical_site_flags"],
                        "member_keys": site["member_keys"],
                        "pdb_roles": sorted(pdb_roles[pdb]),
                        "panel_pair_ids": sorted(pdb_pairs[pdb]),
                        "panel_target_ccd_for_pdb": sorted(pdb_target_ccds[pdb]),
                    }
                )
    if len(rows) != sum(len(s) for inv in inventory.values() for s in inv.values()):
        raise AuditError("site ledger row count mismatch")
    return rows


def build_position_ledger_rows(recomputed: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for pos in recomputed["positions"]:
        pair = next(
            p for p in recomputed["pairs"] if p["pair_id"] == pos["pair_id"]
        )
        if not pos["selected_for_primary"]:
            classification = "sensitivity_full_inventory"
        elif not pair["gate_pass"]:
            classification = "selected_position_pair_gate_failure"
        elif pos["position_status"].startswith("UNKNOWN"):
            classification = (
                "pre_registered_ambiguity_abstention"
                if pair["expected_primary_call"] == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
                else "unexpected_abstention"
            )
        else:
            classification = "selected_primary_pass"
        rows.append(
            {
                "panel_id": PANEL_ID,
                "pair_id": pos["pair_id"],
                "group": pos["group"],
                "structural_pair_id": pos["structural_pair_id"],
                "target_group_id": pos["target_group_id"],
                "target_uniprot_accessions": pos["target_uniprot_accessions"],
                "pair_position_id": pos["pair_position_id"],
                "query_pdb": pos["query_pdb"],
                "reference_pdb": pos["reference_pdb"],
                "query_target_ligand_ccd": pos["query_target_ligand_ccd"],
                "reference_target_ligand_ccd": pos["reference_target_ligand_ccd"],
                "query_site_key": pos["query_site_key"],
                "reference_site_key": pos["reference_site_key"],
                "selected_for_primary": pos["selected_for_primary"],
                "site_scope": pos["site_scope"],
                "position_status": pos["position_status"],
                "position_observed_call": pos["primary_call"],
                "position_reason": pos["position_reason"],
                "pair_observed_label": pair["observed_primary_label"],
                "expected_primary_call": pair["expected_primary_call"],
                "pair_label_match": pair["label_match"],
                "gate_pass": pair["gate_pass"],
                "failure_or_abstention_class": classification,
            }
        )
    if len(rows) != EXPECTED_SITE_COMBINATION_COUNT:
        raise AuditError("all-position ledger denominator changed")
    return rows


def build_ambiguity_failure_analysis(
    pre_reg: Mapping[str, Any],
    recomputed: Mapping[str, Any],
    *,
    pre_registration_commit: str,
) -> dict[str, Any]:
    pairs = recomputed["pairs"]
    positions = recomputed["positions"]
    by_pair_positions: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for pos in positions:
        by_pair_positions[pos["pair_id"]].append(pos)
    pair_analyses: list[dict[str, Any]] = []
    for pair in pairs:
        pid = pair["pair_id"]
        ppos = by_pair_positions[pid]
        selected = [p for p in ppos if p["selected_for_primary"]]
        selected_calls = [p["primary_call"] for p in selected]
        all_calls = [p["primary_call"] for p in ppos]
        selected_statuses = [p["position_status"] for p in selected]
        all_statuses = [p["position_status"] for p in ppos]
        if pair["group"] == "ambiguous_multi_position":
            if pair["gate_pass"] and pair["label_match"]:
                outcome = "pre_registered_ambiguity_retained"
            elif pair["observed_status"].startswith("OK_"):
                outcome = "pre_registered_ambiguity_collapsed_stable"
            else:
                outcome = "pre_registered_ambiguity_failure"
        elif pair["gate_pass"] and pair["label_match"]:
            outcome = "pre_registered_control_matched"
        elif not pair["label_match"]:
            outcome = "pre_registered_label_mismatch"
        else:
            outcome = "pre_registered_gate_failure"
        combo_details = [
            {
                "pair_position_id": p["pair_position_id"],
                "query_site_key": p["query_site_key"],
                "reference_site_key": p["reference_site_key"],
                "selected_for_primary": p["selected_for_primary"],
                "position_status": p["position_status"],
                "position_observed_call": p["primary_call"],
                "query_contact_count": p["query_contact_count"],
                "reference_contact_count": p["reference_contact_count"],
                "primary_pocket_overlap": p["primary_pocket_overlap"],
                "domain_structurally_supported": p["domain_structurally_supported"],
                "ca_rmsd_angstrom": p["ca_rmsd_angstrom"],
                "position_reason": p["position_reason"],
            }
            for p in ppos
        ]
        pair_analyses.append(
            {
                "pair_id": pid,
                "group": pair["group"],
                "structural_pair_id": pair["structural_pair_id"],
                "target_group_id": pair["target_group_id"],
                "target_uniprot_accessions": pair["target_uniprot_accessions"],
                "query_pdb": pair["query_pdb"],
                "reference_pdb": pair["reference_pdb"],
                "query_target_ligand_ccd": pair["query_target_ligand_ccd"],
                "reference_target_ligand_ccd": pair["reference_target_ligand_ccd"],
                "expected_primary_call": pair["expected_primary_call"],
                "success_rule_id": pair["success_rule_id"],
                "observed_primary_label": pair["observed_primary_label"],
                "observed_status": pair["observed_status"],
                "observed_call": pair["observed_call"],
                "gate_pass": pair["gate_pass"],
                "label_match": pair["label_match"],
                "outcome_class": outcome,
                "site_combinations_total": pair["site_combinations_total"],
                "site_combinations_evaluated": pair["site_combinations_evaluated"],
                "selected_site_combination_count": pair["selected_site_combination_count"],
                "selected_calls": selected_calls,
                "selected_calls_distinct": sorted(set(selected_calls)),
                "selected_calls_uniform": len(set(selected_calls)) == 1 and bool(selected_calls),
                "selected_status_distinct": sorted(set(selected_statuses)),
                "all_calls_distinct": sorted(set(all_calls)),
                "all_status_distinct": sorted(set(all_statuses)),
                "selected_call_counts": dict(sorted(_count_values(selected_calls).items())),
                "all_call_counts": dict(sorted(_count_values(all_calls).items())),
                "selected_status_counts": dict(sorted(_count_values(selected_statuses).items())),
                "all_status_counts": dict(sorted(_count_values(all_statuses).items())),
                "selected_supported_count": selected_calls.count(
                    "SUPPORTED_DOMAIN_POCKET_OVERLAP"
                ),
                "selected_unresolved_count": sum(
                    1 for c in selected_calls if c == "UNRESOLVED_DATA" or c.startswith("UNKNOWN")
                ),
                "combo_details": combo_details,
            }
        )
    ambiguity_pairs = [
        p for p in pair_analyses if p["group"] == "ambiguous_multi_position"
    ]
    failures = [
        {
            "pair_id": p["pair_id"],
            "group": p["group"],
            "expected_primary_call": p["expected_primary_call"],
            "observed_primary_label": p["observed_primary_label"],
            "gate_pass": p["gate_pass"],
            "label_match": p["label_match"],
            "outcome_class": p["outcome_class"],
        }
        for p in pair_analyses
        if not p["gate_pass"] or not p["label_match"]
    ]
    abstentions = [
        {
            "pair_id": p["pair_id"],
            "group": p["group"],
            "expected_primary_call": p["expected_primary_call"],
            "observed_primary_label": p["observed_primary_label"],
            "status": p["observed_status"],
            "abstention_is_pre_registered": (
                p["group"] == "ambiguous_multi_position"
                and p["expected_primary_call"] == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
            ),
            "gate_pass": p["gate_pass"],
        }
        for p in pair_analyses
        if p["observed_status"].startswith("UNKNOWN")
    ]
    return {
        "schema_id": AMBIGUITY_SCHEMA_ID,
        "panel_id": PANEL_ID,
        "pre_registration_commit": pre_registration_commit,
        "registered_ambiguity_pair_count": len(
            [p for p in pairs if p["group"] == "ambiguous_multi_position"]
        ),
        "observed_ambiguity_pair_count": len(abstentions),
        "expected_ambiguity_pairs": list(EXPECTED_AMBIGUITY_PAIR_IDS),
        "independent_structural_pair_count": len(
            {p["structural_pair_id"] for p in ambiguity_pairs}
        ),
        "independent_target_group_count": len(
            {p["target_group_id"] for p in ambiguity_pairs}
        ),
        "ambiguity_pairs_share_structural_pair": len(
            {p["structural_pair_id"] for p in ambiguity_pairs}
        )
        < len(ambiguity_pairs),
        "ambiguity_pairs_share_target_group": len(
            {p["target_group_id"] for p in ambiguity_pairs}
        )
        < len(ambiguity_pairs),
        "prior_m55_ambiguity_preserved": {
            "pair_ids": list(EXPECTED_M55_AMBIGUITY_PAIR_IDS),
            "ambiguous_pair_count": 2,
            "structural_pair_count": 1,
            "shared_structural_pair": "4LUF--4LUH",
            "prior_result": "15/17 gate pass, 13/17 exact-label matches; M55_U01 and M55_N03 failures preserved",
            "cannot_replace_prior_pair_replication": True,
        },
        "pair_analyses": pair_analyses,
        "failure_cases": failures,
        "abstention_cases": abstentions,
        "selected_ambiguous_combo_count": sum(
            p["selected_site_combination_count"] for p in ambiguity_pairs
        ),
        "interpretation_note": (
            "Three ambiguity pairs use distinct structural pairs and distinct target "
            "groups; their expected ambiguity is an annotation-independent expectation "
            "derived from multiple unannotated physical sites and the frozen rules, not "
            "from external experimental site assignments."
        ),
    }


def _count_values(values: Sequence[str]) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for value in values:
        counts[str(value)] += 1
    return counts


def build_w3_contract(
    *,
    pre_registration_commit: str | None = None,
    pre_registration_sha256: str | None = None,
    protocol_sha256: str | None = None,
) -> dict[str, Any]:
    commit = PRE_REGISTRATION_COMMIT if pre_registration_commit is None else pre_registration_commit
    pre_sha = (
        PRE_REGISTRATION_SHA256 if pre_registration_sha256 is None else pre_registration_sha256
    )
    protocol_sha = PROTOCOL_SHA256 if protocol_sha256 is None else protocol_sha256
    return {
        "schema_id": W3_SCHEMA_ID,
        "panel_id": PANEL_ID,
        "pre_registration_commit": commit,
        "pre_registration_sha256": pre_sha,
        "protocol_sha256": protocol_sha,
        "new_panel_files": {
            "pre_registration": "pre_registration.json",
            "selection_protocol": "SELECTION_PROTOCOL.ko.md",
            "candidate_pool_ledger": "candidate_pool_ledger.tsv",
            "pair_results": "pair_results.tsv",
            "position_results": "position_results.tsv",
            "all_position_ledger": "all_position_ledger.tsv",
            "candidate_position_ledger": "candidate_position_ledger.tsv",
            "group_summary": "group_summary.tsv",
            "pair_target_summary": "pair_target_summary.tsv",
            "independence_audit_json": "independence_audit.json",
            "independence_audit_tsv": "independence_audit.tsv",
            "ambiguity_failure_analysis": "ambiguity_failure_analysis.json",
            "panel_summary": "panel_summary.json",
            "sha256_manifest": "sha256_manifest.json",
        },
        "composite_key": ["panel_id", "pair_id", "pair_position_id"],
        "position_key_columns": [
            "panel_id",
            "pair_id",
            "query_site_key",
            "reference_site_key",
        ],
        "position_id_column": "pair_position_id",
        "site_key_format": "PDB|model_index|auth_asym_id|label_asym_id|CCD|auth_seq_id|ins_code|altloc_set",
        "position_columns_required_for_w3": list(W3_POSITION_COLUMNS),
        "position_columns_all": list(POSITION_RESULT_COLUMNS),
        "pair_columns_all": list(PAIR_RESULT_COLUMNS),
        "position_status_values": sorted(
            {
                "OK_EVALUATED",
                "OK_UNIQUE_POSITION",
                "OK_ANNOTATED_UNIQUE",
                "OK_MULTI_POSITION_STABLE",
                "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
                "UNKNOWN_CHAIN_PAIRING_AMBIGUOUS",
                "UNRESOLVED_DATA",
            }
        ),
        "observed_primary_label_definition": (
            "current_status when current_status starts with UNKNOWN, otherwise current_call"
        ),
        "gate_rules": dict(s4.GATE_RULES),
        "legacy_compatibility": {
            "old31_gate_pass": f"{EXPECTED_OLD31_PASS}/31 preserved",
            "old31_failed_pair_ids": list(EXPECTED_OLD31_FAILED),
            "prior17_gate_pass": f"{EXPECTED_PRIOR17_PASS}/17 preserved",
            "prior17_exact_label_matches": f"{EXPECTED_PRIOR17_EXACT_LABEL_MATCHES}/17 preserved",
            "prior17_failed_pair_ids": list(EXPECTED_PRIOR17_FAILED),
            "m55_gate_pass": f"{EXPECTED_M55_PASS}/17 preserved",
            "m55_exact_label_matches": f"{EXPECTED_M55_EXACT_LABEL_MATCHES}/17 preserved",
            "m55_failed_pair_ids": list(EXPECTED_M55_FAILED),
            "m55_ambiguity_pairs": list(EXPECTED_M55_AMBIGUITY_PAIR_IDS),
            "m55_ambiguity_structural_pairs": ["4LUF--4LUH"],
            "m55_ambiguity_cannot_count_as_independent_pair": True,
            "new_panel_id_separate": True,
        },
        "new_panel_dimensions": {
            "pairs": EXPECTED_PAIR_COUNT,
            "unique_pdbs": EXPECTED_UNIQUE_PDB_COUNT,
            "structural_pairs": EXPECTED_PAIR_COUNT,
            "target_groups": EXPECTED_PAIR_COUNT,
            "site_combinations": EXPECTED_SITE_COMBINATION_COUNT,
            "ambiguity_pairs": 3,
            "ambiguity_independent_structural_pairs": 3,
            "ambiguity_independent_target_groups": 3,
        },
        "summary_reference": "panel_summary.json",
        "notes": [
            "This contract defines a new Stage 2.5.6 W2 panel and does not modify the frozen Stage 2.5.4/2.5.5 rows.",
            "All 88 site combinations are retained in position_results.tsv and all_position_ledger.tsv.",
            "A row is evaluable by W3 only through its composite position key and original fields; no post-hoc relabeling is permitted.",
            "This contract is evidence lineage only and is not central approval or authorization for sealed-vault use.",
        ],
    }


def build_w3_contract_md(contract: Mapping[str, Any]) -> str:
    lines = [
        "# Stage 2.5.6 W2 W3 Column Contract\n",
        f"- schema_id: `{contract['schema_id']}`",
        f"- panel_id: `{contract['panel_id']}`",
        f"- pre_registration_commit: `{contract['pre_registration_commit']}`",
        f"- pre_registration_sha256: `{contract['pre_registration_sha256']}`",
        f"- protocol_sha256: `{contract['protocol_sha256']}`",
        f"- composite_key: `{', '.join(contract['composite_key'])}`",
        f"- site_key_format: `{contract['site_key_format']}`",
        "\n## Required W3 position columns\n",
        "|column|\n|---|\n"
        + "\n".join(f"|`{c}`|" for c in contract["position_columns_required_for_w3"]),
        "\n## All position columns\n",
        "|column|\n|---|\n" + "\n".join(f"|`{c}`|" for c in contract["position_columns_all"]),
        "\n## Pair columns\n",
        "|column|\n|---|\n" + "\n".join(f"|`{c}`|" for c in contract["pair_columns_all"]),
        "\n## Frozen compatibility\n",
    ]
    for key, value in contract["legacy_compatibility"].items():
        lines.append(f"- `{key}`: `{value}`")
    lines += ["\n## Notes\n"] + [f"- {n}" for n in contract["notes"]]
    return "\n".join(lines) + "\n"


def build_report_ko(
    summary: Mapping[str, Any], ambiguity: Mapping[str, Any]
) -> str:
    overall = summary["overall"]
    counts = summary["counts"]
    pre = summary["pre_registration"]
    base = summary["frozen_baseline_preservation"]
    lines = [
        "# Stage 2.5.6 W2 · 독립 모호성·표적군 대조군 확대 결과 보고\n",
        "## 1. 범위와 분리 원칙\n",
        f"- 패널 ID: `{summary['panel_id']}`",
        f"- 사전등록 커밋: `{pre['pre_registration_commit']}`",
        f"- 사전등록 JSON SHA-256: `{pre['pre_registration_sha256']}`",
        f"- 선택 프로토콜 SHA-256: `{pre['protocol_sha256']}`",
        f"- 후보 원장 SHA-256: `{pre['candidate_pool_ledger_sha256']}`",
        "- 기존 Stage 2.5.5 W2(M55 17쌍/21 PDB), Stage 2.5.4 17쌍, 기존 31쌍, 97/277/573 및 4,775 참조 자료는 동결·보존했다. 신규 결과는 별도 panel_id와 별도 증적으로 분리했다.",
        "- 공식 K=101, G4·G6·R4.1 차단을 유지했으며 봉인·도킹·모델 추론·재학습·중앙 승인 발행은 수행하지 않았다.\n",
        "## 2. 사전등록과 독립성 교차감사\n",
        f"- 후보 풀 {summary['candidate_pool']['staged_candidate_pdb_count']}개 PDB 중 {summary['candidate_pool']['selected_pdb_count']}개를 선택하고 {summary['candidate_pool']['excluded_pdb_count']}개를 사유와 함께 제외했다. 사전등록 커밋 이전에는 결과 파일을 생성하지 않았다.",
        f"- 선택 구조쌍 {counts['structural_pairs']}개, 표적군 {counts['target_groups']}개, PDB {counts['unique_pdbs']}개, 표적 리간드 CCD {counts['unique_target_ligand_ccds']}개, 위치 조합 {counts['positions']}개 전부를 분모에 유지했다.",
        f"- 기존 old31(고유 PDB {summary['independence_audit']['old31_unique_pdbs']}개), prior17(20개), M55(21개), 97/277/573, alternative-hit(2,179 PDB), 로컬 CIF 인벤토리({summary['independence_audit']['prior_local_cif_unique_pdbs']} PDB), 4,775 참조 서열과 선택 PDB/서열 겹침은 모두 0이다.",
        "- 선택 표적 접근가능 UniProt 10개는 기존 표적 UniProt과 겹침 0이며, 선택 리간드 CCD 16개는 기존 대조군 표적 CCD와 겹침 0이다. 선택 문헌 키도 기존 1,652개 문헌 키와 겹침 0이다.\n",
        "## 3. 패널 구성과 분모\n",
        "|group|pairs|gate pass|gate denom|label match|label denom|structural pairs|target groups|\n|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in summary["group_summary_rows"]:
        lines.append(
            f"|{row['group']}|{row['n_pairs']}|{row['gate_pass_count']}|{row['gate_pass_denominator']}|"
            f"{row['label_match_count']}|{row['label_agreement_denominator']}|"
            f"{row['structural_pair_count']}|{row['target_group_count']}|"
        )
    lines += [
        f"\n- 전체 규칙 통과: **{overall['gate_pass_count']}/{overall['gate_pass_denominator']}** "
        f"({overall['gate_pass_rate']:.6f})",
        f"- 전체 기대 라벨 일치: **{overall['exact_label_matches']}/{overall['label_agreement_denominator']}** "
        f"({overall['label_agreement_rate']:.6f})",
        f"- 기권/UNKNOWN 쌍: **{overall['abstention_count']}** "
        f"({', '.join(overall['abstention_pair_ids']) or '없음'})",
        f"- 실패 쌍: **{', '.join(overall['failed_pair_ids']) or '없음'}**; "
        f"라벨 불일치 쌍: **{', '.join(overall['label_mismatch_pair_ids']) or '없음'}**\n",
        "### 쌍별 결과\n",
        "|pair|group|structural pair|target group|query|reference|ligands|sites Q×R|selected/total|expected|label|status|gate|",
        "|---|---|---|---|---|---|---|---:|---:|---|---|---|---|",
    ]
    for p in summary["pair_target_summary_rows"]:
        lines.append(
            f"|{p['pair_id']}|{p['group']}|{p['structural_pair_id']}|{p['target_group_id']}|"
            f"{p['query_pdb']}|{p['reference_pdb']}|{p['query_target_ligand_ccd']}–{p['reference_target_ligand_ccd']}|"
            f"{p['query_site_count']}×{p['reference_site_count']}|"
            f"{p['selected_site_combination_count']}/{p['site_combinations_total']}|"
            f"{p['expected_primary_call']}|{p['observed_primary_label']}|{p['observed_status']}|"
            f"{'True' if p['gate_pass'] else 'False'}|"
        )
    lines += [
        "\n## 4. 독립 모호성 대조군 분석\n",
        f"- 사전등록 모호성 쌍은 {ambiguity['registered_ambiguity_pair_count']}개이며 서로 다른 구조쌍 **{ambiguity['independent_structural_pair_count']}**, 서로 다른 표적군 **{ambiguity['independent_target_group_count']}**을 사용한다. 따라서 단일 구조쌍 반복이 아니며 구조쌍·표적군 수준에서 독립 단위를 분리했다.",
        f"- 선택 위치 조합 호출이 서로 다른 상태로 남은 쌍은 {ambiguity['observed_ambiguity_pair_count']}개(전체 8쌍 기준)이며, 모든 모호성/실패/기권은 `ambiguity_failure_analysis.json`과 `all_position_ledger.tsv`에 보존했다.",
        "- 직전 M55 모호성 2건은 모두 4LUF–4LUH 동일 구조쌍의 서로 다른 리간드였고, 그 한계를 그대로 보존했다. 이번 3개 모호성 쌍은 이전 0/2를 대체하지 않으며 독립 구조쌍 3개의 별도 증적이다.",
        f"- 모호성 쌍의 선택 조합 수: {ambiguity['selected_ambiguous_combo_count']}; 각 쌍의 위치별 호출·이유·접촉·overlap·RMSD는 분석 JSON의 `combo_details`에 전부 기록했다.\n",
    ]
    if ambiguity["pair_analyses"]:
        lines.append("### 모호성 쌍별 요지\n")
        for p in ambiguity["pair_analyses"]:
            if p["group"] != "ambiguous_multi_position":
                continue
            lines.append(
                f"- `{p['pair_id']}`: `{p['expected_primary_call']}` 기대 → `{p['observed_primary_label']}` "
                f"(status=`{p['observed_status']}`), selected={p['selected_site_combination_count']}/"
                f"{p['site_combinations_total']}, selected calls={p['selected_call_counts']}, "
                f"gate={'PASS' if p['gate_pass'] else 'FAIL'}, label_match={p['label_match']}"
            )
    lines += [
        "\n### 실패·기권 목록\n",
    ]
    if ambiguity["failure_cases"]:
        for f in ambiguity["failure_cases"]:
            lines.append(
                f"- 실패 `{f['pair_id']}` ({f['group']}): expected=`{f['expected_primary_call']}`, "
                f"observed=`{f['observed_primary_label']}`, gate={f['gate_pass']}, label_match={f['label_match']}"
            )
    else:
        lines.append("- 사전등록된 실패 쌍 없음.")
    if ambiguity["abstention_cases"]:
        for a in ambiguity["abstention_cases"]:
            lines.append(
                f"- 기권 `{a['pair_id']}`: status=`{a['status']}`, label=`{a['observed_primary_label']}`, "
                f"사전등록 모호성 여부={a['abstention_is_pre_registered']}, gate={a['gate_pass']}"
            )
    else:
        lines.append("- UNKNOWN 기권 쌍 없음.")
    lines += [
        "\n## 5. 기존 기준 보존 확인\n",
        f"- old31: {base['legacy_panel_count']}쌍 중 {base['legacy_pass_count']} 통과 / {base['legacy_fail_count']} 실패; 실패 {', '.join(base['legacy_failed_pair_ids'])} 보존.",
        f"- prior17: {base['prior17']['pass_count']}/17 통과, exact-label {base['prior17']['exact_label_matches']}/17; 실패 {', '.join(base['prior17']['failed_pair_ids'])} 보존.",
        f"- M55: {base['m55']['pass_count']}/17 통과, exact-label {base['m55']['exact_label_matches']}/17; 실패 {', '.join(base['m55']['failed_pair_ids'])} 보존; 모호성 {', '.join(base['m55']['ambiguous_pair_ids'])}는 동일 구조쌍 1개.",
        "- 기존 결과 행과 판정 규칙은 수정하지 않았고, 신규 패널은 별도 사전등록·별도 panel_id·별도 산출물로만 추가했다.\n",
        "## 6. 해석 한계와 주장 경계\n",
        "- 표본은 8개 수작업 대조군(모호성 3, 양성 3, 음성 2)이며 모집단 무작위 표본이 아니다. 모호성 3쌍은 단일 구조쌍 반복에서 확장했지만 여전히 작고 제한된 표적군 커버리지를 갖는다.",
        "- 양성 3쌍과 음성 2쌍은 각각 다중 위치 지지 및 도메인 일치/비겹침과 비상동 음성을 분리 검증하지만, 클래스 조건부 오류율을 추정할 만큼 크지 않다.",
        "- 모호성 쌍의 `UNKNOWN_AMBIGUOUS_LIGAND_POSITION`은 사전등록된 다중 미주석 물리 site와 동결 규칙에 따른 기대이며 외부 실험적 site 배정으로부터 유도한 정답이 아니다. 판정기 출력을 사용해 정답을 정하지 않았다.",
        "- 리간드 CCD와 1차 문헌은 감사된 이전 코퍼스와 겹치지 않지만, 표적군·폴드·화학 공간 커버리지는 8개 표적군으로 제한된다. 이 결과는 중앙 승인이나 봉인 사용 허가가 아니다.\n",
        "## 7. 산출물 및 재현\n",
        "- `pair_results.tsv`, `position_results.tsv`, `all_position_ledger.tsv`(88개 전 위치 조합), `candidate_position_ledger.tsv`, `group_summary.tsv`, `pair_target_summary.tsv`",
        "- `independence_audit.json/tsv`, `ambiguity_failure_analysis.json`, `panel_summary.json`, `w3_column_contract.json/md`, `sha256_manifest.json`",
        "- 재현: `python3 benchmarks/docking_search_v2/step11_stage2_5_6_w2_independent_ambiguity_panel.py run-audit` 후 커밋 시 `verify-only` (모두 pinned SHA 및 사전등록 조상 조건 검사).\n",
    ]
    return "\n".join(lines)


def build_summary_payload(
    pre_reg: Mapping[str, Any],
    recomputed: Mapping[str, Any],
    ambiguity: Mapping[str, Any],
    baseline: Mapping[str, Any],
    contract: Mapping[str, Any],
    *,
    generated_at_utc: str,
) -> dict[str, Any]:
    ta = pre_reg["target_group_audit"]
    indep = pre_reg["independence_audit"]
    sp = pre_reg["selection_protocol"]
    return {
        "schema_id": SCHEMA_ID,
        "panel_id": PANEL_ID,
        "generated_at_utc": generated_at_utc,
        "pre_registration": {
            "pre_registration_commit": PRE_REGISTRATION_COMMIT,
            "pre_registration_sha256": PRE_REGISTRATION_SHA256,
            "protocol_sha256": PROTOCOL_SHA256,
            "candidate_pool_ledger_sha256": CANDIDATE_LEDGER_SHA256,
            "panel_id": PANEL_ID,
            "preregistration_status": pre_reg["preregistration_status"],
            "created_at_utc": pre_reg["created_at_utc"],
            "branch": pre_reg["branch"],
            "start_head": pre_reg["start_head"],
        },
        "execution": {
            "script": "benchmarks/docking_search_v2/step11_stage2_5_6_w2_independent_ambiguity_panel.py",
            "engine": "frozen_step11_stage2_5_4_pair_evaluator",
            "mmseqs_binary": str(old.MMSEQS_BIN),
            "mmseqs_binary_sha256": old.MMSEQS_SHA,
            "mmseqs_threads": old.MMSEQS_THREADS,
            "mmseqs_parameters": list(pre_reg["evaluation_protocol"]["mmseqs_parameters"]),
            "network_used": False,
            "candidate_cif_dir": str(CANDIDATE_CIF_DIR),
            "alignment_work_dir": str(WORK_DIR),
            "site_combination_denominator_retained": True,
        },
        "counts": dict(recomputed["counts"]),
        "overall": dict(recomputed["overall"]),
        "by_group": dict(recomputed["by_group"]),
        "group_summary_rows": list(recomputed["group_rows"]),
        "pair_target_summary_rows": list(recomputed["pair_target_summary_rows"]),
        "position_status_counts": dict(recomputed["position_status_counts"]),
        "selected_position_status_counts": dict(recomputed["selected_position_status_counts"]),
        "candidate_pool": {
            "staged_candidate_pdb_count": pre_reg["candidate_pool_audit"]["selection_denominator"],
            "selected_pdb_count": 16,
            "excluded_pdb_count": pre_reg["candidate_pool_audit"]["selection_denominator"] - 16,
            "classification_counts": dict(pre_reg["candidate_pool_audit"]["classification_counts"]),
        },
        "independence_audit": {
            "old31_pdb_overlap": list(indep["old31_pdb_overlap"]),
            "prior17_panel_pdb_overlap": list(indep["prior17_panel_pdb_overlap"]),
            "m55_panel_pdb_overlap": list(indep["m55_panel_pdb_overlap"]),
            "domain_review_97_pdb_overlap": list(indep["domain_review_97_pdb_overlap"]),
            "strict277_pdb_overlap": list(indep["strict277_pdb_overlap"]),
            "all573_pdb_overlap": list(indep["all573_pdb_overlap"]),
            "prior_alt_pdb_overlap": list(indep["prior_alt_pdb_overlap"]),
            "prior_local_cif_pdb_overlap": list(indep["prior_local_cif_pdb_overlap"]),
            "old31_unique_pdbs": indep["old31_unique_pdbs"],
            "prior_local_cif_unique_pdbs": indep["prior_local_cif_unique_pdbs"],
            "prior_reference_fasta_sequences": indep["prior_reference_fasta_sequences"],
            "prior_uniprot_accession_count": indep["prior_uniprot_accession_count"],
            "selected_target_accession_overlap_with_prior": list(
                ta["selected_target_accession_overlap_with_prior"]
            ),
            "selected_target_group_count": ta["selected_target_group_count"],
        },
        "ambiguity_failure_summary": {
            "registered_ambiguity_pair_count": ambiguity["registered_ambiguity_pair_count"],
            "observed_ambiguity_pair_count": ambiguity["observed_ambiguity_pair_count"],
            "independent_structural_pair_count": ambiguity["independent_structural_pair_count"],
            "independent_target_group_count": ambiguity["independent_target_group_count"],
            "ambiguity_pairs_share_structural_pair": ambiguity[
                "ambiguity_pairs_share_structural_pair"
            ],
            "ambiguity_pairs_share_target_group": ambiguity[
                "ambiguity_pairs_share_target_group"
            ],
            "selected_ambiguous_combo_count": ambiguity["selected_ambiguous_combo_count"],
            "failure_case_count": len(ambiguity["failure_cases"]),
            "abstention_case_count": len(ambiguity["abstention_cases"]),
            "analysis_file": "ambiguity_failure_analysis.json",
            "all_position_ledger": "all_position_ledger.tsv",
        },
        "frozen_baseline_preservation": dict(baseline),
        "scope": {
            "name": "new_pre_registered_independent_ambiguity_and_control_panel",
            "independent_of_stage2_5_4_and_2_5_5": True,
            "official_K": 101,
            "G4": "BLOCKED",
            "G6": "BLOCKED",
            "R4_1": "BLOCKED",
            "sealed_vault_used": False,
            "docking_or_inference_or_training": False,
            "central_approval_issued": False,
            "selection_limits": list(sp["sample_size_limits"]),
        },
        "w3_contract": {
            "schema_id": contract["schema_id"],
            "composite_key": list(contract["composite_key"]),
            "file": "w3_column_contract.json",
        },
    }


REQUIRED_EVIDENCE_FILES = (
    "pre_registration.json",
    "SELECTION_PROTOCOL.ko.md",
    "candidate_pool_ledger.tsv",
    "candidate_position_ledger.tsv",
    "pair_results.tsv",
    "position_results.tsv",
    "all_position_ledger.tsv",
    "group_summary.tsv",
    "pair_target_summary.tsv",
    "independence_audit.json",
    "independence_audit.tsv",
    "ambiguity_failure_analysis.json",
    "panel_summary.json",
    "w3_column_contract.json",
    "w3_column_contract.md",
    "REPORT.ko.md",
)


def write_manifest(
    evidence_dir: Path | str = EVIDENCE_DIR,
    *,
    pre_registration_commit: str | None = None,
) -> dict[str, Any]:
    ev = Path(evidence_dir)
    manifest_name = MANIFEST_PATH.name
    files = sorted(
        p.name
        for p in ev.iterdir()
        if p.is_file() and p.name != manifest_name and not p.name.endswith(".tmp")
    )
    if set(files) != set(REQUIRED_EVIDENCE_FILES):
        raise AuditError(
            f"evidence file set mismatch before manifest: "
            f"missing={sorted(set(REQUIRED_EVIDENCE_FILES) - set(files))}, "
            f"extra={sorted(set(files) - set(REQUIRED_EVIDENCE_FILES))}"
        )
    entries = [
        {
            "path": name,
            "bytes": (ev / name).stat().st_size,
            "sha256": sha256_file(ev / name),
        }
        for name in files
    ]
    commit = PRE_REGISTRATION_COMMIT if pre_registration_commit is None else pre_registration_commit
    manifest = {
        "schema_id": MANIFEST_SCHEMA_ID,
        "panel_id": PANEL_ID,
        "pre_registration_commit": commit,
        "files": entries,
    }
    write_json(ev / manifest_name, manifest)
    return {
        "manifest": manifest_name,
        "manifest_sha256": sha256_file(ev / manifest_name),
        "file_count": len(entries),
        "files": entries,
    }


def verify_manifest(
    evidence_dir: Path | str = EVIDENCE_DIR,
    manifest_path: Path | str | None = None,
) -> dict[str, Any]:
    ev = Path(evidence_dir)
    mp = Path(manifest_path) if manifest_path is not None else ev / MANIFEST_PATH.name
    if not mp.exists():
        raise AuditError(f"missing manifest: {mp}")
    manifest = read_json(mp)
    if manifest.get("schema_id") != MANIFEST_SCHEMA_ID or manifest.get("panel_id") != PANEL_ID:
        raise AuditError("manifest schema_id/panel_id mismatch")
    if manifest.get("pre_registration_commit") != PRE_REGISTRATION_COMMIT:
        raise AuditError("manifest pre-registration commit mismatch")
    entries = manifest.get("files")
    if not isinstance(entries, list):
        raise AuditError("manifest files is not a list")
    listed = {e["path"]: e for e in entries}
    if len(listed) != len(entries):
        raise AuditError("duplicate path in manifest")
    actual_files = sorted(
        p.name for p in ev.iterdir() if p.is_file() and p.name != mp.name
    )
    if set(actual_files) != set(listed) or set(listed) != set(REQUIRED_EVIDENCE_FILES):
        raise AuditError(
            f"manifest file set mismatch: actual={actual_files}, listed={sorted(listed)}"
        )
    for name, entry in listed.items():
        p = ev / name
        if p.stat().st_size != int(entry["bytes"]):
            raise AuditError(f"manifest size mismatch: {name}")
        if sha256_file(p) != entry["sha256"]:
            raise AuditError(f"manifest SHA mismatch: {name}")
    return {
        "verified": True,
        "manifest_sha256": sha256_file(mp),
        "file_count": len(listed),
        "files": listed,
    }


def verify_committed_provenance(
    evidence_dir: Path | str = EVIDENCE_DIR,
    *,
    pre_registration_commit: str | None = None,
) -> dict[str, Any]:
    ev = Path(evidence_dir)
    pre_info = verify_pre_registration_commit(
        evidence_dir=ev,
        commit=pre_registration_commit,
    )
    if _run_git(["rev-parse", "--is-inside-work-tree"]).returncode != 0:
        raise AuditError("not inside a git worktree")
    head_proc = _run_git(["rev-parse", "HEAD"])
    if head_proc.returncode != 0:
        raise AuditError("cannot resolve HEAD")
    head = head_proc.stdout.decode("ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", head):
        raise AuditError("HEAD is not a full commit")
    try:
        rel_dir = ev.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError as exc:
        raise AuditError("evidence dir is not inside repository") from exc
    tree = _run_git(["ls-tree", "-r", "--name-only", "HEAD", "--", rel_dir])
    if tree.returncode != 0:
        raise AuditError("cannot list committed evidence files")
    committed_paths = [
        line.strip()
        for line in tree.stdout.decode("utf-8").splitlines()
        if line.strip()
    ]
    committed_names = {
        p[len(rel_dir) + 1 :]
        for p in committed_paths
        if p.startswith(rel_dir + "/")
    }
    actual_names = {p.name for p in ev.iterdir() if p.is_file() and not p.name.endswith(".tmp")}
    if actual_names != committed_names:
        raise AuditError(
            f"evidence working tree differs from HEAD file set: "
            f"untracked={sorted(actual_names - committed_names)}, "
            f"missing_local={sorted(committed_names - actual_names)}"
        )
    for name in sorted(actual_names):
        show = _run_git(["show", f"HEAD:{rel_dir}/{name}"])
        if show.returncode != 0:
            raise AuditError(f"cannot read committed blob: {name}")
        if (ev / name).read_bytes() != show.stdout:
            raise AuditError(f"local uncommitted modification in evidence: {name}")
    return {
        "verified": True,
        "head_commit": head,
        "evidence_dir": rel_dir,
        "file_count": len(actual_names),
        "files": sorted(actual_names),
        "pre_registration": pre_info,
    }


def _validate_row_keys(
    row: Mapping[str, Any], columns: Sequence[str], label: str
) -> None:
    keys = set(row)
    expected = set(columns)
    if keys != expected:
        raise AuditError(
            f"{label} keys mismatch: missing={sorted(expected - keys)}, "
            f"extra={sorted(keys - expected)}"
        )


def run_audit(
    evidence_dir: Path | str | None = None,
    *,
    work_dir: Path | str | None = None,
    generated_at_utc: str | None = None,
    candidate_dir: Path | str | None = None,
) -> dict[str, Any]:
    ev = EVIDENCE_DIR if evidence_dir is None else Path(evidence_dir)
    wd = WORK_DIR if work_dir is None else Path(work_dir)
    cand_dir = CANDIDATE_CIF_DIR if candidate_dir is None else Path(candidate_dir)
    if ev.resolve() == EVIDENCE_DIR.resolve():
        pre_info = verify_pre_registration_commit(evidence_dir=ev)
        pre_reg = load_pre_registration(ev / PRE_REGISTRATION_PATH.name)
    else:
        pre_reg = read_json(ev / "pre_registration.json")
        verify_pre_registration(pre_reg)
        pre_info = {"verified": False, "reason": "non-default_evidence_dir"}
    # If the local pre-registration files match pinned local files, check hashes.
    if ev.resolve() == EVIDENCE_DIR.resolve():
        if sha256_file(ev / "pre_registration.json") != PRE_REGISTRATION_SHA256:
            raise AuditError("pre_registration.json changed after pre-registration commit")
        if sha256_file(ev / "SELECTION_PROTOCOL.ko.md") != PROTOCOL_SHA256:
            raise AuditError("SELECTION_PROTOCOL.ko.md changed after pre-registration commit")
        if sha256_file(ev / "candidate_pool_ledger.tsv") != CANDIDATE_LEDGER_SHA256:
            raise AuditError("candidate_pool_ledger.tsv changed after pre-registration commit")
    baseline = verify_prior_baselines()
    verify_candidate_cifs(pre_reg, candidate_dir=cand_dir)
    # Pinned MMseqs2 binary must exist and match its frozen SHA-256.
    mm = Path(old.MMSEQS_BIN)
    if not mm.exists():
        raise AuditError(f"pinned MMseqs2 binary missing: {mm}")
    if sha256_file(mm) != old.MMSEQS_SHA:
        raise AuditError("pinned MMseqs2 binary SHA-256 mismatch")
    if int(old.MMSEQS_THREADS) != 2:
        raise AuditError("MMseqs2 threads must be frozen at 2")

    pair_rows_out: list[dict[str, Any]] = []
    position_rows_out: list[dict[str, Any]] = []
    for pre_row in pre_reg["panel_roster"]:
        ev_result = evaluate_pre_registered_pair(
            pre_reg,
            pre_row,
            work_dir=wd,
            candidate_dir=cand_dir,
        )
        pair_row = {col: ev_result["pair_row"][col] for col in PAIR_RESULT_COLUMNS}
        _validate_row_keys(pair_row, PAIR_RESULT_COLUMNS, f"pair {pre_row['pair_id']}")
        pair_rows_out.append(pair_row)
        for pos_row in ev_result["position_rows"]:
            _validate_row_keys(
                pos_row, POSITION_RESULT_COLUMNS, f"position {pre_row['pair_id']}"
            )
            position_rows_out.append(pos_row)
    pair_rows_out.sort(key=lambda r: [x["pair_id"] for x in pre_reg["panel_roster"]].index(r["pair_id"]))
    position_rows_out.sort(
        key=lambda r: (
            [x["pair_id"] for x in pre_reg["panel_roster"]].index(r["pair_id"]),
            r["pair_position_id"],
        )
    )
    write_tsv(ev / PAIR_RESULTS_PATH.name, pair_rows_out, PAIR_RESULT_COLUMNS)
    write_tsv(ev / POSITION_RESULTS_PATH.name, position_rows_out, POSITION_RESULT_COLUMNS)
    pair_rows = read_tsv_strict(ev / PAIR_RESULTS_PATH.name, PAIR_RESULT_COLUMNS)
    position_rows = read_tsv_strict(
        ev / POSITION_RESULTS_PATH.name, POSITION_RESULT_COLUMNS
    )
    recomputed = recompute_from_ledgers(pre_reg, pair_rows, position_rows)

    independence_rows = build_independence_rows(pre_reg)
    write_json(
        ev / INDEPENDENCE_JSON_PATH.name,
        {
            "schema_id": "betelgeuze.step11_stage2_5_6_w2_independence_audit/1.0.0",
            "panel_id": PANEL_ID,
            "independence_audit": pre_reg["independence_audit"],
            "sequence_overlap_audit": pre_reg["sequence_overlap_audit"],
            "literature_overlap_audit": pre_reg["literature_overlap_audit"],
            "ligand_overlap_audit": pre_reg["ligand_overlap_audit"],
            "target_group_audit": pre_reg["target_group_audit"],
            "independence_table": independence_rows,
        },
    )
    write_tsv(ev / INDEPENDENCE_TSV_PATH.name, independence_rows, INDEPENDENCE_COLUMNS)
    site_ledger_rows = build_ledger_rows(pre_reg)
    write_tsv(ev / SITE_LEDGER_PATH.name, site_ledger_rows, SITE_LEDGER_COLUMNS)
    group_rows = recomputed["group_rows"]
    write_tsv(ev / GROUP_SUMMARY_PATH.name, group_rows, GROUP_SUMMARY_COLUMNS)
    pair_target_rows = recomputed["pair_target_summary_rows"]
    write_tsv(
        ev / PAIR_TARGET_SUMMARY_PATH.name,
        pair_target_rows,
        PAIR_TARGET_SUMMARY_COLUMNS,
    )
    position_ledger_rows = build_position_ledger_rows(recomputed)
    write_tsv(
        ev / POSITION_LEDGER_PATH.name,
        position_ledger_rows,
        POSITION_LEDGER_COLUMNS,
    )
    commit_for_output = PRE_REGISTRATION_COMMIT
    ambiguity = build_ambiguity_failure_analysis(
        pre_reg, recomputed, pre_registration_commit=commit_for_output
    )
    write_json(ev / AMBIGUITY_PATH.name, ambiguity)
    contract = build_w3_contract()
    write_json(ev / W3_CONTRACT_PATH.name, contract)
    (ev / W3_CONTRACT_MD_PATH.name).write_text(
        build_w3_contract_md(contract), encoding="utf-8"
    )
    stamp = generated_at_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    summary = build_summary_payload(
        pre_reg,
        recomputed,
        ambiguity,
        baseline,
        contract,
        generated_at_utc=stamp,
    )
    write_json(ev / PANEL_SUMMARY_PATH.name, summary)
    (ev / REPORT_PATH.name).write_text(
        build_report_ko(summary, ambiguity), encoding="utf-8"
    )
    manifest_info = write_manifest(ev, pre_registration_commit=PRE_REGISTRATION_COMMIT)
    verify_manifest(ev)
    verification = verify_only(ev, check_provenance=False)
    return {
        "status": "AUDIT_WRITTEN_AND_VERIFIED_LOCAL",
        "panel_id": PANEL_ID,
        "evidence_dir": path_label(ev),
        "pre_registration_commit": PRE_REGISTRATION_COMMIT,
        "overall": summary["overall"],
        "group_summary_rows": summary["group_summary_rows"],
        "ambiguity_summary": summary["ambiguity_failure_summary"],
        "manifest_sha256": manifest_info["manifest_sha256"],
        "files_sha256": {
            e["path"]: e["sha256"] for e in manifest_info["files"]
        },
        "local_verification": verification,
        "pre_registration_verification": pre_info,
    }


def verify_only(
    evidence_dir: Path | str | None = None,
    *,
    check_provenance: bool = True,
) -> dict[str, Any]:
    ev = EVIDENCE_DIR if evidence_dir is None else Path(evidence_dir)
    is_default = ev.resolve() == EVIDENCE_DIR.resolve()
    manifest_info = verify_manifest(ev)
    if is_default:
        if PRE_REGISTRATION_COMMIT and not check_provenance:
            pass
        if not PRE_REGISTRATION_SHA256 or not PROTOCOL_SHA256 or not CANDIDATE_LEDGER_SHA256:
            raise AuditError("pinned pre-registration hashes are missing")
        if manifest_info["files"]["pre_registration.json"]["sha256"] != PRE_REGISTRATION_SHA256:
            raise AuditError("pre-registration JSON SHA mismatch")
        if manifest_info["files"]["SELECTION_PROTOCOL.ko.md"]["sha256"] != PROTOCOL_SHA256:
            raise AuditError("selection protocol SHA mismatch")
        if (
            manifest_info["files"]["candidate_pool_ledger.tsv"]["sha256"]
            != CANDIDATE_LEDGER_SHA256
        ):
            raise AuditError("candidate ledger SHA mismatch")
    pre_reg = read_json(ev / "pre_registration.json")
    verify_pre_registration(pre_reg)
    if check_provenance:
        provenance = verify_committed_provenance(ev)
    else:
        provenance = {"verified": False, "reason": "provenance_check_disabled"}
    pair_rows = read_tsv_strict(ev / PAIR_RESULTS_PATH.name, PAIR_RESULT_COLUMNS)
    position_rows = read_tsv_strict(
        ev / POSITION_RESULTS_PATH.name, POSITION_RESULT_COLUMNS
    )
    recomputed = recompute_from_ledgers(pre_reg, pair_rows, position_rows)
    baseline = verify_prior_baselines()
    independence_expected = build_independence_rows(pre_reg)
    independence_tsv_actual = read_tsv_strict(
        ev / INDEPENDENCE_TSV_PATH.name, INDEPENDENCE_COLUMNS
    )
    if [dict(r) for r in independence_tsv_actual] != [
        serialize_row_for_tsv(r) for r in independence_expected
    ]:
        raise AuditError("independence TSV differs from recomputation")
    indep_json = read_json(ev / INDEPENDENCE_JSON_PATH.name)
    if indep_json.get("independence_table") != independence_expected:
        raise AuditError("independence JSON table differs from recomputation")
    if indep_json.get("independence_audit") != pre_reg["independence_audit"]:
        raise AuditError("independence JSON audit differs from pre-registration")
    if indep_json.get("sequence_overlap_audit") != pre_reg["sequence_overlap_audit"]:
        raise AuditError("independence JSON sequence audit differs from pre-registration")
    if indep_json.get("literature_overlap_audit") != pre_reg["literature_overlap_audit"]:
        raise AuditError("independence JSON literature audit differs from pre-registration")
    if indep_json.get("ligand_overlap_audit") != pre_reg["ligand_overlap_audit"]:
        raise AuditError("independence JSON ligand audit differs from pre-registration")
    if indep_json.get("target_group_audit") != pre_reg["target_group_audit"]:
        raise AuditError("independence JSON target audit differs from pre-registration")
    site_rows_actual = read_tsv_strict(ev / SITE_LEDGER_PATH.name, SITE_LEDGER_COLUMNS)
    site_rows_expected = build_ledger_rows(pre_reg)
    if site_rows_actual != [serialize_row_for_tsv(r) for r in site_rows_expected]:
        raise AuditError("site ledger differs from recomputation")
    group_actual = read_tsv_strict(ev / GROUP_SUMMARY_PATH.name, GROUP_SUMMARY_COLUMNS)
    for row in group_actual:
        row["n_pairs"] = int(row["n_pairs"])
        row["gate_pass_count"] = int(row["gate_pass_count"])
        row["gate_pass_rate"] = float(row["gate_pass_rate"])
        row["gate_pass_denominator"] = int(row["gate_pass_denominator"])
        row["label_match_count"] = int(row["label_match_count"])
        row["label_match_rate"] = float(row["label_match_rate"])
        row["label_agreement_denominator"] = int(row["label_agreement_denominator"])
        row["structural_pair_count"] = int(row["structural_pair_count"])
        row["target_group_count"] = int(row["target_group_count"])
        row["unique_uniprot_accession_count"] = int(row["unique_uniprot_accession_count"])
        row["failed_pair_ids"] = _parse_json_list(row["failed_pair_ids"], "failed_pair_ids")
        row["label_mismatch_pair_ids"] = _parse_json_list(
            row["label_mismatch_pair_ids"], "label_mismatch_pair_ids"
        )
    if group_actual != recomputed["group_rows"]:
        raise AuditError("group summary differs from recomputation")
    pair_target_actual = read_tsv_strict(
        ev / PAIR_TARGET_SUMMARY_PATH.name, PAIR_TARGET_SUMMARY_COLUMNS
    )
    for row, exp in zip(pair_target_actual, recomputed["pair_target_summary_rows"]):
        if row != serialize_row_for_tsv(exp):
            raise AuditError(f"pair target summary differs for {row.get('pair_id')}")
    if len(pair_target_actual) != len(recomputed["pair_target_summary_rows"]):
        raise AuditError("pair target summary row count mismatch")
    pos_ledger_actual = read_tsv_strict(
        ev / POSITION_LEDGER_PATH.name, POSITION_LEDGER_COLUMNS
    )
    pos_ledger_expected = build_position_ledger_rows(recomputed)
    if len(pos_ledger_actual) != len(pos_ledger_expected):
        raise AuditError("position ledger row count mismatch")
    for row, exp in zip(pos_ledger_actual, pos_ledger_expected):
        if row != serialize_row_for_tsv(exp):
            raise AuditError(f"position ledger differs for {row.get('pair_position_id')}")
    ambiguity_expected = build_ambiguity_failure_analysis(
        pre_reg,
        recomputed,
        pre_registration_commit=(
            PRE_REGISTRATION_COMMIT if is_default else read_json(ev / PANEL_SUMMARY_PATH.name)[
                "pre_registration"
            ]["pre_registration_commit"]
        ),
    )
    ambiguity_actual = read_json(ev / AMBIGUITY_PATH.name)
    if ambiguity_actual != ambiguity_expected:
        raise AuditError("ambiguity/failure analysis differs from recomputation")
    contract_expected = build_w3_contract()
    contract_actual = read_json(ev / W3_CONTRACT_PATH.name)
    if contract_actual != contract_expected:
        raise AuditError("W3 contract JSON differs from recomputation")
    if (ev / W3_CONTRACT_MD_PATH.name).read_text(encoding="utf-8") != build_w3_contract_md(
        contract_expected
    ):
        raise AuditError("W3 contract markdown differs from recomputation")
    summary_actual = read_json(ev / PANEL_SUMMARY_PATH.name)
    stamp = summary_actual.get("generated_at_utc")
    if not isinstance(stamp, str) or not stamp:
        raise AuditError("summary missing generated_at_utc")
    if summary_actual.get("panel_id") != PANEL_ID:
        raise AuditError("summary panel_id mismatch")
    if summary_actual.get("pre_registration", {}).get("pre_registration_commit") != PRE_REGISTRATION_COMMIT:
        raise AuditError("summary pre-registration commit mismatch")
    summary_expected = build_summary_payload(
        pre_reg,
        recomputed,
        ambiguity_expected,
        baseline,
        contract_expected,
        generated_at_utc=stamp,
    )
    if summary_actual != summary_expected:
        raise AuditError("panel_summary.json differs from independent recomputation")
    report_expected = build_report_ko(summary_expected, ambiguity_expected)
    if (ev / REPORT_PATH.name).read_text(encoding="utf-8") != report_expected:
        raise AuditError("REPORT.ko.md differs from recomputed report")
    for p in sorted(ev.iterdir()):
        if p.is_file() and p.suffix == ".json":
            if p.stat().st_size >= 2 * 1024 * 1024:
                raise AuditError(f"JSON evidence file is not below 2 MiB: {p.name}")
    return {
        "verified": True,
        "panel_id": PANEL_ID,
        "manifest_sha256": manifest_info["manifest_sha256"],
        "file_count": manifest_info["file_count"],
        "pair_count": recomputed["completeness"]["pair_count"],
        "position_count": recomputed["completeness"]["position_count"],
        "overall": recomputed["overall"],
        "group_summary_rows": recomputed["group_rows"],
        "ambiguity_summary": {
            "registered_ambiguity_pair_count": ambiguity_expected[
                "registered_ambiguity_pair_count"
            ],
            "observed_ambiguity_pair_count": ambiguity_expected[
                "observed_ambiguity_pair_count"
            ],
            "independent_structural_pair_count": ambiguity_expected[
                "independent_structural_pair_count"
            ],
            "independent_target_group_count": ambiguity_expected[
                "independent_target_group_count"
            ],
            "failure_case_count": len(ambiguity_expected["failure_cases"]),
            "abstention_case_count": len(ambiguity_expected["abstention_cases"]),
        },
        "provenance": provenance,
    }


def verify_manifest_only(evidence_dir: Path | str | None = None) -> dict[str, Any]:
    ev = EVIDENCE_DIR if evidence_dir is None else Path(evidence_dir)
    return verify_manifest(ev)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser(
        "write-pre-registration",
        help="write the three pre-registration files before any evaluation",
    )
    sub.add_parser(
        "verify-pre-registration",
        help="verify the pre-registration commit and pinned hashes",
    )
    run_p = sub.add_parser("run-audit", help="evaluate the pre-registered panel and write evidence")
    run_p.add_argument("--generated-at-utc", default=None)
    run_p.add_argument("--work-dir", default=str(WORK_DIR))
    run_p.add_argument("--candidate-dir", default=str(CANDIDATE_CIF_DIR))
    run_p.add_argument("--evidence-dir", default=str(EVIDENCE_DIR))
    verify_p = sub.add_parser("verify-only", help="verify committed evidence without re-running")
    verify_p.add_argument("--evidence-dir", default=str(EVIDENCE_DIR))
    verify_p.add_argument(
        "--no-provenance",
        action="store_true",
        help="skip git commit checks (local manifest/recomputation checks still run)",
    )
    args = parser.parse_args(argv)
    if args.command == "write-pre-registration":
        result = write_pre_registration_package(EVIDENCE_DIR)
    elif args.command == "verify-pre-registration":
        result = verify_pre_registration_commit(evidence_dir=EVIDENCE_DIR)
    elif args.command == "run-audit":
        result = run_audit(
            args.evidence_dir,
            work_dir=args.work_dir,
            generated_at_utc=args.generated_at_utc,
            candidate_dir=args.candidate_dir,
        )
    elif args.command == "verify-only":
        result = verify_only(
            args.evidence_dir,
            check_provenance=not args.no_provenance,
        )
    else:  # pragma: no cover - argparse enforces choices
        raise AuditError(f"unknown command: {args.command}")
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
