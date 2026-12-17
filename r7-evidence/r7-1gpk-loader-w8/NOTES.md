# R7 Wave 8 — 1GPK CASF Loader + Frozen PDB Complex Provider

Agent A (Docking Engine), worktree `.worktrees/r6`, synthetic/static only.
No real CASF file was read, no `NativeScorerV1`/scorer was called, no
minimisation/docking was run, no production default was activated, and nothing
was committed, merged, or pushed. Cumulative evaluator count is unchanged.

## Files created

Product:
- `betelgeuze_engine_v2/docking/r7_1gpk_casf_loader.py`
- `betelgeuze_engine_v2/docking/r7_1gpk_complex_provider.py`

Tests:
- `tests/unit/test_r7_1gpk_casf_loader.py`
- `tests/unit/test_r7_1gpk_complex_provider.py`

Doc:
- `docs/r7/R7-1GPK-CASF-LOADER-AND-PROVIDER.md`

Evidence (this directory):
- `FILE-SHA.tsv`
- `pytest.log`
- `ruff.log`
- `NOTES.md`

No existing product, test, policy, runner, or historical evidence file was
modified by this work.

## Public interfaces

```python
from betelgeuze_engine_v2.docking.r7_1gpk_casf_loader import (
    RealCASFLoader,
    write_synthetic_casf_pickle,
)

RealCASFLoader(
    input_dir: str | os.PathLike[str],
    *,
    expected_sha256_by_candidate: collections.abc.Mapping[str, str] | None = None,
)
# .load(*, candidate_id: str, expected_sha256: str) -> CASFTwoMolTuple
# .candidate_path(candidate_id: str) -> pathlib.Path
```

```python
from betelgeuze_engine_v2.docking.r7_1gpk_complex_provider import (
    FrozenPDBComplexProvider,
)

FrozenPDBComplexProvider(
    complex_pdb_path: str | pathlib.Path,
    *,
    expected_complex_sha256: str,
    frame_freeze_path: str | pathlib.Path,
    expected_frame_freeze_sha256: str,
    reference_mapping_path: str | pathlib.Path,
    expected_reference_mapping_sha256: str,
)
# .load() -> FrozenComplexInput
```

Both implement the existing runner protocols without protocol changes. Files
are `<input_dir>/<candidate_id>.pickle`; the loader rejects traversal and
symlinked candidate files, verifies actual file bytes against both the call pin
and the optional constructor map, unpickles only in the existing isolated child,
requires exactly `(Mol0 ligand, Mol1 pocket)`, and preserves atom/conformer
order. Mol1 is diagnostics only. `REAL_CASF_LOADING_BLOCKED` remains the
runner's blocked-default fallback and is not used by these classes.

The provider verifies all three raw file SHAs before parsing, implements the
frozen receptor policy (`ATOM` non-H receptor atoms; HETATM/water/reference
excluded; deterministic altloc highest-occupancy/lowest-label; no reordering),
extracts exactly `HUP:A:1540` with 18 heavy atoms `C15N2O`, and defines the
pocket as all receptor atoms (`POCKET_DEFINITION = "all_receptor_atoms"`).
Excluded residues/atoms and SHA values are recorded in `provider.report` and
`provider.excluded_residues`.

## Test counts

Command (also recorded verbatim in `pytest.log`):

```text
python3 -m pytest -q tests/unit/test_r7_1gpk_casf_loader.py tests/unit/test_r7_1gpk_complex_provider.py
```

Result: **37 passed** (current `pytest.log` records 4.99s).

Breakdown:
- `tests/unit/test_r7_1gpk_casf_loader.py`: **20 passed**
- `tests/unit/test_r7_1gpk_complex_provider.py`: **17 passed**

Coverage includes synthetic 37-atom/18-heavy/19-H/C15H19N2O/+1 ligand and
Mol0/Mol1 roles, SHA binding/tamper, wrong roles, non-tuple, traversal/symlink,
atom-order preservation, provider SHA mismatch trio, deterministic
receptor/pocket/reference extraction, excluded residue/atom reporting, and one
synthetic end-to-end test wiring both classes into `SF1APreparationRunner` for
all four approved ids (`1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231`).
The end-to-end test uses `synthetic_qa=True`; no real data path is touched.

## Ruff

`ruff.log` records ruff `0.12.4`:

```text
python3 -m ruff check <4 new files>
All checks passed!

python3 -m ruff format --check <4 new files>
4 files already formatted
```

## Evidence validation

```text
python3 tools/r7/validate_r7_evidence.py --manifest r7-evidence/r7-1gpk-loader-w8/FILE-SHA.tsv
```

Result: PASS, `audit_ok: true`, 5 entries checked, 0 failures. Manifest header is
`sha256<TAB>files`; paths are repository-relative and include the two sources,
two tests, and the doc.

## Integration note

The runner's synthetic end-to-end test needed no runner edit. Construction is:

```python
inputs = SF1ABindingInputs(
    candidate_set=build_candidate_set_for_approval(approval, synthetic_qa=True),
    casf_loader=RealCASFLoader(candidate_dir, expected_sha256_by_candidate=pins),
    complex_provider=FrozenPDBComplexProvider(...),
)
SF1APreparationRunner(..., binding_inputs=inputs, synthetic_qa=True).run()
```

The production CLI wiring remains with the runner/CLI owner (Agent B). These
classes only expose the constructors and `load()` methods above.

## Deviations / limits

1. `pocket_atom_indices` is **all receptor atoms**, not a distance cutoff. The
   frozen 1GPK receptor policy defines no pocket cutoff and the preparation
   contract treats the pocket as diagnostics only; the choice is documented and
   asserted by tests.
2. Loader coordinate restoration is exact to the RDKit pickle representation but
   compared in tests with tolerance `1e-6` Angstrom because RDKit stores
   conformer coordinates at single precision. Raw file SHA binding is exact.
3. Freeze/mapping schemas are minimal documented schemas using the existing
   contract strings (`r7-1a3b-correspondence/1.0.0`,
   `r7-sf1a-reference-mapping/1.0.0`); the provider validates required anchors
   and tolerated optional fields. See the doc for the exact fields.
4. Runner/preparation regression: `python3 -m pytest -q tests/unit/test_r7_1gpk_preparation_runner.py tests/unit/test_r7_1gpk_preparation.py` -> **40 passed**. The runner itself is owned by Agent B and was not modified here; the combined new+existing run was **77 passed**.

## Constraints observed

Synthetic/static only; no real CASF read; no scorer; no minimization/docking; no
production-default activation; no commit/merge/push. Historical
`r7-evidence/` directories were left untouched; only
`r7-evidence/r7-1gpk-loader-w8/` was added.
