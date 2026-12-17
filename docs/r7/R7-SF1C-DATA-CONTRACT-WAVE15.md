# R7 SF-1B → SF-1C Data Contract — Wave 15 Agent A

- Contract: `r7-sf1c-data-contract-wave15/1.0.0`
- Scope: Wave 15, Agent A (Data Contract)
- Status: **synthetic contract validation only; does not authorize SF-1C**
- Audit tool: `tools/r7/audit_sf1b_sf1c_data_contract_wave15.py`
- Machine-readable evidence: `r7-evidence/r7-wave15-agent-a-data-contract/audit-report.json`
- Field matrix: `r7-evidence/r7-wave15-agent-a-data-contract/provenance-matrix.tsv`
- Tests: `tests/unit/test_r7_wave15_data_contract.py`
- Wave 14 evidence (read-only): `r7-evidence/r7-wave14-agent-a-data-contract/`

## 1. Wave 15 result

Wave 14 left 9 blockers and 1 gap open. This wave adds a conservative
field-by-field provenance/transformation matrix and synthetic verification for
the parts that can be checked without real inputs. It does **not** materialize
a real product object and does **not** close any finding.

| Measure | Count |
| --- | ---: |
| Wave 14 total findings | 15 |
| Resolved as of Wave 14 (preserved) | 5 |
| Wave 14 remaining blockers | 9 |
| Wave 14 remaining gaps | 1 |
| Resolved in Wave 15 | **0** |
| Remaining after Wave 15 | **10** (9 blockers + 1 gap) |
| Matrix rows | 116 |
| Synthetic checks passed | 13 / 13 |

The 10 remaining IDs are:

`CTX-SCHEMA-001`, `PROPOSAL-IDENTITY-001`, `LIGAND-TOPOLOGY-001`,
`LIGAND-CHARGE-001`, `LIGAND-REFERENCE-001`, `CANDIDATE-POSE-001`,
`CANDIDATE-INGESTION-001`, `SCORER-IDENTITY-001`, `WORKER-REQUEST-001`
(blockers), and `PRODUCT-INTEGRATION-001` (gap).

## 2. Closure criterion and status vocabulary

A finding is closed in this wave only if **all** of the following hold:

1. the current source implements the product transformation, and
2. the current stored evidence actually materializes the real product field,
   object, or request body for that finding, and
3. the synthetic contract check for the transform passes.

Synthetic checks alone never close a finding. A source-only implementation
remains a blocker/gap. This is deliberately stricter than treating a code path
or a passing fixture as product evidence.

Matrix status values:

| Status | Meaning |
| --- | --- |
| `synthetic verified` | A schema name, digest relationship, required argument, or non-default identity is verified with synthetic fixtures or canonical payload checks. No real input is materialized and no scientific claim is made. |
| `source-implemented but not materialized` | The product code exists and was inspected, but no real product object/field/body is stored. |
| `requires caller or scientific authority` | The value cannot be derived from stored SF1B evidence; it needs a real caller-supplied authority object or a scientific decision (for example the charge model). |
| `unresolved` | A structural/integration gap that no current source path closes. |

## 3. Per-finding conservative summary

All 10 findings remain unresolved. The per-field, per-object detail (consumer
field, stored source field, transformation, verification status, and explicit
`must_not_invent` list) is in the 116-row matrix; the summary below names the
blocker and the evidence boundary.

| Finding | Matrix rows | Source/stored evidence checked | Remaining blocker (must not invent) |
| --- | ---: | --- | --- |
| `CTX-SCHEMA-001` | 16 | Product `ExternalScoringContext` contract `r7-sf-external-scoring-context/1.0.0` and 15-key `to_dict()`; stored SF1B context contract `r7-sf1b-prepared-context/1.1.0`, 14 keys. Product adds 10 fields plus `schema_id`. | No real product context is materialized. Do not relabel an SF1B context or its `artifact_sha256` as the product context/fingerprint. |
| `PROPOSAL-IDENTITY-001` | 15 | Product `DockingProposal` schema `betelgeuze.engine_v2_docking_proposal/2.1.0`; SF1B `r7-sf1b-candidate-proposal-binding/1.0.0` (64-hex identities stored). Product fingerprint is over a different payload and must be recomputed. | No product `DockingProposal` object/fingerprint is stored. Do not substitute, equate, or numerically compare the SF1B proposal identity with the product fingerprint. |
| `LIGAND-TOPOLOGY-001` | 7 | Product `ExternalLigandTopology` structure digest is over elements/bonds/formal charges only, separate from `system_sha256`. | No real product topology object is stored. Do not infer topology from ligand names/SMILES, SF1B digests, or coordinates; do not invent formal charges or bond orders. |
| `LIGAND-CHARGE-001` | 11 | Source pins Gasteiger, 12 iterations, and digest scheme `r7-sf1c-partial-charge-digest/1.0.0`; evidence flags `scientifically_validated=false` and `claim_safe=false`. | No real partial charges/charge model are materialized. Do not invent charges, infer them from SF1B evidence, or claim scientific validation. A scientific decision is required. |
| `LIGAND-REFERENCE-001` | 7 | Product `ExternalReferenceBinding` schema and canonical fingerprint; reference ligand/residue/frame/mapping inputs come from the loaded SF1A reference record. | No real product reference binding/coordinate frame is stored. Do not substitute the SF1B reference digest or invent reference geometry/mapping. |
| `CANDIDATE-POSE-001` | 14 | Product pose adapter uses an explicit identity mapping/transform, rejects `ORIGINAL_POSE` with a receipt and `SUCCESSOR` without one, and exposes defaults that must not be used as evidence. | No real `ExternalPoseInput`/`ExternalProposal` is materialized. Do not use class defaults, invent a successor receipt, or present the identity transform as an optimized search pose. |
| `CANDIDATE-INGESTION-001` | 28 | Product ingestion adapter `prepare_candidate_scoring_input` requires candidate plus prepared target; bridge passes explicit identity mapping/index/units/margin. | No real prepared candidate input is stored. Do not treat the SF1B dry run as product ingestion. |
| `SCORER-IDENTITY-001` | 16 | Bridge requires caller `ScorerIdentityPin`, config, backend receipt/options and a verified native-extension pin; it never synthesizes or calls the scorer. | No real scorer pin, native-extension identity, backend receipt, config, authority receipt, or target context inputs are supplied. Do not fabricate any of them. |
| `WORKER-REQUEST-001` | 11 | Current source `external_real_scorer_worker.build_worker_payload` uses contract `r7-sf1-native-scorer-worker-request/1.0.0`; the stored SF1B dry run is `r7-sf1b-worker-serialization-dry-run/1.0.0` with 6 keys and 0 evaluator calls. | No product worker request body is stored. Do not reuse the SF1B dry-run contract/request as the product request. |
| `PRODUCT-INTEGRATION-001` | 2 | No stored product object/body exists; source bridge is caller-driven and synthetic-only in current evidence. | No integration lane/evidence materializes product artifacts. Do not present synthetic checks as integration or SF-1C readiness. |

## 4. Synthetic checks added in Wave 15

The audit tool runs 13 checks. Each reports `passed`, its observed values, and
the limits of what it proves. The new checks are grouped as follows:

| Check | What it verifies | What it does not prove |
| --- | --- | --- |
| `wave14_evidence_immutable` | Wave 14 `README.md`, `audit-report.json`, and `FILE-SHA.tsv` hashes are unchanged and the manifest matches. | Nothing about product materialization. |
| `wave14_classification_no_drift` | Wave 14 `classification_summary` and all remaining-gap definitions still equal the current regenerated report. | No finding is closed by regeneration. |
| `stored_evidence_recheck` | Stored SF1B re-entry SHA is `ea5ffcbb...`; 12 reviewed inputs are unchanged; no product objects are present; the dry-run has 0 evaluator calls and `scorer_called=false`. | Real product execution. |
| `context_schema` | Product context contract/schema IDs, 14 dataclass fields, 15 `to_dict` keys, and the exact 10 product-only fields absent from the stored SF1B context. | No product context was created or stored. |
| `charge_digest` | `r7-sf1c-partial-charge-digest/1.0.0` payload, canonical digest, sensitivity to charge values/model, and `scientifically_validated=false`/`claim_safe=false`. | No real Gasteiger charges were computed; scientific validity is not established. |
| `topology_identity` | Topology structure digest uses only elements/bonds/formal charges; independent of ligand system digest; sensitive to formal charges. | No real topology object or coordinates. |
| `reference_identity` | Product reference schema and fingerprint over its canonical `to_dict`; mapping-sensitive. | No real reference molecule/frame binding. |
| `pose_identity` | Original-pose receipt rejection, successor receipt requirement, identity mapping defaults, proposal-index-sensitive candidate identity. | No real pose/proposal object. |
| `proposal_scheme_non_equivalence` | Product `DockingProposal` fingerprint changes with proposal index and differs from the SF1B candidate-proposal-binding identity. | No real product proposal is materialized. |
| `source_contract_constants` | Current worker contract is `r7-sf1-native-scorer-worker-request/1.0.0`; SF1B context and proposal contracts match stored/source evidence. | No product request body. |
| `required_caller_signatures` | Required caller arguments for the bridge, worker payload builder, target inputs, and candidate inputs; only `receptor_margin_angstrom=4.0` has a bridge default. | No caller inputs were supplied. |
| `bridge_explicit_nondefaults` | Bridge source explicitly passes identity atom mapping, proposal index, target margin, and `"angstrom"` units. | No bridge invocation with real inputs. |
| `key_source_hashes_unchanged` | Wave 14 baseline hashes for the core data-contract source files are unchanged. | Does not cover unrelated entry/runner files changed by other lanes. |

## 5. Stored evidence and Wave 14 immutability

Verified against the read-only Wave 14 directory:

- `README.md`: `f16886db996b386063e971dc64b44d10eca676fddf3ce7d2ca0ce16134d5689e`
- `audit-report.json`: `50c8043bf8f7fb1a1274c5092e2f7e0d9da5d4d8dc529d724a33f41702209f9d`
- `FILE-SHA.tsv`: `8807dcb2ed809e50b4dfb270be330073b926c95a57248f26c2b51dc4014cadbc`
- Stored SF1B re-entry: `ea5ffcbbfd80d858d0208006751f871911210dbd38e0953ca70d12ff11aec70d`

The stored SF1B re-entry has **no** product top-level keys and no product
objects. Its `worker_dry_run` has keys `candidate_ids`, `contract`,
`evaluator_calls`, `request_sha256`, `scorer_called`, `serialized_bytes`, with
`evaluator_calls=0` and `scorer_called=false`; it is a serialization dry run,
not a product worker request.

During Wave 15, unrelated source files changed in other lanes:
`external_real_scorer_entry.py` and `external_scoring_runner.py`. Both are
recorded in the report's `wave14_report_regeneration.changed_source_files_vs_wave14`.
The Wave 14 classification, remaining IDs, and closure definitions are
unchanged. The core data-contract source hashes checked by the tool are
unchanged.

The Wave 15 report also binds the current shared execution-control sources and
Wave 15 tests in `source_hashes` so later drift is visible without rewriting
Wave 14 evidence. These pins are observations only and do not approve the
execution-control changes or SF-1C:

| File | SHA-256 |
| --- | --- |
| `betelgeuze_engine_v2/docking/external_real_scorer_entry.py` | `dfa8661956ddde6b59a278e484216f6cdbbfe744fc3d54946efe0f5f1000ad3a` |
| `betelgeuze_engine_v2/docking/external_scoring_runner.py` | `49f48bfea6ef176a868290aa546a0820fba9d7b20f36d5f21aabadc5016517a0` |
| `betelgeuze_engine_v2/docking/external_real_scorer_adapter.py` | `9c9fa62cd0dcae113a3a4ef7c4fff717c2943ef7072ba1d82d1013d94dfb98e9` |
| `tests/unit/test_r7_wave15_execution_controls.py` | `a48070ec0e29a6325b65fff9f0184cff0c702f5303afb61d94015b1f377165cd` |
| `tests/unit/test_r7_wave15_independent_qa.py` | `9a5faaf54149b717a5852798d82dc0fca0439cd3d6c9a6476430e1dc827e5a55` |
| `tests/unit/test_r7_wave15_data_contract.py` | `dc3102a7fed4311fd5c0cc24688547c60914e706213744480d8de56f8d0a57de` |

`tests/unit/test_r7_wave15_data_contract.py` checks that the committed report
equals a fresh generation and that each recorded hash matches the current file.
Any pinned-file change requires regenerating the report and manifest.

## 6. Documentation discrepancy reported to MAIN

`docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md` lines 13 and 67 describe the
SF1B proposal identity as "46-character". Current source
`candidate_proposal_identities()` emits a 64-hex SHA-256, and stored SF1B
identities are `[candidate_id, 64-hex-sha256]` pairs. This is a documentation
inconsistency only; no shared file was edited in Wave 15. Minimal proposed
change: correct the two lines to describe a 64-hex SHA-256 identity. Do not
reinterpret stored identities or change source behavior.

No shared product source change is required to close the remaining findings.
They require real caller authority/scorer/pocket/charge scientific inputs and
an integration lane that stores product artifacts; neither is in Wave 15's
scope.

## 7. Scientific boundary and no-real-execution statement

Wave 15 Agent A performed **no** real scoring, no SP-1C execution, no docking,
no CASF evaluation, no native-extension or molecular computation, no
contribution-interface/network operation, and no worker invocation. No real
product bridge object was built. The only checks are synthetic
contract/digest transformations and read-only audits of source and stored
evidence.

This work does not approve SF-1C. SF-1B approval status remains HOLD. Real
pocket geometry, native runtime/scorer identity, charge model/science
validation, and product integration remain limitations unless separately
proven by an authorized execution lane.

## 8. Reproduction

```bash
python3 tools/r7/audit_sf1b_sf1c_data_contract_wave15.py
python3 -m pytest -q tests/unit/test_r7_wave15_data_contract.py
python3 -m pytest -q tests/unit/test_r7_sf1b_sf1c_product_bridge.py
```

The audit prints `rows=116 checks=13/13 resolved_in_wave15=0 remaining=10`
and exits 0 when all checks pass. The report and matrix are regenerated from
read-only inputs; no real molecular data is opened.
