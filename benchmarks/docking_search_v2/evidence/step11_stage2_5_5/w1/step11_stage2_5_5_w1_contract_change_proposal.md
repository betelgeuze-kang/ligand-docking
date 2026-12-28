# Stage 2.5.5 W1 — Protocol/Contract Change Proposal (NOT APPROVED)

- Generated: `2026-12-28T01:59:57Z`
- Branch: `codex/step11-s25-w1-g4`; task start `0b0e940c7c09f5017cce0f776f2afa90296a1995`; P0 commit `ee449428fbcf4f75d89bf061da1951b8974c50d2`
- **Status: PROPOSAL ONLY — NO CONTRACT CHANGE APPLIED — NO WHITELIST CHANGE — NO ACQUISITION.**
- Frozen invariants unchanged: `K=101`, official G4/Ki `2/200`, Kd `0/200`, G4 BLOCKED, G6 BLOCKED, R4.1 BLOCKED, `locked_v1` absent.

## Scope
This document is a separate policy proposal, not evidence of owner approval. It proposes conditions for considering curated public affinity sources outside the frozen G4 whitelist (`BindingDB_direct` CC BY 4.0 and `RCSB_PDB` CC0 1.0 only). It does not acquire data, alter the frozen contract, promote dev rows, count existing clean groups as new, or unblock sealing.

## Why a contract decision is needed
- Frozen whitelist allows only `BindingDB_direct` (direct curated records, CC BY 4.0) and `RCSB_PDB` (CC0 1.0, 3D only).
- Current snapshot yields 0 new eligible formal-eval samples; the only 2 new BindingDB rows are CONFLICT/DEV_ONLY.
- ChEMBL (`ChEMBL_37`) is rejected under frozen terms (CC BY-SA 3.0) and also has 15/15 kept groups binding-site leaked and 0 clean groups; it is not recommended for reopening.
- Outside-whitelist sources below have not been acquired; their actual new-sample count is `UNKNOWN`.

## Outside-whitelist sources considered (no acquisition)
| source | license / terms | cost | potential route | status | approval needed |
|---|---|---|---|---|---|
| Guide_to_Pharmacology_GtoPdb | Database ODbL 1.0; contents CC BY-SA 4.0; downloads require registration/agreement; commercial organisations pay access fees | 높음(등록/동의, commercial fee 가능, ligand/3D mapping 필요) | Potential curated quantitative Kd/Ki route; not yet verified or acquired; UNKNOWN count. | OWNER_DECISION_REQUIRED; PROPOSAL_ONLY_NO_ACQUISITION | explicit owner decision + written license/terms review before any access |
| PDBbind | Not verified in this run; historically academic registration/commercial licensing | 중/고(등록·라이선스·3D mapping) | Potential structure-linked Kd/Ki source; license/registration not verified in this run; must exclude IC50 and separate Kd vs Ki before counting. | OWNER_DECISION_REQUIRED; PROPOSAL_ONLY_NO_ACQUISITION | explicit owner decision + written license/terms review before any access |
| HiQBind | Not verified in this run | 미확인 | Potential source but count and Kd/Ki availability UNKNOWN. | OWNER_DECISION_REQUIRED; PROPOSAL_ONLY_NO_ACQUISITION | explicit owner decision + written license/terms review before any access |
| DrugBank | Academic license free only for eligible academic users; commercial license paid; Open Data subset includes CC BY-NC 4.0 and selected CC0 | 높음(기관/상업 라이선스, 계정·등록) | Potential drug/affinity metadata but exact Kd/Ki coverage UNKNOWN; license restricted. | LOWER_PRIORITY_OWNER_DECISION_ONLY | explicit owner decision + written license/terms review before any access |
| BioLiP | Free for non-commercial research use (cached BioLiP3 page) | 중/고(비상업 조건·제3자 집계 provenance·3D mapping) | Secondary aggregator metadata; original source and Kd/Ki quantities UNKNOWN. | LOWER_PRIORITY_OWNER_DECISION_ONLY | explicit owner decision + written license/terms review before any access |

## Mandatory conditions for any future amendment
1. Explicit owner-approved contract amendment document that names each added source, license/terms, permitted commercial/research use, and any registration/fee; no implicit or test-only expansion.
2. No acquisition of new sources before approval. Any approved access must respect license, registration, fee, rate limits, and redistribution terms.
3. Preserve all frozen Stage 2.5/2.5.1/2.5.2/2.5.3/2.5.4 evidence and hashes; add a new versioned evidence set only.
4. Tier-A strict rules remain: direct numeric Kd or Ki with relation `=`, pH 5–9, temperature 4–45 C; no IC50 substitution; no docking/model inference as evidence; 3D/CCD ligand-target mapping required.
5. Separate Kd and Ki counts; keep Kd/Ki quantities, source DOI/PMID/patent, compound number, stereochemistry, and 3D mapping in separate fields.
6. Require source-invariant identity check (provided key vs structure key vs original experimental evidence), original compound-number evidence, and explicit UNKNOWN when primary text/supplement is unavailable.
7. Require dedup, leakage/exposure scan, and a pre-registered independent train/eval split before counting any sample; existing selection re-analysis is never counted as new.
8. Keep `DEV_ONLY_NOT_PROMOTED` until all checks pass; no automatic promotion; no G4/G6/R4.1 unblocking until official thresholds are met (>=200 per assay type).
9. Report denominators and drop reasons for every funnel step and publish a separate table of unconfirmed quantities.

## Decision options for the owner
- **Option A (default):** Keep frozen whitelist; accept 0 new public samples from this route and preserve G4 BLOCKED. No new acquisition.
- **Option B:** Approve license/terms/cost review for the highest-priority outside sources only (GtoPdb first; then PDBbind; others lower priority). A bounded, approved pilot must pass all mandatory conditions before any sample is counted.
- **Option C:** Decline outside-whitelist expansion and pursue new prospective experiments under a separate protocol; not part of this audit and not authorized here.

## Explicit non-claims
- This proposal is not owner approval; it does not change `contract_whitelist_status` or the G4 gate.
- The 2 dev rows (410527, 410529) remain unpromoted; hypothetical best case is still only 4/200 Ki and 0/200 Kd (far below 200), and is not a claim.
- No full text/supplement was obtained from the 3 additional T&F routes (all 403 Cloudflare); 410527 label `1d/(8)` remains UNKNOWN.
