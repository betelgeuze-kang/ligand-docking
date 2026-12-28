# Stage 2.5.8 W1 — G4 public affinity acquisition probe and primary-source stereochemistry recheck

- Schema: `betelgeuze.stage11_stage2_5_8_w1_g4_affinity_acquisition_probe/1.0.0`
- Generated: `2026-12-28T06:16:56Z`
- Branch/base: `codex/step11-s25-w1-g4` / `c6f1dc5ea5e544dbab27d136d5ab662b18272b83`
- Scope: P1-1: bounded public-metadata/change check of allowed BindingDB_direct release and primary-source stereo/metadata recheck for DEV_ONLY 410527/410529; no new bulk download, auth, payment, promotion, contract change, IC50 substitution or training/sealing.

## 1. Executive summary

- **Actual verified formal increment: Ki 0 / Kd 0.** Official totals remain **Ki 2/200**, **Kd 0/200**; shortfalls 198/200 and 200/200; G4/G6 BLOCKED; K=101; all five claim flags false; locked_v1 absent.
- BindingDB public archive `BindingDB_All_202612_tsv.zip` was checked by HEAD and MD5 sidecar on 2026-12-28: identical ETag/Last-Modified/Content-Length/MD5 to the frozen 2026-12-26 snapshot — **no new archive bytes, no new rows**.
- BindingDB download catalog page has only 2 visible-line changes vs frozen: an anomalous MySQL dump entry (`248.74 MB, updated 2026-10-31` → `0 Bytes, updated 1969-12-31`) and PubMed ID mapping date `2026-12-26` → `2026-12-27`. No new affinity download/release link; no admissible new samples.
- Latest release note (2026-12-23) was already linked in the frozen catalog: 11,057 new affinity data / 7,050 compounds / 9 targets / 0 DDAH1 target. It is aggregate website text with no delta file and the archive is unchanged; not counted.
- A bounded BindingDB REST query (`getLigandsByPDBs`, 3I4A+2JAJ) returned 129 items incl. 13 rows from PMID 21740101; monomers 152699/141899 verified present, both with raw `|r|` SMILES; this is verification only, not a new release.
- Live RCSB CCD/3D + PubChem rechecks confirm the **S absolute structure** for LN5/3I4A (410527) and D20/2JAJ (410529), but the provided BindingDB InChIKeys remain stereo-unspecified (`...-UHFFFAOYSA-N`) vs the S structure (`...-LURJTMIESA-N` and `...-ZETCQYMHSA-N`). The source-record key conflict remains unresolved, and the 2012 primary article/stereo statement remains UNCONFIRMED (EuropePMC OA=N); 410527 label `1d/(8)` remains UNKNOWN, 410529 label `2a/L-257` is MATCH from abstract/patent only. Both stay **DEV_ONLY_NOT_PROMOTED**, formal increment 0.
- No public route checked under the current contract yields any new eligible formal sample. ChEMBL final 15 groups were not re-aggregated (already rejected by CC BY-SA 3.0 and binding-site similarity); hypothetical conflict/contract routes are recorded separately and not counted. Closing 198 Ki / 200 Kd requires new eligible experimental affinity samples plus owner license/policy decisions, not further metadata or re-arrangement of existing rows.

## 2. Frozen baseline and invariants

| invariant | value |
|---|---|
| official Ki | 2 / 200 (shortfall 198) |
| official Kd | 0 / 200 (shortfall 200) |
| official strict-verbatim K | 101 |
| G4_STATUS / G6_STATUS | BLOCKED / BLOCKED |
| claim_flags | all five false |
| locked_v1 present | no |
| new actual formal increment | 0 Ki / 0 Kd |

Prior frozen audits compared (timestamps and SHA-256 in JSON `prior_frozen_audit_timeline`): 2.5 @ 2026-12-27T13:53:17Z, 2.5.1 @ 2026-12-27T15:44:05Z, 2.5.2 @ 2026-12-27T18:18:55Z, 2.5.4 @ 2026-12-27T23:06:12Z, 2.5.5 @ 2026-12-28T01:59:57Z, 2.5.6 @ 2026-12-28T02:22:41+00:00, 2.5.7 @ 2026-12-28T04:50:47Z. Latest frozen prior audit: 2.5.7 @ 2026-12-28T04:50:47Z.

## 3. Source version / cutoff comparison

| id | source | record | frozen | live check | result | admissible new |
|---|---|---|---|---|---|---|
| C01 | BindingDB_direct | BindingDB_All_202612_tsv.zip archive file | 35d5d09c35e2... | 2026-12-28T05:58:15Z | UNCHANGED_SINCE_FROZEN_CUTOFF — none; ETag/Last-Modified/Content-Length identical | 0 |
| C02 | BindingDB_direct | BindingDB_All_202612_tsv.md5 sidecar | a52f2439b624... | 2026-12-28T05:58:15Z | UNCHANGED_MD5_SIDECAR — none; sidecar MD5 identical | 0 |
| C03 | BindingDB_direct | Download catalog HTML page | addc9fa1c1d9... | 2026-12-28T05:58:13Z | KNOWN_NON_AFFINITY_METADATA_CHANGES_ONLY — 2 visible text changes: MySQL dump size/date anomaly and PubMed ID mapping date only; main BindingDB_A... | 0 |
| C04 | BindingDB_direct | Release note 2026-12-23 page | addc9fa1c1d9... | 2026-12-28T05:58:14Z | PRE_CUTOFF_WEBSITE_RELEASE_NOTE_NOT_A_NEW_DOWNLOADABLE_ARCHIVE_RELEASE — note content: 11057 new affinity data, 7050 compounds, 9 targets, 0 DDAH1; no delta file and archive f... | 0 |
| C05 | RCSB_PDB | CCD LN5 (ligand in 3I4A) | 1c1232f7dcf9... | 2026-12-28T06:00:17Z | RCSB_CCD_LIVE_STEREO_CORROBORATION_ONLY — live key ZYIBCZWVLDODOL-LURJTMIESA-N / chiral atoms 1 / formula C8H17N3O2 matches prior S structure; n... | 0 |
| C06 | RCSB_PDB | CCD D20 (ligand in 2JAJ) | 1c1232f7dcf9... | 2026-12-28T06:00:18Z | RCSB_CCD_LIVE_STEREO_CORROBORATION_ONLY — live key XMBSMMCPKFDGEO-ZETCQYMHSA-N / chiral atoms 1 / formula C9H20N4O3 matches prior S structure; n... | 0 |
| C07 | RCSB_PDB | 3I4A coordinate CIF (gzip) | bfc2a97413c1... | 2026-12-28T06:00:22Z | COORDINATE_STRUCTURE_UNCHANGED; STEREO_S_STRUCTURE_CORROBORATED; NOT_AN_AFFINITY_SOURCE — byte-identical to frozen coordinate CIF; primary citation 10.1021/bi9007098 / PMID 19663506 | 0 |
| C08 | RCSB_PDB | 2JAJ coordinate CIF (gzip) | 9daa1108b895... | 2026-12-28T06:00:22Z | COORDINATE_STRUCTURE_UNCHANGED; STEREO_S_STRUCTURE_CORROBORATED; NOT_AN_AFFINITY_SOURCE — byte-identical to frozen coordinate CIF; primary citation 10.1038/nm1543 / PMID 17273169 | 0 |
| C09 | PubChem | CID 44593548 properties | b616054577fb... | 2026-12-28T06:00:24Z | AUXILIARY_STEREO_S_IDENTITY_CORROBORATED_ONLY; NOT_AFFINITY_SOURCE — requested Title vs IUPACName only; InChIKey ZYIBCZWVLDODOL-LURJTMIESA-N identical; formula C8H17N3O2 | 0 |
| C10 | PubChem | CID 11413609 properties | 92743d978746... | 2026-12-28T06:00:25Z | AUXILIARY_STEREO_S_IDENTITY_CORROBORATED_ONLY; NOT_AFFINITY_SOURCE — requested Title vs IUPACName only; InChIKey XMBSMMCPKFDGEO-ZETCQYMHSA-N identical; formula C9H20N4O3 | 0 |
| C11 | PubChem | SID 252826949 synonyms | 1c390d41baed... | 2026-12-28T06:00:26Z | AUXILIARY_BINDINGDB_DERIVED_METADATA_UNCHANGED — byte-identical; synonyms ['(S)-2-Amino-5-propionimidamidopentanoic acid (8)', 'BDBM152699'] | 0 |
| C12 | PubChem | SID 251911201 synonyms | c8bf8155938c... | 2026-12-28T06:00:27Z | AUXILIARY_BINDINGDB_DERIVED_METADATA_UNCHANGED — byte-identical; synonyms ['BDBM141899', 'US8921421, L-257'] | 0 |
| C13 | PubChem | AID 1803038 summary | 4d44fa490676... | 2026-12-28T06:00:28Z | AUXILIARY_BIOASSAY_METADATA_UNCHANGED_ENDPOINT_FORMAT_DIFFERENCE_ONLY — endpoint/format differs (hash differs) but same AID/source/version: Version 3 Revision 1, LastDataChan... | 0 |
| C14 | PubChem | AID 1803038 CSV rows | cc7ed46c73c4... | 2026-12-28T06:02:20Z | AUXILIARY_BIOASSAY_ROWS_UNCHANGED_NOT_NEW_ELIGIBLE — byte-identical; 2 target rows include DEV rows SID 251911201 (13,000 nM Ki) and SID 252826949 (145,000... | 0 |
| C15 | PubMed | PMID 21740101 summary | 097cdfb1e8cc... | 2026-12-28T06:00:29Z | BIBLIOGRAPHIC_METADATA_UNCHANGED — byte-identical; article metadata unchanged | 0 |
| C16 | Crossref | DOI 10.3109/14756366.2011.573480 metadata | 0eb256571c77... | 2026-12-28T06:00:33Z | BIBLIOGRAPHIC_METADATA_UNCHANGED — byte-identical; same DOI/title/journal/year | 0 |
| C17 | EuropePMC | PMID 21740101 OA status/search record | eb442578e18a... | 2026-12-28T06:00:31Z | METADATA_QUERY_ONLY_DIFFERENCE; PRIMARY_FULLTEXT_STILL_UNAVAILABLE — query-string difference explains size/hash change; same hit: isOpenAccess N, inPMC N, hasPDF N, hasSup... | 0 |
| C18 | Publisher_TaylorFrancis | 2012 article full text/supplement (compound labels/stereo statement) | 497fd96da074... | not retried | BLOCKED_PRIOR_403_NOT_RETRIED; UNKNOWN_PRESERVED — no new access; publisher full text/supplement remains UNRESOLVED | 0 |
| C19 | ChEMBL_37 | Frozen final 15 groups reference (not re-aggregated) | f87d9099587d... | not retried | FROZEN_REJECTED_SOURCE_REFERENCE_ONLY_NOT_REAGGREGATED — frozen reference only: 15 kept groups all rejected by license (CC BY-SA 3.0) and binding-site leakage;... | 0 |
| C20 | other_prior_audited_sources | GtoPdb / PDBbind+ / PDBbind legacy / DrugBank / BioLiP / HiQBind / PDSP / Binding_MOAD / LIT-PCBA | 289c83918d6c... | not retried | OUTSIDE_CURRENT_WHITELIST_OR_ACCESS_GATED; CANDIDATE ONLY_UNQUANTIFIED — prior status: registration/API key/fee, HTTP 401/403/404, noncommercial/secondary aggregator, or leaka... | 0 |

## 4. BindingDB direct archive/change interpretation

```json
{
  "frozen_archive_download_meta": {
    "archive": {
      "attempt": 1,
      "bytes": 594896669,
      "content_length_header": null,
      "fetched_utc": "2026-12-26T10:27:36Z",
      "headers": {
        "accept-ranges": "bytes",
        "connection": "close",
        "content-length": "594896669",
        "content-type": "application/zip",
        "date": "Sat, 26 Dec 2026 10:26:38 GMT",
        "etag": "W/\"594896669-1796923156921\"",
        "last-modified": "Thu, 10 Dec 2026 17:19:16 GMT",
        "server": "Apache/2.4.62 (AlmaLinux) OpenSSL/3.5.10"
      },
      "md5": "e7742cf2bb73e7febe4430f7bc2f2d3e",
      "sha256": "35d5d09c35e296162a66216d471038e6c3415a7a54a024bc2c1e37149bfcb86c",
      "status": 200,
      "url": "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_All_202612_tsv.zip",
      "wall_sec": 57.892
    },
    "completed_utc": "2026-12-26T10:27:36Z",
    "md5_matches_sidecar": true,
    "md5_sidecar": {
      "attempt": 1,
      "bytes": 32,
      "content_length_header": null,
      "expected_md5": "e7742cf2bb73e7febe4430f7bc2f2d3e",
      "fetched_utc": "2026-12-26T10:26:38Z",
      "headers": {
        "accept-ranges": "bytes",
        "connection": "close",
        "content-length": "32",
        "date": "Sat, 26 Dec 2026 10:26:38 GMT",
        "etag": "W/\"32-1796924041155\"",
        "last-modified": "Thu, 10 Dec 2026 17:34:01 GMT",
        "server": "Apache/2.4.62 (AlmaLinux) OpenSSL/3.5.10"
      },
      "md5": "7de63ed67a9170a1e7283e5ae595598a",
      "sha256": "a52f2439b62494d28ab58b13d73f39701f239554e60093e2f5557c996b49b0f8",
      "status": 200,
      "url": "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_All_202612_tsv.md5",
      "wall_sec": 0.43
    }
  },
  "archive_metadata_comparison": {
    "frozen_metadata": {
      "status": "200",
      "etag": "W/\"594896669-1796923156921\"",
      "last_modified": "Thu, 10 Dec 2026 17:19:16 GMT",
      "content_length": "594896669",
      "url": "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_All_202612_tsv.zip"
    },
    "live_metadata": {
      "status": "200",
      "etag": "W/\"594896669-1796923156921\"",
      "last_modified": "Thu, 10 Dec 2026 17:19:16 GMT",
      "content_length": "594896669",
      "url": "https://www.bindingdb.org/rwd/bind/downloads/BindingDB_All_202612_tsv.zip"
    },
    "changed_fields": {},
    "metadata_identical": true,
    "classification": "UNCHANGED_SINCE_FROZEN_CUTOFF",
    "new_archive_bytes_verified_in_this_audit": false,
    "admissible_new_direct_affinity_rows_counted": 0,
    "fail_closed_behaviour": "No new archive bytes observed; no new direct-affinity rows extracted or counted."
  },
  "catalog_diff": {
    "frozen_catalog_path": "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/catalog_download.jsp.html",
    "live_catalog_cache_relative": "bindingdb_catalog_live.body",
    "frozen_sha256": "addc9fa1c1d98fa5d104f88febbfe7abcf5ea382f83d67f83ebc92d6380bbaab",
    "live_sha256": "056466bfac261fd3e048b4180cadd013984f7ca5c5967c49a50641a47e7a243d",
    "change_count": 2,
    "changes": [
      {
        "opcode": "replace",
        "frozen_line_index": 69,
        "live_line_index": 69,
        "frozen_line": "( 248.74 MB, updated 2026-10-31)",
        "live_line": "( 0 Bytes, updated 1969-12-31)"
      },
      {
        "opcode": "replace",
        "frozen_line_index": 231,
        "live_line_index": 231,
        "frozen_line": "IDs in BindingDB. 396.56 KB, updated 2026-12-26)",
        "live_line": "IDs in BindingDB. 396.56 KB, updated 2026-12-27)"
      }
    ],
    "classification_result": {
      "change_count": 2,
      "known_non_affinity_changes": [
        {
          "change_id": "mysql_dump_size_date_anomaly",
          "frozen_line": "( 248.74 MB, updated 2026-10-31)",
          "live_line": "( 0 Bytes, updated 1969-12-31)",
          "affinity_data_relevance": "NONE_NON_AFFINITY_DOWNLOAD_METADATA"
        },
        {
          "change_id": "pubmed_id_mapping_date_metadata",
          "frozen_line": "IDs in BindingDB. 396.56 KB, updated 2026-12-26)",
          "live_line": "IDs in BindingDB. 396.56 KB, updated 2026-12-27)",
          "affinity_data_relevance": "NONE_PUBMED_ID_MAPPING_METADATA"
        }
      ],
      "unknown_changes": [],
      "classification": "KNOWN_NON_AFFINITY_METADATA_CHANGES_ONLY",
      "admissible_new_direct_affinity_rows_counted": 0,
      "requires_owner_review": false
    }
  },
  "release_note_2026_12_23": {
    "number_of_new_affinity_data": 11057,
    "number_of_new_compounds": 7050,
    "number_of_new_targets": 9,
    "new_entries_chembl_release": 52,
    "contains_ddah1_or_o94760_target": false,
    "new_target_lines": [
      "ATP-binding cassette sub-family C member 6 (O95255):\t739 inhibitors",
      "ATP-binding cassette sub-family D member 2 (Q9UBJ2):\t719 inhibitors",
      "DNA-dependent protein kinase catalytic subunit (DNA-PK) (P78527):\t8 inhibitors",
      "E3 ubiquitin-protein li
```

## 5. Two DEV_ONLY rows: source, units, relation, conditions, 3D, leakage, license, stereo

| row | PDB/ligand | article DOI/PMID | assay | value | pH/T | dedup | 3D | leakage | license | provided key → S key | live stereo | primary 2012 stereo | label | status/formal |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 410527 | 3I4A/LN5 | 10.3109/14756366.2011.573480/21740101 | Ki = | 145000 nM (= 145 uM) | 7.4 / 37.0 C | G4GROUP:31649e5a97693745d6ff clean single | STRICT_3D_MATCH; ligand LN5 in 3I4A; contact_residues=39; live and frozen CIF SHA256 identical | [] (P1-08 policy open) | ELIGIBLE_UNDER_WHITELIST (BindingDB_direct CC BY 4.0); structural metadata also RCSB_PDB CC0 | ZYIBCZWVLDODOL-UHFFFAOYSA-N -> ZYIBCZWVLDODOL-LURJTMIESA-N | S_STRUCTURE_CORROBORATED_BY_LIVE_RCSB_CCD_3D_AND_PUBCHEM | UNCONFIRMED | 1d;(8) (UNKNOWN) | DEV_ONLY_NOT_PROMOTED; formal 0/0 |
| 410529 | 2JAJ/D20 | 10.3109/14756366.2011.573480/21740101 | Ki = | 13000 nM (= 13 uM) | 7.4 / 37.0 C | G4GROUP:5cfd1e4fbce6190a2090 clean single | STRICT_3D_MATCH; ligand D20 in 2JAJ; contact_residues=40; live and frozen CIF SHA256 identical | [] (P1-08 policy open) | ELIGIBLE_UNDER_WHITELIST (BindingDB_direct CC BY 4.0); structural metadata also RCSB_PDB CC0 | XMBSMMCPKFDGEO-UHFFFAOYSA-N -> XMBSMMCPKFDGEO-ZETCQYMHSA-N | S_STRUCTURE_CORROBORATED_BY_LIVE_RCSB_CCD_3D_AND_PUBCHEM | UNCONFIRMED | 2a;L-257 (MATCH) | DEV_ONLY_NOT_PROMOTED; formal 0/0 |

### Public stereochemistry nuance

- Live RCSB CCD LN5 key `ZYIBCZWVLDODOL-LURJTMIESA-N` (revision 2024-09-27) and D20 key `XMBSMMCPKFDGEO-ZETCQYMHSA-N` (revision 2011-06-04) match the prior RDKit/CCD S-structure keys; 3I4A/2JAJ live coordinate CIFs are byte-identical to frozen copies. PubChem CID/SID/AID data corroborate the same S structures and the same BindingDB-derived Ki values (145,000 nM and 13,000 nM).
- This corroboration does **not** erase the BindingDB provided-key conflict (stereo-unspecified vs S), does not create experimental proof for the opposite enantiomer, and does not replace the 2012 primary article's experimental stereo statement. Publisher full text/supplement remains inaccessible (prior 403; EuropePMC OA=N, hasPDF=N, hasSuppl=N), so stereo statement remains UNCONFIRMED and 410527 label remains UNKNOWN. Both rows stay DEV_ONLY; no promotion/contract change.

## 6. Acquisition route decision table (actual vs candidate)

| route | group/status | check/result | classification | actual new Ki/Kd | candidate (not counted) | decision |
|---|---|---|---|---|---|---|
| S258-R01 BindingDB direct public archive HEAD/MD5 check (current allowed source) | CURRENT_CONTRACT_LIVE_CHECK_NO_NEW_DATA; ALLOWED (CC BY 4.0) | YES: HEAD + MD5 sidecar GET + frozen download_meta comparison (2026-12-28) — HTTP 200; ETag W/"594896669-1796923156921", Last-Modified 2026-12-10 17:19:16 GMT, Content-Length 594,896,669 and MD5 sidecar identical to frozen 2026-12-26 snapshot; no new bytes | ACTUAL_VERIFIED_ZERO_NEW_FORMAL_GAIN | 0 / 0 | NO_CANDIDATE_GAIN_ON_THIS_ARCHIVE: Ki=0 (from unchanged frozen archive), Kd=0 (from unchanged frozen archive) | STOP_THIS_ARCHIVE_AND_MONITOR_FUTURE_RELEASE |
| S258-R02 BindingDB download catalog page metadata diff (current allowed source) | CURRENT_CONTRACT_LIVE_CHECK_METADATA_ONLY; ALLOWED (CC BY 4.0) | YES: fetched catalog page, compared with frozen catalog — HTTP 200; 2 visible-line changes: MySQL dump size/date 248.74MB 2026-10-31 -> 0 Bytes 1969-12-31 (anomalous empty metadata) and PubMed ID mapping date 2026-12-26 -> 2026-12-27; main BindingDB_All links/dates unchanged | ACTUAL_VERIFIED_ZERO_NEW_FORMAL_GAIN | 0 / 0 | NON_AFFINITY_METADATA_CHANGE_ONLY_NO_CANDIDATE_GAIN: Ki=0, Kd=0 | DO_NOT_COUNT_METADATA_CHANGE; RECORD_ANOMALY_FOR_OWNER |
| S258-R03 BindingDB release note BDB_rn2026-12-23 (website note, pre-cutoff link) | CURRENT_CONTRACT_PRE_CUTOFF_WEBSITE_NOTE_ONLY; ALLOWED source but note is not a new downloadable archive delta | YES: fetched release note text (5,421 B; live catalog already linked it before frozen snapshot) — 11,057 new affinity data / 7,050 compounds / 9 new targets / 52 new patent entries; new target list has 0 DDAH1/O94760; archive unchanged; no delta file | CANDIDATE_REFERENCE_ONLY_ZERO_ACTUAL_GAIN | 0 / 0 | NO_QUANTIFIABLE_CANDIDATE_FOR_DDAH1_FROM_THIS_NOTE: Ki=UNKNOWN (not counted; no delta records), Kd=UNKNOWN (not counted; no delta records) | RECORD_AS_FROZEN_AWARE_CONTEXT_NOT_NEW_GAIN |
| S258-R04 BindingDB REST getLigandsByPDBs small targeted verification query (3I4A,2JAJ) | CURRENT_CONTRACT_VERIFICATION_PROBE_LIVE; Accessible public verification endpoint; BindingDB direct data license CC BY 4.0; not a release dataset | YES: one bounded query (cutoff=1000000, identity=100, response JSON; 36,897 B cache) — HTTP 200; 129 affinity items for 3I4A/2JAJ; 13 rows PMID 21740101; monomers 152699 (Ki 1.45e5) and 141899 (Ki 1.3e4) present; raw SMILES carry |r| relative stereo flag; 1 extra empty-PMID DOI (10.7270/Q2GH9GP9) row for monomer 141899; response has no release/version field | ACTUAL_VERIFIED_ZERO_NEW_FORMAL_GAIN | 0 / 0 | EXISTING_2_DEV_ROWS_CONFIRMED_NOT_NEW_SAMPLES: Ki=0 new (2 existing DEV rows still unresolved), Kd=0 new | USE_ONLY_AS_TARGETED_VERIFICATION; DO_NOT_INGEST_AS_NEW_RELEASE |
| S258-R05 Future BindingDB direct release prospective reacquisition (next actual archive/delta) | CURRENT_CONTRACT_FUTURE_DATA_OWNER_DECISION; ALLOWED license (CC BY 4.0) but new download/collection not authorized in this task | NO new archive download; metadata/HEAD only confirmed current archive unchanged — Potential future gain unknown; 2026-12-23 note has no DDAH1 targets; no evidence future release closes 198/200 gap | CANDIDATE_ONLY_UNQUANTIFIED_NOT_COUNTED | 0 / 0 | PROSPECTIVE_CANDIDATE_ROUTE_UNVERIFIED_UNQUANTIFIED: Ki=UNKNOWN_NOT_COUNTED, Kd=UNKNOWN_NOT_COUNTED | OWNER_DECISION_REQUIRED_FOR_FUTURE_BOUNDED_PILOT_ONLY |
| S258-R06 RCSB PDB current CCD + CIF live stereo/structure check for 3I4A/LN5 and 2JAJ/D20 | CURRENT_CONTRACT_STRUCTURE_METADATA_ONLY; ALLOWED structure source (CC0 1.0) but NO affinity values | YES: 4 REST GETs (CCD/entry) + 2 CIF downloads; compared with frozen CIF hashes — All HTTP 200; CCD LN5 key ZYIBCZWVLDODOL-LURJTMIESA-N; D20 key XMBSMMCPKFDGEO-ZETCQYMHSA-N; live CIFs byte-identical to frozen 3I4A/2JAJ; entries cite 10.1021/bi9007098/19663506 and 10.1038/nm1543/17273169; no affinity values | ACTUAL_VERIFIED_ZERO_NEW_FORMAL_GAIN | 0 / 0 | NO_AFFINITY_SAMPLE_FROM_STRUCTURE_SOURCE: Ki=0, Kd=0 | KEEP_AS_STRUCTURE_ONLY_CORROBORATION; DO_NOT_COUNT_AS_AFFINITY |
| S258-R07 PubChem CID/SID/AID live stereo/metadata recheck for 44593548/11413609 and AID 1803038 | CURRENT_CONTRACT_AUXILIARY_ONLY; AUXILIARY metadata only; NOT an allowed affinity source in frozen contract whitelist | YES: CID/SID property and AID summary/CSV small GETs — All HTTP 200; CID keys S match CCD; SID synonyms include BDBM152699/BDBM141899; AID Version 3 Rev 1, 13 SID all/1 active/12 inactive; CSV same 13 rows, DEV rows SID 252826949 Ki 145000 nM and SID 251911201 Ki 13000 nM, target O94760 | ACTUAL_VERIFIED_ZERO_NEW_FORMAL_GAIN | 0 / 0 | AUXILIARY_CORROBORATION_ONLY_NO_NEW_AFFINITY_SAMPLES: Ki=0, Kd=0 | AUXILIARY_ONLY_NO_AFFINITY_GAIN; NO PROMOTION |
| S258-R08 PubMed/Crossref/EuropePMC live metadata check for PMID 21740101 / DOI 10.3109/14756366.2011.573480 | CURRENT_CONTRACT_BIBLIOGRAPHIC_ONLY; Bibliographic metadata only; no affinity rows | YES: PubMed esummary, Crossref work, EuropePMC search GETs — All HTTP 200; PubMed and Crossref byte-identical to frozen caches; EuropePMC isOpenAccess=N, inPMC=N, hasPDF=N, hasSuppl=N; same PMID/DOI record; no full text/supplement | ACTUAL_VERIFIED_ZERO_NEW_FORMAL_GAIN | 0 / 0 | NO_NEW_SAMPLE_FROM_BIBLIOGRAPHIC_CHECK: Ki=0, Kd=0 | RECORD_UNCONFIRMED_LABEL_AND_UNRESOLVED_STEREO_PRIMARY_STATEMENT |
| S258-R09 2012 publisher full text/supplement for 410527 label 1d/(8) and original stereo statement | CURRENT_CONTRACT_BLOCKED_PRIMARY_ARTICLE_ACCESS; Not accessible; prior publisher request HTTP 403 | NO retry of blocked URL (prior Stage 2.5.4 403 retained); EuropePMC checked OA=N — No full text/supplement; 410527 label 1d/(8) remains UNKNOWN; 410529 label 2a/L-257 supported by abstract/patent only; original experimental stereo statement UNCONFIRMED for both | CANDIDATE_EVIDENCE_ROUTE_BLOCKED_UNRESOLVED | 0 / 0 | NO_NEW_SAMPLE; WOULD_ONLY_RESOLVE_LABEL_OR_PRIMARY_STATEMENT_FOR_EXISTING_2_DEV_ROWS: Ki=0 new rows; at most could inform owner decision on existing 2 DEV Ki rows (not counted), Kd=0 | STOP_UNRESOLVED; PRESERVE_UNKNOWN; NO DEV PROMOTION |
| S258-R10 ChEMBL final 15 groups (already rejected by license AND binding-site similarity; do not repeat aggregation) | FROZEN_REJECTED_REFERENCE_NOT_RECOUNTED; REJECTED (CC BY-SA 3.0; all 15 binding-site flagged; ligand overlap 1; PDB exposure 2) | NO re-aggregation or live re-query; frozen reference read only — Frozen reference: 0 clean groups from final 15; no addition to formal Ki 2/200, Kd 0/200; not recounted | FROZEN_REFERENCE_EXCLUDED_NOT_COUNTED | 0 / 0 | HYPOTHETICAL_ONLY_IF_CONTRACT_CHANGED; NOT_NEW_ACQUISITION: Ki=0 (direct Ki none in final 15); hypothetical Kd at most 13-15 only if license+leakage rules rewritten, Kd=13_to_15_HYPOTHETICAL_NOT_COUNTED_ONLY_IF_OWNER_REWRITES_CONTRACT | DO_NOT_RECOUNT_OR_PROMOTE; OWNER_ONLY_POLICY_DECISION |
| S258-R11 Other public sources (GtoPdb/PDBbind+/PDBbind legacy/DrugBank/BioLiP/HiQBind/PDSP/Binding_MOAD) and patent/literature beyond OA | OUTSIDE_WHITELIST_OR_ACCESS_GATED_CANDIDATE_ONLY; NOT ALLOWED or access-gated under frozen contract (no login/registration/payment/bypass allowed) | NO new probes; prior frozen 2.5.4/2.5.6 access evidence retained (401/403/404, license/noncommercial/paywall etc.) — 0 rows acquired; prior frozen routes show no accessible whitelisted new samples; access restrictions unresolved | CANDIDATE_ONLY_UNQUANTIFIED_ZERO_ACTUAL_GAIN | 0 / 0 | UNVERIFIED_OUTSIDE_WHITELIST_CANDIDATE_NOT_COUNTED: Ki=UNKNOWN (unquantified; no acquisition), Kd=UNKNOWN (unquantified; no acquisition) | STOP; OWNER_LICENSE_AND_ACCESS_DECISION_ONLY; NO CREDENTIALS OR PAYMENT |
| S258-R12 Resolve existing 2 DEV rows + BindingDB conflict union (18 Ki/1 Kd) + ChEMBL conflicts under existing data only | EXISTING_DATA_RESOLUTION_ONLY_NOT_NEW_ACQUISITION; Not eligible now; conflict/dev rows excluded by frozen rules; primary verification missing | NO new resolution beyond live updates on 2 DEV rows; frozen conflict counts referenced only — 2 DEV rows remain DEV_ONLY (formal 0); conflict union hypothetical S2 upper bound = +20 Ki/+4 Kd combined (still 198/200 Ki and 196/200 Kd short); conflicts not selected/promoted by preference | HYPOTHETICAL_EXISTING_DATA_ONLY_NOT_COUNTED | 0 / 0 | HYPOTHETICAL_UPPER_BOUND_IF_ALL_CONFLICTS_RESOLVED_NOT_ACTUAL: Ki=20 (combined optimistic hypothetical incl 2 dev + 18 conflict) NOT COUNTED, Kd=4 (combined optimistic hypothetical incl 1 BindingDB + 3 ChEMBL conflict) NOT COUNTED | DO_NOT_COUNT_EXISTING_DATA_REARRANGEMENT_AS_NEW_ACQUISITION |
| S258-R13 Any contract/license/leakage/IC50/dev-promotion/dedup criteria relaxation | POLICY_OR_CONTRACT_CHANGE_DEPENDENT_PROHIBITED; PROHIBITED under frozen Protocol v2.2 / G4 contract; no change in this task | NO policy change, no threshold relaxation, no promotion; all claim flags remain false — No candidate promoted; official K=101, Ki 2/200, Kd 0/200 unchanged; G4/G6 BLOCKED | CONTRACT_CHANGE_DEPENDENT_HYPOTHETICAL_NOT_COUNTED | 0 / 0 | HYPOTHETICAL_CONTRACT_CHANGE_ONLY_NOT_ACTUAL: Ki=UNKNOWN/NOT_COUNTED, Kd=UNKNOWN/NOT_COUNTED | NOT_AUTHORIZED_AND_NOT_PERFORMED |

## 7. Stage denominators and exclusions

| id | stage | denominator | retained/verified | excluded/dropped | reason/scope | actual gain |
|---|---|---|---|---|---|---|
| D01 | G4_official_frozen_baseline | official floor 200 Ki + 200 Kd independent eval (400) | Ki 2 / Kd 0 | Ki 198 / Kd 200 shortfall | official Stage 1.4 baseline frozen: Tier-A Ki=2, Kd=0; G4 BLOCKED | 0/0 |
| D02 | BindingDB_frozen_snapshot_funnel_reference_only | frozen snapshot numeric rows and resulting clean groups (9999) | 9,967 RDKit valid -> strict summary 568 rows/553 valid/548 valid rows; 381 kept groups +14 conflicts = 395; clean 6 (4 baseline overlap + 2 new DEV_ONLY) | 12,432 rejected rows before numeric; 371 strict invalid records; 14 conflicts; clean new 2 are DEV_ONLY not formal | frozen Stage 2.5.2 reference; new formal increment 0; do not recount as new | 0/0 |
| D03 | ChEMBL_frozen_reference_not_reaggregated | 2,064 screening rows -> 406 Kd accepted -> 37 strict3D -> 18 groups -> 15 kept +3 conflict (2064) | 15 kept groups frozen reference; 0 license-eligible; 0 leakage-clean | 1,658 screening excluded; 369 strict invalid; 3 conflict groups; all 15 kept rejected by CC BY-SA + binding-site leakage | frozen rejected reference only; NOT re-aggregated in 2.5.8 | 0/0 |
| D04 | BindingDB_live_archive_metadata_comparison | frozen 2026-12-26 archive metadata vs live 2026-12-28 HEAD/MD5 (1) | identical ETag/Last-Modified/Content-Length/MD5 sidecar/status | 0 new archive bytes; 0 new rows admitted | no new release; archive unchanged; no body re-downloaded | 0/0 |
| D05 | BindingDB_live_catalog_metadata_diff | catalog page visible-line diff (2) | 2 known non-affinity metadata changes | 0 new affinity release/archive entries | MySQL dump size/date anomaly + PubMed mapping date; no new affinity rows | 0/0 |
| D06 | BindingDB_live_release_note_2026_12_23 | note counts: new affinity data 11,057; new compounds 7,050; new targets 9; new targets DDAH1 0 (11057) | 0 DDAH1 targets; 0 download delta; archive unchanged | 11,057 aggregate affinity mentions not admitted as rows (no record-level file/delta; pre-cutoff link) | aggregate note cannot establish eligible rows; not new archive; do not invent counts | 0/0 |
| D07 | BindingDB_REST_targeted_probe | REST items returned (bounded query) vs PMID 21740101 rows and DEV monomers (129) | 13 PMID 21740101 rows; monomers 152699+141899 present; 2 DEV rows confirmed; 16 raw |r| SMILES rows | 127 non-PMID-21740101 items not admitted; 2 DEV rows not promoted; 0 new formal | verification probe only, no release version, protocol/dedup/exposure unresolved; not bulk download | 0/0 |
| D08 | public_primary_sources_live_check | 22 live log entries (7 BindingDB + 15 primary GETs); 2 compound rows rechecked (22) | 2/2 rows have live S structure corroboration (CCD/3D/PubChem); AID CSV 13 rows; 2/2 DEV rows still not promoted; 0/2 primary 2012 experimental stereo statements confirmed | 0 new affinity rows/samples admitted; 1 label UNKNOWN, 1 label MATCH (abstract/patent only) | structure/metadata/citation checks do not supply new affinity samples; primary 2012 fulltext inaccessible; PubChem not whitelisted affinity source | 0/0 |
| D09 | DEV_ONLY_candidate_rows | 2 candidate rows (410527, 410529) (2) | 2/2 confirmed present in BindingDB live REST and PubChem; 2/2 S structure corroborated live | 2/2 remain ineligible/dev-only; formal increment 0 | provided BindingDB keys stereo-unspecified vs S structure; original conflict unresolved; primary 2012 fulltext stereo/label incomplete (410527 label UNKNOWN); external exposure policy P1-08 open | 0/0 |
| D10 | final_actual_verified_increment | new actual verified formal samples added to G4 (0) | 0 new formal Ki; 0 new formal Kd; official remains Ki 2/200, Kd 0/200; K=101 | 0 eligible new samples admitted; hypothetical/candidate counts explicitly not counted | archive unchanged; no new direct affinity rows; only metadata/structure/stereo confirmation; no promotion | 0/0 |

## 8. Limitations, UNKNOWN items, alternatives, and owner decisions

- BindingDB archive body was not re-downloaded; HEAD/MD5 metadata and archived frozen hash establish unchanged archive metadata, not a new full re-extraction. Live archive last-modified 2026-12-10 and frozen fetched 2026-12-26T10:27:36Z; no new release observed.
- BindingDB catalog MySQL dump link changed to 0 Bytes / 1969-12-31 — anomalous metadata; do not treat it as data; reported for owner.
- Release note 2026-12-23 has aggregate counts only and no delta archive; it was already linked in frozen catalog; 11,057 new affinity aggregate mentions cannot be converted to DDAH1/eligible samples and 0 new targets list DDAH1.
- BindingDB REST query is a small verification endpoint without release version/coverage/pH/temperature fields; result cannot be bulk-ingested or used as a new release sample.
- Live RCSB/PubChem evidence corroborates S absolute structure but does not prove the 2012 assay article's experimental stereo statement; publisher full text/supplement remains inaccessible (prior 403; EuropePMC OA=N, no PDF/supplement). 410527 label 1d/(8) remains UNKNOWN; 410529 label 2a/L-257 matched only via abstract/patent/PubChem synonym.
- Provided BindingDB InChIKeys remain stereo-unspecified and differ from S-structure keys; source-record conflict is unresolved; both rows remain DEV_ONLY (formal 0), and external non-1801/P1-08 Protocol §5.1 exposure-policy decision remains open.
- Even if both DEV rows and all known BindingDB/ChEMBL conflict groups were somehow resolved+promoted under hypothetical conditions, optimistic upper bound is far below 200 floor (Ki <=22/200, Kd <=4/200); no evidence-backed path to G4 closure from existing public data was found.
- Other public databases were not re-queried (prior 401/403/404/registration/payment/noncommercial/outside-whitelist checks frozen); no credentials/login/payment/bypass used. Unknown yields are not counted.
- Source and filter contract unchanged: only BindingDB_direct CC BY 4.0 affinity and RCSB_PDB CC0 structure allowed; ChEMBL CC BY-SA 3.0 rejected; all 15 ChEMBL final groups have binding-site leakage flags; no IC50/kinetic/thermodynamic endpoint conversion; no leakage/dedup threshold relaxation; no promotion.

### Candidate vs actual distinction

- **ACTUAL verified increment this task**: 0 new Ki, 0 new Kd; 0 newly eligible rows; no promotion; no contract change. The official denominator remains Ki 2/200, Kd 0/200 and G4/G6 BLOCKED.
- **CANDIDATE / future / hypothetical only (not counted)**: future BindingDB release data (unquantified), unresolved existing conflict union (+18 Ki/+1 Kd BindingDB +3 Kd ChEMBL; combined optimistic +20 Ki/+4 Kd incl. 2 DEV and 3 ChEMBL conflicts), license/policy-changed ChEMBL 13-15 Kd diagnostic sensitivity, and all outside-whitelist/gated sources. None is evidence of new eligible formal samples.

### Alternatives if no new eligible samples / access unavailable

- Under the frozen whitelist, the only allowed new-affinity route is a genuinely new BindingDB direct release or owner-authorized bounded pilot; today's archive is unchanged, and no route checked demonstrates closure of 198/200 Ki and 200/200 Kd. For the two DEV rows, authorized library/publisher access to the 2012 full text/supplement (or author documentation) could resolve label/stereo evidence, but still yields at most 2 DEV Ki candidates and 0 Kd, nowhere near G4. Other databases require owner license/policy decisions and remain UNKNOWN/unquantified. No login, payment, bypass, bulk download, IC50 substitution, or promotion was performed.

## 9. Reproduction / hashes

- Generate evidence: `python3 benchmarks/docking_search_v2/step11_stage2_5_8_w1_g4_affinity_acquisition_audit.py`
- Verify tests: `python3 -m pytest -q tests/unit/test_step11_stage2_5_8_w1_g4_affinity_acquisition_audit.py`
- Static checks: `python3 -m ruff check benchmarks/docking_search_v2/step11_stage2_5_8_w1_g4_affinity_acquisition_audit.py tests/unit/test_step11_stage2_5_8_w1_g4_affinity_acquisition_audit.py`
- Output files: step11_stage2_5_8_w1_g4_affinity_acquisition_probe.json, step11_stage2_5_8_w1_g4_affinity_acquisition_probe.md, step11_stage2_5_8_w1_source_version_cutoff_comparison.csv, step11_stage2_5_8_w1_live_source_check_log.csv, step11_stage2_5_8_w1_candidate_verification_table.csv, step11_stage2_5_8_w1_acquisition_route_decision_table.csv, step11_stage2_5_8_w1_stage_denominator_ledger.csv
- Local generation cache: `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_8/w1/sources/` (outside git; hashes pinned in JSON `live_source_cache_files`).
