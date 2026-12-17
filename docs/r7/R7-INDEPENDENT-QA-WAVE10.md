# R7 Wave 10 independent QA

Agent C (Independent QA), 2026-12-15, worktree
`/home/betelgeuze/분자동역학/.worktrees/r6`.

All work is synthetic/static-only: no real CASF data was opened, no native scorer
was called, no docking, minimization, production run, or commit/merge/push was
performed, and Agent C did not modify product source files. Evaluator calls
stayed at 104. Every product file under review was read as text/AST only for the
static audit; behavior was exercised through the final CLIs and the published
module APIs.

## Final-CLI verification matrix

| # | required Wave-10 item | independent evidence (all PASS) | result |
| --- | --- | --- | --- |
| 1 | SF-1A synthetic preparation -> artifact save -> new-process SF-1B reconstruction (no source CASF access) | `tests/unit/test_r7_independent_wave10_cli_e2e.py::test_01_artifact_only_sf1b_reentry_survives_source_removal` | PASS |
| 2 | Coordinate tamper (1 bit flip) => reject | `test_02_coordinate_one_bit_tamper_rejected`; module `test_one_bit_coordinate_tamper_is_rejected` | PASS |
| 3 | Bond order tamper => reject | `test_03_bond_order_tamper_rejected`; module `test_bond_order_tamper_is_rejected` | PASS |
| 4 | Formal charge tamper => reject | `test_04_formal_charge_tamper_rejected`; module `test_formal_charge_tamper_is_rejected` | PASS |
| 5 | H-parent mapping change => reject | `test_05_hydrogen_parent_mapping_tamper_rejected`; module `test_h_parent_mapping_tamper_is_rejected` | PASS |
| 6 | Candidate swap: same atom count different candidate (ligand) => reject | `test_06_ligand_candidate_swap_same_atom_count_rejected`; module `test_same_atom_count_ligand_replacement_is_rejected` | PASS |
| 7 | Receptor swap (same atom count) => reject | `test_07_receptor_swap_same_atom_count_rejected`; module `test_same_atom_count_receptor_replacement_is_rejected` | PASS |
| 8 | Reference coordinates change => reject | `test_08_reference_coordinate_change_rejected`; module `test_reference_coordinate_change_is_rejected` | PASS |
| 9 | Partial success / incomplete artifact manifest input => reject (SF-1B entry blocked) | `test_09a_partial_sf1a_run_blocks_sf1b_entry` (genuine PARTIAL run); `test_09b_missing_artifact_file_blocks_sf1b_entry` (missing artifact) | PASS |
| 10 | Native scorer calls = 0 (static/monkeypatch evidence) | `test_10_native_scorer_calls_zero_static_and_runtime`; static audit checks `W10-NATIVE-SCORER-ABSENT-FROM-HANDOFF`, `W10-SF1A-CLI-SCORER-ZERO`, `W10-QA-SPY-NO-SCORER-CALLS` | PASS |

### Item 1 detail: source-free artifact-only reconstruction

`test_01` runs the SF-1A final CLI on synthetic fixtures, copies only the
`sf1a-run` artifact directory, then removes the entire preparation stage with
`shutil.rmtree`: candidate CASF pickles, complex PDB, frame-freeze/reference
mapping files, approval/claim files, and the original output directory no longer
exist. A fresh SF-1B CLI process is launched against the artifact directory only,
with a lazy import/`OPEN`/`CALL` spy whose guarded paths include every removed
source path. The run succeeds with `status=PREPARED_CONTEXT_ONLY`,
`scorer_called=False`, `evaluator_calls=0`, and no `OPEN` of a removed source
path. In the QA process, `load_sf1a_run` is called on the same artifact-only
directory and the reconstructed receptor, each of the four ligands, and the
common reference are rebuilt from artifact records/conversion functions. The
test asserts, against the SF-1B context output:

- receptor: atom order/elements, formal charges, atom count, coordinates and
  topology/coordinate/identity digests match the bound receptor record;
- every ligand: element order, formal charges, atom count, coordinates and
  topology/charge/chemical-system digests match its prepared artifact record;
- common reference: atom count, all-heavy-atom composition, coordinates and
  identity digest match the reference artifact and are bound into the SF-1B
  context; the reference mapping digest matches the approval artifact.

### Identity binding requirements checked independently

| requirement | evidence | result |
| --- | --- | --- |
| equal atom-count replacement fails (`|system|` unchanged) | module `test_same_atom_count_ligand_replacement_is_rejected`, `test_same_atom_count_receptor_replacement_is_rejected`; CLI items 6 and 7 | PASS |
| prepared record vs `AllAtomSystem` equality: coordinates, topology, charge, atom order | module `test_ligand_artifact_roundtrip_preserves_prepared_chemistry_and_system`, `test_receptor_artifact_roundtrip_preserves_residue_identity_and_system`, `test_context_binds_prepared_records_and_common_reference_coordinates` | PASS |
| receptor system replacement rejected | module and CLI item 7 | PASS |
| common reference coordinates actually bound | module `test_context_binds_prepared_records_and_common_reference_coordinates`, `test_reference_coordinate_change_is_rejected`; CLI item 8 | PASS |

### Partial-success and missing-artifact fail-closed behavior

`test_09a` creates a real PARTIAL SF-1A run: one synthetic candidate carries a
valid pickle with a wrong-heavy-count ligand, so that one candidate fails while
the other three complete. The final manifest has `complete=False` and the SF-1B
CLI rejects entry with exit code 2 and a stable `CODE: message` diagnostic, with
no output file written. `test_09b` removes one ligand `record.json` from a
complete run and verifies the same fail-closed rejection. The SF-1A abort path
(e.g. corrupt pickle -> `CASF_TUPLE_INVALID` -> `ABORTED`) is distinct and was
not used as the partial-success evidence.

### Native scorer and evaluator budget evidence

- Runtime spy in `test_10` installs lazy import hooks around the native scorer
  entry points and records that the SF-1A and SF-1B final-CLI runs make zero
  native scorer calls; SF-1A reports `scorer_called=False` with evaluator
  counters before=after=104; SF-1B reports `scorer_called=False` and
  `evaluator_calls=0`.
- The static audit parses ASTs/identifiers/imports of the handoff modules and
  both final CLIs and finds no native-scorer identifier or scorer import. The
  independent QA tests use only synthetic fixture files and name no real CASF
  data path.

## Test inventory and exact counts

| suite / file | collected | result |
| --- | ---: | --- |
| `tests/unit/test_r7_independent_wave10_identity.py` | 12 | 12 passed (2 benign torch tensor-copy warnings) |
| `tests/unit/test_r7_independent_wave10_cli_e2e.py` | 11 | 11 passed |
| combined Wave-10 independent suite | 23 | **23 passed** |
| `tools/r7/audit_wave10_independent_qa.py` | 16 checks | **16/16 PASS** |
| ruff check + ruff format --check on the four QA files | - | All checks passed; 4 files formatted |

The fixture helper `tests/unit/r7_wave10_independent_fixtures.py` and the
existing Wave-9 fixtures are synthetic-only. No assertion was weakened to reach
a pass; the one test-side adjustment was making the partial-success fixture
actually partial (a valid wrong-heavy-count ligand instead of an invalid pickle
that aborts the whole run).

## Product issues found during independent QA (all fixed by MAIN, then PASS)

These were recorded as FAIL reproduction cases while present; Agent C did not
edit product source. MAIN fixed them and the final runs above pass:

1. **SF-1B CLI manifest target lookup**: `REENTRY_FAILED: 'target_id'` with exit
   2. The CLI read `loaded.manifest["target_id"]` (or a nonexistent top-level
   key); target identity is in `run_identity.target_id`/the bound common target.
   Reproduced with the synthetic SF1A -> SF1B CLI flow.
2. **Bound preparation set candidate access**: `REENTRY_FAILED:
   'BoundPreparationSet' object has no attribute 'candidate_ids'`. The CLI used
   a nonexistent attribute instead of the prepared candidate records; fixed.
3. **SF-1B context error formatting**: `REENTRY_FAILED: 'SF1BContextError'
   object has no attribute 'message'`. `SF1BContextError` stores `code` and
   `str(exc)` is `"CODE: message"`; the CLI now uses the code/message contract.
4. **Receptor residue identity conversion**: direct module repro raised
   `SF1B_CONVERSION_MISMATCH: receptor residue/chain/atom identity mismatch`.
   The RDKit -> `AllAtomSystem` conversion forced `residue_name="REC"` even when
   the prepared receptor carried PDB residue info (`ALA/A/1`), so the context's
   residue-identity check rejected it. Conversion now preserves PDB residue
   identity and uses the fallback name only when no PDB residue info exists.

One observation, not a product defect: a corrupt input pickle produces an
`ABORTED` run (`CASF_TUPLE_INVALID`), not a `PARTIAL` run; the partial-success
test therefore uses a valid wrong-ligand input so one candidate fails while the
others complete.

No unresolved product defect remains in the required Wave-10 matrix after these
fixes. Residual risk: this is synthetic/static verification only and does not
certify real CASF fidelity, production hardware limits, scoring outcomes, or
native-scorer internals. Whole-union/production execution is intentionally left
to the parent agent.

## Static audit

`tools/r7/audit_wave10_independent_qa.py` reads sources as text/AST only,
never imports product modules, never opens CASF data, and reports 16 checks:
file presence; molecule-artifact API/tamper bindings; SF-1A store API and
manifest-completeness gating; SF-1B prepared-context 1.1.0 identity/reference
checks; prepared-run contract; SF-1B final-CLI surface and atomic fail-closed
write; no source-loader access in SF-1B CLI; scorer absence in the handoff and
SF-1A CLI; QA CLI matrix coverage (items 1-10 incl. 9a/9b); runtime-spy zero
calls/104 budget; identity matrix coverage; synthetic-only QA; and QA doc
completeness. Result: **16/16 PASS**, verdict PASS, evaluator calls this
audit = 0, global = 104.

## Evidence bundle and manifest validation

Evidence is in `r7-evidence/independent-review/wave10/`:

| file | description |
| --- | --- |
| `audit-wave10.json` | Static audit verification JSON from `tools/r7/audit_wave10_independent_qa.py --json-out ...` |
| `audit-wave10.stdout.txt` | Audit stdout capture |
| `pytest-wave10.txt` | Combined Wave-10 independent test run log (identity + final-CLI matrix) |
| `ruff.txt` | Lint and format check output for the QA files |
| `README.md` | Bundle contents and exact results |
| `NOTES.md` | Commands, findings, manifest validation result, residual risks |
| `FILE-SHA.tsv` | SHA-256 manifest of QA-created/changed files, audited product/docs/tests, and evidence (excluding itself) |

Manifest validation command:

```text
python3 tools/r7/validate_r7_evidence.py --manifest r7-evidence/independent-review/wave10/FILE-SHA.tsv
```

The validator result (PASS, checked file count, empty failures) is recorded in
`r7-evidence/independent-review/wave10/NOTES.md`. Neither the manifest nor the
evidence bundles were overwritten by Agent C; Wave-9 evidence remains untouched.
