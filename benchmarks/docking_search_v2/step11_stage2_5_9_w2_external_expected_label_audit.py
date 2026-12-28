#!/usr/bin/env python3
"""Stage 2.5.9 W2: independent external-evidence audit for frozen M56_A02/M56_N01 labels.

This module is an offline, standard-library-only audit of the frozen Stage 2.5.6
expected labels M56_A02 and M56_N01.  It records public-source evidence,
distinguishes direct / inferred / abstract-only / inaccessible evidence, and
never recomputes geometry or changes frozen labels.  No network calls, model
inference, torch imports, or training are performed.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import sys
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

SCHEMA_ID = "step11_stage2_5_9_w2_external_evidence_audit_v1"
MANIFEST_SCHEMA_ID = "step11_stage2_5_9_w2_sha256_manifest_v1"
STAGE = "2.5.9"
WORKER = "W2"
TASK_ID = "p0_external_expected_label_audit_a02_n01"
PROJECT = "step11 docking_search_v2 Stage 2.5.9 W2"
BRANCH = "codex/step11-s25-w2-pockets-followup"
START_HEAD = "2aae6473d1946b2a54558c3c481135b2454960b3"
PROTOCOL_FREEZE_COMMIT = "873e10e7f7182bad89f6cf35887f8b241973feaa"
PROTOCOL_FROZEN_AT_UTC = "2026-12-28T07:59:24Z"
PROTOCOL_SCHEMA_ID = "step11_stage2_5_9_w2_evidence_eligibility_protocol_v1"
OFFICIAL_K = 101
EXPECTED_PAIR_IDS = ("M56_A02", "M56_N01")
EXPECTED_PAIR_COUNT = 8
EXPECTED_POSITION_COUNT = 88
EXPECTED_CLAIM_COUNT = 11
EXPECTED_DECISIVE_CLAIM_COUNT = 7

PROTOCOL_FILES_SHA256 = {
    "evidence_eligibility_protocol.json": (
        "9540c33950f77aa1ffda15c97da9eec6c2cea7acec7bb926853a4031f6a69bc7"
    ),
    "evidence_eligibility_protocol.md": (
        "8b2a4a95d0ff691b538251c76588f3bbaa5edcd39362c2a150bf16e2a9d0d307"
    ),
}
FROZEN_M56_FILES_SHA256 = {
    "pre_registration.json": (
        "f39f96e3f4d1469cdadef1972dfb40cd3348682799bf554bae1f1b82a15e10c0"
    ),
    "pair_results.tsv": (
        "7727fd84ab8f9b6cc26a5608a56286f34211bb3f80d69cf1698b47b15754c3f8"
    ),
    "all_position_ledger.tsv": (
        "dbaf0586a9ff7d145af360329ffeb171ae33de71dfcfb64207a998d09869f0c0"
    ),
    "panel_summary.json": (
        "dc48eda7cd8366105599b3f05c3bda69d22354e9b22621a64d4b7feb9c6a819e"
    ),
}
M56_PREREGISTRATION_COMMIT = "4da9645015788d526658416db2e7c92f1bfa4626"
M56_SUBMISSION_COMMIT = "fa609dae888336e0934662c78157ac05c1221c32"
PRIOR_W3_COMMIT = "5c047bdc45ea5e5f7c5b705f5582ab9a90381bbe"

REPO_ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_DIR = (
    REPO_ROOT
    / "benchmarks"
    / "docking_search_v2"
    / "evidence"
    / "step11_stage2_5_9"
    / "w2"
)
M56_EVIDENCE_DIR = (
    REPO_ROOT
    / "benchmarks"
    / "docking_search_v2"
    / "evidence"
    / "step11_stage2_5_6"
    / "w2"
)
DEFAULT_SOURCE_DIR = (
    Path.home()
    / ".betelgeuze"
    / "benchmarks"
    / "step11_stage2_5_9"
    / "w2"
    / "sources"
)

OUTPUT_FILE_NAMES = (
    "source_registry.tsv",
    "claim_evidence.tsv",
    "external_evidence_audit.json",
    "REPORT.ko.md",
    "sha256_manifest.json",
)
ALLOWED_CLAIM_STATUSES = (
    "SUPPORTED_DIRECT",
    "SUPPORTED_INFERRED",
    "CONFLICTING_EVIDENCE",
    "INSUFFICIENT_EVIDENCE",
    "INACCESSIBLE_RECORDED",
    "NOT_APPLICABLE",
)
ALLOWED_PAIR_VERDICTS = (
    "EXPECTED_LABEL_SUPPORTED_BY_EXTERNAL_EVIDENCE",
    "EXPECTED_LABEL_CONTRADICTED_BY_EXTERNAL_EVIDENCE",
    "CONFLICTING_EXTERNAL_EVIDENCE_UNKNOWN",
    "INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN",
)
DIRECTNESS_VALUES = (
    "DIRECT_EXACT",
    "DIRECT_PROTEIN_LIGAND",
    "INFERRED_SINGLE_STEP",
    "INDIRECT",
    "NONE",
)
STANCE_VALUES = (
    "SUPPORTING",
    "CONFLICTING",
    "ACCESS_BARRIER",
    "CONTEXT_ONLY",
    "INSUFFICIENT",
)
SOURCE_REGISTRY_COLUMNS = (
    "source_id",
    "source_name",
    "source_class",
    "access_level",
    "evidentiary_eligibility",
    "can_be_decisive",
    "public_identifier",
    "requested_url",
    "final_url",
    "http_status",
    "retrieved_at_utc",
    "bytes",
    "sha256",
    "content_summary",
    "notes",
)
CLAIM_EVIDENCE_REQUIRED_COLUMNS = (
    "claim_id",
    "pair_id",
    "claim",
    "decisive",
    "claim_status",
    "directness",
    "supporting_source_ids",
    "conflicting_source_ids",
    "evidence_locators",
    "inference_steps",
    "unresolved_reason",
)
CLAIM_EVIDENCE_COLUMNS = CLAIM_EVIDENCE_REQUIRED_COLUMNS + (
    "attempted_source_ids",
    "evidence_ids",
)
EVIDENCE_ITEM_REQUIRED_FIELDS = (
    "evidence_id",
    "claim_id",
    "pair_id",
    "source_id",
    "source_name",
    "public_identifier",
    "requested_url",
    "final_url",
    "http_status",
    "retrieved_at_utc",
    "access_level",
    "source_class",
    "source_sha256",
    "source_bytes",
    "locator",
    "excerpt",
    "excerpt_sha256",
    "directness",
    "stance",
    "support_status",
    "decisive_support_allowed",
    "interpretation",
)

# Canonical view of the 46 logged public-source snapshots (fetch logs 1-5).
# Values are from the actual cached files; inaccessible HTTP>=400 bodies are
# stored under <name>.error and their byte lengths/hashes describe that body.
RETRIEVAL_RECORDS_JSON = r'''{
  "aacr_amg410_landing.html": {
    "bytes": 5609,
    "final_url": "https://aacrjournals.org/cancerres/article/doi/10.1158/0008-5472.CAN-26-3067/790200/AMG-410-Is-a-Pan-KRAS-Selective-Inhibitor-That",
    "http_status": 403,
    "requested_url": "https://aacrjournals.org/cancerres/article/doi/10.1158/0008-5472.CAN-26-3067/790200/AMG-410-Is-a-Pan-KRAS-Selective-Inhibitor-That",
    "retrieved_at_utc": "2026-12-28T08:02:20Z",
    "sha256": "3ffeedfb0e08d2e32fae859abc55d262ed74c0b8dd952fcae89a34542ec44327"
  },
  "acs_dhx8_landing.html": {
    "bytes": 5286,
    "final_url": "https://pubs.acs.org/doi/10.1021/acs.jmedchem.6c02973",
    "http_status": 403,
    "requested_url": "https://pubs.acs.org/doi/10.1021/acs.jmedchem.6c02973",
    "retrieved_at_utc": "2026-12-28T08:02:14Z",
    "sha256": "21b85d5ec1d5d7623d1fcb10732af64f3e6404669cc88f983f47634a9a6580e8"
  },
  "acs_dhx8_oa.pdf": {
    "bytes": 5456,
    "final_url": "https://pubs.acs.org/jmcmar/article-pdf/doi/10.1021/acs.jmedchem.6c02973/69396985/jm6c02973.pdf",
    "http_status": 403,
    "requested_url": "https://pubs.acs.org/jmcmar/article-pdf/doi/10.1021/acs.jmedchem.6c02973/69396985/jm6c02973.pdf",
    "retrieved_at_utc": "2026-12-28T08:02:16Z",
    "sha256": "38d0a1c76a59b949622f888aa4361a9474b72e05d2c65e619d5103d9d0c3ec88"
  },
  "acs_gne6226_landing.html": {
    "bytes": 5286,
    "final_url": "https://pubs.acs.org/doi/10.1021/acs.jmedchem.6c02035",
    "http_status": 403,
    "requested_url": "https://pubs.acs.org/doi/10.1021/acs.jmedchem.6c02035",
    "retrieved_at_utc": "2026-12-28T08:02:18Z",
    "sha256": "a5e22bfd8f21c7f9e9f535da1a74cf24395509eb65d82864f41ea6c31131528b"
  },
  "crossref_amg410.json": {
    "bytes": 12419,
    "final_url": "https://api.crossref.org/works/10.1158/0008-5472.CAN-26-3067",
    "http_status": 200,
    "requested_url": "https://api.crossref.org/works/10.1158/0008-5472.CAN-26-3067",
    "retrieved_at_utc": "2026-12-28T08:01:38Z",
    "sha256": "50d3931d77f8fe12e7d35f053b3e6123c17b66efa651783cb0b6232d6685d431"
  },
  "crossref_dhx8_exposure.json": {
    "bytes": 36819,
    "final_url": "https://api.crossref.org/works/10.1021/acs.jmedchem.6c02973",
    "http_status": 200,
    "requested_url": "https://api.crossref.org/works/10.1021/acs.jmedchem.6c02973",
    "retrieved_at_utc": "2026-12-28T08:01:30Z",
    "sha256": "cbebbfcf71113252efc004a9b8bb17dac099cd7635728c52d041c6c9eda73a76"
  },
  "crossref_gne6226.json": {
    "bytes": 29284,
    "final_url": "https://api.crossref.org/works/10.1021/acs.jmedchem.6c02035",
    "http_status": 200,
    "requested_url": "https://api.crossref.org/works/10.1021/acs.jmedchem.6c02035",
    "retrieved_at_utc": "2026-12-28T08:01:34Z",
    "sha256": "c08f768500a1d46667fe093a4ae5a66c1bbbaa22174792b9b8479873c15e739d"
  },
  "crossref_perspective.json": {
    "bytes": 5460,
    "final_url": "https://api.crossref.org/works/10.1021/acs.jmedchem.6c03638",
    "http_status": 200,
    "requested_url": "https://api.crossref.org/works/10.1021/acs.jmedchem.6c03638",
    "retrieved_at_utc": "2026-12-28T08:13:36Z",
    "sha256": "9a28b4ba314f79826f77b6a5556437c71575744e21bf0cbe88f4b9ac01fee4c3"
  },
  "doi_amg410_resolve.html": {
    "bytes": 5607,
    "final_url": "https://aacrjournals.org/cancerres/article/doi/10.1158/0008-5472.CAN-26-3067/790200/AMG-410-Is-a-Pan-KRAS-Selective-Inhibitor-That",
    "http_status": 403,
    "requested_url": "https://doi.org/10.1158/0008-5472.CAN-26-3067",
    "retrieved_at_utc": "2026-12-28T08:02:22Z",
    "sha256": "8753c5cbbbb86cd03e67e9eb74f34d8ac0538de98310b0224e9ecbc4d1b18f74"
  },
  "epmc_33GZ.json": {
    "bytes": 285361,
    "final_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=%2233GZ%22+OR+%2233HA%22&format=json&pageSize=50&resultType=core",
    "http_status": 200,
    "requested_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=%2233GZ%22+OR+%2233HA%22&format=json&pageSize=50&resultType=core",
    "retrieved_at_utc": "2026-12-28T08:03:05Z",
    "sha256": "08dd943581595dd86e1440e33ef41b47b5291e3cf288d4d9c8495af9bfe4abbb"
  },
  "epmc_36EO.json": {
    "bytes": 118947,
    "final_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=%2236EO%22+OR+%2212FO%22&format=json&pageSize=50&resultType=core",
    "http_status": 200,
    "requested_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=%2236EO%22+OR+%2212FO%22&format=json&pageSize=50&resultType=core",
    "retrieved_at_utc": "2026-12-28T08:03:09Z",
    "sha256": "5a48e40dbc52dc8a97c9939509b40010332fec3799e68b53cfe9baf418b9421a"
  },
  "epmc_amg410_terms.json": {
    "bytes": 145987,
    "final_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=%22AMG+410%22+AND+KRAS&format=json&pageSize=50&resultType=core",
    "http_status": 200,
    "requested_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=%22AMG+410%22+AND+KRAS&format=json&pageSize=50&resultType=core",
    "retrieved_at_utc": "2026-12-28T08:03:01Z",
    "sha256": "9f53c00b4bece612ed72f99dce291379d2afccc852387bcc0d46b57cdcccb290"
  },
  "epmc_dhx8_doi.json": {
    "bytes": 27220,
    "final_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=DOI%3A%2210.1021%2Facs.jmedchem.6c02973%22&format=json&pageSize=50&resultType=core",
    "http_status": 200,
    "requested_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=DOI%3A%2210.1021%2Facs.jmedchem.6c02973%22&format=json&pageSize=50&resultType=core",
    "retrieved_at_utc": "2026-12-28T08:02:50Z",
    "sha256": "9d280ad136f38eaba3bfbc9b10366ca1538f29eff4cfd455e62ba4e6ad76cbfa"
  },
  "epmc_dhx8_terms.json": {
    "bytes": 46952,
    "final_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=%22DHX8%22+AND+%28%22compound+15%22+OR+%22compound+26%22+OR+%22RNA-competitive%22%29&format=json&pageSize=50&resultType=core",
    "http_status": 200,
    "requested_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=%22DHX8%22+AND+%28%22compound+15%22+OR+%22compound+26%22+OR+%22RNA-competitive%22%29&format=json&pageSize=50&resultType=core",
    "retrieved_at_utc": "2026-12-28T08:02:55Z",
    "sha256": "87ec71040c70a95481738946d8715685074858dc8162a9f6e9629db2a38834dc"
  },
  "epmc_dhx8_title.json": {
    "bytes": 27286,
    "final_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=TITLE%3A%22Fragment-Based+Discovery+of+Potent%2C+RNA-Competitive%2C+and+Orally+Bioavailable+DHX8+Inhibitors%22&format=json&pageSize=50&resultType=core",
    "http_status": 200,
    "requested_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=TITLE%3A%22Fragment-Based+Discovery+of+Potent%2C+RNA-Competitive%2C+and+Orally+Bioavailable+DHX8+Inhibitors%22&format=json&pageSize=50&resultType=core",
    "retrieved_at_utc": "2026-12-28T08:02:52Z",
    "sha256": "b90b1d28120fde1b9488b26d9d703a4f6b585553911fa9810f7765d490b794a0"
  },
  "epmc_gne_terms.json": {
    "bytes": 14686,
    "final_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=%22GNE-6226%22&format=json&pageSize=50&resultType=core",
    "http_status": 200,
    "requested_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=%22GNE-6226%22&format=json&pageSize=50&resultType=core",
    "retrieved_at_utc": "2026-12-28T08:02:58Z",
    "sha256": "830c81e45c31718914ec013ab4eb3d100e26c961dc56ef3ef4999daf754d96de"
  },
  "epmc_pdb_dhx8.json": {
    "bytes": 225947,
    "final_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=%22DHX8%22+AND+%28%22crystal+structure%22+OR+%22co-crystal%22%29&format=json&pageSize=50&resultType=core",
    "http_status": 200,
    "requested_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=%22DHX8%22+AND+%28%22crystal+structure%22+OR+%22co-crystal%22%29&format=json&pageSize=50&resultType=core",
    "retrieved_at_utc": "2026-12-28T08:03:14Z",
    "sha256": "2c5bd6d252442b22d6ca210d7d7184be2ec7505b180a86da9401971dfb8b0825"
  },
  "europepmc_refetch_43109609.json": {
    "bytes": 12961,
    "final_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=EXT_ID%3A43109609%20AND%20SRC%3AMED&format=json&resultType=core",
    "http_status": 200,
    "requested_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=EXT_ID%3A43109609%20AND%20SRC%3AMED&format=json&resultType=core",
    "retrieved_at_utc": "2026-12-28T08:15:38Z",
    "sha256": "7a45a9ff204d4ecf1d95cc57454a034474c6a77f25620b126cd1e5d130adf87d"
  },
  "europepmc_refetch_43125370.json": {
    "bytes": 14747,
    "final_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=EXT_ID%3A43125370%20AND%20SRC%3AMED&format=json&resultType=core",
    "http_status": 200,
    "requested_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=EXT_ID%3A43125370%20AND%20SRC%3AMED&format=json&resultType=core",
    "retrieved_at_utc": "2026-12-28T08:15:36Z",
    "sha256": "10aa0fe7560d460c958ecda87ecc13c627654345547c7ff7c829379ce935e915"
  },
  "europepmc_refetch_43146875.json": {
    "bytes": 27257,
    "final_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=EXT_ID%3A43146875%20AND%20SRC%3AMED&format=json&resultType=core",
    "http_status": 200,
    "requested_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=EXT_ID%3A43146875%20AND%20SRC%3AMED&format=json&resultType=core",
    "retrieved_at_utc": "2026-12-28T08:15:33Z",
    "sha256": "682c873fcf332112fe49e6bd2a072e0c78330f0a1ea6d2c995c8db4b3ea66f2e"
  },
  "openalex_amg410.json": {
    "bytes": 41279,
    "final_url": "https://api.openalex.org/works/https://doi.org/10.1158/0008-5472.CAN-26-3067",
    "http_status": 200,
    "requested_url": "https://api.openalex.org/works/https://doi.org/10.1158/0008-5472.CAN-26-3067",
    "retrieved_at_utc": "2026-12-28T08:01:39Z",
    "sha256": "f9bd22b5a2c805f2117a0c2b81e912ed325c9cbc632598b635dfed5595e7e6b2"
  },
  "openalex_dhx8_exposure.json": {
    "bytes": 87362,
    "final_url": "https://api.openalex.org/works/https://doi.org/10.1021/acs.jmedchem.6c02973",
    "http_status": 200,
    "requested_url": "https://api.openalex.org/works/https://doi.org/10.1021/acs.jmedchem.6c02973",
    "retrieved_at_utc": "2026-12-28T08:01:32Z",
    "sha256": "495331b3e1a8682907091ffcb66ff96bdcc8013a433a63d8cae8b8d71879ba55"
  },
  "openalex_gne6226.json": {
    "bytes": 52668,
    "final_url": "https://api.openalex.org/works/https://doi.org/10.1021/acs.jmedchem.6c02035",
    "http_status": 200,
    "requested_url": "https://api.openalex.org/works/https://doi.org/10.1021/acs.jmedchem.6c02035",
    "retrieved_at_utc": "2026-12-28T08:01:36Z",
    "sha256": "c77fd502ec586fce95f7c4528038cedd27f76b741739fc02270eb3a173de4f05"
  },
  "openalex_search_amg.json": {
    "bytes": 233,
    "final_url": "https://api.openalex.org/works?search=AMG+410+Is+a+Pan-KRAS+Selective+Inhibitor&per-page=20",
    "http_status": 503,
    "requested_url": "https://api.openalex.org/works?search=AMG+410+Is+a+Pan-KRAS+Selective+Inhibitor&per-page=20",
    "retrieved_at_utc": "2026-12-28T08:03:22Z",
    "sha256": "02b86532ff73d605457105c3766f877a95db09d836d03a1131b4dbab3b994c9c"
  },
  "openalex_search_dhx8.json": {
    "bytes": 233,
    "final_url": "https://api.openalex.org/works?search=Fragment-Based+Discovery+of+Potent%2C+RNA-Competitive%2C+and+Orally+Bioavailable+DHX8+Inhibitors&per-page=20",
    "http_status": 503,
    "requested_url": "https://api.openalex.org/works?search=Fragment-Based+Discovery+of+Potent%2C+RNA-Competitive%2C+and+Orally+Bioavailable+DHX8+Inhibitors&per-page=20",
    "retrieved_at_utc": "2026-12-28T08:03:19Z",
    "sha256": "02b86532ff73d605457105c3766f877a95db09d836d03a1131b4dbab3b994c9c"
  },
  "openalex_search_gne.json": {
    "bytes": 233,
    "final_url": "https://api.openalex.org/works?search=Discovery+of+Pan-KRAS+Inhibitor+GNE-6226&per-page=20",
    "http_status": 503,
    "requested_url": "https://api.openalex.org/works?search=Discovery+of+Pan-KRAS+Inhibitor+GNE-6226&per-page=20",
    "retrieved_at_utc": "2026-12-28T08:03:20Z",
    "sha256": "02b86532ff73d605457105c3766f877a95db09d836d03a1131b4dbab3b994c9c"
  },
  "pmc13492272_refetch.xml": {
    "bytes": 208679,
    "final_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC13492272/fullTextXML",
    "http_status": 200,
    "requested_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC13492272/fullTextXML",
    "retrieved_at_utc": "2026-12-28T08:15:19Z",
    "sha256": "7d48d49bfaa383be98b316bf85eb2c90f277b969631e26648644bdfb910f9930"
  },
  "pubmed_efetch_refetch.xml": {
    "bytes": 57175,
    "final_url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&id=43146875,43125370,43109609&retmode=xml",
    "http_status": 200,
    "requested_url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&id=43146875,43125370,43109609&retmode=xml",
    "retrieved_at_utc": "2026-12-28T08:15:17Z",
    "sha256": "fae97d67d7b65a4e545369eb3737ec1bdf38187150c65a65ac0f33b3afb7a24f"
  },
  "rcsb_12FO.cif.gz": {
    "bytes": 57494,
    "final_url": "https://files.rcsb.org/download/12FO.cif.gz",
    "http_status": 200,
    "requested_url": "https://files.rcsb.org/download/12FO.cif.gz",
    "retrieved_at_utc": "2026-12-28T08:01:52Z",
    "sha256": "ff6ec8fded1c239808bea555dfcd891ac876fdc3f45fc70d32564764b9363e43"
  },
  "rcsb_33GZ.cif.gz": {
    "bytes": 1052357,
    "final_url": "https://files.rcsb.org/download/33GZ.cif.gz",
    "http_status": 200,
    "requested_url": "https://files.rcsb.org/download/33GZ.cif.gz",
    "retrieved_at_utc": "2026-12-28T08:01:43Z",
    "sha256": "1051ad21d4fc4e1e1fedc37c95676cec75ac47e30ad5ea4298730d765be78f95"
  },
  "rcsb_33HA.cif.gz": {
    "bytes": 1057166,
    "final_url": "https://files.rcsb.org/download/33HA.cif.gz",
    "http_status": 200,
    "requested_url": "https://files.rcsb.org/download/33HA.cif.gz",
    "retrieved_at_utc": "2026-12-28T08:01:46Z",
    "sha256": "2d798e6dee553de68120e43fd0bf8912fc8fb532f3d7fe201f5476e1f15d4da1"
  },
  "rcsb_36EO.cif.gz": {
    "bytes": 113935,
    "final_url": "https://files.rcsb.org/download/36EO.cif.gz",
    "http_status": 200,
    "requested_url": "https://files.rcsb.org/download/36EO.cif.gz",
    "retrieved_at_utc": "2026-12-28T08:01:49Z",
    "sha256": "6584cb3f5636b9832479bddf1ec13c40c3646cc8ee059dba23b52589af451d80"
  },
  "rcsb_chemcomp_A1DI4.json": {
    "bytes": 14889,
    "final_url": "https://data.rcsb.org/rest/v1/core/chemcomp/A1DI4",
    "http_status": 200,
    "requested_url": "https://data.rcsb.org/rest/v1/core/chemcomp/A1DI4",
    "retrieved_at_utc": "2026-12-28T08:13:28Z",
    "sha256": "b1f2956899d7ad87fda667e411eea77f34adff5528f6ebadcb3441c50037f8a1"
  },
  "rcsb_chemcomp_A1DNN.json": {
    "bytes": 14722,
    "final_url": "https://data.rcsb.org/rest/v1/core/chemcomp/A1DNN",
    "http_status": 200,
    "requested_url": "https://data.rcsb.org/rest/v1/core/chemcomp/A1DNN",
    "retrieved_at_utc": "2026-12-28T08:13:25Z",
    "sha256": "14512414a495d7eefb555c07fd8dcf6ca45f96b4b95c004b70929697a522eba9"
  },
  "rcsb_chemcomp_A1KNR.json": {
    "bytes": 8649,
    "final_url": "https://data.rcsb.org/rest/v1/core/chemcomp/A1KNR",
    "http_status": 200,
    "requested_url": "https://data.rcsb.org/rest/v1/core/chemcomp/A1KNR",
    "retrieved_at_utc": "2026-12-28T08:13:22Z",
    "sha256": "a2f37d0ebfa96d195bae57678b166ed36cdf7c2925777f513b0a2b5bea56ddf6"
  },
  "rcsb_chemcomp_A1KNS.json": {
    "bytes": 8414,
    "final_url": "https://data.rcsb.org/rest/v1/core/chemcomp/A1KNS",
    "http_status": 200,
    "requested_url": "https://data.rcsb.org/rest/v1/core/chemcomp/A1KNS",
    "retrieved_at_utc": "2026-12-28T08:13:23Z",
    "sha256": "fe2d3cb53363834cd7bfe4ae61e45e05ddad6d5295e8f2e8ee716577dbabb453"
  },
  "rcsb_chemcomp_GCP.json": {
    "bytes": 11968,
    "final_url": "https://data.rcsb.org/rest/v1/core/chemcomp/GCP",
    "http_status": 200,
    "requested_url": "https://data.rcsb.org/rest/v1/core/chemcomp/GCP",
    "retrieved_at_utc": "2026-12-28T08:13:27Z",
    "sha256": "fc34c2e2f2a8c9f77eb6f693d873fd3d38e40ec3ac3856a2053cc61ceb46655d"
  },
  "rcsb_entry_12FO.json": {
    "bytes": 14609,
    "final_url": "https://data.rcsb.org/rest/v1/core/entry/12FO",
    "http_status": 200,
    "requested_url": "https://data.rcsb.org/rest/v1/core/entry/12FO",
    "retrieved_at_utc": "2026-12-28T08:01:50Z",
    "sha256": "0e899cdfb8c2e92f4c4cf62ef48d34fa1b22cb54146793fdf284c20b64d055bb"
  },
  "rcsb_entry_33GZ.json": {
    "bytes": 14693,
    "final_url": "https://data.rcsb.org/rest/v1/core/entry/33GZ",
    "http_status": 200,
    "requested_url": "https://data.rcsb.org/rest/v1/core/entry/33GZ",
    "retrieved_at_utc": "2026-12-28T08:01:41Z",
    "sha256": "f2fea71b044437746f147cf673843f53cd684a8b85312663bb5e5edd3e26ee73"
  },
  "rcsb_entry_33HA.json": {
    "bytes": 14700,
    "final_url": "https://data.rcsb.org/rest/v1/core/entry/33HA",
    "http_status": 200,
    "requested_url": "https://data.rcsb.org/rest/v1/core/entry/33HA",
    "retrieved_at_utc": "2026-12-28T08:01:44Z",
    "sha256": "3869fd11385cc693d243b353f05d070f5bc7c5048f49fe6050d1c8d7bffc1848"
  },
  "rcsb_entry_36EO.json": {
    "bytes": 11788,
    "final_url": "https://data.rcsb.org/rest/v1/core/entry/36EO",
    "http_status": 200,
    "requested_url": "https://data.rcsb.org/rest/v1/core/entry/36EO",
    "retrieved_at_utc": "2026-12-28T08:01:47Z",
    "sha256": "5c6e61a888f9f1c09ba10225c1e9ae608b37258c498b705e30b654fee0bf91cc"
  },
  "s2_amg.json": {
    "bytes": 4211,
    "final_url": "https://api.semanticscholar.org/graph/v1/paper/DOI:10.1158/0008-5472.CAN-26-3067?fields=title,openAccessPdf,externalIds,isOpenAccess,venue,year,authors,abstract,tldr",
    "http_status": 200,
    "requested_url": "https://api.semanticscholar.org/graph/v1/paper/DOI:10.1158/0008-5472.CAN-26-3067?fields=title,openAccessPdf,externalIds,isOpenAccess,venue,year,authors,abstract,tldr",
    "retrieved_at_utc": "2026-12-28T08:03:26Z",
    "sha256": "e6dfdd346a0ed7a43b6b3f8f9ccb28619beb4382ce2a9153b50b2ce0e6674802"
  },
  "s2_dhx8.json": {
    "bytes": 5661,
    "final_url": "https://api.semanticscholar.org/graph/v1/paper/DOI:10.1021/acs.jmedchem.6c02973?fields=title,openAccessPdf,externalIds,isOpenAccess,venue,year,authors,abstract,tldr",
    "http_status": 200,
    "requested_url": "https://api.semanticscholar.org/graph/v1/paper/DOI:10.1021/acs.jmedchem.6c02973?fields=title,openAccessPdf,externalIds,isOpenAccess,venue,year,authors,abstract,tldr",
    "retrieved_at_utc": "2026-12-28T08:03:23Z",
    "sha256": "7f2ffd2c6b20f9b085a4b404f18067dff0bb6be5cd1b0b159b92ddaaf8ed571a"
  },
  "s2_gne.json": {
    "bytes": 4098,
    "final_url": "https://api.semanticscholar.org/graph/v1/paper/DOI:10.1021/acs.jmedchem.6c02035?fields=title,openAccessPdf,externalIds,isOpenAccess,venue,year,authors,abstract,tldr",
    "http_status": 200,
    "requested_url": "https://api.semanticscholar.org/graph/v1/paper/DOI:10.1021/acs.jmedchem.6c02035?fields=title,openAccessPdf,externalIds,isOpenAccess,venue,year,authors,abstract,tldr",
    "retrieved_at_utc": "2026-12-28T08:03:24Z",
    "sha256": "2f410d6b995b731d2e4c17143be7f4cd84b1bf1134404afc84f4842da2f27160"
  },
  "uniprot_P01116.json": {
    "bytes": 232323,
    "final_url": "https://rest.uniprot.org/uniprotkb/P01116.json",
    "http_status": 200,
    "requested_url": "https://rest.uniprot.org/uniprotkb/P01116.json",
    "retrieved_at_utc": "2026-12-28T08:13:33Z",
    "sha256": "f5859c0632f543b103a6a5c64f86f78cdc88950bdcd010d0a11ecd215bf5929a"
  },
  "uniprot_Q14562.json": {
    "bytes": 63406,
    "final_url": "https://rest.uniprot.org/uniprotkb/Q14562.json",
    "http_status": 200,
    "requested_url": "https://rest.uniprot.org/uniprotkb/Q14562.json",
    "retrieved_at_utc": "2026-12-28T08:13:30Z",
    "sha256": "3a1df71c8969431b8e96400c860310eff3ce5bd9bc42961c7e3587544cef2faf"
  }
}'''
RETRIEVAL_RECORDS: dict[str, dict[str, Any]] = json.loads(RETRIEVAL_RECORDS_JSON)


class AuditError(RuntimeError):
    """Fail-closed audit validation error."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _normalize_ws(value: str) -> str:
    return " ".join(value.split())


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AuditError(f"cannot read JSON {path}: {exc}") from exc


def _read_tsv(path: Path) -> list[dict[str, str]]:
    try:
        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            return list(reader)
    except OSError as exc:
        raise AuditError(f"cannot read TSV {path}: {exc}") from exc


def _source_id_map() -> dict[str, str]:
    return {
        name: f"S259-W2-{index:03d}"
        for index, name in enumerate(sorted(RETRIEVAL_RECORDS), start=1)
    }


PDB_TITLES = {
    "33GZ": "Crystal structure of human DHX8 in complex with compound 15 and ADP",
    "33HA": "Crystal structure of human DHX8 in complex with compound 26 and ADP",
    "36EO": "Structure of KRAS G12V bound to GNE-6226",
    "12FO": (
        "Crystal structure of human KRAS G12V in complex with GMPPCP and AMG 410"
    ),
}
PDB_DOI_PMID = {
    "33GZ": ("10.1021/acs.jmedchem.6c02973", "43146875"),
    "33HA": ("10.1021/acs.jmedchem.6c02973", "43146875"),
    "36EO": ("10.1021/acs.jmedchem.6c02035", "43125370"),
    "12FO": ("10.1158/0008-5472.CAN-26-3067", "43109609"),
}
PDB_CIF_SUMMARY = {
    "33GZ": (
        "33GZ mmCIF: human DHX8 chains A-D; A1KNR plus ADP/Mg and solver "
        "molecules per chain; four author-defined monomeric assemblies; no "
        "_struct_site annotation."
    ),
    "33HA": (
        "33HA mmCIF: human DHX8 chains A-D; A1KNS plus ADP/Mg and solver "
        "molecules per chain; four author-defined monomeric assemblies; no "
        "_struct_site annotation."
    ),
    "36EO": (
        "36EO mmCIF: KRAS G12V chain A; A1DNN, GDP, Mg, MLI, EDO; single "
        "monomeric author-defined assembly; no _struct_site annotation."
    ),
    "12FO": (
        "12FO mmCIF: KRAS G12V/C118A chain A; GCP, A1DI4, Mg, SO4; single "
        "monomeric author-defined assembly; no _struct_site annotation."
    ),
}
CCD_INFO = {
    "A1KNR": {
        "name": (
            "(2~{R})-2-[4-[2-ethyl-4-(propan-2-ylamino)phenyl]phenyl]"
            "butanoic acid"
        ),
        "formula": "C21 H27 N O2",
        "summary": "CCD A1KNR: biaryl butanoic acid ligand (formula C21 H27 N O2).",
        "notes": "No synonym 'compound 15' in the official CCD synonym list.",
    },
    "A1KNS": {
        "name": (
            "(2~{R})-2-[4-[3-chloranyl-4-(propan-2-ylamino)phenyl]-3-methyl-"
            "phenyl]butanoic acid"
        ),
        "formula": "C20 H24 Cl N O2",
        "summary": "CCD A1KNS: chloro/methyl biaryl butanoic acid ligand.",
        "notes": "No synonym 'compound 26' in the official CCD synonym list.",
    },
    "A1DNN": {
        "name": "6-substituted 2-aminopyridine tricyclic compound (long CCD name)",
        "formula": "C32 H32 Cl F5 N8 O2",
        "summary": "CCD A1DNN: KRAS ligand (formula C32 H32 Cl F5 N8 O2).",
        "notes": (
            "Official CCD synonym list contains systematic names only; no "
            "'GNE-6226' synonym is deposited."
        ),
    },
    "GCP": {
        "name": "PHOSPHOMETHYLPHOSPHONIC ACID GUANYLATE ESTER",
        "formula": "C11 H18 N5 O13 P3",
        "summary": "CCD GCP: guanylate ester (formula C11 H18 N5 O13 P3).",
        "notes": (
            "Synonyms include 5'-Guanylylmethylenediphosphonate, GppCp and "
            "guanosine 5'-[beta,gamma-methylene]triphosphate."
        ),
    },
    "A1DI4": {
        "name": "tricyclic KRAS ligand (systematic name)",
        "formula": "C31 H32 Cl F2 N7 O5",
        "summary": "CCD A1DI4: co-bound KRAS ligand (formula C31 H32 Cl F2 N7 O5).",
        "notes": "Official CCD synonym list explicitly includes 'AMG 410'.",
    },
}
UNIPROT_INFO = {
    "Q14562": (
        "UniProt Q14562: human ATP-dependent RNA helicase DHX8 (DEAH family); "
        "metadata/function only, no compound 15/26 binding-site annotation."
    ),
    "P01116": (
        "UniProt P01116: human KRAS GTPase (Ras family); metadata and canonical "
        "binding-site annotation only, no GNE-6226/AMG 410 site annotation."
    ),
}
CROSSREF_INFO = {
    "crossref_dhx8_exposure.json": (
        "DOI:10.1021/acs.jmedchem.6c02973",
        "Crossref work record for the target DHX8 article; metadata and "
        "publisher-deposited abstract only (lead 54 CCT392916/MSC-2643); does "
        "not name compounds 15/26 or state ligand-site ambiguity.",
    ),
    "crossref_gne6226.json": (
        "DOI:10.1021/acs.jmedchem.6c02035",
        "Crossref work record for the target GNE-6226 article; metadata and "
        "publisher-deposited abstract only (pan-KRAS aminopyridine switch-II "
        "pharmacophore); no exact A1DNN pocket residue table.",
    ),
    "crossref_amg410.json": (
        "DOI:10.1158/0008-5472.CAN-26-3067",
        "Crossref work record for the target AMG 410 article; metadata and "
        "publisher-deposited abstract only (pan-KRAS, GDP-OFF/GTP-ON binding, "
        "NCT07094113); no pocket-residue or GCP site comparison text.",
    ),
    "crossref_perspective.json": (
        "DOI:10.1021/acs.jmedchem.6c03638",
        "Crossref record for a secondary perspective commentary on GNE-6226; "
        "background only, not a primary experimental source.",
    ),
}
PUBLISHER_BLOCKED = {
    "acs_dhx8_landing.html": (
        "DOI:10.1021/acs.jmedchem.6c02973",
        "Publisher landing page for the target DHX8 article; HTTP 403 "
        "Cloudflare challenge page saved; article full text was not obtained.",
    ),
    "acs_dhx8_oa.pdf": (
        "DOI:10.1021/acs.jmedchem.6c02973",
        "Publisher OA PDF URL for the target DHX8 article; HTTP 403 "
        "Cloudflare challenge page saved; no PDF content was obtained.",
    ),
    "acs_gne6226_landing.html": (
        "DOI:10.1021/acs.jmedchem.6c02035",
        "Publisher landing page for the target GNE-6226 article; HTTP 403 "
        "Cloudflare challenge page saved; article full text was not obtained.",
    ),
    "aacr_amg410_landing.html": (
        "DOI:10.1158/0008-5472.CAN-26-3067",
        "AACR journal landing page for the target AMG 410 article; HTTP 403 "
        "Cloudflare challenge page saved; article full text was not obtained.",
    ),
    "doi_amg410_resolve.html": (
        "DOI:10.1158/0008-5472.CAN-26-3067",
        "DOI resolver request redirected to the AACR landing page; HTTP 403 "
        "Cloudflare challenge page saved; article full text was not obtained.",
    ),
}
EPMC_QUERY_IDENTIFIERS = {
    "epmc_33GZ.json": "PDB_ID:33GZ; PDB_ID:33HA",
    "epmc_36EO.json": "PDB_ID:36EO; PDB_ID:12FO",
    "epmc_amg410_terms.json": "DOI:10.1158/0008-5472.CAN-26-3067",
    "epmc_dhx8_doi.json": "DOI:10.1021/acs.jmedchem.6c02973",
    "epmc_dhx8_terms.json": "DOI:10.1021/acs.jmedchem.6c02973",
    "epmc_dhx8_title.json": "DOI:10.1021/acs.jmedchem.6c02973",
    "epmc_gne_terms.json": "DOI:10.1021/acs.jmedchem.6c02035",
    "epmc_pdb_dhx8.json": "DOI:10.1021/acs.jmedchem.6c02973",
}
EPMC_REFETCH_INFO = {
    "europepmc_refetch_43146875.json": (
        "PMID:43146875",
        "Europe PMC core record for PMID 43146875; isOpenAccess=N, inEPMC=N, "
        "hasPDF=N, subscription required; no full text exposed.",
    ),
    "europepmc_refetch_43125370.json": (
        "PMID:43125370",
        "Europe PMC core record for PMID 43125370; isOpenAccess=N, inEPMC=N, "
        "hasPDF=N, subscription required; no full text exposed.",
    ),
    "europepmc_refetch_43109609.json": (
        "PMID:43109609",
        "Europe PMC core record for PMID 43109609; isOpenAccess=N, inEPMC=N, "
        "hasPDF=N, subscription required; no full text exposed.",
    ),
}
OPENALEX_INFO = {
    "openalex_dhx8_exposure.json": (
        "DOI:10.1021/acs.jmedchem.6c02973",
        "OpenAlex work record for DHX8 article: is_oa=true hybrid OA only at "
        "the ACS PDF URL (which returned HTTP 403 in this audit); "
        "any_repository_has_fulltext=false.",
    ),
    "openalex_gne6226.json": (
        "DOI:10.1021/acs.jmedchem.6c02035",
        "OpenAlex work record for GNE-6226 article: closed access, no OA "
        "repository full text or PMCID identified.",
    ),
    "openalex_amg410.json": (
        "DOI:10.1158/0008-5472.CAN-26-3067",
        "OpenAlex work record for AMG 410 article: closed access, no OA "
        "repository full text or PMCID identified.",
    ),
}
OPENALEX_SEARCH_DOI = {
    "openalex_search_dhx8.json": "DOI:10.1021/acs.jmedchem.6c02973",
    "openalex_search_gne.json": "DOI:10.1021/acs.jmedchem.6c02035",
    "openalex_search_amg.json": "DOI:10.1158/0008-5472.CAN-26-3067",
}
S2_INFO = {
    "s2_dhx8.json": (
        "DOI:10.1021/acs.jmedchem.6c02973",
        "Semantic Scholar record for DHX8 article: metadata/abstract only; "
        "isOpenAccess=true only at the ACS PDF URL (HTTP 403 in this audit); "
        "no repository copy or full text retrieved.",
    ),
    "s2_gne.json": (
        "DOI:10.1021/acs.jmedchem.6c02035",
        "Semantic Scholar record for GNE-6226 article: metadata/abstract only; "
        "no OA PDF/full text identified.",
    ),
    "s2_amg.json": (
        "DOI:10.1158/0008-5472.CAN-26-3067",
        "Semantic Scholar record for AMG 410 article: metadata/abstract only; "
        "no OA PDF/full text identified.",
    ),
}


def _classify_source(name: str, rec: Mapping[str, Any]) -> dict[str, Any]:
    """Return class/access/identifier/summary for one canonical source record."""
    status = int(rec["http_status"])
    if name in PUBLISHER_BLOCKED:
        identifier, summary = PUBLISHER_BLOCKED[name]
        source_class = "primary_peer_reviewed_article"
        access_level = "ACCESS_BLOCKED_HTTP_403"
        notes = (
            "HTTP 403 response body is a Cloudflare challenge page, not article "
            "content; access-control bypass was not attempted."
        )
        can_be_decisive = False
    elif name in CROSSREF_INFO:
        identifier, summary = CROSSREF_INFO[name]
        if name == "crossref_perspective.json":
            source_class = "review_or_secondary_commentary"
        else:
            source_class = "public_primary_database_record"
        access_level = "ABSTRACT_ONLY"
        notes = "Crossref metadata and publisher-deposited abstract; nondecisive."
        can_be_decisive = False
    elif name.startswith("rcsb_entry_"):
        pdb = name.removeprefix("rcsb_entry_").removesuffix(".json")
        doi, pmid = PDB_DOI_PMID[pdb]
        source_class = "official_pdb_record"
        access_level = "OFFICIAL_DATABASE_METADATA"
        identifier = f"PDB_ID:{pdb}"
        summary = (
            f"RCSB entry JSON for PDB {pdb}: title '{PDB_TITLES[pdb]}'; "
            f"primary citation DOI:{doi}, PMID:{pmid}."
        )
        notes = (
            "Public official RCSB entry metadata; no geometry or contact "
            "recomputation performed here."
        )
        can_be_decisive = True
    elif name.startswith("rcsb_") and name.endswith(".cif.gz"):
        pdb = name.removeprefix("rcsb_").removesuffix(".cif.gz")
        source_class = "official_pdb_record"
        access_level = "OFFICIAL_DATABASE_METADATA"
        identifier = f"PDB_ID:{pdb}"
        summary = PDB_CIF_SUMMARY[pdb]
        notes = (
            "Official mmCIF snapshot (hash verified on raw .gz bytes); "
            "metadata/annotation source, not a new geometry measurement."
        )
        can_be_decisive = True
    elif name.startswith("rcsb_chemcomp_"):
        ccd = name.removeprefix("rcsb_chemcomp_").removesuffix(".json")
        info = CCD_INFO[ccd]
        source_class = "official_pdb_record"
        access_level = "OFFICIAL_DATABASE_METADATA"
        identifier = f"CCD_ID:{ccd}"
        summary = (
            f"{info['summary']} Name: {info['name']}; formula: {info['formula']}."
        )
        notes = info["notes"]
        can_be_decisive = True
    elif name.startswith("uniprot_"):
        accession = name.removeprefix("uniprot_").removesuffix(".json")
        source_class = "public_primary_database_record"
        access_level = "METADATA_ONLY"
        identifier = f"UniProt_accession:{accession}"
        summary = UNIPROT_INFO[accession]
        notes = "Identifier/function metadata; no exact compound-site claim."
        can_be_decisive = False
    elif name == "pmc13492272_refetch.xml":
        source_class = "primary_peer_reviewed_article"
        access_level = "FULL_TEXT"
        identifier = "PMID:42593941; PMCID:PMC13492272"
        summary = (
            "Europe PMC full-text XML for the earlier companion DHX8 paper "
            "(Read et al.; compounds 1-53, PDB 28ZI-28ZS); no occurrence of "
            "33GZ/33HA/A1KNR/A1KNS/compound 15/compound 26."
        )
        notes = (
            "Eligible primary full text in principle, but indirect background "
            "for the 33GZ/33HA target structures and compounds."
        )
        can_be_decisive = True
    elif name == "pubmed_efetch_refetch.xml":
        source_class = "public_primary_database_record"
        access_level = "ABSTRACT_ONLY"
        identifier = "PMID:43146875; PMID:43125370; PMID:43109609"
        summary = (
            "PubMed EFetch XML containing abstracts/metadata for the three "
            "target articles; no full text."
        )
        notes = "Abstract-only database snapshot; cannot support a decisive claim."
        can_be_decisive = False
    elif name in EPMC_REFETCH_INFO:
        identifier, summary = EPMC_REFETCH_INFO[name]
        source_class = "public_primary_database_record"
        access_level = "METADATA_AND_ABSTRACT"
        notes = "Public bibliographic metadata; subscription required, no fulltext."
        can_be_decisive = False
    elif name in EPMC_QUERY_IDENTIFIERS:
        identifier = EPMC_QUERY_IDENTIFIERS[name]
        source_class = "public_primary_database_record"
        access_level = "SEARCH_METADATA_AND_ABSTRACTS"
        summary = (
            "Europe PMC search response snapshot; bibliographic metadata/search "
            "results only, no target-article full text obtained."
        )
        notes = "Query response logged for coverage/traceability."
        can_be_decisive = False
    elif name in OPENALEX_SEARCH_DOI:
        identifier = OPENALEX_SEARCH_DOI[name]
        source_class = "public_primary_database_record"
        access_level = "SERVICE_ERROR_HTTP_503"
        summary = (
            "OpenAlex search endpoint returned HTTP 503 JSON error "
            "'Search temporarily unavailable'; no results retrieved."
        )
        notes = "Service error body saved verbatim; not evidence for any claim."
        can_be_decisive = False
    elif name in OPENALEX_INFO:
        identifier, summary = OPENALEX_INFO[name]
        source_class = "public_primary_database_record"
        access_level = "METADATA_AND_ABSTRACT"
        notes = "OA metadata only; nondecisive context."
        can_be_decisive = False
    elif name in S2_INFO:
        identifier, summary = S2_INFO[name]
        source_class = "public_primary_database_record"
        access_level = "METADATA_AND_ABSTRACT"
        notes = "Metadata/abstract metadata; nondecisive context."
        can_be_decisive = False
    else:
        raise AuditError(f"unclassified public source: {name}")

    if status == 503 and access_level != "SERVICE_ERROR_HTTP_503":
        raise AuditError(f"unexpected HTTP 503 source classification: {name}")
    if status == 403 and access_level != "ACCESS_BLOCKED_HTTP_403":
        raise AuditError(f"unexpected HTTP 403 source classification: {name}")

    if access_level in ("ACCESS_BLOCKED_HTTP_403", "SERVICE_ERROR_HTTP_503"):
        eligibility = "INELIGIBLE_ACCESS_ERROR"
    elif source_class == "primary_peer_reviewed_article" and access_level == "FULL_TEXT":
        eligibility = "ELIGIBLE_PRIMARY_FULL_TEXT"
    elif source_class == "official_pdb_record":
        eligibility = "ELIGIBLE_OFFICIAL_PDB"
    elif source_class == "review_or_secondary_commentary":
        eligibility = "BACKGROUND_ONLY"
    else:
        eligibility = "NONDECISIVE_CONTEXT_ONLY"

    return {
        "source_class": source_class,
        "access_level": access_level,
        "evidentiary_eligibility": eligibility,
        "can_be_decisive": bool(can_be_decisive),
        "public_identifier": identifier,
        "content_summary": summary,
        "notes": notes,
    }


def build_source_registry() -> list[dict[str, Any]]:
    ids = _source_id_map()
    rows: list[dict[str, Any]] = []
    for name in sorted(RETRIEVAL_RECORDS):
        rec = RETRIEVAL_RECORDS[name]
        if name not in ids:
            raise AuditError(f"source missing stable id: {name}")
        info = _classify_source(name, rec)
        rows.append(
            {
                "source_id": ids[name],
                "source_name": name,
                "source_class": info["source_class"],
                "access_level": info["access_level"],
                "evidentiary_eligibility": info["evidentiary_eligibility"],
                "can_be_decisive": info["can_be_decisive"],
                "public_identifier": info["public_identifier"],
                "requested_url": rec["requested_url"],
                "final_url": rec["final_url"],
                "http_status": int(rec["http_status"]),
                "retrieved_at_utc": rec["retrieved_at_utc"],
                "bytes": int(rec["bytes"]),
                "sha256": rec["sha256"],
                "content_summary": info["content_summary"],
                "notes": info["notes"],
            }
        )
    if len(rows) != len(RETRIEVAL_RECORDS):
        raise AuditError("source registry row count mismatch")
    return rows


# Evidence items. Each item is deliberately grounded in an actual cached public
# source; excerpt strings are verified against the local source cache when
# --check-sources is used. Decisive_support_allowed is computed, never asserted
# blindly.
EVIDENCE_SPECS: tuple[dict[str, str], ...] = (
    # M56_A02 / A02-C1: identities and ligand CCD mappings
    {
        "claim_id": "A02-C1",
        "source_name": "rcsb_entry_33GZ.json",
        "locator": "struct.title",
        "excerpt": (
            "Crystal structure of human DHX8 in complex with compound 15 and ADP"
        ),
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "Official RCSB entry title identifies 33GZ as human DHX8 with "
            "compound 15 and ADP."
        ),
    },
    {
        "claim_id": "A02-C1",
        "source_name": "rcsb_33GZ.cif.gz",
        "locator": "_chem_comp loop: A1KNR non-polymer entry",
        "excerpt": "A1KNR non-polymer",
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "33GZ mmCIF registers A1KNR as the non-polymer ligand; "
            "_pdbx_nonpoly_scheme lists one A1KNR copy per chain A-D."
        ),
    },
    {
        "claim_id": "A02-C1",
        "source_name": "rcsb_chemcomp_A1KNR.json",
        "locator": "chem_comp.name / formula / synonyms",
        "excerpt": (
            "(2~{R})-2-[4-[2-ethyl-4-(propan-2-ylamino)phenyl]phenyl]"
            "butanoic acid"
        ),
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "A1KNR official CCD systematic name and formula; synonym list has "
            "no 'compound 15' alias, so title-to-CCD mapping is single-step "
            "inference."
        ),
    },
    {
        "claim_id": "A02-C1",
        "source_name": "rcsb_entry_33HA.json",
        "locator": "struct.title",
        "excerpt": (
            "Crystal structure of human DHX8 in complex with compound 26 and ADP"
        ),
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "Official RCSB entry title identifies 33HA as human DHX8 with "
            "compound 26 and ADP."
        ),
    },
    {
        "claim_id": "A02-C1",
        "source_name": "rcsb_33HA.cif.gz",
        "locator": "_chem_comp loop: A1KNS non-polymer entry",
        "excerpt": "A1KNS non-polymer",
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "33HA mmCIF registers A1KNS as the non-polymer ligand; "
            "_pdbx_nonpoly_scheme lists one A1KNS copy per chain A-D."
        ),
    },
    {
        "claim_id": "A02-C1",
        "source_name": "rcsb_chemcomp_A1KNS.json",
        "locator": "chem_comp.name / formula / synonyms",
        "excerpt": (
            "(2~{R})-2-[4-[3-chloranyl-4-(propan-2-ylamino)phenyl]-3-methyl-"
            "phenyl]butanoic acid"
        ),
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "A1KNS official CCD systematic name and formula; synonym list has "
            "no 'compound 26' alias, so title-to-CCD mapping is single-step "
            "inference."
        ),
    },
    # M56_A02 / A02-C2: actual binding site/pocket claims
    {
        "claim_id": "A02-C2",
        "source_name": "acs_dhx8_landing.html",
        "locator": "HTTP 403 response body",
        "excerpt": "Just a moment...",
        "directness": "NONE",
        "stance": "ACCESS_BARRIER",
        "interpretation": (
            "ACS landing page for the target DHX8 article returned HTTP 403 "
            "Cloudflare challenge page; no site/pocket text obtained."
        ),
    },
    {
        "claim_id": "A02-C2",
        "source_name": "acs_dhx8_oa.pdf",
        "locator": "HTTP 403 response body",
        "excerpt": "Just a moment...",
        "directness": "NONE",
        "stance": "ACCESS_BARRIER",
        "interpretation": (
            "ACS OA PDF URL returned HTTP 403 Cloudflare challenge page; no "
            "article/PDF site text obtained."
        ),
    },
    {
        "claim_id": "A02-C2",
        "source_name": "europepmc_refetch_43146875.json",
        "locator": "resultList.result[0] (isOpenAccess/inEPMC/inPMC/hasPDF)",
        "excerpt": '"isOpenAccess":"N","inEPMC":"N","inPMC":"N"',
        "directness": "NONE",
        "stance": "ACCESS_BARRIER",
        "interpretation": (
            "Europe PMC core record states isOpenAccess=N, inEPMC=N, inPMC=N, "
            "hasPDF=N; subscription required and no full text exposed."
        ),
    },
    {
        "claim_id": "A02-C2",
        "source_name": "openalex_dhx8_exposure.json",
        "locator": "best_oa_location / locations (OA URLs)",
        "excerpt": "pubs.acs.org/jmcmar/article-pdf",
        "directness": "NONE",
        "stance": "CONTEXT_ONLY",
        "interpretation": (
            "OpenAlex lists only the ACS PDF URL as OA location; that URL "
            "returned HTTP 403 in this audit, and no repository fulltext exists."
        ),
    },
    # M56_A02 / A02-C3: ambiguity of ligand-position matching
    {
        "claim_id": "A02-C3",
        "source_name": "acs_dhx8_landing.html",
        "locator": "HTTP 403 response body",
        "excerpt": "Just a moment...",
        "directness": "NONE",
        "stance": "ACCESS_BARRIER",
        "interpretation": (
            "Primary DHX8 article full text was inaccessible (HTTP 403); no "
            "independent ambiguity/assignment statement verified."
        ),
    },
    {
        "claim_id": "A02-C3",
        "source_name": "crossref_dhx8_exposure.json",
        "locator": "message.abstract",
        "excerpt": "biaryl DHX8 inhibitors",
        "directness": "INDIRECT",
        "stance": "INSUFFICIENT",
        "interpretation": (
            "Publisher-deposited abstract describes biaryl DHX8 inhibitors and "
            "lead 54, but is abstract-only and does not address compounds 15/26 "
            "or multi-site ambiguity; cannot support a decisive claim."
        ),
    },
    {
        "claim_id": "A02-C3",
        "source_name": "europepmc_refetch_43146875.json",
        "locator": "resultList.result[0] (isOpenAccess/inEPMC/hasPDF)",
        "excerpt": '"isOpenAccess":"N","inEPMC":"N","inPMC":"N"',
        "directness": "NONE",
        "stance": "ACCESS_BARRIER",
        "interpretation": (
            "Europe PMC confirms subscription-only access, no PMC full text."
        ),
    },
    # M56_A02 / A02-C4: chain/copy/assembly mapping (nondecisive)
    {
        "claim_id": "A02-C4",
        "source_name": "rcsb_33GZ.cif.gz",
        "locator": (
            "_pdbx_nonpoly_scheme rows O/V/LA/XA (A1KNR on chains A-D); "
            "_pdbx_struct_assembly four monomeric author assemblies"
        ),
        "excerpt": "O  6 A1KNR 1   1311 3801 A1KNR 396 A .",
        "directness": "DIRECT_EXACT",
        "stance": "CONTEXT_ONLY",
        "interpretation": (
            "PDB record directly maps one A1KNR copy to each chain A-D and "
            "defines four monomeric author assemblies; it does not state "
            "whether copies are distinct functional sites."
        ),
    },
    {
        "claim_id": "A02-C4",
        "source_name": "rcsb_33HA.cif.gz",
        "locator": (
            "_pdbx_nonpoly_scheme rows P/AA/LA/WA (A1KNS on chains A-D); "
            "_pdbx_struct_assembly four monomeric author assemblies"
        ),
        "excerpt": "P  6 A1KNS 1   1312 3801 A1KNS 282 A .",
        "directness": "DIRECT_EXACT",
        "stance": "CONTEXT_ONLY",
        "interpretation": (
            "PDB record directly maps one A1KNS copy to each chain A-D and "
            "defines four monomeric author assemblies; it does not establish "
            "functional equivalence or distinct sites."
        ),
    },
    # M56_A02 / A02-C5: primary literature reports compounds/ambiguity (nondecisive)
    {
        "claim_id": "A02-C5",
        "source_name": "crossref_dhx8_exposure.json",
        "locator": "message.abstract",
        "excerpt": "CCT392916/MSC-2643",
        "directness": "INDIRECT",
        "stance": "INSUFFICIENT",
        "interpretation": (
            "Accessible abstract names DHX8 inhibitor lead 54 (CCT392916/"
            "MSC-2643) only; it does not name compounds 15/26 or mention site "
            "ambiguity."
        ),
    },
    {
        "claim_id": "A02-C5",
        "source_name": "acs_dhx8_landing.html",
        "locator": "HTTP 403 response body",
        "excerpt": "Just a moment...",
        "directness": "NONE",
        "stance": "ACCESS_BARRIER",
        "interpretation": (
            "Primary article text inaccessible (HTTP 403); no explicit "
            "compound-15/26 assignment or ambiguity statement verified."
        ),
    },
    {
        "claim_id": "A02-C5",
        "source_name": "europepmc_refetch_43146875.json",
        "locator": "resultList.result[0] (isOpenAccess/inEPMC/hasPDF)",
        "excerpt": '"isOpenAccess":"N","inEPMC":"N","inPMC":"N"',
        "directness": "NONE",
        "stance": "ACCESS_BARRIER",
        "interpretation": (
            "Europe PMC confirms no open-access full text (subscription only)."
        ),
    },
    # M56_N01 / N01-C1: identities and ligand CCD mapping
    {
        "claim_id": "N01-C1",
        "source_name": "rcsb_entry_36EO.json",
        "locator": "struct.title",
        "excerpt": "Structure of KRAS G12V bound to GNE-6226",
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "Official RCSB entry title identifies 36EO as KRAS G12V bound to "
            "GNE-6226."
        ),
    },
    {
        "claim_id": "N01-C1",
        "source_name": "rcsb_36EO.cif.gz",
        "locator": "_pdbx_nonpoly_scheme chain A ligand row",
        "excerpt": "K  6 A1DNN 1   210 1   A1DNN LIG A .",
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "36EO mmCIF deposits A1DNN as the only novel non-solvent ligand on "
            "chain A beside GDP, Mg, MLI and EDO."
        ),
    },
    {
        "claim_id": "N01-C1",
        "source_name": "rcsb_chemcomp_A1DNN.json",
        "locator": "chem_comp.formula / name / synonyms",
        "excerpt": "C32 H32 Cl F5 N8 O2",
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "A1DNN official CCD formula and systematic name; no 'GNE-6226' "
            "synonym is deposited, so title-to-CCD mapping is single-step "
            "inference."
        ),
    },
    {
        "claim_id": "N01-C1",
        "source_name": "rcsb_entry_12FO.json",
        "locator": "struct.title",
        "excerpt": (
            "Crystal structure of human KRAS G12V in complex with GMPPCP and "
            "AMG 410"
        ),
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "Official RCSB entry title identifies 12FO as KRAS G12V with "
            "GMPPCP and AMG 410."
        ),
    },
    {
        "claim_id": "N01-C1",
        "source_name": "rcsb_12FO.cif.gz",
        "locator": "_pdbx_nonpoly_scheme chain A GCP row",
        "excerpt": "C 3 GCP   1  302 501 GCP   GCP A .",
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "12FO mmCIF deposits GCP on chain A together with A1DI4, Mg and "
            "SO4."
        ),
    },
    {
        "claim_id": "N01-C1",
        "source_name": "rcsb_chemcomp_GCP.json",
        "locator": "chem_comp.name / synonyms",
        "excerpt": "5'-Guanylylmethylenediphosphonate",
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "GCP official CCD names/synonyms include guanosine beta,gamma-"
            "methylene triphosphate and GppCp; GMPPCP->GCP mapping is "
            "single-step inference from the 12FO title and ligand list."
        ),
    },
    {
        "claim_id": "N01-C1",
        "source_name": "rcsb_chemcomp_A1DI4.json",
        "locator": "rcsb_chem_comp_synonyms",
        "excerpt": "AMG 410",
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "CCD A1DI4 synonym list explicitly contains 'AMG 410', confirming "
            "the co-bound ligand identity."
        ),
    },
    # M56_N01 / N01-C2: A1DNN/GNE-6226 pocket
    {
        "claim_id": "N01-C2",
        "source_name": "acs_gne6226_landing.html",
        "locator": "HTTP 403 response body",
        "excerpt": "Just a moment...",
        "directness": "NONE",
        "stance": "ACCESS_BARRIER",
        "interpretation": (
            "ACS landing page for GNE-6226 article returned HTTP 403 "
            "Cloudflare challenge page; no site/residue detail obtained."
        ),
    },
    {
        "claim_id": "N01-C2",
        "source_name": "crossref_gne6226.json",
        "locator": "message.abstract",
        "excerpt": (
            "conserved residues within the switch-II pocket while avoiding "
            "steric clashes with KRAS mutants"
        ),
        "directness": "INDIRECT",
        "stance": "INSUFFICIENT",
        "interpretation": (
            "Publisher-deposited abstract is abstract-only: it says the "
            "aminopyridine headgroup engages conserved switch-II residues but "
            "gives no exact residue table/site annotation; cannot support a "
            "decisive claim."
        ),
    },
    {
        "claim_id": "N01-C2",
        "source_name": "europepmc_refetch_43125370.json",
        "locator": "resultList.result[0] (isOpenAccess/inEPMC/hasPDF)",
        "excerpt": '"isOpenAccess":"N","inEPMC":"N","inPMC":"N"',
        "directness": "NONE",
        "stance": "ACCESS_BARRIER",
        "interpretation": (
            "Europe PMC confirms subscription-only access, no PMC full text."
        ),
    },
    # M56_N01 / N01-C3: GCP guanine-nucleotide pocket and relation to A1DNN
    {
        "claim_id": "N01-C3",
        "source_name": "aacr_amg410_landing.html",
        "locator": "HTTP 403 response body",
        "excerpt": "Just a moment...",
        "directness": "NONE",
        "stance": "ACCESS_BARRIER",
        "interpretation": (
            "AACR landing page for AMG 410 article returned HTTP 403 "
            "Cloudflare challenge page; no article detail obtained."
        ),
    },
    {
        "claim_id": "N01-C3",
        "source_name": "doi_amg410_resolve.html",
        "locator": "HTTP 403 response body (redirected to AACR)",
        "excerpt": "Just a moment...",
        "directness": "NONE",
        "stance": "ACCESS_BARRIER",
        "interpretation": (
            "DOI resolver redirected to AACR landing page and returned HTTP "
            "403 Cloudflare challenge page; no article content obtained."
        ),
    },
    {
        "claim_id": "N01-C3",
        "source_name": "crossref_amg410.json",
        "locator": "message.abstract",
        "excerpt": (
            "AMG 410 bound to both the guanosine diphosphate (OFF) and "
            "guanosine triphosphate (ON) forms of KRAS"
        ),
        "directness": "INDIRECT",
        "stance": "INSUFFICIENT",
        "interpretation": (
            "Abstract states GDP(OFF)/GTP(ON) binding and pan-KRAS selectivity "
            "but is abstract-only and does not define the GCP pocket or its "
            "relationship to the A1DNN site."
        ),
    },
    {
        "claim_id": "N01-C3",
        "source_name": "europepmc_refetch_43109609.json",
        "locator": "resultList.result[0] (isOpenAccess/inEPMC/hasPDF)",
        "excerpt": '"isOpenAccess":"N","inEPMC":"N","inPMC":"N"',
        "directness": "NONE",
        "stance": "ACCESS_BARRIER",
        "interpretation": (
            "Europe PMC confirms subscription-only access, no PMC full text."
        ),
    },
    # M56_N01 / N01-C4: distinct/non-overlapping ligand sites
    {
        "claim_id": "N01-C4",
        "source_name": "acs_gne6226_landing.html",
        "locator": "HTTP 403 response body",
        "excerpt": "Just a moment...",
        "directness": "NONE",
        "stance": "ACCESS_BARRIER",
        "interpretation": (
            "GNE-6226 article full text was inaccessible (HTTP 403); no "
            "independent A1DNN/GCP site non-overlap statement verified."
        ),
    },
    {
        "claim_id": "N01-C4",
        "source_name": "aacr_amg410_landing.html",
        "locator": "HTTP 403 response body",
        "excerpt": "Just a moment...",
        "directness": "NONE",
        "stance": "ACCESS_BARRIER",
        "interpretation": (
            "AMG 410 article full text was inaccessible (HTTP 403); no "
            "independent site non-overlap statement verified."
        ),
    },
    {
        "claim_id": "N01-C4",
        "source_name": "crossref_gne6226.json",
        "locator": "message.abstract",
        "excerpt": "switch-II pocket",
        "directness": "INDIRECT",
        "stance": "INSUFFICIENT",
        "interpretation": (
            "Abstract-only mention of switch-II pocket for GNE-6226 does not "
            "compare with GCP or establish non-overlap; not decisive."
        ),
    },
    {
        "claim_id": "N01-C4",
        "source_name": "crossref_amg410.json",
        "locator": "message.abstract",
        "excerpt": "guanosine triphosphate (ON) forms of KRAS",
        "directness": "INDIRECT",
        "stance": "INSUFFICIENT",
        "interpretation": (
            "Abstract-only mention of GTP-bound KRAS state does not identify "
            "GCP pocket residues or establish non-overlap with A1DNN; not "
            "decisive."
        ),
    },
    # M56_N01 / N01-C5: chain/ligand role mapping and co-bound inventory
    {
        "claim_id": "N01-C5",
        "source_name": "rcsb_36EO.cif.gz",
        "locator": "_pdbx_nonpoly_scheme chain A ligand row (A1DNN)",
        "excerpt": "K  6 A1DNN 1   210 1   A1DNN LIG A .",
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "36EO chain A has exactly one A1DNN copy (auth seq 210/lig); "
            "single protein chain A in the asymmetric unit."
        ),
    },
    {
        "claim_id": "N01-C5",
        "source_name": "rcsb_36EO.cif.gz",
        "locator": "_pdbx_nonpoly_scheme chain A ligand row (GDP)",
        "excerpt": "I  4 GDP   1   208 257 GDP   GDP A .",
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "36EO chain A co-binds one GDP molecule with A1DNN and Mg."
        ),
    },
    {
        "claim_id": "N01-C5",
        "source_name": "rcsb_36EO.cif.gz",
        "locator": "_pdbx_nonpoly_scheme chain A ligand row (MG)",
        "excerpt": "J  5 MG    1   209 258 MG    MG  A .",
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "36EO chain A co-binds one Mg ion; MLI/EDO are solvent/other "
            "non-target ligands recorded in the same snapshot."
        ),
    },
    {
        "claim_id": "N01-C5",
        "source_name": "rcsb_12FO.cif.gz",
        "locator": "_pdbx_nonpoly_scheme chain A ligand row (GCP)",
        "excerpt": "C 3 GCP   1  302 501 GCP   GCP A .",
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "12FO chain A reference ligand GCP is deposited once alongside "
            "A1DI4, Mg and SO4; single protein chain A."
        ),
    },
    {
        "claim_id": "N01-C5",
        "source_name": "rcsb_12FO.cif.gz",
        "locator": "_pdbx_nonpoly_scheme chain A ligand row (A1DI4)",
        "excerpt": "D 4 A1DI4 1  303 701 A1DI4 UNL A .",
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "12FO chain A co-binds one A1DI4 (AMG 410) copy; its role is "
            "distinct from the selected GCP reference comparison and recorded "
            "explicitly."
        ),
    },
    {
        "claim_id": "N01-C5",
        "source_name": "rcsb_12FO.cif.gz",
        "locator": "_pdbx_nonpoly_scheme chain A ligand row (SO4)",
        "excerpt": "E 5 SO4   1  304 1   SO4   SO4 A .",
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "12FO chain A co-binds two SO4 ions (rows E/F), recorded in the "
            "PDB ligand inventory."
        ),
    },
    {
        "claim_id": "N01-C5",
        "source_name": "rcsb_12FO.cif.gz",
        "locator": "_pdbx_nonpoly_scheme chain A ligand row (MG)",
        "excerpt": "B 2 MG    1  301 301 MG    MG  A .",
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": "12FO chain A co-binds one Mg ion with GCP.",
    },
    {
        "claim_id": "N01-C5",
        "source_name": "rcsb_chemcomp_A1DI4.json",
        "locator": "rcsb_chem_comp_synonyms",
        "excerpt": "AMG 410",
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "CCD A1DI4 synonym 'AMG 410' resolves the co-bound ligand role "
            "explicitly."
        ),
    },
    # M56_N01 / N01-C6: primary literature biological roles (nondecisive)
    {
        "claim_id": "N01-C6",
        "source_name": "crossref_gne6226.json",
        "locator": "message.abstract",
        "excerpt": "GNE-6226, a pan-KRAS inhibitor",
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "Publisher-deposited abstract directly describes GNE-6226 as a "
            "potent pan-KRAS inhibitor with a switch-II-pocket aminopyridine "
            "pharmacophore; abstract-only and nondecisive for site claims."
        ),
    },
    {
        "claim_id": "N01-C6",
        "source_name": "crossref_amg410.json",
        "locator": "message.abstract",
        "excerpt": (
            "AMG 410, an orally bioavailable, reversible pan-KRAS inhibitor"
        ),
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "Publisher-deposited abstract directly describes AMG 410 as an "
            "orally bioavailable reversible pan-KRAS inhibitor; abstract-only "
            "and nondecisive for site claims."
        ),
    },
    {
        "claim_id": "N01-C6",
        "source_name": "crossref_amg410.json",
        "locator": "message.abstract",
        "excerpt": (
            "guanosine diphosphate (OFF) and guanosine triphosphate (ON) "
            "forms of KRAS"
        ),
        "directness": "DIRECT_EXACT",
        "stance": "SUPPORTING",
        "interpretation": (
            "Abstract reports binding to GDP(OFF) and GTP(ON) KRAS forms; "
            "consistency with the GCP-bound comparison is one explicit "
            "inference because the abstract does not directly compare GCP."
        ),
    },
)


CLAIM_OUTCOMES: dict[str, dict[str, str]] = {
    "A02-C1": {
        "claim_status": "SUPPORTED_INFERRED",
        "directness": "INFERRED_SINGLE_STEP",
        "inference_steps": (
            "Step 1: official PDB title 33GZ names human DHX8 with compound 15 "
            "and ADP, while the 33GZ mmCIF lists A1KNR as the only novel "
            "non-polymer organic ligand besides ADP/solvents. Step 2: official "
            "CCD A1KNR gives its systematic name/formula and has no 'compound "
            "15' synonym, so compound 15 maps to A1KNR as one explicit "
            "inference. Step 3: analogously 33HA title names compound 26 and "
            "its mmCIF lists A1KNS; CCD A1KNS has no 'compound 26' synonym, so "
            "compound 26 maps to A1KNS as one explicit inference. Both proteins "
            "are human DHX8; both ligand CCD identities are unambiguous."
        ),
        "unresolved_reason": "",
    },
    "A02-C2": {
        "claim_status": "INACCESSIBLE_RECORDED",
        "directness": "NONE",
        "inference_steps": "",
        "unresolved_reason": (
            "Primary DHX8 article full text/PDF and ACS OA URL returned HTTP "
            "403; Europe PMC reports subscription-only with no PMCID/full text. "
            "Official PDB entry/CIF snapshots contain no _struct_site pocket "
            "annotation, and absence of site annotation is not proof of any "
            "site assignment. Accessible abstract is nondecisive, so actual "
            "binding-site details for compounds 15/26 remain unverified."
        ),
    },
    "A02-C3": {
        "claim_status": "INACCESSIBLE_RECORDED",
        "directness": "NONE",
        "inference_steps": "",
        "unresolved_reason": (
            "Independent ambiguity/assignment evidence requires the primary "
            "DHX8 article or a primary site annotation; ACS/PDF pages returned "
            "HTTP 403 and no full text was available in Europe PMC/PMC. The "
            "abstract mentions only lead 54 and cannot establish or refute "
            "multi-site ambiguity for compounds 15/26."
        ),
    },
    "A02-C4": {
        "claim_status": "INSUFFICIENT_EVIDENCE",
        "directness": "DIRECT_EXACT",
        "inference_steps": "",
        "unresolved_reason": (
            "Official PDB records directly show four DHX8 chains A-D, one "
            "A1KNR/A1KNS plus ADP copy mapped to each chain, and four "
            "author-defined monomeric assemblies (oper_expression 1), but they "
            "do not establish whether the four crystallographic copies are "
            "functionally equivalent sites or distinct functional sites; "
            "primary full text is inaccessible (HTTP 403)."
        ),
    },
    "A02-C5": {
        "claim_status": "INSUFFICIENT_EVIDENCE",
        "directness": "INDIRECT",
        "inference_steps": "",
        "unresolved_reason": (
            "Accessible publisher-deposited abstract describes DHX8 biaryl "
            "inhibitors and lead 54 CCT392916/MSC-2643 but does not name "
            "compounds 15/26 or state site ambiguity; primary full text was "
            "inaccessible (HTTP 403) and no equivalent open full text was found."
        ),
    },
    "N01-C1": {
        "claim_status": "SUPPORTED_INFERRED",
        "directness": "INFERRED_SINGLE_STEP",
        "inference_steps": (
            "Step 1: official PDB entry title 36EO identifies KRAS G12V bound "
            "to GNE-6226; its mmCIF lists A1DNN as the only novel non-solvent "
            "non-polymer ligand on chain A, and CCD A1DNN has no 'GNE-6226' "
            "synonym, yielding the explicit GNE-6226->A1DNN inference. Step 2: "
            "12FO title identifies KRAS G12V with GMPPCP and AMG 410; its "
            "mmCIF lists GCP and A1DI4, CCD A1DI4 explicitly synonyms AMG 410, "
            "and CCD GCP names/synonyms (GppCp; beta,gamma-methylene GTP) "
            "yield the explicit GMPPCP->GCP inference. Both proteins are KRAS "
            "G12V (12FO also C118A construct) and both selected ligand CCD "
            "identities are unambiguous."
        ),
        "unresolved_reason": "",
    },
    "N01-C2": {
        "claim_status": "INACCESSIBLE_RECORDED",
        "directness": "NONE",
        "inference_steps": "",
        "unresolved_reason": (
            "Target ACS article landing page returned HTTP 403; Europe PMC "
            "reports subscription-only with no full text/PMCID. The Crossref "
            "publisher abstract mentions the switch-II pocket but is "
            "abstract-only and provides no exact A1DNN/GNE-6226 residue-level "
            "site annotation; no official _struct_site annotation exists in "
            "36EO. Decisive pocket/residue claim remains unverified."
        ),
    },
    "N01-C3": {
        "claim_status": "INACCESSIBLE_RECORDED",
        "directness": "NONE",
        "inference_steps": "",
        "unresolved_reason": (
            "AACR landing page and DOI resolver returned HTTP 403; Europe PMC "
            "reports subscription-only with no full text/PMCID. The Crossref "
            "publisher abstract states GDP(OFF)/GTP(ON) binding but is "
            "abstract-only and does not establish the GCP pocket residues or "
            "the relationship to A1DNN; no official _struct_site annotation "
            "exists in 12FO. Decisive claim remains unverified."
        ),
    },
    "N01-C4": {
        "claim_status": "INACCESSIBLE_RECORDED",
        "directness": "NONE",
        "inference_steps": "",
        "unresolved_reason": (
            "AACR and ACS target-article pages returned HTTP 403 with "
            "subscription-only/no-PMC metadata; accessible publisher abstracts "
            "mention switch-II and GDP/GTP binding but are abstract-only and do "
            "not provide an independent direct non-overlap statement for "
            "A1DNN versus GCP. Own geometry recomputation is forbidden by the "
            "frozen protocol; decisive claim remains unverified."
        ),
    },
    "N01-C5": {
        "claim_status": "SUPPORTED_DIRECT",
        "directness": "DIRECT_EXACT",
        "inference_steps": "",
        "unresolved_reason": "",
    },
    "N01-C6": {
        "claim_status": "SUPPORTED_INFERRED",
        "directness": "INFERRED_SINGLE_STEP",
        "inference_steps": (
            "Step 1: publisher-deposited abstracts directly report GNE-6226 as "
            "a pan-KRAS inhibitor and AMG 410 as an orally bioavailable "
            "reversible pan-KRAS inhibitor binding GDP(OFF) and GTP(ON) forms "
            "of KRAS. Step 2: 12FO contains GCP (guanosine beta,gamma-methylene "
            "triphosphate, a nonhydrolyzable GTP analog) as the reference "
            "ligand, so AMG 410's reported GTP-bound binding is consistent "
            "with the GCP-bound comparison; this comparison is a single-step "
            "inference and the abstracts are nondecisive for exact site claims."
        ),
        "unresolved_reason": "",
    },
}


def _resolve_claim_pair(protocol: Mapping[str, Any]) -> dict[str, tuple[str, Mapping[str, Any]]]:
    mapping: dict[str, tuple[str, Mapping[str, Any]]] = {}
    for pair_id, pair_block in protocol["claim_matrix"].items():
        for claim in pair_block["claims"]:
            claim_id = claim["claim_id"]
            if claim_id in mapping:
                raise AuditError(f"duplicate claim_id in protocol: {claim_id}")
            mapping[claim_id] = (pair_id, claim)
    return mapping


def build_evidence_items(source_rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    by_name = {row["source_name"]: row for row in source_rows}
    claim_map = {claim_id: outcome for claim_id, outcome in CLAIM_OUTCOMES.items()}
    items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, spec in enumerate(EVIDENCE_SPECS, start=1):
        claim_id = spec["claim_id"]
        if claim_id not in claim_map:
            raise AuditError(f"evidence references unknown claim: {claim_id}")
        source = by_name.get(spec["source_name"])
        if source is None:
            raise AuditError(f"evidence references unknown source: {spec['source_name']}")
        if spec["directness"] not in DIRECTNESS_VALUES:
            raise AuditError(f"invalid directness for {claim_id}: {spec['directness']}")
        if spec["stance"] not in STANCE_VALUES:
            raise AuditError(f"invalid stance for {claim_id}: {spec['stance']}")
        evidence_id = f"EV-{index:03d}"
        if evidence_id in seen_ids:
            raise AuditError(f"duplicate evidence_id: {evidence_id}")
        seen_ids.add(evidence_id)
        excerpt = spec["excerpt"].strip()
        if not excerpt:
            raise AuditError(f"empty excerpt in {evidence_id}")
        eligible_source = bool(source["can_be_decisive"])
        eligible_directness = spec["directness"] in (
            "DIRECT_EXACT",
            "DIRECT_PROTEIN_LIGAND",
            "INFERRED_SINGLE_STEP",
        )
        decisive_support_allowed = bool(
            eligible_source
            and eligible_directness
            and spec["stance"] in ("SUPPORTING", "CONFLICTING")
        )
        support_status = {
            "SUPPORTING": "SUPPORTS",
            "CONFLICTING": "CONFLICTS",
            "ACCESS_BARRIER": "INACCESSIBLE",
            "CONTEXT_ONLY": "CONTEXT_ONLY",
            "INSUFFICIENT": "INSUFFICIENT",
        }[spec["stance"]]
        items.append(
            {
                "evidence_id": evidence_id,
                "claim_id": claim_id,
                "pair_id": "",  # filled by caller using protocol
                "source_id": source["source_id"],
                "source_name": source["source_name"],
                "public_identifier": source["public_identifier"],
                "requested_url": source["requested_url"],
                "final_url": source["final_url"],
                "http_status": source["http_status"],
                "retrieved_at_utc": source["retrieved_at_utc"],
                "access_level": source["access_level"],
                "source_class": source["source_class"],
                "source_sha256": source["sha256"],
                "source_bytes": source["bytes"],
                "locator": spec["locator"],
                "excerpt": excerpt,
                "excerpt_sha256": sha256_bytes(excerpt.encode("utf-8")),
                "directness": spec["directness"],
                "stance": spec["stance"],
                "support_status": support_status,
                "decisive_support_allowed": decisive_support_allowed,
                "interpretation": spec["interpretation"],
            }
        )
    missing = set(claim_map) - {item["claim_id"] for item in items}
    if missing:
        raise AuditError(f"claims without evidence items: {sorted(missing)}")
    return items


def _join_ids(values: Iterable[str]) -> str:
    return ";".join(sorted(set(values)))


def build_claim_rows(
    protocol: Mapping[str, Any], evidence_items: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    mapping = _resolve_claim_pair(protocol)
    expected_outcomes = set(CLAIM_OUTCOMES)
    if expected_outcomes != set(mapping):
        raise AuditError(
            "CLAIM_OUTCOMES do not match protocol claims: "
            f"missing={sorted(set(mapping) - expected_outcomes)}, "
            f"extra={sorted(expected_outcomes - set(mapping))}"
        )
    claims_by_pair: dict[str, list[str]] = {}
    for pair_id, pair_block in protocol["claim_matrix"].items():
        claims_by_pair[pair_id] = [c["claim_id"] for c in pair_block["claims"]]
    rows: list[dict[str, Any]] = []
    for pair_id in EXPECTED_PAIR_IDS:
        if pair_id not in claims_by_pair:
            raise AuditError(f"protocol missing audited pair: {pair_id}")
        for claim_id in claims_by_pair[pair_id]:
            pair_id_from_map, claim = mapping[claim_id]
            if pair_id_from_map != pair_id:
                raise AuditError(f"pair mismatch for {claim_id}")
            outcome = CLAIM_OUTCOMES[claim_id]
            items = [
                item for item in evidence_items if item["claim_id"] == claim_id
            ]
            if not items:
                raise AuditError(f"no evidence items for {claim_id}")
            status = outcome["claim_status"]
            if status not in ALLOWED_CLAIM_STATUSES:
                raise AuditError(f"invalid claim status {status} for {claim_id}")
            directness = outcome["directness"]
            if directness not in DIRECTNESS_VALUES:
                raise AuditError(f"invalid directness {directness} for {claim_id}")
            decisive = bool(claim["decisive"])
            if status.startswith("SUPPORTED_"):
                supporting_items = [i for i in items if i["stance"] == "SUPPORTING"]
                if not supporting_items:
                    raise AuditError(f"supported claim lacks supporting evidence: {claim_id}")
                if decisive and not any(
                    i["decisive_support_allowed"] for i in supporting_items
                ):
                    raise AuditError(
                        f"decisive supported claim lacks eligible evidence: {claim_id}"
                    )
                if status == "SUPPORTED_DIRECT" and directness not in (
                    "DIRECT_EXACT",
                    "DIRECT_PROTEIN_LIGAND",
                ):
                    raise AuditError(f"SUPPORTED_DIRECT wrong directness: {claim_id}")
                if directness == "INFERRED_SINGLE_STEP" and not outcome["inference_steps"]:
                    raise AuditError(f"supported inferred claim lacks inference: {claim_id}")
                supporting_ids = _join_ids(
                    [i["source_id"] for i in supporting_items]
                ).split(";")
                supporting_ids = [x for x in supporting_ids if x]
                conflicting_ids = []
            elif status == "INACCESSIBLE_RECORDED":
                if not any(i["stance"] == "ACCESS_BARRIER" for i in items):
                    raise AuditError(
                        f"INACCESSIBLE_RECORDED claim lacks access barrier: {claim_id}"
                    )
                if outcome["unresolved_reason"].strip() == "":
                    raise AuditError(f"inaccessible claim lacks reason: {claim_id}")
                supporting_ids = []
                conflicting_ids = []
            elif status == "INSUFFICIENT_EVIDENCE":
                if not outcome["unresolved_reason"].strip():
                    raise AuditError(f"insufficient claim lacks reason: {claim_id}")
                supporting_ids = []
                conflicting_ids = []
            elif status == "CONFLICTING_EVIDENCE":
                conflicting_ids = sorted(
                    {
                        i["source_id"]
                        for i in items
                        if i["stance"] == "CONFLICTING"
                    }
                )
                if not conflicting_ids:
                    raise AuditError(f"conflicting claim lacks conflicting source: {claim_id}")
                supporting_ids = sorted(
                    {
                        i["source_id"]
                        for i in items
                        if i["stance"] == "SUPPORTING"
                    }
                )
            else:  # NOT_APPLICABLE
                if not outcome["unresolved_reason"].strip():
                    raise AuditError(f"NOT_APPLICABLE claim lacks reason: {claim_id}")
                supporting_ids = []
                conflicting_ids = []
            attempted_ids = sorted({i["source_id"] for i in items})
            locators = [
                f"{i['source_id']}:{i['source_name']}#{i['locator']}" for i in items
            ]
            rows.append(
                {
                    "claim_id": claim_id,
                    "pair_id": pair_id,
                    "claim": claim["claim"],
                    "decisive": decisive,
                    "claim_status": status,
                    "directness": directness,
                    "supporting_source_ids": supporting_ids,
                    "conflicting_source_ids": conflicting_ids,
                    "evidence_locators": locators,
                    "inference_steps": outcome["inference_steps"],
                    "unresolved_reason": outcome["unresolved_reason"],
                    "attempted_source_ids": attempted_ids,
                    "evidence_ids": [i["evidence_id"] for i in items],
                }
            )
    if len(rows) != EXPECTED_CLAIM_COUNT:
        raise AuditError(
            f"claim row count {len(rows)} != expected {EXPECTED_CLAIM_COUNT}"
        )
    decisive_count = sum(1 for row in rows if row["decisive"])
    if decisive_count != EXPECTED_DECISIVE_CLAIM_COUNT:
        raise AuditError(
            f"decisive claim count {decisive_count} != expected "
            f"{EXPECTED_DECISIVE_CLAIM_COUNT}"
        )
    return rows


def derive_pair_verdict(
    pair_id: str,
    claim_rows: Sequence[Mapping[str, Any]],
    protocol: Mapping[str, Any],
    evidence_items: Sequence[Mapping[str, Any]] | None = None,
) -> str:
    """Derive pair verdict from decisive claim statuses per protocol rules."""
    decisive = [
        row
        for row in claim_rows
        if row["pair_id"] == pair_id and bool(row["decisive"])
    ]
    if not decisive:
        raise AuditError(f"no decisive claims for pair {pair_id}")
    for row in decisive:
        if row["claim_status"] not in ALLOWED_CLAIM_STATUSES:
            raise AuditError(f"unknown status {row['claim_status']} in {row['claim_id']}")
    if len(decisive) != sum(
        1
        for pair_block in (protocol["claim_matrix"].get(pair_id, {}),)
        for claim in pair_block.get("claims", [])
        if claim.get("decisive")
    ):
        raise AuditError(f"decisive claim denominator mismatch for {pair_id}")
    if any(
        row["claim_status"] in ("INSUFFICIENT_EVIDENCE", "INACCESSIBLE_RECORDED", "NOT_APPLICABLE")
        for row in decisive
    ):
        return "INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN"
    conflicting = [row for row in decisive if row["claim_status"] == "CONFLICTING_EVIDENCE"]
    if conflicting:
        if evidence_items is None:
            return "CONFLICTING_EXTERNAL_EVIDENCE_UNKNOWN"
        direct_contradictions: list[str] = []
        for row in conflicting:
            items = [e for e in evidence_items if e["claim_id"] == row["claim_id"]]
            direct_support = any(
                e["stance"] == "SUPPORTING" and bool(e["decisive_support_allowed"])
                for e in items
            )
            direct_conflict = any(
                e["stance"] == "CONFLICTING" and bool(e["decisive_support_allowed"])
                for e in items
            )
            if direct_conflict and not direct_support:
                direct_contradictions.append(row["claim_id"])
            else:
                return "CONFLICTING_EXTERNAL_EVIDENCE_UNKNOWN"
        if len(direct_contradictions) == len(conflicting):
            return "EXPECTED_LABEL_CONTRADICTED_BY_EXTERNAL_EVIDENCE"
        return "CONFLICTING_EXTERNAL_EVIDENCE_UNKNOWN"
    if all(row["claim_status"] in ("SUPPORTED_DIRECT", "SUPPORTED_INFERRED") for row in decisive):
        return "EXPECTED_LABEL_SUPPORTED_BY_EXTERNAL_EVIDENCE"
    raise AuditError(f"unhandled decisive status combination for pair {pair_id}")


def build_pair_rows(
    protocol: Mapping[str, Any],
    claim_rows: Sequence[Mapping[str, Any]],
    evidence_items: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for pair_id in EXPECTED_PAIR_IDS:
        block = protocol["claim_matrix"].get(pair_id)
        if block is None:
            raise AuditError(f"protocol missing expected pair {pair_id}")
        pair_claims = [r for r in claim_rows if r["pair_id"] == pair_id]
        expected_label = block["expected_primary_label"]
        verdict = derive_pair_verdict(pair_id, claim_rows, protocol, evidence_items)
        if verdict not in ALLOWED_PAIR_VERDICTS:
            raise AuditError(f"invalid derived pair verdict {verdict}")
        decisive_map = {
            row["claim_id"]: row["claim_status"]
            for row in pair_claims
            if bool(row["decisive"])
        }
        nondecisive_map = {
            row["claim_id"]: row["claim_status"]
            for row in pair_claims
            if not bool(row["decisive"])
        }
        unresolved = [
            row["claim_id"]
            for row in pair_claims
            if row["claim_status"]
            not in ("SUPPORTED_DIRECT", "SUPPORTED_INFERRED", "NOT_APPLICABLE")
        ]
        source_ids = sorted(
            {
                source_id
                for row in pair_claims
                for source_id in (
                    list(row["supporting_source_ids"])
                    + list(row["conflicting_source_ids"])
                    + list(row["attempted_source_ids"])
                )
            }
        )
        results.append(
            {
                "pair_id": pair_id,
                "query_pdb": block["query_pdb"],
                "reference_pdb": block["reference_pdb"],
                "query_ligand_ccd": block["query_ligand_ccd"],
                "reference_ligand_ccd": block["reference_ligand_ccd"],
                "expected_label": expected_label,
                "pair_verdict": verdict,
                "decisive_claim_statuses": decisive_map,
                "nondecisive_claim_statuses": nondecisive_map,
                "unresolved_claims": unresolved,
                "source_ids": source_ids,
                "claim_ids": [row["claim_id"] for row in pair_claims],
                "frozen_label_preserved": True,
                "proposed_label_change": None,
            }
        )
    return results


def _load_protocol_and_verify(
    evidence_dir: Path, m56_dir: Path = M56_EVIDENCE_DIR
) -> dict[str, Any]:
    """Validate frozen protocol and frozen M56 inputs; fail closed on mismatch."""
    for name, expected in PROTOCOL_FILES_SHA256.items():
        path = evidence_dir / name
        if not path.is_file():
            raise AuditError(f"frozen protocol file missing: {path}")
        actual = sha256_file(path)
        if actual != expected:
            raise AuditError(
                f"frozen protocol hash mismatch for {name}: {actual} != {expected}"
            )
    protocol = _read_json(evidence_dir / "evidence_eligibility_protocol.json")
    if not isinstance(protocol, dict):
        raise AuditError("protocol JSON must be an object")
    expected_header = {
        "schema_id": PROTOCOL_SCHEMA_ID,
        "stage": STAGE,
        "worker": WORKER,
        "task_id": TASK_ID,
        "branch": BRANCH,
        "start_head": START_HEAD,
        "protocol_frozen_at_utc": PROTOCOL_FROZEN_AT_UTC,
        "preregistration_status": "FROZEN_BEFORE_EXTERNAL_EVIDENCE_RETRIEVAL",
    }
    for key, expected in expected_header.items():
        if protocol.get(key) != expected:
            raise AuditError(
                f"protocol field {key} mismatch: {protocol.get(key)!r} != {expected!r}"
            )
    scope = protocol.get("scope")
    if not isinstance(scope, dict):
        raise AuditError("protocol missing scope")
    preserved = scope.get("frozen_panel_preserved", {})
    if preserved.get("pairs") != EXPECTED_PAIR_COUNT or preserved.get("positions") != EXPECTED_POSITION_COUNT:
        raise AuditError("frozen panel denominator mismatch in protocol")
    if preserved.get("official_k") != OFFICIAL_K:
        raise AuditError("frozen K=101 invariant mismatch")
    for gate_key in ("g4_status", "g6_status", "r41_status"):
        if preserved.get(gate_key) != "BLOCKED":
            raise AuditError(f"frozen {gate_key} must remain BLOCKED")
    if tuple(preserved.get("audited_pairs", [])) != EXPECTED_PAIR_IDS:
        raise AuditError("protocol audited pairs mismatch")
    frozen = scope.get("frozen_inputs", {})
    if frozen.get("files_sha256") != FROZEN_M56_FILES_SHA256:
        raise AuditError("protocol frozen M56 file hashes mismatch")
    if frozen.get("m56_preregistration_commit") != M56_PREREGISTRATION_COMMIT:
        raise AuditError("frozen M56 preregistration commit mismatch")
    if frozen.get("m56_submission_commit") != M56_SUBMISSION_COMMIT:
        raise AuditError("frozen M56 submission commit mismatch")
    if frozen.get("prior_w3_commit") != PRIOR_W3_COMMIT:
        raise AuditError("frozen prior W3 commit mismatch")
    for name, expected in FROZEN_M56_FILES_SHA256.items():
        path = m56_dir / name
        if not path.is_file():
            raise AuditError(f"frozen M56 evidence file missing: {path}")
        actual = sha256_file(path)
        if actual != expected:
            raise AuditError(
                f"frozen M56 hash mismatch for {name}: {actual} != {expected}"
            )
    pair_rows = _read_tsv(m56_dir / "pair_results.tsv")
    if len(pair_rows) != EXPECTED_PAIR_COUNT:
        raise AuditError(
            f"frozen M56 pair_results.tsv has {len(pair_rows)} rows, expected 8"
        )
    if {row.get("pair_id") for row in pair_rows} != set(preserved.get("pair_ids", [])):
        raise AuditError("frozen M56 pair ids differ from protocol pair ids")
    ledger_rows = _read_tsv(m56_dir / "all_position_ledger.tsv")
    if len(ledger_rows) != EXPECTED_POSITION_COUNT:
        raise AuditError(
            f"frozen M56 all_position_ledger.tsv has {len(ledger_rows)} rows, expected 88"
        )
    by_pair = {row["pair_id"]: row for row in pair_rows}
    claim_matrix = protocol.get("claim_matrix")
    if not isinstance(claim_matrix, dict) or set(claim_matrix) != set(EXPECTED_PAIR_IDS):
        raise AuditError("protocol claim matrix pair set mismatch")
    claim_total = 0
    decisive_total = 0
    for pair_id in EXPECTED_PAIR_IDS:
        block = claim_matrix[pair_id]
        frozen_pair = by_pair.get(pair_id)
        if frozen_pair is None:
            raise AuditError(f"frozen M56 pair missing: {pair_id}")
        required_fields = {
            "expected_primary_label": "expected_primary_call",
            "query_pdb": "query_pdb",
            "reference_pdb": "reference_pdb",
            "query_ligand_ccd": "query_target_ligand_ccd",
            "reference_ligand_ccd": "reference_target_ligand_ccd",
        }
        for proto_key, frozen_key in required_fields.items():
            if block.get(proto_key) != frozen_pair.get(frozen_key):
                raise AuditError(
                    f"frozen M56 {pair_id} {frozen_key} mismatch with protocol"
                )
        if block.get("expected_primary_label") != preserved["expected_primary_call"][pair_id]:
            raise AuditError(f"frozen expected label mismatch for {pair_id}")
        claims = block.get("claims", [])
        if not isinstance(claims, list) or not claims:
            raise AuditError(f"protocol has no claims for {pair_id}")
        for claim in claims:
            if not isinstance(claim, dict) or "claim_id" not in claim:
                raise AuditError(f"malformed claim in {pair_id}")
            claim_total += 1
            if bool(claim.get("decisive")):
                decisive_total += 1
    if claim_total != EXPECTED_CLAIM_COUNT or decisive_total != EXPECTED_DECISIVE_CLAIM_COUNT:
        raise AuditError(
            f"protocol claim denominators mismatch: total={claim_total}, decisive={decisive_total}"
        )
    if not ledger_rows or any(not row.get("pair_id") for row in ledger_rows):
        raise AuditError("frozen all_position_ledger has empty pair_id")
    return {
        "protocol": protocol,
        "protocol_hashes": dict(PROTOCOL_FILES_SHA256),
        "m56_hashes": dict(FROZEN_M56_FILES_SHA256),
        "m56_pair_count": len(pair_rows),
        "m56_position_count": len(ledger_rows),
        "claim_count": claim_total,
        "decisive_claim_count": decisive_total,
    }


def _count_by(rows: Sequence[Mapping[str, Any]], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        value = str(row[key])
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items()))


def build_artifacts(evidence_dir: Path = EVIDENCE_DIR) -> dict[str, Any]:
    """Build all deterministic audit artifacts in memory (no writes/network)."""
    frozen = _load_protocol_and_verify(evidence_dir)
    protocol = frozen["protocol"]
    source_rows = build_source_registry()
    evidence_items = build_evidence_items(source_rows)
    # Fill pair_id in evidence items from protocol claim matrix.
    claim_pair = {claim_id: pair_id for claim_id, (pair_id, _) in _resolve_claim_pair(protocol).items()}
    for item in evidence_items:
        item["pair_id"] = claim_pair[item["claim_id"]]
    claim_rows = build_claim_rows(protocol, evidence_items)
    pair_rows = build_pair_rows(protocol, claim_rows, evidence_items)
    source_ids = _source_id_map()
    registries_checked = len(source_rows) == len(RETRIEVAL_RECORDS) == 46
    if not registries_checked:
        raise AuditError("source registry count invariant violated")
    retrieval_window = sorted(
        {row["retrieved_at_utc"] for row in source_rows}
    )
    claim_status_counts = _count_by(claim_rows, "claim_status")
    decisive_rows = [row for row in claim_rows if bool(row["decisive"])]
    nondecisive_rows = [row for row in claim_rows if not bool(row["decisive"])]
    source_access_counts = _count_by(source_rows, "access_level")
    source_class_counts = _count_by(source_rows, "source_class")
    pair_verdict_counts = _count_by(pair_rows, "pair_verdict")
    unresolved_claims = [
        {
            "pair_id": row["pair_id"],
            "claim_id": row["claim_id"],
            "decisive": bool(row["decisive"]),
            "claim_status": row["claim_status"],
            "unresolved_reason": row["unresolved_reason"],
            "attempted_source_ids": list(row["attempted_source_ids"]),
        }
        for row in claim_rows
        if row["claim_status"]
        not in ("SUPPORTED_DIRECT", "SUPPORTED_INFERRED", "NOT_APPLICABLE")
    ]
    decisive_status_counts = _count_by(decisive_rows, "claim_status")
    decisive_supported = sum(
        decisive_status_counts.get(status, 0)
        for status in ("SUPPORTED_DIRECT", "SUPPORTED_INFERRED")
    )
    decisive_inaccessible = decisive_status_counts.get(
        "INACCESSIBLE_RECORDED", 0
    )
    decisive_conflicting = decisive_status_counts.get(
        "CONFLICTING_EVIDENCE", 0
    )
    abstained_pairs = [
        row["pair_id"]
        for row in pair_rows
        if row["pair_verdict"] == "INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN"
    ]
    denominators = {
        "audited_pairs": len(pair_rows),
        "frozen_panel_pairs": EXPECTED_PAIR_COUNT,
        "frozen_panel_positions": EXPECTED_POSITION_COUNT,
        "claims_total": len(claim_rows),
        "decisive_claims": len(decisive_rows),
        "nondecisive_claims": len(nondecisive_rows),
        "decisive_supported": decisive_supported,
        "decisive_inaccessible": decisive_inaccessible,
        "decisive_conflicting": decisive_conflicting,
        "decisive_insufficient": decisive_status_counts.get(
            "INSUFFICIENT_EVIDENCE", 0
        ),
        "unresolved_claims_total": len(unresolved_claims),
        "abstained_pair_count": len(abstained_pairs),
        "abstained_pairs": abstained_pairs,
    }
    audit = {
        "schema_id": SCHEMA_ID,
        "stage": STAGE,
        "worker": WORKER,
        "task_id": TASK_ID,
        "project": PROJECT,
        "branch": BRANCH,
        "start_head": START_HEAD,
        "protocol_freeze_commit": PROTOCOL_FREEZE_COMMIT,
        "protocol_frozen_at_utc": PROTOCOL_FROZEN_AT_UTC,
        "protocol_sha256": dict(PROTOCOL_FILES_SHA256),
        "frozen_m56_commits": {
            "preregistration": M56_PREREGISTRATION_COMMIT,
            "submission": M56_SUBMISSION_COMMIT,
            "prior_w3": PRIOR_W3_COMMIT,
        },
        "frozen_m56_file_sha256": dict(FROZEN_M56_FILES_SHA256),
        "scope_and_invariants": {
            "audited_pairs": list(EXPECTED_PAIR_IDS),
            "audit_claim_denominator": EXPECTED_CLAIM_COUNT,
            "decisive_claim_denominator": EXPECTED_DECISIVE_CLAIM_COUNT,
            "frozen_panel_pairs": EXPECTED_PAIR_COUNT,
            "frozen_panel_positions": EXPECTED_POSITION_COUNT,
            "official_k": OFFICIAL_K,
            "g4_status": "BLOCKED",
            "g6_status": "BLOCKED",
            "r41_status": "BLOCKED",
            "frozen_labels_modified": False,
            "new_official_criteria_proposed": False,
            "own_geometry_recomputed": False,
            "w3_outputs_used_as_truth": False,
            "official_approval_issued": False,
        },
        "retrieval_window_utc": {
            "earliest": retrieval_window[0],
            "latest": retrieval_window[-1],
        },
        "summary": {
            "source_snapshot_count": len(source_rows),
            "http_status_counts": _count_by(source_rows, "http_status"),
            "source_class_counts": source_class_counts,
            "source_access_counts": source_access_counts,
            "claim_count": len(claim_rows),
            "decisive_claim_count": len(decisive_rows),
            "nondecisive_claim_count": len(nondecisive_rows),
            "claim_status_counts": claim_status_counts,
            "decisive_claim_status_counts": _count_by(decisive_rows, "claim_status"),
            "nondecisive_claim_status_counts": _count_by(nondecisive_rows, "claim_status"),
            "pair_count": len(pair_rows),
            "pair_verdict_counts": pair_verdict_counts,
            "evidence_item_count": len(evidence_items),
            "unresolved_claim_count": len(unresolved_claims),
        },
        "denominators": denominators,
        "frozen_success_stop_and_denominator_policy": {
            "protocol_files_sha256": dict(PROTOCOL_FILES_SHA256),
            "success_requires": [
                "frozen_protocol_and_m56_hashes_unchanged",
                "8_pairs_and_88_positions_preserved",
                "all_11_claims_covered_with_7_decisive_explicit",
                "every_evidence_item_traceable_to_public_source_with_locator_excerpt_and_hash",
                "claim_statuses_derived_from_declared_support_rules",
                "pair_verdicts_derived_from_all_decisive_claim_statuses",
            ],
            "abstention_rule": (
                "Any decisive claim that is INSUFFICIENT_EVIDENCE, "
                "INACCESSIBLE_RECORDED, or NOT_APPLICABLE yields "
                "INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN for the pair; "
                "abstract-only, metadata-only, secondary, and W2/W3 geometry "
                "cannot be promoted to decisive support."
            ),
            "stop_rule": (
                "Stop when each claim has eligible direct public evidence or "
                "all reachable lawful public channels are exhausted and "
                "access barriers are recorded; never bypass paywalls."
            ),
            "failure_policy": (
                "Missing, duplicate, unknown, or hash-mismatched frozen inputs, "
                "claims, evidence, or manifest entries fail closed with AuditError."
            ),
        },
        "pair_results": pair_rows,
        "claim_rows": claim_rows,
        "unresolved_claims": unresolved_claims,
        "source_rows": source_rows,
        "evidence_items": evidence_items,
        "verification": {
            "frozen_protocol_and_m56_hashes_verified": True,
            "frozen_m56_pair_rows": frozen["m56_pair_count"],
            "frozen_m56_position_rows": frozen["m56_position_count"],
            "claim_count": frozen["claim_count"],
            "decisive_claim_count": frozen["decisive_claim_count"],
            "source_cache_checked_in_build": False,
            "offline_stdlib_only": True,
            "deterministic_build": True,
        },
        "external_access_limitations": [
            "HTTP 403 Cloudflare challenge pages for ACS DHX8 landing/OA PDF, ACS GNE-6226, AACR AMG 410 landing and DOI resolver; saved verbatim and not bypassed.",
            "Europe PMC core records for PMIDs 43146875/43125370/43109609 report isOpenAccess=N, inEPMC=N, hasPDF=N and subscription required; no PMCID/full text exposed.",
            "OpenAlex search endpoints for target queries returned HTTP 503 JSON service errors; no results retrieved.",
            "OpenAlex and Semantic Scholar show DHX8 OA only at the ACS PDF URL (HTTP 403 here); GNE-6226 and AMG 410 records are closed with no repository full text.",
            "PubMed EFetch XML contains abstracts/metadata only; publisher-deposited Crossref abstracts are abstract-only and cannot support decisive claims.",
            "Companion PMC13492272 full text (earlier DHX8 series) was accessible but contains no occurrences of 33GZ/33HA/A1KNR/A1KNS/compound 15/compound 26; indirect background only.",
            "Official PDB snapshots contain no _struct_site annotations for 33GZ/33HA/36EO/12FO; absence of a site annotation is not proof of ambiguity or non-overlap.",
        ],
        "recommended_disposition": {
            "preserve_frozen_labels": True,
            "official_label_change_proposed": False,
            "proposed_labels": {
                "M56_A02": "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
                "M56_N01": "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
            },
            "pair_verdicts": {
                row["pair_id"]: row["pair_verdict"] for row in pair_rows
            },
            "note": (
                "External audit yields INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN for "
                "both pairs; frozen expected labels and denominators remain "
                "unchanged. This is a W2 report, not central acceptance."
            ),
        },
    }
    # Hard fail-closed output checks.
    if len(source_rows) != 46 or len(evidence_items) < 20:
        raise AuditError("unexpected artifact cardinality")
    for item in evidence_items:
        for field in EVIDENCE_ITEM_REQUIRED_FIELDS:
            if field not in item:
                raise AuditError(f"evidence item missing field {field}")
    for row in claim_rows:
        for field in CLAIM_EVIDENCE_REQUIRED_COLUMNS:
            if field not in row:
                raise AuditError(f"claim row missing field {field}")
    if audit["summary"]["pair_verdict_counts"] != {
        "INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN": 2
    }:
        raise AuditError("unexpected pair verdict distribution")
    source_registry_text = _render_tsv(
        SOURCE_REGISTRY_COLUMNS, source_rows
    )
    claim_evidence_text = _render_tsv(CLAIM_EVIDENCE_COLUMNS, claim_rows)
    audit_bytes = (
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
    report_text = _render_report_ko(audit)
    output_bytes = {
        "source_registry.tsv": source_registry_text.encode("utf-8"),
        "claim_evidence.tsv": claim_evidence_text.encode("utf-8"),
        "external_evidence_audit.json": audit_bytes,
        "REPORT.ko.md": report_text.encode("utf-8"),
    }
    manifest = _build_manifest(evidence_dir, output_bytes)
    manifest_bytes = (
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    output_bytes["sha256_manifest.json"] = manifest_bytes
    return {
        "protocol": protocol,
        "frozen": frozen,
        "audit": audit,
        "source_rows": source_rows,
        "evidence_items": evidence_items,
        "claim_rows": claim_rows,
        "pair_rows": pair_rows,
        "manifest": manifest,
        "files": output_bytes,
        "source_ids": source_ids,
    }


def _tsv_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return ";".join(str(v) for v in value)
    if value is None:
        return ""
    return str(value).replace("\t", " ").replace("\r", " ").replace("\n", " ")


def _render_tsv(columns: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, delimiter="\t", lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_tsv_value(row.get(col, "")) for col in columns])
    return out.getvalue()


def _build_manifest(
    evidence_dir: Path, output_bytes: Mapping[str, bytes]
) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    for name in sorted(PROTOCOL_FILES_SHA256):
        data = (evidence_dir / name).read_bytes()
        entries.append(
            {"path": name, "bytes": len(data), "sha256": sha256_bytes(data)}
        )
    for name in sorted(output_bytes):
        data = output_bytes[name]
        entries.append(
            {"path": name, "bytes": len(data), "sha256": sha256_bytes(data)}
        )
    return {
        "schema_id": MANIFEST_SCHEMA_ID,
        "stage": STAGE,
        "worker": WORKER,
        "task_id": TASK_ID,
        "protocol_freeze_commit": PROTOCOL_FREEZE_COMMIT,
        "manifest_excludes_self": True,
        "files": entries,
    }


def _md_cell(value: Any) -> str:
    return _tsv_value(value).replace("|", "\\|")


def _render_report_ko(audit: Mapping[str, Any]) -> str:
    """Render deterministic Korean Markdown report from the audit document."""
    summary = audit["summary"]
    pair_rows = audit["pair_results"]
    claim_rows = audit["claim_rows"]
    source_rows = audit["source_rows"]
    evidence_items = audit["evidence_items"]
    lines: list[str] = []
    lines.append("# Stage 2.5.9 W2 · M56_A02/M56_N01 기대 라벨 외부 근거 독립 감사")
    lines.append("")
    lines.append(
        "- 작업: `p0_external_expected_label_audit_a02_n01` "
        f"(`{SCHEMA_ID}`)"
    )
    lines.append(
        f"- 브랜치/시작 HEAD: `{BRANCH}` / `{START_HEAD}`"
    )
    lines.append(
        "- 사전등록 프로토콜: "
        f"`{PROTOCOL_FREEZE_COMMIT}` (frozen {PROTOCOL_FROZEN_AT_UTC}); "
        "외부 자료 수집 전 커밋."
    )
    lines.append(
        "- 동결 M56: 8쌍/88위치, K=101, G4/G6/R4.1 BLOCKED, "
        "M56 기대 라벨 변경 없음."
    )
    lines.append("")
    lines.append("## 1. 요약")
    lines.append("")
    lines.append(
        f"- 원장 소스 스냅샷 {summary['source_snapshot_count']}개 "
        f"(HTTP {summary['http_status_counts']}); "
        f"증거 항목 {summary['evidence_item_count']}개."
    )
    lines.append(
        f"- 주장 {summary['claim_count']}개 중 결정적 주장 "
        f"{summary['decisive_claim_count']}개, 비결정적 주장 "
        f"{summary['nondecisive_claim_count']}개; 상태 분포 "
        f"`{json.dumps(summary['claim_status_counts'], ensure_ascii=False, sort_keys=True)}`."
    )
    lines.append(
        f"- 쌍별 판정 분포 `{json.dumps(summary['pair_verdict_counts'], ensure_ascii=False, sort_keys=True)}`: "
        "두 쌍 모두 `INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN`."
    )
    lines.append(
        "- M56_A02와 M56_N01의 동결 기대 라벨은 그대로 보존하며, "
        "본 감사는 공식 라벨 변경이나 중앙 승인을 발행하지 않는다."
    )
    den = audit["denominators"]
    lines.append(
        f"- 사전 고정 분모: 감사 대상 쌍 {den['audited_pairs']}/"
        f"{den['frozen_panel_pairs']} (동결 패널 {den['frozen_panel_positions']}위치), "
        f"주장 {den['claims_total']}개(결정적 {den['decisive_claims']}개/비결정적 "
        f"{den['nondecisive_claims']}개), 결정적 지지 {den['decisive_supported']}/"
        f"{den['decisive_claims']}·접근불가 {den['decisive_inaccessible']}/"
        f"{den['decisive_claims']}·충돌 {den['decisive_conflicting']}/"
        f"{den['decisive_claims']}; 미해결 주장 {den['unresolved_claims_total']}/"
        f"{den['claims_total']}; 기권 판정 {den['abstained_pair_count']}/"
        f"{den['audited_pairs']}."
    )
    lines.append(
        "- 고정 성공/중단 기준: 동결 해시·8쌍/88위치 불변, 11주장(결정적 7) 전수 "
        "추적, 선언된 지지 규칙에서만 상태·판정 파생, 합법적 공개 채널 소진 시 "
        "중단(우회 금지), 입력·해시·분모 불일치는 실패 폐쇄. 상세 규칙은 "
        "`external_evidence_audit.json`의 "
        "`frozen_success_stop_and_denominator_policy`에 고정했다."
    )
    lines.append("")
    lines.append("## 2. 쌍별 판정")
    lines.append("")
    lines.append(
        "| pair_id | query PDB / ligand | reference PDB / ligand | 동결 기대 라벨 | 판정 | 미해결 주장 |"
    )
    lines.append("|---|---|---|---|---|---|")
    for row in pair_rows:
        unresolved = ", ".join(row["unresolved_claims"]) or "없음"
        lines.append(
            "| "
            + " | ".join(
                [
                    _md_cell(row["pair_id"]),
                    _md_cell(f"{row['query_pdb']} / {row['query_ligand_ccd']}"),
                    _md_cell(
                        f"{row['reference_pdb']} / {row['reference_ligand_ccd']}"
                    ),
                    _md_cell(row["expected_label"]),
                    _md_cell(row["pair_verdict"]),
                    _md_cell(unresolved),
                ]
            )
            + " |"
        )
    lines.append("")
    lines.append(
        "- 결정적 주장 상태만으로 판정한다: 모든 결정적 주장이 "
        "SUPPORTED이면 SUPPORTED, 하나라도 INSUFFICIENT/INACCESSIBLE이면 "
        "INSUFFICIENT, 직접 충돌이면 CONFLICTING, 직접 반증이고 경쟁 지지가 "
        "없으면 CONTRADICTED."
    )
    for row in pair_rows:
        lines.append(
            f"- `{row['pair_id']}` 결정적 주장 상태: "
            f"`{json.dumps(row['decisive_claim_statuses'], ensure_ascii=False, sort_keys=True)}`; "
            f"비결정적 주장 상태: "
            f"`{json.dumps(row['nondecisive_claim_statuses'], ensure_ascii=False, sort_keys=True)}`."
        )
    lines.append("")
    lines.append("## 3. 주장별 근거 상태")
    lines.append("")
    lines.append(
        "| claim_id | pair_id | decisive | claim_status | directness | 지지 source | 시도 source | 미해결 사유 |"
    )
    lines.append("|---|---|---|---|---|---|---|---|")
    for row in claim_rows:
        lines.append(
            "| "
            + " | ".join(
                [
                    _md_cell(row["claim_id"]),
                    _md_cell(row["pair_id"]),
                    _md_cell(row["decisive"]),
                    _md_cell(row["claim_status"]),
                    _md_cell(row["directness"]),
                    _md_cell(row["supporting_source_ids"]),
                    _md_cell(row["attempted_source_ids"]),
                    _md_cell(row["unresolved_reason"]),
                ]
            )
            + " |"
        )
    lines.append("")
    lines.append(
        "- 결론: A02-C1(공식 PDB 제목+mmCIF+CCD의 단일 단계 추론)과 "
        "N01-C1(동일 방식의 단일 단계 추론)만 결정적 주장으로 SUPPORTED_INFERRED이며, "
        "나머지 5개 결정적 주장(A02-C2, A02-C3, N01-C2, N01-C3, N01-C4)은 "
        "유료/403 차단으로 INACCESSIBLE_RECORDED이다. 따라서 두 쌍의 "
        "기대 라벨을 외부 근거로 확정하거나 반증할 수 없다."
    )
    lines.append("")
    lines.append("## 4. 소스 접근 및 근거 추적")
    lines.append("")
    lines.append(
        f"- 스냅샷 {len(source_rows)}개; 접근 수준 분포 "
        f"`{json.dumps(summary['source_access_counts'], ensure_ascii=False, sort_keys=True)}`; "
        f"소스 분류 `{json.dumps(summary['source_class_counts'], ensure_ascii=False, sort_keys=True)}`."
    )
    lines.append(
        "- 403/503 오류 본문은 `.error` 파일로 보존했고 우회하지 않았다. "
        "초록·메타데이터·2차 리뷰는 결정적 주장의 지지 근거로 승격하지 않았다."
    )
    lines.append("")
    lines.append(
        "| evidence_id | claim_id | source_id | source_name | locator | excerpt | excerpt_sha256(12) | directness | stance | decisive_support |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    for item in evidence_items:
        lines.append(
            "| "
            + " | ".join(
                [
                    _md_cell(item["evidence_id"]),
                    _md_cell(item["claim_id"]),
                    _md_cell(item["source_id"]),
                    _md_cell(item["source_name"]),
                    _md_cell(item["locator"]),
                    _md_cell(item["excerpt"]),
                    _md_cell(item["excerpt_sha256"][:12]),
                    _md_cell(item["directness"]),
                    _md_cell(item["stance"]),
                    _md_cell(item["decisive_support_allowed"]),
                ]
            )
            + " |"
        )
    lines.append("")
    lines.append("## 5. 한계와 미해결 사유")
    lines.append("")
    for limitation in audit["external_access_limitations"]:
        lines.append(f"- {limitation}")
    lines.append(
        "- W3 사전 기하 출력, 자체 좌표 재계산, 기존 라벨/선정 근거는 "
        "외부 진실의 증거로 사용하지 않았다. 동결 라벨/분모/패널은 변경하지 않았다."
    )
    lines.append("")
    lines.append("## 6. 검증과 재현")
    lines.append("")
    lines.append("```bash")
    lines.append(
        "python3 benchmarks/docking_search_v2/step11_stage2_5_9_w2_external_expected_label_audit.py build"
    )
    lines.append(
        "python3 benchmarks/docking_search_v2/step11_stage2_5_9_w2_external_expected_label_audit.py verify --check-sources"
    )
    lines.append(
        "python3 -m pytest -q tests/unit/test_step11_stage2_5_9_w2_external_expected_label_audit.py"
    )
    lines.append("```")
    lines.append("")
    lines.append(
        "- 빌드는 동결 프로토콜·M56 파일 해시, 8쌍/88위치, 11주장/7결정적 주장을 "
        "검증하고 동일 바이트를 재생성한다. `sha256_manifest.json`은 "
        "자기 자신을 제외한 프로토콜/결과 파일 해시를 기록한다."
    )
    lines.append(
        "- `--check-sources`는 로컬 캐시 스냅샷 46개의 바이트/해시와 모든 "
        "excerpt의 정규화 문자열 일치를 검사한다(네트워크 미사용; 캐시 없으면 "
        "실패 폐쇄)."
    )
    lines.append("")
    lines.append("## 7. 권고")
    lines.append("")
    lines.append(
        "- 동결 기대 라벨 `UNKNOWN_AMBIGUOUS_LIGAND_POSITION`(M56_A02), "
        "`DOMAIN_ALIGNED_NO_POCKET_OVERLAP`(M56_N01)과 8쌍/88위치 분모를 "
        "변경하지 말 것."
    )
    lines.append(
        "- 결정적 결론에는 합법적 접근 가능한 원 논문 전문 또는 저자/공식 "
        "사이트 주석이 필요하다. 현재 공개 접근만으로는 두 쌍 모두 "
        "`INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN`으로 남긴다."
    )
    lines.append("")
    return "\n".join(lines)


def write_evidence(evidence_dir: Path = EVIDENCE_DIR) -> dict[str, Any]:
    artifacts = build_artifacts(evidence_dir)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for name in OUTPUT_FILE_NAMES:
        path = evidence_dir / name
        path.write_bytes(artifacts["files"][name])
        written.append(name)
    return {
        "status": "BUILD_OK",
        "evidence_dir": str(evidence_dir),
        "written": written,
        "source_snapshots": len(artifacts["source_rows"]),
        "claims": len(artifacts["claim_rows"]),
        "pairs": len(artifacts["pair_rows"]),
        "pair_verdicts": {
            row["pair_id"]: row["pair_verdict"] for row in artifacts["pair_rows"]
        },
        "sha256": {
            name: sha256_bytes(artifacts["files"][name])
            for name in OUTPUT_FILE_NAMES
        },
    }


def validate_source_cache(
    source_dir: Path = DEFAULT_SOURCE_DIR,
    evidence_dir: Path = EVIDENCE_DIR,
) -> dict[str, Any]:
    """Verify local cached source snapshots and all evidence excerpts offline."""
    if not source_dir.is_dir():
        raise AuditError(f"source cache directory missing: {source_dir}")
    artifacts = build_artifacts(evidence_dir)
    missing: list[str] = []
    mismatches: list[str] = []
    paths: dict[str, Path] = {}
    for name, rec in sorted(RETRIEVAL_RECORDS.items()):
        suffix = ".error" if int(rec["http_status"]) >= 400 else ""
        path = source_dir / (name + suffix)
        if not path.is_file():
            missing.append(path.name)
            continue
        paths[name] = path
        data = path.read_bytes()
        if len(data) != int(rec["bytes"]):
            mismatches.append(f"{path.name}:bytes {len(data)} != {rec['bytes']}")
        if sha256_bytes(data) != rec["sha256"]:
            mismatches.append(f"{path.name}:sha256 mismatch")
    excerpt_misses: list[str] = []
    excerpt_checks = 0
    for item in artifacts["evidence_items"]:
        name = item["source_name"]
        path = paths.get(name)
        if path is None:
            excerpt_misses.append(f"{item['evidence_id']}: missing source {name}")
            continue
        raw = path.read_bytes()
        if name.endswith(".gz"):
            try:
                raw = gzip.decompress(raw)
            except OSError as exc:
                excerpt_misses.append(f"{item['evidence_id']}: gzip error {exc}")
                continue
        decoded = raw.decode("utf-8", errors="replace")
        searchable_texts = [_normalize_ws(decoded)]
        if name.endswith(".json"):
            try:
                parsed_json = json.loads(decoded)
            except json.JSONDecodeError:
                parsed_json = None
            if parsed_json is not None:
                searchable_texts.append(
                    _normalize_ws(json.dumps(parsed_json, ensure_ascii=False))
                )
        excerpt_norm = _normalize_ws(item["excerpt"])
        excerpt_checks += 1
        if not any(excerpt_norm in text for text in searchable_texts):
            excerpt_misses.append(
                f"{item['evidence_id']}: excerpt not found in {path.name}"
            )
    if missing or mismatches or excerpt_misses:
        details = []
        if missing:
            details.append(f"missing={missing}")
        if mismatches:
            details.append(f"hash_or_size_mismatches={mismatches}")
        if excerpt_misses:
            details.append(f"excerpt_misses={excerpt_misses}")
        raise AuditError("source cache verification failed: " + "; ".join(details))
    return {
        "source_snapshots_verified": len(paths),
        "excerpt_checks": excerpt_checks,
        "http_status_counts": _count_by(artifacts["source_rows"], "http_status"),
    }


def verify_evidence(
    evidence_dir: Path = EVIDENCE_DIR,
    check_sources: bool = False,
    source_dir: Path = DEFAULT_SOURCE_DIR,
) -> dict[str, Any]:
    """Rebuild deterministically in memory and byte-compare committed evidence."""
    artifacts = build_artifacts(evidence_dir)
    problems: list[str] = []
    expected_names = set(PROTOCOL_FILES_SHA256) | set(OUTPUT_FILE_NAMES)
    actual_names = {
        path.name for path in evidence_dir.iterdir() if path.is_file()
    } if evidence_dir.is_dir() else set()
    unexpected = sorted(actual_names - expected_names)
    missing = sorted(expected_names - actual_names)
    if missing:
        problems.append(f"missing evidence files: {missing}")
    if unexpected:
        problems.append(f"unexpected evidence files: {unexpected}")
    for name in OUTPUT_FILE_NAMES:
        path = evidence_dir / name
        if not path.is_file():
            continue
        actual = path.read_bytes()
        expected = artifacts["files"][name]
        if actual != expected:
            problems.append(f"evidence file differs from deterministic rebuild: {name}")
    if problems:
        raise AuditError("evidence verification failed: " + "; ".join(problems))
    # Verify manifest consistency explicitly against parsed JSON/disk bytes.
    manifest = _read_json(evidence_dir / "sha256_manifest.json")
    entries = manifest.get("files", [])
    expected_paths = sorted(set(PROTOCOL_FILES_SHA256) | (set(OUTPUT_FILE_NAMES) - {"sha256_manifest.json"}))
    found_paths = sorted(entry.get("path") for entry in entries)
    if found_paths != expected_paths:
        raise AuditError(
            f"manifest path set mismatch: {found_paths} != {expected_paths}"
        )
    for entry in entries:
        path = evidence_dir / entry["path"]
        data = path.read_bytes()
        if len(data) != entry["bytes"] or sha256_bytes(data) != entry["sha256"]:
            raise AuditError(f"manifest hash mismatch for {entry['path']}")
    source_verification = None
    if check_sources:
        source_verification = validate_source_cache(source_dir, evidence_dir)
    return {
        "status": "VERIFY_OK",
        "evidence_dir": str(evidence_dir),
        "files_verified": sorted(expected_names),
        "sha256": {
            name: sha256_bytes((evidence_dir / name).read_bytes())
            for name in sorted(expected_names)
        },
        "source_cache_verification": source_verification,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Offline Stage 2.5.9 W2 audit for frozen M56_A02/M56_N01 expected labels"
        )
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("build", help="build deterministic evidence files")
    verify_parser = sub.add_parser(
        "verify", help="rebuild in memory and verify committed evidence"
    )
    verify_parser.add_argument(
        "--check-sources",
        action="store_true",
        help="also verify local source-cache hashes and excerpt presence",
    )
    verify_parser.add_argument(
        "--source-dir",
        default=str(DEFAULT_SOURCE_DIR),
        help="local public-source cache directory for --check-sources",
    )
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            result = write_evidence()
        elif args.command == "verify":
            result = verify_evidence(
                check_sources=bool(args.check_sources),
                source_dir=Path(args.source_dir),
            )
        else:  # pragma: no cover - argparse enforces choices
            raise AuditError(f"unknown command: {args.command}")
    except AuditError as exc:
        print(f"AUDIT_ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
