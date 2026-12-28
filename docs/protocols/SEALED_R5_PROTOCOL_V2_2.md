# Sealed-R5 Protocol v2.2 · 2026-12-27

## Scope and freeze

Research eligibility only. This amendment to v2.1 (0909eda3…) and v2 (fd2f031a…) is frozen before this 573-case replay. The earlier 277-case sensitivity results informed its design. This is retrospective development data. It cannot demonstrate independent pose performance. Do not change a cutoff based on resulting K. Do not seal, train, infer or dock. All claim flags stay false.

**Correction to the archived Stage 2.2.2 report.** For the 277 W3 survivors, the prescreen K=101 and sampled K=40 are superseded for strict eligibility by **K=0**. All 134 × 4,775 global alignments were evaluated. Of the 601,955 unscreened pairs, 18,466 met the rejection rule. The other 37,895 pairs included 1,566 rejections. No structure survived. SHA-256 of the 184-file checksum manifest is a41d32dd1f02c242a338a0f8f5029969549330a2440a269870810a2d00e8713b. [Per-structure ledger](../../benchmarks/docking_search_v2/evidence/step11_stage2_4/strict_277.tsv). Keep the historical reports unchanged.

## Denominators and decisions

Use de4dc8519 W3 evidence and original W2 structural records for all 573 PoseBusters passes among 1,801 entries. Preserve all PDB IDs, every polymer (manifest plus W2 including contacts), failures and overlapping reasons. Missing inputs, broken hashes, incomplete pair matrices or unknown attribution cannot pass. Reuse frozen structural, site (gapped ≥40%, including partial-3D fallback), PDB, ligand and LIT filters. Retain strict prior_g4 (4,775 unique references), W3 Span B, and all 87 external non-1801 Span B flags as a conservative hold. Do not count same-PDB self matches as external. The policy hold is separate from confirmed historical exposure.

1. Replay the legacy global rule on every pair. Use Biopython 1.81 global first alignment with match 2, mismatch −1, open −10, extend −0.5. Record identities I, aligned residue-residue columns P (identities plus mismatches), lengths A and B. The original rule rejects at I/min(A,B) ≥ 0.30. Preserve this as the historical comparator.
2. For v2.2, reject exact sequence duplicates. For full-chain global similarity require P ≥ 50, P/A and P/B both ≥ 0.80, and I/P ≥ 0.30. Use integer comparisons. This separates identity from actual paired coverage and prevents a short match alone from defining full-chain homology. The independent MMseqs2 Span B guard remains in force.
3. Also exclude local high-identity domain matches (fident ≥ 0.50 and alnlen ≥ 50 in either frozen W3 default or short-mode search against strict references). This inherits the P5b high-domain guard. Local searches are heuristic. Report a wider sensitivity exclusion at 0.30 over ≥50 columns using default identity only. Do not certify absence of remote homology.
4. Hold any candidate with a polymer shorter than 50 residues for separate review. Flag exact contiguous matches of short references (15–49 residues) for exclusion. Report shorter reference exact fragments separately without declaring them protein homologs. This is not a validated peptide benchmark. The 50-residue boundary follows the project's domain audit. The 15-residue floor is an exploratory specificity choice.
5. Rebuild binding-chain graphs after exclusion using the frozen W3 Span B, attribution and outcome-blind representative selection. Report primary, before external hold, and wider local sensitivity separately. Respect the 100 hard minimum and 150 target. No alternative is promoted. New cohort construction requires rechecking all channels, including incomplete 3D site evidence, and a separate sealing decision.

## Controls before interpreting yield

Use every distinct candidate sequence of length ≥50. Seed Python Random with the string 20261227: followed by the sequence SHA-256. Shuffle once per query preserving composition and search against all references capable of passing the new paired-coverage test (shorter length ≥80% of longer and ≥50). Report the fraction of shuffled queries with any global match to account for database size. A rate over 5% triggers a method hold. Test original versus itself and a deterministic copy with every fourth position replaced by a different residue. Require 100% detection of these synthetic positives. No outcome scores enter the process. These checks assess gross errors, not sensitivity to remote homologs or false discovery rates on real structures. Require independently curated homolog and nonhomolog controls before qualification.

## Rationale

The [MMseqs2 guide](https://mmseqs.com/latest/userguide.pdf#page=72) discusses bidirectional coverage for full-length clustering. Our paired-column rule is independently defined above. These thresholds are operational choices, not universal biological boundaries. Short protein alignments require special care because the significance of a given identity depends on alignment length ([Rost, 1999](https://doi.org/10.1093/protein/12.2.85)).
