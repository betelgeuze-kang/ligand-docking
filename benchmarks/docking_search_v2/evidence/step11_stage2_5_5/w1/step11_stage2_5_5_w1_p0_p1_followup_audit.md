# Stage 2.5.5 W1 — P0-03 Path Portability + P1-02 Source Strategy Follow-up Audit

- Generated: `2026-12-28T01:59:57Z`
- Branch: `codex/step11-s25-w1-g4`; task start `0b0e940c7c09f5017cce0f776f2afa90296a1995`; P0 commit `ee449428fbcf4f75d89bf061da1951b8974c50d2`
- `G4_STATUS = BLOCKED`, `G6_STATUS = BLOCKED`, `R4_1_STATUS = BLOCKED`
- Frozen invariants: `K=101`, official Ki `2/200`, Kd `0/200`, `locked_v1` absent, `vault_sealed=False`, `STAGE2_TRAINING_AUTHORIZED=False`
- Non-sealing, zero-torch (stdlib only), zero-network script; existing frozen evidence untouched.

## Executive summary
- **P0-03 (completed in separate commit `ee449428f`):** fixed `tests/unit/test_step11_stage2_5_3_w1_p0_p1_audit.py:472` to validate trusted repo-relative provenance paths + actual SHA-256 instead of comparing historical absolute paths with relocated checkout paths. Historical absolute paths in frozen Stage 2.5.3 evidence were preserved untouched. Original and relocated-copy tests pass 17/17; same-name wrong-dir, content change, missing, and escape/symlink cases fail closed.
- **P1-02 (this evidence):** 410527 and 410529 remain `CONFLICT` / `DEV_ONLY_NOT_PROMOTED`; provided `UHFFFAOYSA-N` is stereo-unspecified and is NOT proof of opposite R; S structure is confirmed by 3D/CCD/PubChem/RDKit layers, but experimental stereochemistry remains `UNCONFIRMED` and 2012 primary full text is inaccessible.
- **Label evidence separated:** 410527 `1d/(8)` = `UNKNOWN`; 410529 `2a/L-257` = `MATCH` via 2012 abstract + patent; 2009 numbering (`13=L-IPO`, `16=L-257`) is not mixed with 2012 numbering.
- **Additional lawful access:** 3 new untried T&F routes attempted once each, all HTTP 403 Cloudflare; no full text/supplement obtained; existing failed URLs not retried.
- **Actual new eligible samples = 0.** The only new rows are 2 dev-only BindingDB Ki rows; existing clean 6 are a frozen-snapshot re-analysis, not new. Official increment: Ki 0, Kd 0; totals remain Ki 2/200, Kd 0/200; G4 BLOCKED.
- Separate proposal (not approved): `benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/step11_stage2_5_5_w1_contract_change_proposal.md`; no contract/whitelist change applied.

## 1. Frozen invariants and claim flags
```json
{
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
    "locked_v1_exists": false,
    "vault_sealed": false,
    "STAGE2_TRAINING_AUTHORIZED": false,
    "frozen_contract_whitelist": [
      "BindingDB_direct",
      "RCSB_PDB"
    ]
  },
  "claim_flags": {
    "new_formal_eval_sample_added": false,
    "contract_whitelist_changed": false,
    "g4_gate_passed": false,
    "g6_gate_passed": false,
    "r41_gate_passed": false,
    "sealed_r5_unlocked": false,
    "dev_rows_promoted": false,
    "existing_selection_recounted_as_new": false
  }
}
```

## 2. P0-03 path portability regression results
- P0 commit: `ee449428fbcf4f75d89bf061da1951b8974c50d2` (`Fix W1 P0-03 portable repo-relative provenance path validation`)
- Modified file: `tests/unit/test_step11_stage2_5_3_w1_p0_p1_audit.py` SHA-256 `5a5868a562ed9df8ec544eea17bddafb640e1796ec06b2def49fc7435190a1dd`
- Frozen Stage 2.5.3 evidence SHA-256 unchanged: `2b1c3dc643875cb85b4f0b65e027640f04486ca22c308c3bfb88ef4552e6b693`; historical absolute path count `55` preserved.
- Helpers added: `sha256_path, _repo_relative_parts, resolve_repo_artifact, resolve_evidence_output`
- Regression tests added (5): `test_path_resolver_passes_for_relocated_checkout_with_provenance, test_path_resolver_rejects_same_filename_in_other_directory, test_path_resolver_rejects_changed_current_or_historical_content, test_path_resolver_rejects_missing_artifact, test_path_resolver_rejects_escape_and_symlink_outside_repo`
- Central-reported pre-fix result: 224/225 pass with line-472 absolute-path failure in relocated copy. Local temp-copy reproduction: 1 failed, 11 passed before fix; 17 passed after fix; original checkout 17 passed.
- Fail-closed cases covered: original checkout pass, relocated copy pass, same filename in other directory, changed current/historical content, missing artifact, absolute-path escape and symlink escape.

## 3. P1-02 two-row experimental evidence
| row | DOI / PMID | Ki (nM) | PDB / citation | provided key | structure key | key mismatch | compound number evidence | experimental stereo | disposition | formal increment |
|---:|---|---:|---|---|---|---|---|---|---|---|
| 410527 | 10.3109/14756366.2011.573480 / 21740101 | 145000 | 3I4A / 10.1021/bi9007098 / PMID 19663506 | ZYIBCZWVLDODOL-UHFFFAOYSA-N | ZYIBCZWVLDODOL-LURJTMIESA-N (S) | CONFLICT_UNSPECIFIED_VS_STRUCTURE_STEREO | 1d, (8) (UNKNOWN): BindingDB raw ligand label and PubChem synonym give 1d/(8), but the 2012 article full text is inaccessible; the 2009 paper numbering (13=L-IPO, 16=L-257) does not establish 2012 compound 1d/(8). | UNCONFIRMED | DEV_ONLY_NOT_PROMOTED | Ki 0, Kd 0 |
| 410529 | 10.3109/14756366.2011.573480 / 21740101 | 13000 | 2JAJ / 10.1038/nm1543 / PMID 17273169 | XMBSMMCPKFDGEO-UHFFFAOYSA-N | XMBSMMCPKFDGEO-ZETCQYMHSA-N (S) | CONFLICT_UNSPECIFIED_VS_STRUCTURE_STEREO | 2a, L-257 (MATCH): Accessible 2012 abstract explicitly identifies 2a = N(omega)-(2-methoxyethyl)-L-arginine (L-257); patent US8921421 and PubChem synonyms agree; primary 2012 full text remains unavailable. | UNCONFIRMED | DEV_ONLY_NOT_PROMOTED | Ki 0, Kd 0 |

Key distinctions:
- **Provided vs structure key mismatch** and **compound-number label evidence** and **experimental stereochemistry confirmation** are separate columns/fields above, not collapsed into a single verdict.
- Both rows: `provided_inchikey` ends `-UHFFFAOYSA-N` (stereo unspecified, NOT opposite R); independently supported structure key ends S (`-LURJTMIESA-N` / `-ZETCQYMHSA-N`); opposite enantiomer keys are synthetic counterexamples only (`...-ZCFIWIBFSA-N` / `...-SSDOTTSWSA-N`), `opposite_enantiomer_experimentally_proven = false`.
- 410527: reported label `1d/(8)`, status `UNKNOWN`; 2009 paper numbering is different; 2012 full text unavailable.
- 410529: reported label `2a/L-257`, status `MATCH` via 2012 abstract (`2a = N(omega)-(2-methoxyethyl)-L-arginine (L-257)`) and patent US8921421; primary 2012 full text still unavailable.
- Both rows are `Ki` with relation `=`, pH 7.4, 37 C, no IC50 substitution; they remain `DEV_ONLY_NOT_PROMOTED` with formal increment 0.

## 4. Additional lawful access attempts (no repeated failed downloads)
- Existing Stage 2.5.4 access-log entries: 38; new URLs distinct: True; repeated prior failed URLs: False.
- All 3 new routes returned HTTP 403 Cloudflare `Just a moment...` challenge HTML; full text/supplement/author manuscript obtained: 0.

| artifact | URL | HTTP | full text obtained | bytes | body SHA-256 |
|---|---|---:|---|---:|---|
| paper2012_landing_full | https://www.tandfonline.com/doi/full/10.3109/14756366.2011.573480 | 403 | False | 5438 | `d8f132a5c32dd95c501fccc9e837f376f53bd18d1644faacc9dd8fe74cd9afe2` |
| paper2012_landing_abs | https://www.tandfonline.com/doi/abs/10.3109/14756366.2011.573480 | 403 | False | 5434 | `43e7500eb639ea4c80617a2cd3bbd4778fcac3cf154b8be142cc5fe2643a4837` |
| paper2012_supplementary | https://www.tandfonline.com/doi/suppl/10.3109/14756366.2011.573480 | 403 | False | 5438 | `ce7be1704724f971b77dd8fdd53090594b803d235b455ffcdd41f35d6289b2dc` |

- Result: Three new publisher routes attempted once each; all HTTP 403 Cloudflare challenge HTML. No full text, supplement, or author manuscript obtained. Existing failed URLs were not retried. 410527 label 1d/(8) remains UNKNOWN.

## 5. Source-by-source strategy (Kd/Ki, 3D, dedup/exposure/split, license/cost separated)
| rank | source | route class | license/terms | confirmed new formal (Ki/Kd) | dev-only Ki/Kd | decision | next action |
|---:|---|---|---|---:|---:|---|---|
| 1 | BindingDB_direct | FROZEN_WHITELIST_ALLOWED_CURRENT_SNAPSHOT_AUDITED | Curated direct records: CC BY 4.0; page notes imported ChEMBL data CC BY-SA 3.0 | 0 / 0 | 2 / 0 | KEEP_FROZEN_SNAPSHOT; 0 new formal-eval rows; keep 2 rows DEV_ONLY | No new acquisition on this snapshot. Re-audit only a future release or owner-approved protocol with source-invariant, original-label, 3D, leakage, and split checks. |
| 2 | ChEMBL_37 | FROZEN_CONTRACT_REJECTED_LICENSE_AND_LEAKAGE | CC BY-SA 3.0 Unported (ChEMBL about page cached); EBI Terms of Use | 0 / 0 | 0 / 0 | DO_NOT_ADOPT_UNDER_FROZEN_CONTRACT | Close for current contract. Only a separate owner-approved contract change could reopen; even then current evidence gives 0 clean groups. |
| 3 | RCSB_PDB | STRUCTURE_ONLY_SUPPORT_NOT_AFFINITY_SOURCE | CC0 1.0 | 0 / 0 | 0 / 0 | KEEP_AS_3D_EVIDENCE_ONLY | Retain for 3D corroboration and citation checks; do not count as affinity source. |
| 4 | LIT-PCBA | LEAKAGE_REFERENCE_ONLY_NOT_AFFINITY_SOURCE | Public academic benchmark cache; no explicit commercial license confirmed in this run | 0 / 0 | 0 / 0 | KEEP_AS_LEAKAGE_REFERENCE_ONLY | Never count as affinity samples; continue using for leakage/exposure checks. |
| 5 | Guide_to_Pharmacology_GtoPdb | OUTSIDE_WHITELIST_POTENTIAL_KG_KI_ROUTE_UNACQUIRED | Database ODbL 1.0; contents CC BY-SA 4.0; downloads require registration/agreement; commercial organisations pay access fees | 0 / 0 | 0 / 0 | OWNER_DECISION_REQUIRED; PROPOSAL_ONLY_NO_ACQUISITION | First owner/license review if outside-whitelist expansion is desired; only after explicit approval run a bounded pilot: original-to-3D mapping, Kd/Ki separation, IC50 exclusion, dedup/exposure/split audit. |
| 6 | PDBbind | OUTSIDE_WHITELIST_POTENTIAL_3D_KG_KI_ROUTE_UNACQUIRED | Not verified in this run; historically academic registration/commercial licensing | 0 / 0 | 0 / 0 | OWNER_DECISION_REQUIRED; PROPOSAL_ONLY_NO_ACQUISITION | Owner/license/cost review first; if approved, bounded pilot with strict Tier-A filters and no counting until clean Kd/Ki samples pass dedup, leakage, and split. |
| 7 | HiQBind | OUTSIDE_WHITELIST_UNVERIFIED_NO_ACQUISITION | Not verified in this run | 0 / 0 | 0 / 0 | OWNER_DECISION_REQUIRED; PROPOSAL_ONLY_NO_ACQUISITION | Verify official license/terms and schema only under owner-approved contract process; do not acquire or count now. |
| 8 | DrugBank | OUTSIDE_WHITELIST_LICENSE_RESTRICTED_UNACQUIRED | Academic license free only for eligible academic users; commercial license paid; Open Data subset includes CC BY-NC 4.0 and selected CC0 | 0 / 0 | 0 / 0 | LOWER_PRIORITY_OWNER_DECISION_ONLY | Do not acquire; consider only if GtoPdb/PDBbind are declined or owner approves paid/eligible license. |
| 9 | BioLiP | OUTSIDE_WHITELIST_SECONDARY_AGGREGATOR_UNACQUIRED | Free for non-commercial research use (cached BioLiP3 page) | 0 / 0 | 0 / 0 | LOWER_PRIORITY_OWNER_DECISION_ONLY | Do not acquire; prefer primary sources with explicit licenses if owner approves expansion. |
| 10 | PubChem | AUXILIARY_METADATA_IDENTITY_ONLY | NCBI policies: US Gov content public domain with attribution; site includes third-party copyrighted content with ownership restrictions | 0 / 0 | 0 / 0 | AUXILIARY_METADATA_ONLY_NO_WHITELIST_CHANGE | Use only for identity/metadata cross-checks; never as new independent affinity rows. |
| 11 | PDSP | UNAVAILABLE_ANOMALY_UNVERIFIED | Not verified; access page unavailable | 0 / 0 | 0 / 0 | REJECT_OR_KEEP_UNVERIFIED_NO_RETRY | Keep UNKNOWN; do not retry without a verified official endpoint and owner-approved route. |
| 12 | Binding_MOAD | UNAVAILABLE_ANOMALY_UNVERIFIED | Not verified | 0 / 0 | 0 / 0 | REJECT_OR_KEEP_UNVERIFIED_NO_RETRY | Keep UNKNOWN; do not retry without verifying official site identity and owner-approved route. |

- Summary: Across all 12 sources, confirmed new contract-eligible formal-evaluation samples = 0. The only new records are 2 BindingDB DEV_ONLY Ki rows (410527, 410529), both CONFLICT and unpromoted; existing clean 6 are a re-analysis of the frozen snapshot and are not counted as new.
- Ranked order for actual new-sample route: BindingDB_direct, ChEMBL_37, RCSB_PDB, LIT-PCBA, Guide_to_Pharmacology_GtoPdb, PDBbind, HiQBind, DrugBank, BioLiP, PubChem, PDSP, Binding_MOAD.
- No source has confirmed new formal-eval samples; BindingDB has 2 dev-only Ki candidates; ChEMBL remains rejected (license + leakage); outside sources are proposal-only with 0 acquired and UNKNOWN counts.
- Existing selection re-counted as new: `false`.

## 6. Denominators and drop reasons
- Ledger rows: 52. Full machine-readable table: `p1_denominator_ledger.csv`.
- BindingDB recovery funnel (frozen Stage 2.5.2): 9,967 RDKit-valid Tier-A rows -> 568 strict candidate rows -> 553 valid records / 28 invalid -> 548 valid rows / 540 PDBs / 329 IKs -> 381 kept groups (14 conflicts) -> 6 clean = 4 baseline overlaps + 2 dev-only; new eligible = 0.
- Strict invalid reason occurrences (not mutually exclusive): no target match 51, no ligand-contacting chain sequence match 24, ligand comp not present 18, element composition mismatch 16.
- Leakage flags (non-exclusive): full-chain >=0.30: 244; binding-site >=0.40: 370; exact InChIKey: 63; exact canonical SMILES: 59; Tanimoto >=0.85: 81; raw PDB overlap: 38; missing contact set: 6; LIT exact SMILES: 80; LIT Tanimoto >=0.85: 89.
- ChEMBL rejected diagnostic: 2,064 activities / 48 assays -> 406 strict Kd numeric -> 37 valid records / 18 PDBs / 18 groups -> 15 kept / 3 conflicts; 0 clean; 0 license-eligible; `IC50 substitution = 0`.
- P1 two rows: 2 total / 2 Ki / 2 unspecified-key / 2 key conflicts / 2 S structure confirmed / 2 experimental-stereo unconfirmed / 1 label UNKNOWN / 1 label MATCH / 2 dev-only / 0 G4-eligible.
- Additional access: 38 existing log entries; 3 new attempts; 0 full text; 0 repeated failed URLs.

## 7. Actual increment and unconfirmed quantities
```json
{
  "official_eval_baseline": {
    "Ki": {
      "numerator": 2,
      "denominator": 200,
      "shortfall": 198
    },
    "Kd": {
      "numerator": 0,
      "denominator": 200,
      "shortfall": 200
    }
  },
  "formal_eval_increment_this_run": {
    "Ki": 0,
    "Kd": 0
  },
  "formal_eval_total_after_this_run": {
    "Ki": {
      "numerator": 2,
      "denominator": 200,
      "shortfall": 198
    },
    "Kd": {
      "numerator": 0,
      "denominator": 200,
      "shortfall": 200
    }
  },
  "new_eligible_groups_under_frozen_whitelist": 0,
  "new_eligible_samples_from_source_strategy": 0,
  "existing_selection_recounted_as_new": false,
  "hypothetical_best_case_not_claimed": {
    "if_both_dev_rows_later_promoted": {
      "additional_Ki": 2,
      "Ki_numerator": 4,
      "Ki_shortfall_remaining": 196,
      "Kd_shortfall_remaining": 200
    },
    "note": "Illustrative upper bound only; neither dev row meets frozen eligibility."
  },
  "unconfirmed_quantities": {
    "row_label_unknown_count": 1,
    "experimental_stereochemistry_unconfirmed_rows": 2,
    "primary_2012_fulltext_confirmed_rows": 0,
    "primary_2012_fulltext_unavailable_rows": 2,
    "opposite_enantiomer_experimentally_proven": false,
    "new_out_of_whitelist_samples_acquired": 0,
    "outside_source_possible_counts": "UNKNOWN_NOT_ACQUIRED",
    "additional_access_full_text_obtained_count": 0,
    "repeated_previous_failed_urls": false
  }
}
```

## 8. Source hashes and verifiable freezing
```json
{
  "frozen_json_sources": {
    "baseline": {
      "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/step11_stage2_5_w1_g4_affinity_audit.json",
      "sha256": "8e2923cee8e202514e5e1cbf03ce2b197b0ea76d201d6955932044f9c5c7f58e",
      "bytes": 224262
    },
    "chembl": {
      "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_g4_audit.json",
      "sha256": "35fc008929bdca908f73ed8df47821de11e1ebe2c2d58c1f234ce6acfb85a91b",
      "bytes": 372399
    },
    "recovery": {
      "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w1/step11_stage2_5_2_w1_g4_recovery_audit.json",
      "sha256": "ca62461fb6d06040541e277a64b60f9a48af0a8ffccd4d36e6ef12582c5733df",
      "bytes": 214440
    },
    "stage253": {
      "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w1/step11_stage2_5_3_w1_p0_p1_audit.json",
      "sha256": "2b1c3dc643875cb85b4f0b65e027640f04486ca22c308c3bfb88ef4552e6b693",
      "bytes": 171415
    },
    "stage254": {
      "path": "benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w1/step11_stage2_5_4_w1_p1_source_verification_audit.json",
      "sha256": "497fd96da074ffc131caca2710134b13b020de0f1cd4545b69c4fc90b7362a89",
      "bytes": 177991
    }
  },
  "frozen_file_hashes": {
    "benchmarks/docking_search_v2/step11_stage2_5_3_w1_p0_p1_audit.py": "88e4ed8fdce6465b3b7ef327a47427d8a7fd5ccc62f775fd338bab2a2fbbfcd1",
    "benchmarks/docking_search_v2/step11_stage2_5_4_w1_p1_source_verification_audit.py": "30c084078fb854dc97700aaba727eeb2abe1e3458fccdd39cad408592cc212d5",
    "tests/unit/test_step11_stage2_5_3_w1_p0_p1_audit.py": "5a5868a562ed9df8ec544eea17bddafb640e1796ec06b2def49fc7435190a1dd"
  },
  "new_access_attempt_manifest": {
    "path": "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_5/w1/sources/access_attempts.tsv",
    "sha256": "bbbcb97f26ee1c85729c6241bd43264a744a85b6606b64b57cb702109cf4833e"
  },
  "new_access_attempt_bodies": [
    {
      "artifact_id": "paper2012_landing_full",
      "path": "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_5/w1/sources/paper2012_landing_full.body",
      "sha256": "d8f132a5c32dd95c501fccc9e837f376f53bd18d1644faacc9dd8fe74cd9afe2",
      "bytes": 5438
    },
    {
      "artifact_id": "paper2012_landing_abs",
      "path": "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_5/w1/sources/paper2012_landing_abs.body",
      "sha256": "43e7500eb639ea4c80617a2cd3bbd4778fcac3cf154b8be142cc5fe2643a4837",
      "bytes": 5434
    },
    {
      "artifact_id": "paper2012_supplementary",
      "path": "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_5/w1/sources/paper2012_supplementary.body",
      "sha256": "ce7be1704724f971b77dd8fdd53090594b803d235b455ffcdd41f35d6289b2dc",
      "bytes": 5438
    }
  ],
  "script_sha256": "7c83e3718c925a7cc1c0da01800b3f732550345a1f143df65a9dad76a6d18632",
  "evidence_json_self_hash_note": "JSON self-hash cannot be embedded; output_files lists CSV/MD/proposal hashes. Test verifies script_sha256 and all listed output file hashes."
}
```

## 9. Next decision for owner
- Keep frozen Contract v2 / G4 BLOCKED as default. No automatic expansion.
- If outside-whitelist expansion is desired, review the separate proposal only (licenses/terms, registration/fees, source-invariant checks, Kd/Ki separation, 3D mapping, leakage/dedup/split) before any acquisition or counting.
- For the two current dev rows: no promotion without primary 2012 full-text/supplement or other legally obtained experimental evidence; 410527 label remains UNKNOWN; both experimental stereo statements remain UNCONFIRMED.
- No further download attempt was made after all 3 new routes returned 403; do not retry failed URLs.

## 10. Verification commands
- `python3 benchmarks/docking_search_v2/step11_stage2_5_5_w1_p0_p1_followup_audit.py`
- `python3 -m pytest -q tests/unit/test_step11_stage2_5_5_w1_p0_p1_followup_audit.py`
- `python3 -m ruff check benchmarks/docking_search_v2/step11_stage2_5_5_w1_p0_p1_followup_audit.py tests/unit/test_step11_stage2_5_5_w1_p0_p1_followup_audit.py`
- `python3 -m pytest -q tests/unit/test_step11_stage2_5_3_w1_p0_p1_audit.py`
