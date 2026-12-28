# Stage 2.5.6 W3 — Path-Portability Fix for Frozen Stage 2.5.5 Audit

## Status
`PORTABILITY_FIX_VERIFIED_REVIEW_ONLY` — non-sealing; G4/G6 remain BLOCKED; official K remains 101.

## Reproduced Defect
In the relocated review copy `/tmp/s254-review-96SI2Dfq/combined-latest`:
- `test_clean_committed_evidence_recomputes_and_passes` failed at `benchmarks/docking_search_v2/step11_stage2_5_5_w3_audit.py:2806` with `AuditError: worktree path metadata altered`.
- `test_cli_check_returns_zero_on_clean_evidence` failed with rc=1.
- Result: `2 failed in 0.43s`.

The verifier equated the frozen original `worktree_metadata.worktree_path` with the current `PROJECT_ROOT`, so any moved copy failed despite unchanged provenance.

## Fix
- Frozen original provenance (worktree path, branch, base/head commits, W2 pins) is retained verbatim and checked against pinned historical metadata.
- The copy's evidence path is checked relative to its own `PROJECT_ROOT`, must remain inside the root, and must equal the canonical repository-relative evidence path.
- Physical file SHA-256 for evidence JSON and Markdown is independently verified; present local detail files are checked against manifest hash and size.
- Traversal paths (`..`), paths outside the root/original large root, and symlinks escaping the root fail closed.
- The evidence writer now emits the frozen historical provenance metadata deterministically.

## Verification
- `python3 -m pytest -q tests/unit/test_step11_stage2_5_6_w3_portability.py tests/unit/test_step11_stage2_5_5_w3_audit.py tests/unit/test_step11_stage2_5_5_w3_approval_integration.py` → `28 passed in 10.17s`.
- Relocated-root verification with raw recomputation passed: `verified=true`, `raw_recomputation_verified=true`, `origin_worktree_provenance_verified=true`, evidence SHA-256 `4d8c6a09b938677a0556587baf48f96d24ad76298450058b4b5366de3ccfee01`.
- Tamper/escape cases verified fail-closed: original path mutation, evidence outside root, semantically identical file replacement, manifest path traversal, local detail manifest path traversal, markdown replacement.
- `ruff check` passed on modified script and new test file.

## Frozen Evidence Hashes
- JSON: `4d8c6a09b938677a0556587baf48f96d24ad76298450058b4b5366de3ccfee01`
- Markdown: `47dc534ff0d96e6f5b1322cacf37c71e3b9109f3b9d82dfe74e70d1e059774c0`
- 2.5.5 audit script: `d221857a00320e64d9422e44cdec61b4b8b522f305d08160f094fabb530ce250`
- Portability tests: `84c0eea168702e2f029aa2a16ab38d1f73d56d4da8914fcdd7d78c78f93c44e7`
