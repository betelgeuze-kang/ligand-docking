# Wave 9 independent QA notes

## Commands used

- Wave 9 suite:
  `python3 -m pytest -q tests/unit/test_r7_independent_wave9_loader.py tests/unit/test_r7_independent_wave9_mapping.py tests/unit/test_r7_independent_wave9_nonqa_boundaries.py tests/unit/test_r7_independent_wave9_cli_e2e.py tests/unit/test_r7_independent_wave9_preservation.py`
- Wave 8 regression:
  `python3 -m pytest -q tests/unit/test_r7_independent_wave8_sf1a_cli.py`
- Combined independent:
  the Wave 9 command plus the Wave 8 file.
- Audit:
  `python3 tools/r7/audit_wave9_independent_qa.py --root . --json-out r7-evidence/independent-review/wave9/audit-wave9.json`
- Ruff:
  `ruff check` and `ruff format --check` on the seven Wave 9 QA files, the
  audit tool, and the migrated Wave 8 independent test file.
- Manifest validation:
  `python3 tools/r7/validate_r7_evidence.py --manifest r7-evidence/independent-review/wave9/FILE-SHA.tsv`
  → PASS, checked 34 files, failures [] (validator contract
  `r7-independent-evidence/1.2.0`).

## Findings

- No independent-test product defect was found in Wave 9.
- The Wave 8 independent fixture was migrated test-side only to the Wave 9
  metadata-artifact contract and extensionless filenames. Its zero-call spy
  was changed to a lazy import hook because eager imports of `proposals` and
  `scorer_v1` exceeded the 4 GiB address-space limit. All 28 Wave 8 tests
  pass; assertions were not weakened.
- A `.pickle`-only synthetic fixture is rejected at candidate load as
  `CASF_TUPLE_INVALID` with status `ABORTED` and exit 0 (existing Wave 8
  stop-policy convention); it is not a pre-execution CLI refusal.
- A non-empty output directory returns `OUTPUT_DIR_NOT_EMPTY` (exit 4)
  before claim creation; the existing sentinel remains untouched.

## Residual risks

- Synthetic/static verification only; no claim is made about real CASF
  fidelity, production hardware limits, or scoring behavior.
- The whole-union suite was not run here; the parent agent runs it.
- Bytecode/path differences across hosts can change the pinned RDKit runtime
  identity; the rejection path is tested but a real environment mismatch must
  be handled by the operator.
