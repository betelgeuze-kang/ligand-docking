# Step 11 Stage 2.2.2 · W2 Global Pairwise Search Completeness & Pre-Screen Miss-Rate Audit (P1-06)

- **Schema:** `betelgeuze.step11_stage2_2_2_w2_global_pairwise_audit/1.0.0`
- **Generated (UTC):** `2026-12-27T07:36:07Z`
- **Branch / base commit:** `feat/step11-s222-w2-global-pairwise-completeness` / `6d52776d884b91d8237614a467182ded1644a40f`
- **Status / label:** `COMPLETED` / `RESEARCH_DISCOVERY_ONLY_ZERO_TRAINING_NO_SEAL`
- **Guards:** `locked_v1_exists=False`, `vault_sealed=False`, `STAGE2_TRAINING_AUTHORIZED=False`, `G4_STATUS=BLOCKED`, `G6_STATUS=BLOCKED`; all five claim flags `False`.
- **Zero-Torch / zero-network:** `zero_torch_runtime=true`; network calls = `0`, mmCIF downloads = `0`, docking = `0`, training/inference = `0`, GPU = `0`.

## 1. Inputs and provenance

| Input | Records | SHA-256 | Path |
|---|---:|---|---|
| W3 evidence JSON | n/a | `d93a50a49b2b15e5d775f3b72bb1df0a1a665fdb48ed5c8a6ad86749732f3495` | `/home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2/benchmarks/docking_search_v2/evidence/step11_stage2_2_w3_leakage_and_attribution.json` |
| W2 detail JSON | 1,801 | `36fc6c11586f8509097ce6bf56e04f65568b64961aa3c855d6433d49d655de93` | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/w2_structural_pb_1801_detail.json` |
| frozen 1801 manifest | 1,801 | `a751eb77d771a46519249684dedb253e3cf51018b27d7e542b3a39bf8718267b` | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/frozen_population_1801_manifest.json` |
| Option A unique sequences FASTA | 5,907 | `d08fcb62acf5c509a429a497c153edf676c09d81fc8407d8d5bd183e8356d4c9` | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_protocol_v2/option_a/fasta/all_years_prefilter_unique_sequences.fasta` |
| strict prior_g4 ref_full.fasta | 4,775 | `c116310396247680d71b387358f4664b7485bb7854931dfa8536343dd078e9d6` | `/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/ref_full.fasta` |
| MMseqs2 binary | release `15-6f452` | `190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7` | `/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs` |

- Clean structures: **277**; representatives: **101**
- Globally unique clean polymer sequences: **134** (from 291 per-structure chain records)
- Globally unique representative sequences: **107** (from 107 per-structure chain records)
- Strict `prior_g4` reference sequences: **4,775** (unique: 4,775)
- Pair universe: clean **639,850** (= 134 x 4,775); representatives **510,925**

## 2. W3 baseline `prescreened_global_pairwise` boundary

- W3 reported: `aligned_pairs=5,591`, `target_sequences=1,877`, `query_sequences=655`, pair space = `655 x 4,775 = 3,127,625`, global_pairwise rejections = 225.
- Reconstructed clean unique-sequence pre-screen pairs: **1,030** (85 query sequences x 739 targets); representative subset: **857**.
- Frozen-G6 re-verification of baseline pairs: 1,030 aligned, hits >= 0.30 = **0**, max identity = `0.297994269341`.

## 3. Audit Layer 1 — permissive MMseqs2 recall expansion

| Mode | Rows | Unique pairs | Elapsed (s) | Command |
|---|---:|---:|---:|---|
| `default` | 28,568 | 28,568 | 2.53 | `/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs easy-search /home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/w2_global_pairwise_audit/queries_clean_unique.fasta /home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/w2_global_pairwise_audit/targets_prior_g4_strict.fasta /home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/w2_global_pairwise_audit/mmseqs/permissive_default.tsv /home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/w2_global_pairwise_audit/mmseqs_tmp/permissive_default_tmp --min-seq-id 0.15 -c 0.0 --cov-mode 0 -s 7.5 --max-seqs 20000 -e 100000.0 --format-output query,target,fident,alnlen,qlen,tlen,qstart,qend,tstart,tend,evalue,bits --threads 2` |
| `seq_id_mode_1` | 558 | 558 | 2.506 | `/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs easy-search /home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/w2_global_pairwise_audit/queries_clean_unique.fasta /home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/w2_global_pairwise_audit/targets_prior_g4_strict.fasta /home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/w2_global_pairwise_audit/mmseqs/permissive_seq_id_mode_1.tsv /home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/w2_global_pairwise_audit/mmseqs_tmp/permissive_seq_id_mode_1_tmp --min-seq-id 0.15 -c 0.0 --cov-mode 0 -s 7.5 --max-seqs 20000 -e 100000.0 --seq-id-mode 1 --format-output query,target,fident,alnlen,qlen,tlen,qstart,qend,tstart,tend,evalue,bits --threads 2` |

- Union unique pairs: **28,568**; intersection: 558; baseline recaptured: 1,030.
- Newly discovered pairs (not in W3 -e 10 pre-screen): **27,538**; 100% aligned with frozen G6 = **27,538** (computed 0, cache 27,538, elapsed 0 s).
- Layer 1 `global_pairwise >= 0.30` hits discovered: **130**; max identity = `0.5`; affected clean structures = 107/277, representatives = 47/101.

## 4. Audit Layer 2 — composition-bounded all-pairs audit

| Pair category (precedence order) | Clean (134 x 4,775) | Reps (107 x 4,775) |
|---|---:|---:|
| Baseline W3 -e 10 pre-screen | 1,030 | 857 |
| Layer 1 permissive-new (G6 aligned) | 27,538 | 22,037 |
| Exact 1-mer composition bound < 0.30 | 2,345 | 2,089 |
| Remaining unscreened | 608,937 | 485,942 |

- Raw composition-bound pruned pairs (before category precedence): clean 2,345, representatives 2,089.
- Category partition conservation: clean `true`, representatives `true`.
- Remaining unscreened population: **608,937** pairs. Pilot-estimated exhaustive runtime: `585.983` s (exhaustive selected: `false`; limit `90` s).
- Sample mode: deterministic stratified — top-UB `5,000` pairs (`1,372` hits, empirical rate `0.2744`) + uniform random `2,000` pairs (seed `20261227`, `71` hits, empirical rate `0.0355`); union `6,982` aligned pairs, `1,436` unique hits.
- Clopper-Pearson one-sided 95% upper bound on residual miss rate (uniform random stratum): **0.043082385219**; projected residual missed pairs upper bound: **26,235** (point estimate `21617.263`); unscreened pairs not aligned: **601,955**.

## 5. Discovered `global_pairwise >= 0.30` misses (honest finding)

- **Total unique discovered hit pairs:** **1,566** (zero missed hits = `false`).
- By source: {'baseline_reverification': 0, 'layer1_permissive_new_pairs': 130, 'layer2_sampled_or_exhaustive': 1436}
- **Affected clean structures:** **140 / 277**; remaining clean structures under discovered hits only (upper bound pending residual audit): **137**.
- **Affected representatives:** **62 / 101**; original clusters with any rejected member: **64 / 101**; with rejected representative: **62 / 101**.
- Original 101 clusters under discovered hits only: fully eliminated = **61**, fully unaffected = **37**, partially surviving with a rejected member = **3**; surviving clusters = **40 / 101**.
- Worst discovered hit pair: identity `0.75`, qlen 16, tlen 4, target `R528`.

### Worst discovered hit pairs (top 25 by identity)

| Query hash | Target ref | Identity | qlen | tlen | PDBs | Reps | Sources |
|---|---|---:|---:|---:|---|---|---|
| `fdeb1147b784...` | `R528` | `0.75` | 16 | 4 | 8VOE | 8VOE | layer2_top_ub_sample |
| `fdeb1147b784...` | `R529` | `0.727272727273` | 16 | 11 | 8VOE | 8VOE | layer2_top_ub_sample |
| `fc284881ee75...` | `R3712` | `0.714285714286` | 14 | 3033 | 9VUO | 9VUO | layer2_top_ub_sample |
| `fdeb1147b784...` | `R1100` | `0.714285714286` | 16 | 7 | 8VOE | 8VOE | layer2_top_ub_sample |
| `fdeb1147b784...` | `R447` | `0.714285714286` | 16 | 7 | 8VOE | 8VOE | layer2_top_ub_sample |
| `fdeb1147b784...` | `R4633` | `0.666666666667` | 16 | 12 | 8VOE | 8VOE | layer2_top_ub_sample |
| `fc284881ee75...` | `R1528` | `0.642857142857` | 14 | 3969 | 9VUO | 9VUO | layer2_top_ub_sample |
| `fc284881ee75...` | `R2004` | `0.642857142857` | 14 | 1255 | 9VUO | 9VUO | layer2_top_ub_sample |
| `fc284881ee75...` | `R3974` | `0.642857142857` | 14 | 1212 | 9VUO | 9VUO | layer2_top_ub_sample |
| `fc284881ee75...` | `R264` | `0.642857142857` | 14 | 28 | 9VUO | 9VUO | layer2_top_ub_sample |
| `fdeb1147b784...` | `R568` | `0.615384615385` | 16 | 13 | 8VOE | 8VOE | layer2_top_ub_sample |
| `fdeb1147b784...` | `R532` | `0.615384615385` | 16 | 13 | 8VOE | 8VOE | layer2_top_ub_sample |
| `fe6009caa55e...` | `R4280` | `0.6` | 268 | 5 | 6EB3 | 6EB3 | layer2_top_ub_sample |
| `fdeb1147b784...` | `R234` | `0.6` | 16 | 10 | 8VOE | 8VOE | layer2_top_ub_sample |
| `fdeb1147b784...` | `R1117` | `0.6` | 16 | 10 | 8VOE | 8VOE | layer2_top_ub_sample |
| `fdeb1147b784...` | `R446` | `0.6` | 16 | 10 | 8VOE | 8VOE | layer2_top_ub_sample |
| `fdeb1147b784...` | `R1101` | `0.6` | 16 | 5 | 8VOE | 8VOE | layer2_top_ub_sample |
| `fdeb1147b784...` | `R539` | `0.6` | 16 | 10 | 8VOE | 8VOE | layer2_top_ub_sample |
| `fc284881ee75...` | `R4631` | `0.583333333333` | 14 | 12 | 9VUO | 9VUO | layer2_top_ub_sample |
| `fc284881ee75...` | `R1962` | `0.571428571429` | 14 | 973 | 9VUO | 9VUO | layer2_top_ub_sample |
| `fc284881ee75...` | `R3765` | `0.571428571429` | 14 | 933 | 9VUO | 9VUO | layer2_top_ub_sample |
| `fc284881ee75...` | `R1683` | `0.571428571429` | 14 | 370 | 9VUO | 9VUO | layer2_top_ub_sample |
| `fc284881ee75...` | `R1684` | `0.571428571429` | 14 | 370 | 9VUO | 9VUO | layer2_top_ub_sample |
| `fc284881ee75...` | `R95` | `0.571428571429` | 14 | 29 | 9VUO | 9VUO | layer2_top_ub_sample |
| `fc284881ee75...` | `R1100` | `0.571428571429` | 14 | 7 | 9VUO | 9VUO | layer2_top_ub_sample |

- Full list of all 1,566 hit pairs and per-structure worst-hit metadata is in the JSON evidence.

### Exact cluster recomputation impact (W3-compatible)

- Full-277 W3 reproduction check: matched = `true` (computed K = 101, W3 K = 101).
- After excluding structures with discovered misses (upper bound pending residual audit): clean structures = 137, recomputed **K_realized = 40** (delta vs W3 = -61); multi-cluster interfaces = 0, reference-linked excluded = 0.

## 6. Honest scope classification

- **W3 prior claim boundary:** `prescreened_global_pairwise`
- **This audit scope label:** `expanded_permissive_and_composition_audited`
- Exhaustive all pairs: `false`; residual unscreened pairs: `601,955`; CP95 upper miss rate: `0.043082385219`.
- Statement: W3 only certified prescreened_global_pairwise. This audit attains expanded_permissive_and_composition_audited. CRITICAL: 1566 unique global_pairwise>=0.30 missed pairs were discovered, affecting 140/277 clean structures and 62/101 representatives; the W3 277-clean / 101-cluster strict claim is INVALIDATED; W3-compatible recomputation on 137 surviving clean structures yields K_realized=40 (upper bound pending residual audit; see missed_hits_analysis.cluster_impact_recomputation). Residual unscreened pairs remain; see Clopper-Pearson 95% upper bound and limitations.

## 7. Guardrails and limitations

- Research-discovery audit only: zero network calls, zero mmCIF downloads, zero docking, zero model training/inference, zero RMSD evaluation, zero GPU, and zero Torch were used.
- Non-sealing: locked_v1/ is absent, vault_sealed=False, STAGE2_TRAINING_AUTHORIZED=False, G4/G6 remain BLOCKED, and all five claim flags remain False.
- This audit only examines all globally unique polymer chain sequences of the 277 strict Protocol v2 verbatim clean structures (and their 107 unique sequences among 101 representatives) against the 4,775 strict prior_g4 full-chain reference sequences; verified/protected scopes and non-prior_g4 pools were not re-audited here.
- The 1-mer composition upper bound is mathematically exact but loose for protein sequences with similar amino-acid composition; it prunes only pairs that are provably unable to reach global_pairwise >= 0.30.
- Permissive MMseqs2 expansion is a heuristic recall expansion, not an exhaustive screen; pairs it did not emit remain in the Layer 2 residual universe.
- When the deterministic stratified sample is used, the top-5,000 upper-bound stratum is enriched for likely hits (non-probability), while the 2,000 uniform random pairs (seed 20261227) provide the unbiased Clopper-Pearson 95% upper bound on residual miss rate; residual misses can still exist and the projected upper bound is reported explicitly.
- Any discovered missed global_pairwise>=0.30 pair invalidates W3's prescreened_global_pairwise positive clean status for its owning clean structures; corrected cluster counts are computed by an exact W3-compatible Span B binding-chain recomputation, not by modifying W3 evidence files.
