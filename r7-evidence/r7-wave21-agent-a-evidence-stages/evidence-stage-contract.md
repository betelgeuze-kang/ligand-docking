# SF-1C evidence-stage contract (Wave 21)

**Pin:** `r7-wave21-agent-a-evidence-stages` · **Schema:** `r7-sf1c-wave21-evidence-stage-contract/1.0.0` · **Status:** static contract complete; all 8 blockers and the integration gap remain OPEN; production HOLD.

## 1. Purpose and boundary

Wave 19 left 8 blockers / 14 required evidence entries and one integration gap (2 entries). Wave 20's G6 verifier asked for all 8 blockers (14 entries) in the pre-approval manifest, while also requiring an explicit authority approval to construct and store the worker-request body. That creates a circular pre-approval requirement. This contract assigns each evidence requirement to exactly one lifecycle stage, so G6 verification before request generation asks only for evidence that can legitimately exist at that point.

This is a classification and verification contract only. It is not an SF-1C request, an approval, authority evidence, scorer evidence, or a scientific decision. No finding status changes.

Inputs (no invented values):

- Wave 18 data contract: `r7-evidence/r7-wave18-agent-a-data-contract/audit-report.json` — `findings[*].required_classes` determines the per-finding evidence class list.
- Wave 19 closure criteria: `r7-evidence/r7-wave19-agent-a-closure-criteria/closure-criteria.json` — `required_evidence`, `required_approval_scope`, `approval_boundaries`, `closure_criteria`, and `remaining_gap` are copied into the stage report and are the source of the requirement text and closure gates.
- Wave 20 G6 verifier: `tools/r7/sf1c_wave20_g6_evidence_contract.py` — reused unchanged for manifest/record/hash/semantic verification.

The report copies the closure-criteria text, field names, class lists, and gap flags without substituting fixture, synthetic, placeholder, or SF1B values. No runtime values, unit conversions, identities, charges, pocket/scorer receipts, or scientific claims are generated here.

## 2. Stage definitions

| Stage | Meaning | May be required for pre-approval G6? |
| --- | --- | --- |
| `PRE_APPROVAL` | Evidence for the named product artifact or acceptance can exist before the SF-1C worker request is constructed; its own approval scope is an independent product-authority decision (not the request approval itself). | Yes, if the finding/class is in the canonical 7/12 partition. |
| `REQUEST_GENERATION` | Runtime evidence produced as part of generating the SF-1C worker request; it cannot be complete before the request is generated. | No. |
| `POST_REQUEST_APPROVAL` | Authority evidence whose object is the request approval (or whose approval requires the request identity/binding that the approval itself authorizes); requiring it before the request is circular. | No. |
| `POST_EXECUTION` | Runtime/execution evidence that requires an authorized SF-1C run (for example a `ProductBridgeResult`, run receipt, worker/scorer/native output). | No. |

The four stages are mutually exclusive and exhaustive for each `(finding, required_class)` requirement. The stage is a contract decision, not a claim that the evidence exists or is valid.

## 3. Per-requirement classification

`pre-G6` is whether the requirement is in the canonical 12-entry pre-approval manifest. The **gap** finding is outside the 8 blockers/14 requirement scope but is classified so that the full 9-finding, 16-entry Wave 19 inventory is represented.

| Finding | Kind | Required class | Stage | Pre-G6 | Circularity / boundary basis |
| --- | --- | --- | --- | --- | --- |
| CTX-SCHEMA-001 | BLOCKER | RUNTIME_REQUIRED | PRE_APPROVAL | yes | Context build/use authorization and persisted context are present before worker-request construction; scoring/worker execution is not implied. |
| CTX-SCHEMA-001 | BLOCKER | AUTHORITY_REQUIRED | PRE_APPROVAL | yes | Context build/use and caller-scorer acceptance are independent product-authority decisions; separate execution grant is noted but not required for this evidence. |
| CTX-SCHEMA-001 | BLOCKER | SCIENTIFIC_REQUIRED | PRE_APPROVAL | yes | Charge-model/pocket decision is a context prerequisite and is obtainable before a request. |
| PROPOSAL-IDENTITY-001 | BLOCKER | RUNTIME_REQUIRED | PRE_APPROVAL | yes | Proposal identity/fingerprints are derived from pinned inputs before request generation; no scoring is implied. |
| LIGAND-TOPOLOGY-001 | BLOCKER | RUNTIME_REQUIRED | PRE_APPROVAL | yes | Charged ligand topology is a pre-request artifact; its scientific acceptance is a separate dependency. |
| LIGAND-CHARGE-001 | BLOCKER | RUNTIME_REQUIRED | PRE_APPROVAL | yes | Partial charge computation/storage precedes request generation; no scoring call is part of it. |
| LIGAND-CHARGE-001 | BLOCKER | SCIENTIFIC_REQUIRED | PRE_APPROVAL | yes | Scientific decision on the charge method/claim must already exist to populate the upstream artifact; not the request approval. |
| CANDIDATE-POSE-001 | BLOCKER | RUNTIME_REQUIRED | PRE_APPROVAL | yes | Pose input/proposal bridge evidence depends on upstream context/topology/charge but precedes worker-request construction. |
| CANDIDATE-INGESTION-001 | BLOCKER | RUNTIME_REQUIRED | PRE_APPROVAL | yes | Prepared inputs are generated before the request; scorer invocation is separately authorized and not implied. |
| CANDIDATE-INGESTION-001 | BLOCKER | AUTHORITY_REQUIRED | PRE_APPROVAL | yes | Product-authority approval to create/store prepared inputs is not the SF-1C request approval; it covers the prepared-input scope only. |
| SCORER-IDENTITY-001 | BLOCKER | RUNTIME_REQUIRED | PRE_APPROVAL | yes | Authentic scorer identity/config/backend/native evidence must exist to populate the request; identity issuance is independent of request approval. |
| SCORER-IDENTITY-001 | BLOCKER | AUTHORITY_REQUIRED | PRE_APPROVAL | yes | Issuer authorization and product-authority/caller acceptance of the exact scorer pin bind the upstream artifact; they do not authorize execution. |
| WORKER-REQUEST-001 | BLOCKER | RUNTIME_REQUIRED | REQUEST_GENERATION | no | The persisted worker-request body is materialized by request generation; a prerequisite state before request generation is ill-defined. |
| WORKER-REQUEST-001 | BLOCKER | AUTHORITY_REQUIRED | POST_REQUEST_APPROVAL | no | The required approval is explicitly for constructing/storing the product worker-request body; requiring that same approval as a pre-approval prerequisite makes the request authorization circular. It is the request-approval binding. |
| PRODUCT-INTEGRATION-001 | GAP | RUNTIME_REQUIRED | POST_EXECUTION | no | The closure gate requires an authorized run, run receipts, and a persisted `ProductBridgeResult` with child artifacts; that cannot be pre-approval evidence. |
| PRODUCT-INTEGRATION-001 | GAP | AUTHORITY_REQUIRED | POST_REQUEST_APPROVAL | no | The integration/execution authorization is approval for the scoped SF-1C request/run; it is not an already-existing pre-request artifact. Full gap closure requires the runtime evidence as well. |

### Why WORKER-REQUEST-001 is split

Wave 19's `required_approval_scope` says: "Authority approval for creating/storing the product worker-request body ... invocation of the worker or scorer requires a separate explicit execution approval." `required_evidence` item 2 requires the persisted worker-request body. Those two requirements have different temporal preconditions:

1. **Body runtime evidence (`RUNTIME_REQUIRED`) — `REQUEST_GENERATION`:** the body is an output of request generation. It cannot be validated before it is generated.
2. **Construct/store authority (`AUTHORITY_REQUIRED`) — `POST_REQUEST_APPROVAL`:** this approval is the request-approval decision and binds the body. Making it a precondition to checking the pre-approval evidence creates the loop "no request approval without pre-approval evidence; no pre-approval evidence without request approval."

The rest of the upstream evidence (CTX, proposals, topology/charge, poses, ingestion, scorer identity) is input to the request and can be verified beforehand, subject to its own authority and scientific decisions.

### Why PRODUCT-INTEGRATION-001 remains deferred

The gap requires explicit integration/execution authorization, a real authorized run and ledger, a `ProductBridgeResult` and all child artifacts, and independent QA. Its `RUNTIME_REQUIRED` entry is necessarily `POST_EXECUTION`; its `AUTHORITY_REQUIRED` entry is `POST_REQUEST_APPROVAL`. Neither is pre-approval G6 evidence, and classifying it does not close the gap. It remains an open gap after this wave.

## 4. Finding-level inventory (all remain open)

| Finding | Kind | Status | Classes | Evidence entries | Finding stage | Pre-G6 |
| --- | --- | --- | --- | ---: | --- | --- |
| CTX-SCHEMA-001 | BLOCKER | OPEN | R/A/S | 3 | PRE_APPROVAL | true |
| PROPOSAL-IDENTITY-001 | BLOCKER | OPEN | R | 1 | PRE_APPROVAL | true |
| LIGAND-TOPOLOGY-001 | BLOCKER | OPEN | R | 1 | PRE_APPROVAL | true |
| LIGAND-CHARGE-001 | BLOCKER | OPEN | R/S | 2 | PRE_APPROVAL | true |
| CANDIDATE-POSE-001 | BLOCKER | OPEN | R | 1 | PRE_APPROVAL | true |
| CANDIDATE-INGESTION-001 | BLOCKER | OPEN | R/A | 2 | PRE_APPROVAL | true |
| SCORER-IDENTITY-001 | BLOCKER | OPEN | R/A | 2 | PRE_APPROVAL | true |
| WORKER-REQUEST-001 | BLOCKER | OPEN | R/A | 2 | POST_REQUEST_APPROVAL | false |
| PRODUCT-INTEGRATION-001 | GAP | OPEN | R/A | 2 | POST_EXECUTION | false |

R = `RUNTIME_REQUIRED`, A = `AUTHORITY_REQUIRED`, S = `SCIENTIFIC_REQUIRED`.
Totals: 9 findings / 16 entries; 8 blocker findings / 14 blocker entries; 7 blocker findings / 12 pre-approval entries; 2 deferred findings / 4 deferred entries. No evidence entry is missing from the classification.

## 5. Pre-approval G6 evidence contract

Canonical pre-approval evidence IDs (12, exact, ordered as the finding/class order):

1. `CTX-SCHEMA-001::RUNTIME_REQUIRED`
2. `CTX-SCHEMA-001::AUTHORITY_REQUIRED`
3. `CTX-SCHEMA-001::SCIENTIFIC_REQUIRED`
4. `PROPOSAL-IDENTITY-001::RUNTIME_REQUIRED`
5. `LIGAND-TOPOLOGY-001::RUNTIME_REQUIRED`
6. `LIGAND-CHARGE-001::RUNTIME_REQUIRED`
7. `LIGAND-CHARGE-001::SCIENTIFIC_REQUIRED`
8. `CANDIDATE-POSE-001::RUNTIME_REQUIRED`
9. `CANDIDATE-INGESTION-001::RUNTIME_REQUIRED`
10. `CANDIDATE-INGESTION-001::AUTHORITY_REQUIRED`
11. `SCORER-IDENTITY-001::RUNTIME_REQUIRED`
12. `SCORER-IDENTITY-001::AUTHORITY_REQUIRED`

Canonical deferred findings (2 findings / 4 entries), never required as PASS for pre-approval G6:

- `WORKER-REQUEST-001` — `RUNTIME_REQUIRED` (`REQUEST_GENERATION`), `AUTHORITY_REQUIRED` (`POST_REQUEST_APPROVAL`).
- `PRODUCT-INTEGRATION-001` — `RUNTIME_REQUIRED` (`POST_EXECUTION`), `AUTHORITY_REQUIRED` (`POST_REQUEST_APPROVAL`).

If a caller supplies `deferred_finding_ids`, it must be a subset of these canonical deferrals. Unknown finding IDs fail closed with a structured error; deferring a non-deferred finding is rejected. Deferral means "not required at this gate", not "PASS" or "CLOSED". Deferred manifest items, if present, are labelled `DEFERRED_NOT_PASSED` and set `reported_as_pass=false`; a manifest that uses a deferred finding as evidence for PASS fails the semantic checks.

### Manifest and record compatibility

The verifier reuses the Wave 20 G6 schemas and semantics without loosening them:

- `MANIFEST_SCHEMA = r7-sf1c-wave20-external-evidence/1.0.0`
- `RECORD_SCHEMA = r7-sf1c-wave20-external-evidence-record/1.0.0`
- `RECORD_CONTRACT = r7-sf1c-wave20-external-evidence-verification/1.0.0`
- `CONTRACT_VERSION = 1.0.0`
- `REAL_EVIDENCE_SCOPE = REAL_EXTERNAL_EVIDENCE_ONLY`
- `SYNTHETIC_EVIDENCE_SCOPE = SYNTHETIC_TEST_FIXTURE`
- `REQUIRED_PHASE = PRE_APPROVAL`
- `REQUIRED_BINDING_KEYS = ("target_id", "candidate_ids", "input_identity")`

Expected binding must carry exactly the required keys; the Wave 21 synthetic binding and Wave 20 synthetic binding are synthetic-only test values. An empty `deferred_finding_ids` argument means the canonical deferrals; passing both canonical findings is also accepted. Passing the old 8-finding/14-entry expectation necessarily fails because `WORKER-REQUEST-001` is canonical-deferred and the verifier requires exactly 7 pre-approval findings.

Real manifest path: `r7-evidence/r7-sf1c-wave21-external-evidence/manifest.json`. It is **absent** in this workspace. `validate_real_manifest` fails closed with `met=false`, `status="MISSING_REAL_EXTERNAL_EVIDENCE"`, and all 12 required evidence IDs missing. No synthetic manifest is written to that path.

## 6. Verification levels (do not collapse)

| Level | Reported by this contract? | What it means here |
| --- | --- | --- |
| `HASH_VERIFIED` | Yes (Wave 20 verifier) | Declared file SHA-256 values match on-disk evidence files. |
| `SEMANTIC_VERIFIED` | Yes (Wave 20 verifier) | Manifest/record schema, scopes, class/finding coverage, binding, phase, and closure-criteria consistency checks pass. |
| `AUTHORITY_VERIFIED` | No | Would require an independent authenticity check of the issuer/authority, signatures, and scope. Schema conformance and file hashes cannot establish this; no authority is invented here. |
| `SCIENTIFICALLY_VALIDATED` | No | Would require the documented scientific decision and validation for the exact claim, method/version, and scope. No charge-model or pocket/scorer validation is performed or claimed. |

Synthetic fixture success only means the contract is internally testable and hash/semantically consistent under synthetic scope. It cannot satisfy Wave 19 closure criteria, which explicitly exclude synthetic/static evidence and require authentic authority/scientific/runtime artifacts.

## 7. API surface

```python
build_stage_classification(data_contract, closure_criteria) -> dict
stage_classification_lookup(report=None) -> dict
verify_external_evidence(
    evidence_root,
    manifest_path,
    *,
    data_contract,
    closure_criteria,
    expected_scope,
    expected_binding,
    now_utc=None,
    deferred_finding_ids=(),
) -> dict
verify_pre_approval_external_evidence(...)  # alias
build_synthetic_fixture(
    root,
    *,
    data_contract,
    closure_criteria,
    expected_binding,
    now_utc=None,
    deferred_finding_ids=(),
) -> dict
build_validation_report() -> dict
verify_baseline_entries(path=WAVE21_BASELINE_PATH) -> dict
```

Verifier result fields include `met`, `status`, `finding_stage` (the gate stage, `PRE_APPROVAL`), `pre_approval_g6_required`, `stage_classification`, `required_finding_ids`, `required_evidence_ids`, `deferred_finding_ids`, `deferred_evidence_ids`, `deferred_items`, `manifest_items`, `hash_verified`, `semantic_verified`, and `verification_levels`. `verification_levels` is a boolean map for the four levels; `verification_level_descriptions` carries their definitions. `authority_verified` and `scientifically_validated` are always `None` here, and the authority/scientific map entries are always `false`. Exact keys are in the tool's return object and validation report.

`stage_classification_lookup` returns the lookup view: `pre_approval_evidence_ids`, `pre_approval_finding_ids`, `deferred_evidence_ids`, `deferred_finding_ids`, `evidence_stages`, `finding_stages`, and `pre_approval_g6_required`.

## 8. Fail-closed behaviour

- Missing real manifest: `met=false`, status `MISSING_REAL_EXTERNAL_EVIDENCE`, required evidence listed missing; no PASS.
- Missing/invalid input records: structured errors, `met=false`; exceptions are not used for expected manifest failures.
- Caller deferral outside canonical: structured error (`ExternalEvidenceOrDeferralError`), no library import; `verify_external_evidence` catches it and returns fail-closed metadata.
- Legacy 8/14 partition with WORKER required: `EXTERNAL_EVIDENCE_PRE_APPROVAL_PARTITION_MISMATCH` and per-finding errors.
- Deferred evidence offered as PASS: semantic error and no PASS status.
- Direct authority/scientific claim: not supported; levels remain unverified.
- The tool has no write mode for a real evidence root; `--write` writes only the two reports in this evidence directory.

## 9. Per-finding input source, missing/unverified items, and closure gate

The complete required-evidence and closure-gate text is copied verbatim from the Wave 19 closure criteria into `evidence-stage-report.json` under each finding (`required_evidence`, `required_approval_scope`, `approval_boundaries`, `closure_criteria`, `remaining_gap`). The machine-readable one-row-per-requirement equivalent is `provenance-matrix.tsv` (16 rows), generated by the tool's `--write` path; it carries the stage, `pre_approval_g6_required` flag, source path/SHA-256, the finding-level required-evidence/approval-scope fields (the closure criteria do not map one-to-one to classes), the closure-gate text, rationale, and the current missing/unverified statement. Summary for traceability:

| Finding | Input source | Required product field/artifact (Wave 19) | Missing / unverified here | Closure gate (short) |
| --- | --- | --- | --- | --- |
| CTX-SCHEMA-001 | Pinned SF-1A/SF-1B inputs + approved context authority/scientific decision | `ExternalScoringContext` (and `TargetContextInputs`) with real fields, scorer pin/config/backend receipt, charge-model and pocket decision traceability, run/authority receipts | No real authority record, persisted context, authentic scorer receipt, scientific decision, or receipts. Only Wave 18 field mapping exists. | Real authority record for context build/use; complete persisted context with real values and no placeholders; authentic scorer/scientific traceability; independent audit. |
| PROPOSAL-IDENTITY-001 | Pinned SF-1A candidate arrays + approved context | `DockingProposal`/`ExternalProposal` per scoped candidate with product identities, problem/search/context/comparison fingerprints, digests, mapping/reference fields, receipts | No product proposal objects or authorized bridge run; identities not recomputed against real product context. | Upstream evidence present; complete persisted proposals; fingerprints recompute and are demonstrably not SF-1B copies; coverage + audit. |
| LIGAND-TOPOLOGY-001 | Pinned SF-1A ligand sources + charge decision | `ExternalLigandTopology` per candidate with real elements/bonds/formal charges, schema/contract, structure hash, charged-system `system_sha256`, run receipt | No charged product topology or runtime charge-model evidence. | Charged topologies exist; method traceable to scientific/authority decision; hashes recompute; coverage/audit. |
| LIGAND-CHARGE-001 | Pinned SF-1A ligands + documented scientific decision | `ChargeModelEvidence`, actual partial charges/digests, context `ligand_partial_charges_sha256`/`charge_model`, honest validation flags, receipts | No scientific validation decision; no computed charges, charge evidence, or digests. | Real scientific decision for method/version/claim; actual charges for all scoped ligands; digests/flags recompute; traceability/audit. |
| CANDIDATE-POSE-001 | Pinned SF-1A coordinates + context/topology/charge | `ExternalPoseInput`/`ExternalProposal` per candidate with real identity, context/topology/charge/reference fields, mapping/coordinate evidence, receipts | No persisted product pose/proposal objects or upstream real dependencies. | Upstream evidence present; complete pose/proposal objects; identity/hash recomputation and atom mapping verified; coverage/audit. |
| CANDIDATE-INGESTION-001 | Approved candidate/target scope + authentic scorer evidence + upstream artifacts | `PreparedCandidateScoringInput` and `PreparedTargetScoringInputs` per candidate with real links, fingerprints, scorer binding, receipts | No product authority approval, authentic scorer binding, prepared input objects, or authorized runtime. | Explicit approval + authentic scorer binding; upstream evidence; complete prepared inputs; recomputable hashes; audit; no scoring claim. |
| SCORER-IDENTITY-001 | Accountable scorer issuer + product authority/caller | ScorerIdentityPin (id/version/module/qualname/source digest/config digest/context fingerprint/backend id-version-options/native pin), acceptance record, authentic backend/native receipts, linkage receipts | No authentic issuer evidence, acceptance record, or native receipt; no fixtures substituted. | Authentic issuer evidence; authority/caller acceptance; consistency and digest recomputation; independent audit; no execution implied. |
| WORKER-REQUEST-001 | Persisted upstream context/proposal/scorer + request approval | Complete worker-request body under `r7-sf1-native-scorer-worker-request/1.0.0`, authority input receipt, run receipts, contract/digest audit | No request approval, persisted request body, or authorized materialization; runtime entry classified REQUEST_GENERATION, authority entry POST_REQUEST_APPROVAL. | Real construct/store approval; upstream evidence resolved; complete persisted body/hashes; audit; invocation explicitly not implied. |
| PRODUCT-INTEGRATION-001 | Authorized SF-1C run + all upstream product artifacts + authority | Product integration/execution authorization, run receipt/ledger, `ProductBridgeResult` and all child artifacts, results if permitted, independent QA | No SF-1C authorization or execution, no result/child artifacts or receipts; gap remains open. | Specific real authorization; executed run within scope; complete artifacts and closed dependencies; receipts/hashes/audit; gap can change only in a later wave. |

## 10. Integration and limitation

- MAIN-owned `tools/r7/sf1c_wave21_request_lifecycle.py` and shared product modules were not edited. The lifecycle call to this module must use the 7/12 partition; calls that expect the old 8/14 partition fail closed as described above.
- This contract does not assert approval issuer authenticity, scientific validity, or real execution. Those require accountable authorities and independent audit outside Agent A's change scope.
- If the accountable authority defines "request approval" differently, the Worker split must be revisited and the contract updated explicitly; it must not be silently reinterpreted at verification time. Current evidence text is explicit that the approval is for constructing/storing the request body, which is this contract's basis for `POST_REQUEST_APPROVAL`.
- `PRODUCT-INTEGRATION-001` remains a gap, not a closed blocker. The before/after open count is 8 blockers + 1 gap unchanged.
- All synthetic tests use temporary directories. No real files are written outside this agent's four allowed paths.

## 11. Provenance

- Wave 18 data contract: `r7-evidence/r7-wave18-agent-a-data-contract/audit-report.json` (sha256 `28a0a1b12c49128d724a6b6c466749ca6fddb8dc68919576d0bd108eba92a1c6`).
- Wave 19 closure criteria: `r7-evidence/r7-wave19-agent-a-closure-criteria/closure-criteria.json` (sha256 `ee7868e25408c5bf39eb3288dac8ff58b3cc27930910b290b4591a989a5793db`).
- Wave 20 G6 verifier: `tools/r7/sf1c_wave20_g6_evidence_contract.py` (sha256 `654aff32957fe088999f917e7d5fb2dd8476652e3378c2b8ad0ad1df6b06c29c`), manifest schema `r7-sf1c-wave20-external-evidence/1.0.0`.
- Wave 21 baseline: `r7-evidence/r7-wave21-baseline/FILE-SHA.tsv` (511 entries; sha256 `14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd`); all 511 entries match the current tree.
- `provenance-matrix.tsv`: 16 rows (one per Wave 19 finding/class requirement), generated from the frozen inputs and the report fields above; it adds no requirement, authority, runtime value, or scientific decision of its own.
- Wave 20 evidence contract and Wave 20/21 integration reports were read-only context; no edits were made. Wave 21 concurrent outputs are owned by their respective agents.
