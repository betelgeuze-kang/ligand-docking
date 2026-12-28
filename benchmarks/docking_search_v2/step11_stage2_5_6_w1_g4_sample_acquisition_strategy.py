#!/usr/bin/env python3
"""Stage 2.5.6 W1 task 5: G4 sample-acquisition strategy and source verification.

Deterministic, stdlib-only (zero torch, zero network calls in this script) audit
that re-accounts the 2,064 ChEMBL screening rows by exclusion reason, verifies
the frozen candidate-ledger denominators and shortfalls, records the live
public-source access checks performed on 2026-12-28 from archived response
bodies, and separates measured zero-increment from explicitly labelled
hypothetical scenarios.  It never modifies frozen Stage 2.5--2.5.5 evidence and
never promotes dev-only rows or non-whitelisted sources.
"""

from __future__ import annotations

import ast
import csv
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[2]
EVIDENCE_DIR = REPO_ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1"
CACHE_ROOT = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_6/w1")
SOURCES_DIR = CACHE_ROOT / "sources"
PRIOR_SOURCES_DIR = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_3/w1/sources"
)

BRANCH = "codex/step11-s25-w1-g4"
BASE_COMMIT_BEFORE_TASK5 = "1c67def7310a3dfc91204b12bac861970dec8e09"
VERIFICATION_DATE_UTC = "2026-12-28"
SCHEMA_ID = "betelgeuze.stage11_stage2_5_6_w1_g4_sample_acquisition_strategy/1.0.0"

OUTPUT_JSON = "step11_stage2_5_6_w1_g4_sample_acquisition_strategy.json"
OUTPUT_MD = "step11_stage2_5_6_w1_g4_sample_acquisition_strategy.md"
OUTPUT_EXCLUSION_CSV = "chembl_2064_exclusion_and_disposition.csv"
OUTPUT_DOWNSTREAM_CSV = "accepted_406_downstream_disposition.csv"
OUTPUT_LEDGER_CSV = "candidate_ledger_reacquisition_summary.csv"
OUTPUT_SOURCE_CSV = "public_source_verification_and_reacquisition.csv"
OUTPUT_ACCESS_CSV = "source_access_verification_log_20261228.csv"
OUTPUT_SCENARIO_CSV = "increment_scenarios_and_stop_criteria.csv"

FROZEN_INPUTS: dict[str, tuple[str, str, int]] = {
    "stage25_baseline_json": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/"
        "step11_stage2_5_w1_g4_affinity_audit.json",
        "8e2923cee8e202514e5e1cbf03ce2b197b0ea76d201d6955932044f9c5c7f58e",
        224262,
    ),
    "stage25_1_chembl_json": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/"
        "step11_stage2_5_1_w1_chembl_g4_audit.json",
        "35fc008929bdca908f73ed8df47821de11e1ebe2c2d58c1f234ce6acfb85a91b",
        372399,
    ),
    "chembl_screening_2064_csv": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/"
        "step11_stage2_5_1_w1_chembl_activity_screening_2064.csv",
        "92291bd84043469fe2b8c497ab923a3a628c3a26abece95d85d7f500e66dbb8a",
        456644,
    ),
    "chembl_screening_406_csv": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/"
        "step11_stage2_5_1_w1_chembl_screening_406.csv",
        "fb6ac47f06665329e9ec072061e39915c81637084b51def3e14328b6eec9486e",
        61764,
    ),
    "chembl_strict_valid_37_csv": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/"
        "step11_stage2_5_1_w1_chembl_strict_valid_records.csv",
        "b4c7920286434e4c5a163175d9c46c89d820268ddbd2f2bec8b9d763febc81ee",
        12136,
    ),
    "chembl_dedup_groups_18_csv": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/"
        "step11_stage2_5_1_w1_chembl_dedup_groups.csv",
        "fb3e9ff12afaedf90d34bcc19759d4512c7114c99a6bf0d1b1c139e3ff1ad4a6",
        5062,
    ),
    "stage25_2_recovery_json": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w1/"
        "step11_stage2_5_2_w1_g4_recovery_audit.json",
        "ca62461fb6d06040541e277a64b60f9a48af0a8ffccd4d36e6ef12582c5733df",
        214440,
    ),
    "stage25_3_audit_json": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w1/"
        "step11_stage2_5_3_w1_p0_p1_audit.json",
        "2b1c3dc643875cb85b4f0b65e027640f04486ca22c308c3bfb88ef4552e6b693",
        171415,
    ),
    "stage25_4_audit_json": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w1/"
        "step11_stage2_5_4_w1_p1_source_verification_audit.json",
        "497fd96da074ffc131caca2710134b13b020de0f1cd4545b69c4fc90b7362a89",
        177991,
    ),
    "stage25_5_audit_json": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/"
        "step11_stage2_5_5_w1_p0_p1_followup_audit.json",
        "52c4e66b90a24c392196958e54d153998ba1e6e349dcf8b09109d9a0d1a7b879",
        67114,
    ),
    "stage25_5_source_strategy_csv": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/p1_source_strategy.csv",
        "f16a4aa60c03d1ea5601ab72cdefc0ff82fe0d1efeadf77a926980e9798560e5",
        12508,
    ),
    "stage25_5_access_attempts_csv": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/"
        "p1_additional_access_attempts.csv",
        "0b93910ff8e8a491eeceebbc8c9282f2771414ee28ec3972c2656badc2b9063d",
        2286,
    ),
    "stage25_5_denominator_ledger_csv": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/p1_denominator_ledger.csv",
        "f591bd98df55758646c69ab2a0763e2b8ffb751ac208f10c0598310177629cf2",
        7521,
    ),
    "stage25_5_two_row_csv": (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/p1_two_row_evidence.csv",
        "ba0c434768bf45d3da86c27784f57d2154df954aa021a521d823b9db1ff834a5",
        2157,
    ),
}

EXPECTED_SCREENING_CATEGORY_COUNTS = {
    "accepted_strict_numeric_Kd": 406,
    "excluded_ic50": 660,
    "excluded_kinetic_rate": 907,
    "excluded_thermodynamic": 84,
    "excluded_kd_non_strict_relation": 4,
    "excluded_uppercase_KD_missing_unit": 3,
}

SCREENING_CATEGORY_META: dict[str, dict[str, str]] = {
    "accepted_strict_numeric_Kd": {
        "bucket": "accepted_into_strict_3d_audit",
        "strict_filter_rule": (
            "passes_strict_filter=='true': standard_type Kd, relation '=', units nM, "
            "standard_flag 1, numeric finite, allowed pH/temperature conditions"
        ),
        "reacquisition_possible_under_frozen_contract": "NO_FOR_OFFICIAL_G4_INCREMENT",
        "reacquisition_route": (
            "Already audited through strict 3D: 37 valid records / 18 PDBs / 15 kept groups; "
            "0 clean groups because CC BY-SA license rejected and all groups flagged leakage."
        ),
        "blocking_rule": (
            "ChEMBL license CC BY-SA 3.0 rejected by frozen G4 contract; kept groups all have "
            "binding-site identity >=0.40 and/or exact ligand overlap. Cannot count."
        ),
        "estimated_cost_effort": "low for table audit; high/impossible to fix license+leakage",
        "stop_criterion": (
            "Stop as a G4 increment route unless owner changes license and leakage rules and 0-clean "
            "group finding changes; do not promote."
        ),
    },
    "excluded_ic50": {
        "bucket": "excluded_at_strict_numeric_filter",
        "strict_filter_rule": "IC50 excluded; IC50 substitution is forbidden by the G4 contract",
        "reacquisition_possible_under_frozen_contract": "NO",
        "reacquisition_route": (
            "Could only re-enter by recovering the original primary assay's direct Kd or Ki, "
            "never by converting IC50/EC50; requires a new eligible source."
        ),
        "blocking_rule": "No IC50/EC50 substitution; ChEMBL CC BY-SA rejection applies as well.",
        "estimated_cost_effort": "high (primary-literature recovery outside whitelist)",
        "stop_criterion": (
            "Stop if only IC50 is reported or no direct numeric Kd/Ki plus full unit/conditions "
            "can be recovered; no conversion."
        ),
    },
    "excluded_kinetic_rate": {
        "bucket": "excluded_at_strict_numeric_filter",
        "strict_filter_rule": "kon/koff/k_on/k_off kinetic rate constants are not Kd/Ki",
        "reacquisition_possible_under_frozen_contract": "NO",
        "reacquisition_route": (
            "Only recover direct equilibrium Kd/Ki from a primary source; kinetic rate constants "
            "cannot be substituted."
        ),
        "blocking_rule": "Wrong endpoint (rate constants), missing units often, non-nM units, flags 0.",
        "estimated_cost_effort": "high",
        "stop_criterion": "Stop when no direct equilibrium Kd/Ki with mM-to-nM numeric unit is present.",
    },
    "excluded_thermodynamic": {
        "bucket": "excluded_at_strict_numeric_filter",
        "strict_filter_rule": "deltaG/deltaH/TdeltaS are thermodynamic values, not Kd/Ki",
        "reacquisition_possible_under_frozen_contract": "NO",
        "reacquisition_route": "Only recover direct equilibrium Kd/Ki from a primary source; no thermodynamic proxy.",
        "blocking_rule": "Wrong endpoint (J/mol thermodynamic terms, flag 0, often non-positive).",
        "estimated_cost_effort": "high",
        "stop_criterion": "Stop if no direct Kd/Ki is reported; do not convert deltaG.",
    },
    "excluded_kd_non_strict_relation": {
        "bucket": "excluded_at_strict_numeric_filter",
        "strict_filter_rule": "Kd relation must be '='; censored '<' relations are rejected",
        "reacquisition_possible_under_frozen_contract": "NO",
        "reacquisition_route": (
            "Recover an uncensored '=' value only from primary evidence; censored '<' cannot be promoted "
            "as a point estimate."
        ),
        "blocking_rule": "Non-strict inequality relation; strict numeric equality rule.",
        "estimated_cost_effort": "medium_to_high (lookup original value)",
        "stop_criterion": "Stop if the primary source still reports only a censored bound.",
    },
    "excluded_uppercase_KD_missing_unit": {
        "bucket": "excluded_at_strict_numeric_filter",
        "strict_filter_rule": "standard_type 'KD' has empty units (value numeric but unit/flag missing)",
        "reacquisition_possible_under_frozen_contract": "NO",
        "reacquisition_route": (
            "Resolve exact assay units/flag from the primary assay before any reconsideration; "
            "values are 1.573e-8, 8.969e-9, 5.013e-8 M but unverified unit/flag."
        ),
        "blocking_rule": "Missing standard_units and standard_flag=0; cannot infer unit.",
        "estimated_cost_effort": "medium (source lookup)",
        "stop_criterion": "Stop if unit cannot be established from a primary source with flag/conditions.",
    },
}

DOWNSTREAM_REASON_LABELS = {
    "no_ligand_pdb_mapping": "no RCSB PDB mapping for candidate ligand",
    "no_target_sequence_match_in_cif": "no matching target sequence in CIF/PDB metadata",
    "ligand_element_composition_mismatch": "ligand heavy-atom composition mismatch with CIF chem comp",
    "no_ligand_contacting_chain_sequence_match": (
        "no ligand-contacting chain sequence match to target"
    ),
}

GET_ARTIFACTS: list[dict[str, Any]] = [
    {
        "artifact_id": "gtop_web_services",
        "source_id": "Guide_to_Pharmacology_GtoPdb",
        "url": "https://www.guidetopharmacology.org/webServices.jsp",
        "filename": "gtop_web_services.html",
        "http_status": "200",
        "content_type": "text/html;charset=UTF-8",
        "bytes": 91016,
        "sha256": "d8a79f795899e048cd506c3b7d5da5cef94fb0b59de5ccf299aacadcf09df5ac",
        "fetched_at_utc": "2026-12-28T02:05:43.359093+00:00",
        "observed_content": (
            "GtoPdb REST API documentation: API now only accessible with an API Key; "
            "affinityParameter accepts pA2/pEC50/pIC50/pKB/pKd/pKi; database ODbL 1.0 and "
            "contents CC BY-SA 4.0; site-wide registration requirement."
        ),
        "license_or_terms": "ODbL 1.0 (database) + CC BY-SA 4.0 (contents); registration required",
    },
    {
        "artifact_id": "gtop_services_target_1",
        "source_id": "Guide_to_Pharmacology_GtoPdb",
        "url": "https://www.guidetopharmacology.org/services/targets/1",
        "filename": "gtop_services_target_1.json",
        "http_status": "401",
        "content_type": "application/json",
        "bytes": 161,
        "sha256": "e560caf5581f7874c431f6882170372043d51d5fa85f1fe45291f9ddec06aef3",
        "fetched_at_utc": "2026-12-28T02:05:46.256901+00:00",
        "observed_content": (
            'HTTP 401 JSON: {"message":"API key is missing. In order to use the GtoPdb Web '
            'Services you must register and request an API Key. '
            'https://www.guidetopharmacology.org/login.jsp"}'
        ),
        "license_or_terms": "Unauthenticated request rejected; registration/API key required",
    },
    {
        "artifact_id": "gtop_access_policy",
        "source_id": "Guide_to_Pharmacology_GtoPdb",
        "url": "https://www.guidetopharmacology.org/gtopdbAccessPolicy.jsp",
        "filename": "gtop_access_policy.html",
        "http_status": "200",
        "content_type": "text/html;charset=UTF-8",
        "bytes": 35175,
        "sha256": "217c337da964d820e7022a35e5ffbfbecf4adb7850991f057e8b3d45a653dc39",
        "fetched_at_utc": "2026-12-28T02:05:49.016608+00:00",
        "observed_content": (
            "Policy requires user registration for website/REST API/downloads; commercial "
            "entities pay annual fee for access; academic/non-commercial registration free; "
            "fee grants internal-use license subject to terms."
        ),
        "license_or_terms": "Registration required; commercial access fee; ODbL/CC BY-SA per site",
    },
    {
        "artifact_id": "pdbbind_plus_home",
        "source_id": "PDBbind_plus",
        "url": "https://www.pdbbind-plus.org.cn/",
        "filename": "pdbbind_plus_home.html",
        "http_status": "200",
        "content_type": "text/html; charset=utf-8",
        "bytes": 664,
        "sha256": "d0b784851333f976c8739794ccc922c0c19e2d7ebc7c3480a84cfc64f3ab54d9",
        "fetched_at_utc": "2026-12-28T02:05:50.482145+00:00",
        "observed_content": (
            "HTTP 200 minimal Vue SPA shell (664 bytes), title PDBbind+; requires JavaScript; "
            "no affinity records in HTML."
        ),
        "license_or_terms": "Site copyright Shanghai Taoshu; subscription/login terms in app bundle",
    },
    {
        "artifact_id": "hiqbind_home_404",
        "source_id": "HiQBind",
        "url": "https://zhanggroup.org/HiQBind/",
        "filename": "hiqbind_home_404.html",
        "http_status": "404",
        "content_type": "text/html; charset=iso-8859-1",
        "bytes": 1310,
        "sha256": "02b1b217869a3d61a331455f2f358ec0d887d8e307b6fd661cd1a55240c6febe",
        "fetched_at_utc": "2026-12-28T02:05:52.294118+00:00",
        "observed_content": "HTTP 404 Not Found from zhanggroup.org; no HiQBind resource.",
        "license_or_terms": "Not applicable (404); no data obtained",
    },
    {
        "artifact_id": "drugbank_releases",
        "source_id": "DrugBank",
        "url": "https://go.drugbank.com/releases",
        "filename": "drugbank_releases.html",
        "http_status": "403",
        "content_type": "text/html; charset=UTF-8",
        "bytes": 550563,
        "sha256": "b3e975f2c8a693a0d13f55fa6a80190ceccb5c1175ed8536ff38bf9320aebf36",
        "fetched_at_utc": "2026-12-28T02:05:53.801287+00:00",
        "observed_content": (
            "HTTP 403 Cloudflare challenge response, cf-mitigated: challenge; HTML title "
            "'Securing Connection' with Cloudflare challenge body; no release data."
        ),
        "license_or_terms": "Challenge/blocked; cached prior terms: Open Data CC0, other datasets "
        "Attribution-NonCommercial 4.0; academic downloads temporarily paused",
    },
    {
        "artifact_id": "pdbbind_plus_app_js",
        "source_id": "PDBbind_plus",
        "url": "https://www.pdbbind-plus.org.cn/js/app.32eef92a.js",
        "filename": "pdbbind_plus_app.js",
        "http_status": "200",
        "content_type": "application/javascript; charset=utf-8",
        "bytes": 90242,
        "sha256": "72c8577d56634b59e20728def89aa8d5d3ef664a5d545eef27b4fd1d04998db0",
        "fetched_at_utc": "2026-12-28T02:06:07.941835+00:00",
        "observed_content": (
            "PDBbind+ JS bundle: note says PDBbind free-accessible up to version 2020 and "
            "commercialized since version 2021; subscription fee applies; calls /api/register, "
            "/version/list, /version/subscribe, /version/invoice and /pay; routes include "
            "/licenseagreement and /register; footer credits Shanghai Taoshu."
        ),
        "license_or_terms": "Commercial subscription since version 2021; registration/payment APIs",
    },
    {
        "artifact_id": "biolip_current",
        "source_id": "BioLiP",
        "url": "https://zhanggroup.org/BioLiP/",
        "filename": "biolip_current.html",
        "http_status": "200",
        "content_type": "text/html; charset=UTF-8",
        "bytes": 29235,
        "sha256": "569ae4362878781cec4b84684e20e9b3e5b4eb7352a60b85916ab303ca13a1f2",
        "fetched_at_utc": "2026-12-28T02:06:09.944162+00:00",
        "observed_content": (
            "BioLiP current page version 2026-12-25, 4,341,130 entries; BioLiP3 (2026) "
            "integrates experimental PDB complexes with affinity records from curated "
            "databases and LLM-enabled literature mining; states freely available for "
            "non-commercial research use."
        ),
        "license_or_terms": "Freely available for non-commercial research use; BioLiP3 aggregation",
    },
    {
        "artifact_id": "biolip_download",
        "source_id": "BioLiP",
        "url": "https://zhanggroup.org/BioLiP/download.html",
        "filename": "biolip_download.html",
        "http_status": "200",
        "content_type": "text/html; charset=UTF-8",
        "bytes": 24587,
        "sha256": "e710e269af72b203f9fa3bd8f76ef40ac22dad6d14294f02a2cfbbc2f32bf061",
        "fetched_at_utc": "2026-12-28T02:06:30.233060+00:00",
        "observed_content": (
            "BioLiP download guide says all BioLiP data freely available and exposes binding "
            "affinity data files; notes in January 2025 24,809 affinity data from PDBbind-CN "
            "were removed due to licensing issue. No file downloaded."
        ),
        "license_or_terms": "Non-commercial research use; download page notes upstream licensing removal",
    },
    {
        "artifact_id": "zhanggroup_home",
        "source_id": "Zhang_Zhang_group_home",
        "url": "https://zhanggroup.org/",
        "filename": "zhanggroup_home.html",
        "http_status": "200",
        "content_type": "text/html; charset=UTF-8",
        "bytes": 17038,
        "sha256": "50aa554cf8bca59cbdb3bf917f0851fe311f41c587bd330ee3487a6d8e4fe2a1",
        "fetched_at_utc": "2026-12-28T02:06:32.147714+00:00",
        "observed_content": (
            "Zhang Lab services page lists BioLiP but no HiQBind link or entry; used to check "
            "whether HiQBind is discoverable from current lab portal."
        ),
        "license_or_terms": "Informational homepage; no affinity dataset",
    },
    {
        "artifact_id": "pdbbind_old_home_403",
        "source_id": "PDBbind_legacy",
        "url": "http://www.pdbbind.org.cn/",
        "filename": "pdbbind_old_home_403.html",
        "http_status": "403",
        "content_type": "text/html",
        "bytes": 146,
        "sha256": "32f2fa940d4b4fe19aca1e53a24e5aac29c57b7c5ee78588325b87f1b649c864",
        "fetched_at_utc": "2026-12-28T02:06:33.627202+00:00",
        "observed_content": "HTTP 403 Forbidden nginx response (146 bytes); no PDBbind data.",
        "license_or_terms": "Blocked (403); no data obtained",
    },
]

HEAD_PROBES: list[dict[str, str]] = [
    {
        "url": "https://www.guidetopharmacology.org/webServices.jsp",
        "head_status": "200",
    },
    {
        "url": "https://www.guidetopharmacology.org/services/targets/1",
        "head_status": "401",
    },
    {"url": "https://zhanggroup.org/HiQBind/", "head_status": "404"},
    {"url": "https://zhanggroup.org/BioLiP2/", "head_status": "404"},
    {"url": "https://zhanggroup.org/BioLiP/", "head_status": "200"},
    {"url": "https://www.pdbbind-plus.org.cn/", "head_status": "200"},
    {"url": "http://www.pdbbind.org.cn/", "head_status": "403"},
    {"url": "https://go.drugbank.com/releases/latest", "head_status": "200"},
]

EXTRA_ACCESS_ENTRIES: list[dict[str, Any]] = [
    {
        "source_id": "BioLiP",
        "artifact_id": "biolip2_head_probe",
        "url": "https://zhanggroup.org/BioLiP2/",
        "head_status": "404",
        "get_http_status": None,
        "content_type": None,
        "get_bytes": None,
        "get_sha256": None,
        "get_fetched_at_utc": None,
        "local_cache_filename": None,
        "body_saved": False,
        "observed_content": "HEAD probe only returned HTTP 404; body not requested/saved; no BioLiP2 resource.",
        "license_or_terms": "Not applicable (404); no data obtained",
        "decision_note": "Do not guess alternate endpoint; record unreachable route.",
    },
    {
        "source_id": "DrugBank",
        "artifact_id": "drugbank_latest_head_probe",
        "url": "https://go.drugbank.com/releases/latest",
        "head_status": "200",
        "get_http_status": None,
        "content_type": None,
        "get_bytes": None,
        "get_sha256": None,
        "get_fetched_at_utc": None,
        "local_cache_filename": None,
        "body_saved": False,
        "observed_content": (
            "HEAD probe returned HTTP 200 (Cloudflare header); body not fetched because "
            "GET /releases returned 403 challenge; prior cached license page shows academic "
            "downloads temporarily paused and login/account required."
        ),
        "license_or_terms": "Cached prior terms: Open Data CC0; non-Open-Data Attribution-NonCommercial 4.0; login required",
        "decision_note": "No login, credential use, or challenge bypass attempted.",
    },
]

TEXT_CHECKS: dict[str, dict[str, Any]] = {
    "gtop_web_services.html": {
        "present": [
            "only accessible with the use of an API Key",
            "affinityParameter",
            "pKd",
            "Open Data Commons Open Database License (ODbL)",
            "Creative Commons Attribution-ShareAlike 4.0",
        ],
        "absent": [],
    },
    "gtop_access_policy.html": {
        "present": [
            "commercial entities are required to pay an annual fee",
            "REST API Keys",
            "database downloads",
        ],
        "absent": [],
    },
    "gtop_services_target_1.json": {
        "present": ["API key is missing"],
        "absent": [],
    },
    "pdbbind_plus_home.html": {"present": ["PDBbind+"], "absent": []},
    "pdbbind_plus_app.js": {
        "present": [
            "became commercialized since version 2021",
            "subscription fee for obtaining PDBbind version 2021",
            "/api/register",
            "/version/subscribe",
        ],
        "absent": [],
    },
    "hiqbind_home_404.html": {"present": ["404 Not Found"], "absent": []},
    "drugbank_releases.html": {"present": ["Securing Connection", "Cloudflare"], "absent": []},
    "biolip_current.html": {
        "present": [
            "freely available for non-commercial research use",
            "4,341,130",
            "BioLiP3 (2026)",
        ],
        "absent": [],
    },
    "biolip_download.html": {
        "present": [
            "all data from the BioLiP database are freely available",
            "Download binding affinity data",
            "PDBBind-CN are removed due to licensing issue",
        ],
        "absent": [],
    },
    "zhanggroup_home.html": {"present": ["BioLiP"], "absent": ["HiQBind"]},
    "pdbbind_old_home_403.html": {"present": ["403 Forbidden"], "absent": []},
}

PRIOR_CACHED_FILES: dict[str, dict[str, Any]] = {
    "biolip_prior_cached_stage253": {
        "path": str(PRIOR_SOURCES_DIR / "biolip.html"),
        "expected_sha256": "07c972939e4e2618a3d268486fe8b6d3e5822bd58ae3cbb674796ee4298f3592",
        "bytes": 29235,
    },
    "drugbank_license_prior_cached_stage253": {
        "path": str(PRIOR_SOURCES_DIR / "drugbank_license.html"),
        "expected_sha256": "80704a11bdcf1f3013d373239b690eeeff33aebd6e6b8ba0ac137dd1db6c114d",
        "bytes": 184361,
    },
}

SOURCE_VERIFICATION_ROWS: list[dict[str, Any]] = [
    {
        "priority_rank": 1,
        "source_id": "BindingDB_direct",
        "route_class": "FROZEN_WHITELIST_ALLOWED_CURRENT_SNAPSHOT",
        "official_entry_urls": "https://www.bindingdb.org/ (frozen direct CC BY archive already held)",
        "methods_http_statuses": "No new HTTP access in this task; frozen archive SHA-256 verified",
        "archived_evidence_files_and_sha256": (
            "BindingDB_All_202612_tsv.zip sha256=35d5d09c35e296162a66216d471038e6c3415a7a54a024bc2c1e37149bfcb86c; "
            "Stage 2.5/2.5.2/2.5.4/2.5.5 JSON evidence verified"
        ),
        "observed_access_result": (
            "Frozen snapshot re-used; 93,088 direct rows -> 9,999 numeric -> 9,967 RDKit-valid -> 568 strict rows "
            "-> 548 valid records/540 PDBs/329 IKs -> 381 kept + 14 conflicts; clean 6 (4 baseline + 2 new dev-only); "
            "0 new formal eval increment."
        ),
        "license_or_terms": "BindingDB direct curated rows CC BY 4.0 (per frozen contract/source label); no new acquisition",
        "contract_whitelist_status": "ALLOWED (BindingDB_direct)",
        "original_source_identifiers": (
            "BDB record IDs e.g. BDB:410527:Ki and BDB:410529:Ki; PMID/DOI per activity; PDB 3I4A/2JAJ"
        ),
        "affinity_types_and_units": "direct numeric Kd/Ki in nM; '=' relation only; no IC50 substitution",
        "measurement_conditions_if_verified": (
            "pH and temperature fields per parent BindingDB activity; retained in frozen audit; new2 rows pH/T "
            "verified in Stage 2.5.3/2.5.5"
        ),
        "original_to_3d_correspondence": (
            "2 new rows mapped to RCSB ligand contacts (3I4A LN5 39 contacts; 2JAJ D20 40 contacts); "
            "provided InChIKey stereo-unspecified vs structure S-key -> conflict; experimental stereo UNCONFIRMED"
        ),
        "dedup_exposure_independent_split_requirements": (
            "Frozen target/ligand/assay dedup and leakage scans required; baseline split frozen; "
            "new2 are DEV_ONLY and excluded from formal eval"
        ),
        "leakage_audit_requirement": "Full-chain/binding-site/ligand/PDB/prior-cohort leakage checks required; complete for frozen snapshot",
        "archived_verification_status": "frozen snapshot verified; no new acquisition",
        "acquired_activity_rows_this_run": 0,
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "assumption_not_counted_note": "No formal increment; 2 rows remain dev-only due to stereo/label conflict.",
        "estimated_cost_effort": "no acquisition cost (already held); literature confirmation would be separate",
        "acquisition_decision": "KEEP_FROZEN_SNAPSHOT; do not promote 2 dev rows",
        "stop_criterion": (
            "Stop on this snapshot; only owner-approved prospective release plus resolved original labels/stereo "
            "can qualify."
        ),
    },
    {
        "priority_rank": 2,
        "source_id": "RCSB_PDB",
        "route_class": "FROZEN_WHITELIST_ALLOWED_STRUCTURE_SOURCE",
        "official_entry_urls": "https://www.rcsb.org/",
        "methods_http_statuses": "No new HTTP access in this task; frozen CIF/CCD caches verified by prior stages",
        "archived_evidence_files_and_sha256": (
            "Stage 2.5.1 CIF/CCD + Stage 2.5.2 RCSB scan artifacts; components.cif.gz "
            "sha256=25d21514bfe1785ca4f75db07a73dde29a93f4b6f0e648c2dd506b85485cdac7"
        ),
        "observed_access_result": "CC0 structural source only; no binding affinity values; 0 new affinity samples.",
        "license_or_terms": "CC0 1.0 (structure data); per frozen contract",
        "contract_whitelist_status": "ALLOWED (RCSB_PDB; structure only)",
        "original_source_identifiers": "PDB IDs (e.g. 3I4A, 2JAJ) and CCD chem_comp IDs (LN5, D20)",
        "affinity_types_and_units": "none (structural coordinates/contacts only)",
        "measurement_conditions_if_verified": "Not applicable for affinity; crystal resolution/experimental metadata only",
        "original_to_3d_correspondence": "Defines 3D ligand/target contacts; must match original ligand identity/stereo",
        "dedup_exposure_independent_split_requirements": "PDB overlap/leakage and binding-site identity checks required",
        "leakage_audit_requirement": "PDB ID and structural overlap checked against historical cohorts",
        "archived_verification_status": "frozen prior artifacts used; no new files acquired",
        "acquired_activity_rows_this_run": 0,
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "assumption_not_counted_note": "Structure cannot create a Ki/Kd sample by itself.",
        "estimated_cost_effort": "none (auxiliary already held)",
        "acquisition_decision": "KEEP_AS_STRUCTURE_ONLY_REFERENCE",
        "stop_criterion": "Stop if no independent direct affinity record exists for the matched complex.",
    },
    {
        "priority_rank": 3,
        "source_id": "ChEMBL_37",
        "route_class": "FROZEN_SOURCE_REJECTED_LICENSE_AND_LEAKAGE",
        "official_entry_urls": "https://www.ebi.ac.uk/chembl/ (frozen ChEMBL_37 snapshot)",
        "methods_http_statuses": "No new HTTP access; frozen ChEMBL_37 evidence verified",
        "archived_evidence_files_and_sha256": (
            "chembl audit sha256=35fc008929bdca908f73ed8df47821de11e1ebe2c2d58c1f234ce6acfb85a91b; "
            "screening_2064 sha256=92291bd84043469fe2b8c497ab923a3a628c3a26abece95d85d7f500e66dbb8a"
        ),
        "observed_access_result": (
            "2,064 activities -> 406 accepted strict numeric Kd -> 37 strict-3D valid records / 18 PDBs / "
            "18 groups -> 15 kept + 3 conflicts -> 0 clean; license rejected and all groups flagged leakage."
        ),
        "license_or_terms": "ChEMBL_37 CC BY-SA 3.0; explicitly rejected by frozen G4 contract",
        "contract_whitelist_status": "REJECTED (CC BY-SA 3.0 not allowed)",
        "original_source_identifiers": (
            "ChEMBL activity IDs, CHEMBL molecule IDs, ligand InChIKeys, assay IDs, document CHEMBL3885741 "
            "(DOI 10.6019/CHEMBL3885741)"
        ),
        "affinity_types_and_units": (
            "2,064 rows include Kd/Ki/IC50/kon/koff/thermodynamics; only direct Kd '=' nM strict rows (406) passed"
        ),
        "measurement_conditions_if_verified": (
            "Accepted 406 pH 7.2-7.8, temperature 5-35 C; all 2,064 pH 7.2-7.8, T 4-35 C; human targets"
        ),
        "original_to_3d_correspondence": "18 PDB mappings for 37 strict-3D valid records; not clean",
        "dedup_exposure_independent_split_requirements": "Dedup 18 groups; all 15 kept groups flagged leakage; split not usable",
        "leakage_audit_requirement": "Binding-site identity >=0.40 and exact ligand overlap flags present",
        "archived_verification_status": "frozen prior artifacts used; no new files acquired",
        "acquired_activity_rows_this_run": 0,
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "assumption_not_counted_note": "0 clean groups even if license were ignored.",
        "estimated_cost_effort": "none for this audit; contract change would be required and still yields 0 clean",
        "acquisition_decision": "REJECT_UNDER_FROZEN_CONTRACT",
        "stop_criterion": "Stop; license explicitly rejected and leakage flags leave 0 clean.",
    },
    {
        "priority_rank": 4,
        "source_id": "LIT-PCBA",
        "route_class": "LEAKAGE_REFERENCE_ONLY",
        "official_entry_urls": "https://github.com/HongzhouLi/LIT-PCBA (prior cached reference)",
        "methods_http_statuses": "No new HTTP access in this task; frozen leak scan verified",
        "archived_evidence_files_and_sha256": "Stage 2.5.1/2.5.2 LIT-PCBA leakage cache artifacts",
        "observed_access_result": (
            "Leakage reference dataset used against ChEMBL 15 groups and recovery pool; "
            "no clean new affinity increment; 0 acquired rows."
        ),
        "license_or_terms": "Reference-only prior cache; not an allowed new affinity source",
        "contract_whitelist_status": "NOT_AN_ALLOWED_AFFINITY_SOURCE",
        "original_source_identifiers": "Docking/activity reference ligands; prior cache provenance in Stage 2.5.1/2.5.2",
        "affinity_types_and_units": "used only for overlap detection; not new eligible Kd/Ki",
        "measurement_conditions_if_verified": "Not used as new source",
        "original_to_3d_correspondence": "No new target-3D affinity linkage",
        "dedup_exposure_independent_split_requirements": "Exposure reference required against prior cohorts",
        "leakage_audit_requirement": "Must be screened; no new sample allowed",
        "archived_verification_status": "frozen prior artifacts used; no new files acquired",
        "acquired_activity_rows_this_run": 0,
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "assumption_not_counted_note": "Leakage reference cannot add eligible samples.",
        "estimated_cost_effort": "none",
        "acquisition_decision": "KEEP_AS_LEAKAGE_REFERENCE_ONLY",
        "stop_criterion": "Do not count reference compounds as new samples.",
    },
    {
        "priority_rank": 5,
        "source_id": "PubChem",
        "route_class": "AUXILIARY_METADATA_ONLY",
        "official_entry_urls": "https://pubchem.ncbi.nlm.nih.gov/ (prior cached pairs)",
        "methods_http_statuses": "No new HTTP access in this task; prior cached 2 CID lookups verified",
        "archived_evidence_files_and_sha256": "Stage 2.5.3/2.5.4 cached PubChem CID records for 410527/410529",
        "observed_access_result": "Auxiliary CID/stereo evidence only: CID 44593548 and CID 11413609; 0 new affinity rows.",
        "license_or_terms": "Public domain/auxiliary annotations; no new affinity data acquired",
        "contract_whitelist_status": "AUXILIARY_ONLY (not an affinity source)",
        "original_source_identifiers": "CID 44593548 and CID 11413609 for the two known dev-only rows",
        "affinity_types_and_units": "No new direct Ki/Kd records counted",
        "measurement_conditions_if_verified": "Not used for new sample",
        "original_to_3d_correspondence": "Confirms stereochemical synonym context, not experimental source truth",
        "dedup_exposure_independent_split_requirements": "Would require full exposure checks if used",
        "leakage_audit_requirement": "Not used as new candidate",
        "archived_verification_status": "frozen prior artifacts used; no new files acquired",
        "acquired_activity_rows_this_run": 0,
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "assumption_not_counted_note": "CID lookup alone is not an experimental affinity sample.",
        "estimated_cost_effort": "none",
        "acquisition_decision": "AUXILIARY_ONLY",
        "stop_criterion": "Stop if no primary affinity source is linked.",
    },
    {
        "priority_rank": 6,
        "source_id": "Guide_to_Pharmacology_GtoPdb",
        "route_class": "LIVE_VERIFIED_OUTSIDE_WHITELIST_REGISTRATION_API_KEY",
        "official_entry_urls": (
            "https://www.guidetopharmacology.org/webServices.jsp; "
            "https://www.guidetopharmacology.org/gtopdbAccessPolicy.jsp; "
            "https://www.guidetopharmacology.org/services/targets/1"
        ),
        "methods_http_statuses": (
            "HEAD webServices 200, GET webServices 200; HEAD targets/1 401, GET targets/1 401; "
            "GET access policy 200"
        ),
        "archived_evidence_files_and_sha256": (
            "gtop_web_services.html 91,016 B sha256=d8a79f795899e048cd506c3b7d5da5cef94fb0b59de5ccf299aacadcf09df5ac; "
            "gtop_services_target_1.json 161 B sha256=e560caf5581f7874c431f6882170372043d51d5fa85f1fe45291f9ddec06aef3; "
            "gtop_access_policy.html 35,175 B sha256=217c337da964d820e7022a35e5ffbfbecf4adb7850991f057e8b3d45a653dc39"
        ),
        "observed_access_result": (
            "Docs/policy fetchable; unauthenticated API returns HTTP 401 API key missing. Registration and API key "
            "required; no login/registration performed; 0 activity rows downloaded."
        ),
        "license_or_terms": (
            "ODbL 1.0 database + CC BY-SA 4.0 contents; all users register; commercial entities pay annual access fee "
            "(website/API/downloads); not whitelisted by frozen G4 contract"
        ),
        "contract_whitelist_status": "OUTSIDE_WHITELIST (ODbL/CC BY-SA; registration/fee)",
        "original_source_identifiers": (
            "Docs expose target/ligand identifiers and affinityParameter pA2/pEC50/pIC50/pKB/pKd/pKi; "
            "actual ligand/target IDs not retrieved without API key"
        ),
        "affinity_types_and_units": (
            "documented affinityParameter values include pKd/pKi (log-scale p-units) and pIC50/pEC50 etc.; "
            "no rows acquired; raw Ki/Kd + units not independently verified"
        ),
        "measurement_conditions_if_verified": (
            "documented filters include species and affinity threshold; pH/temperature conditions not verified "
            "without data; no counts confirmed"
        ),
        "original_to_3d_correspondence": "Would require ligand-identifiers -> PDB mapping; not acquired",
        "dedup_exposure_independent_split_requirements": "Full dedup/exposure/split audit required only after acquisition",
        "leakage_audit_requirement": "Not audited because no rows acquired; would require frozen leakage pipeline",
        "archived_verification_status": "live 2026-12-28 verification; docs/401 archived; no data acquired",
        "acquired_activity_rows_this_run": 0,
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "assumption_not_counted_note": (
            "Unquantified potential only; registration/API key/commercial fee and contract license change would be "
            "required. Not counted."
        ),
        "estimated_cost_effort": (
            "medium for registration/API access; commercial license fee may apply; high for primary-3D validation"
        ),
        "acquisition_decision": (
            "STOP_WITHOUT_OWNER_REGISTRATION_LICENSE_CHANGE; do not register or use credentials"
        ),
        "stop_criterion": (
            "Stop if login/API key/corporate fee or contract license change is required; also stop if no "
            "direct Kd/Ki + pH/temperature + ligand 3D match can be verified."
        ),
    },
    {
        "priority_rank": 7,
        "source_id": "PDBbind_plus",
        "route_class": "LIVE_VERIFIED_OUTSIDE_WHITELIST_PAID_SUBSCRIPTION",
        "official_entry_urls": (
            "https://www.pdbbind-plus.org.cn/; https://www.pdbbind-plus.org.cn/js/app.32eef92a.js"
        ),
        "methods_http_statuses": "HEAD home 200; GET home 200 (664 B SPA); GET JS bundle 200 (90,242 B)",
        "archived_evidence_files_and_sha256": (
            "pdbbind_plus_home.html 664 B sha256=d0b784851333f976c8739794ccc922c0c19e2d7ebc7c3480a84cfc64f3ab54d9; "
            "pdbbind_plus_app.js 90,242 B sha256=72c8577d56634b59e20728def89aa8d5d3ef664a5d545eef27b4fd1d04998db0"
        ),
        "observed_access_result": (
            "SPA survived without JavaScript data; JS bundle states PDBbind free up to version 2020 and commercialized "
            "since version 2021, subscription fee for 2021+, /api/register and /version/subscribe/payment routes; "
            "no registration/payment attempted; 0 activity rows."
        ),
        "license_or_terms": (
            "Commercial subscription since version 2021 per site JS; commercial copyright; not whitelisted by frozen contract"
        ),
        "contract_whitelist_status": "OUTSIDE_WHITELIST (commercial subscription)",
        "original_source_identifiers": "PDBbind+ SPA exposes version/subscription routes; no affinity identifiers retrieved",
        "affinity_types_and_units": "Not verified (no data downloaded)",
        "measurement_conditions_if_verified": "Not verified without subscription/data",
        "original_to_3d_correspondence": "Requires licensed data; not acquired",
        "dedup_exposure_independent_split_requirements": "Required if ever acquired; not performed",
        "leakage_audit_requirement": "Not audited; no rows acquired",
        "archived_verification_status": "live 2026-12-28 verification; archived SPA+JS; no data acquired",
        "acquired_activity_rows_this_run": 0,
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "assumption_not_counted_note": (
            "Unknown yield; paid subscription and contract change required. Not counted."
        ),
        "estimated_cost_effort": "high (subscription fee + registration + license review)",
        "acquisition_decision": "STOP_PAID_SUBSCRIPTION_OUTSIDE_WHITELIST; do not pay/register",
        "stop_criterion": (
            "Stop if payment/subscription, license restriction, or contract change is required; do not use "
            "unpaywalled mirrors or bypass."
        ),
    },
    {
        "priority_rank": 8,
        "source_id": "PDBbind_legacy",
        "route_class": "LIVE_VERIFIED_BLOCKED_403",
        "official_entry_urls": "http://www.pdbbind.org.cn/",
        "methods_http_statuses": "HEAD 403; GET 403 (146 B nginx Forbidden)",
        "archived_evidence_files_and_sha256": (
            "pdbbind_old_home_403.html 146 B sha256=32f2fa940d4b4fe19aca1e53a24e5aac29c57b7c5ee78588325b87f1b649c864"
        ),
        "observed_access_result": "HTTP 403 Forbidden from legacy pdbbind.org.cn; no data obtained; no retry.",
        "license_or_terms": "Blocked; no license access granted",
        "contract_whitelist_status": "OUTSIDE_WHITELIST / NOT ACCESSIBLE",
        "original_source_identifiers": "None obtained",
        "affinity_types_and_units": "Not verified",
        "measurement_conditions_if_verified": "Not verified",
        "original_to_3d_correspondence": "Not verified",
        "dedup_exposure_independent_split_requirements": "Not performed",
        "leakage_audit_requirement": "Not performed",
        "archived_verification_status": "live 2026-12-28 verification; 403 body archived; no data acquired",
        "acquired_activity_rows_this_run": 0,
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "assumption_not_counted_note": "Not accessible; not counted.",
        "estimated_cost_effort": "low to document only; no legal access gained",
        "acquisition_decision": "STOP_BLOCKED_403; no retry/bypass",
        "stop_criterion": "Stop after 403; do not bypass block or guess alternate URLs.",
    },
    {
        "priority_rank": 9,
        "source_id": "DrugBank",
        "route_class": "LIVE_VERIFIED_OUTSIDE_WHITELIST_LOGIN_AND_NONCOMMERCIAL",
        "official_entry_urls": (
            "https://go.drugbank.com/releases; https://go.drugbank.com/releases/latest; "
            "cached https://go.drugbank.com/releases/latest license page"
        ),
        "methods_http_statuses": (
            "HEAD latest 200; GET /releases 403 Cloudflare challenge (title 'Securing Connection'); "
            "no GET body for latest; cached prior license page SHA verified"
        ),
        "archived_evidence_files_and_sha256": (
            "drugbank_releases.html 550,563 B sha256=b3e975f2c8a693a0d13f55fa6a80190ceccb5c1175ed8536ff38bf9320aebf36; "
            "prior cached drugbank_license.html 184,361 B sha256=80704a11bdcf1f3013d373239b690eeeff33aebd6e6b8ba0ac137dd1db6c114d"
        ),
        "observed_access_result": (
            "Public /releases blocked by Cloudflare 403; cached license page shows release 5.1.22 (2026-06-27), "
            "Open Data CC0, other datasets Attribution-NonCommercial 4.0, login/curl -u EMAIL:PASSWORD required, "
            "and academic downloads temporarily paused. No login or download attempted; 0 rows."
        ),
        "license_or_terms": (
            "Open Data CC0; other datasets Attribution-NonCommercial 4.0; academic license requires login and "
            "downloads currently paused; outside whitelist"
        ),
        "contract_whitelist_status": "OUTSIDE_WHITELIST (non-commercial/login)",
        "original_source_identifiers": "DrugBank IDs not retrieved; no download",
        "affinity_types_and_units": "Not verified without legal download",
        "measurement_conditions_if_verified": "Not verified",
        "original_to_3d_correspondence": "Not verified",
        "dedup_exposure_independent_split_requirements": "Not performed",
        "leakage_audit_requirement": "Not performed",
        "archived_verification_status": "live 2026-12-28 status; 403 archived; prior license page verified; no data acquired",
        "acquired_activity_rows_this_run": 0,
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "assumption_not_counted_note": "No data accessible; not counted.",
        "estimated_cost_effort": "high (account/login, paused academic access, license/commercial constraints)",
        "acquisition_decision": "STOP_LOGIN_NONCOMMERCIAL_OUTSIDE_WHITELIST; no credentials",
        "stop_criterion": (
            "Stop if account login, non-commercial-only license, paused academic downloads, or contract change is "
            "required; do not bypass challenge."
        ),
    },
    {
        "priority_rank": 10,
        "source_id": "BioLiP",
        "route_class": "LIVE_VERIFIED_OUTSIDE_WHITELIST_NONCOMMERCIAL_AGGREGATOR",
        "official_entry_urls": (
            "https://zhanggroup.org/BioLiP/; https://zhanggroup.org/BioLiP/download.html; "
            "https://zhanggroup.org/; https://zhanggroup.org/BioLiP2/"
        ),
        "methods_http_statuses": (
            "HEAD BioLiP 200, GET BioLiP 200; GET download 200; GET lab home 200; "
            "HEAD BioLiP2 404; biolip_prior_cached_stage253 exact-path hash verified"
        ),
        "archived_evidence_files_and_sha256": (
            "biolip_current.html 29,235 B sha256=569ae4362878781cec4b84684e20e9b3e5b4eb7352a60b85916ab303ca13a1f2; "
            "biolip_download.html 24,587 B sha256=e710e269af72b203f9fa3bd8f76ef40ac22dad6d14294f02a2cfbbc2f32bf061; "
            "zhanggroup_home.html 17,038 B sha256=50aa554cf8bca59cbdb3bf917f0851fe311f41c587bd330ee3487a6d8e4fe2a1"
        ),
        "observed_access_result": (
            "BioLiP current 2026-12-25 has 4,341,130 entries; BioLiP3 (2026) aggregates PDB structures with curated "
            "affinity records and LLM literature mining; download page offers affinity files but notes 24,809 "
            "PDBbind-CN affinity data removed in Jan-2025 due to licensing. No files downloaded; 0 rows."
        ),
        "license_or_terms": (
            "Freely available for non-commercial research use; aggregated/secondary affinity data; outside whitelist"
        ),
        "contract_whitelist_status": "OUTSIDE_WHITELIST (non-commercial; secondary aggregator)",
        "original_source_identifiers": "PDB IDs/ligands/affinity files advertised, but not downloaded; primary sources unverified",
        "affinity_types_and_units": "Advertises binding affinity data; types/units not acquired or independently verified",
        "measurement_conditions_if_verified": "Not verified; would need original primary assay conditions",
        "original_to_3d_correspondence": "Contains PDB-linked complexes, but ligand/affinity primary linkage unverified",
        "dedup_exposure_independent_split_requirements": (
            "Would require deduplicating against PDB/BindingDB/ChEMBL and full exposure audit"
        ),
        "leakage_audit_requirement": "Unknown until data acquired; cannot count without primary records and leakage scan",
        "archived_verification_status": "live 2026-12-28 verification; pages archived; no data acquired",
        "acquired_activity_rows_this_run": 0,
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "assumption_not_counted_note": (
            "Secondary/LLM-mined affinity aggregation; unknown unique yield and non-commercial terms. Not counted."
        ),
        "estimated_cost_effort": (
            "medium for download/inspection; high for primary re-verification + licensing/contract review"
        ),
        "acquisition_decision": "STOP_NONCOMMERCIAL_SECONDARY_AGGREGATOR; no bulk download",
        "stop_criterion": (
            "Stop if non-commercial-only use, secondary aggregation cannot be traced to primary experiments, or "
            "contract change is required; do not count LLM-mined affinity without primary confirmation."
        ),
    },
    {
        "priority_rank": 11,
        "source_id": "HiQBind",
        "route_class": "LIVE_VERIFIED_UNREACHABLE_404",
        "official_entry_urls": "https://zhanggroup.org/HiQBind/; https://zhanggroup.org/",
        "methods_http_statuses": (
            "HEAD HiQBind 404, GET HiQBind 404 (1,310 B); GET Zhang lab home 200; no HiQBind link on home"
        ),
        "archived_evidence_files_and_sha256": (
            "hiqbind_home_404.html 1,310 B sha256=02b1b217869a3d61a331455f2f358ec0d887d8e307b6fd661cd1a55240c6febe; "
            "zhanggroup_home.html 17,038 B sha256=50aa554cf8bca59cbdb3bf917f0851fe311f41c587bd330ee3487a6d8e4fe2a1"
        ),
        "observed_access_result": (
            "No HiQBind route at zhanggroup.org/HiQBind (404); Zhang lab homepage lists BioLiP and other tools but "
            "no HiQBind link. No guessed alternate URL; 0 rows."
        ),
        "license_or_terms": "Not applicable (resource not found)",
        "contract_whitelist_status": "NOT_ACCESSIBLE / UNVERIFIED",
        "original_source_identifiers": "None obtained",
        "affinity_types_and_units": "Not verified",
        "measurement_conditions_if_verified": "Not verified",
        "original_to_3d_correspondence": "Not verified",
        "dedup_exposure_independent_split_requirements": "Not performed",
        "leakage_audit_requirement": "Not performed",
        "archived_verification_status": "live 2026-12-28 verification; 404 body archived; no data acquired",
        "acquired_activity_rows_this_run": 0,
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "assumption_not_counted_note": "Unreachable; not counted.",
        "estimated_cost_effort": "low to document; no route available",
        "acquisition_decision": "STOP_UNREACHABLE_404; do not guess URLs",
        "stop_criterion": "Stop if official URL is 404 and no link appears on lab portal; wait for owner-provided URL.",
    },
    {
        "priority_rank": 12,
        "source_id": "PDSP",
        "route_class": "PRIOR_UNAVAILABLE_NO_NEW_ACCESS",
        "official_entry_urls": "Prior Stage 2.5.3/2.5.4 evidence entry (unavailable)",
        "methods_http_statuses": "No new access attempted; prior frozen audit reported unavailable",
        "archived_evidence_files_and_sha256": (
            "stage25_4 audit sha256=497fd96da074ffc131caca2710134b13b020de0f1cd4545b69c4fc90b7362a89"
        ),
        "observed_access_result": "Prior audit recorded unavailable; no new URL guessed; 0 rows.",
        "license_or_terms": "Not verified (resource unavailable)",
        "contract_whitelist_status": "NOT_VERIFIED / OUTSIDE_WHITELIST",
        "original_source_identifiers": "None obtained",
        "affinity_types_and_units": "Not verified",
        "measurement_conditions_if_verified": "Not verified",
        "original_to_3d_correspondence": "Not verified",
        "dedup_exposure_independent_split_requirements": "Not performed",
        "leakage_audit_requirement": "Not performed",
        "archived_verification_status": "prior unavailable; no new access",
        "acquired_activity_rows_this_run": 0,
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "assumption_not_counted_note": "No data; not counted.",
        "estimated_cost_effort": "low; currently unavailable",
        "acquisition_decision": "STOP_UNAVAILABLE; revisit only if owner supplies reachable official URL",
        "stop_criterion": "Stop while unavailable; no URL guessing.",
    },
    {
        "priority_rank": 13,
        "source_id": "Binding_MOAD",
        "route_class": "PRIOR_UNAVAILABLE_NO_NEW_ACCESS",
        "official_entry_urls": "Prior Stage 2.5.3/2.5.4 evidence entry (unavailable/anomaly)",
        "methods_http_statuses": "No new access attempted; prior frozen audit reported unavailable/anomaly",
        "archived_evidence_files_and_sha256": (
            "stage25_4 audit sha256=497fd96da074ffc131caca2710134b13b020de0f1cd4545b69c4fc90b7362a89"
        ),
        "observed_access_result": "Prior audit recorded unreachable/binding anomaly; no new URL guessed; 0 rows.",
        "license_or_terms": "Not verified (resource unavailable)",
        "contract_whitelist_status": "NOT_VERIFIED / OUTSIDE_WHITELIST",
        "original_source_identifiers": "None obtained",
        "affinity_types_and_units": "Not verified",
        "measurement_conditions_if_verified": "Not verified",
        "original_to_3d_correspondence": "Not verified",
        "dedup_exposure_independent_split_requirements": "Not performed",
        "leakage_audit_requirement": "Not performed",
        "archived_verification_status": "prior unavailable/anomaly; no new access",
        "acquired_activity_rows_this_run": 0,
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "confirmed_new_eligible_samples_total": 0,
        "assumption_not_counted_note": "No data; not counted.",
        "estimated_cost_effort": "low; currently unavailable",
        "acquisition_decision": "STOP_UNAVAILABLE; revisit only if owner supplies reachable official URL",
        "stop_criterion": "Stop while unavailable/anomalous; no URL guessing.",
    },
]

SCENARIO_DEFINITIONS: list[dict[str, Any]] = [
    {
        "scenario_id": "S0_actual_verified_2026_12_28",
        "scenario_type": "MEASURED_ACTUAL",
        "assumption": (
            "No hypothetical promotion, no contract/license change, no new eligible source data: "
            "only frozen snapshot and the 2026-12-28 live public-source access checks."
        ),
        "is_counted_in_official_gate": "TRUE",
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "official_Ki_before": 2,
        "official_Kd_before": 0,
        "hypothetical_added_Ki": 0,
        "hypothetical_added_Kd": 0,
        "resulting_Ki_of_200": 2,
        "resulting_Kd_of_200": 0,
        "shortfall_Ki_to_200": 198,
        "shortfall_Kd_to_200": 200,
        "basis": (
            "Official Stage 2.5 baseline + Stage 2.5.1/2.5.2/2.5.3/2.5.4/2.5.5 audits: "
            "Ki 2/200, Kd 0/200; new eligible evidence after live access checks = 0."
        ),
        "required_conditions": "Frozen G4 contract as-is; no changes to whitelist/protocol.",
        "estimated_cost_effort": "sunk audit cost; additional cost to reach 200 under frozen whitelist = unbounded/unknown",
        "stop_criterion": (
            "Stop attempting to reach 200 through frozen BindingDB/ChEMBL/RCSB snapshot; 0 new eligible; "
            "owner must decide next protocol/source scope."
        ),
    },
    {
        "scenario_id": "S1_hypothetical_promote_two_dev_only_rows",
        "scenario_type": "HYPOTHETICAL_NOT_COUNTED",
        "assumption": (
            "Hypothetically resolve experimental stereo and original compound-number labels for 410527/410529 "
            "and obtain owner approval to promote BOTH dev-only rows into independent evaluation."
        ),
        "is_counted_in_official_gate": "FALSE",
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "official_Ki_before": 2,
        "official_Kd_before": 0,
        "hypothetical_added_Ki": 2,
        "hypothetical_added_Kd": 0,
        "resulting_Ki_of_200": 4,
        "resulting_Kd_of_200": 0,
        "shortfall_Ki_to_200": 196,
        "shortfall_Kd_to_200": 200,
        "basis": (
            "Stage 2.5.2 new2 groups (410527/410529) are DEV_ONLY with provided-vs-structure InChIKey conflict "
            "and experimental stereochemistry UNCONFIRMED; not counted in S0."
        ),
        "required_conditions": (
            "Both rows need original 2012 full text/supplement confirming experimental stereo and compound label, "
            "plus owner protocol approval; even then still fails 200-floor."
        ),
        "estimated_cost_effort": "medium (publisher/primary literature retrieval); no evidence current access succeeds",
        "stop_criterion": (
            "Stop pursuing as a standalone completion path: even +2 Ki gives 4/200 (196 short) and every further "
            "row requires same primary+leakage+split proof; do not promote while stereo UNKNOWN."
        ),
    },
    {
        "scenario_id": "S2_hypothetical_resolve_all_known_conflicts_and_dev_rows",
        "scenario_type": "HYPOTHETICAL_NOT_COUNTED",
        "assumption": (
            "Hypothetically all known dedup-conflict keys (baseline 16, recovery 14 with 11 overlap, ChEMBL 3) "
            "resolve favorably to one clean group each, ChEMBL license is ignored, and the 2 dev-only rows are "
            "promoted too."
        ),
        "is_counted_in_official_gate": "FALSE",
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "official_Ki_before": 2,
        "official_Kd_before": 0,
        "hypothetical_added_Ki": 20,
        "hypothetical_added_Kd": 4,
        "resulting_Ki_of_200": 22,
        "resulting_Kd_of_200": 4,
        "shortfall_Ki_to_200": 178,
        "shortfall_Kd_to_200": 196,
        "basis": (
            "Conflict union: baseline 16 Ki + recovery 14 (13 Ki, 1 Kd) minus 11 overlapping = 18 Ki + 1 Kd "
            "BindingDB conflicts; ChEMBL conflicts 3 Kd; plus 2 dev-only Ki = 18+2=20 Ki and 1+3=4 Kd. "
            "Optimistic upper-bound resolution, not observed data; ChEMBL also has license/leakage blockers."
        ),
        "required_conditions": (
            "Requires primary records resolving each conflict, ChEMBL license/protocol change, leakage re-audit, "
            "and experimental proof for dev rows; all hypothetical."
        ),
        "estimated_cost_effort": "high (primary literature/patent/assay for every conflict; owner protocol changes)",
        "stop_criterion": (
            "Stop as completion route: even all known conflicts resolved + 2 dev rows gives at best 22/200 Ki "
            "and 4/200 Kd, still far below floor."
        ),
    },
    {
        "scenario_id": "S3_hypothetical_reacquire_chembl_excluded_1658_under_contract_change",
        "scenario_type": "HYPOTHETICAL_NOT_COUNTED",
        "assumption": (
            "Hypothetically the owner changes contract to allow ChEMBL CC BY-SA and all 1,658 excluded ChEMBL rows "
            "are re-verified as primary direct numeric Kd/Ki with conditions, 3D, and leakage clearance."
        ),
        "is_counted_in_official_gate": "FALSE",
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "official_Ki_before": 2,
        "official_Kd_before": 0,
        "hypothetical_added_Ki": "unquantified (upper-bound 1658 if every excluded row were magically made eligible)",
        "hypothetical_added_Kd": "unquantified",
        "resulting_Ki_of_200": "unquantified; no measured increase",
        "resulting_Kd_of_200": "unquantified; no measured increase",
        "shortfall_Ki_to_200": "still >=0 after any unverified count; not computed as claim",
        "shortfall_Kd_to_200": "still >=0 after any unverified count; not computed as claim",
        "basis": (
            "Excluded 1,658 rows are mostly IC50/kinetics/thermodynamics (no direct equilibrium Kd/Ki); "
            "26 rows are non-strict relation/uppercase unit issues; accepted 406 already has 0 clean due to "
            "license + leakage + missing 3D. 1,658 is an extreme count of rows, not eligible yield."
        ),
        "required_conditions": (
            "Contract license/leakage change, primary verification of each row, full 3D mapping, dedup/exposure, "
            "and independent split; none observed."
        ),
        "estimated_cost_effort": "very high (legal + manual curation across 1,658 activities/46 assays)",
        "stop_criterion": (
            "Stop unless owner explicitly changes contract and a bounded pilot confirms direct Kd/Ki + 3D + leakage "
            "clearance; never substitute IC50/kinetics/thermodynamics."
        ),
    },
    {
        "scenario_id": "S4_hypothetical_license_gtopdb_pdbbindplus_or_noncommercial_sources",
        "scenario_type": "HYPOTHETICAL_NOT_COUNTED",
        "assumption": (
            "Hypothetically owner authorizes one or more new outside-whitelist sources (GtoPdb, PDBbind+, DrugBank, "
            "BioLiP) including fees/login/non-commercial negotiation and primary-3D verification."
        ),
        "is_counted_in_official_gate": "FALSE",
        "confirmed_new_formal_Ki": 0,
        "confirmed_new_formal_Kd": 0,
        "official_Ki_before": 2,
        "official_Kd_before": 0,
        "hypothetical_added_Ki": "unknown (no data acquired; must not estimate without pilot)",
        "hypothetical_added_Kd": "unknown (no data acquired; must not estimate without pilot)",
        "resulting_Ki_of_200": "unknown; no measured increase",
        "resulting_Kd_of_200": "unknown; no measured increase",
        "shortfall_Ki_to_200": "198 if no pilot success; cannot claim reduction",
        "shortfall_Kd_to_200": "200 if no pilot success; cannot claim reduction",
        "basis": (
            "Live checks found HTTP 401/403/404, registration/API key, subscription/payment, non-commercial terms, "
            "and/or secondary aggregation; 0 activity rows acquired."
        ),
        "required_conditions": (
            "Owner license approval + contract amendment, legal/fee review, registration without bypass, primary "
            "Kd/Ki+unit+pH/temp+3D+leakage verification, and independent split."
        ),
        "estimated_cost_effort": (
            "high/uncertain (GtoPdb commercial fee possible; PDBbind+ subscription; DrugBank account/noncommercial; "
            "BioLiP primary re-verification)"
        ),
        "stop_criterion": (
            "Stop immediately if login/API key/payment is required without owner approval, if license forbids "
            "commercial/redistribution, or if no concrete direct Kd/Ki pilot records pass 3D/leakage; do not "
            "bypass restrictions."
        ),
    },
]

PRIOR_STRATEGY_SOURCE_MAP: dict[str, str] = {
    "BindingDB_direct": "BindingDB_direct",
    "RCSB_PDB": "RCSB_PDB",
    "ChEMBL_37": "ChEMBL_37",
    "LIT-PCBA": "LIT-PCBA",
    "PubChem": "PubChem",
    "Guide_to_Pharmacology_GtoPdb": "Guide_to_Pharmacology_GtoPdb",
    "PDBbind_plus": "PDBbind",
    "PDBbind_legacy": "PDBbind",
    "DrugBank": "DrugBank",
    "BioLiP": "BioLiP",
    "HiQBind": "HiQBind",
    "PDSP": "PDSP",
    "Binding_MOAD": "Binding_MOAD",
}
EXPECTED_PRIOR_STRATEGY_SOURCE_IDS = {
    "BindingDB_direct",
    "ChEMBL_37",
    "RCSB_PDB",
    "LIT-PCBA",
    "Guide_to_Pharmacology_GtoPdb",
    "PDBbind",
    "HiQBind",
    "DrugBank",
    "BioLiP",
    "PubChem",
    "PDSP",
    "Binding_MOAD",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_path(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=fieldnames, extrasaction="ignore", lineterminator="\n"
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fieldnames})


def verify_frozen_inputs() -> dict[str, dict[str, Any]]:
    summary: dict[str, dict[str, Any]] = {}
    for name, (relpath, expected_sha, expected_bytes) in FROZEN_INPUTS.items():
        path = REPO_ROOT / relpath
        if not path.is_file():
            raise FileNotFoundError(f"missing frozen input {relpath}")
        data = path.read_bytes()
        actual_sha = sha256_bytes(data)
        if actual_sha != expected_sha or len(data) != expected_bytes:
            raise RuntimeError(
                f"frozen input mismatch {name}: expected {expected_sha}/{expected_bytes}, "
                f"got {actual_sha}/{len(data)}"
            )
        summary[name] = {
            "path": relpath,
            "sha256": actual_sha,
            "bytes": len(data),
            "verified": True,
        }
    return summary


def classify_screening_row(row: dict[str, str]) -> str:
    """Classify one screening row into one of six exclusive accounting buckets."""
    if row.get("passes_strict_filter") == "true":
        return "accepted_strict_numeric_Kd"
    if row.get("standard_type") == "IC50":
        return "excluded_ic50"
    if row.get("standard_type") in {"kon", "k_off", "koff", "k_on"}:
        return "excluded_kinetic_rate"
    if row.get("standard_type") in {"deltaG", "deltaH", "TdeltaS"}:
        return "excluded_thermodynamic"
    if row.get("standard_type") == "Kd" and row.get("standard_relation") != "=":
        return "excluded_kd_non_strict_relation"
    if row.get("standard_type") == "KD":
        return "excluded_uppercase_KD_missing_unit"
    raise ValueError(f"unclassified screening row: {row.get('activity_id')}")


def _sorted_unique(rows: list[dict[str, str]], key: str, numeric: bool = False) -> list[str]:
    vals = {row.get(key, "") for row in rows if row.get(key, "") != ""}
    if numeric:
        return sorted(vals, key=lambda x: float(x))
    return sorted(vals)


def _fmt_values(vals: list[str]) -> str:
    return "|".join(vals) if vals else "(none)"


def build_screening_exclusion_rows(rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    if len(rows) != 2064:
        raise ValueError(f"screening row count must be 2064, got {len(rows)}")
    buckets: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        buckets.setdefault(classify_screening_row(row), []).append(row)
    counts = {key: len(value) for key, value in buckets.items()}
    if counts != EXPECTED_SCREENING_CATEGORY_COUNTS:
        raise ValueError(
            f"screening category counts changed: got {counts}, expected "
            f"{EXPECTED_SCREENING_CATEGORY_COUNTS}"
        )
    output: list[dict[str, Any]] = []
    for category_id, expected in EXPECTED_SCREENING_CATEGORY_COUNTS.items():
        subset = buckets[category_id]
        meta = SCREENING_CATEGORY_META[category_id]
        output.append(
            {
                "disposition_id": category_id,
                "disposition_bucket": meta["bucket"],
                "strict_filter_pass": "true" if category_id.startswith("accepted") else "false",
                "row_count": len(subset),
                "share_of_2064_pct": f"{100.0 * len(subset) / 2064:.4f}",
                "distinct_assays": len({r["assay_chembl_id"] for r in subset}),
                "distinct_molecules": len({r["molecule_chembl_id"] for r in subset}),
                "distinct_ligand_inchikeys": len({r["ligand_inchikey"] for r in subset}),
                "distinct_targets": len({r["target_chembl_id"] for r in subset}),
                "standard_type_values": _fmt_values(_sorted_unique(subset, "standard_type")),
                "relation_values": _fmt_values(_sorted_unique(subset, "standard_relation")),
                "standard_units_values": _fmt_values(_sorted_unique(subset, "standard_units")),
                "standard_flag_values": _fmt_values(_sorted_unique(subset, "standard_flag")),
                "ph_values": _fmt_values(_sorted_unique(subset, "ph", numeric=True)),
                "temperature_c_values": _fmt_values(_sorted_unique(subset, "temperature_c", numeric=True)),
                "strict_filter_rule": meta["strict_filter_rule"],
                "reacquisition_possible_under_frozen_contract": meta[
                    "reacquisition_possible_under_frozen_contract"
                ],
                "reacquisition_route": meta["reacquisition_route"],
                "blocking_rule": meta["blocking_rule"],
                "estimated_cost_effort": meta["estimated_cost_effort"],
                "stop_criterion": meta["stop_criterion"],
                "expected_row_count": expected,
            }
        )
    total = sum(row["row_count"] for row in output)
    if total != 2064:
        raise ValueError(f"screening partition does not sum to 2064: {total}")
    return output


def build_downstream_rows(
    screening_rows: list[dict[str, str]],
    chembl_json: dict[str, Any],
    dedup_rows: list[dict[str, str]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    accepted = [r for r in screening_rows if r["passes_strict_filter"] == "true"]
    if len(accepted) != 406:
        raise ValueError(f"expected 406 accepted rows, got {len(accepted)}")
    valid = [r for r in accepted if r["strict_3d_valid"] == "true"]
    invalid = [r for r in accepted if r["strict_3d_valid"] == "false"]
    if len(valid) != 37 or len(invalid) != 369:
        raise ValueError(
            f"expected 37 strict-valid and 369 strict-invalid rows, got {len(valid)}/{len(invalid)}"
        )
    reason_occurrences: Counter[str] = Counter()
    reason_affected: Counter[str] = Counter()
    reason_combinations: Counter[tuple[str, ...]] = Counter()
    for row in invalid:
        raw = row.get("strict_3d_reason_summary") or "{}"
        parsed = json.loads(raw)
        if not isinstance(parsed, dict) or not parsed:
            raise ValueError(f"invalid strict 3D reason summary for {row.get('activity_id')}")
        reason_combinations[tuple(sorted(parsed))] += 1
        for token, value in parsed.items():
            if token not in DOWNSTREAM_REASON_LABELS:
                raise ValueError(f"unknown strict 3D reason token {token}")
            reason_occurrences[token] += int(value)
            reason_affected[token] += 1
    expected_occurrences = {
        "no_ligand_pdb_mapping": 246,
        "no_target_sequence_match_in_cif": 907,
        "ligand_element_composition_mismatch": 10,
        "no_ligand_contacting_chain_sequence_match": 4,
    }
    expected_affected = {
        "no_ligand_pdb_mapping": 246,
        "no_target_sequence_match_in_cif": 119,
        "ligand_element_composition_mismatch": 5,
        "no_ligand_contacting_chain_sequence_match": 4,
    }
    if dict(reason_occurrences) != expected_occurrences:
        raise ValueError(f"strict 3D reason occurrences mismatch: {dict(reason_occurrences)}")
    if dict(reason_affected) != expected_affected:
        raise ValueError(f"strict 3D affected-row counts mismatch: {dict(reason_affected)}")
    pdbs = {
        pdb
        for row in valid
        for pdb in row.get("strict_3d_valid_pdb_ids", "").split(";")
        if pdb
    }
    if len(pdbs) != 18:
        raise ValueError(f"expected 18 valid PDBs, got {len(pdbs)}")
    dedup = chembl_json["dedup_and_conflicts"]
    if (
        dedup["input_records"] != 37
        or dedup["raw_groups"] != 18
        or dedup["kept_groups"] != 15
        or dedup["conflict_groups"] != 3
    ):
        raise ValueError("ChEMBL dedup counts are not 37/18/15/3")
    if len(dedup_rows) != 18:
        raise ValueError(f"expected 18 dedup group rows, got {len(dedup_rows)}")
    kept = [r for r in dedup_rows if r["status"] == "kept"]
    conflicts = [r for r in dedup_rows if r["status"] == "conflict_dropped"]
    if len(kept) != 15 or len(conflicts) != 3:
        raise ValueError("ChEMBL dedup CSV status counts are not 15/3")
    leakage = chembl_json["leakage_audit_for_chembl_groups"]
    if leakage["clean_group_count"] != 0:
        raise ValueError("ChEMBL leakage clean_group_count is not 0")
    downstream = [
        {
            "stage": "accepted_strict_filter_input",
            "disposition": "accepted_strict_numeric_Kd_rows",
            "unit": "records",
            "count": 406,
            "share_of_accepted_406_pct": "100.0000",
            "reason_occurrences_json": "",
            "reason_affected_records_json": "",
            "notes": "Exclusive input partition from screening 406; strict numeric Kd rows.",
        },
        {
            "stage": "strict_3d_audit",
            "disposition": "strict_3d_valid_records",
            "unit": "records",
            "count": 37,
            "share_of_accepted_406_pct": f"{100.0 * 37 / 406:.4f}",
            "reason_occurrences_json": "",
            "reason_affected_records_json": "",
            "notes": "Valid 3D ligand-target records: 18 PDBs / 18 ligand InChIKeys.",
        },
        {
            "stage": "strict_3d_audit",
            "disposition": "strict_3d_invalid_records",
            "unit": "records",
            "count": 369,
            "share_of_accepted_406_pct": f"{100.0 * 369 / 406:.4f}",
            "reason_occurrences_json": json.dumps(
                dict(sorted(reason_occurrences.items())), ensure_ascii=False, sort_keys=True
            ),
            "reason_affected_records_json": json.dumps(
                dict(sorted(reason_affected.items())), ensure_ascii=False, sort_keys=True
            ),
            "notes": (
                "Exclusive invalid partition; reason occurrences are multi-count comparisons and "
                "must not be added to 369 without deduplicating affected records."
            ),
        },
        {
            "stage": "dedup_and_conflicts",
            "disposition": "valid_dedup_groups",
            "unit": "groups",
            "count": 18,
            "share_of_accepted_406_pct": "",
            "reason_occurrences_json": "",
            "reason_affected_records_json": "",
            "notes": "18 raw groups from 37 records; 3 conflict_dropped groups excluded.",
        },
        {
            "stage": "dedup_and_conflicts",
            "disposition": "kept_groups",
            "unit": "groups",
            "count": 15,
            "share_of_accepted_406_pct": "",
            "reason_occurrences_json": "",
            "reason_affected_records_json": "",
            "notes": "15 kept groups, but all flagged leakage and license rejected -> 0 clean.",
        },
        {
            "stage": "dedup_and_conflicts",
            "disposition": "conflict_groups_dropped",
            "unit": "groups",
            "count": 3,
            "share_of_accepted_406_pct": "",
            "reason_occurrences_json": "",
            "reason_affected_records_json": "",
            "notes": "3 Kd conflict groups (std(log10 nM) > 0.5); excluded from clean count.",
        },
        {
            "stage": "leakage_license",
            "disposition": "leakage_clean_groups",
            "unit": "groups",
            "count": 0,
            "share_of_accepted_406_pct": "",
            "reason_occurrences_json": "",
            "reason_affected_records_json": "",
            "notes": (
                "All 15 kept groups flagged binding-site identity >=0.40; 1 also exact ligand overlap; "
                "license CC BY-SA rejected."
            ),
        },
        {
            "stage": "g4_eligibility",
            "disposition": "contract_eligible_new_groups",
            "unit": "groups",
            "count": 0,
            "share_of_accepted_406_pct": "",
            "reason_occurrences_json": "",
            "reason_affected_records_json": "",
            "notes": "0 official new groups; official G4 gate unchanged.",
        },
    ]
    summary = {
        "accepted_rows": 406,
        "valid_records": 37,
        "invalid_records": 369,
        "valid_pdbs": 18,
        "valid_ligand_inchikeys": len({r["ligand_inchikey"] for r in valid}),
        "reason_occurrences": dict(sorted(reason_occurrences.items())),
        "reason_affected_records": dict(sorted(reason_affected.items())),
        "reason_combinations": {
            "|".join(k): v for k, v in sorted(reason_combinations.items())
        },
        "raw_groups": 18,
        "kept_groups": 15,
        "conflict_groups": 3,
        "clean_groups": 0,
        "license_eligible_groups": 0,
        "new_contract_eligible_groups": 0,
    }
    return downstream, summary


def status_indicates_failure(status: str) -> bool:
    """Classify a prior access status as failed/blocked without matching byte sizes."""
    failure_re = re.compile(
        r"(?i)(\b(?:http(?:\s+status)?\s*)?(?:401|403|404|429|500|502|503|504)\b|"
        r"http error|fail\w*|timeout|timed out|captcha|recaptcha|challenge|cloudflare|"
        r"bot check|blocked|forbidden|not[_ ]found|unexpected_content|unavailable|"
        r"too many requests|removed)"
    )
    return bool(failure_re.search(status))


def collect_prior_urls(
    json_paths: list[Path], extra_csv_rows: list[dict[str, str]]
) -> dict[str, Any]:
    """Collect URL -> statuses from prior evidence and flag failed prior URLs."""
    url_statuses: dict[str, list[str]] = {}

    def add(url: str, status: str) -> None:
        if not url:
            return
        url_statuses.setdefault(url, [])
        if status not in url_statuses[url]:
            url_statuses[url].append(status)

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            if isinstance(obj.get("url"), str):
                status_parts = []
                for key in (
                    "url_access_status",
                    "http_status",
                    "status",
                    "fetch_status",
                    "result",
                    "access_result",
                    "observed_content",
                ):
                    if obj.get(key) is not None:
                        status_parts.append(str(obj.get(key)))
                add(obj["url"], " | ".join(status_parts))
            for value in obj.values():
                walk(value)
        elif isinstance(obj, list):
            for value in obj:
                walk(value)

    for path in json_paths:
        if path.is_file():
            walk(_load_json(path))
    for row in extra_csv_rows:
        status = (
            f"http_status={row.get('http_status','')} "
            f"repeated_previous_failed_url={row.get('repeated_previous_failed_url','')}"
        )
        add(row.get("url", ""), status)

    failed: dict[str, list[str]] = {}
    for url, statuses in url_statuses.items():
        if any(status_indicates_failure(status) for status in statuses):
            failed[url] = statuses
    return {
        "url_statuses": url_statuses,
        "failed_urls": failed,
        "prior_url_count": len(url_statuses),
        "prior_failed_url_count": len(failed),
    }


def validate_new_urls_against_prior_failed(
    new_urls: list[str], prior_failed_urls: set[str] | list[str]
) -> None:
    overlap = sorted(set(new_urls) & set(prior_failed_urls))
    if overlap:
        raise RuntimeError(f"new access repeats prior failed URL(s): {overlap}")


def build_access_log_rows(prior_urls: dict[str, Any]) -> list[dict[str, Any]]:
    by_url: dict[str, dict[str, str]] = {probe["url"]: probe for probe in HEAD_PROBES}
    rows: list[dict[str, Any]] = []
    for artifact in GET_ARTIFACTS:
        url = artifact["url"]
        head = by_url.get(url, {})
        cache_path = SOURCES_DIR / artifact["filename"]
        cache_exists = cache_path.is_file()
        rows.append(
            {
                "source_id": artifact["source_id"],
                "artifact_id": artifact["artifact_id"],
                "url": url,
                "head_probe_status": head.get("head_status", ""),
                "get_http_status": artifact["http_status"],
                "content_type": artifact["content_type"],
                "get_bytes": artifact["bytes"],
                "get_sha256": artifact["sha256"],
                "get_fetched_at_utc": artifact["fetched_at_utc"],
                "local_cache_filename": artifact["filename"],
                "local_cache_path": str(cache_path),
                "local_cache_exists_at_generation": cache_exists,
                "prior_url_seen_in_evidence": url in prior_urls["url_statuses"],
                "prior_url_statuses": " || ".join(prior_urls["url_statuses"].get(url, [])),
                "prior_failed_url_match": url in prior_urls["failed_urls"],
                "repeated_previous_failed_url": url in prior_urls["failed_urls"],
                "body_saved": cache_exists,
                "observed_content": artifact["observed_content"],
                "license_or_terms": artifact["license_or_terms"],
                "decision_note": "GET response archived; no login/bypass; no data bulk download.",
            }
        )
    for extra in EXTRA_ACCESS_ENTRIES:
        url = extra["url"]
        rows.append(
            {
                **extra,
                "local_cache_path": "",
                "local_cache_exists_at_generation": False,
                "prior_url_seen_in_evidence": url in prior_urls["url_statuses"],
                "prior_url_statuses": " || ".join(prior_urls["url_statuses"].get(url, [])),
                "prior_failed_url_match": url in prior_urls["failed_urls"],
                "repeated_previous_failed_url": url in prior_urls["failed_urls"],
            }
        )
    validate_new_urls_against_prior_failed(
        [row["url"] for row in rows], set(prior_urls["failed_urls"])
    )
    return rows


def normalize_source_text(path: Path) -> str:
    raw = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix.lower() in {".html", ".htm", ".json"}:
        raw = re.sub(r"<script.*?</script>|<style.*?</style>", " ", raw, flags=re.I | re.S)
        raw = re.sub(r"<[^>]+>", " ", raw)
        raw = (
            raw.replace("&nbsp;", " ")
            .replace("&amp;", "&")
            .replace("&lt;", "<")
            .replace("&gt;", ">")
            .replace("&#39;", "'")
            .replace("&quot;", '"')
        )
    return re.sub(r"\s+", " ", raw).strip()


def run_text_checks() -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for filename, spec in TEXT_CHECKS.items():
        path = SOURCES_DIR / filename
        if not path.is_file():
            raise FileNotFoundError(f"missing archived source body {filename}")
        normalized = normalize_source_text(path).lower()
        for expected_present, phrases in ((True, spec["present"]), (False, spec["absent"])):
            for phrase in phrases:
                found = phrase.lower() in normalized
                matched = found if expected_present else not found
                results.append(
                    {
                        "artifact_filename": filename,
                        "expected_present": expected_present,
                        "phrase": phrase,
                        "matched": matched,
                    }
                )
    if not all(item["matched"] for item in results):
        failed = [item for item in results if not item["matched"]]
        raise RuntimeError(f"source text checks failed: {failed}")
    return results


def verify_cache_and_prior_caches() -> dict[str, Any]:
    for artifact in GET_ARTIFACTS:
        path = SOURCES_DIR / artifact["filename"]
        if not path.is_file():
            raise FileNotFoundError(f"missing cached artifact {path}")
        actual_sha = sha256_path(path)
        actual_bytes = path.stat().st_size
        if actual_sha != artifact["sha256"] or actual_bytes != artifact["bytes"]:
            raise RuntimeError(
                f"cache hash/size mismatch {artifact['filename']}: "
                f"{actual_sha}/{actual_bytes} != {artifact['sha256']}/{artifact['bytes']}"
            )
    prior_checks: dict[str, Any] = {}
    for key, item in PRIOR_CACHED_FILES.items():
        path = Path(item["path"])
        if path.is_file():
            actual_sha = sha256_path(path)
            actual_bytes = path.stat().st_size
            if actual_sha != item["expected_sha256"] or actual_bytes != item["bytes"]:
                raise RuntimeError(f"prior cache mismatch {key}")
            prior_checks[key] = {
                "path": item["path"],
                "sha256": actual_sha,
                "bytes": actual_bytes,
                "verified": True,
            }
        else:
            prior_checks[key] = {
                "path": item["path"],
                "sha256": None,
                "bytes": None,
                "verified": False,
                "note": "external cache absent; tar archive historical presence not re-verified",
            }
    return prior_checks


def build_candidate_ledger_rows(
    baseline_json: dict[str, Any],
    recovery_json: dict[str, Any],
    chembl_json: dict[str, Any],
    stage255_json: dict[str, Any],
) -> list[dict[str, Any]]:
    baseline_dedup = baseline_json["independent_verification"]["dedup"]
    if (
        baseline_dedup["baseline_group_count"] != 328
        or baseline_dedup["baseline_conflict_count"] != 16
        or len(baseline_json["clean_groups"]) != 18
        or len(baseline_json["tier_a_evidence"]) != 3
        or baseline_json["g4_gate_result"]["official_stage1_4_baseline_tier_a_eval_counts"]
        != {"Kd": 0, "Ki": 2}
    ):
        raise ValueError("baseline candidate ledger invariants changed")
    recovery = recovery_json["bindingdb_recovered_audit"]
    if (
        recovery["dedup_kept_groups"] != 381
        or recovery["dedup_conflict_groups"] != 14
        or recovery["clean_group_count"] != 6
        or len(recovery_json["new2_clean_pdbs"]) != 2
        or recovery_json["clean6_pdbs"] == []
    ):
        raise ValueError("recovery candidate ledger invariants changed")
    chembl_funnel = recovery_json["chembl_funnel"]
    if (
        chembl_funnel["raw_activities"] != 2064
        or chembl_funnel["accepted_strict_kd_nm_equality"] != 406
        or chembl_funnel["strict_3d_valid_records"] != 37
        or chembl_funnel["dedup_kept_groups"]
        != 15
        or chembl_funnel["dedup_conflict_groups"] != 3
        or chembl_funnel["leakage_clean_group_count"] != 0
    ):
        raise ValueError("ChEMBL candidate funnel invariants changed")
    gate = baseline_json["g4_gate_result"]
    official_counts = gate["official_stage1_4_baseline_tier_a_eval_counts"]
    if official_counts != {"Kd": 0, "Ki": 2}:
        raise ValueError(f"official baseline counts changed: {official_counts}")
    stage255_exec = stage255_json.get("executive_summary", {})
    if stage255_exec.get("new_formal_eligible_samples_total", 0) != 0:
        raise ValueError("Stage 2.5.5 reported nonzero new eligible sample count")
    rows = [
        {
            "layer_id": "L1_stage25_baseline",
            "source_evidence": "step11_stage2_5_w1_g4_affinity_audit.json",
            "input_denominator": "raw BindingDB archive 3,247,008 rows; 93,088 direct CC BY rows",
            "strict_numeric_or_valid_rows": "9,999 numeric -> 9,967 RDKit-valid -> strict 3D audited",
            "dedup_and_conflicts": "328 baseline groups + 16 conflicts; independent rescan 329 kept (extra 2v6n/XP1 rejected strict 3D)",
            "clean_groups": "18 (3 Tier-A + 15 Tier-B)",
            "tier_a_eval_counts": "Ki=2, Kd=0",
            "new_formal_increment": "0 (baseline)",
            "reacquisition_status": "frozen whitelist allowed source; no new release in this task",
            "decision": "KEEP_FROZEN_BASELINE; 198 Ki and 200 Kd short of 200-floor",
            "stop_criterion": "Do not promote Tier-B/dev rows or infer a count above 2/200.",
            "notes": "Official gate G4_STATUS=BLOCKED; baseline recorded 328 groups (rescan 329 kept, sole extra unconfirmed 2v6n/XP1 fails strict 3D).",
        },
        {
            "layer_id": "L2_stage25_2_recovery",
            "source_evidence": "step11_stage2_5_2_w1_g4_recovery_audit.json",
            "input_denominator": "9,999 Tier-A numeric no-PDB+PDB rows; 9,967 RDKit valid; 568 strict rows",
            "strict_numeric_or_valid_rows": "581 synth/553 valid/28 invalid -> 548 valid rows; 540 PDBs; 329 ligand IKs",
            "dedup_and_conflicts": "381 kept groups + 14 conflicts from 395 unique groups",
            "clean_groups": "6 (4 baseline overlaps + 2 new dev-only: 410527/410529; 3I4A/2JAJ)",
            "tier_a_eval_counts": "Ki=2, Kd=0 official; best case if 2 dev rows counted = 4 Ki/0 Kd",
            "new_formal_increment": "0; new2 remain DEV_ONLY (stereo/label conflict)",
            "reacquisition_status": "frozen BindingDB direct snapshot; no new acquisition",
            "decision": "KEEP_6_CLEAN_OF_WHICH_2_DEV_ONLY; no promotion",
            "stop_criterion": "Stop claiming recovery added formal eval rows; 0 formal increment.",
            "notes": "new2 dev rows map to 3I4A LN5 and 2JAJ D20 3D structures; provided InChIKey stereo-unspecified; 0 formal eval increment.",
        },
        {
            "layer_id": "L3_chembl_37_2064",
            "source_evidence": "step11_stage2_5_1_w1_chembl_g4_audit.json + stage 2.5.2 chembl_funnel",
            "input_denominator": "2,064 ChEMBL activities -> 406 accepted strict Kd -> 37 strict-3D valid records",
            "strict_numeric_or_valid_rows": "37 valid records / 18 PDBs / 18 ligand IKs; 369 strict-invalid (907/246/10/4 reason occurrences)",
            "dedup_and_conflicts": "18 groups -> 15 kept + 3 conflicts",
            "clean_groups": "0 (15 flagged leakage; CC BY-SA license rejected)",
            "tier_a_eval_counts": "Ki=2, Kd=0 (no ChEMBL change)",
            "new_formal_increment": "0",
            "reacquisition_status": "rejected: CC BY-SA 3.0 not whitelisted; 0 clean groups even if license ignored",
            "decision": "REJECT_UNDER_FROZEN_CONTRACT",
            "stop_criterion": "Stop counting ChEMBL Kd/IC50 or discarded rows; table accounts all 2,064.",
            "notes": "46 distinct assay IDs in screening rows vs 48 raw assays in frozen summary; use 2,064 rows as frozen denominator and note distinction.",
        },
        {
            "layer_id": "L4_official_g4_gate",
            "source_evidence": "stage25 baseline g4_gate_result + stage25.5 invariants",
            "input_denominator": "official G4 independent eval floor = 200, max valid Tier-A Ki=2/Kd=0",
            "strict_numeric_or_valid_rows": "2 Ki/200 and 0 Kd/200 valid official rows",
            "dedup_and_conflicts": "official gate uses frozen baseline split; no new eligible groups",
            "clean_groups": "3 Tier-A (2 Ki, 0 Kd) + 15 Tier-B",
            "tier_a_eval_counts": "Ki=2/200, Kd=0/200",
            "new_formal_increment": "0 (S0 measured actual)",
            "reacquisition_status": "G4_STATUS=BLOCKED; deficits Ki 198/200, Kd 200/200; claim flags false",
            "decision": "KEEP_BLOCKED; no sealing/training/promotion",
            "stop_criterion": "Do not acknowledge G4 complete until >=200 valid Tier-A independent eval rows per assay under owner-approved protocol.",
            "notes": "Official max valid Tier-A eval count=2; deficit_to_min_eval_n_for_max_assay=198; per_assay_deficit={Kd:200, Ki:198}.",
        },
    ]
    return rows


def build_scenario_rows(baseline_json: dict[str, Any], recovery_json: dict[str, Any]) -> list[dict[str, Any]]:
    baseline_conflicts = baseline_json["conflict_groups"]
    recovery_conflicts = recovery_json["recovered_conflicts"]

    def key(item: dict[str, Any]) -> tuple[str, str]:
        return (
            str(item.get("target_sequence_sha256") or item.get("target_seq_sha256") or ""),
            str(item.get("ligand_inchikey") or ""),
        )

    base_by_assay: Counter[str] = Counter(x["assay_type"] for x in baseline_conflicts)
    base_keys = {key(x) for x in baseline_conflicts}
    rec_only: Counter[str] = Counter()
    for item in recovery_conflicts:
        if key(item) not in base_keys:
            rec_only[item["assay_type"]] += 1
    union_by_assay = Counter(base_by_assay)
    union_by_assay.update(rec_only)
    # ChEMBL conflict rows in dedup CSV have no assay_type column; they are all Kd
    # because only strict numeric Kd activities entered the accepted strict set.
    chembl_conflict_kd = 3
    hypothetical_added_kd = union_by_assay["Kd"] + chembl_conflict_kd
    hypothetical_added_ki = union_by_assay["Ki"] + 2  # two dev-only rows
    if (
        len(baseline_conflicts) != 16
        or len(recovery_conflicts) != 14
        or sum(union_by_assay.values()) != 19
        or union_by_assay["Ki"] != 18
        or union_by_assay["Kd"] != 1
    ):
        raise ValueError(f"unexpected conflict union: {dict(union_by_assay)}")
    rows: list[dict[str, Any]] = []
    for definition in SCENARIO_DEFINITIONS:
        row = dict(definition)
        if row["scenario_id"] == "S2_hypothetical_resolve_all_known_conflicts_and_dev_rows":
            row["hypothetical_added_Ki"] = hypothetical_added_ki
            row["hypothetical_added_Kd"] = hypothetical_added_kd
            row["resulting_Ki_of_200"] = 2 + hypothetical_added_ki
            row["resulting_Kd_of_200"] = 0 + hypothetical_added_kd
            row["shortfall_Ki_to_200"] = 200 - (2 + hypothetical_added_ki)
            row["shortfall_Kd_to_200"] = 200 - (0 + hypothetical_added_kd)
        rows.append(row)
    return rows


def build_evidence() -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    frozen = verify_frozen_inputs()
    baseline_json = _load_json(REPO_ROOT / FROZEN_INPUTS["stage25_baseline_json"][0])
    chembl_json = _load_json(REPO_ROOT / FROZEN_INPUTS["stage25_1_chembl_json"][0])
    recovery_json = _load_json(REPO_ROOT / FROZEN_INPUTS["stage25_2_recovery_json"][0])
    stage255_json = _load_json(REPO_ROOT / FROZEN_INPUTS["stage25_5_audit_json"][0])
    with (REPO_ROOT / FROZEN_INPUTS["chembl_screening_2064_csv"][0]).open(
        encoding="utf-8", newline=""
    ) as handle:
        screening_rows = list(csv.DictReader(handle))
    with (REPO_ROOT / FROZEN_INPUTS["chembl_dedup_groups_18_csv"][0]).open(
        encoding="utf-8", newline=""
    ) as handle:
        dedup_rows = list(csv.DictReader(handle))
    with (REPO_ROOT / FROZEN_INPUTS["stage25_5_access_attempts_csv"][0]).open(
        encoding="utf-8", newline=""
    ) as handle:
        prior_access_rows = list(csv.DictReader(handle))

    exclusion_rows = build_screening_exclusion_rows(screening_rows)
    downstream_rows, downstream_summary = build_downstream_rows(
        screening_rows, chembl_json, dedup_rows
    )
    prior_paths = [
        REPO_ROOT / FROZEN_INPUTS[key][0]
        for key in ("stage25_3_audit_json", "stage25_4_audit_json", "stage25_5_audit_json")
    ]
    prior_urls = collect_prior_urls(prior_paths, prior_access_rows)
    access_rows = build_access_log_rows(prior_urls)
    text_check_results = run_text_checks()
    prior_cache_checks = verify_cache_and_prior_caches()
    candidate_rows = build_candidate_ledger_rows(
        baseline_json, recovery_json, chembl_json, stage255_json
    )
    scenario_rows = build_scenario_rows(baseline_json, recovery_json)

    # Prior URL repeated-failure audit summary.
    new_urls = [row["url"] for row in access_rows]
    prior_failed_set = set(prior_urls["failed_urls"])
    overlap_prior_any = sorted(set(new_urls) & set(prior_urls["url_statuses"]))
    overlap_prior_failed = sorted(set(new_urls) & prior_failed_set)
    if overlap_prior_failed:
        raise RuntimeError(f"new URLs repeat prior failed URLs: {overlap_prior_failed}")
    for row in access_rows:
        if row["repeated_previous_failed_url"]:
            raise RuntimeError(f"access log row flagged repeated failure: {row['url']}")

    # Source rows audit.
    if len(SOURCE_VERIFICATION_ROWS) != 13:
        raise ValueError("expected 13 verified source rows")
    if set(PRIOR_STRATEGY_SOURCE_MAP) != {row["source_id"] for row in SOURCE_VERIFICATION_ROWS}:
        raise ValueError("source id map does not cover the 13 verification rows")
    if set(PRIOR_STRATEGY_SOURCE_MAP.values()) != EXPECTED_PRIOR_STRATEGY_SOURCE_IDS:
        raise ValueError("prior 12 source strategy coverage mismatch")
    source_rows = [
        {**row, "prior_source_strategy_id": PRIOR_STRATEGY_SOURCE_MAP[row["source_id"]]}
        for row in SOURCE_VERIFICATION_ROWS
    ]
    for row in source_rows:
        if row["confirmed_new_formal_Ki"] != 0 or row["confirmed_new_formal_Kd"] != 0:
            raise ValueError("measured source row must have zero confirmed new Ki/Kd")
        if row["acquired_activity_rows_this_run"] != 0:
            raise ValueError("no source should have acquired activity rows")
    if sum(row["confirmed_new_eligible_samples_total"] for row in source_rows) != 0:
        raise ValueError("total confirmed new eligible samples must be zero")

    official_gate = {
        "G4_STATUS": "BLOCKED",
        "G6_STATUS": "BLOCKED",
        "R4_1_STATUS": "BLOCKED",
        "locked_v1_present": False,
        "sealing_authorized": False,
        "training_authorized": False,
        "promotion_authorized": False,
        "official_stage1_4_baseline_tier_a_eval_counts": {"Ki": 2, "Kd": 0},
        "min_eval_n_official_floor": 200,
        "official_max_tier_a_eval_count": 2,
        "per_assay_deficit_to_200": {"Ki": 198, "Kd": 200},
        "newly_eligible_tier_a_eval_groups": 0,
        "actual_verified_new_formal_Ki": 0,
        "actual_verified_new_formal_Kd": 0,
        "actual_verified_new_eligible_samples_total": 0,
    }

    non_sealing = {
        "script_uses_network": False,
        "script_imports_torch": False,
        "live_http_verification_performed_outside_script_on_2026_12_28": True,
        "live_verification_bodies_archived_in_external_cache": True,
        "accessed_only_public_unauthenticated_endpoints": True,
        "login_or_registration_performed": False,
        "payment_performed": False,
        "captcha_or_cloudflare_bypass_attempted": False,
        "docking_executed": False,
        "model_inference_executed": False,
        "training_executed": False,
        "gpu_used": False,
        "locked_v1_present": False,
        "sealed_r5_vault_locked_v1_path": "/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1",
        "sealed_r5_vault_locked_v1_observed_present_at_generation": Path(
            "/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1"
        ).exists(),
    }
    if non_sealing["sealed_r5_vault_locked_v1_observed_present_at_generation"]:
        raise RuntimeError("locked_v1 unexpectedly present; violating non-sealing guard")

    claim_flags = {
        "calibrated": False,
        "claim_safe": False,
        "product_qualified": False,
        "scientific_validity_green": False,
        "scientifically_validated": False,
    }
    denominators = {
        "chembl_screening_rows_total": 2064,
        "chembl_screening_accepted_406": 406,
        "chembl_screening_excluded_1658": 1658,
        "chembl_screening_excluded_partition": {
            k: v for k, v in EXPECTED_SCREENING_CATEGORY_COUNTS.items() if k != "accepted_strict_numeric_Kd"
        },
        "chembl_strict_3d_valid_records": 37,
        "chembl_strict_3d_invalid_records": 369,
        "chembl_dedup_groups_18": 18,
        "chembl_kept_groups_15": 15,
        "chembl_conflict_groups_3": 3,
        "chembl_clean_groups": 0,
        "official_g4_floor_per_assay": 200,
        "official_Ki_so_far": 2,
        "official_Kd_so_far": 0,
        "required_additional_Ki_for_200": 198,
        "required_additional_Kd_for_200": 200,
        "third_party_or_reanalysis_never_new_samples": True,
        "not_counted": [
            "hypothetical S1-S4 scenarios",
            "dev-only rows 410527/410529",
            "ChEMBL IC50/kinetics/thermodynamics",
            "unverified/paid/registration-gated sources",
            "re-analysis of existing rows",
        ],
    }
    limitations = [
        "Live HTTP verification was performed by the agent with curl and archived bodies under the external cache; "
        "this generation script itself performs zero network calls and verifies archived bytes/hashes only.",
        "No registration, login, API key request, payment, CAPTCHA/Cloudflare bypass, or bulk dataset download was attempted.",
        "GtoPdb, PDBbind+, DrugBank, and BioLiP are outside the frozen G4 contract whitelist; license conclusions are "
        "from public page/bundle text and prior cached pages, not legal advice or a new contract.",
        "Head-only probes for BioLiP2 and DrugBank /releases/latest have no archived body; their status is recorded as "
        "observed on 2026-12-28 and no retry was performed.",
        "Unverified/unnamed additional databases are not counted or assumed; any new source needs owner approval, "
        "direct Kd/Ki with full unit/conditions, 3D linkage, leakage audit, dedup, and independent split.",
        "Structure/aggregator sources cannot manufacture a Kd/Ki sample; no IC50-to-Ki conversion or thermodynamic "
        "conversion is allowed.",
        "All figures are a snapshot of frozen Stage 2.5.x evidence and 2026-12-28 pages; future source changes require "
        "new verification.",
    ]
    policy_decision_required = {
        "open_question": (
            "The official G4 shortfall (Ki 2/200, Kd 0/200) cannot be closed from the frozen whitelist snapshot; "
            "owner must choose whether to keep frozen contract (no additional eligible source identified) or authorize "
            "a protocol/license change and a bounded pilot with legal/primary-verification budget."
        ),
        "not_decided_here": True,
        "contract_whitelist_unchanged": True,
        "frozen_source_protocol_unchanged": True,
    }
    evidence: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "kind": "stage11_stage2_5_6_w1_g4_sample_acquisition_strategy",
        "stage": "2.5.6",
        "task": "W1 task 5: ChEMBL exclusion/re-acquisition table, public source verification, actual-vs-hypothetical increment",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "verification_date_utc": VERIFICATION_DATE_UTC,
        "branch": BRANCH,
        "base_commit_before_task5": BASE_COMMIT_BEFORE_TASK5,
        "script_path": str(SCRIPT_PATH.relative_to(REPO_ROOT)),
        "script_sha256": sha256_path(SCRIPT_PATH),
        "frozen_inputs_sha256": frozen,
        "scope_and_methodology": {
            "screening_universe": (
                "All 2,064 rows in frozen Stage 2.5.1 ChEMBL activity screening CSV, partitioned into "
                "six exclusive categories summing to 2,064; accepted 406 further partitioned into "
                "37 strict-3D valid and 369 invalid records, with multi-reason occurrences reported separately."
            ),
            "candidate_ledger": (
                "Frozen Stage 2.5/2.5.1/2.5.2/2.5.4/2.5.5 JSON and CSV evidence reread with SHA-256 "
                "verification; official gate counts preserved exactly."
            ),
            "live_public_source_verification": (
                "13 distinct public URLs checked live on 2026-12-28 with HEAD and/or GET using curl, no "
                "credentials; 11 GET bodies archived with SHA-256 and size under external cache; 2 URLs "
                "HEAD-only. All 13 are accounted in source_access_verification_log_20261228.csv."
            ),
            "increment_separation": (
                "S0 is the measured actual increment (0 new formal eligible); S1-S4 are explicitly "
                "labeled hypothetical assumptions, not counted in official G4 gate."
            ),
            "no_access_restriction_bypass": (
                "No login, registration, API key request, payment, or Cloudflare/CAPTCHA bypass; "
                "when blocked/401/403/404, recorded stop criterion and stopped."
            ),
            "prior_failed_url_check": (
                "New URLs checked against all prior Stage 2.5.3/2.5.4/2.5.5 URLs and failed statuses; "
                "zero overlap with prior failed URLs; all new URL accesses are new or prior successful URLs."
            ),
        },
        "frozen_inputs_verification": {
            "all_frozen_input_hashes_match": True,
            "input_count": len(frozen),
        },
        "claim_flags": claim_flags,
        "non_sealing_zero_torch_scope": non_sealing,
        "official_g4_gate_snapshot": official_gate,
        "denominator_ledger": denominators,
        "chembl_2064_exclusion_and_disposition": {
            "input_csv": FROZEN_INPUTS["chembl_screening_2064_csv"][0],
            "input_csv_sha256": FROZEN_INPUTS["chembl_screening_2064_csv"][1],
            "total_rows": 2064,
            "exclusive_category_sum": 2064,
            "accepted_rows": 406,
            "excluded_rows": 1658,
            "categories": exclusion_rows,
            "condition_distributions": {
                "ph_values_all_rows": _fmt_values(_sorted_unique(screening_rows, "ph", numeric=True)),
                "temperature_c_values_all_rows": _fmt_values(
                    _sorted_unique(screening_rows, "temperature_c", numeric=True)
                ),
                "accepted_ph_values": _fmt_values(
                    _sorted_unique([r for r in screening_rows if r["passes_strict_filter"] == "true"], "ph", numeric=True)
                ),
                "accepted_temperature_c_values": _fmt_values(
                    _sorted_unique(
                        [r for r in screening_rows if r["passes_strict_filter"] == "true"],
                        "temperature_c",
                        numeric=True,
                    )
                ),
                "note": "pH/temperature distributions are descriptive; missing/non-numeric metadata are never invented.",
            },
        },
        "accepted_406_downstream_audit": {
            "summary": downstream_summary,
            "reason_label_meanings": DOWNSTREAM_REASON_LABELS,
            "rows": downstream_rows,
            "denominator_note": (
                "Reason occurrences (907 no-target, 246 no-PDB, 10 composition, 4 contacting-chain) are "
                "comparison/hit counts, not mutually exclusive records; affected records are 119/246/5/4; "
                "the exclusive record partition is 37 valid + 369 invalid = 406."
            ),
        },
        "candidate_ledger_reacquisition_summary": candidate_rows,
        "public_source_verification": {
            "verification_date_utc": VERIFICATION_DATE_UTC,
            "source_count": len(source_rows),
            "prior_12_source_strategy_ids_input": sorted(EXPECTED_PRIOR_STRATEGY_SOURCE_IDS),
            "all_prior_12_source_ids_covered": True,
            "prior_source_id_to_verified_row_note": (
                "Prior PDBbind strategy row is split into PDBbind_plus (commercialized) and "
                "PDBbind_legacy (403) live verification rows; all other prior source IDs map 1:1."
            ),
            "prior_url_index_summary": {
                "prior_url_count": prior_urls["prior_url_count"],
                "prior_failed_url_count": prior_urls["prior_failed_url_count"],
                "new_distinct_url_count": len(new_urls),
                "new_urls_overlapping_prior_any": overlap_prior_any,
                "new_urls_overlapping_prior_failed": overlap_prior_failed,
                "repeated_previous_failed_url_count": 0,
                "decision": "PASS_NO_REPEAT_OF_PRIOR_FAILED_URL",
            },
            "sources": source_rows,
            "source_text_checks": text_check_results,
            "all_source_text_checks_matched": all(x["matched"] for x in text_check_results),
            "archived_get_artifacts": GET_ARTIFACTS,
            "head_probes": HEAD_PROBES,
            "prior_cached_page_checks": prior_cache_checks,
            "biolip_page_hash_changed_vs_stage253": (
                prior_cache_checks.get("biolip_prior_cached_stage253", {}).get("sha256")
                != "569ae4362878781cec4b84684e20e9b3e5b4eb7352a60b85916ab303ca13a1f2"
            ),
            "drugbank_cached_policy_excerpt": (
                "Cached drugbank_license.html (release 5.1.22, 2026-06-27): Open Data CC0; other datasets "
                "Attribution-NonCommercial 4.0; 'All Academic downloads are temporarily paused'; download "
                "commands require -u EMAIL:PASSWORD login."
            ),
            "observed_restrictions_summary": {
                "gtopdb": "HTTP 401 API key missing; registration/API key + possible commercial annual fee",
                "pdbbind_plus": "SPA only; commercialized since version 2021 with subscription fee; no public data download",
                "pdbbind_legacy": "HTTP 403 Forbidden; no data",
                "drugbank": "HTTP 403 Cloudflare challenge on /releases; academic downloads paused; login required; noncommercial terms",
                "biolip": "Public pages, non-commercial research use, secondary aggregation of PDB/affinity/LLM mining; no bulk download",
                "hiqbind": "HTTP 404 on official path; no current Zhang lab link",
                "pdb2_biolip2": "HTTP 404 head probe",
            },
            "no_bypass_attestation": (
                "No credentials, cookies, login, registration, API key request, payment, proxy, CAPTCHA/Cloudflare "
                "solver, or repository mirror was used to access restricted data."
            ),
            "remaining_public_databases_scope_limit": (
                "No additional unverified database names were inferred or guessed; any further source requires "
                "traceable official URL and owner-approved access/license change."
            ),
        },
        "access_log": access_rows,
        "increment_scenarios_and_stop_criteria": scenario_rows,
        "policy_decision_required": policy_decision_required,
        "limitations": limitations,
        "assertion_flags": {
            "no_new_formal_eligible_samples": True,
            "no_ic50_substitution": True,
            "no_thermodynamic_conversion": True,
            "no_dev_row_promotion": True,
            "no_contract_change_applied": True,
            "no_source_access_bypass": True,
            "no_repeat_of_prior_failed_urls": True,
            "no_network_calls_in_generation_script": True,
            "zero_torch_import_in_generation_script": True,
        },
    }
    csv_sets = {
        "exclusion": exclusion_rows,
        "downstream": downstream_rows,
        "candidate_ledger": candidate_rows,
        "public_sources": source_rows,
        "access_log": access_rows,
        "scenarios": scenario_rows,
    }
    return evidence, csv_sets, text_check_results


def render_markdown(evidence: dict[str, Any]) -> str:
    gate = evidence["official_g4_gate_snapshot"]
    denom = evidence["denominator_ledger"]
    src = evidence["public_source_verification"]
    lines = [
        "# Stage 2.5.6 W1 task 5: G4 sample-acquisition strategy and public-source verification",
        "",
        f"- Verification date: {evidence['verification_date_utc']}",
        f"- Branch: `{evidence['branch']}`; base commit before task 5: `{evidence['base_commit_before_task5']}`",
        f"- Snapshot gate: `{gate['G4_STATUS']}`; official Tier-A eval counts: **Ki {denom['official_Ki_so_far']}/200**, "
        f"**Kd {denom['official_Kd_so_far']}/200**; shortfalls **Ki {denom['required_additional_Ki_for_200']}**, "
        f"**Kd {denom['required_additional_Kd_for_200']}**",
        f"- Measured actual new formal eligible increment from this task: **Ki {gate['actual_verified_new_formal_Ki']}**, "
        f"**Kd {gate['actual_verified_new_formal_Kd']}** (total {gate['actual_verified_new_eligible_samples_total']})",
        "- All claim flags remain false; `locked_v1` absent; sealing/training/docking/model-inference remain unauthorized.",
        "",
        "## ChEMBL 2,064 screening-row accounting",
        "",
        "All 2,064 rows are partitioned into six exclusive buckets (sum = 2,064). The 406 accepted rows are then "
        "partitioned into 37 strict-3D-valid and 369 strict-3D-invalid records; multi-reason occurrences are kept "
        "separate from record counts.",
        "",
        "| Disposition | Rows | Share of 2064 | Re-acquisition verdict |",
        "|---|---:|---:|---|",
    ]
    for row in evidence["chembl_2064_exclusion_and_disposition"]["categories"]:
        lines.append(
            f"| `{row['disposition_id']}` | {row['row_count']} | {row['share_of_2064_pct']}% | "
            f"{row['reacquisition_possible_under_frozen_contract']} |"
        )
    lines += [
        "",
        "Accepted-406 downstream: 37 strict-3D valid records / 18 PDBs / 18 IKs -> 18 dedup groups -> "
        "15 kept + 3 conflicts -> **0 clean** (license CC BY-SA rejected; all 15 kept groups flagged leakage).",
        "",
        "Strict-3D invalid reason occurrences: no_ligand_pdb_mapping=246, no_target_sequence_match_in_cif=907, "
        "ligand_element_composition_mismatch=10, no_ligand_contacting_chain_sequence_match=4. "
        "Affected records (not additive): 246/119/5/4. Exclusive partition remains 37+369=406.",
        "",
        "## Candidate-ledger and shortfall snapshot",
        "",
        "| Layer | Clean / eligible | Dedup & conflicts | Official increment | Decision |",
        "|---|---|---|---:|---|",
    ]
    for row in evidence["candidate_ledger_reacquisition_summary"]:
        lines.append(
            f"| `{row['layer_id']}` | {row['clean_groups']} | {row['dedup_and_conflicts']} | "
            f"{row['new_formal_increment']} | {row['decision']} |"
        )
    lines += [
        "",
        "## Live public-source verification (2026-12-28)",
        "",
        f"Checked {src['source_count']} named routes / {src['prior_url_index_summary']['new_distinct_url_count']} "
        "distinct URLs. Prior failed URLs were indexed; **0** new URLs overlap prior failed URLs. "
        "No login, registration, API key, payment, or Cloudflare/CAPTCHA bypass was used.",
        "",
        "| # | Source | Status summary | Contract license | Acquired rows | New formal Ki/Kd | Stop criterion |",
        "|---:|---|---|---|---:|---:|---|",
    ]
    for row in src["sources"]:
        status_short = str(row["methods_http_statuses"]).replace("|", "/")
        lines.append(
            f"| {row['priority_rank']} | {row['source_id']} | {status_short} | "
            f"{row['contract_whitelist_status']} | {row['acquired_activity_rows_this_run']} | "
            f"{row['confirmed_new_formal_Ki']}/{row['confirmed_new_formal_Kd']} | "
            f"{row['stop_criterion']} |"
        )
    lines += [
        "",
        "Key verified facts:",
        "- GtoPdb docs/policy reachable; unauthenticated API target request returned **HTTP 401 API key missing**; "
        "registration/API key required and commercial entities pay an annual fee; ODbL 1.0 + CC BY-SA 4.0.",
        "- PDBbind+ serves only an SPA shell at public GET; bundled JS states PDBbind was free through version 2020 "
        "and **commercialized since version 2021** with subscription fee and register/payment APIs; no data downloaded.",
        "- PDBbind legacy `http://www.pdbbind.org.cn/` returned **HTTP 403**; HiQBind `/HiQBind/` and BioLiP2 returned "
        "**HTTP 404**; no URLs guessed beyond official entry points.",
        "- DrugBank `/releases` returned **HTTP 403 Cloudflare challenge**; cached license page (v5.1.22) states "
        "Open Data CC0, other datasets Attribution-NonCommercial 4.0, academic downloads temporarily paused, "
        "login/password required. No login attempted.",
        "- BioLiP current page serves publicly (non-commercial research use; BioLiP3 aggregates PDB + curated/LLM "
        "literature affinity); download page notes binding affinity data available but also PDBbind-CN affinity "
        "removal due to licensing. No bulk download performed.",
        "",
        "## Measured actual vs hypothetical scenarios",
        "",
        "| Scenario | Type | Counted in official gate? | Ki/200 | Kd/200 | Added Ki/Kd (hypo) | Stop criterion |",
        "|---|---|---|---:|---:|---|---|",
    ]
    for row in evidence["increment_scenarios_and_stop_criteria"]:
        lines.append(
            f"| `{row['scenario_id']}` | {row['scenario_type']} | {row['is_counted_in_official_gate']} | "
            f"{row['resulting_Ki_of_200']} | {row['resulting_Kd_of_200']} | "
            f"{row['hypothetical_added_Ki']}/{row['hypothetical_added_Kd']} | {row['stop_criterion']} |"
        )
    lines += [
        "",
        "## Decision and non-sealing declarations",
        "",
        "- Official G4 gate remains **BLOCKED**; actual verified increment is **0**. Hypothetical scenarios S1-S4 "
        "are explicitly not counted and do not alter any official number.",
        "- Frozen contract, whitelist, baseline split, and frozen evidence are unchanged. 410527/410529 remain "
        "DEV_ONLY with experimental stereochemistry UNCONFIRMED; no IC50/kinetics/thermodynamics substitution.",
        "- Owner decision is required on whether to keep the frozen whitelist (no additional eligible source found) "
        "or authorize a license/protocol change plus bounded pilot with legal/verification budget.",
        "- Zero torch import and zero network calls in the generation script; live verification used direct public "
        "curl requests with archived response bodies/hashes; no access restriction bypass.",
        "",
        f"JSON evidence: `benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/{OUTPUT_JSON}`",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    # Zero-torch guard: this script must not import torch or any network client.
    if "torch" in sys.modules:
        raise RuntimeError("script must not import torch")
    tree = ast.parse(SCRIPT_PATH.read_text(encoding="utf-8"))
    forbidden_imports = {"torch", "requests", "urllib", "http", "socket", "httpx"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in forbidden_imports:
                    raise RuntimeError(f"forbidden import: {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".")[0] in forbidden_imports:
                raise RuntimeError(f"forbidden import: {node.module}")

    evidence, csv_sets, _ = build_evidence()
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)

    csv_specs: list[tuple[Path, list[dict[str, Any]], list[str]]] = [
        (
            EVIDENCE_DIR / OUTPUT_EXCLUSION_CSV,
            csv_sets["exclusion"],
            [
                "disposition_id",
                "disposition_bucket",
                "strict_filter_pass",
                "row_count",
                "share_of_2064_pct",
                "distinct_assays",
                "distinct_molecules",
                "distinct_ligand_inchikeys",
                "distinct_targets",
                "standard_type_values",
                "relation_values",
                "standard_units_values",
                "standard_flag_values",
                "ph_values",
                "temperature_c_values",
                "strict_filter_rule",
                "reacquisition_possible_under_frozen_contract",
                "reacquisition_route",
                "blocking_rule",
                "estimated_cost_effort",
                "stop_criterion",
                "expected_row_count",
            ],
        ),
        (
            EVIDENCE_DIR / OUTPUT_DOWNSTREAM_CSV,
            csv_sets["downstream"],
            [
                "stage",
                "disposition",
                "unit",
                "count",
                "share_of_accepted_406_pct",
                "reason_occurrences_json",
                "reason_affected_records_json",
                "notes",
            ],
        ),
        (
            EVIDENCE_DIR / OUTPUT_LEDGER_CSV,
            csv_sets["candidate_ledger"],
            [
                "layer_id",
                "source_evidence",
                "input_denominator",
                "strict_numeric_or_valid_rows",
                "dedup_and_conflicts",
                "clean_groups",
                "tier_a_eval_counts",
                "new_formal_increment",
                "reacquisition_status",
                "decision",
                "stop_criterion",
                "notes",
            ],
        ),
        (
            EVIDENCE_DIR / OUTPUT_SOURCE_CSV,
            csv_sets["public_sources"],
            [
                "priority_rank",
                "prior_source_strategy_id",
                "source_id",
                "route_class",
                "official_entry_urls",
                "methods_http_statuses",
                "archived_evidence_files_and_sha256",
                "observed_access_result",
                "license_or_terms",
                "contract_whitelist_status",
                "original_source_identifiers",
                "affinity_types_and_units",
                "measurement_conditions_if_verified",
                "original_to_3d_correspondence",
                "dedup_exposure_independent_split_requirements",
                "leakage_audit_requirement",
                "archived_verification_status",
                "acquired_activity_rows_this_run",
                "confirmed_new_formal_Ki",
                "confirmed_new_formal_Kd",
                "confirmed_new_eligible_samples_total",
                "assumption_not_counted_note",
                "estimated_cost_effort",
                "acquisition_decision",
                "stop_criterion",
            ],
        ),
        (
            EVIDENCE_DIR / OUTPUT_ACCESS_CSV,
            csv_sets["access_log"],
            [
                "source_id",
                "artifact_id",
                "url",
                "head_probe_status",
                "get_http_status",
                "content_type",
                "get_bytes",
                "get_sha256",
                "get_fetched_at_utc",
                "local_cache_filename",
                "local_cache_path",
                "local_cache_exists_at_generation",
                "prior_url_seen_in_evidence",
                "prior_url_statuses",
                "prior_failed_url_match",
                "repeated_previous_failed_url",
                "body_saved",
                "observed_content",
                "license_or_terms",
                "decision_note",
            ],
        ),
        (
            EVIDENCE_DIR / OUTPUT_SCENARIO_CSV,
            csv_sets["scenarios"],
            [
                "scenario_id",
                "scenario_type",
                "assumption",
                "is_counted_in_official_gate",
                "confirmed_new_formal_Ki",
                "confirmed_new_formal_Kd",
                "official_Ki_before",
                "official_Kd_before",
                "hypothetical_added_Ki",
                "hypothetical_added_Kd",
                "resulting_Ki_of_200",
                "resulting_Kd_of_200",
                "shortfall_Ki_to_200",
                "shortfall_Kd_to_200",
                "basis",
                "required_conditions",
                "estimated_cost_effort",
                "stop_criterion",
            ],
        ),
    ]
    file_hashes: dict[str, dict[str, Any]] = {}
    for path, rows, fieldnames in csv_specs:
        _write_csv(path, rows, fieldnames)
        data = path.read_bytes()
        file_hashes[path.name] = {"bytes": len(data), "sha256": sha256_bytes(data)}
    md_text = render_markdown(evidence)
    md_path = EVIDENCE_DIR / OUTPUT_MD
    md_path.write_text(md_text, encoding="utf-8")
    md_data = md_path.read_bytes()
    file_hashes[md_path.name] = {"bytes": len(md_data), "sha256": sha256_bytes(md_data)}
    evidence["output_files_sha256"] = {"evidence_dir": str(EVIDENCE_DIR.relative_to(REPO_ROOT)), "files": file_hashes}
    json_path = EVIDENCE_DIR / OUTPUT_JSON
    json_text = json.dumps(evidence, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if len(json_text.encode("utf-8")) >= 2 * 1024 * 1024:
        raise RuntimeError("JSON evidence must stay under 2 MiB")
    json_path.write_text(json_text, encoding="utf-8")
    print(f"wrote {json_path.relative_to(REPO_ROOT)} ({json_path.stat().st_size} bytes)")
    print(f"wrote {md_path.relative_to(REPO_ROOT)} ({md_path.stat().st_size} bytes)")
    print("official G4: Ki 2/200, Kd 0/200; measured new eligible increment 0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
