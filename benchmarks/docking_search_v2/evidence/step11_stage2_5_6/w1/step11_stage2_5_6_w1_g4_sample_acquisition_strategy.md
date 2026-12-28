# Stage 2.5.6 W1 task 5: G4 sample-acquisition strategy and public-source verification

- Verification date: 2026-12-28
- Branch: `codex/step11-s25-w1-g4`; base commit before task 5: `1c67def7310a3dfc91204b12bac861970dec8e09`
- Snapshot gate: `BLOCKED`; official Tier-A eval counts: **Ki 2/200**, **Kd 0/200**; shortfalls **Ki 198**, **Kd 200**
- Measured actual new formal eligible increment from this task: **Ki 0**, **Kd 0** (total 0)
- All claim flags remain false; `locked_v1` absent; sealing/training/docking/model-inference remain unauthorized.

## ChEMBL 2,064 screening-row accounting

All 2,064 rows are partitioned into six exclusive buckets (sum = 2,064). The 406 accepted rows are then partitioned into 37 strict-3D-valid and 369 strict-3D-invalid records; multi-reason occurrences are kept separate from record counts.

| Disposition | Rows | Share of 2064 | Re-acquisition verdict |
|---|---:|---:|---|
| `accepted_strict_numeric_Kd` | 406 | 19.6705% | NO_FOR_OFFICIAL_G4_INCREMENT |
| `excluded_ic50` | 660 | 31.9767% | NO |
| `excluded_kinetic_rate` | 907 | 43.9438% | NO |
| `excluded_thermodynamic` | 84 | 4.0698% | NO |
| `excluded_kd_non_strict_relation` | 4 | 0.1938% | NO |
| `excluded_uppercase_KD_missing_unit` | 3 | 0.1453% | NO |

Accepted-406 downstream: 37 strict-3D valid records / 18 PDBs / 18 IKs -> 18 dedup groups -> 15 kept + 3 conflicts -> **0 clean** (license CC BY-SA rejected; all 15 kept groups flagged leakage).

Strict-3D invalid reason occurrences: no_ligand_pdb_mapping=246, no_target_sequence_match_in_cif=907, ligand_element_composition_mismatch=10, no_ligand_contacting_chain_sequence_match=4. Affected records (not additive): 246/119/5/4. Exclusive partition remains 37+369=406.

## Candidate-ledger and shortfall snapshot

| Layer | Clean / eligible | Dedup & conflicts | Official increment | Decision |
|---|---|---|---:|---|
| `L1_stage25_baseline` | 18 (3 Tier-A + 15 Tier-B) | 328 baseline groups + 16 conflicts; independent rescan 329 kept (extra 2v6n/XP1 rejected strict 3D) | 0 (baseline) | KEEP_FROZEN_BASELINE; 198 Ki and 200 Kd short of 200-floor |
| `L2_stage25_2_recovery` | 6 (4 baseline overlaps + 2 new dev-only: 410527/410529; 3I4A/2JAJ) | 381 kept groups + 14 conflicts from 395 unique groups | 0; new2 remain DEV_ONLY (stereo/label conflict) | KEEP_6_CLEAN_OF_WHICH_2_DEV_ONLY; no promotion |
| `L3_chembl_37_2064` | 0 (15 flagged leakage; CC BY-SA license rejected) | 18 groups -> 15 kept + 3 conflicts | 0 | REJECT_UNDER_FROZEN_CONTRACT |
| `L4_official_g4_gate` | 3 Tier-A (2 Ki, 0 Kd) + 15 Tier-B | official gate uses frozen baseline split; no new eligible groups | 0 (S0 measured actual) | KEEP_BLOCKED; no sealing/training/promotion |

## Live public-source verification (2026-12-28)

Checked 13 named routes / 13 distinct URLs. Prior failed URLs were indexed; **0** new URLs overlap prior failed URLs. No login, registration, API key, payment, or Cloudflare/CAPTCHA bypass was used.

| # | Source | Status summary | Contract license | Acquired rows | New formal Ki/Kd | Stop criterion |
|---:|---|---|---|---:|---:|---|
| 1 | BindingDB_direct | No new HTTP access in this task; frozen archive SHA-256 verified | ALLOWED (BindingDB_direct) | 0 | 0/0 | Stop on this snapshot; only owner-approved prospective release plus resolved original labels/stereo can qualify. |
| 2 | RCSB_PDB | No new HTTP access in this task; frozen CIF/CCD caches verified by prior stages | ALLOWED (RCSB_PDB; structure only) | 0 | 0/0 | Stop if no independent direct affinity record exists for the matched complex. |
| 3 | ChEMBL_37 | No new HTTP access; frozen ChEMBL_37 evidence verified | REJECTED (CC BY-SA 3.0 not allowed) | 0 | 0/0 | Stop; license explicitly rejected and leakage flags leave 0 clean. |
| 4 | LIT-PCBA | No new HTTP access in this task; frozen leak scan verified | NOT_AN_ALLOWED_AFFINITY_SOURCE | 0 | 0/0 | Do not count reference compounds as new samples. |
| 5 | PubChem | No new HTTP access in this task; prior cached 2 CID lookups verified | AUXILIARY_ONLY (not an affinity source) | 0 | 0/0 | Stop if no primary affinity source is linked. |
| 6 | Guide_to_Pharmacology_GtoPdb | HEAD webServices 200, GET webServices 200; HEAD targets/1 401, GET targets/1 401; GET access policy 200 | OUTSIDE_WHITELIST (ODbL/CC BY-SA; registration/fee) | 0 | 0/0 | Stop if login/API key/corporate fee or contract license change is required; also stop if no direct Kd/Ki + pH/temperature + ligand 3D match can be verified. |
| 7 | PDBbind_plus | HEAD home 200; GET home 200 (664 B SPA); GET JS bundle 200 (90,242 B) | OUTSIDE_WHITELIST (commercial subscription) | 0 | 0/0 | Stop if payment/subscription, license restriction, or contract change is required; do not use unpaywalled mirrors or bypass. |
| 8 | PDBbind_legacy | HEAD 403; GET 403 (146 B nginx Forbidden) | OUTSIDE_WHITELIST / NOT ACCESSIBLE | 0 | 0/0 | Stop after 403; do not bypass block or guess alternate URLs. |
| 9 | DrugBank | HEAD latest 200; GET /releases 403 Cloudflare challenge (title 'Securing Connection'); no GET body for latest; cached prior license page SHA verified | OUTSIDE_WHITELIST (non-commercial/login) | 0 | 0/0 | Stop if account login, non-commercial-only license, paused academic downloads, or contract change is required; do not bypass challenge. |
| 10 | BioLiP | HEAD BioLiP 200, GET BioLiP 200; GET download 200; GET lab home 200; HEAD BioLiP2 404; biolip_prior_cached_stage253 exact-path hash verified | OUTSIDE_WHITELIST (non-commercial; secondary aggregator) | 0 | 0/0 | Stop if non-commercial-only use, secondary aggregation cannot be traced to primary experiments, or contract change is required; do not count LLM-mined affinity without primary confirmation. |
| 11 | HiQBind | HEAD HiQBind 404, GET HiQBind 404 (1,310 B); GET Zhang lab home 200; no HiQBind link on home | NOT_ACCESSIBLE / UNVERIFIED | 0 | 0/0 | Stop if official URL is 404 and no link appears on lab portal; wait for owner-provided URL. |
| 12 | PDSP | No new access attempted; prior frozen audit reported unavailable | NOT_VERIFIED / OUTSIDE_WHITELIST | 0 | 0/0 | Stop while unavailable; no URL guessing. |
| 13 | Binding_MOAD | No new access attempted; prior frozen audit reported unavailable/anomaly | NOT_VERIFIED / OUTSIDE_WHITELIST | 0 | 0/0 | Stop while unavailable/anomalous; no URL guessing. |

Key verified facts:
- GtoPdb docs/policy reachable; unauthenticated API target request returned **HTTP 401 API key missing**; registration/API key required and commercial entities pay an annual fee; ODbL 1.0 + CC BY-SA 4.0.
- PDBbind+ serves only an SPA shell at public GET; bundled JS states PDBbind was free through version 2020 and **commercialized since version 2021** with subscription fee and register/payment APIs; no data downloaded.
- PDBbind legacy `http://www.pdbbind.org.cn/` returned **HTTP 403**; HiQBind `/HiQBind/` and BioLiP2 returned **HTTP 404**; no URLs guessed beyond official entry points.
- DrugBank `/releases` returned **HTTP 403 Cloudflare challenge**; cached license page (v5.1.22) states Open Data CC0, other datasets Attribution-NonCommercial 4.0, academic downloads temporarily paused, login/password required. No login attempted.
- BioLiP current page serves publicly (non-commercial research use; BioLiP3 aggregates PDB + curated/LLM literature affinity); download page notes binding affinity data available but also PDBbind-CN affinity removal due to licensing. No bulk download performed.

## Measured actual vs hypothetical scenarios

| Scenario | Type | Counted in official gate? | Ki/200 | Kd/200 | Added Ki/Kd (hypo) | Stop criterion |
|---|---|---|---:|---:|---|---|
| `S0_actual_verified_2026_12_28` | MEASURED_ACTUAL | TRUE | 2 | 0 | 0/0 | Stop attempting to reach 200 through frozen BindingDB/ChEMBL/RCSB snapshot; 0 new eligible; owner must decide next protocol/source scope. |
| `S1_hypothetical_promote_two_dev_only_rows` | HYPOTHETICAL_NOT_COUNTED | FALSE | 4 | 0 | 2/0 | Stop pursuing as a standalone completion path: even +2 Ki gives 4/200 (196 short) and every further row requires same primary+leakage+split proof; do not promote while stereo UNKNOWN. |
| `S2_hypothetical_resolve_all_known_conflicts_and_dev_rows` | HYPOTHETICAL_NOT_COUNTED | FALSE | 22 | 4 | 20/4 | Stop as completion route: even all known conflicts resolved + 2 dev rows gives at best 22/200 Ki and 4/200 Kd, still far below floor. |
| `S3_hypothetical_reacquire_chembl_excluded_1658_under_contract_change` | HYPOTHETICAL_NOT_COUNTED | FALSE | unquantified; no measured increase | unquantified; no measured increase | unquantified (upper-bound 1658 if every excluded row were magically made eligible)/unquantified | Stop unless owner explicitly changes contract and a bounded pilot confirms direct Kd/Ki + 3D + leakage clearance; never substitute IC50/kinetics/thermodynamics. |
| `S4_hypothetical_license_gtopdb_pdbbindplus_or_noncommercial_sources` | HYPOTHETICAL_NOT_COUNTED | FALSE | unknown; no measured increase | unknown; no measured increase | unknown (no data acquired; must not estimate without pilot)/unknown (no data acquired; must not estimate without pilot) | Stop immediately if login/API key/payment is required without owner approval, if license forbids commercial/redistribution, or if no concrete direct Kd/Ki pilot records pass 3D/leakage; do not bypass restrictions. |

## Decision and non-sealing declarations

- Official G4 gate remains **BLOCKED**; actual verified increment is **0**. Hypothetical scenarios S1-S4 are explicitly not counted and do not alter any official number.
- Frozen contract, whitelist, baseline split, and frozen evidence are unchanged. 410527/410529 remain DEV_ONLY with experimental stereochemistry UNCONFIRMED; no IC50/kinetics/thermodynamics substitution.
- Owner decision is required on whether to keep the frozen whitelist (no additional eligible source found) or authorize a license/protocol change plus bounded pilot with legal/verification budget.
- Zero torch import and zero network calls in the generation script; live verification used direct public curl requests with archived response bodies/hashes; no access restriction bypass.

JSON evidence: `benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/step11_stage2_5_6_w1_g4_sample_acquisition_strategy.json`
