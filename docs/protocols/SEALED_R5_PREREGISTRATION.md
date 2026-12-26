# Sealed-R5 Lock-1 Preregistration (Step 11 Stage 1 G6) — BLOCKED

- **Status:** `BLOCKED_HARD_MIN_NOT_MET` — Lock-1 NOT sealed, no `locked_v1/` created, `sealed_r5_manifest_sha256 = null`.
- **Base commit:** `275e69427abb6fb401c1e25d3d39376db6dab5ec` (v0.13.0-beta)
- **Contract:** `betelgeuze.step11_stage1_g4_g6_contract/1.0.0`
- **Claim flags:** all `False` (`claim_safe`, `calibrated`, `scientifically_validated`, `scientific_validity_green`, `product_qualified`).
- **Runs executed on Sealed-R5:** `docking_runs_executed=0`, `model_inferences_executed=0`, `rmsd_evaluations_executed=0`. Only Lock-1 crystal structure quality self-checks (RDKit + external PoseBusters 0.3.1 on experimental crystal coordinates) were run; no docking/rescoring/model inference/RMSD evaluation and NO Stage 2.
- **Temporal cutoff (frozen):** `rcsb_accession_info.initial_release_date >= 2025-01-01T00:00:00Z`.

## Frozen RCSB Search API v2 parameters

- Endpoint `https://search.rcsb.org/rcsbsearch/v2/query`
- AND group: `exptl.method == "X-RAY DIFFRACTION"`, `rcsb_entry_info.resolution_combined <= 2.5`, `rcsb_entry_info.nonpolymer_entity_count >= 1`, `rcsb_accession_info.initial_release_date >= 2025-01-01T00:00:00Z`.
- Total matching entries: **14,146**; all 14,146 fetched through RCSB GraphQL (missing 0) for R_free + nonpolymer descriptors.
- RCSB PDB data license: CC0 1.0; raw candidates/caches live only under persistent vault `/home/betelgeuze/.betelgeuze/sealed_r5_vault/` (never git).

## Exact filter funnel (honest, no weakened filters)

1. GraphQL metadata + `R_free <= 0.28`: 13,326 of 14,146 pass (820 fail R_free/parse).
2. Drug-like ligand prefilter (CCD nonpolymer, RDKit valid, heavy atoms 10–60, MW 150–750 Da, rotatable bonds 0–15, allowed organic elements, fully specified stereochemistry, single fragment, common solvents/buffers/ions/cofactors/sugars/lipids excluded): **3,166** entries with ≥1 passing ligand (3,333 ligand entities). Details: excluded CCD IDs 23,396 entity occurrences; name excluded 1,426; heavy atoms 2,015; MW 403; rotamers 173; tetrahedral unspecified 3,992; double-bond unspecified 289; RDKit invalid 135; metal/other element 82; no SMILES 5; entries with no passing ligand 10,160.
3. Candidate mmCIF download: top **2,800** passing entries by deterministic `(resolution, R_free, PDB ID)` order downloaded into persistent vault candidates (366 remaining prefilter entries were not downloaded — honest shortfall).
4. Strict crystallography checks on 2,800: ligand occupancy exactly 1.0, no altloc, exactly one chosen ligand residue instance/single binding site, finite coordinates, non-covalent (no covalent `_struct_conn` involving ligand), heavy atom count 10–60, complete ligand vs CCD atom count. **837 pass**; rejections: occupancy not 1.0 830, ligand instance count !=1 1,012, covalent `struct_conn` 118, altloc 1, heavy atom count 2.
5. External **PoseBusters 0.3.1** crystal self-check (crystal protein + crystal ligand only; **no docking/inference**) requiring 100% PASS on all boolean checks for BOTH `PoseBusters(config="dock")` and `PoseBusters(config="redock")`: **772 pass**; rejects: PB failed 30, RDKit sanitize failure 25, template atom mismatch 10.
6. Zero-leakage audit on 772 using real **MMseqs2 15-6f452** (binary sha256 `190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7`) full-chain identity `<0.30` (including global alignment verification `identities/min(len_a,len_b)`), binding-site `<=5.0 Å` heavy-atom sequence identity `<0.40` (true crystal site sequences for Sealed-R3/R4; conservative full-chain fallback reference where prior coordinates are not persistent/G4 pool), RDKit Morgan ECFP4 (r=2, 2048-bit) Tanimoto `<0.85`, exact InChIKey/canonical SMILES overlap, and PDB ID exclusion against ALL prior cohorts (`R3.5-train-4269` incl. Cluster-Val-534, `CASF-2016-285`, `CASF-85`, `PoseBusters-120`, `PB-Unseen-100`, `Sealed-R3-180`, `Sealed-R4-Drug-120`, `LIT-PCBA-10`) PLUS w1 `g4_exclusion_pool.json` (`G4-BindingDB-pool`, 17,075 PDB IDs / 1,810 ligands / 1,263 target sequences; pool sha256 recorded in evidence). Prior reference union: 21,548 PDB IDs; 4,775 unique prior+G4 full-chain sequences; 7,050 canonical prior/G4 ligand SMILES; LIT-PCBA ligand library streaming scan: **1,565,523** ligand rows (actives+decoys across 10 targets; 0 invalid), plus 308 true crystal binding-site reference sequences + 4,775 full-chain fallback site references.
7. Leakage results on 772: PDB ID overlap 46 queries; ligand overlap (exact and/or Tanimoto ≥0.85) 142; binding-site ≥0.40 151; full-chain MMseqs2 default fident ≥0.30 702; global pairwise verification ≥0.30 rejects 361 of 460 id/ligand/site-clean candidates; LIT scan exact overlap 61 queries / Tanimoto ≥0.85 107 queries (union 107).
8. **Final clean counts after ALL filters including LIT scan:**
   - MMseqs2 default fident strict: **47** (<100)
   - MMseqs2 `--seq-id-mode 1` shorter-length normalized: **89** (<100)
   - Independent global pairwise alignment verified (`identities/min(len_a,len_b)`): **82** (<100)
   - **Hard minimum = 100; target = 150–180.** All modes are below hard minimum, so **Sealed-R5 Lock-1 is BLOCKED**; filters were NOT weakened and no Lock-1 manifest was frozen.
9. Self-diversity: MMseqs2 15-6f452 connected components at full-chain identity ≥0.30 on the 772 PB passes yield **58 clusters** (largest cluster 603 due repeated target/homolog structures); fewer than 150 clusters, so the conditional one-complex-per-cluster rule was not applied because no eligible N≥150 cohort exists. Global-clean candidates span 22 distinct clusters; detailed cluster counts in evidence JSON.

## Vault / manifest / locks

- Persistent vault: `/home/betelgeuze/.betelgeuze/sealed_r5_vault/`; raw candidate mmCIFs in `candidates/`; work caches in `work/`.
- `locked_v1/` **does not exist** (not sealed). No `chmod 0400/0500` lock was created because hard-min was not met.
- Compact candidate inventory manifest (persistent, not raw coords/sequences): `/home/betelgeuze/.betelgeuze/sealed_r5_vault/candidate_inventory_compact.json`; SHA-256 `b6d35a19d7aa22ff80bc4563e9fe0bcfd5a8c70e6b698c2e15f4295d33ac6e85` (candidate list compact fields/sequence hashes only; no raw data committed).
- **Lock-2 single-shot unlock rule (frozen):** `locked_v1/` may only be unlocked by explicit owner approval, single-shot, with a signed unlock receipt; **any re-evaluation of Sealed-R5 automatically demotes it to `historical_holdout_reassessment`** and invalidates sealed-generalization claims. Stage 2 does not start automatically. Replenishing candidate structures requires a new owner-approved preregistration and must reuse these frozen filter thresholds without weakening.

## Frozen Phase B / Stage 2 acceptance criteria (4 axes, not run)

1. **Structure/pose validity:** 100% PoseBusters (0.3.1) chemical/steric validity on the locked cohort and no unresolved clashes/geometry failures.
2. **Pose accuracy:** predeclared Top-1/Top-3 success (RMSD ≤ 2.0 Å) reported on the locked cohort without tuning on Sealed-R5.
3. **VS affinity/ranking:** only assay-type-separated Kd or Ki (never pooled), no surrogate fallback; report rank metrics with locked evaluation protocol; claims remain False unless separately qualified.
4. **Determinism/provenance:** bit-identical reruns/checkpoint resumes, zero leakage audit audit-trail, and sealed manifest/file SHA-256 inventory unchanged; all claim flags remain False.

## Honest gaps / notes

- No `locked_v1` exists because final clean count <100 hard minimum (82 best global-verified; 47 default MMseqs2 fident); target N≥150 also not reached. This is reported as BLOCKED per contract instead of weakening filters.
- Prior-cohort binding-site sequences were extracted from persistent crystal structures for Sealed-R3/R4 (308 unique true sites); for other prior cohorts lacking persistent coordinates and for w1's G4 pool (sequences only), full-chain sequences were used as a conservative binding-site fallback reference (4,775 sequences). 366 prefilter-qualified entries were not downloaded.
- RDKit/gemmi/PoseBusters were used only for crystal quality checks; no docking/rescoring/model inference/RMSD evaluation ran; Zero-Torch invariant preserved.
