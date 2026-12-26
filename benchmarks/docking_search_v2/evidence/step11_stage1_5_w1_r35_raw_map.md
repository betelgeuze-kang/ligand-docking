# Step 11 Stage 1.5 — W1 Exhaustive Raw R3.5 & smina Per-Case Prediction Inventory + Exact RR7 Overlap Join

- **Schema/stage/version**: `betelgeuze.step11_stage1_5_w1_r35_raw_map/1.0.0` / `STEP11_STAGE1_5_RESEARCH_DISCOVERY` / `v0.13.0-beta`; base `2b09102eb7584894a54944a5f566873284a1dcc7`; branch `w1/step11-stage1-5-r35-raw-map`; worker code commit `0a7ee28a91901ee387a52a7e00f6a2e17794f95c`
- **Claim flags**: all `False` `{"calibrated": false, "claim_safe": false, "product_qualified": false, "scientific_validity_green": false, "scientifically_validated": false}`
- **Zero actions**: GPU `0`, new docking `0`, training `0`, Sealed-R5 vault/eval `0`, locked_v1 exists `False`, Torch imported `False`, G4/G6 `BLOCKED`, STAGE2_TRAINING_AUTHORIZED `False`

## 1. Cohort raw inventory & availability

| Cohort | N card | Vault PDBs | Raw cases | Availability | R3.5 PB-Valid&<=2Å | smina PB-Valid&<=2Å | Best-Pol<=2Å | R3.5 PB Chem-Valid | R3.5 median RMSD | smina median RMSD |
|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|
| CASF-85 | 85 | 85 | 85 | **PAIRED_AVAILABLE** | 45 | 47 | 70 | 85 | 1.9431 | 1.807 |
| CASF-2016 | 285 | 285 | 0 | **RAW_PREDICTIONS_MISSING** | n/a | n/a | n/a | n/a | n/a | n/a |
| PB-120 | 120 | 120 | 120 | **PAIRED_AVAILABLE** | 86 | 74 | 106 | 120 | 1.2332 | 1.4095 |
| PB-Unseen-100 | 100 | 100 | 100 | **PAIRED_AVAILABLE** | 55 | 46 | 76 | 100 | 1.8064 | 2.0996 |
| Sealed-R3 | 180 | 180 | 180 | **PAIRED_AVAILABLE** | 87 | 81 | 136 | 180 | 2.09 | 2.5255 |
| Sealed-R4-Drug | 120 | 120 | 120 | **PAIRED_AVAILABLE** | 62 | 47 | 0 | 119 | 1.8329 | 2.5619 |
| LIT-PCBA | 10 | 10 | 0 | **RAW_PREDICTIONS_MISSING** | n/a | n/a | n/a | n/a | n/a | n/a |

### Raw files, duplicates/legacy conflicts, and searched paths

**CASF-85** — availability `PAIRED_AVAILABLE`, denominator conserved `True`
- raw `authoritative_betelgeuze_r35`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/r35_mc_b0_casf85.json` exists `True` bytes `111437` SHA-256 `08f7f438f452843eab0632ea2e4ca25a9e6ba15ec57e715fa811929fbfc134fe`
- raw `authoritative_smina`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/step4_r3_casf85_smina.json` exists `True` bytes `29813` SHA-256 `a129e157fb5593567fa038832ec17a9e3e2d58e3a7a6c4ac8151dfb91d393cc3`
- raw `case_id_manifest`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_results/stage2/casf85_manifest.json` exists `True` bytes `99399` SHA-256 `bbb8f578d1088377a0b956ec264791acbebd22525e9b79a1112e317c5afe89a2`
- duplicate/legacy `duplicate_smina`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_results/stage2/step4_casf85_smina.json` exists `True` SHA-256 `a129e157fb5593567fa038832ec17a9e3e2d58e3a7a6c4ac8151dfb91d393cc3`; byte-identical duplicate of authoritative smina file
- duplicate/legacy `alternate_r35_config_4R3-PairNN`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/unscrambled_casf85.json` exists `True` SHA-256 `4635737e785a5bebbe4d82a14eb6eba9cf893355eb155fad904354245d5a2c58`; B0/4R-Linear per-case identical to r35_mc_b0; third config is 4R3-PairNN (not R3.5-MC-B0); 4R3-PairNN count 45 equals R3.5 count 45 but config label differs
- duplicate/legacy `legacy_r3_eval_4R3-PairNN`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/step4_r3_casf85_eval.json` exists `True` SHA-256 `f423bbfa007486ab685903062f9478deee1ba35c8932f60167d7594502d480bb`; legacy 4R3-PairNN count 48 conflicts with R3.5-MC-B0 45; not authoritative
- duplicate/legacy `legacy_stage2_bg`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_results/stage2/step4_casf85_bg.json` exists `True` SHA-256 `26a14ddc88ffbe1edb8f47e99b8dc6d825de48868a486be002e07949170b4180`; legacy Baseline/4B-Ranker counts 41 conflict with R3.5-MC-B0 45; not authoritative

**CASF-2016** — availability `RAW_PREDICTIONS_MISSING`, denominator conserved `True`
- **RAW_PREDICTIONS_MISSING** — searched paths:
  - `/tmp/step10_waveA/w1/casf2016/manifest.json` exists `False` kind `missing` — WaveA CASF-2016 manifest referenced by step10_waveA_vs_casf2016_baseline.json
  - `/tmp/step10_waveB/n25_diag/n25_diagnosis.json` exists `False` kind `missing` — Wave10B N25 diagnosis raw file referenced by step10_waveB_r4_pose_vs_report.json
  - `/tmp/step10_waveA/w1/casf2016` exists `False` kind `missing` — WaveA CASF-2016 raw prediction directory
  - `/home/betelgeuze/.betelgeuze/benchmarks/casf2016_rcsb` exists `True` kind `directory` — persistent CASF-2016 RCSB structures + manifest only (no per-case predictions)
  - `/home/betelgeuze/.betelgeuze/benchmarks/casf2016_rcsb/manifest.json` exists `True` kind `file` — CASF-2016 285 structure manifest only
  - `/home/betelgeuze/분자동역학/data/public_benchmarks/pdbbind_casf_pose_affinity` exists `True` kind `directory` — CASF-2016 labels/poses archives; no model predictions
  - `/home/betelgeuze/분자동역학/benchmarks/docking_search_v2/evidence/step10_waveA_vs_casf2016_baseline.json` exists `True` kind `file` — partial raw artifact: 25-case WaveA docking_outcomes (paired R3.5/smina/B0) + 25 scoring rows; not full N=285
  - `/home/betelgeuze/분자동역학/benchmarks/docking_search_v2/evidence/step10_waveB_r4_pose_vs_report.json` exists `True` kind `file` — summary only: 283/285 scoring/ranking + N25 e4/e16 summary; no full per-case raw rows
  - `/home/betelgeuze/분자동역학/benchmarks/docking_search_v2/evidence/step10_waveA_ranking_gap_audit.json` exists `True` kind `file` — ranking-gap audit covers CASF-85/Drug-like-398/Source-C-87 only; no CASF-2016 full raw
  - `/home/betelgeuze/분자동역학/benchmarks/docking_search_v2/step10_waveA_casf2016_baseline.py` exists `True` kind `file` — WaveA script only; no raw per-case prediction data
  - `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch` exists `True` kind `directory` — searched recursively for casf2016 raw prediction files; none found
  - `/home/betelgeuze/.betelgeuze/benchmarks` exists `True` kind `directory` — searched recursively for casf2016 raw prediction files; only casf2016_rcsb structures/manifest found
  - `/tmp` exists `True` kind `directory` — searched for step10_waveA/step10_waveB raw dirs; only step11_stage1_5 present
  - `git_history:git rev-list --all --objects` exists `False` kind `missing` — searched tracked+history object names for casf2016 raw prediction files; only evidence/scripts found

**PB-120** — availability `PAIRED_AVAILABLE`, denominator conserved `True`
- raw `authoritative_betelgeuze_r35`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/r35_mc_b0_posebusters120.json` exists `True` bytes `158176` SHA-256 `852092392d804ea323813a130e7a79e5984754dbac92dfc47126adf9a989a465`
- raw `authoritative_smina`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/step4_r3_posebusters120_smina.json` exists `True` bytes `42541` SHA-256 `b535d985da4747bea8080fb1560977dc094ff434a517d6a179354c7e456ce573`
- raw `case_id_manifest`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_results/stage2/posebusters_ext_manifest.json` exists `True` bytes `159327` SHA-256 `27426a938404adeba5fe86f37a0f794cbe8c749da18192433b38cc2b822396d4`
- duplicate/legacy `duplicate_smina`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_results/stage2/step4_posebusters_smina.json` exists `True` SHA-256 `b535d985da4747bea8080fb1560977dc094ff434a517d6a179354c7e456ce573`; byte-identical duplicate of authoritative smina file
- duplicate/legacy `alternate_r35_config_4R3-PairNN`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/unscrambled_posebusters120.json` exists `True` SHA-256 `e3cfdab09a0540fea5ce8d4c95a8185e7a1455957e588e3a10791f99dbfbe06b`; B0/4R-Linear per-case identical; third config 4R3-PairNN count 84 conflicts with R3.5-MC-B0 86; not authoritative
- duplicate/legacy `legacy_r3_eval_4R3-PairNN`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/step4_r3_posebusters120_eval.json` exists `True` SHA-256 `926a62c69d523121741cd72a585a651f8b235f3f6f98c68892af739cd3e5a2a5`; legacy 4R3-PairNN count 74 conflicts with R3.5-MC-B0 86; not authoritative
- duplicate/legacy `legacy_stage2_bg`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_results/stage2/step4_posebusters_bg.json` exists `True` SHA-256 `fd4d441f2eac530352a40f38d29c6299251c567459eb502a6bec60041461ec55`; legacy Baseline/4B-Ranker counts 71 conflict with R3.5-MC-B0 86; not authoritative

**PB-Unseen-100** — availability `PAIRED_AVAILABLE`, denominator conserved `True`
- raw `authoritative_betelgeuze_r35`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/r35_mc_b0_pb_unseen.json` exists `True` bytes `131322` SHA-256 `ce2746485fd563317312fdbc9aaf2aa6e6f3e357cfb609ef6d5b66dd61c9c1f8`
- raw `authoritative_smina`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/step4_r3_pb_unseen_smina.json` exists `True` bytes `35743` SHA-256 `b535ac7ee6365061248b7c304b18190f4fa04629157b25327c3b458e034219c8`
- raw `case_id_manifest`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r2/round2/pb_unseen_manifest.json` exists `True` bytes `133427` SHA-256 `f7ac6c5f74d35f7eec09f2771c674859edef2a0bc146805e9917ec9982f80a53`
- duplicate/legacy `alternate_r35_config_4R3-PairNN`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/unscrambled_pb_unseen.json` exists `True` SHA-256 `625011f58b4ab1b23404cfe99ca02233f16dacf77c341f57539ba47ed8c3fb23`; B0/4R-Linear per-case identical; third config 4R3-PairNN count 51 conflicts with R3.5-MC-B0 55; not authoritative
- duplicate/legacy `legacy_r3_eval_4R3-PairNN`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/step4_r3_pb_unseen_eval.json` exists `True` SHA-256 `84db53f8d7c73c7d5323d1709484e1dbdaeea131b85237f0291d6d24d96b8653`; legacy 4R3-PairNN count 42 conflicts with R3.5-MC-B0 55; not authoritative

**Sealed-R3** — availability `PAIRED_AVAILABLE`, denominator conserved `True`
- raw `authoritative_betelgeuze_r35`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/r35_mc_b0_sealed_r3.json` exists `True` bytes `241855` SHA-256 `688186efff03190cc15d8afcfb0d1fe437ec2f345c669e9cb3769527dd6097e1`
- raw `authoritative_smina`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/step4_r3_sealed_r3_smina.json` exists `True` bytes `62947` SHA-256 `492335d849e374f92974fa62792681b45950fe25b181d0a5bc9d4d81159fbc93`
- raw `case_id_manifest`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/sealed_r3_manifest.json` exists `True` bytes `423345` SHA-256 `1a032ac479e9f3030aab5974b042a3103b07199a7e1318a83a8c2d4cb64d0d49`
- duplicate/legacy `alternate_r35_config_4R3-PairNN`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/unscrambled_sealed_r3.json` exists `True` SHA-256 `8106c6aded17482287ad4630e153af637c1cc661c2e591e00e646dcd3ffe2661`; B0/4R-Linear per-case identical; third config 4R3-PairNN count 87 equals R3.5 count 87 but config label differs; not authoritative
- duplicate/legacy `legacy_r3_eval_4R3-PairNN`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/step4_r3_sealed_r3_eval.json` exists `True` SHA-256 `e24032e8101a9f80e6547acbc631250396bc6dd8766b4b9762113f013e24fab7`; legacy 4R3-PairNN has 178 rows (2 PDBs missing) and count 81; conflicts with R3.5-MC-B0 87; not authoritative

**Sealed-R4-Drug** — availability `PAIRED_AVAILABLE`, denominator conserved `True`
- raw `authoritative_betelgeuze_r35`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/gate1c_bg_eval.json` exists `True` bytes `338671` SHA-256 `942d3c2c67b78fe4f3b156cfc3bb4ecb8d2d0d004091110b5ef9a430d91abea6`
- raw `authoritative_smina`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/gate1c_smina_eval.json` exists `True` bytes `42383` SHA-256 `12e69dcafd58feae4f165c98bcf5c5d9967360ee20f904192c129209c25e28ae`
- raw `case_id_manifest`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/sealed_r4_drug_manifest.json` exists `True` bytes `440606` SHA-256 `1c3d0d0aba1d4ee17c22118e53091277b4419e9a43998f2865efa85654d6aab9`
- duplicate/legacy `invalid_first_attempt`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/gate1c_bg_eval.invalid_first_attempt.json` exists `True` SHA-256 `af46c48afa668ecc3ade0694159aa3664b43667f82b1aa232b23aaa4f9eb11f9`; 120/120 rows status=exception; invalid first attempt; never authoritative
- duplicate/legacy `summary`: `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/gate1c_summary.json` exists `True` SHA-256 `de6ddf3860d2dc5dadb6c0e88f2fe5ca0880e39bfaadeecc70434524e68c6fca`; summary matches authoritative raw rows; not a per-case prediction file

**LIT-PCBA** — availability `RAW_PREDICTIONS_MISSING`, denominator conserved `True`
- **RAW_PREDICTIONS_MISSING** — searched paths:
  - `/tmp/step10_waveA/w1/lit_pcba_esr1_ant/smina_subset_results.json` exists `False` kind `missing` — Wave10A paired smina subset raw results referenced by step10_waveA_lit_pcba_uncapped.json
  - `/tmp/step10_waveA/w1/lit_pcba_esr1_ant/prepared` exists `False` kind `missing` — Wave10A ESR1_ant prepared ligand directory
  - `/tmp/step10_waveA/w1/lit_pcba_esr1_ant/pocket.json` exists `False` kind `missing` — Wave10A ESR1_ant pocket
  - `/tmp/step10_waveA/w1/lit_pcba_esr1_ant/receptor.pdb` exists `False` kind `missing` — Wave10A ESR1_ant receptor
  - `/tmp/lit_pcba_subset_400` exists `False` kind `missing` — bounded 5-target LIT-PCBA subset root referenced by vs_enrichment_report.json
  - `/tmp/step10_wave10A/w1/lit_pcba_smiles` exists `False` kind `missing` — Wave10A LIT-PCBA SMILES staging directory referenced by step10_waveA_lit_pcba_uncapped.json
  - `/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba` exists `True` kind `directory` — persistent 10-target ligand metadata/receptor/pocket/prepared SDF cache; no per-ligand prediction files
  - `/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba/manifest.json` exists `True` kind `file` — 10-target manifest (5 core5 + 5 extra5); no predictions
  - `/home/betelgeuze/분자동역학/benchmarks/docking_search_v2/evidence/vs_enrichment_report.json` exists `True` kind `file` — summary only for 5 reduced targets (bounded subset); no per-ligand raw predictions
  - `/home/betelgeuze/분자동역학/benchmarks/docking_search_v2/evidence/step10_waveA_lit_pcba_uncapped.json` exists `True` kind `file` — summary only for ESR1_ant full 4,980 ligands; no per-ligand raw predictions
  - `/home/betelgeuze/분자동역학/benchmarks/docking_search_v2/evidence/step10_waveB_r4_pose_vs_report.json` exists `True` kind `file` — summary only for R4 LIT-PCBA diagnostics; no per-ligand raw predictions
  - `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch` exists `True` kind `directory` — searched recursively for lit_pcba raw prediction files; none found
  - `/tmp` exists `True` kind `directory` — searched for lit_pcba raw prediction dirs; only step11_stage1_5 present
  - `git_history:git rev-list --all --objects` exists `False` kind `missing` — searched tracked+history object names for lit_pcba raw prediction files; only evidence/scripts found

## 2. BENCHMARK_CARD raw-vs-card verification

- All available-cohort checks match: **`True`**

| Check | Expected | Observed | Match |
|---|---:|---:|---|
| CASF-85:N | 85 | 85 | True |
| CASF-85:Best-Pol<=2A | 70 | 70 | True |
| CASF-85:smina PB-Valid&<=2A | 47 | 47 | True |
| CASF-85:R3.5 PB-Valid&<=2A | 45 | 45 | True |
| CASF-85:R3.5 PB Chem-Valid | 85 | 85 | True |
| PB-120:N | 120 | 120 | True |
| PB-120:Best-Pol<=2A | 106 | 106 | True |
| PB-120:smina PB-Valid&<=2A | 74 | 74 | True |
| PB-120:R3.5 PB-Valid&<=2A | 86 | 86 | True |
| PB-120:R3.5 PB Chem-Valid | 120 | 120 | True |
| PB-Unseen-100:N | 100 | 100 | True |
| PB-Unseen-100:Best-Pol<=2A | 76 | 76 | True |
| PB-Unseen-100:smina PB-Valid&<=2A | 46 | 46 | True |
| PB-Unseen-100:R3.5 PB-Valid&<=2A | 55 | 55 | True |
| PB-Unseen-100:R3.5 PB Chem-Valid | 100 | 100 | True |
| Sealed-R3:N | 180 | 180 | True |
| Sealed-R3:Best-Pol<=2A | 136 | 136 | True |
| Sealed-R3:smina PB-Valid&<=2A | 81 | 81 | True |
| Sealed-R3:R3.5 PB-Valid&<=2A | 87 | 87 | True |
| Sealed-R3:R3.5 PB Chem-Valid | 180 | 180 | True |
| Sealed-R3:source_A:N | 41 | 41 | True |
| Sealed-R3:source_A:Best-Pol<=2A | 38 | 38 | True |
| Sealed-R3:source_A:smina PB-Valid&<=2A | 27 | 27 | True |
| Sealed-R3:source_A:R3.5 PB-Valid&<=2A | 30 | 30 | True |
| Sealed-R3:source_A:R3.5 PB Chem-Valid | 41 | 41 | True |
| Sealed-R3:source_B:N | 52 | 52 | True |
| Sealed-R3:source_B:Best-Pol<=2A | 44 | 44 | True |
| Sealed-R3:source_B:smina PB-Valid&<=2A | 35 | 35 | True |
| Sealed-R3:source_B:R3.5 PB-Valid&<=2A | 37 | 37 | True |
| Sealed-R3:source_B:R3.5 PB Chem-Valid | 52 | 52 | True |
| Sealed-R3:source_C:N | 87 | 87 | True |
| Sealed-R3:source_C:Best-Pol<=2A | 54 | 54 | True |
| Sealed-R3:source_C:smina PB-Valid&<=2A | 19 | 19 | True |
| Sealed-R3:source_C:R3.5 PB-Valid&<=2A | 20 | 20 | True |
| Sealed-R3:source_C:R3.5 PB Chem-Valid | 87 | 87 | True |
| Sealed-R4-Drug:N | 120 | 120 | True |
| Sealed-R4-Drug:R3.5 PB-Valid&<=2A | 62 | 62 | True |
| Sealed-R4-Drug:smina PB-Valid&<=2A | 47 | 47 | True |
| Sealed-R4-Drug:R3.5 PB Chem-Valid | 119 | 119 | True |
| Sealed-R4-Drug:R3.5 pct | 51.67 | 51.67 | True |
| Sealed-R4-Drug:smina pct | 39.17 | 39.17 | True |
| Sealed-R4-Drug:paired_both | 40 | 40 | True |
| Sealed-R4-Drug:paired_r35_only | 22 | 22 | True |
| Sealed-R4-Drug:paired_smina_only | 7 | 7 | True |
| Sealed-R4-Drug:paired_exact_two_sided_p | 0.00813 | 0.00813 | True |
| Sealed-R4-Drug:R3.5 PB Chem-Valid pct | 99.17 | 99.17 | True |
| Sealed-R4-Drug:R3.5 chirality failures | 0 | 0 | True |
| Sealed-R4-Drug:R3.5 double-bond failures | 0 | 0 | True |
| Sealed-R4-Drug:R3.5 mean wall sec | 5.549 | 5.5491 | True |
| Sealed-R4-Drug:smina mean wall sec | 22.438 | 22.4384 | True |
| Sealed-R4-Drug:R3.5 median wall sec | 4.019 | 4.0194 | True |
| Sealed-R4-Drug:smina median wall sec | 13.167 | 13.1671 | True |
| Sealed-R4-Drug:speed_ratio_mean_wall | 4.0436 | 4.0436 | True |
| Sealed-R4-Drug:R3.5 MLP inference mean ms | 29.2 | 29.2 | True |
| Sealed-R4-Drug:total rescoring mean ms | 101.28 | 101.28 | True |
| Sealed-R4-Drug:total rescoring max ms | 176.72 | 176.72 | True |
| All4Pooled:N | 485 | 485 | True |
| All4Pooled:Best-Pol<=2A | 388 | 388 | True |
| All4Pooled:smina PB-Valid&<=2A | 248 | 248 | True |
| All4Pooled:R3.5 PB-Valid&<=2A | 273 | 273 | True |
| All4Pooled:R3.5 PB Chem-Valid | 485 | 485 | True |
| DrugLike398:N | 398 | 398 | True |
| DrugLike398:Best-Pol<=2A | 334 | 334 | True |
| DrugLike398:smina PB-Valid&<=2A | 229 | 229 | True |
| DrugLike398:R3.5 PB-Valid&<=2A | 253 | 253 | True |
| DrugLike398:R3.5 PB Chem-Valid | 398 | 398 | True |
| CASF-2016:full_N285_raw_predictions | RAW_PREDICTIONS_MISSING | RAW_PREDICTIONS_MISSING | True |
| LIT-PCBA:raw_per_ligand_predictions | RAW_PREDICTIONS_MISSING | RAW_PREDICTIONS_MISSING | True |

### Discrepancies / notes (explicit)

- **PB-120 / metric_definition_top1_rmsd_vs_pb_valid_and_le2**: smina raw top1_rmsd<=2.0 count 75 vs PB-Valid&<=2A count 74 (PB Chem-Valid 118/120); card metric matches PB-Valid&<=2A exactly
- **PB-Unseen-100 / metric_definition_top1_rmsd_vs_pb_valid_and_le2**: smina raw top1_rmsd<=2.0 count 47 vs PB-Valid&<=2A count 46 (PB Chem-Valid 93/100); card metric matches PB-Valid&<=2A exactly
- **CASF-85/PB-120/PB-Unseen-100/Sealed-R3 / duplicate_alternate_config_conflict**: unscrambled_* files contain 4R3-PairNN (not R3.5-MC-B0); B0/4R-Linear per-case identical to r35_mc_b0, but 4R3-PairNN counts differ for PB-120 (84 vs 86) and PB-Unseen-100 (51 vs 55); CASF-85 (45 vs 45) and Sealed-R3 (87 vs 87) counts coincide but config label differs. Authoritative R3.5-MC-B0 files are r35_mc_b0_*.
- **CASF-85/PB-120/PB-Unseen-100/Sealed-R3 / legacy_r3_eval_conflict**: step4_r3/step4_r3_*_eval.json contain legacy 4R3-PairNN counts 48/74/42/81 (Sealed-R3 178 rows missing 2 PDBs), conflicting with authoritative R3.5-MC-B0 45/86/55/87; not authoritative.
- **CASF-85/PB-120 / legacy_stage2_bg_conflict**: step4_results/stage2/step4_casf85_bg.json and step4_posebusters_bg.json contain legacy Baseline/4B-Ranker counts 41/71, conflicting with R3.5-MC-B0 45/86; not authoritative.
- **Sealed-R4-Drug / invalid_first_attempt**: gate1c_bg_eval.invalid_first_attempt.json has 120/120 rows status=exception; never authoritative; authoritative gate1c_bg_eval.json has 120/120 ok.
- **Sealed-R4-Drug / best_pol_field_absent**: authoritative gate1c_bg_eval.json rows do not contain best_polished_rmsd_valid; Best-Pol count is not reported for Sealed-R4-Drug in BENCHMARK_CARD and is left null/0-available, not fabricated.
- **CASF-2016 / raw_predictions_missing**: full N=285 per-case raw predictions missing; only partial WaveA 25-case raw docking_outcomes and Wave10B summary artifacts exist; no full raw-vs-card verification possible.
- **LIT-PCBA / raw_predictions_missing**: no per-ligand raw prediction files for 10 targets / 5 reduced targets; only summary evidence and ligand metadata/prepared SDF cache exist; no raw-vs-card verification possible.

## 3. Exact RR7 overlap join (Stage 1.4 w2)

- Reference w2 evidence SHA `99a62d1133bdb3824335142988fe1498f75969e7f399f2d24e56ebb88091af9d`; detail cache SHA `c5916f3c8a68274c35c02f3a80a3b6ce77374e5bd763338ac48b5c13cd86d63a`; eval union `815` PDBs; unresolved mapping `0`
- Pair counts: `{"binding_binding_pairs": 570, "ligand_ecfp4_ge_0_85_pairs": 54, "ligand_exact_canonical_smiles_pairs": 52, "ligand_exact_inchikey_pairs": 52, "ligand_same_or_similar_noncofactor_pairs": 53, "ligand_same_or_similar_pairs": 54, "max_dir_contact_identity_ge_0_40_pairs": 519, "non_bb_non_unknown_pairs": 12, "non_bb_role_AUXILIARY_NON_BINDING_CHAIN__AUXILIARY_NON_BINDING_CHAIN": 2, "non_bb_role_AUXILIARY_NON_BINDING_CHAIN__LIGAND_BINDING_CHAIN": 2, "non_bb_role_LIGAND_BINDING_CHAIN__AUXILIARY_NON_BINDING_CHAIN": 8, "span_pairs_total": 597, "strict_bidir_contact_identity_ge_0_40_pairs": 460, "unknown_side_pairs": 15}`
- Union flag counts: `{"has_any_span_pair": 206, "has_bb_overlap": 196, "has_ligand_similar": 42, "has_non_bb_only_overlap": 2, "has_non_bb_pair": 16, "has_site_ge_040_bidir": 167, "has_site_ge_040_maxdir": 187, "has_unknown_pair": 13}`; strata `{"BB_CLEAN": 611, "BB_OVERLAP": 191, "UNKNOWN_SEPARATE": 13}`; BB_CLEAN with non-BB-only overlap `2`
- Unknown-side pairs: `15`; failed/unclassified PDBs total `17`; eval PDBs with unknown pair `13`; with B-B overlap `5`; without B-B `8`
- Matched train PDB IDs summary: `{"empty_count": 609, "max": 19, "mean": 1.2356, "min": 0, "nonempty_count": 206, "note": "deterministic sorted train PDB ID list per eval PDB; full lists in canonical dataset", "per_pdb_hash_sha256": "1f3e81b6bd78d65ccff710fea1c56467e7269d59ad87af1106147040092353a3"}`
- W2 exact per-cohort array verification all match: `True`

| Cohort | N | any span | B-B overlap | non-BB-only | unknown | maxdir>=0.40 | bidir>=0.40 | ligand similar | UNKNOWN_SEPARATE | BB_OVERLAP | BB_CLEAN |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CASF-85 | 85 | 16 | 15 | 0 | 1 | 12 | 11 | 0 | 1 | 15 | 69 |
| CASF-2016 | 285 | 46 | 40 | 0 | 6 | 35 | 29 | 0 | 6 | 40 | 239 |
| PB-120 | 120 | 54 | 52 | 1 | 5 | 52 | 49 | 20 | 5 | 48 | 67 |
| PB-Unseen-100 | 100 | 44 | 43 | 0 | 1 | 42 | 39 | 13 | 1 | 43 | 56 |
| Sealed-R3 | 180 | 16 | 16 | 0 | 0 | 15 | 10 | 0 | 0 | 16 | 164 |
| Sealed-R4-Drug | 120 | 43 | 43 | 0 | 1 | 41 | 38 | 8 | 1 | 42 | 77 |
| LIT-PCBA | 10 | 3 | 2 | 1 | 0 | 2 | 2 | 1 | 0 | 2 | 8 |

### Overlapping-flag sensitivities

- `{"any_span_vs_bb_overlap": {"any_span_pdbs": 206, "any_span_without_bb_pdbs": 10, "bb_overlap_pdbs": 196}, "ligand_similar_vs_site_maxdir": {"ligand_similar_pdbs": 42, "ligand_similar_without_maxdir_pdbs": 0}, "maxdir_vs_bidir": {"bidir_pdbs": 167, "maxdir_pdbs": 187, "maxdir_true_bidir_false_pdbs": 20}, "non_bb_only_overlap_treated_as_clean_vs_overlap": {"count": 2, "if_treated_as_overlap_BB_CLEAN_count": 609, "if_treated_as_overlap_BB_OVERLAP_count": 193, "pdbs": ["6b73", "7n4n"]}, "unknown_not_separated_clean_contamination_count": 8, "unknown_not_separated_clean_contamination_pdbs": ["1a30", "1o0h", "1u1b", "1w4o", "3d6q", "3dxg", "7ed2", "7vq9"], "unknown_with_bb_overlap_count": 5}`

## 4. Canonical joined dataset (persistent cache only)

- Path `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/canonical_r35_rr7_cases.json`; SHA-256 `601faae8a5265ac8df66033cc14e501fa1a4618b9e70872146f97e0914d4804f`; bytes `4052410`; cases `900`; cohort counts `{"CASF-2016": 285, "CASF-85": 85, "LIT-PCBA": 10, "PB-120": 120, "PB-Unseen-100": 100, "Sealed-R3": 180, "Sealed-R4-Drug": 120}`; claim_flags all False; no raw per-case blobs in git

## 5. Limitations / unknowns

- CASF-2016 N=285 full per-case raw prediction files are missing (RAW_PREDICTIONS_MISSING); only partial WaveA 25-case raw docking_outcomes (paired R3.5/smina/B0) and Wave10B summary artifacts (283/285 scoring, N25 e4/e16 summary) exist; no full raw-vs-card verification possible and no metrics fabricated.
- LIT-PCBA 10 targets / 5 reduced targets have no raw per-ligand prediction files (RAW_PREDICTIONS_MISSING); only summary evidence files and persistent ligand metadata/receptor/pocket/prepared SDF cache exist; no metrics fabricated.
- Duplicate/legacy R3.5 files conflict: unscrambled_* third config is 4R3-PairNN (not R3.5-MC-B0) with counts 84 vs 86 (PB-120) and 51 vs 55 (PB-Unseen-100); legacy step4_r3 eval 4R3-PairNN counts 48/74/42/81 (Sealed-R3 178 rows) and stage2 legacy Baseline/4B-Ranker counts 41/71 conflict; authoritative files are r35_mc_b0_* (and gate1c_bg_eval.json for Sealed-R4-Drug).
- Sealed-R4-Drug authoritative raw rows lack best_polished_rmsd_valid; Best-Pol is not reported for Sealed-R4-Drug in BENCHMARK_CARD and is left unavailable/null rather than fabricated.
- Smina raw top1_rmsd<=2.0 counts differ from card PB-Valid&<=2A counts for PB-120 (75 vs 74), PB-Unseen-100 (47 vs 46), and Sealed-R4-Drug (51 vs 47) because card metric requires PB Chem-Valid; card matches pb_valid_and_le2 exactly.
- RR7 unknown-side pairs: 15 pairs, 17 failed/unclassified PDBs total (1 eval 1a30 + 16 train), 13 eval PDBs flagged has_unknown_pair (5 also have B-B overlap; 8 would contaminate BB_CLEAN if UNKNOWN were not separated); 2 failed train PDBs (4zl9, 6xhp) are not in span pairs.
- RR7 per-PDB flags use target-side sequence hash mapping exactly as Stage 1.4 w2; all 815 eval PDBs mapped, 0 unresolved; per-cohort arrays exactly match w2 evidence.
- No new docking, scoring, training, GPU, Sealed-R5 vault/eval, or network actions were performed; all claim_flags remain False; G4/G6 remain BLOCKED; STAGE2_TRAINING_AUTHORIZED=false.
