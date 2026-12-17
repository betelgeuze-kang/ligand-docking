# R7 SF-1A Wave 12 Addendum — H-Geometry Evidence Persistence and Explicit SF-1B/SF-1C Counters

Status: **IMPLEMENTED_SYNTHETIC_ONLY** (2026-12-15)
Scope: future SF-1A preparation runs only. Wave 11 artifacts and evidence are
immutable and were not modified.

## 1. Problem closed

The Wave 11 independent audit found that the hydrogen-geometry gate passed at
run time and recomputed cleanly, but its report was not persisted in candidate
records, result rows, or progress output (`HYDROGEN_GEOMETRY_EVIDENCE_MISSING`).
It also warned that SF-1B/SF-1C call counts were not explicit
(`SF1BC_NO_EXPLICIT_COUNTERS`).

Wave 12 adds the missing evidence without weakening or re-running the gate and
without changing the existing preparation contract version.

## 2. Persisted H-geometry evidence

The evidence is the serialized `HydrogenGeometryReport` returned by the actual
`validate_hydrogen_geometry` call that the preparation gate invokes
(`validate_prepared_hydrogen_geometry`), wrapped by the additive helper
`hydrogen_geometry_evidence(report)`; the runner adds `candidate_id` when
attaching the report to a candidate row or progress entry.

Contract identifier: `hydrogen-geometry/1.0.0`
(`HYDROGEN_GEOMETRY_CONTRACT`, aliasing `H_GEOMETRY_CONTRACT`).

Fields in each evidence object:

| Field | Meaning |
| --- | --- |
| `contract` | `hydrogen-geometry/1.0.0` |
| `status` | `PASS` when `accepted` is true, otherwise `FAIL` |
| `accepted` | Boolean gate result from the report |
| `violation_count` | Sum of bond, angle, contact, and topology violations |
| `hydrogen_count` | Hydrogen atoms checked |
| `heavy_atom_count` | Heavy atoms in the prepared molecule |
| `maximum_bond_length_deviation_angstrom` | Maximum H-bond-length deviation |
| `minimum_hydrogen_contact_angstrom` | Minimum non-bonded H contact, if any |
| `bond_length_violations` | Per-ligand row details |
| `angle_violations` | Per-ligand row details |
| `contact_violations` | Per-ligand row details |
| `topology_violations` | Per-ligand row details |
| `offending_hydrogens` | Sorted atom indices implicated by violations |
| `truncated` | Whether the bounded violation lists were truncated |
| `candidate_id` | Added by the runner when evidence is attached to a candidate context |

### Locations

- `PreparedLigandRecord.hydrogen_geometry` (optional `dict[str, Any] | None`):
  canonical per-candidate evidence. Included in `source_record.json` and
  `prepared_record.json` serialization. Omitted from `to_dict()` when absent so
  pre-Wave-12 canonical records keep their exact bytes.
- `PreparationError.hydrogen_geometry` (optional `dict[str, Any] | None`):
  attached when the gate rejects a candidate, so failure paths preserve the
  `FAIL` report instead of only an error code. The runner copies it into the
  failed `CandidateExecutionRecord`.
- `CandidateExecutionRecord.hydrogen_geometry`: optional field in runner result
  rows and progress rows. `to_dict()` includes the field only when present.
  The failure ledger keeps its existing error-code/message/status summary; the
  `FAIL` evidence for a failed candidate is persisted in its result row and
  progress row.
- `PreparationRunResult.hydrogen_geometry` and
  `PreparationRunResult.hydrogen_geometry_status`: top-level evidence tuple/list
  and aggregate summary in `result.json`.
  - The aggregate status has `contract`, `status` (`PASS`, `FAIL`, or
    `NOT_RUN`), `accepted`, total `violation_count`, `candidate_count`,
    `reported_candidate_count`, and a per-candidate `candidates` list of
    `{candidate_id, status, accepted, violation_count}`.
- `progress.json`: `hydrogen_geometry` (candidate-scoped evidence entries) and
  `hydrogen_geometry_status` (aggregate summary), updated on each persist.
- Supervisor abort path: the worker emits the same summary/counter fields in
  its failure result body.

The report is computed once by the gate and persisted verbatim; no second
synthetic/recomputed status is recorded as the primary value.

## 3. Explicit SF-1B/SF-1C counters

The following additive fields are always present in `result.json` and
`progress.json` (runner and supervisor-abort result bodies):

- `sf1b_called: false`
- `sf1c_called: false`
- `sf1b_calls: 0`
- `sf1c_calls: 0`
- `native_scorer_calls: 0`

`PreparationRunResult` defaults these to `False`/`0` in `to_dict()`.
SF-1A never calls SF-1B, SF-1C, or `NativeScorerV1`; the zero values are
therefore factual, not placeholders, and no scoring code is invoked.

## 4. Backward compatibility

- No contract version bump: `PreparedLigandRecord.contract` remains
  `r7-sf1a-input-preparation/2.0.0`, and the runner contract remains
  `r7-sf1a-preparation-runner/1.0.0`.
- All new fields are optional/defaulted on deserialization.
- `PreparedLigandRecord` accepts pre-Wave-12 payloads without
  `hydrogen_geometry`; the field becomes `None`, and `to_dict()` continues to
  omit it, preserving canonical old bytes.
- `r7_sf1a_artifact_store._reconstruct_result` only rejects result fields that
  are required with no default, so old `result.json` bodies without the new
  top-level fields reconstruct with defaults. Old candidate rows without
  `hydrogen_geometry` also reconstruct with `None`.
- Old artifacts remain readable/validatable; the existing Wave 11 run
  `r7-evidence/r7-sf1a-1gpk-001/sf1a-run/` was loaded read-only during Wave 12
  verification and all old ligand records still pass
  `verify_prepared_ligand`.

## 5. Tests

`tests/unit/test_r7_sf1a_hgeometry_w12.py` (synthetic fixtures only):

1. `prepare_ligand` persists the actual report, including `PASS`, counts, empty
   violations, round-trip, and detection of tampered stored evidence.
2. Gate failure persists `FAIL` with non-empty violation details on both the
   `PreparationError` and direct gate validation.
3. Old `PreparedLigandRecord` payloads without evidence load, verify, and
   serialize unchanged.
4. A full synthetic runner run persists candidate/result/progress evidence and
   zero counters, loads through the artifact store with ligand re-verification,
   and reconstructs a legacy result body with new fields stripped.

## 6. Boundaries observed

- Synthetic fixtures only; no real CASF loading and no `NativeScorerV1`.
- No minimization or docking, no production-default change.
- `tools/r7/audit_sf1a_run_artifacts.py` and `r7_sf1b_*` were not edited.
- Wave 11 evidence and Wave 11 docs were not modified.
