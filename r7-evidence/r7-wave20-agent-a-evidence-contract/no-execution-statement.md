# Wave 20 Agent A — no-execution statement

This directory contains only a static G6 external-evidence contract, a synthetic-fixture verifier
validation report, and static tests.

- No real scorer, native extension, CASF, docking, RDKit, molecular computation, worker, or
  evaluator execution was performed. Cumulative evaluator calls remain **104**; this wave adds zero.
- No real external evidence manifest was created, modified, or deleted. In particular
  `r7-evidence/r7-sf1c-wave20-external-evidence/manifest.json` was absent before and remains absent.
- No real product context/proposal/pose/worker/scorer/authority object shape or value, pocket
  geometry, charge model, runtime identity, approval, or scientific value was generated,
  materialized, persisted, or synthesized.
- The synthetic fixture contains only `SYNTHETIC_TEST_FIXTURE`-scoped test data under pytest
  temporary directories; it is not external evidence, approval, runtime observation, or product
  authority. Passing the fixture demonstrates only that the verifier accepts a conformant
  synthetic manifest/record set and rejects invalid perturbations.
- Wave 14–19 evidence, tests, tools, shared source modules, and the Wave 20 baseline manifest
  (`r7-evidence/r7-wave20-baseline/FILE-SHA.tsv`, 511 entries,
  SHA-256 `14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd`) were not modified.
- The verifier does not grant approval, establish scientific validity, or close any Wave 18/19
  finding. The 9 remaining items (8 blockers + 1 gap) keep their status and classification.
