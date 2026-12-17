# R7 Wave 6 SF-1 evidence (Agent B — Scoring Engine)

Synthetic/mock-only evidence for P0-1, P0-2, P0-3 and P0-5. P0-4 is owned by
Agent C (`betelgeuze_engine_v2/docking/scorer_resource_supervisor.py` and its
own bundle under `r7-evidence/independent-review/wave6/`). No real scorer call,
native extension import/execution, CASF load, molecule operation, minimization
or docking was performed while producing this bundle.

## Commands (captured in this directory)

- `pytest.log`: fresh runs at freeze:
  - `python3 -m pytest tests/unit/test_r7_sf_*.py -q` — **251 passed**.
  - `python3 -m pytest tests/unit/test_r7_independent_wave6_*.py -q` — **126 passed**.
  - `python3 -m pytest tests/unit/test_r7_*.py -q` — **1366 passed, 1 skipped**.
- `ruff.log`: `python3 -m ruff check` on the Wave 6 adapter, entry, runner and
  the three `test_r7_sf_wave6_*.py` test modules — **All checks passed!**.
- `audit-wave6.log` / `audit-wave6.json`:
  `python3 tools/r7/audit_wave6_scoring_readiness.py` — **33/33 PASS**.
- Manifest validation:
  `python3 tools/r7/validate_r7_evidence.py --manifest r7-evidence/r7-sf-wave6/FILE-SHA.tsv`
  (result recorded in `manifest-validation.json`, not pinned because it is
  generated after the manifest).

## Manifest construction note

`tools/r7/build_manifest.py` is absent from this worktree. `FILE-SHA.tsv` was
therefore built manually with sorted `sha256sum` output in the validator's
strict `sha256<TAB>files` format. Every listed path is repository-relative.
`MANIFEST-DIGEST.txt` records the SHA-256 of `FILE-SHA.tsv`; the manifest
cannot include its own digest file.

## Frozen product hashes at manifest creation

- `betelgeuze_engine_v2/docking/external_real_scorer_adapter.py`
  `d603a60111fe5742fff19953be4a44bcbfb6bb8bf7c8c32ff6a8deedd750f071`
- `betelgeuze_engine_v2/docking/external_real_scorer_entry.py`
  `1ec1771d7f6df42da07ee5bd5dafbe2c6719d59614a2ff40f6615ce879904104`
- `betelgeuze_engine_v2/docking/external_scoring_runner.py`
  `a80b5863720e7736c0d115dfab4cc4c6fe8e9c02b09050f8a72a83f1f2d75fbb`

Pinned identity values used fail-closed by the adapter (no import/execution):
native extension `c914ca62e3cbf9abc052462a386ad702025b2176c0dd3d726456ba1ca27eff3c`,
Cargo.lock `2b8cfac4162a1571c177ece26fe8e2b3ebea25306d87ce31f3243fe4e6e925d5`,
`scorer_v1.py` `2aec60852e4d2ef3f4f0a852181efdec648f8a4abebadcdb82d35f61799bd81`.
Native effective-config readback remains **NOT_VERIFIED**.
