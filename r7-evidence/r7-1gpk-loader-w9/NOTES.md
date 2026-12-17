# R7 Wave 9 — 1GPK Loader / Frozen Provider / Reference Identity Hardening

Agent A (Docking Engine), worktree `.worktrees/r6`, synthetic/static only.
No real CASF file was read, no `NativeScorerV1`/scorer was called, no
minimization/docking was run, no production default was activated, and nothing
was committed, merged, or pushed. Cumulative evaluator count remains 104.

## Files changed

Product / tooling:
- `betelgeuze_engine_v2/docking/r7_1gpk_casf_loader.py`
- `betelgeuze_engine_v2/docking/r7_1gpk_complex_provider.py`
- `betelgeuze_engine_v2/docking/r7_1gpk_preparation.py` (frozen filename pins, pre-validation contract, artifact byte SHA pin; existing 5ccb0142… REV7 digest preserved)
- `tools/r7/build_sf1a_reference_mapping_artifact.py` (new metadata-only generator)

Tests:
- `tests/unit/test_r7_1gpk_casf_loader.py` (migrated to extensionless frozen filenames and bwrap isolation)
- `tests/unit/test_r7_1gpk_complex_provider.py` (migrated to artifact contract and split identity pins)
- `tests/unit/test_r7_1gpk_preparation.py`
- `tests/unit/test_r7_1gpk_reference_identity_w9.py` (new P0 regression tests)

Docs:
- `docs/r7/R7-1GPK-CASF-LOADER-AND-PROVIDER.md`
- `docs/r7/R7-1GPK-PREPARATION-CONTRACT.md`

Evidence:
- `r7-evidence/r7-1gpk-loader-w9/sf1a-reference-mapping-artifact.json` (new generated artifact)
- `FILE-SHA.tsv`, `pytest.log`, `ruff.log`, `NOTES.md`

No historical evidence under `r7-evidence/` was modified. Runner files
(`r7_1gpk_preparation_runner.py`, `tools/r7/run_sf1a_preparation.py`,
runner tests) and `r7_sf1b_prepared_context.py` were not touched.
`isolated_pickle_loader.py` was not modified; its existing identity pins and
bwrap API are reused.

## P0-1 — extensionless frozen candidate filenames

Frozen manifest `file` values are extensionless: `1gpk_159`, `1gpk_182`,
`1gpk_194`, `1gpk_231`. `RealCASFLoader.candidate_path()` resolves the frozen
filename directly; it never appends `.pickle`. A `.pickle`-only file is
rejected (never treated as a fallback). Candidate id + filename + SHA are bound
together:

- `FROZEN_CANDIDATE_FILENAMES`
- `FROZEN_CANDIDATE_SHA256`
- `FROZEN_CANDIDATE_BINDINGS` / `frozen_candidate_bindings()`
- `prevalidate_candidate_file_binding(candidate_id, *, filename, sha256) -> dict`
- preparation mirrors: `FROZEN_CASF_CANDIDATE_FILENAMES`,
  `FROZEN_CASF_FILE_SHA256`, `FROZEN_CASF_CANDIDATE_BINDINGS`,
  `frozen_casf_candidate_bindings()`,
  `prevalidate_frozen_casf_candidate_binding(...)`

`write_synthetic_casf_pickle` now writes the extensionless frozen filename by
default (optional explicit `filename` only for tests, and frozen candidates
reject any non-frozen name).

## P0-2 — split reference-mapping identities

- `rev7_reference_mapping_sha256` / legacy `expected_reference_mapping_sha256`
  / `provider.report["rev7_reference_mapping_sha256"]`:
  `5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645`
  (stored REV7 atom-correspondence result; unchanged everywhere).
- `reference_mapping_artifact_sha256` /
  `REFERENCE_MAPPING_ARTIFACT_SHA256` /
  `expected_reference_mapping_artifact_sha256`:
  `e7fc564e2c992bc46e85ea154863d0e7ce2d98fbd6c3e0df8610a14a46da4d9e`
  (SHA-256 of the new JSON artifact bytes).
- `reference_coordinates_sha256`: `None` / `PENDING_COORDINATE_BINDING`
  (bound only during approved preparation).
- `frame_complex_sha256`: frozen complex PDB SHA.

`FrozenPDBComplexProvider.load()` verifies the JSON artifact byte SHA against
the artifact pin, validates contract
`r7-sf1a-reference-mapping-artifact/1.0.0`, and requires the embedded
`rev7_reference_mapping_sha256` to equal the pinned REV7 digest. Swapping the
two pins or tampering either value fails closed with
`REFERENCE_MAPPING_SHA_MISMATCH`; the legacy contract is rejected.

Generator `tools/r7/build_sf1a_reference_mapping_artifact.py` builds the new
artifact from stored REV7 evidence (`run-r7-1a3b-rev7-001.rows.tsv`, SHA
`0a8d7bc2…891a`; `selection/eligibility.rows.tsv`, SHA `21cde335…9a18`) and
frozen Python pins only. It never reads real CASF or molecular files; output is
deterministic and metadata-only (`reference_coordinates_sha256=null`,
`status=METADATA_ONLY_PENDING_COORDINATE_BINDING`). CLI: `--check`,
`--print-sha`, `--output`. Artifact at
`r7-evidence/r7-1gpk-loader-w9/sf1a-reference-mapping-artifact.json` verified
by `--check` with SHA
`e7fc564e2c992bc46e85ea154863d0e7ce2d98fbd6c3e0df8610a14a46da4d9e`.

## P0-3 — isolation

`RealCASFLoader.load()` now forces `isolation="bwrap"` through the existing
`isolated_pickle_loader` child. Before reading candidate bytes it runs
`verify_default_identity()`, `assert_runtime_matches(user_site)`, and
`require_os_isolation()`; missing bwrap or an in-process runtime mismatch
raises `CASF_TUPLE_INVALID` without touching input. The child reports its
imported RDKit runtime identity, which the parent verifies against pinned
`rdkit_init_sha256`/`rdkit_rdchem_so_sha256` (and `inspector_sha256`);
`loader.runtime_identity` exposes the verified paths/SHAs. Synthetic tests use
the same bwrap path on this host (`/usr/bin/bwrap` present).

## Test results

Owned targeted suite (4 modules):
`python3 -m pytest tests/unit/test_r7_1gpk_casf_loader.py tests/unit/test_r7_1gpk_complex_provider.py tests/unit/test_r7_1gpk_preparation.py tests/unit/test_r7_1gpk_reference_identity_w9.py -q`
→ **84 passed in 6.67s**. See `pytest.log`.

`ruff check` on the 8 changed source/test files → **All checks passed!**
`ruff format --check` → **8 files already formatted**. See `ruff.log`.

Independent Wave 9 checks also pass against this contract:
`test_r7_independent_wave9_loader.py` (7), `test_r7_independent_wave9_mapping.py`
(7), `test_r7_independent_wave9_preservation.py` (3). (RDKit Mol binary
conformer precision is float32; the preservation fixture compares the loaded
ligand to a `pickle.dumps`-normalized reference, not pre-pickle in-memory
doubles.)

## Legacy test migration

Yes — legacy Wave 8 loader/provider tests were migrated. Loader fixtures now
use extensionless frozen filenames and the bwrap path; provider fixtures use
the new artifact JSON contract with split REV7/artifact SHA pins. Historical
5ccb0142… pins remain unchanged. `r7_1gpk_casf_loader` no longer contains the
automatic `_PICKLE_SUFFIX` appending behavior.

## Unresolved / deferred

- Actual reference coordinates remain unbound (`reference_coordinates_sha256`
  `null`, `PENDING_COORDINATE_BINDING`) until an explicit approved preparation
  binds them.
- Real 1gpk CASF file loading/preparation, minimization, docking, and scoring
  remain HOLD/blocked by runner defaults; no real data was read.
- Cumulative evaluator count remains 104.

## Manifest validation

`python3 tools/r7/validate_r7_evidence.py --manifest r7-evidence/r7-1gpk-loader-w9/FILE-SHA.tsv`
was run after final edits; result recorded in the final report.
