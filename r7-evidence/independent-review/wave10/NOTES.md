# Wave 10 independent QA notes

## Commands used

- Combined Wave-10 suite:
  `python3 -m pytest -q tests/unit/test_r7_independent_wave10_identity.py tests/unit/test_r7_independent_wave10_cli_e2e.py`
  → 23 passed, 2 warnings (`pytest-wave10.txt`).
- Identity suite alone: 12 passed (2 benign torch tensor-copy warnings).
- Final-CLI suite alone: 11 passed.
- Audit:
  `python3 tools/r7/audit_wave10_independent_qa.py --root . --json-out r7-evidence/independent-review/wave10/audit-wave10.json`
  → 16/16 PASS, verdict PASS, exit 0 (`audit-wave10.stdout.txt`).
- Ruff:
  `ruff check` and `ruff format --check` on
  `tests/unit/test_r7_independent_wave10_identity.py`,
  `tests/unit/test_r7_independent_wave10_cli_e2e.py`,
  `tests/unit/r7_wave10_independent_fixtures.py`, and
  `tools/r7/audit_wave10_independent_qa.py`
  → All checks passed; 4 files already formatted (`ruff.txt`).
- Manifest validation:
  `python3 tools/r7/validate_r7_evidence.py --manifest r7-evidence/independent-review/wave10/FILE-SHA.tsv`
  → PASS, checked 28 files, failures [] (validator contract
  `r7-independent-evidence/1.2.0`).

## Post-seal revalidation (2026-12-15 18:10 KST)

- After the bundle was sealed, MAIN appended the "Wave 10 addendum — prepared-
  artifact reentry" section to `docs/r7/R7-SF-1B-PREPARED-CONTEXT-CONTRACT.md`.
  This was the only manifest entry that became stale (`HASH_MISMATCH` on the
  contract doc; other 27 entries matched).
- QA did not edit product code, tests, or the contract doc. QA re-ran the
  combined identity + final-CLI suite against the current tree: 23 passed,
  2 benign warnings, exit 0 (27.68s; `pytest-wave10.txt`). QA also re-ran the
  static audit: 16/16 PASS, verdict PASS, exit 0 (`audit-wave10.json` and
  `audit-wave10.stdout.txt`).
- QA refreshed the contract-doc SHA and the refreshed pytest/audit/NOTES rows in
  `FILE-SHA.tsv` (28 entries; manifest entry count unchanged). Product/source
  hashes and all QA test/audit code hashes were re-checked and remained
  identical. Final manifest validation: PASS, checked 28 files, failures []
  (`r7-independent-evidence/1.2.0`).

## Findings

- Four product defects were discovered by independent QA while the handoff was
  landing; each was reproduced by Agent C and fixed by MAIN, and the final runs
  pass:
  1. SF-1B CLI target lookup raised `REENTRY_FAILED: 'target_id'` because it
     read the wrong manifest location.
  2. SF-1B CLI used a nonexistent `BoundPreparationSet.candidate_ids`
     attribute.
  3. SF-1B CLI formatting referenced nonexistent `SF1BContextError.message`.
  4. RDKit -> `AllAtomSystem` conversion forced residue name `REC` over prepared
     receptor PDB residue identity, raising
     `SF1B_CONVERSION_MISMATCH: receptor residue/chain/atom identity mismatch`.
- One test-side adjustment: the partial-success fixture originally used an
  invalid pickle, which produces an `ABORTED` run (`CASF_TUPLE_INVALID`) rather
  than a `PARTIAL` run. It now uses a valid pickle with a wrong-heavy-count
  ligand so one candidate fails while the other three complete. The SF-1B CLI
  blocks both the PARTIAL and missing-artifact manifests.
- No independent-test product defect remains in the required Wave-10 matrix
  after the fixes above. Assertions were not weakened.

## Residual risks

- Synthetic/static verification only; no claim is made about real CASF
  fidelity, production hardware limits, scoring outcomes, or native-scorer
  internals.
- Whole-union/production execution is intentionally left to the parent agent.
- The two pytest warnings come from constructing a torch tensor from an
  existing tensor in the test fixture; they do not affect results.
