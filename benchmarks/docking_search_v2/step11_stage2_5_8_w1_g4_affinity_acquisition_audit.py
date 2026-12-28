#!/usr/bin/env python3
"""Stage 2.5.8 W1: public BindingDB release/change check and primary-source stereo recheck.

This script is the source of truth for the Stage 2.5.8 W1 evidence bundle. It reads only
frozen/local JSON/CSV evidence and the small public metadata files cached during the
bounded 2026-12-28 checks (no network access and no torch import in this script).
"""

from __future__ import annotations

import csv
import datetime as dt
import difflib
import hashlib
import json
import re
from pathlib import Path
from typing import Any

SCHEMA_ID = "betelgeuze.stage11_stage2_5_8_w1_g4_affinity_acquisition_probe/1.0.0"
AUDIT_KIND = "G4_TEMPERATURE_CONTROLLED_PUBLIC_METADATA_AND_PRIMARY_SOURCE_STEREO_RECHECK"
STAGE = "2.5.8"
TASK = "W1_P1_1_G4_NEW_EXPERIMENTAL_AFFINITY_ACQUISITION_ROUTE_PROBE_AND_DEV_ROW_SOURCE_RECHECK"
SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[2]
EVIDENCE_DIR = REPO_ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_8/w1"

JSON_NAME = "step11_stage2_5_8_w1_g4_affinity_acquisition_probe.json"
MD_NAME = "step11_stage2_5_8_w1_g4_affinity_acquisition_probe.md"
SOURCE_CUTOFF_CSV = "step11_stage2_5_8_w1_source_version_cutoff_comparison.csv"
LIVE_LOG_CSV = "step11_stage2_5_8_w1_live_source_check_log.csv"
CANDIDATE_CSV = "step11_stage2_5_8_w1_candidate_verification_table.csv"
ROUTE_CSV = "step11_stage2_5_8_w1_acquisition_route_decision_table.csv"
DENOMINATOR_CSV = "step11_stage2_5_8_w1_stage_denominator_ledger.csv"
OUTPUT_CSV_NAMES = (SOURCE_CUTOFF_CSV, LIVE_LOG_CSV, CANDIDATE_CSV, ROUTE_CSV, DENOMINATOR_CSV)

JSON_PATH = EVIDENCE_DIR / JSON_NAME
MD_PATH = EVIDENCE_DIR / MD_NAME

CACHE_ROOT = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_8/w1/sources")
LIVE_PRIMARY_DIR = CACHE_ROOT / "live_primary"
FROZEN_BINDINGDB_DIR = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full")
FROZEN_CATALOG = FROZEN_BINDINGDB_DIR / "catalog_download.jsp.html"
FROZEN_DOWNLOAD_META = FROZEN_BINDINGDB_DIR / "download_meta.json"
FROZEN_CIF_DIR = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_2/w1/rcsb/cif")
PRIOR_SOURCE_CACHE = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_4/w1/sources")
LOCKED_V1 = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1")

OFFICIAL_KI_FLOOR = 200
OFFICIAL_KD_FLOOR = 200
OFFICIAL_KI_COUNT = 2
OFFICIAL_KD_COUNT = 0
OFFICIAL_STRICT_VERBATIM_K = 101
CLAIM_FLAGS_EXPECTED = {
    "calibrated": False,
    "claim_safe": False,
    "product_qualified": False,
    "scientific_validity_green": False,
    "scientifically_validated": False,
}

# Frozen repo evidence (path, bytes, sha256, stage, role)
INPUT_EVIDENCE: tuple[tuple[str, int, str, str, str], ...] = (
    (
        "benchmarks/docking_search_v2/evidence/step11_stage1_g4_g6_contract.json",
        5354,
        "249b3d789d93075ba91353660fc173097c333a3622a5cc3e46968ca19564e87f",
        "1",
        "frozen G4/G6 contract, license whitelist and leakage thresholds",
    ),
    (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/step11_stage2_5_w1_g4_affinity_audit.json",
        224262,
        "8e2923cee8e202514e5e1cbf03ce2b197b0ea76d201d6955932044f9c5c7f58e",
        "2.5",
        "frozen Stage 2.5 G4 baseline (Ki 2/200, Kd 0/200, gate BLOCKED)",
    ),
    (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_g4_audit.json",
        372399,
        "35fc008929bdca908f73ed8df47821de11e1ebe2c2d58c1f234ce6acfb85a91b",
        "2.5.1",
        "frozen ChEMBL_37 strict audit reference (15 kept, all license/leakage rejected)",
    ),
    (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w1/step11_stage2_5_2_w1_g4_recovery_audit.json",
        214440,
        "ca62461fb6d06040541e277a64b60f9a48af0a8ffccd4d36e6ef12582c5733df",
        "2.5.2",
        "frozen BindingDB recovery funnel and the two DEV_ONLY rows 410527/410529",
    ),
    (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w1/step11_stage2_5_4_w1_p1_source_verification_audit.json",
        177991,
        "497fd96da074ffc131caca2710134b13b020de0f1cd4545b69c4fc90b7362a89",
        "2.5.4",
        "frozen primary-source verification audit for the two DEV_ONLY rows",
    ),
    (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w1/p1_row_stereochemistry_verdicts.csv",
        3910,
        "1c1232f7dcf9e0f9aa01662f99e75a6b253c0674dad459d8dc59bd99069255d7",
        "2.5.4",
        "prior per-row stereochemistry verdicts and source identifiers",
    ),
    (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/step11_stage2_5_5_w1_p0_p1_followup_audit.json",
        67114,
        "52c4e66b90a24c392196958e54d153998ba1e6e349dcf8b09109d9a0d1a7b879",
        "2.5.5",
        "prior follow-up audit and two-row evidence provenance",
    ),
    (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/p1_two_row_evidence.csv",
        2157,
        "ba0c434768bf45d3da86c27784f57d2154df954aa021a521d823b9db1ff834a5",
        "2.5.5",
        "prior two-row scientific/compound-label evidence table",
    ),
    (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/step11_stage2_5_6_w1_g4_sample_acquisition_strategy.json",
        99994,
        "da9fd92462976378e71f404a619b2279247dfb3afab8e33d918b5bfb9b054125",
        "2.5.6",
        "frozen public source acquisition strategy and access-gated source ledger",
    ),
    (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/public_source_verification_and_reacquisition.csv",
        17298,
        "289c83918d6cc999174a64c4ac8d9955cf9b19dd0b3597f687ffa29589974480",
        "2.5.6",
        "prior source access/verification table (12 sources)",
    ),
    (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w1/step11_stage2_5_7_w1_g4_acquisition_feasibility_audit.json",
        174796,
        "f87d9099587d98c18837add149118854b5090bad264c7a4b17a0ee2be1f325c5",
        "2.5.7",
        "frozen Stage 2.5.7 G4 acquisition feasibility audit (latest frozen prior audit)",
    ),
    (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w1/g4_acquisition_route_decision_table.csv",
        16912,
        "d1630bd3bb4e6d75dcf3a83c7bff8719348b4eed5eed67bb9d7c56868f93d4ed",
        "2.5.7",
        "frozen 21-route acquisition feasibility decision table",
    ),
)

# Pinned local cache files used to build and re-check this evidence bundle.
EXPECTED_LIVE_CACHE: dict[str, tuple[int, str]] = {
    "bindingdb_catalog_live.body": (33350, "056466bfac261fd3e048b4180cadd013984f7ca5c5967c49a50641a47e7a243d"),
    "bindingdb_info_live.body": (24370, "12585468950d0d8633fcd374c03bc7fcd84adcfabdf4f2e0614ec22886de6118"),
    "bindingdb_release_notes_20261223.body": (5421, "113bd7840b08f03df72dca11f64b635c12096308f3fd979b669bd73603b2666c"),
    "bindingdb_all_202612_md5_live.body": (32, "a52f2439b62494d28ab58b13d73f39701f239554e60093e2f5557c996b49b0f8"),
    "bindingdb_all_202612_head.headers.txt": (263, "e66c0f73b899b4cb452c475ff2b01dc3585c38d190b23a20072a941bcf3531de"),
    "bindingdb_rest_api_docs.html": (16945, "2c174dc707c5ea9dabafb3b1206aa8dcbafe4be5b20a0453f9a1fcd7361e4d2e"),
    "bindingdb_rest_pdb_3I4A_2JAJ.json": (36897, "0f2b892000bb7148fe3d2c15b5d87f1f09cec8685596a5d60a3e2110328d86ff"),
    "live_primary/fetch_manifest.json": (6595, "fe9a5700e19fffa498ff7ec3fb17fedd7cad19ff1880f2c9e35bd2221b303182"),
    "live_primary/fetch_manifest_extra.json": (324, "f46c4184a540bd9661b9d401adb2d9ddcc19fc35dd697eca58a2e2487b6b1f4d"),
    "live_primary/rcsb_chemcomp_LN5.json": (7202, "1113df5c2a312ec6465b467377ada4037dca3e03b8041221f0bf6ad47cf4e613"),
    "live_primary/rcsb_chemcomp_D20.json": (7314, "742b0ca837bd6dafd9b3720f96ad6da93c0aee63428bf1031a037c47faa99945"),
    "live_primary/rcsb_entry_3I4A.json": (15002, "d87dba36f85fc21d4bd488734b015222b62f7ea4b70854791398092a31331865"),
    "live_primary/rcsb_entry_2JAJ.json": (18124, "e258ee6dcb46c143c4dfe42b2f3bbcd9ac41340e9f0408f40f8d8e952bbd5b36"),
    "live_primary/3I4A.cif.gz": (121859, "bfc2a97413c135447cb2294dee561048b4aa5441b422c1583d309643c2c6ae71"),
    "live_primary/2JAJ.cif.gz": (123644, "9daa1108b8958e40ba9009282369f19330186c551447d64ef79003c087466758"),
    "live_primary/pubchem_cid_44593548_props.json": (457, "9dc78d3f04dd12f9846047f7aaacc58f9044567b5a935cf761eee181ea1d806f"),
    "live_primary/pubchem_cid_11413609_props.json": (499, "f200fd57b996428ef8fa477863f0c47ff15d22307d2354c6c516acb01bb64cbe"),
    "live_primary/pubchem_sid_252826949.json": (3827, "1c390d41baed0975dfd4f71caf3f31c368caad3af07a69ad5f59df6de291879a"),
    "live_primary/pubchem_sid_251911201.json": (4360, "c8bf8155938cbe3cbc5d66b69e95aaf99f1c20f26f2e90007ef4cc3eb14a3596"),
    "live_primary/pubchem_aid1803038_summary.json": (2410, "7f4c8e57d5b228cd19014fe2b69eff48168fe37ef72c3e21adca43381d122316"),
    "live_primary/pubchem_aid1803038_csv.csv": (2610, "cc7ed46c73c445f6d5619995eed267b54235363c807870e8d5a6522a23144631"),
    "live_primary/pubmed_21740101_summary.json": (1724, "097cdfb1e8cceade87b44001a26798bc202172d6d1cde8028b6b3c1b396c0e5a"),
    "live_primary/europepmc_search.json": (928, "72de1b8abcaf0b5c486f0894a9c223fc7d7324a279866f2246c0eaf8a5326b63"),
    "live_primary/crossref_doi.json": (6488, "0eb256571c7781d122ac438bca20ac75b208686ed58369a3c11bd987a4b24384"),
}

EXPECTED_FROZEN_CACHE: dict[str, tuple[int, str]] = {
    "catalog_download.jsp.html": (33352, "addc9fa1c1d98fa5d104f88febbfe7abcf5ea382f83d67f83ebc92d6380bbaab"),
    "download_meta.json": (1615, "4d8e92fbc869fe6a6090d5d95a732634f37e0988b1a7d66f88313248cb9d6229"),
}
EXPECTED_FROZEN_CIFS = {
    "3I4A": (121859, "bfc2a97413c135447cb2294dee561048b4aa5441b422c1583d309643c2c6ae71"),
    "2JAJ": (123644, "9daa1108b8958e40ba9009282369f19330186c551447d64ef79003c087466758"),
}
EXPECTED_PRIOR_SOURCE_CACHE = {
    "pubchem_cid_410527.json": (485, "b616054577fbfd5b2a907de98cf2ed96bd29adbf4eba607ac2b0518ed0ddf9fd"),
    "pubchem_cid_410529.json": (526, "92743d978746e85fc273380b54c93c23ad16bb6eaaf32703e7380ee0ebae0255"),
    "pubchem_sid_252826949.json": (3827, "1c390d41baed0975dfd4f71caf3f31c368caad3af07a69ad5f59df6de291879a"),
    "pubchem_sid_251911201.json": (4360, "c8bf8155938cbe3cbc5d66b69e95aaf99f1c20f26f2e90007ef4cc3eb14a3596"),
    "pubchem_aid_1803038_summary.json": (14452, "4d44fa490676397814dee0a6747298196f8871de7c0e94c70a5b1677e91a2f58"),
    "pubchem_aid1803038_csv.csv": (2610, "cc7ed46c73c445f6d5619995eed267b54235363c807870e8d5a6522a23144631"),
    "pubmed_summary.json": (1724, "097cdfb1e8cceade87b44001a26798bc202172d6d1cde8028b6b3c1b396c0e5a"),
    "crossref_doi.json": (6488, "0eb256571c7781d122ac438bca20ac75b208686ed58369a3c11bd987a4b24384"),
    "europepmc_search.json": (911, "eb442578e18a2d498e67ab50f5a059372d448c02fd2c59daec4ea9f2a8bbee38"),
}


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_csv_dicts(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fieldnames})


def verify_pinned_file(path: Path, expected_bytes: int, expected_sha256: str) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Required pinned local artifact missing: {path}")
    data = path.read_bytes()
    actual_sha = sha256_bytes(data)
    if len(data) != expected_bytes or actual_sha != expected_sha256:
        raise ValueError(
            f"Pinned artifact changed: {path} expected ({expected_bytes}, {expected_sha256}) "
            f"got ({len(data)}, {actual_sha})"
        )
    return {"path": str(path), "bytes": len(data), "sha256": actual_sha}


def verify_input_evidence() -> list[dict[str, Any]]:
    records = []
    for rel_path, expected_bytes, expected_sha, stage, role in INPUT_EVIDENCE:
        path = REPO_ROOT / rel_path
        checked = verify_pinned_file(path, expected_bytes, expected_sha)
        records.append(
            {
                "stage": stage,
                "path": rel_path,
                "bytes": checked["bytes"],
                "sha256": checked["sha256"],
                "role": role,
            }
        )
    return records


def verify_live_cache() -> list[dict[str, Any]]:
    records = []
    for rel_path, (expected_bytes, expected_sha) in sorted(EXPECTED_LIVE_CACHE.items()):
        path = CACHE_ROOT / rel_path
        checked = verify_pinned_file(path, expected_bytes, expected_sha)
        records.append(
            {
                "cache_path_relative": rel_path,
                "bytes": checked["bytes"],
                "sha256": checked["sha256"],
            }
        )
    return records


def verify_frozen_reference_caches() -> dict[str, Any]:
    catalog = verify_pinned_file(FROZEN_CATALOG, *EXPECTED_FROZEN_CACHE["catalog_download.jsp.html"])
    meta = verify_pinned_file(FROZEN_DOWNLOAD_META, *EXPECTED_FROZEN_CACHE["download_meta.json"])
    cifs = {}
    for pdb_id, (expected_bytes, expected_sha) in sorted(EXPECTED_FROZEN_CIFS.items()):
        path = FROZEN_CIF_DIR / f"{pdb_id}.cif.gz"
        cifs[pdb_id] = verify_pinned_file(path, expected_bytes, expected_sha)
    prior_sources = {}
    for name, (expected_bytes, expected_sha) in sorted(EXPECTED_PRIOR_SOURCE_CACHE.items()):
        path = PRIOR_SOURCE_CACHE / name
        prior_sources[name] = verify_pinned_file(path, expected_bytes, expected_sha)
    return {
        "bindingdb_catalog": catalog,
        "bindingdb_download_meta": meta,
        "frozen_cifs": cifs,
        "prior_source_cache": prior_sources,
    }


def parse_http_headers(headers_text: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for line in headers_text.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        parsed[key.strip().lower()] = value.strip()
    return parsed


def classify_archive_metadata(frozen_archive: dict[str, Any], live_headers: dict[str, str]) -> dict[str, Any]:
    frozen_fields = {
        "status": str(frozen_archive.get("status", "")),
        "etag": str(frozen_archive.get("headers", {}).get("etag", "")),
        "last_modified": str(frozen_archive.get("headers", {}).get("last-modified", "")),
        "content_length": str(frozen_archive.get("headers", {}).get("content-length", "")),
        "url": str(frozen_archive.get("url", "")),
    }
    live_fields = {
        "status": str(live_headers.get("http_status", live_headers.get("status", ""))).replace("HTTP/2 ", ""),
        "etag": str(live_headers.get("etag", "")),
        "last_modified": str(live_headers.get("last-modified", "")),
        "content_length": str(live_headers.get("content-length", "")),
        "url": frozen_fields["url"],
    }
    changed = {key: {"frozen": frozen_fields[key], "live": live_fields[key]} for key in frozen_fields if frozen_fields[key] != live_fields[key]}
    unchanged = not changed
    return {
        "frozen_metadata": frozen_fields,
        "live_metadata": live_fields,
        "changed_fields": changed,
        "metadata_identical": unchanged,
        "classification": "UNCHANGED_SINCE_FROZEN_CUTOFF" if unchanged else "ARCHIVE_METADATA_CHANGED_PENDING_FULL_HASH_AND_SCHEMA_VERIFICATION",
        "new_archive_bytes_verified_in_this_audit": False if unchanged else None,
        "admissible_new_direct_affinity_rows_counted": 0,
        "fail_closed_behaviour": (
            "No new rows admitted; metadata comparison alone cannot establish new eligible samples."
            if changed
            else "No new archive bytes observed; no new direct-affinity rows extracted or counted."
        ),
    }


def catalog_visible_lines(raw_html: str) -> list[str]:
    without_scripts = re.sub(r"<script\b.*?</script>|<style\b.*?</style>", " ", raw_html, flags=re.IGNORECASE | re.DOTALL)
    parts = re.split(r"<[^>]+>|\r?\n", without_scripts)
    return [re.sub(r"\s+", " ", part).strip() for part in parts if part.strip()]


def diff_catalog_lines(frozen_lines: list[str], live_lines: list[str]) -> list[dict[str, int | str]]:
    matcher = difflib.SequenceMatcher(a=frozen_lines, b=live_lines)
    changes: list[dict[str, int | str]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        frozen_segment = frozen_lines[i1:i2]
        live_segment = live_lines[j1:j2]
        max_len = max(len(frozen_segment), len(live_segment))
        for offset in range(max_len):
            changes.append(
                {
                    "opcode": tag,
                    "frozen_line_index": i1 + offset if offset < len(frozen_segment) else None,
                    "live_line_index": j1 + offset if offset < len(live_segment) else None,
                    "frozen_line": frozen_segment[offset] if offset < len(frozen_segment) else "",
                    "live_line": live_segment[offset] if offset < len(live_segment) else "",
                }
            )
    return changes


def classify_catalog_changes(changes: list[dict[str, Any]]) -> dict[str, Any]:
    known = []
    unknown = []
    for change in changes:
        frozen_line = str(change.get("frozen_line", ""))
        live_line = str(change.get("live_line", ""))
        if "( 248.74 MB, updated 2026-10-31)" in frozen_line and "( 0 Bytes, updated 1969-12-31)" in live_line:
            known.append(
                {
                    "change_id": "mysql_dump_size_date_anomaly",
                    "frozen_line": frozen_line,
                    "live_line": live_line,
                    "affinity_data_relevance": "NONE_NON_AFFINITY_DOWNLOAD_METADATA",
                }
            )
        elif "IDs in BindingDB. 396.56 KB, updated 2026-12-26)" in frozen_line and "updated 2026-12-27)" in live_line:
            known.append(
                {
                    "change_id": "pubmed_id_mapping_date_metadata",
                    "frozen_line": frozen_line,
                    "live_line": live_line,
                    "affinity_data_relevance": "NONE_PUBMED_ID_MAPPING_METADATA",
                }
            )
        else:
            unknown.append(change)
    classification = (
        "KNOWN_NON_AFFINITY_METADATA_CHANGES_ONLY"
        if changes and not unknown
        else "NO_CATALOG_CHANGES"
        if not changes
        else "CONTAINS_UNREVIEWED_OR_AFFINITY_RELEVANT_CHANGE_FAIL_CLOSED"
    )
    return {
        "change_count": len(changes),
        "known_non_affinity_changes": known,
        "unknown_changes": unknown,
        "classification": classification,
        "admissible_new_direct_affinity_rows_counted": 0,
        "requires_owner_review": bool(unknown),
    }


def classify_stereo_recheck(
    row_number: str,
    provided_inchikey: str,
    prior_resolved_inchikey: str,
    live_ccd_inchikey: str,
    live_pubchem_inchikey: str,
    coordinate_cif_matches_frozen: bool,
    primary_article_fulltext_available: bool,
    compound_label_status: str,
) -> dict[str, Any]:
    provided_unspecified = provided_inchikey.endswith("-UHFFFAOYSA-N")
    provided_vs_structure = "CONFLICT_UNSPECIFIED_VS_STRUCTURE_STEREO" if provided_inchikey != prior_resolved_inchikey else "IDENTICAL"
    live_structure_consistent = (
        live_ccd_inchikey == live_pubchem_inchikey == prior_resolved_inchikey and coordinate_cif_matches_frozen
    )
    primary_statement = "CONFIRMED" if primary_article_fulltext_available else "UNCONFIRMED"
    return {
        "provided_inchikey": provided_inchikey,
        "provided_stereo_status": "UNSPECIFIED" if provided_unspecified else "SPECIFIED",
        "prior_resolved_inchikey": prior_resolved_inchikey,
        "live_ccd_inchikey": live_ccd_inchikey,
        "live_pubchem_inchikey": live_pubchem_inchikey,
        "provided_vs_structure_key_mismatch": provided_vs_structure,
        "coordinate_cif_matches_frozen": coordinate_cif_matches_frozen,
        "live_structure_stereo_consistent": live_structure_consistent,
        "live_public_structure_stereo_verdict": (
            "S_STRUCTURE_CORROBORATED_BY_LIVE_RCSB_CCD_3D_AND_PUBCHEM" if live_structure_consistent else "LIVE_SOURCE_STEREO_INCONSISTENT_FAIL_CLOSED"
        ),
        "primary_2012_article_experimental_stereo_statement": primary_statement,
        "compound_label_status": compound_label_status,
        "opposite_enantiomer_experimentally_proven": False,
        "promotion_allowed": False,
        "disposition": "DEV_ONLY_NOT_PROMOTED",
        "formal_increment_ki": 0,
        "formal_increment_kd": 0,
    }


def extract_ccd(comp_id: str) -> dict[str, Any]:
    data = load_json(LIVE_PRIMARY_DIR / f"rcsb_chemcomp_{comp_id}.json")
    chem = data["chem_comp"]
    desc = data["pdbx_chem_comp_descriptor"]
    info = data["rcsb_chem_comp_info"]
    inchikey = next(item["descriptor"] for item in desc if item["type"] == "InChIKey")
    inchi = next(item["descriptor"] for item in desc if item["type"] == "InChI")
    smiles_oe = next(item["descriptor"] for item in desc if item["type"] == "SMILES_CANONICAL" and item["program"] == "OpenEye OEToolkits")
    return {
        "comp_id": comp_id,
        "name": chem["name"],
        "formula": chem["formula"],  # keep source spacing normalized separately below
        "formula_compact": chem["formula"].replace(" ", ""),
        "formula_weight": chem["formula_weight"],
        "inchikey": inchikey,
        "inchi_stereo_layer": inchi.split("/t")[-1] if "/t" in inchi else "",
        "inchi": inchi,
        "smiles_stereo_openeye": smiles_oe,
        "atom_count": info["atom_count"],
        "atom_count_chiral": info["atom_count_chiral"],
        "atom_count_heavy": info["atom_count_heavy"],
        "initial_deposition_date": info["initial_deposition_date"],
        "revision_date": info["revision_date"],
        "release_status": info["release_status"],
    }


def extract_rcsb_entry(pdb_id: str) -> dict[str, Any]:
    data = load_json(LIVE_PRIMARY_DIR / f"rcsb_entry_{pdb_id}.json")
    citation = data["rcsb_primary_citation"]
    return {
        "pdb_id": pdb_id,
        "title": citation.get("title", ""),
        "citation_doi": citation.get("pdbx_database_id_DOI", ""),
        "citation_pmid": str(citation.get("pdbx_database_id_PubMed", "")),
        "journal": citation.get("journal_abbrev", ""),
        "year": citation.get("year"),
        "volume": citation.get("journal_volume", ""),
        "pages": f"{citation.get('page_first', '')}-{citation.get('page_last', '')}",
        "experimental_method": data.get("exptl", [{}])[0].get("method", "") if data.get("exptl") else "",
    }


def extract_pubchem_cid(cid: str) -> dict[str, Any]:
    data = load_json(LIVE_PRIMARY_DIR / f"pubchem_cid_{cid}_props.json")
    props = data["PropertyTable"]["Properties"][0]
    return {
        "cid": str(props["CID"]),
        "title": props.get("Title", ""),
        "molecular_formula": props.get("MolecularFormula", ""),
        "smiles": props.get("SMILES", ""),
        "connectivity_smiles": props.get("ConnectivitySMILES", ""),
        "inchi": props.get("InChI", ""),
        "inchi_key": props.get("InChIKey", ""),
    }


def extract_pubchem_sid(sid: str) -> dict[str, Any]:
    data = load_json(LIVE_PRIMARY_DIR / f"pubchem_sid_{sid}.json")
    substance = data["PC_Substances"][0] if isinstance(data.get("PC_Substances"), list) else data["PC_Substances"]
    return {
        "sid": str(substance["sid"]),
        "source": substance.get("source", {}),
        "synonyms": substance.get("synonyms", []),
        "extra_fields": sorted(k for k in substance if k not in {"sid", "source", "synonyms", "compound", "xref"}),
    }


def extract_bindingdb_rest_probe() -> dict[str, Any]:
    data = load_json(CACHE_ROOT / "bindingdb_rest_pdb_3I4A_2JAJ.json")
    response = data["getLindsByPDBsResponse"]
    rows = response.get("affinities", [])
    pmid_rows = [row for row in rows if str(row.get("pmid")) == "21740101"]
    monomers = {str(row.get("monomerid")) for row in rows}
    raw_flag_rows = [row for row in rows if str(row.get("smile", "")).rstrip().endswith("|r|")]
    requested_monomers = [row for row in rows if str(row.get("monomerid")) in {"152699", "141899"}]
    return {
        "url": "https://bindingdb.org/rest/getLigandsByPDBs?pdb=3I4A,2JAJ&cutoff=1000000&identity=100&response=application/json",
        "http_status": 200,
        "response_bytes": (CACHE_ROOT / "bindingdb_rest_pdb_3I4A_2JAJ.json").stat().st_size,
        "response_sha256": sha256_file(CACHE_ROOT / "bindingdb_rest_pdb_3I4A_2JAJ.json"),
        "response_field_names": sorted(response.keys()),
        "affinity_item_count": len(rows),
        "unique_monomer_ids_in_result": sorted(monomers),
        "raw_smiles_with_relative_stereo_flag__r___count": len(raw_flag_rows),
        "pmid_21740101_row_count": len(pmid_rows),
        "pmid_21740101_rows": [
            {
                "monomerid": str(row.get("monomerid", "")),
                "affinity_type": row.get("affinity_type", ""),
                "affinity": row.get("affinity", ""),
                "pmid": str(row.get("pmid", "")),
                "doi": row.get("doi", ""),
                "smile": row.get("smile", ""),
                "raw_stereo_relative_flag__r___present": str(row.get("smile", "")).rstrip().endswith("|r|"),
            }
            for row in pmid_rows
        ],
        "requested_dev_monomers_present": sorted({str(row.get("monomerid")) for row in requested_monomers}),
        "duplicate_pmid_21740101_monomer_141899_extra_doi_row_present": any(
            str(row.get("monomerid")) == "141899" and str(row.get("pmid")) == "" for row in rows
        ),
        "api_returns_release_or_version_field": "version" in response or "release" in response,
        "interpretation": (
            "Small public verification query only; confirms DEV_ONLY records currently exist in BindingDB REST; "
            "does not constitute a new downloadable release delta and adds 0 admissible formal samples."
        ),
        "admissible_new_formal_ki": 0,
        "admissible_new_formal_kd": 0,
    }


def extract_pubchem_aid_csv() -> dict[str, Any]:
    rows = read_csv_dicts(LIVE_PRIMARY_DIR / "pubchem_aid1803038_csv.csv")
    data_rows = [
        row
        for row in rows
        if row.get("PUBCHEM_RESULT_TAG", "").isdigit()
    ]
    dev_rows = [
        row
        for row in data_rows
        if row.get("PUBCHEM_SID") in {"251911201", "252826949"}
    ]
    return {
        "total_data_rows": len(data_rows),
        "all_target_accessions": sorted({row.get("Target Accession(s)", "") for row in data_rows}),
        "dev_rows": [
            {
                "sid": row.get("PUBCHEM_SID", ""),
                "cid": row.get("PUBCHEM_CID", ""),
                "outcome": row.get("PUBCHEM_ACTIVITY_OUTCOME", ""),
                "result_type": row.get("Standard Type", ""),
                "standard_value_uM": row.get("PubChem Standard Value", ""),
                "ki_nM": row.get("Ki", ""),
                "target_accession": row.get("Target Accession(s)", ""),
                "bindingdb_ligand": row.get("Ligand", ""),
                "smiles": row.get("PUBCHEM_EXT_DATASOURCE_SMILES", ""),
            }
            for row in dev_rows
        ],
    }


def extract_pubchem_aid_summary() -> dict[str, Any]:
    data = load_json(LIVE_PRIMARY_DIR / "pubchem_aid1803038_summary.json")
    summary = data["AssaySummaries"]["AssaySummary"][0]
    return {
        "aid": summary.get("AID"),
        "source_name": summary.get("SourceName"),
        "source_id": summary.get("SourceID"),
        "name": summary.get("Name"),
        "version": summary.get("Version"),
        "revision": summary.get("Revision"),
        "last_data_change": summary.get("LastDataChange"),
        "sid_count_all": summary.get("SIDCountAll"),
        "sid_count_active": summary.get("SIDCountActive"),
        "sid_count_inactive": summary.get("SIDCountInactive"),
        "cid_count_all": summary.get("CIDCountAll"),
        "target_accessions": summary.get("Target", []),
    }


def extract_citations() -> dict[str, Any]:
    pubmed = load_json(LIVE_PRIMARY_DIR / "pubmed_21740101_summary.json")
    pubmed_record = pubmed["result"]["21740101"]
    crossref = load_json(LIVE_PRIMARY_DIR / "crossref_doi.json")["message"]
    europepmc = load_json(LIVE_PRIMARY_DIR / "europepmc_search.json")
    epmc_items = europepmc.get("resultList", {}).get("result", [])
    epmc_record = epmc_items[0] if epmc_items else {}
    return {
        "pubmed_21740101": {
            "title": pubmed_record.get("title"),
            "journal": pubmed_record.get("fulljournalname"),
            "pubdate": pubmed_record.get("pubdate"),
            "epubdate": pubmed_record.get("epubdate"),
            "volume": pubmed_record.get("volume"),
            "issue": pubmed_record.get("issue"),
            "pages": pubmed_record.get("pages"),
            "doi": next((item.get("value") for item in pubmed_record.get("articleids", []) if item.get("idtype") == "doi"), ""),
            "pmid": pubmed_record.get("uid"),
        },
        "crossref_doi": {
            "doi": crossref.get("DOI"),
            "title": (crossref.get("title") or [""])[0],
            "container_title": (crossref.get("container-title") or [""])[0],
            "volume": crossref.get("volume"),
            "issue": crossref.get("issue"),
            "page": crossref.get("page"),
            "published": (crossref.get("published") or {}).get("date-parts"),
        },
        "europepmc": {
            "hit_count": europepmc.get("hitCount"),
            "pmid": epmc_record.get("pmid"),
            "doi": epmc_record.get("doi"),
            "is_open_access": epmc_record.get("isOpenAccess"),
            "in_pmc": epmc_record.get("inPMC"),
            "in_epmc": epmc_record.get("inEPMC"),
            "has_pdf": epmc_record.get("hasPDF"),
            "has_supplement": epmc_record.get("hasSuppl"),
            "cited_by_count": epmc_record.get("citedByCount"),
            "first_publication_date": epmc_record.get("firstPublicationDate"),
            "full_text_or_supplement_retrieved": False,
        },
    }


def build_live_source_log() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    bindingdb_meta = [
        (
            "BDB-LIVE-01",
            "BindingDB",
            "download_catalog_page",
            "https://www.bindingdb.org/rwd/bind/chemsearch/marvin/Download.jsp",
            "GET",
            200,
            "2026-12-28T05:58:13Z",
            "bindingdb_catalog_live.body",
            "Catalog metadata changed in 2 visible lines; no new archive linked.",
        ),
        (
            "BDB-LIVE-02",
            "BindingDB",
            "info_page",
            "https://www.bindingdb.org/rwd/bind/info.jsp",
            "GET",
            200,
            "2026-12-28T05:58:14Z",
            "bindingdb_info_live.body",
            "Database summary/citation page; 3,262,150 measurements / 1,458,776 compounds / 11,534 targets unchanged.",
        ),
        (
            "BDB-LIVE-03",
            "BindingDB",
            "release_notes_2026-12-23",
            "https://www.bindingdb.org/rwd/bind/downloads/rnotes/BDB_rn2026-12-23.txt",
            "GET",
            200,
            "2026-12-28T05:58:14Z",
            "bindingdb_release_notes_20261223.body",
            "Latest listed release notes; already linked in frozen catalog; 11,057 new affinity data / 7,050 compounds / 9 targets / 0 DDAH1.",
        ),
        (
            "BDB-LIVE-04",
            "BindingDB",
            "archive_md5_sidecar",
            "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_All_202612_tsv.md5",
            "GET",
            200,
            "2026-12-28T05:58:15Z",
            "bindingdb_all_202612_md5_live.body",
            "MD5 e7742cf2bb73e7febe4430f7bc2f2d3e equals frozen archive metadata.",
        ),
        (
            "BDB-LIVE-05",
            "BindingDB",
            "archive_head",
            "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_All_202612_tsv.zip",
            "HEAD",
            200,
            "2026-12-28T05:58:15Z",
            "bindingdb_all_202612_head.headers.txt",
            "ETag/Last-Modified/Content-Length identical to frozen download_meta; no archive body fetched.",
        ),
        (
            "BDB-LIVE-06",
            "BindingDB",
            "rest_api_docs",
            "https://www.bindingdb.org/rwd/bind/BindingDBRESTfulAPI.jsp",
            "GET",
            200,
            "2026-12-28T06:02:28Z",
            "bindingdb_rest_api_docs.html",
            "Documents getLigandsByPDBs and other small queries.",
        ),
        (
            "BDB-LIVE-07",
            "BindingDB_REST",
            "small_pdb_affinity_query",
            "https://bindingdb.org/rest/getLigandsByPDBs?pdb=3I4A,2JAJ&cutoff=1000000&identity=100&response=application/json",
            "GET",
            200,
            "2026-12-28T06:02:44Z",
            "bindingdb_rest_pdb_3I4A_2JAJ.json",
            "Bounded verification query; 129 affinity items, 13 rows PMID 21740101, DEV_ONLY monomers confirmed; no new formal gain.",
        ),
    ]
    for log_id, source, check_name, url, method, status, fetched, cache_rel, notes in bindingdb_meta:
        path = CACHE_ROOT / cache_rel
        rows.append(
            {
                "log_id": log_id,
                "source_id": source,
                "check_name": check_name,
                "requested_url": url,
                "request_method": method,
                "http_status": status,
                "fetched_at_utc": fetched,
                "cache_path_relative_to_stage_2_5_8_cache": cache_rel,
                "response_bytes": path.stat().st_size,
                "response_sha256": sha256_file(path),
                "notes": notes,
            }
        )
    manifest = load_json(LIVE_PRIMARY_DIR / "fetch_manifest.json")
    for index, item in enumerate(manifest, start=1):
        name = item["name"]
        path = LIVE_PRIMARY_DIR / name
        rows.append(
            {
                "log_id": f"PRIMARY-GET-{index:02d}",
                "source_id": "public_primary_sources",
                "check_name": name,
                "requested_url": item["effective_url"],
                "request_method": "GET",
                "http_status": item["http_status"],
                "fetched_at_utc": item["fetched_at_utc"],
                "cache_path_relative_to_stage_2_5_8_cache": f"live_primary/{name}",
                "response_bytes": path.stat().st_size,
                "response_sha256": sha256_file(path),
                "notes": "Live public primary/metadata source small GET; 0 new affinity rows admitted.",
            }
        )
    extra = load_json(LIVE_PRIMARY_DIR / "fetch_manifest_extra.json")
    for index, item in enumerate(extra, start=len(manifest) + 1):
        name = item["name"]
        path = LIVE_PRIMARY_DIR / name
        rows.append(
            {
                "log_id": f"PRIMARY-GET-{index:02d}",
                "source_id": "public_primary_sources",
                "check_name": name,
                "requested_url": item["requested_url"],
                "request_method": "GET",
                "http_status": item["http_status"],
                "fetched_at_utc": item["fetched_at_utc"],
                "cache_path_relative_to_stage_2_5_8_cache": f"live_primary/{name}",
                "response_bytes": path.stat().st_size,
                "response_sha256": sha256_file(path),
                "notes": "PubChem AID CSV; 13 data rows, 2 DEV rows confirmed; duplicate/aggregated source only.",
            }
        )
    return rows


def build_source_cutoff_comparison(
    frozen_meta: dict[str, Any],
    archive_comparison: dict[str, Any],
    catalog_result: dict[str, Any],
    release_note: dict[str, Any],
    ccds: dict[str, dict[str, Any]],
    entries: dict[str, dict[str, Any]],
    pubchem_cids: dict[str, dict[str, Any]],
    pubchem_sids: dict[str, dict[str, Any]],
    pubchem_aid: dict[str, Any],
    citations: dict[str, Any],
    prior_cache: dict[str, Any],
    live_cache: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    live_hashes = {item["cache_path_relative"]: item["sha256"] for item in live_cache}
    frozen_archive = frozen_meta["archive"]
    rows = [
        {
            "comparison_id": "C01",
            "source_id": "BindingDB_direct",
            "source_record": "BindingDB_All_202612_tsv.zip archive file",
            "frozen_version_or_cutoff": f"fetched {frozen_meta['completed_utc']}; Last-Modified {frozen_archive['headers']['last-modified']}; size {frozen_archive['bytes']}",
            "frozen_evidence": f"{FROZEN_DOWNLOAD_META} (SHA {EXPECTED_FROZEN_CACHE['download_meta.json'][1]})",
            "frozen_sha256": frozen_archive["sha256"],
            "live_check_url": frozen_archive["url"],
            "live_fetched_utc": "2026-12-28T05:58:15Z",
            "live_http_status": 200,
            "live_cache_path": "bindingdb_all_202612_head.headers.txt",
            "live_sha256": live_hashes["bindingdb_all_202612_head.headers.txt"],
            "metadata_changed": not archive_comparison["metadata_identical"],
            "exact_change_summary": "; ".join(archive_comparison["changed_fields"].keys()) or "none; ETag/Last-Modified/Content-Length identical",
            "new_direct_affinity_data_available": "NO (metadata and MD5 sidecar unchanged; archive body not re-downloaded in this task)",
            "admissible_new_samples": 0,
            "interpretation": archive_comparison["classification"],
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C02",
            "source_id": "BindingDB_direct",
            "source_record": "BindingDB_All_202612_tsv.md5 sidecar",
            "frozen_version_or_cutoff": "fetched 2026-12-26T10:26:38Z; MD5 e7742cf2bb73e7febe4430f7bc2f2d3e",
            "frozen_evidence": f"{FROZEN_DOWNLOAD_META} md5_sidecar",
            "frozen_sha256": "a52f2439b62494d28ab58b13d73f39701f239554e60093e2f5557c996b49b0f8",
            "live_check_url": "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_All_202612_tsv.md5",
            "live_fetched_utc": "2026-12-28T05:58:15Z",
            "live_http_status": 200,
            "live_cache_path": "bindingdb_all_202612_md5_live.body",
            "live_sha256": live_hashes["bindingdb_all_202612_md5_live.body"],
            "metadata_changed": False,
            "exact_change_summary": "none; sidecar MD5 identical",
            "new_direct_affinity_data_available": "NO",
            "admissible_new_samples": 0,
            "interpretation": "UNCHANGED_MD5_SIDECAR",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C03",
            "source_id": "BindingDB_direct",
            "source_record": "Download catalog HTML page",
            "frozen_version_or_cutoff": "frozen Stage 1.4 snapshot 2026-12-26; 33,352 B",
            "frozen_evidence": str(FROZEN_CATALOG),
            "frozen_sha256": EXPECTED_FROZEN_CACHE["catalog_download.jsp.html"][1],
            "live_check_url": "https://www.bindingdb.org/rwd/bind/chemsearch/marvin/Download.jsp",
            "live_fetched_utc": "2026-12-28T05:58:13Z",
            "live_http_status": 200,
            "live_cache_path": "bindingdb_catalog_live.body",
            "live_sha256": live_hashes["bindingdb_catalog_live.body"],
            "metadata_changed": catalog_result["change_count"] > 0,
            "exact_change_summary": f"{catalog_result['change_count']} visible text changes: MySQL dump size/date anomaly and PubMed ID mapping date only; main BindingDB_All links/dates unchanged",
            "new_direct_affinity_data_available": "NO (0 new affinity data files/releases linked beyond frozen catalog)",
            "admissible_new_samples": 0,
            "interpretation": catalog_result["classification"],
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C04",
            "source_id": "BindingDB_direct",
            "source_record": "Release note 2026-12-23 page",
            "frozen_version_or_cutoff": "link already present in frozen Stage 1.4 catalog (no later release note listed)",
            "frozen_evidence": str(FROZEN_CATALOG),
            "frozen_sha256": EXPECTED_FROZEN_CACHE["catalog_download.jsp.html"][1],
            "live_check_url": "https://www.bindingdb.org/rwd/bind/downloads/rnotes/BDB_rn2026-12-23.txt",
            "live_fetched_utc": "2026-12-28T05:58:14Z",
            "live_http_status": 200,
            "live_cache_path": "bindingdb_release_notes_20261223.body",
            "live_sha256": live_hashes["bindingdb_release_notes_20261223.body"],
            "metadata_changed": False,
            "exact_change_summary": f"note content: {release_note['number_of_new_affinity_data']} new affinity data, {release_note['number_of_new_compounds']} compounds, {release_note['number_of_new_targets']} targets, 0 DDAH1; no delta file and archive file unchanged",
            "new_direct_affinity_data_available": "NO DOWNLOADABLE POST-CUTOFF DELTA (website release-note number not independently extractable from a new archive)",
            "admissible_new_samples": 0,
            "interpretation": "PRE_CUTOFF_WEBSITE_RELEASE_NOTE_NOT_A_NEW_DOWNLOADABLE_ARCHIVE_RELEASE",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C05",
            "source_id": "RCSB_PDB",
            "source_record": "CCD LN5 (ligand in 3I4A)",
            "frozen_version_or_cutoff": f"prior RCSB CCD/structure evidence (revision {ccds['LN5']['revision_date']})",
            "frozen_evidence": "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w1/...json + p1_row_stereochemistry_verdicts.csv",
            "frozen_sha256": "1c1232f7dcf9e0f9aa01662f99e75a6b253c0674dad459d8dc59bd99069255d7",
            "live_check_url": "https://data.rcsb.org/rest/v1/core/chemcomp/LN5",
            "live_fetched_utc": "2026-12-28T06:00:17Z",
            "live_http_status": 200,
            "live_cache_path": "live_primary/rcsb_chemcomp_LN5.json",
            "live_sha256": live_hashes["live_primary/rcsb_chemcomp_LN5.json"],
            "metadata_changed": False,
            "exact_change_summary": f"live key {ccds['LN5']['inchikey']} / chiral atoms {ccds['LN5']['atom_count_chiral']} / formula {ccds['LN5']['formula_compact']} matches prior S structure; no affinity data",
            "new_direct_affinity_data_available": "NO (structure/CCD only)",
            "admissible_new_samples": 0,
            "interpretation": "RCSB_CCD_LIVE_STEREO_CORROBORATION_ONLY",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C06",
            "source_id": "RCSB_PDB",
            "source_record": "CCD D20 (ligand in 2JAJ)",
            "frozen_version_or_cutoff": f"prior RCSB CCD/structure evidence (revision {ccds['D20']['revision_date']})",
            "frozen_evidence": "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w1/...json + p1_row_stereochemistry_verdicts.csv",
            "frozen_sha256": "1c1232f7dcf9e0f9aa01662f99e75a6b253c0674dad459d8dc59bd99069255d7",
            "live_check_url": "https://data.rcsb.org/rest/v1/core/chemcomp/D20",
            "live_fetched_utc": "2026-12-28T06:00:18Z",
            "live_http_status": 200,
            "live_cache_path": "live_primary/rcsb_chemcomp_D20.json",
            "live_sha256": live_hashes["live_primary/rcsb_chemcomp_D20.json"],
            "metadata_changed": False,
            "exact_change_summary": f"live key {ccds['D20']['inchikey']} / chiral atoms {ccds['D20']['atom_count_chiral']} / formula {ccds['D20']['formula_compact']} matches prior S structure; no affinity data",
            "new_direct_affinity_data_available": "NO (structure/CCD only)",
            "admissible_new_samples": 0,
            "interpretation": "RCSB_CCD_LIVE_STEREO_CORROBORATION_ONLY",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C07",
            "source_id": "RCSB_PDB",
            "source_record": "3I4A coordinate CIF (gzip)",
            "frozen_version_or_cutoff": "frozen Stage 2.5.2 copy 2026-12-27; 121,859 B",
            "frozen_evidence": f"{FROZEN_CIF_DIR / '3I4A.cif.gz'}",
            "frozen_sha256": EXPECTED_FROZEN_CIFS["3I4A"][1],
            "live_check_url": "https://files.rcsb.org/download/3I4A.cif.gz",
            "live_fetched_utc": "2026-12-28T06:00:22Z",
            "live_http_status": 200,
            "live_cache_path": "live_primary/3I4A.cif.gz",
            "live_sha256": live_hashes["live_primary/3I4A.cif.gz"],
            "metadata_changed": False,
            "exact_change_summary": "byte-identical to frozen coordinate CIF; primary citation 10.1021/bi9007098 / PMID 19663506",
            "new_direct_affinity_data_available": "NO (coordinates only; no affinity value)",
            "admissible_new_samples": 0,
            "interpretation": "COORDINATE_STRUCTURE_UNCHANGED; STEREO_S_STRUCTURE_CORROBORATED; NOT_AN_AFFINITY_SOURCE",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C08",
            "source_id": "RCSB_PDB",
            "source_record": "2JAJ coordinate CIF (gzip)",
            "frozen_version_or_cutoff": "frozen Stage 2.5.2 copy 2026-12-27; 123,644 B",
            "frozen_evidence": f"{FROZEN_CIF_DIR / '2JAJ.cif.gz'}",
            "frozen_sha256": EXPECTED_FROZEN_CIFS["2JAJ"][1],
            "live_check_url": "https://files.rcsb.org/download/2JAJ.cif.gz",
            "live_fetched_utc": "2026-12-28T06:00:22Z",
            "live_http_status": 200,
            "live_cache_path": "live_primary/2JAJ.cif.gz",
            "live_sha256": live_hashes["live_primary/2JAJ.cif.gz"],
            "metadata_changed": False,
            "exact_change_summary": "byte-identical to frozen coordinate CIF; primary citation 10.1038/nm1543 / PMID 17273169",
            "new_direct_affinity_data_available": "NO (coordinates only; no affinity value)",
            "admissible_new_samples": 0,
            "interpretation": "COORDINATE_STRUCTURE_UNCHANGED; STEREO_S_STRUCTURE_CORROBORATED; NOT_AN_AFFINITY_SOURCE",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C09",
            "source_id": "PubChem",
            "source_record": "CID 44593548 properties",
            "frozen_version_or_cutoff": "prior Stage 2.5.4 cached properties (IUPACName field, 485 B)",
            "frozen_evidence": f"{PRIOR_SOURCE_CACHE / 'pubchem_cid_410527.json'}",
            "frozen_sha256": EXPECTED_PRIOR_SOURCE_CACHE["pubchem_cid_410527.json"][1],
            "live_check_url": "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/44593548/property/Title,MolecularFormula,InChI,InChIKey,SMILES,CanonicalSMILES,IsomericSMILES,ConnectivitySMILES/JSON",
            "live_fetched_utc": "2026-12-28T06:00:24Z",
            "live_http_status": 200,
            "live_cache_path": "live_primary/pubchem_cid_44593548_props.json",
            "live_sha256": live_hashes["live_primary/pubchem_cid_44593548_props.json"],
            "metadata_changed": False,
            "exact_change_summary": f"requested Title vs IUPACName only; InChIKey {pubchem_cids['44593548']['inchi_key']} identical; formula {pubchem_cids['44593548']['molecular_formula']}",
            "new_direct_affinity_data_available": "NO (auxiliary chemical metadata only)",
            "admissible_new_samples": 0,
            "interpretation": "AUXILIARY_STEREO_S_IDENTITY_CORROBORATED_ONLY; NOT_AFFINITY_SOURCE",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C10",
            "source_id": "PubChem",
            "source_record": "CID 11413609 properties",
            "frozen_version_or_cutoff": "prior Stage 2.5.4 cached properties (IUPACName field, 526 B)",
            "frozen_evidence": f"{PRIOR_SOURCE_CACHE / 'pubchem_cid_410529.json'}",
            "frozen_sha256": EXPECTED_PRIOR_SOURCE_CACHE["pubchem_cid_410529.json"][1],
            "live_check_url": "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/11413609/property/Title,MolecularFormula,InChI,InChIKey,SMILES,CanonicalSMILES,IsomericSMILES,ConnectivitySMILES/JSON",
            "live_fetched_utc": "2026-12-28T06:00:25Z",
            "live_http_status": 200,
            "live_cache_path": "live_primary/pubchem_cid_11413609_props.json",
            "live_sha256": live_hashes["live_primary/pubchem_cid_11413609_props.json"],
            "metadata_changed": False,
            "exact_change_summary": f"requested Title vs IUPACName only; InChIKey {pubchem_cids['11413609']['inchi_key']} identical; formula {pubchem_cids['11413609']['molecular_formula']}",
            "new_direct_affinity_data_available": "NO (auxiliary chemical metadata only)",
            "admissible_new_samples": 0,
            "interpretation": "AUXILIARY_STEREO_S_IDENTITY_CORROBORATED_ONLY; NOT_AFFINITY_SOURCE",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C11",
            "source_id": "PubChem",
            "source_record": "SID 252826949 synonyms",
            "frozen_version_or_cutoff": "prior Stage 2.5.4 cached SID (3,827 B; identical hash)",
            "frozen_evidence": f"{PRIOR_SOURCE_CACHE / 'pubchem_sid_252826949.json'}",
            "frozen_sha256": EXPECTED_PRIOR_SOURCE_CACHE["pubchem_sid_252826949.json"][1],
            "live_check_url": "https://pubchem.ncbi.nlm.nih.gov/rest/pug/substance/sid/252826949/JSON",
            "live_fetched_utc": "2026-12-28T06:00:26Z",
            "live_http_status": 200,
            "live_cache_path": "live_primary/pubchem_sid_252826949.json",
            "live_sha256": live_hashes["live_primary/pubchem_sid_252826949.json"],
            "metadata_changed": False,
            "exact_change_summary": f"byte-identical; synonyms {pubchem_sids['252826949']['synonyms']}",
            "new_direct_affinity_data_available": "NO (BindingDB-derived synonym/SID metadata)",
            "admissible_new_samples": 0,
            "interpretation": "AUXILIARY_BINDINGDB_DERIVED_METADATA_UNCHANGED",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C12",
            "source_id": "PubChem",
            "source_record": "SID 251911201 synonyms",
            "frozen_version_or_cutoff": "prior Stage 2.5.4 cached SID (4,360 B; identical hash)",
            "frozen_evidence": f"{PRIOR_SOURCE_CACHE / 'pubchem_sid_251911201.json'}",
            "frozen_sha256": EXPECTED_PRIOR_SOURCE_CACHE["pubchem_sid_251911201.json"][1],
            "live_check_url": "https://pubchem.ncbi.nlm.nih.gov/rest/pug/substance/sid/251911201/JSON",
            "live_fetched_utc": "2026-12-28T06:00:27Z",
            "live_http_status": 200,
            "live_cache_path": "live_primary/pubchem_sid_251911201.json",
            "live_sha256": live_hashes["live_primary/pubchem_sid_251911201.json"],
            "metadata_changed": False,
            "exact_change_summary": f"byte-identical; synonyms {pubchem_sids['251911201']['synonyms']}",
            "new_direct_affinity_data_available": "NO (BindingDB-derived synonym/SID metadata)",
            "admissible_new_samples": 0,
            "interpretation": "AUXILIARY_BINDINGDB_DERIVED_METADATA_UNCHANGED",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C13",
            "source_id": "PubChem",
            "source_record": "AID 1803038 summary",
            "frozen_version_or_cutoff": "prior Stage 2.5.4 pug_view JSON (14,452 B) vs live REST summary endpoint (2,410 B)",
            "frozen_evidence": f"{PRIOR_SOURCE_CACHE / 'pubchem_aid_1803038_summary.json'}",
            "frozen_sha256": EXPECTED_PRIOR_SOURCE_CACHE["pubchem_aid_1803038_summary.json"][1],
            "live_check_url": "https://pubchem.ncbi.nlm.nih.gov/rest/pug/assay/aid/1803038/summary/JSON",
            "live_fetched_utc": "2026-12-28T06:00:28Z",
            "live_http_status": 200,
            "live_cache_path": "live_primary/pubchem_aid1803038_summary.json",
            "live_sha256": live_hashes["live_primary/pubchem_aid1803038_summary.json"],
            "metadata_changed": False,
            "exact_change_summary": (
                f"endpoint/format differs (hash differs) but same AID/source/version: Version {pubchem_aid['version']} "
                f"Revision {pubchem_aid['revision']}, LastDataChange {pubchem_aid['last_data_change']}, "
                f"SID all {pubchem_aid['sid_count_all']} active {pubchem_aid['sid_count_active']} inactive {pubchem_aid['sid_count_inactive']}"
            ),
            "new_direct_affinity_data_available": "NO (same 13 BioAssay rows; BindingDB-derived source)",
            "admissible_new_samples": 0,
            "interpretation": "AUXILIARY_BIOASSAY_METADATA_UNCHANGED_ENDPOINT_FORMAT_DIFFERENCE_ONLY",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C14",
            "source_id": "PubChem",
            "source_record": "AID 1803038 CSV rows",
            "frozen_version_or_cutoff": "prior Stage 2.5.4 CSV (2,610 B; identical hash)",
            "frozen_evidence": f"{PRIOR_SOURCE_CACHE / 'pubchem_aid1803038_csv.csv'}",
            "frozen_sha256": EXPECTED_PRIOR_SOURCE_CACHE["pubchem_aid1803038_csv.csv"][1],
            "live_check_url": "https://pubchem.ncbi.nlm.nih.gov/rest/pug/assay/aid/1803038/CSV",
            "live_fetched_utc": "2026-12-28T06:02:20Z",
            "live_http_status": 200,
            "live_cache_path": "live_primary/pubchem_aid1803038_csv.csv",
            "live_sha256": live_hashes["live_primary/pubchem_aid1803038_csv.csv"],
            "metadata_changed": False,
            "exact_change_summary": (
                f"byte-identical; {len(pubchem_aid_dev_rows_for_report())} target rows include DEV rows "
                "SID 251911201 (13,000 nM Ki) and SID 252826949 (145,000 nM Ki), target O94760"
            ),
            "new_direct_affinity_data_available": "NO (same BindingDB-derived DEV rows; not an independent whitelisted source)",
            "admissible_new_samples": 0,
            "interpretation": "AUXILIARY_BIOASSAY_ROWS_UNCHANGED_NOT_NEW_ELIGIBLE",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C15",
            "source_id": "PubMed",
            "source_record": "PMID 21740101 summary",
            "frozen_version_or_cutoff": "prior Stage 2.5.4 cache 1,724 B; identical hash",
            "frozen_evidence": f"{PRIOR_SOURCE_CACHE / 'pubmed_summary.json'}",
            "frozen_sha256": EXPECTED_PRIOR_SOURCE_CACHE["pubmed_summary.json"][1],
            "live_check_url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=pubmed&id=21740101&retmode=json",
            "live_fetched_utc": "2026-12-28T06:00:29Z",
            "live_http_status": 200,
            "live_cache_path": "live_primary/pubmed_21740101_summary.json",
            "live_sha256": live_hashes["live_primary/pubmed_21740101_summary.json"],
            "metadata_changed": False,
            "exact_change_summary": "byte-identical; article metadata unchanged",
            "new_direct_affinity_data_available": "NO (citation metadata only)",
            "admissible_new_samples": 0,
            "interpretation": "BIBLIOGRAPHIC_METADATA_UNCHANGED",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C16",
            "source_id": "Crossref",
            "source_record": "DOI 10.3109/14756366.2011.573480 metadata",
            "frozen_version_or_cutoff": "prior Stage 2.5.4 cache 6,488 B; identical hash",
            "frozen_evidence": f"{PRIOR_SOURCE_CACHE / 'crossref_doi.json'}",
            "frozen_sha256": EXPECTED_PRIOR_SOURCE_CACHE["crossref_doi.json"][1],
            "live_check_url": "https://api.crossref.org/works/10.3109/14756366.2011.573480",
            "live_fetched_utc": "2026-12-28T06:00:33Z",
            "live_http_status": 200,
            "live_cache_path": "live_primary/crossref_doi.json",
            "live_sha256": live_hashes["live_primary/crossref_doi.json"],
            "metadata_changed": False,
            "exact_change_summary": "byte-identical; same DOI/title/journal/year",
            "new_direct_affinity_data_available": "NO (citation metadata only)",
            "admissible_new_samples": 0,
            "interpretation": "BIBLIOGRAPHIC_METADATA_UNCHANGED",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C17",
            "source_id": "EuropePMC",
            "source_record": "PMID 21740101 OA status/search record",
            "frozen_version_or_cutoff": "prior Stage 2.5.4 cache EXT_ID query (911 B; hash eb4425...)",
            "frozen_evidence": f"{PRIOR_SOURCE_CACHE / 'europepmc_search.json'}",
            "frozen_sha256": EXPECTED_PRIOR_SOURCE_CACHE["europepmc_search.json"][1],
            "live_check_url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=DOI:10.3109/14756366.2011.573480&format=json",
            "live_fetched_utc": "2026-12-28T06:00:31Z",
            "live_http_status": 200,
            "live_cache_path": "live_primary/europepmc_search.json",
            "live_sha256": live_hashes["live_primary/europepmc_search.json"],
            "metadata_changed": False,
            "exact_change_summary": (
                "query-string difference explains size/hash change; same hit: isOpenAccess "
                f"{citations['europepmc']['is_open_access']}, inPMC {citations['europepmc']['in_pmc']}, "
                f"hasPDF {citations['europepmc']['has_pdf']}, hasSuppl {citations['europepmc']['has_supplement']}"
            ),
            "new_direct_affinity_data_available": "NO; no OA full text/supplement available",
            "admissible_new_samples": 0,
            "interpretation": "METADATA_QUERY_ONLY_DIFFERENCE; PRIMARY_FULLTEXT_STILL_UNAVAILABLE",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C18",
            "source_id": "Publisher_TaylorFrancis",
            "source_record": "2012 article full text/supplement (compound labels/stereo statement)",
            "frozen_version_or_cutoff": "prior Stage 2.5.4 access attempt 2026-12-27: HTTP 403, no OA copy",
            "frozen_evidence": "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w1/step11_stage2_5_4_w1_p1_source_verification_audit.json",
            "frozen_sha256": "497fd96da074ffc131caca2710134b13b020de0f1cd4545b69c4fc90b7362a89",
            "live_check_url": "not retried; prior 403 access record",
            "live_fetched_utc": "",
            "live_http_status": "",
            "live_cache_path": "",
            "live_sha256": "",
            "metadata_changed": False,
            "exact_change_summary": "no new access; publisher full text/supplement remains UNRESOLVED",
            "new_direct_affinity_data_available": "NO ACCESS; 2012 compound label/stereo statement remains UNKNOWN/UNCONFIRMED",
            "admissible_new_samples": 0,
            "interpretation": "BLOCKED_PRIOR_403_NOT_RETRIED; UNKNOWN_PRESERVED",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C19",
            "source_id": "ChEMBL_37",
            "source_record": "Frozen final 15 groups reference (not re-aggregated)",
            "frozen_version_or_cutoff": "ChEMBL_37 snapshot frozen in Stage 2.5.1/2.5.2; not re-extracted",
            "frozen_evidence": "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w1/g4_acquisition_chembl_final15_group_ledger.csv",
            "frozen_sha256": "f87d9099587d98c18837add149118854b5090bad264c7a4b17a0ee2be1f325c5",
            "live_check_url": "not queried (rejected source; repeated re-aggregation prohibited)",
            "live_fetched_utc": "",
            "live_http_status": "",
            "live_cache_path": "",
            "live_sha256": "",
            "metadata_changed": False,
            "exact_change_summary": "frozen reference only: 15 kept groups all rejected by license (CC BY-SA 3.0) and binding-site leakage; 0 clean",
            "new_direct_affinity_data_available": "NO (rejected source and frozen aggregate not repeated)",
            "admissible_new_samples": 0,
            "interpretation": "FROZEN_REJECTED_SOURCE_REFERENCE_ONLY_NOT_REAGGREGATED",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
        {
            "comparison_id": "C20",
            "source_id": "other_prior_audited_sources",
            "source_record": "GtoPdb / PDBbind+ / PDBbind legacy / DrugBank / BioLiP / HiQBind / PDSP / Binding_MOAD / LIT-PCBA",
            "frozen_version_or_cutoff": "prior Stage 2.5.4/2.5.6 checks frozen; not rechecked in 2.5.8",
            "frozen_evidence": "benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/public_source_verification_and_reacquisition.csv",
            "frozen_sha256": "289c83918d6cc999174a64c4ac8d9955cf9b19dd0b3597f687ffa29589974480",
            "live_check_url": "not rechecked; outside whitelist or access-gated per prior audit",
            "live_fetched_utc": "",
            "live_http_status": "",
            "live_cache_path": "",
            "live_sha256": "",
            "metadata_changed": False,
            "exact_change_summary": "prior status: registration/API key/fee, HTTP 401/403/404, noncommercial/secondary aggregator, or leakage reference; 0 acquired rows",
            "new_direct_affinity_data_available": "NO (no login/payment/bypass; no new collection authorized)",
            "admissible_new_samples": 0,
            "interpretation": "OUTSIDE_CURRENT_WHITELIST_OR_ACCESS_GATED; CANDIDATE ONLY_UNQUANTIFIED",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
        },
    ]
    return rows


def pubchem_aid_dev_rows_for_report() -> list[dict[str, str]]:
    aid = extract_pubchem_aid_csv()
    return [row for row in aid["dev_rows"] if row["sid"] in {"251911201", "252826949"}]


def parse_release_note(text: str) -> dict[str, Any]:
    def extract_number(pattern: str) -> int | None:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        return int(match.group(1).replace(",", "")) if match else None
    new_affinity = extract_number(r"Number of new affinity data\s*:\s*([0-9,]+)")
    new_compounds = extract_number(r"Number of compounds \(ligands\) new to BindingDB\s*:\s*([0-9,]+)")
    new_targets = extract_number(r"Number of Targets new to BindingDB\s*:\s*([0-9,]+)")
    new_chembl = extract_number(r"Number of new Entries\s*:\s*([0-9,]+)")
    target_section = text.split("New Targets:", 1)[1].split("Number of new Entries:", 1)[0]
    target_lines = [line.strip() for line in target_section.splitlines() if line.strip()]
    return {
        "number_of_new_affinity_data": new_affinity,
        "number_of_new_compounds": new_compounds,
        "number_of_new_targets": new_targets,
        "new_entries_chembl_release": new_chembl,
        "contains_ddah1_or_o94760_target": bool(re.search(r"\bDDAH1\b|\bO94760\b", text)),
        "new_target_lines": target_lines,
        "target_count_mentions": len(target_lines),
        "source_notes_date": "2026-12-23",
    }


def build_candidate_rows(
    frozen_meta: dict[str, Any],
    archive_comparison: dict[str, Any],
    ccds: dict[str, dict[str, Any]],
    pubchem_cids: dict[str, dict[str, Any]],
    pubchem_aid_rows: dict[str, dict[str, str]],
    pubchem_aid_summary: dict[str, Any],
    citations: dict[str, Any],
    prior_verdicts: list[dict[str, str]],
    prior_recovery: dict[str, Any],
) -> list[dict[str, Any]]:
    verdict_by_row = {row["row_number"]: row for row in prior_verdicts}
    recovery_by_record = {
        detail["record_ids"][0]: detail
        for detail in prior_recovery["bindingdb_recovered_audit"]["clean_groups_new_details"]
    }
    coord_match = {
        "3I4A": EXPECTED_FROZEN_CIFS["3I4A"][1] == sha256_file(LIVE_PRIMARY_DIR / "3I4A.cif.gz"),
        "2JAJ": EXPECTED_FROZEN_CIFS["2JAJ"][1] == sha256_file(LIVE_PRIMARY_DIR / "2JAJ.cif.gz"),
    }
    specs = [
        {
            "row_number": "410527",
            "bindingdb_record_id": "BDB:410527:Ki",
            "pdb_id": "3I4A",
            "comp_id": "LN5",
            "cid": "44593548",
            "sid": "252826949",
            "value_nM": 145000.0,
            "value_uM": 145.0,
            "label_raw": "1d;(8)",
            "compound_label_status": "UNKNOWN",
            "compound_label_evidence": (
                "BindingDB raw ligand label and PubChem SID synonym say 1d/(8); 2012 article full text/supplement "
                "remains inaccessible; 2009 paper labels 13=L-IPO/16=L-257 cannot be mixed with 2012 labels."
            ),
            "label_supported_by_abstract_or_patent": False,
            "group_id": "G4GROUP:31649e5a97693745d6ff",
            "mapped_contacts": 39,
        },
        {
            "row_number": "410529",
            "bindingdb_record_id": "BDB:410529:Ki",
            "pdb_id": "2JAJ",
            "comp_id": "D20",
            "cid": "11413609",
            "sid": "251911201",
            "value_nM": 13000.0,
            "value_uM": 13.0,
            "label_raw": "2a;L-257",
            "compound_label_status": "MATCH",
            "compound_label_evidence": (
                "Accessible 2012 abstract identifies 2a = N(omega)-(2-methoxyethyl)-L-arginine (L-257); patent US8921421 "
                "and PubChem synonym agree; 2012 publisher full text remains unavailable."
            ),
            "label_supported_by_abstract_or_patent": True,
            "group_id": "G4GROUP:5cfd1e4fbce6190a2090",
            "mapped_contacts": 40,
        },
    ]
    rows: list[dict[str, Any]] = []
    failed_live_checks: list[str] = []
    for spec in specs:
        row_number = spec["row_number"]
        ccd = ccds[spec["comp_id"]]
        cid = pubchem_cids[spec["cid"]]
        verdict = verdict_by_row[row_number]
        recovery = recovery_by_record[spec["bindingdb_record_id"]]
        prior_s_aid = "S_REPORTED_IN_PUBCHEM_AID_CSV_SMILES"
        live_ccd_smiles = extract_ccd(spec["comp_id"])["smiles_stereo_openeye"]
        stereo = classify_stereo_recheck(
            row_number=row_number,
            provided_inchikey=verdict["provided_inchikey"],
            prior_resolved_inchikey=verdict["rdkit_inchikey"],
            live_ccd_inchikey=ccd["inchikey"],
            live_pubchem_inchikey=cid["inchi_key"],
            coordinate_cif_matches_frozen=coord_match[spec["pdb_id"]],
            primary_article_fulltext_available=False,
            compound_label_status=spec["compound_label_status"],
        )
        if not stereo["live_structure_stereo_consistent"] or not stereo["coordinate_cif_matches_frozen"]:
            failed_live_checks.append(row_number)
        if ccd["inchikey"] != verdict["rdkit_inchikey"]:
            failed_live_checks.append(f"{row_number}:prior_structure_inchikey")
        live_aid = pubchem_aid_rows[spec["sid"]]
        row = {
            "row_number": row_number,
            "bindingdb_record_id": spec["bindingdb_record_id"],
            "source_id": "BindingDB_direct",
            "source_version": (
                "BindingDB_All_202612_tsv.zip (frozen archive Last-Modified 2026-12-10; live HEAD 2026-12-28 unchanged)"
            ),
            "source_archive_sha256": frozen_meta["archive"]["sha256"],
            "archive_live_metadata_status": archive_comparison["classification"],
            "record_doi": verdict["article_doi"],
            "record_pmid": str(verdict["pmid"]),
            "pdb_id": spec["pdb_id"],
            "pdb_ligand_comp_id": spec["comp_id"],
            "pdb_primary_citation_doi": extract_rcsb_entry(spec["pdb_id"])["citation_doi"],
            "pdb_primary_citation_pmid": extract_rcsb_entry(spec["pdb_id"])["citation_pmid"],
            "assay_type": "Ki",
            "assay_relation": "=",
            "value_nM": spec["value_nM"],
            "value_uM": spec["value_uM"],
            "unit_and_relation_status": (
                "EXACT_EQUALITY_Ki_nM_VERIFIED; no <, >, <=, >=, ~, IC50, EC50, Kd, kon/koff or thermodynamic substitution"
            ),
            "experimental_ph": float(verdict["ph"]) if verdict.get("ph") else None,
            "experimental_temperature_c": (
                float(re.search(r"-?\d+(?:\.\d+)?", verdict["temperature_c"]).group(0))
                if verdict.get("temperature_c")
                else None
            ),
            "experimental_conditions_summary": (
                f"pH {verdict.get('ph')}; 37 C; PubChem AID 1803038 description: colorimetric hDDAH-1 assay, "
                "50 mM potassium phosphate pH 7.4, NMMA substrate 50-1250 uM, 37 C 30 min"
            ),
            "assay_description_source": "PubChem AID 1803038 summary (BindingDB_8172_1)",
            "dedup_group_id": spec["group_id"],
            "dedup_status": (
                "UNIQUE_SINGLE_RECORD_CLEAN_GROUP_IN_FROZEN_RECOVERY; not in 14 conflict groups"
            ),
            "dedup_median_nM": recovery["median_nM"],
            "frozen_leakage_flags": recovery["leakage_flags"],
            "leakage_status": (
                "FROZEN_SCAN_EMPTY_FLAGS; NOTE external non-1801 / Protocol v2.1 section 5.1 exposure-policy decision "
                "(P1-08 K101-vs-96) remains owner-open and is not silently promoted"
            ),
            "strict_3d_status": (
                f"STRICT_3D_MATCH; ligand {spec['comp_id']} in {spec['pdb_id']}; contact_residues={spec['mapped_contacts']}; "
                "live and frozen CIF SHA256 identical"
            ),
            "license_status": "ELIGIBLE_UNDER_WHITELIST (BindingDB_direct CC BY 4.0); structural metadata also RCSB_PDB CC0",
            "provided_inchikey": verdict["provided_inchikey"],
            "provided_inchikey_stereo_status": stereo["provided_stereo_status"],
            "resolved_s_inchikey": verdict["rdkit_inchikey"],
            "live_ccd_inchikey": ccd["inchikey"],
            "live_pubchem_cid_inchikey": cid["inchi_key"],
            "live_pubchem_aid_smiles_inchikey_support": prior_s_aid,
            "live_ccd_chiral_atom_count": ccd["atom_count_chiral"],
            "live_ccd_smiles_stereo": live_ccd_smiles,
            "provided_vs_structure_key_mismatch": stereo["provided_vs_structure_key_mismatch"],
            "provided_key_still_differs_from_s_structure_key": True,
            "live_public_structure_stereo_verdict": stereo["live_public_structure_stereo_verdict"],
            "primary_2012_article_experimental_stereo_statement": stereo["primary_2012_article_experimental_stereo_statement"],
            "opposite_enantiomer_experimentally_proven": False,
            "reported_compound_labels": spec["label_raw"],
            "compound_label_status": spec["compound_label_status"],
            "compound_label_evidence": spec["compound_label_evidence"],
            "compound_label_supported_by_abstract_or_patent": spec["label_supported_by_abstract_or_patent"],
            "compound_label_primary_2012_fulltext_confirmed": False,
            "pubchem_aid_outcome": live_aid["outcome"],
            "pubchem_aid_standard_value_uM": live_aid["standard_value_uM"],
            "pubchem_aid_ki_nM": live_aid["ki_nM"],
            "disposition": "DEV_ONLY_NOT_PROMOTED",
            "g4_eligible_current_contract": False,
            "promotion_allowed": False,
            "actual_verified_formal_increment_ki": 0,
            "actual_verified_formal_increment_kd": 0,
            "evidence_reference": (
                "benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/p1_two_row_evidence.csv; "
                "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w1/p1_row_stereochemistry_verdicts.csv; "
                "live cache live_primary/rcsb_chemcomp_*.json + pubchem_*.json"
            ),
        }
        row["row_number"] = row_number
        row["status_interpretation"] = (
            "S-stereo structure corroborated by live RCSB CCD/3D and PubChem, but provided BindingDB key remains "
            "stereo-unspecified, original source-record conflict unresolved, 2012 primary article/label still UNKNOWN/"
            "UNCONFIRMED, and row remains DEV_ONLY with 0 formal gain."
        )
        rows.append(row)
    if failed_live_checks:
        raise ValueError(f"Live stereo recheck failed closed for: {failed_live_checks}")
    return rows


def candidate_csv_fields() -> list[str]:
    return [
        "row_number",
        "bindingdb_record_id",
        "source_id",
        "source_version",
        "source_archive_sha256",
        "archive_live_metadata_status",
        "record_doi",
        "record_pmid",
        "pdb_id",
        "pdb_ligand_comp_id",
        "pdb_primary_citation_doi",
        "pdb_primary_citation_pmid",
        "assay_type",
        "assay_relation",
        "value_nM",
        "value_uM",
        "unit_and_relation_status",
        "experimental_ph",
        "experimental_temperature_c",
        "experimental_conditions_summary",
        "assay_description_source",
        "dedup_group_id",
        "dedup_status",
        "dedup_median_nM",
        "frozen_leakage_flags",
        "leakage_status",
        "strict_3d_status",
        "license_status",
        "provided_inchikey",
        "provided_inchikey_stereo_status",
        "resolved_s_inchikey",
        "live_ccd_inchikey",
        "live_pubchem_cid_inchikey",
        "live_pubchem_aid_smiles_inchikey_support",
        "live_ccd_chiral_atom_count",
        "live_ccd_smiles_stereo",
        "provided_vs_structure_key_mismatch",
        "provided_key_still_differs_from_s_structure_key",
        "live_public_structure_stereo_verdict",
        "primary_2012_article_experimental_stereo_statement",
        "opposite_enantiomer_experimentally_proven",
        "reported_compound_labels",
        "compound_label_status",
        "compound_label_evidence",
        "compound_label_supported_by_abstract_or_patent",
        "compound_label_primary_2012_fulltext_confirmed",
        "pubchem_aid_outcome",
        "pubchem_aid_standard_value_uM",
        "pubchem_aid_ki_nM",
        "disposition",
        "g4_eligible_current_contract",
        "promotion_allowed",
        "actual_verified_formal_increment_ki",
        "actual_verified_formal_increment_kd",
        "status_interpretation",
        "evidence_reference",
    ]


def build_routes() -> list[dict[str, Any]]:
    routes = [
        {
            "route_id": "S258-R01",
            "route_group": "CURRENT_CONTRACT_LIVE_CHECK_NO_NEW_DATA",
            "route_label": "BindingDB direct public archive HEAD/MD5 check (current allowed source)",
            "source_id": "BindingDB_direct",
            "current_contract_status": "ALLOWED (CC BY 4.0)",
            "new_data_or_access_needed": "New post-cutoff archive release or new direct-affinity delta not present in frozen snapshot",
            "actual_check_performed_this_task": "YES: HEAD + MD5 sidecar GET + frozen download_meta comparison (2026-12-28)",
            "observed_result": (
                "HTTP 200; ETag W/\"594896669-1796923156921\", Last-Modified 2026-12-10 17:19:16 GMT, "
                "Content-Length 594,896,669 and MD5 sidecar identical to frozen 2026-12-26 snapshot; no new bytes"
            ),
            "classification": "ACTUAL_VERIFIED_ZERO_NEW_FORMAL_GAIN",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
            "candidate_or_hypothetical_status": "NO_CANDIDATE_GAIN_ON_THIS_ARCHIVE",
            "candidate_potential_Ki": "0 (from unchanged frozen archive)",
            "candidate_potential_Kd": "0 (from unchanged frozen archive)",
            "license_and_units": "BindingDB_direct CC BY 4.0; direct numeric Kd/Ki only; no IC50 substitution",
            "blocker_or_condition": "Archive unchanged; frozen snapshot already exhausted; no new download performed",
            "decision": "STOP_THIS_ARCHIVE_AND_MONITOR_FUTURE_RELEASE",
            "next_action_or_stop_criterion": (
                "Wait for an actual new BindingDB release plus owner-authorized bounded pilot; do not recount frozen data"
            ),
            "evidence_reference": "C01,C02; DOWNLOAD_META frozen SHA 4d8e...; live HEAD cache SHA e66c...",
        },
        {
            "route_id": "S258-R02",
            "route_group": "CURRENT_CONTRACT_LIVE_CHECK_METADATA_ONLY",
            "route_label": "BindingDB download catalog page metadata diff (current allowed source)",
            "source_id": "BindingDB_direct",
            "current_contract_status": "ALLOWED (CC BY 4.0)",
            "new_data_or_access_needed": "New direct-affinity release entry/archive link and full hash verification",
            "actual_check_performed_this_task": "YES: fetched catalog page, compared with frozen catalog",
            "observed_result": (
                "HTTP 200; 2 visible-line changes: MySQL dump size/date 248.74MB 2026-10-31 -> 0 Bytes 1969-12-31 "
                "(anomalous empty metadata) and PubMed ID mapping date 2026-12-26 -> 2026-12-27; main BindingDB_All "
                "links/dates unchanged"
            ),
            "classification": "ACTUAL_VERIFIED_ZERO_NEW_FORMAL_GAIN",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
            "candidate_or_hypothetical_status": "NON_AFFINITY_METADATA_CHANGE_ONLY_NO_CANDIDATE_GAIN",
            "candidate_potential_Ki": "0",
            "candidate_potential_Kd": "0",
            "license_and_units": "BindingDB_direct CC BY 4.0; metadata anomaly is not an affinity sample",
            "blocker_or_condition": "MySQL dump link reports 0 Bytes/1969 timestamp; cannot be treated as data; no new affinity file",
            "decision": "DO_NOT_COUNT_METADATA_CHANGE; RECORD_ANOMALY_FOR_OWNER",
            "next_action_or_stop_criterion": "Stop; report anomaly; recheck only if BindingDB publishes a non-empty new release",
            "evidence_reference": "C03; catalog diff exact 2 lines",
        },
        {
            "route_id": "S258-R03",
            "route_group": "CURRENT_CONTRACT_PRE_CUTOFF_WEBSITE_NOTE_ONLY",
            "route_label": "BindingDB release note BDB_rn2026-12-23 (website note, pre-cutoff link)",
            "source_id": "BindingDB_direct",
            "current_contract_status": "ALLOWED source but note is not a new downloadable archive delta",
            "new_data_or_access_needed": "Actual delta archive/records for release-note entries with target DDAH1; not available here",
            "actual_check_performed_this_task": "YES: fetched release note text (5,421 B; live catalog already linked it before frozen snapshot)",
            "observed_result": (
                "11,057 new affinity data / 7,050 compounds / 9 new targets / 52 new patent entries; new target list has "
                "0 DDAH1/O94760; archive unchanged; no delta file"
            ),
            "classification": "CANDIDATE_REFERENCE_ONLY_ZERO_ACTUAL_GAIN",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
            "candidate_or_hypothetical_status": "NO_QUANTIFIABLE_CANDIDATE_FOR_DDAH1_FROM_THIS_NOTE",
            "candidate_potential_Ki": "UNKNOWN (not counted; no delta records)",
            "candidate_potential_Kd": "UNKNOWN (not counted; no delta records)",
            "license_and_units": "BindingDB_direct CC BY 4.0 if records were downloadable; no records obtained",
            "blocker_or_condition": "Only aggregate counts in note; no per-record file; archive Last-Modified 2026-12-10 unchanged; 0 DDAH1 targets named",
            "decision": "RECORD_AS_FROZEN_AWARE_CONTEXT_NOT_NEW_GAIN",
            "next_action_or_stop_criterion": "Stop counting until a new archive/delta is published and independently hashed/audited",
            "evidence_reference": "C04; release note cache SHA 113b...",
        },
        {
            "route_id": "S258-R04",
            "route_group": "CURRENT_CONTRACT_VERIFICATION_PROBE_LIVE",
            "route_label": "BindingDB REST getLigandsByPDBs small targeted verification query (3I4A,2JAJ)",
            "source_id": "BindingDB_REST",
            "current_contract_status": "Accessible public verification endpoint; BindingDB direct data license CC BY 4.0; not a release dataset",
            "new_data_or_access_needed": "Only verification of already-known DEV rows; new eligible samples require separate release and contract audit",
            "actual_check_performed_this_task": "YES: one bounded query (cutoff=1000000, identity=100, response JSON; 36,897 B cache)",
            "observed_result": (
                "HTTP 200; 129 affinity items for 3I4A/2JAJ; 13 rows PMID 21740101; monomers 152699 (Ki 1.45e5) and 141899 "
                "(Ki 1.3e4) present; raw SMILES carry |r| relative stereo flag; 1 extra empty-PMID DOI (10.7270/Q2GH9GP9) "
                "row for monomer 141899; response has no release/version field"
            ),
            "classification": "ACTUAL_VERIFIED_ZERO_NEW_FORMAL_GAIN",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
            "candidate_or_hypothetical_status": "EXISTING_2_DEV_ROWS_CONFIRMED_NOT_NEW_SAMPLES",
            "candidate_potential_Ki": "0 new (2 existing DEV rows still unresolved)",
            "candidate_potential_Kd": "0 new",
            "license_and_units": "BindingDB direct values Ki nM (raw 1.45e+5 / 1.3e+4); retained explicit |r| flag; no pH/temperature in this endpoint",
            "blocker_or_condition": "Endpoint is verification-only, lacks release version, pH/temp/release coverage, and cannot be bulk-harvested; provided keys remain unspecified/conflict",
            "decision": "USE_ONLY_AS_TARGETED_VERIFICATION; DO_NOT_INGEST_AS_NEW_RELEASE",
            "next_action_or_stop_criterion": "Stop unless owner authorizes a bounded protocol for endpoint use; no new candidates claimed",
            "evidence_reference": "bindingdb_rest_pdb_3I4A_2JAJ.json SHA 0f2b...; REST docs SHA 2c17...",
        },
        {
            "route_id": "S258-R05",
            "route_group": "CURRENT_CONTRACT_FUTURE_DATA_OWNER_DECISION",
            "route_label": "Future BindingDB direct release prospective reacquisition (next actual archive/delta)",
            "source_id": "BindingDB_direct",
            "current_contract_status": "ALLOWED license (CC BY 4.0) but new download/collection not authorized in this task",
            "new_data_or_access_needed": "Owner authorization for bounded future download and complete leakage/3D/dedup audit",
            "actual_check_performed_this_task": "NO new archive download; metadata/HEAD only confirmed current archive unchanged",
            "observed_result": "Potential future gain unknown; 2026-12-23 note has no DDAH1 targets; no evidence future release closes 198/200 gap",
            "classification": "CANDIDATE_ONLY_UNQUANTIFIED_NOT_COUNTED",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
            "candidate_or_hypothetical_status": "PROSPECTIVE_CANDIDATE_ROUTE_UNVERIFIED_UNQUANTIFIED",
            "candidate_potential_Ki": "UNKNOWN_NOT_COUNTED",
            "candidate_potential_Kd": "UNKNOWN_NOT_COUNTED",
            "license_and_units": "BindingDB_direct CC BY 4.0; direct numeric Kd/Ki only; pH 5-9/temp 4-45/3D/leakage/dedup rules retained",
            "blocker_or_condition": "No new archive; large download/audit budget and owner approval absent; even optimistic unknown yield far below 200 floor unproven",
            "decision": "OWNER_DECISION_REQUIRED_FOR_FUTURE_BOUNDED_PILOT_ONLY",
            "next_action_or_stop_criterion": "Stop now; future owner-approved small pilot only if a real new release appears",
            "evidence_reference": "C01,C02,C04; Stage 2.5.7 CC-03 route",
        },
        {
            "route_id": "S258-R06",
            "route_group": "CURRENT_CONTRACT_STRUCTURE_METADATA_ONLY",
            "route_label": "RCSB PDB current CCD + CIF live stereo/structure check for 3I4A/LN5 and 2JAJ/D20",
            "source_id": "RCSB_PDB",
            "current_contract_status": "ALLOWED structure source (CC0 1.0) but NO affinity values",
            "new_data_or_access_needed": "Independent direct affinity measurement linked to a whitelisted source; none provided by RCSB",
            "actual_check_performed_this_task": "YES: 4 REST GETs (CCD/entry) + 2 CIF downloads; compared with frozen CIF hashes",
            "observed_result": (
                "All HTTP 200; CCD LN5 key ZYIBCZWVLDODOL-LURJTMIESA-N; D20 key XMBSMMCPKFDGEO-ZETCQYMHSA-N; "
                "live CIFs byte-identical to frozen 3I4A/2JAJ; entries cite 10.1021/bi9007098/19663506 and "
                "10.1038/nm1543/17273169; no affinity values"
            ),
            "classification": "ACTUAL_VERIFIED_ZERO_NEW_FORMAL_GAIN",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
            "candidate_or_hypothetical_status": "NO_AFFINITY_SAMPLE_FROM_STRUCTURE_SOURCE",
            "candidate_potential_Ki": "0",
            "candidate_potential_Kd": "0",
            "license_and_units": "RCSB_PDB CC0 1.0; structural/CCD descriptors only",
            "blocker_or_condition": "No direct affinity value; cannot add Ki/Kd samples; only corroborates S absolute stereochemistry of the two DEV structures",
            "decision": "KEEP_AS_STRUCTURE_ONLY_CORROBORATION; DO_NOT_COUNT_AS_AFFINITY",
            "next_action_or_stop_criterion": "Stop; require independent whitelisted direct affinity record for formal count",
            "evidence_reference": "C05-C08; live CCD/entry/CIF cache hashes",
        },
        {
            "route_id": "S258-R07",
            "route_group": "CURRENT_CONTRACT_AUXILIARY_ONLY",
            "route_label": "PubChem CID/SID/AID live stereo/metadata recheck for 44593548/11413609 and AID 1803038",
            "source_id": "PubChem",
            "current_contract_status": "AUXILIARY metadata only; NOT an allowed affinity source in frozen contract whitelist",
            "new_data_or_access_needed": "Primary direct affinity source; PubChem AID 1803038 is BindingDB-derived and not independent",
            "actual_check_performed_this_task": "YES: CID/SID property and AID summary/CSV small GETs",
            "observed_result": (
                "All HTTP 200; CID keys S match CCD; SID synonyms include BDBM152699/BDBM141899; AID Version 3 Rev 1, "
                "13 SID all/1 active/12 inactive; CSV same 13 rows, DEV rows SID 252826949 Ki 145000 nM and SID "
                "251911201 Ki 13000 nM, target O94760"
            ),
            "classification": "ACTUAL_VERIFIED_ZERO_NEW_FORMAL_GAIN",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
            "candidate_or_hypothetical_status": "AUXILIARY_CORROBORATION_ONLY_NO_NEW_AFFINITY_SAMPLES",
            "candidate_potential_Ki": "0",
            "candidate_potential_Kd": "0",
            "license_and_units": "PubChem auxiliary metadata; not in contract license whitelist as affinity source; BindingDB-derived values",
            "blocker_or_condition": "Not primary/independent and outside whitelist; recorded Ki values are same DEV rows; no new rows",
            "decision": "AUXILIARY_ONLY_NO_AFFINITY_GAIN; NO PROMOTION",
            "next_action_or_stop_criterion": "Stop; do not substitute PubChem AID count for BindingDB direct source verification",
            "evidence_reference": "C09-C14; live PubChem cache hashes",
        },
        {
            "route_id": "S258-R08",
            "route_group": "CURRENT_CONTRACT_BIBLIOGRAPHIC_ONLY",
            "route_label": "PubMed/Crossref/EuropePMC live metadata check for PMID 21740101 / DOI 10.3109/14756366.2011.573480",
            "source_id": "PubMed_Crossref_EuropePMC",
            "current_contract_status": "Bibliographic metadata only; no affinity rows",
            "new_data_or_access_needed": "Open full text/supplement to confirm 2012 labels and experimental stereo statement; unavailable",
            "actual_check_performed_this_task": "YES: PubMed esummary, Crossref work, EuropePMC search GETs",
            "observed_result": (
                "All HTTP 200; PubMed and Crossref byte-identical to frozen caches; EuropePMC isOpenAccess=N, inPMC=N, "
                "hasPDF=N, hasSuppl=N; same PMID/DOI record; no full text/supplement"
            ),
            "classification": "ACTUAL_VERIFIED_ZERO_NEW_FORMAL_GAIN",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
            "candidate_or_hypothetical_status": "NO_NEW_SAMPLE_FROM_BIBLIOGRAPHIC_CHECK",
            "candidate_potential_Ki": "0",
            "candidate_potential_Kd": "0",
            "license_and_units": "Citation metadata; no data rows obtained; OA status false",
            "blocker_or_condition": "No OA full text/supplement; cannot resolve compound labels or original article experimental stereo statement",
            "decision": "RECORD_UNCONFIRMED_LABEL_AND_UNRESOLVED_STEREO_PRIMARY_STATEMENT",
            "next_action_or_stop_criterion": "Stop; require authorized publisher/library access or owner decision",
            "evidence_reference": "C15-C17; citation extraction",
        },
        {
            "route_id": "S258-R09",
            "route_group": "CURRENT_CONTRACT_BLOCKED_PRIMARY_ARTICLE_ACCESS",
            "route_label": "2012 publisher full text/supplement for 410527 label 1d/(8) and original stereo statement",
            "source_id": "Publisher_TaylorFrancis",
            "current_contract_status": "Not accessible; prior publisher request HTTP 403",
            "new_data_or_access_needed": "Institutional/authorized full-text access or author-provided document (no auth/payment/bypass allowed)",
            "actual_check_performed_this_task": "NO retry of blocked URL (prior Stage 2.5.4 403 retained); EuropePMC checked OA=N",
            "observed_result": "No full text/supplement; 410527 label 1d/(8) remains UNKNOWN; 410529 label 2a/L-257 supported by abstract/patent only; original experimental stereo statement UNCONFIRMED for both",
            "classification": "CANDIDATE_EVIDENCE_ROUTE_BLOCKED_UNRESOLVED",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
            "candidate_or_hypothetical_status": "NO_NEW_SAMPLE; WOULD_ONLY_RESOLVE_LABEL_OR_PRIMARY_STATEMENT_FOR_EXISTING_2_DEV_ROWS",
            "candidate_potential_Ki": "0 new rows; at most could inform owner decision on existing 2 DEV Ki rows (not counted)",
            "candidate_potential_Kd": "0",
            "license_and_units": "Publisher content; BindingDB direct rows remain Ki nM equality; no promotion without primary confirmation + owner decision",
            "blocker_or_condition": "Publisher access blocked (403); no OA copy; primary stereo/label documentation insufficient",
            "decision": "STOP_UNRESOLVED; PRESERVE_UNKNOWN; NO DEV PROMOTION",
            "next_action_or_stop_criterion": "Owner/library obtains licensed full text; otherwise stop; never infer opposite enantiomer or label",
            "evidence_reference": "C18; Stage 2.5.4/2.5.5 two-row evidence",
        },
        {
            "route_id": "S258-R10",
            "route_group": "FROZEN_REJECTED_REFERENCE_NOT_RECOUNTED",
            "route_label": "ChEMBL final 15 groups (already rejected by license AND binding-site similarity; do not repeat aggregation)",
            "source_id": "ChEMBL_37",
            "current_contract_status": "REJECTED (CC BY-SA 3.0; all 15 binding-site flagged; ligand overlap 1; PDB exposure 2)",
            "new_data_or_access_needed": "Would require license change + leakage rule change + new primary resolution/dedup/exposure/split audit",
            "actual_check_performed_this_task": "NO re-aggregation or live re-query; frozen reference read only",
            "observed_result": "Frozen reference: 0 clean groups from final 15; no addition to formal Ki 2/200, Kd 0/200; not recounted",
            "classification": "FROZEN_REFERENCE_EXCLUDED_NOT_COUNTED",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
            "candidate_or_hypothetical_status": "HYPOTHETICAL_ONLY_IF_CONTRACT_CHANGED; NOT_NEW_ACQUISITION",
            "candidate_potential_Ki": "0 (direct Ki none in final 15); hypothetical Kd at most 13-15 only if license+leakage rules rewritten",
            "candidate_potential_Kd": "13_to_15_HYPOTHETICAL_NOT_COUNTED_ONLY_IF_OWNER_REWRITES_CONTRACT",
            "license_and_units": "CC BY-SA 3.0 rejected; would violate current license whitelist; no IC50/kinetic conversion",
            "blocker_or_condition": "License and binding-site leakage (plus 1 ligand overlap, 2 PDB exposure); no clean group; owner policy change required",
            "decision": "DO_NOT_RECOUNT_OR_PROMOTE; OWNER_ONLY_POLICY_DECISION",
            "next_action_or_stop_criterion": "Stop under current contract; repeated aggregation prohibited by task",
            "evidence_reference": "Stage 2.5.7 final15 ledger; frozen references in prior summary",
        },
        {
            "route_id": "S258-R11",
            "route_group": "OUTSIDE_WHITELIST_OR_ACCESS_GATED_CANDIDATE_ONLY",
            "route_label": "Other public sources (GtoPdb/PDBbind+/PDBbind legacy/DrugBank/BioLiP/HiQBind/PDSP/Binding_MOAD) and patent/literature beyond OA",
            "source_id": "multiple_outside_whitelist_or_gated",
            "current_contract_status": "NOT ALLOWED or access-gated under frozen contract (no login/registration/payment/bypass allowed)",
            "new_data_or_access_needed": "Owner license decision and authorized access + direct Ki/Kd pH/temp/3D/leakage audit; not authorized here",
            "actual_check_performed_this_task": "NO new probes; prior frozen 2.5.4/2.5.6 access evidence retained (401/403/404, license/noncommercial/paywall etc.)",
            "observed_result": "0 rows acquired; prior frozen routes show no accessible whitelisted new samples; access restrictions unresolved",
            "classification": "CANDIDATE_ONLY_UNQUANTIFIED_ZERO_ACTUAL_GAIN",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
            "candidate_or_hypothetical_status": "UNVERIFIED_OUTSIDE_WHITELIST_CANDIDATE_NOT_COUNTED",
            "candidate_potential_Ki": "UNKNOWN (unquantified; no acquisition)",
            "candidate_potential_Kd": "UNKNOWN (unquantified; no acquisition)",
            "license_and_units": "Outside allowed BindingDB_direct/RCSB_PDB whitelist or restricted terms; not currently usable for formal G4 samples",
            "blocker_or_condition": "License whitelist, login/API key/payment/403/challenge, noncommercial-only, or secondary aggregation without primary evidence",
            "decision": "STOP; OWNER_LICENSE_AND_ACCESS_DECISION_ONLY; NO CREDENTIALS OR PAYMENT",
            "next_action_or_stop_criterion": "Do not retry blocked URLs or bypass; only owner-authorized bounded pilot with contractual permission",
            "evidence_reference": "C20; Stage 2.5.6 public_source_verification_and_reacquisition.csv; Stage 2.5.4 access log",
        },
        {
            "route_id": "S258-R12",
            "route_group": "EXISTING_DATA_RESOLUTION_ONLY_NOT_NEW_ACQUISITION",
            "route_label": "Resolve existing 2 DEV rows + BindingDB conflict union (18 Ki/1 Kd) + ChEMBL conflicts under existing data only",
            "source_id": "existing_frozen_db_conflicts",
            "current_contract_status": "Not eligible now; conflict/dev rows excluded by frozen rules; primary verification missing",
            "new_data_or_access_needed": "Primary records/manuscripts for conflicts; owner decision on dev promotion; new evidence beyond current snapshot",
            "actual_check_performed_this_task": "NO new resolution beyond live updates on 2 DEV rows; frozen conflict counts referenced only",
            "observed_result": (
                "2 DEV rows remain DEV_ONLY (formal 0); conflict union hypothetical S2 upper bound = +20 Ki/+4 Kd combined "
                "(still 198/200 Ki and 196/200 Kd short); conflicts not selected/promoted by preference"
            ),
            "classification": "HYPOTHETICAL_EXISTING_DATA_ONLY_NOT_COUNTED",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
            "candidate_or_hypothetical_status": "HYPOTHETICAL_UPPER_BOUND_IF_ALL_CONFLICTS_RESOLVED_NOT_ACTUAL",
            "candidate_potential_Ki": "20 (combined optimistic hypothetical incl 2 dev + 18 conflict) NOT COUNTED",
            "candidate_potential_Kd": "4 (combined optimistic hypothetical incl 1 BindingDB + 3 ChEMBL conflict) NOT COUNTED",
            "license_and_units": "BindingDB direct allowed but unresolved primary records; ChEMBL part rejected license; units/relations must stay direct numeric Kd/Ki",
            "blocker_or_condition": "No primary evidence resolving conflicts; dev promotion not allowed; ChEMBL license/leakage; hypothetical even if resolved cannot close 200 floor",
            "decision": "DO_NOT_COUNT_EXISTING_DATA_REARRANGEMENT_AS_NEW_ACQUISITION",
            "next_action_or_stop_criterion": "Stop; new primary records/owner decisions required; not a standalone closure route",
            "evidence_reference": "Stage 2.5.7 scenario table; Stage 2.5 baseline/recovery conflict groups; this task live DEV recheck",
        },
        {
            "route_id": "S258-R13",
            "route_group": "POLICY_OR_CONTRACT_CHANGE_DEPENDENT_PROHIBITED",
            "route_label": "Any contract/license/leakage/IC50/dev-promotion/dedup criteria relaxation",
            "source_id": "policy_change",
            "current_contract_status": "PROHIBITED under frozen Protocol v2.2 / G4 contract; no change in this task",
            "new_data_or_access_needed": "Owner protocol/license amendment (not requested/authorized here)",
            "actual_check_performed_this_task": "NO policy change, no threshold relaxation, no promotion; all claim flags remain false",
            "observed_result": "No candidate promoted; official K=101, Ki 2/200, Kd 0/200 unchanged; G4/G6 BLOCKED",
            "classification": "CONTRACT_CHANGE_DEPENDENT_HYPOTHETICAL_NOT_COUNTED",
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
            "candidate_or_hypothetical_status": "HYPOTHETICAL_CONTRACT_CHANGE_ONLY_NOT_ACTUAL",
            "candidate_potential_Ki": "UNKNOWN/NOT_COUNTED",
            "candidate_potential_Kd": "UNKNOWN/NOT_COUNTED",
            "license_and_units": "Frozen contract unchanged: allowed = BindingDB_direct (CC BY 4.0), RCSB_PDB (CC0 structure); direct numeric Kd/Ki equality only; no IC50",
            "blocker_or_condition": "Changing license/leakage/pH/temp/IC50/dedup/dev rules requires owner decision and new independent audit; still no evidence closes 198 gap",
            "decision": "NOT_AUTHORIZED_AND_NOT_PERFORMED",
            "next_action_or_stop_criterion": "Stop; do not propose relaxing criteria as a substitute for real new eligible experimental affinity samples",
            "evidence_reference": "frozen contract SHA 249b...; assertion flags",
        },
    ]
    return routes


def route_csv_fields() -> list[str]:
    return [
        "route_id",
        "route_group",
        "route_label",
        "source_id",
        "current_contract_status",
        "new_data_or_access_needed",
        "actual_check_performed_this_task",
        "observed_result",
        "classification",
        "actual_verified_new_formal_Ki",
        "actual_verified_new_formal_Kd",
        "candidate_or_hypothetical_status",
        "candidate_potential_Ki",
        "candidate_potential_Kd",
        "license_and_units",
        "blocker_or_condition",
        "decision",
        "next_action_or_stop_criterion",
        "evidence_reference",
    ]


def build_denominator_ledger(
    frozen_meta: dict[str, Any],
    catalog_result: dict[str, Any],
    release_note: dict[str, Any],
    rest_probe: dict[str, Any],
    aid_csv: dict[str, Any],
    live_log: list[dict[str, Any]],
    candidate_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    return [
        {
            "ledger_id": "D01",
            "stage": "G4_official_frozen_baseline",
            "source_id": "BindingDB_direct + RCSB_PDB (frozen Stage 2.5)",
            "unit": "formal independent-eval samples",
            "denominator_definition": "official floor 200 Ki + 200 Kd independent eval",
            "denominator_count": 400,
            "retained_or_verified_count": "Ki 2 / Kd 0",
            "excluded_or_dropped_count": "Ki 198 / Kd 200 shortfall",
            "exclusion_reason_or_scope": "official Stage 1.4 baseline frozen: Tier-A Ki=2, Kd=0; G4 BLOCKED",
            "status": "OFFICIAL_BASELINE_UNCHANGED",
            "actual_formal_Ki_gain": 0,
            "actual_formal_Kd_gain": 0,
            "evidence_reference": "step11_stage2_5 baseline JSON SHA 8e29...; g4_gate_result",
        },
        {
            "ledger_id": "D02",
            "stage": "BindingDB_frozen_snapshot_funnel_reference_only",
            "source_id": "BindingDB_direct",
            "unit": "frozen BindingDB numeric/strict/clean groups (NOT re-extracted in 2.5.8)",
            "denominator_definition": "frozen snapshot numeric rows and resulting clean groups",
            "denominator_count": 9999,
            "retained_or_verified_count": "9,967 RDKit valid -> strict summary 568 rows/553 valid/548 valid rows; 381 kept groups +14 conflicts = 395; clean 6 (4 baseline overlap + 2 new DEV_ONLY)",
            "excluded_or_dropped_count": "12,432 rejected rows before numeric; 371 strict invalid records; 14 conflicts; clean new 2 are DEV_ONLY not formal",
            "exclusion_reason_or_scope": "frozen Stage 2.5.2 reference; new formal increment 0; do not recount as new",
            "status": "FROZEN_REFERENCE_EXHAUSTED_NOT_REEXTRACTED",
            "actual_formal_Ki_gain": 0,
            "actual_formal_Kd_gain": 0,
            "evidence_reference": "step11_stage2_5_2 JSON SHA ca62...; recovery audit",
        },
        {
            "ledger_id": "D03",
            "stage": "ChEMBL_frozen_reference_not_reaggregated",
            "source_id": "ChEMBL_37",
            "unit": "frozen ChEMBL activity groups (reference only; task prohibits recount)",
            "denominator_definition": "2,064 screening rows -> 406 Kd accepted -> 37 strict3D -> 18 groups -> 15 kept +3 conflict",
            "denominator_count": 2064,
            "retained_or_verified_count": "15 kept groups frozen reference; 0 license-eligible; 0 leakage-clean",
            "excluded_or_dropped_count": "1,658 screening excluded; 369 strict invalid; 3 conflict groups; all 15 kept rejected by CC BY-SA + binding-site leakage",
            "exclusion_reason_or_scope": "frozen rejected reference only; NOT re-aggregated in 2.5.8",
            "status": "FROZEN_REFERENCE_ONLY_REJECTED",
            "actual_formal_Ki_gain": 0,
            "actual_formal_Kd_gain": 0,
            "evidence_reference": "Stage 2.5.1/2.5.2 frozen JSON; Stage 2.5.7 final15 ledger",
        },
        {
            "ledger_id": "D04",
            "stage": "BindingDB_live_archive_metadata_comparison",
            "source_id": "BindingDB_direct",
            "unit": "archive files/metadata fields compared",
            "denominator_definition": "frozen 2026-12-26 archive metadata vs live 2026-12-28 HEAD/MD5",
            "denominator_count": 1,
            "retained_or_verified_count": "identical ETag/Last-Modified/Content-Length/MD5 sidecar/status",
            "excluded_or_dropped_count": "0 new archive bytes; 0 new rows admitted",
            "exclusion_reason_or_scope": "no new release; archive unchanged; no body re-downloaded",
            "status": "NO_NEW_DATA",
            "actual_formal_Ki_gain": 0,
            "actual_formal_Kd_gain": 0,
            "evidence_reference": "C01/C02; frozen download_meta SHA 4d8e...; live cache hashes",
        },
        {
            "ledger_id": "D05",
            "stage": "BindingDB_live_catalog_metadata_diff",
            "source_id": "BindingDB_direct",
            "unit": "visible catalog text lines changed",
            "denominator_definition": "catalog page visible-line diff",
            "denominator_count": catalog_result["change_count"],
            "retained_or_verified_count": f"{len(catalog_result['known_non_affinity_changes'])} known non-affinity metadata changes",
            "excluded_or_dropped_count": "0 new affinity release/archive entries",
            "exclusion_reason_or_scope": "MySQL dump size/date anomaly + PubMed mapping date; no new affinity rows",
            "status": "METADATA_ONLY_ANOMALY_NO_GAIN",
            "actual_formal_Ki_gain": 0,
            "actual_formal_Kd_gain": 0,
            "evidence_reference": "C03; exact 2-line catalog diff",
        },
        {
            "ledger_id": "D06",
            "stage": "BindingDB_live_release_note_2026_12_23",
            "source_id": "BindingDB_direct",
            "unit": "aggregate website note items (not per-record downloadable samples)",
            "denominator_definition": "note counts: new affinity data 11,057; new compounds 7,050; new targets 9; new targets DDAH1 0",
            "denominator_count": release_note["number_of_new_affinity_data"] or 0,
            "retained_or_verified_count": "0 DDAH1 targets; 0 download delta; archive unchanged",
            "excluded_or_dropped_count": "11,057 aggregate affinity mentions not admitted as rows (no record-level file/delta; pre-cutoff link)",
            "exclusion_reason_or_scope": "aggregate note cannot establish eligible rows; not new archive; do not invent counts",
            "status": "NOTE_REFERENCE_ONLY_ZERO_ADMISSIBLE",
            "actual_formal_Ki_gain": 0,
            "actual_formal_Kd_gain": 0,
            "evidence_reference": "C04; release note cache SHA 113b...",
        },
        {
            "ledger_id": "D07",
            "stage": "BindingDB_REST_targeted_probe",
            "source_id": "BindingDB_REST",
            "unit": "affinity items returned for 3I4A,2JAJ query (verification only)",
            "denominator_definition": "REST items returned (bounded query) vs PMID 21740101 rows and DEV monomers",
            "denominator_count": rest_probe["affinity_item_count"],
            "retained_or_verified_count": (
                f"13 PMID 21740101 rows; monomers 152699+141899 present; 2 DEV rows confirmed; "
                f"{rest_probe['raw_smiles_with_relative_stereo_flag__r___count']} raw |r| SMILES rows"
            ),
            "excluded_or_dropped_count": "127 non-PMID-21740101 items not admitted; 2 DEV rows not promoted; 0 new formal",
            "exclusion_reason_or_scope": "verification probe only, no release version, protocol/dedup/exposure unresolved; not bulk download",
            "status": "VERIFICATION_ONLY_NO_NEW_ELIGIBLE",
            "actual_formal_Ki_gain": 0,
            "actual_formal_Kd_gain": 0,
            "evidence_reference": "BDB REST probe JSON SHA 0f2b...; cache log BDB-LIVE-07",
        },
        {
            "ledger_id": "D08",
            "stage": "public_primary_sources_live_check",
            "source_id": "RCSB_PDB, PubChem, PubMed, Crossref, EuropePMC, publisher",
            "unit": "live GET requests and rows/compounds rechecked",
            "denominator_definition": f"{len(live_log)} live log entries (7 BindingDB + 15 primary GETs); 2 compound rows rechecked",
            "denominator_count": len(live_log),
            "retained_or_verified_count": (
                f"2/2 rows have live S structure corroboration (CCD/3D/PubChem); AID CSV {aid_csv['total_data_rows']} rows; "
                "2/2 DEV rows still not promoted; 0/2 primary 2012 experimental stereo statements confirmed"
            ),
            "excluded_or_dropped_count": "0 new affinity rows/samples admitted; 1 label UNKNOWN, 1 label MATCH (abstract/patent only)",
            "exclusion_reason_or_scope": "structure/metadata/citation checks do not supply new affinity samples; primary 2012 fulltext inaccessible; PubChem not whitelisted affinity source",
            "status": "PRIMARY_METADATA_STEREO_CORROBORATION_ONLY",
            "actual_formal_Ki_gain": 0,
            "actual_formal_Kd_gain": 0,
            "evidence_reference": "live source log CSV; candidate verification CSV; C05-C18",
        },
        {
            "ledger_id": "D09",
            "stage": "DEV_ONLY_candidate_rows",
            "source_id": "BindingDB_direct",
            "unit": "existing DEV_ONLY candidate rows",
            "denominator_definition": "2 candidate rows (410527, 410529)",
            "denominator_count": 2,
            "retained_or_verified_count": "2/2 confirmed present in BindingDB live REST and PubChem; 2/2 S structure corroborated live",
            "excluded_or_dropped_count": "2/2 remain ineligible/dev-only; formal increment 0",
            "exclusion_reason_or_scope": "provided BindingDB keys stereo-unspecified vs S structure; original conflict unresolved; primary 2012 fulltext stereo/label incomplete (410527 label UNKNOWN); external exposure policy P1-08 open",
            "status": "DEV_ONLY_NOT_PROMOTED_UNRESOLVED_CONFLICT",
            "actual_formal_Ki_gain": 0,
            "actual_formal_Kd_gain": 0,
            "evidence_reference": "candidate verification table rows 410527/410529",
        },
        {
            "ledger_id": "D10",
            "stage": "final_actual_verified_increment",
            "source_id": "all_public_checks_this_task",
            "unit": "formal independent-eval samples",
            "denominator_definition": "new actual verified formal samples added to G4",
            "denominator_count": 0,
            "retained_or_verified_count": "0 new formal Ki; 0 new formal Kd; official remains Ki 2/200, Kd 0/200; K=101",
            "excluded_or_dropped_count": "0 eligible new samples admitted; hypothetical/candidate counts explicitly not counted",
            "exclusion_reason_or_scope": "archive unchanged; no new direct affinity rows; only metadata/structure/stereo confirmation; no promotion",
            "status": "ZERO_ACTUAL_VERIFIED_NEW_FORMAL_GAIN",
            "actual_formal_Ki_gain": 0,
            "actual_formal_Kd_gain": 0,
            "evidence_reference": "aggregate of D01-D09; candidate rows all 0",
        },
    ]


def denominator_csv_fields() -> list[str]:
    return [
        "ledger_id",
        "stage",
        "source_id",
        "unit",
        "denominator_definition",
        "denominator_count",
        "retained_or_verified_count",
        "excluded_or_dropped_count",
        "exclusion_reason_or_scope",
        "status",
        "actual_formal_Ki_gain",
        "actual_formal_Kd_gain",
        "evidence_reference",
    ]


def build_markdown(evidence: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# Stage 2.5.8 W1 — G4 public affinity acquisition probe and primary-source stereochemistry recheck")
    lines.append("")
    lines.append(f"- Schema: `{evidence['schema_id']}`")
    lines.append(f"- Generated: `{evidence['generated_at_utc']}`")
    lines.append(f"- Branch/base: `{evidence['branch']}` / `{evidence['base_commit']}`")
    lines.append(f"- Scope: {evidence['task_scope']}")
    lines.append("")
    lines.append("## 1. Executive summary")
    lines.append("")
    lines.append(
        "- **Actual verified formal increment: Ki 0 / Kd 0.** Official totals remain **Ki 2/200**, **Kd 0/200**; "
        "shortfalls 198/200 and 200/200; G4/G6 BLOCKED; K=101; all five claim flags false; locked_v1 absent."
    )
    lines.append(
        "- BindingDB public archive `BindingDB_All_202612_tsv.zip` was checked by HEAD and MD5 sidecar on 2026-12-28: "
        "identical ETag/Last-Modified/Content-Length/MD5 to the frozen 2026-12-26 snapshot — **no new archive bytes, no new rows**."
    )
    lines.append(
        "- BindingDB download catalog page has only 2 visible-line changes vs frozen: an anomalous MySQL dump entry "
        "(`248.74 MB, updated 2026-10-31` → `0 Bytes, updated 1969-12-31`) and PubMed ID mapping date `2026-12-26` → "
        "`2026-12-27`. No new affinity download/release link; no admissible new samples."
    )
    lines.append(
        "- Latest release note (2026-12-23) was already linked in the frozen catalog: 11,057 new affinity data / 7,050 "
        "compounds / 9 targets / 0 DDAH1 target. It is aggregate website text with no delta file and the archive is unchanged; "
        "not counted."
    )
    lines.append(
        "- A bounded BindingDB REST query (`getLigandsByPDBs`, 3I4A+2JAJ) returned 129 items incl. 13 rows from PMID 21740101; "
        "monomers 152699/141899 verified present, both with raw `|r|` SMILES; this is verification only, not a new release."
    )
    lines.append(
        "- Live RCSB CCD/3D + PubChem rechecks confirm the **S absolute structure** for LN5/3I4A (410527) and D20/2JAJ (410529), "
        "but the provided BindingDB InChIKeys remain stereo-unspecified (`...-UHFFFAOYSA-N`) vs the S structure (`...-LURJTMIESA-N` "
        "and `...-ZETCQYMHSA-N`). The source-record key conflict remains unresolved, and the 2012 primary article/stereo statement "
        "remains UNCONFIRMED (EuropePMC OA=N); 410527 label `1d/(8)` remains UNKNOWN, 410529 label `2a/L-257` is MATCH from "
        "abstract/patent only. Both stay **DEV_ONLY_NOT_PROMOTED**, formal increment 0."
    )
    lines.append(
        "- No public route checked under the current contract yields any new eligible formal sample. ChEMBL final 15 groups "
        "were not re-aggregated (already rejected by CC BY-SA 3.0 and binding-site similarity); hypothetical conflict/contract "
        "routes are recorded separately and not counted. Closing 198 Ki / 200 Kd requires new eligible experimental affinity "
        "samples plus owner license/policy decisions, not further metadata or re-arrangement of existing rows."
    )
    lines.append("")
    lines.append("## 2. Frozen baseline and invariants")
    lines.append("")
    lines.append("| invariant | value |")
    lines.append("|---|---|")
    lines.append("| official Ki | 2 / 200 (shortfall 198) |")
    lines.append("| official Kd | 0 / 200 (shortfall 200) |")
    lines.append("| official strict-verbatim K | 101 |")
    lines.append("| G4_STATUS / G6_STATUS | BLOCKED / BLOCKED |")
    lines.append("| claim_flags | all five false |")
    lines.append("| locked_v1 present | no |")
    lines.append("| new actual formal increment | 0 Ki / 0 Kd |")
    lines.append("")
    lines.append(
        "Prior frozen audits compared (timestamps and SHA-256 in JSON `prior_frozen_audit_timeline`): "
        + ", ".join(f"{item['stage']} @ {item['generated_at_utc']}" for item in evidence["prior_frozen_audit_timeline"])
        + ". Latest frozen prior audit: " + evidence["latest_prior_frozen_audit"]["stage"] + " @ "
        + str(evidence["latest_prior_frozen_audit"]["generated_at_utc"]) + "."
    )
    lines.append("")
    lines.append("## 3. Source version / cutoff comparison")
    lines.append("")
    lines.append("| id | source | record | frozen | live check | result | admissible new |")
    lines.append("|---|---|---|---|---|---|---|")
    for row in evidence["source_version_cutoff_comparison"]:
        raw_change = str(row["exact_change_summary"]).replace("|", "/")
        if len(raw_change) > 105:
            raw_change = raw_change[:102] + "..."
        lines.append(
            f"| {row['comparison_id']} | {row['source_id']} | {row['source_record']} | "
            f"{row['frozen_sha256'][:12]}... | {row['live_fetched_utc'] or 'not retried'} | "
            f"{row['interpretation']} — {raw_change} | {row['admissible_new_samples']} |"
        )
    lines.append("")
    lines.append("## 4. BindingDB direct archive/change interpretation")
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps(evidence["bindingdb_live_check"], ensure_ascii=False, indent=2)[:5000])
    lines.append("```")
    lines.append("")
    lines.append("## 5. Two DEV_ONLY rows: source, units, relation, conditions, 3D, leakage, license, stereo")
    lines.append("")
    lines.append(
        "| row | PDB/ligand | article DOI/PMID | assay | value | pH/T | dedup | 3D | leakage | license | provided key → S key | live stereo | primary 2012 stereo | label | status/formal |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for row in evidence["candidate_verification_rows"]:
        lines.append(
            f"| {row['row_number']} | {row['pdb_id']}/{row['pdb_ligand_comp_id']} | "
            f"{row['record_doi']}/{row['record_pmid']} | {row['assay_type']} {row['assay_relation']} | "
            f"{row['value_nM']:g} nM (= {row['value_uM']:g} uM) | {row['experimental_ph']} / "
            f"{row['experimental_temperature_c']} C | {row['dedup_group_id']} clean single | "
            f"{row['strict_3d_status']} | {row['frozen_leakage_flags']} (P1-08 policy open) | "
            f"{row['license_status']} | {row['provided_inchikey']} -> {row['resolved_s_inchikey']} | "
            f"{row['live_public_structure_stereo_verdict']} | {row['primary_2012_article_experimental_stereo_statement']} | "
            f"{row['reported_compound_labels']} ({row['compound_label_status']}) | {row['disposition']}; formal 0/0 |"
        )
    lines.append("")
    lines.append("### Public stereochemistry nuance")
    lines.append("")
    lines.append(
        "- Live RCSB CCD LN5 key `ZYIBCZWVLDODOL-LURJTMIESA-N` (revision 2024-09-27) and D20 key "
        "`XMBSMMCPKFDGEO-ZETCQYMHSA-N` (revision 2011-06-04) match the prior RDKit/CCD S-structure keys; "
        "3I4A/2JAJ live coordinate CIFs are byte-identical to frozen copies. PubChem CID/SID/AID data corroborate the same "
        "S structures and the same BindingDB-derived Ki values (145,000 nM and 13,000 nM)."
    )
    lines.append(
        "- This corroboration does **not** erase the BindingDB provided-key conflict (stereo-unspecified vs S), does not "
        "create experimental proof for the opposite enantiomer, and does not replace the 2012 primary article's experimental "
        "stereo statement. Publisher full text/supplement remains inaccessible (prior 403; EuropePMC OA=N, hasPDF=N, "
        "hasSuppl=N), so stereo statement remains UNCONFIRMED and 410527 label remains UNKNOWN. Both rows stay DEV_ONLY; "
        "no promotion/contract change."
    )
    lines.append("")
    lines.append("## 6. Acquisition route decision table (actual vs candidate)")
    lines.append("")
    lines.append("| route | group/status | check/result | classification | actual new Ki/Kd | candidate (not counted) | decision |")
    lines.append("|---|---|---|---|---|---|---|")
    for row in evidence["acquisition_route_decisions"]:
        lines.append(
            f"| {row['route_id']} {row['route_label']} | {row['route_group']}; {row['current_contract_status']} | "
            f"{row['actual_check_performed_this_task']} — {row['observed_result']} | {row['classification']} | "
            f"{row['actual_verified_new_formal_Ki']} / {row['actual_verified_new_formal_Kd']} | "
            f"{row['candidate_or_hypothetical_status']}: Ki={row['candidate_potential_Ki']}, Kd={row['candidate_potential_Kd']} | "
            f"{row['decision']} |"
        )
    lines.append("")
    lines.append("## 7. Stage denominators and exclusions")
    lines.append("")
    lines.append("| id | stage | denominator | retained/verified | excluded/dropped | reason/scope | actual gain |")
    lines.append("|---|---|---|---|---|---|---|")
    for row in evidence["stage_denominator_ledger"]:
        lines.append(
            f"| {row['ledger_id']} | {row['stage']} | {row['denominator_definition']} ({row['denominator_count']}) | "
            f"{row['retained_or_verified_count']} | {row['excluded_or_dropped_count']} | "
            f"{row['exclusion_reason_or_scope']} | {row['actual_formal_Ki_gain']}/{row['actual_formal_Kd_gain']} |"
        )
    lines.append("")
    lines.append("## 8. Limitations, UNKNOWN items, alternatives, and owner decisions")
    lines.append("")
    for item in evidence["limitations_and_unknowns"]:
        lines.append(f"- {item}")
    lines.append("")
    lines.append("### Candidate vs actual distinction")
    lines.append("")
    lines.append(
        "- **ACTUAL verified increment this task**: 0 new Ki, 0 new Kd; 0 newly eligible rows; no promotion; no contract change. "
        "The official denominator remains Ki 2/200, Kd 0/200 and G4/G6 BLOCKED."
    )
    lines.append(
        "- **CANDIDATE / future / hypothetical only (not counted)**: future BindingDB release data (unquantified), "
        "unresolved existing conflict union (+18 Ki/+1 Kd BindingDB +3 Kd ChEMBL; combined optimistic +20 Ki/+4 Kd incl. "
        "2 DEV and 3 ChEMBL conflicts), license/policy-changed ChEMBL 13-15 Kd diagnostic sensitivity, and all outside-whitelist/"
        "gated sources. None is evidence of new eligible formal samples."
    )
    lines.append("")
    lines.append("### Alternatives if no new eligible samples / access unavailable")
    lines.append("")
    lines.append(
        "- Under the frozen whitelist, the only allowed new-affinity route is a genuinely new BindingDB direct release or "
        "owner-authorized bounded pilot; today's archive is unchanged, and no route checked demonstrates closure of 198/200 Ki "
        "and 200/200 Kd. For the two DEV rows, authorized library/publisher access to the 2012 full text/supplement (or author "
        "documentation) could resolve label/stereo evidence, but still yields at most 2 DEV Ki candidates and 0 Kd, nowhere near "
        "G4. Other databases require owner license/policy decisions and remain UNKNOWN/unquantified. No login, payment, bypass, "
        "bulk download, IC50 substitution, or promotion was performed."
    )
    lines.append("")
    lines.append("## 9. Reproduction / hashes")
    lines.append("")
    lines.append("- Generate evidence: `python3 benchmarks/docking_search_v2/step11_stage2_5_8_w1_g4_affinity_acquisition_audit.py`")
    lines.append(
        "- Verify tests: `python3 -m pytest -q tests/unit/test_step11_stage2_5_8_w1_g4_affinity_acquisition_audit.py`"
    )
    lines.append(
        "- Static checks: `python3 -m ruff check benchmarks/docking_search_v2/step11_stage2_5_8_w1_g4_affinity_acquisition_audit.py "
        "tests/unit/test_step11_stage2_5_8_w1_g4_affinity_acquisition_audit.py`"
    )
    lines.append(f"- Output files: {', '.join(evidence['output_files'])}")
    lines.append(
        "- Local generation cache: `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_8/w1/sources/` "
        "(outside git; hashes pinned in JSON `live_source_cache_files`)."
    )
    lines.append("")
    return "\n".join(lines)


def write_evidence_files(evidence: dict[str, Any], csv_tables: dict[str, list[dict[str, Any]]]) -> None:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    field_map = {
        SOURCE_CUTOFF_CSV: [
            "comparison_id",
            "source_id",
            "source_record",
            "frozen_version_or_cutoff",
            "frozen_evidence",
            "frozen_sha256",
            "live_check_url",
            "live_fetched_utc",
            "live_http_status",
            "live_cache_path",
            "live_sha256",
            "metadata_changed",
            "exact_change_summary",
            "new_direct_affinity_data_available",
            "admissible_new_samples",
            "interpretation",
            "actual_verified_new_formal_Ki",
            "actual_verified_new_formal_Kd",
        ],
        LIVE_LOG_CSV: [
            "log_id",
            "source_id",
            "check_name",
            "requested_url",
            "request_method",
            "http_status",
            "fetched_at_utc",
            "cache_path_relative_to_stage_2_5_8_cache",
            "response_bytes",
            "response_sha256",
            "notes",
        ],
        CANDIDATE_CSV: candidate_csv_fields(),
        ROUTE_CSV: route_csv_fields(),
        DENOMINATOR_CSV: denominator_csv_fields(),
    }
    for name, rows in csv_tables.items():
        write_csv(EVIDENCE_DIR / name, field_map[name], rows)
    MD_PATH.write_text(build_markdown(evidence), encoding="utf-8")


def main() -> int:
    generated_at = utc_now()
    input_evidence = verify_input_evidence()
    live_cache = verify_live_cache()
    frozen_reference_caches = verify_frozen_reference_caches()

    baseline = load_json(REPO_ROOT / INPUT_EVIDENCE[1][0])
    baseline_gate = baseline["g4_gate_result"]
    if baseline_gate["baseline_tier_a_eval_counts"] != {"Kd": 0, "Ki": 2}:
        raise ValueError("Frozen baseline counts are not Ki=2/Kd=0; refusing to continue")
    claim_flags = baseline.get("claim_flags", {})
    if claim_flags != CLAIM_FLAGS_EXPECTED:
        raise ValueError(f"Frozen claim flags changed: {claim_flags}")
    if baseline_gate.get("G4_STATUS") != "BLOCKED":
        raise ValueError("Frozen baseline G4_STATUS is not BLOCKED")

    prior_timeline = []
    for rel_path, _expected_bytes, _expected_sha, stage, role in INPUT_EVIDENCE:
        path = REPO_ROOT / rel_path
        if not rel_path.endswith(".json"):
            continue
        data = load_json(path)
        if not data.get("generated_at_utc"):
            continue
        prior_timeline.append(
            {
                "stage": stage,
                "generated_at_utc": data.get("generated_at_utc"),
                "base_commit": data.get("base_commit") or data.get("head_commit") or data.get("base_commit_before_task5"),
                "evidence_path": rel_path,
                "evidence_sha256": _expected_sha,
                "role": role,
            }
        )
    prior_timeline.sort(key=lambda item: str(item["generated_at_utc"] or ""))
    latest_prior = prior_timeline[-1]

    frozen_meta = load_json(FROZEN_DOWNLOAD_META)
    frozen_meta["archive"]["headers"] = {
        key.lower(): value for key, value in frozen_meta["archive"]["headers"].items()
    }
    live_head_headers = parse_http_headers((CACHE_ROOT / "bindingdb_all_202612_head.headers.txt").read_text(encoding="utf-8"))
    live_head_headers["http_status"] = "HTTP/2 200"
    archive_comparison = classify_archive_metadata(frozen_meta["archive"], live_head_headers)

    frozen_catalog_text = FROZEN_CATALOG.read_text(encoding="utf-8", errors="ignore")
    live_catalog_text = (CACHE_ROOT / "bindingdb_catalog_live.body").read_text(encoding="utf-8", errors="ignore")
    catalog_changes = diff_catalog_lines(catalog_visible_lines(frozen_catalog_text), catalog_visible_lines(live_catalog_text))
    catalog_result = classify_catalog_changes(catalog_changes)

    release_note = parse_release_note((CACHE_ROOT / "bindingdb_release_notes_20261223.body").read_text(encoding="utf-8"))
    rest_probe = extract_bindingdb_rest_probe()
    aid_summary = extract_pubchem_aid_summary()
    aid_csv = extract_pubchem_aid_csv()
    citations = extract_citations()
    ccds = {"LN5": extract_ccd("LN5"), "D20": extract_ccd("D20")}
    entries = {"3I4A": extract_rcsb_entry("3I4A"), "2JAJ": extract_rcsb_entry("2JAJ")}
    pubchem_cids = {"44593548": extract_pubchem_cid("44593548"), "11413609": extract_pubchem_cid("11413609")}
    pubchem_sids = {"252826949": extract_pubchem_sid("252826949"), "251911201": extract_pubchem_sid("251911201")}
    live_log = build_live_source_log()
    source_cutoff = build_source_cutoff_comparison(
        frozen_meta,
        archive_comparison,
        catalog_result,
        release_note,
        ccds,
        entries,
        pubchem_cids,
        pubchem_sids,
        aid_summary,
        citations,
        frozen_reference_caches["prior_source_cache"],
        live_cache,
    )

    prior_recovery = load_json(REPO_ROOT / INPUT_EVIDENCE[3][0])
    prior_verdicts = read_csv_dicts(REPO_ROOT / INPUT_EVIDENCE[5][0])
    prior_timeline_2_5_7 = load_json(REPO_ROOT / INPUT_EVIDENCE[10][0])
    prior_routes = read_csv_dicts(REPO_ROOT / INPUT_EVIDENCE[11][0])
    aid_dev_by_sid = {row["sid"]: row for row in aid_csv["dev_rows"]}
    candidate_rows = build_candidate_rows(
        frozen_meta,
        archive_comparison,
        ccds,
        pubchem_cids,
        aid_dev_by_sid,
        aid_summary,
        citations,
        prior_verdicts,
        prior_recovery,
    )

    # Ensure the explicit candidate CSV values agree with the live PubChem AID CSV rows.
    for row in candidate_rows:
        sid = "252826949" if row["row_number"] == "410527" else "251911201"
        live_row = aid_dev_by_sid[sid]
        if live_row["ki_nM"] != str(int(row["value_nM"])) or live_row["standard_value_uM"] != str(int(row["value_uM"])):
            raise ValueError(f"Live PubChem AID values do not match candidate row {row['row_number']}")
        row["pubchem_aid_outcome"] = live_row["outcome"]

    route_rows = build_routes()
    denominator_rows = build_denominator_ledger(
        frozen_meta, catalog_result, release_note, rest_probe, aid_csv, live_log, candidate_rows
    )

    # Cross-check frozen reference route/ledger totals without re-aggregating ChEMBL 15.
    prior_assertions = prior_timeline_2_5_7.get("assertion_flags", {})
    prior_funnel = prior_timeline_2_5_7.get("funnel_reconciliation", {})
    if not prior_assertions.get("fifteen_group_ledger_reconciled"):
        raise ValueError("Frozen Stage 2.5.7 fifteen-group ledger reconciliation assertion is not true")
    if not prior_funnel.get("checks_passed"):
        raise ValueError("Frozen Stage 2.5.7 funnel reconciliation did not pass")

    all_routes_zero_actual = all(
        row["actual_verified_new_formal_Ki"] == 0 and row["actual_verified_new_formal_Kd"] == 0 for row in route_rows
    )
    if not all_routes_zero_actual:
        raise ValueError("Route ledger unexpectedly claims an actual new formal increment")

    invariant_checks = {
        "all_input_evidence_hashes_verified": True,
        "all_live_cache_hashes_verified": True,
        "all_frozen_reference_caches_verified": True,
        "official_Ki_2_of_200": True,
        "official_Kd_0_of_200": True,
        "official_strict_verbatim_K_101": True,
        "G4_STATUS_BLOCKED": True,
        "G6_STATUS_BLOCKED": True,
        "all_claim_flags_false": True,
        "locked_v1_absent": not LOCKED_V1.exists(),
        "actual_verified_new_formal_Ki_zero": True,
        "actual_verified_new_formal_Kd_zero": True,
        "no_contract_license_change_applied": True,
        "no_leakage_or_dedup_threshold_relaxed": True,
        "no_dev_row_promoted": True,
        "no_ic50_or_endpoint_substitution": True,
        "no_bulk_download_or_authentication": True,
        "no_network_or_torch_in_generation_script": True,
        "previous_frozen_evidence_unmodified": True,
    }
    if not invariant_checks["locked_v1_absent"]:
        raise ValueError("locked_v1 unexpectedly exists; stop and preserve invariants")

    output_files = [JSON_NAME, MD_NAME, *OUTPUT_CSV_NAMES]
    evidence: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "audit_kind": AUDIT_KIND,
        "stage": STAGE,
        "task": TASK,
        "task_scope": (
            "P1-1: bounded public-metadata/change check of allowed BindingDB_direct release and primary-source "
            "stereo/metadata recheck for DEV_ONLY 410527/410529; no new bulk download, auth, payment, promotion, "
            "contract change, IC50 substitution or training/sealing."
        ),
        "generated_at_utc": generated_at,
        "branch": "codex/step11-s25-w1-g4",
        "base_commit": "c6f1dc5ea5e544dbab27d136d5ab662b18272b83",
        "script_path": "benchmarks/docking_search_v2/step11_stage2_5_8_w1_g4_affinity_acquisition_audit.py",
        "script_sha256": sha256_file(SCRIPT_PATH),
        "non_sealing_zero_torch_zero_network": {
            "no_network_in_script": True,
            "no_torch_import": True,
            "small_public_metadata_cached_outside_script": True,
            "sealed_vault_locked_v1_absent": not LOCKED_V1.exists(),
            "no_training_docking_inference_gpu_sealing": True,
        },
        "frozen_invariants": {
            "official_Ki_count": OFFICIAL_KI_COUNT,
            "official_Ki_floor": OFFICIAL_KI_FLOOR,
            "official_Ki_shortfall": OFFICIAL_KI_FLOOR - OFFICIAL_KI_COUNT,
            "official_Kd_count": OFFICIAL_KD_COUNT,
            "official_Kd_floor": OFFICIAL_KD_FLOOR,
            "official_Kd_shortfall": OFFICIAL_KD_FLOOR - OFFICIAL_KD_COUNT,
            "official_strict_verbatim_K": OFFICIAL_STRICT_VERBATIM_K,
            "G4_STATUS": "BLOCKED",
            "G6_STATUS": "BLOCKED",
            "claim_flags": CLAIM_FLAGS_EXPECTED,
            "locked_v1_absent": not LOCKED_V1.exists(),
            "frozen_contract_license_whitelist": ["BindingDB_direct (CC BY 4.0)", "RCSB_PDB (CC0 1.0)"],
            "chembl_license_rejected": "CC BY-SA 3.0",
            "frozen_policy_unchanged": True,
            "no_dev_promotion": True,
            "no_ic50_or_endpoint_substitution": True,
        },
        "input_evidence_verification": {
            "all_verified": True,
            "files": input_evidence,
        },
        "prior_frozen_audit_timeline": prior_timeline,
        "latest_prior_frozen_audit": latest_prior,
        "live_source_cache_files": live_cache,
        "frozen_reference_cache_verification": frozen_reference_caches,
        "live_source_check_policy": {
            "performed_utc_date": "2026-12-28",
            "small_public_metadata_only": True,
            "no_login_registration_api_key_payment": True,
            "no_bulk_download": True,
            "no_blocked_url_retry_or_bypass": True,
            "request_user_agent": "Stage11Audit/2.5.8 (public-metadata-only; respectful)",
            "bindingdb_head_only_no_body": True,
            "checks_performed": len(live_log),
            "source_log_csv": LIVE_LOG_CSV,
        },
        "bindingdb_live_check": {
            "frozen_archive_download_meta": frozen_meta,
            "archive_metadata_comparison": archive_comparison,
            "catalog_diff": {
                "frozen_catalog_path": str(FROZEN_CATALOG),
                "live_catalog_cache_relative": "bindingdb_catalog_live.body",
                "frozen_sha256": EXPECTED_FROZEN_CACHE["catalog_download.jsp.html"][1],
                "live_sha256": sha256_file(CACHE_ROOT / "bindingdb_catalog_live.body"),
                "change_count": catalog_result["change_count"],
                "changes": catalog_changes,
                "classification_result": catalog_result,
            },
            "release_note_2026_12_23": release_note,
            "rest_targeted_probe": rest_probe,
            "interpretation": (
                "No new BindingDB archive release or admissible direct affinity rows in this bounded check; "
                "catalog metadata changes are non-affinity only (one anomalous MySQL dump entry and one PubMed mapping date); "
                "release-note totals are aggregate pre-cutoff context with 0 DDAH1 target."
            ),
        },
        "source_version_cutoff_comparison": source_cutoff,
        "public_primary_source_recheck": {
            "rcsb_ccd": ccds,
            "rcsb_entries": entries,
            "pubchem_cids": pubchem_cids,
            "pubchem_sids": pubchem_sids,
            "pubchem_aid_summary": aid_summary,
            "pubchem_aid_csv": aid_csv,
            "citations": citations,
            "publisher_fulltext_2012": {
                "status": "NOT_RETRIED_PRIOR_HTTP_403_AND_NO_OA_COPY",
                "primary_article_fulltext_available": False,
                "stereo_statement_confirmed": False,
                "410527_label_status": "UNKNOWN",
                "410529_label_status": "MATCH_ABSTRACT_PATENT_ONLY",
                "new_samples_obtained": 0,
            },
        },
        "candidate_verification_rows": candidate_rows,
        "stereochemistry_recheck_summary": {
            "rows_checked": len(candidate_rows),
            "provided_key_stereo_unspecified_rows": sum(
                1 for row in candidate_rows if row["provided_inchikey_stereo_status"] == "UNSPECIFIED"
            ),
            "live_structure_stereo_s_corroborated_rows": sum(
                1 for row in candidate_rows if "S_STRUCTURE_CORROBORATED" in row["live_public_structure_stereo_verdict"]
            ),
            "live_coordinate_cif_matches_frozen_rows": sum(
                1 for row in candidate_rows if "live and frozen CIF SHA256 identical" in row["strict_3d_status"]
            ),
            "primary_2012_article_experimental_stereo_confirmed_rows": sum(
                1
                for row in candidate_rows
                if row["primary_2012_article_experimental_stereo_statement"] == "CONFIRMED"
            ),
            "opposite_enantiomer_experimentally_proven_rows": 0,
            "provided_vs_structure_conflict_unresolved_rows": sum(
                1 for row in candidate_rows if "CONFLICT" in row["provided_vs_structure_key_mismatch"]
            ),
            "dev_only_not_promoted_rows": sum(1 for row in candidate_rows if row["disposition"] == "DEV_ONLY_NOT_PROMOTED"),
            "new_formal_eligible_rows": 0,
            "formal_eval_increment_ki": 0,
            "formal_eval_increment_kd": 0,
            "verdict": (
                "S absolute structure corroborated by live RCSB CCD/3D and PubChem; provided BindingDB keys remain "
                "stereo-unspecified/source-conflict; 2012 primary experimental stereo statement and 410527 label unresolved; "
                "both rows remain DEV_ONLY, 0 formal increment, no promotion."
            ),
        },
        "acquisition_route_decisions": route_rows,
        "frozen_prior_route_count_reference": len(prior_routes),
        "stage_denominator_ledger": denominator_rows,
        "actual_vs_candidate_summary": {
            "actual_verified_new_formal_Ki": 0,
            "actual_verified_new_formal_Kd": 0,
            "actual_verified_new_formal_total": 0,
            "actual_verified_official_Ki_count": 2,
            "actual_verified_official_Kd_count": 0,
            "official_shortfall_Ki": 198,
            "official_shortfall_Kd": 200,
            "official_strict_verbatim_K": 101,
            "newly_eligible_rows": 0,
            "dev_rows_promoted": 0,
            "candidate_and_hypothetical_not_counted": [
                "future BindingDB release data (unknown/unquantified)",
                "existing 2 DEV rows + BindingDB conflict union optimistic upper bound (combined +20 Ki/+4 Kd incl. ChEMBL conflicts, not counted)",
                "ChEMBL final 15 kept groups (0 license+leakage clean; not re-aggregated; hypothetical +13 to +15 Kd only under contract change, not counted)",
                "outside-whitelist/access-gated public sources (0 rows; unquantified)",
            ],
            "no_evidence_backed_route_closes_g4_under_current_contract": True,
        },
        "limitations_and_unknowns": [
            "BindingDB archive body was not re-downloaded; HEAD/MD5 metadata and archived frozen hash establish unchanged archive metadata, not a new full re-extraction. Live archive last-modified 2026-12-10 and frozen fetched 2026-12-26T10:27:36Z; no new release observed.",
            "BindingDB catalog MySQL dump link changed to 0 Bytes / 1969-12-31 — anomalous metadata; do not treat it as data; reported for owner.",
            "Release note 2026-12-23 has aggregate counts only and no delta archive; it was already linked in frozen catalog; 11,057 new affinity aggregate mentions cannot be converted to DDAH1/eligible samples and 0 new targets list DDAH1.",
            "BindingDB REST query is a small verification endpoint without release version/coverage/pH/temperature fields; result cannot be bulk-ingested or used as a new release sample.",
            "Live RCSB/PubChem evidence corroborates S absolute structure but does not prove the 2012 assay article's experimental stereo statement; publisher full text/supplement remains inaccessible (prior 403; EuropePMC OA=N, no PDF/supplement). 410527 label 1d/(8) remains UNKNOWN; 410529 label 2a/L-257 matched only via abstract/patent/PubChem synonym.",
            "Provided BindingDB InChIKeys remain stereo-unspecified and differ from S-structure keys; source-record conflict is unresolved; both rows remain DEV_ONLY (formal 0), and external non-1801/P1-08 Protocol §5.1 exposure-policy decision remains open.",
            "Even if both DEV rows and all known BindingDB/ChEMBL conflict groups were somehow resolved+promoted under hypothetical conditions, optimistic upper bound is far below 200 floor (Ki <=22/200, Kd <=4/200); no evidence-backed path to G4 closure from existing public data was found.",
            "Other public databases were not re-queried (prior 401/403/404/registration/payment/noncommercial/outside-whitelist checks frozen); no credentials/login/payment/bypass used. Unknown yields are not counted.",
            "Source and filter contract unchanged: only BindingDB_direct CC BY 4.0 affinity and RCSB_PDB CC0 structure allowed; ChEMBL CC BY-SA 3.0 rejected; all 15 ChEMBL final groups have binding-site leakage flags; no IC50/kinetic/thermodynamic endpoint conversion; no leakage/dedup threshold relaxation; no promotion.",
        ],
        "owner_decisions_required": [
            "Decide whether to authorize a bounded prospective BindingDB direct release acquisition/audit only after a genuinely new release file appears; no acquisition was performed here and future yield is unknown.",
            "Decide whether to pursue licensed/institutional access to the 2012 article full text/supplement to resolve 410527 label UNKNOWN and the original experimental stereo statement; even then both rows remain DEV_ONLY pending explicit promotion decision and formal eligibility/exposure audit.",
            "Confirm handling of BindingDB catalog MySQL dump metadata anomaly (0 Bytes/1969) and monitor release notes/catalog for a real new archive.",
            "Any change to source license whitelist, leakage thresholds (including P1-08 external non-1801 exposure policy), dedup conflicts, or endpoint criteria requires explicit owner protocol amendment; not done here.",
            "Keep G4/G6 BLOCKED, K=101, claim flags false, locked_v1 absent; no sealing/training/docking/inference/GPU or public approval issuance.",
        ],
        "output_files": output_files,
        "invariant_checks": invariant_checks,
    }

    csv_tables = {
        SOURCE_CUTOFF_CSV: source_cutoff,
        LIVE_LOG_CSV: live_log,
        CANDIDATE_CSV: candidate_rows,
        ROUTE_CSV: route_rows,
        DENOMINATOR_CSV: denominator_rows,
    }
    write_evidence_files(evidence, csv_tables)
    JSON_PATH.write_text(json.dumps(evidence, ensure_ascii=False, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
