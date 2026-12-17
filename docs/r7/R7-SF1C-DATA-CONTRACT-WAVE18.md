# R7 SF-1B → SF-1C Product Data Contract — Wave 18

Agent A · Wave 18 data-contract audit · 2026-12-16

## 1. Scope

This wave starts from the frozen Wave 17 report and the Wave 18 baseline
(`r7-evidence/r7-wave18-baseline/FILE-SHA.tsv`, 503 entries, SHA-256
`8cda0e599099ec907c472508cae301c64d71a1cab640b5694776841cd7910600`).

The starting position is unchanged from Wave 17:

- 15 findings: 6 resolved (five from Wave 14 plus `LIGAND-REFERENCE-001` from
  Wave 17), and **8 blockers + 1 gap** open.
- 116 provenance rows, 16 request-blocker rows.
- Wave 17 row classes: 1 stored-only, 58 source-converter, 33 runtime and 24
  authority/scientific rows.

Wave 18 reclassifies the nine open findings and all 116 rows into exactly four
classes and re-verifies only source-converter facts that can be recomputed in
memory from the pinned inputs. No shared source, B/MAIN-owned file, existing
test, baseline manifest or Wave 14-17 evidence was modified. Only these new
files were created:

- `tools/r7/audit_sf1b_sf1c_data_contract_wave18.py`
- `tests/unit/test_r7_wave18_data_contract.py`
- `docs/r7/R7-SF1C-DATA-CONTRACT-WAVE18.md`
- `r7-evidence/r7-wave18-agent-a-data-contract/**`

## 2. Result

| Measure | Before Wave 18 | After Wave 18 |
| --- | ---: | ---: |
| Open blockers | 8 | 8 |
| Open gaps | 1 | 1 |
| Closed in this wave | — | 0 |

Primary classification of the nine open findings:

| Class | Findings |
| --- | ---: |
| `SOURCE_CONVERTER_VERIFIED` | 0 |
| `RUNTIME_REQUIRED` | 3 |
| `AUTHORITY_REQUIRED` | 5 |
| `SCIENTIFIC_REQUIRED` | 1 |

Row classification: 58 `SOURCE_CONVERTER_VERIFIED`, 33 `RUNTIME_REQUIRED`,
21 `AUTHORITY_REQUIRED`, 4 `SCIENTIFIC_REQUIRED` (116 total). Wave 17's first
row class "stored-only" is not a fifth Wave 18 class: row 114 (the SF1B
worker dry-run receipt) is `AUTHORITY_REQUIRED` because it is not a product
worker request and the product request still requires caller authority plus
runtime materialization. The `wave18_row_stored_evidence_only` flag preserves
that fact for readers.

No open finding is `SOURCE_CONVERTER_VERIFIED`. `LIGAND-REFERENCE-001` remains
closed at the Wave 17 source-converter scope, and the five Wave 14 resolutions
remain preserved.

## 3. Classification rule

For each finding and row the primary class is the first gate that a source
converter working only from the pinned SF1A/SF1B inputs cannot satisfy:

1. `SOURCE_CONVERTER_VERIFIED` — every unresolved row/gate is a deterministic
   value extractable by a source converter from the pinned inputs.
2. `RUNTIME_REQUIRED` — the value needs an authorized runtime bridge build or
   runtime observation/capture (no value may be synthesized ahead of it).
3. `AUTHORITY_REQUIRED` — a caller, scorer, pocket, approval or product
   authority input is absent.
4. `SCIENTIFIC_REQUIRED` — the open question is a scientific/method decision,
   such as acceptance of a charge model or a scientific validation claim.

`required_classes` records every additional class that the finding's remaining
rows and closure gate require. This keeps the one-word primary class from
hiding a multi-gate finding.

## 4. Per-finding disposition

| Finding | Severity | Primary | Required classes | Source-verified / Runtime / Authority / Scientific rows | Outcome |
| --- | --- | --- | --- | --- | --- |
| `CTX-SCHEMA-001` | BLOCKER | `AUTHORITY_REQUIRED` | runtime, authority, scientific | 7 / 5 / 3 / 1 | OPEN |
| `PROPOSAL-IDENTITY-001` | BLOCKER | `RUNTIME_REQUIRED` | runtime | 9 / 6 / 0 / 0 | OPEN |
| `LIGAND-TOPOLOGY-001` | BLOCKER | `RUNTIME_REQUIRED` | runtime | 5 / 2 / 0 / 0 | OPEN |
| `LIGAND-CHARGE-001` | BLOCKER | `SCIENTIFIC_REQUIRED` | runtime, scientific | 3 / 4 / 0 / 4 | OPEN |
| `CANDIDATE-POSE-001` | BLOCKER | `RUNTIME_REQUIRED` | runtime | 10 / 4 / 0 / 0 | OPEN |
| `CANDIDATE-INGESTION-001` | BLOCKER | `AUTHORITY_REQUIRED` | runtime, authority | 15 / 10 / 3 / 0 | OPEN |
| `SCORER-IDENTITY-001` | BLOCKER | `AUTHORITY_REQUIRED` | runtime, authority | 1 / 1 / 14 / 0 | OPEN |
| `WORKER-REQUEST-001` | BLOCKER | `AUTHORITY_REQUIRED` | runtime, authority | 3 / 4 / 4 / 0 | OPEN |
| `PRODUCT-INTEGRATION-001` | GAP | `AUTHORITY_REQUIRED` | runtime, authority | 0 / 0 / 2 / 0 | OPEN |

Resolved rows/findings preserved:

- Wave 14: `CONTRACT-CONFLICT-001`, `PRODUCT-WORKER-BUG-001`,
  `DOC-CONTRACT-001`, `RECEPTOR-DIGEST-001`, `CANDIDATE-SCOPE-001`.
- Wave 17: `LIGAND-REFERENCE-001` (source-converter closure;
  `ExternalReferenceBinding` fingerprint
  `cde546025e1b2c745963265f0d0a5a96e40011d09e7032d803db56112ac11e9f`,
  validated from the pinned inputs; no authorized SF1C execution claimed).

### 4.1 Closure scope and remaining reason by finding

- **`CTX-SCHEMA-001`** — Input: `reentry.json#/context` (14 SF1B provenance
  keys, contract `r7-sf1b-prepared-context/1.1.0`), SF1A ligand records and
  reference/receptor evidence. Verified in memory: target id, receptor
  canonical hash, receptor atom count, common ligand topology structure hash,
  reference fingerprint and pocket definition hash (the architectural context
  core). Not materialized: the full product `ExternalScoringContext`
  (`scorer_id`, `scorer_version`, `scorer_config_sha256`, `charge_model`,
  `ligand_partial_charges_sha256`, `ligand_topology`, problem/search
  fingerprints, `fingerprint_sha256`). Gate: an authorized SF1C bridge run
  with caller-supplied scorer authority must persist the complete context;
  synthetic bridge tests do not close it.
- **`PROPOSAL-IDENTITY-001`** — Input: four SF1B proposal-identity pairs and
  `worker_dry_run` (contract `r7-sf1b-candidate-proposal-binding/1.0.0`) plus
  SF1A candidate arrays. Verified: source coordinate identity, atom mapping,
  topology structure hash, reference fingerprint and transform constants. Not
  materialized: product `DockingProposal`/`ExternalProposal` objects and
  problem/search/context fingerprints; no SF1B hash was reused as a product
  fingerprint. Gate: authorized bridge run must materialize and store the
  product proposal identity records.
- **`LIGAND-TOPOLOGY-001`** — Input: four SF1A ligand record/topology pairs
  (37 atoms, 39 bonds each). Verified: all four topology bodies and their
  common structure hash
  `8e517327731b09e1be18f18bba693c3a283c7c0a71a1f769894fe77720261f3b`.
  Not computed: `ExternalLigandTopology.system_sha256`, because the bridge
  binds it to a charged representative system, and the RDKit Gasteiger
  partial-charge path is runtime/scientific-only in this wave. Gate: charged
  product topology materialization in an authorized run; the uncharged SF1B
  hash is not a substitute.
- **`LIGAND-CHARGE-001`** — Input: SF1A formal-charge records
  (`formal-charge/1.0.0`, policy `r7-sf1a-formal-charge-only/1.0.0`, 37
  formal charges per candidate). Verified: those source facts and the absence
  of any partial-charge fields in SF1A. Not materialized: partial charges,
  RDKit version, `ChargeModelEvidence`, or any claim of scientific validation.
  The bridge's Gasteiger path produces defaults `scientifically_validated=False`
  and `claim_safe=False`; the charge-model decision is scientific/caller
  authority. Gate: authorized run evidence plus caller/scorer acceptance of
  the charge model; no values were invented here.
- **`CANDIDATE-POSE-001`** — Input: four SF1A candidate arrays
  (`prepared_coordinates` 37×3, `prepared_atom_order`). Verified: canonical
  coordinate identity, atom mapping, reference and frame/units and
  source-kind surface; the per-candidate coordinate fingerprints were
  re-derived independently. Not materialized: charged topology/partial-charge
  digests, context fingerprint, candidate identity, or product pose/proposal
  records. Gate: authorized runtime build from a complete product context.
- **`CANDIDATE-INGESTION-001`** — Input: four completed SF1A candidate rows
  and adapter/bridge surface. Verified: source/target surface fields and
  counts. Not materialized: `PreparedCandidateScoringInput`,
  `PreparedTargetScoringInputs`, scorer binding, proposal/context fingerprints;
  no prepared product body is stored in SF1A or SF1B. Gate: authorized SF1C
  run with scorer authority materializing prepared inputs for all candidates.
- **`SCORER-IDENTITY-001`** — Verified only: the scorer-identity contract
  string. Not materialized: `ScorerIdentityPin`, scorer config, backend
  receipt binding, native-extension pin, `ProductBridgeAuthority`. No stored
  SF1B field supplies these; no caller authority document exists. Gate:
  caller-provided real authority and scorer artifacts, then authorized bridge
  wiring. Fabricated/synthetic values remain forbidden.
- **`WORKER-REQUEST-001`** — Input: SF1B `worker_dry_run` (contract
  `r7-sf1b-worker-serialization-dry-run/1.0.0`, receipt digest only) and the
  bridge payload builder. Verified: contract string and default model
  indices/margin. Not materialized: the product worker request body (context,
  proposal, scorer pin/config/backend/receipt, target systems); the dry-run
  receipt is not a request. Gate: caller authority plus an authorized build
  (without invoking the scorer) to persist the request body.
- **`PRODUCT-INTEGRATION-001`** — Verified: no authorized SF1C integration run,
  `ProductBridgeResult`, prepared inputs, worker requests or execution/
  authority receipts exist. Gate: explicit SF1C approval/authority and the
  actual authorized integration run persisting product outputs. This gap
  cannot close from source conversion.

Full per-row input source, required field, identity transformation,
missing/unverified item, closure gate and evidence references remain in
`audit-report.json` and `provenance-matrix.tsv`.

## 5. Source-converter re-verification (in-memory only)

All checks read the pinned SF1A/SF1B files. They are pure JSON/struct/SHA-256
re-expressions; no RDKit, scorer, worker, native extension, CASF, docking,
evaluator or molecular computation was run.

- Candidate count 4: `1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231`.
- Each ligand: 37 atoms, 39 bonds; all four have one common topology structure
  hash `8e517327731b09e1be18f18bba693c3a283c7c0a71a1f769894fe77720261f3b`.
  Each candidate's atom mapping and coordinate evidence were independently
  recomputed and match Wave 17 (`*_matches_wave17` all true).
- Charge models/policies: only `formal-charge/1.0.0` and
  `r7-sf1a-formal-charge-only/1.0.0`; no partial-charge field names exist in
  SF1A.
- Receptor: 4162 atoms, 4286 bonds; pocket atom count 4162; receptor canonical
  identity `bf38142c...` and coordinate digest present in SF1B context.
- Reference: coordinate digest
  `76e9be5eee08fbe61c86aa7cfa4460c275222b5e306c821a3a49342b863e8de1`,
  coordinate digest and receptor identity checks both true; Wave 17 reference
  fingerprint `cde546025e1b2c745963265f0d0a5a96e40011d09e7032d803db56112ac11e9f`
  preserved.
- SF1B context: 14 keys; no product field names and no scorer field names.
- SF1B `worker_dry_run`: keys are `candidate_ids`, `contract`,
  `evaluator_calls`, `request_sha256`, `scorer_called`, `serialized_bytes`;
  no request body.
- SF1A `result.json`: status `COMPLETED`, candidate count 4,
  `scorer_called=false`; no evaluator call was made by this audit.

## 6. No invented values and persistence compatibility

No authority, runtime identity, pocket geometry, charge model, partial charge,
scientific-validation or product-qualification value was generated.

Wave 18 evidence stores only schema/contract identifiers, hashes/fingerprints,
counts, field names and validation booleans. It stores no full product or
authority object shape. The report self-scan of 277 JSON nodes found zero
product/authority signatures, and the frozen Wave 16 scanner test
(`_scan_stored_objects`) also reports zero product and zero authority object
hits with no parse errors. `scientifically_validated` and
`product_value_materialized` are false for every finding and row.

## 7. Evidence, immutability and baseline drift

- Wave 14, Wave 15, Wave 16 and Wave 17 evidence entries were re-verified by
  their own manifests; every evidence file matches. Wave 15's manifest also
  pins `tests/unit/test_r7_wave15_data_contract.py`, which has the allowed
  MAIN control-test update and is reported as the single Wave 15 manifest
  mismatch (not a Wave 15 evidence mismatch).
- Wave 18 baseline manifest hash and entry count match the expected values
  (`8cda0e599099ec907c472508cae301c64d71a1cab640b5694776841cd7910600`, 503).
- Baseline drift is recomputed dynamically, never hardcoded. The report's
  `baseline_drift.mismatch_paths` lists the files changed outside Agent A's
  scope at evidence-generation time (for example the execution entry and the
  allowed control/independent-QA test updates). That list is a snapshot and is
  not pinned here; Agent A did not modify any baseline-listed file.
- Current source hashes are recorded for the relevant bridge, context, pose,
  proposal, runner, entry, worker, ingestion, target-contract, audit-tool and
  test files in `audit-report.json` (`source_hashes`).

## 8. Tests

```bash
python3 -m pytest -q tests/unit/test_r7_wave18_data_contract.py \
  tests/unit/test_r7_wave15_data_contract.py \
  tests/unit/test_r7_wave16_data_contract.py \
  tests/unit/test_r7_wave17_data_contract.py \
  tests/unit/test_r7_wave15_independent_qa.py \
  tests/unit/test_r7_wave16_independent_qa.py
```

The focused run is 87 passed (Wave18 file alone: 9 passed). Exact commands
and results are captured in
`r7-evidence/r7-wave18-agent-a-data-contract/test-log.txt`. The tests are
read-only/synthetic and do not run a scorer, worker, evaluator or molecular
computation.
