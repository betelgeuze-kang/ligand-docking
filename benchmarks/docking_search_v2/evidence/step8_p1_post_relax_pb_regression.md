# Step8 P1 — post_relax chemistry gate + external PoseBusters proof

- **claim_safe / calibrated / scientifically_validated**: False / False / False
- **base commit**: `bd5c7bf56e020dc1dd021db6ccc94671ec280cd9`; protocol `step8-p1-chemistry-preserving-post-relax-30-30/1.0.0`
- **sample**: 60 cases (30 per cohort; deterministic first sorted case_ids)
- **budget**: `fast_reduced_e4_p8_thread4_diagnostic` — reduced fast diagnostic, not comparable to sealed e16/p32 tables

## Evidence table

| Cohort | N | Baseline PB Chem-Valid | After PB Chem-Valid | Regressions | Improvements | Both valid | Baseline top1 success | After top1 success | accepted/rejected top-k | rejected chemistry | top1 rejected | deterministic repeats |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CASF-85 | 30 | 30/30 | 30/30 | 0 | 0 | 30/30 | 11/30 | 11/30 | 120/30 | 30 | 6/30 | 30/30 |
| PB-Unseen-100 | 30 | 30/30 | 30/30 | 0 | 0 | 30/30 | 11/30 | 11/30 | 117/33 | 33 | 5/30 | 30/30 |
| **Pooled** | **60** | **60/60** | **60/60** | **0** | **0** | **60/60** | **22/60** | **22/60** | **237/63** | **63** | **11/60** | **60/60** |

## Failure categories and reject reasons

- **CASF-85** baseline PB failure categories: `{}`; after: `{}`
  - post-relax reject reasons: `{'steric_clash_violation': 30}`
  - top1 reject reasons: `{'steric_clash_violation': 6}`
  - ranking top-1 candidate/score unchanged: 30/30
- **PB-Unseen-100** baseline PB failure categories: `{}`; after: `{}`
  - post-relax reject reasons: `{'steric_clash_violation': 33}`
  - top1 reject reasons: `{'steric_clash_violation': 5}`
  - ranking top-1 candidate/score unchanged: 30/30

## Timing / RMSD

| Cohort | baseline wall mean/median (s) | after wall mean/median (s) | overhead mean/median (s) | post_relax ms mean | baseline RMSD median | after RMSD median |
|---|---:|---:|---:|---:|---:|---:|
| CASF-85 | 2.677 / 1.614 | 3.686 / 2.227 | 1.009 / 0.545 | 1045.007 | 3.069 | 3.069 |
| PB-Unseen-100 | 3.887 / 2.419 | 4.852 / 2.712 | 0.965 / 0.562 | 897.144 | 2.888 | 2.888 |

## Chemistry gate and limitations

- Gate schema: `betelgeuze.engine_v2_post_relax_chemistry_gate/1.0.0`; checks: covalent bond lengths, bond angles, tetrahedral chirality signed volumes, planar center out-of-plane volumes, nonbonded VDW steric clash, RDKit topology/sanitization/isomeric-SMILES stereochemistry, validity callback preservation.
- Determinism: 60/60 cases exact repeat match (all deterministic: True); zero-torch cases: 60/60.
- Fixed deterministic samples (first 30 sorted case_id per cohort), not full cohorts; no outcome-based cherry-picking.
- Fast diagnostic budget e=4/p=8/thread=4 differ from sealed e16/p32 published card tables.
- Top-1 external PoseBusters audit only for this proof; internal post_relax chemistry gate validates all top-k poses.
- All claim flags false; geometric/chemical validity is not affinity prediction or prospective validation.
