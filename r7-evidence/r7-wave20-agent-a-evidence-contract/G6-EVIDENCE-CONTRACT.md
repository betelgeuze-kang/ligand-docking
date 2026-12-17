# Wave 20 G6 — External evidence schema & finding-specific verification contract

Status: **contract implemented and synthetic-fixture verified only**. No real external evidence
manifest exists at `r7-evidence/r7-sf1c-wave20-external-evidence/manifest.json`; the verifier
returns a structured missing result and never creates that path.

## 1. Scope

- Applies to externally collected **pre-approval** evidence for the 9 open Wave 18/19 SF1B→SF1C
  data-contract findings.
- The verifier validates shape, hashes, finding-specific class coverage, scope bindings, approval
  status/validity, and exact set equality of scopes. It does **not** approve execution, establish
  scientific truth, produce runtime observations, or close a finding.
- Wave 20 evidence must have `verification_phase == "PRE_APPROVAL"`. `POST_EXECUTION` evidence is
  rejected for this wave; post-execution evidence is outside G6.
- Pre/post-approval separation (optional, backward compatible): `verify_external_evidence` accepts
  keyword-only `deferred_finding_ids: Sequence[str] = ()`. The default `()` keeps the 9-finding
  behavior. When non-empty, every deferred ID must be a known open finding ID, supplied as a string
  and without duplicates; those findings are excluded from required pre-approval specs and expected
  manifest evidence, and a manifest item/evidence entry for a deferred finding is rejected as extra
  / not-pre-approval evidence. Unknown, duplicate, non-string, or non-sequence deferred IDs fail
  closed (structured result, `met=False`, no partial filtering). `PRODUCT-INTEGRATION-001` is the
  canonical deferral: its closure criteria require an authorized execution run and
  ProductBridgeResult, so it cannot be satisfied by pre-approval G6 evidence. The full 9-finding
  synthetic fixture has 16 required evidence class entries; deferring PRODUCT-INTEGRATION-001
  leaves 8 findings and 14 required entries (its `RUNTIME_REQUIRED` and `AUTHORITY_REQUIRED`
  entries are excluded). Deferral neither closes the finding nor grants execution approval.

## 2. Manifest schema

Schema id: `r7-sf1c-wave20-external-evidence/1.0.0`
`schema_version`: `1.0.0`

Top-level keys (required): `schema`, `schema_version`, `evidence_scope`, `generated_by`, `items`.

- `evidence_scope`: `REAL_EXTERNAL_EVIDENCE_ONLY` for the real path, or `SYNTHETIC_TEST_FIXTURE`
  for synthetic fixtures. The manifest must match the caller-supplied `expected_scope`. Synthetic
  evidence cannot be promoted to real scope by changing only the expected argument.
- `generated_by`: non-empty string identifying the evidence producer (role or agent identifier).
- `items`: list; exactly one item per required pre-approval finding ID, no duplicates, no unknown
  IDs. There are 9 open finding IDs from the Wave 18 report / Wave 19 closure criteria by default;
  if the caller defers `deferred_finding_ids`, the required set is the remaining open findings
  (for example 8 when only PRODUCT-INTEGRATION-001 is deferred) and deferred finding evidence is
  rejected.
- Each item has `finding_id`, `approval_scopes`, and `evidence`.
  - `approval_scopes`: list of unique non-empty strings; set must exactly equal that finding's
    `required_approval_scope_set` from `closure-criteria.json`.
  - `evidence`: non-empty list of entries `{evidence_class, path, sha256}`.
    - `evidence_class` set must exactly equal the finding's Wave 18 `required_classes`:
      no missing, extra, or duplicate class in the finding.
    - `path`: safe relative path under the evidence root (no absolute path, no `..` traversal, no
      backslash escape), and unique within/across manifest entries.
    - `sha256`: 64-hex SHA-256; must equal the bytes of the referenced file.

Per-finding required evidence classes:

| finding_id | required_classes |
|---|---|
| CTX-SCHEMA-001 | RUNTIME_REQUIRED, AUTHORITY_REQUIRED, SCIENTIFIC_REQUIRED |
| PROPOSAL-IDENTITY-001 | RUNTIME_REQUIRED |
| LIGAND-TOPOLOGY-001 | RUNTIME_REQUIRED |
| LIGAND-CHARGE-001 | RUNTIME_REQUIRED, SCIENTIFIC_REQUIRED |
| CANDIDATE-POSE-001 | RUNTIME_REQUIRED |
| CANDIDATE-INGESTION-001 | RUNTIME_REQUIRED, AUTHORITY_REQUIRED |
| SCORER-IDENTITY-001 | RUNTIME_REQUIRED, AUTHORITY_REQUIRED |
| WORKER-REQUEST-001 | RUNTIME_REQUIRED, AUTHORITY_REQUIRED |
| PRODUCT-INTEGRATION-001 | RUNTIME_REQUIRED, AUTHORITY_REQUIRED |

(Exact classes are mirrored from the frozen Wave 18 audit report; the table above is descriptive,
and the verifier reads the frozen report rather than trusting the table.)

## 3. Evidence record schema

Schema id: `r7-sf1c-wave20-external-evidence-record/1.0.0`
`schema_version`: `1.0.0`
Contract: `r7-sf1c-wave20-external-evidence-verification/1.0.0`

Required keys: `schema`, `schema_version`, `contract`, `finding_id`, `evidence_class`,
`evidence_scope`, `verification_phase`, `approval_status`, `approval_id`, `approval_scopes`,
`issued_at`, `target_binding`, `verification_result`, `verification_method`, `evidence_origin`,
`validity`.

Rules:
- `finding_id`, `evidence_class`, `evidence_scope` must match the manifest item/entry and expected
  scope.
- `verification_phase`: must be `PRE_APPROVAL`; `POST_EXECUTION` and unknown values are rejected.
- `approval_status`: `APPROVED` is the only passing value; `NOT_APPROVED`, `REVOKED`, `EXPIRED`,
  `UNVERIFIED`, and unknown values are rejected.
- `approval_id`, `verification_method`: non-empty strings.
- `approval_scopes`: same exact unique set as the finding's required approval scope set.
- `issued_at`: timezone-aware ISO-8601 (accepts `Z` or explicit UTC offset); naive values rejected.
- `target_binding`: mapping with exactly-required keys `target_id` (string), `candidate_ids`
  (ordered list), `input_identity` (mapping); canonically equal to caller-supplied
  `expected_binding`. Mapping key order is not significant; candidate order is significant.
- `verification_result`: `PASS` is the only passing value; `FAIL`, `UNVERIFIED`, unknown rejected.
- `evidence_origin`: `REAL_EXTERNAL` for real scope, `SYNTHETIC_TEST_FIXTURE` for synthetic scope;
  mismatch is rejected.
- `validity`: mapping with `not_before`, `expires_at` (timezone-aware ISO-8601) and strict boolean
  `revoked`. Requirement: `not_before <= now <= expires_at` and `revoked is false`. Expired,
  not-yet-valid, inverted windows, non-bool `revoked`, and true `revoked` are rejected.
- `now_utc`, if passed, must be timezone-aware; otherwise the verifier uses current UTC.

## 4. Verification semantics and results

`verify_external_evidence(evidence_root, manifest_path, *, data_contract, closure_criteria,
expected_scope, expected_binding, now_utc=None, deferred_finding_ids=())` returns a dictionary
containing: `met`, `status`, `hash_verified`, `semantic_verified`, `sha256`, `evidence_scope`,
`items`, `missing_items`, `errors`, `checks`, `required_finding_ids`, `deferred_finding_ids`, and
`deferred_items`.

- Missing manifest path: exactly structured `met=False`,
  `status="MISSING_REAL_EXTERNAL_EVIDENCE"`, false hash/semantic flags, `sha256=None`,
  `evidence_scope=None`, empty `items`/`checks`, a `missing_items` summary for all required
  pre-approval findings (9 by default; 8 when PRODUCT-INTEGRATION-001 is deferred), and the
  separation fields `required_finding_ids`, `deferred_finding_ids`, `deferred_items` for valid
  deferrals. Deferred validation errors are returned in `errors` (and still fail closed). It never
  raises for absence and never creates the manifest or its parent.
- Present manifest:
  - `status="EXTERNAL_EVIDENCE_VALID"` only when `met=True`.
  - `met` requires hash verification, semantic verification, and all required pre-approval
    findings covered (9 by default, or 8 with a valid PRODUCT-INTEGRATION-001 deferral).
  - Hash validity and semantic validity are independent: matching SHA-256 does not short-circuit
    semantic checks; semantic validity does not bypass SHA mismatches.
  - `checks` reports per-check pass/error lists; `errors` is the union of semantic and hash error
    codes. `missing_items` list each finding not covered by manifest + valid record.
- Rejections include wrong schema/version/contract, missing required fields, duplicate/unknown/
  missing findings, extra/missing/duplicate classes, duplicate paths, unsafe/absolute paths,
  missing files, malformed or mismatching SHA-256, wrong scope/origin, non-approved status,
  non-pass result, wrong phase, malformed/naive times, invalid validity, revoked records,
  target binding mismatches, evidence for a deferred finding in a pre-approval manifest, and
  invalid deferred ID arguments.
- Deferred IDs and items: `deferred_finding_ids` must be a non-string Sequence of unique non-empty
  known open finding IDs. Errors include `deferred_finding_ids_not_sequence`,
  `deferred_finding_id_not_string:<index>`, `deferred_finding_id_duplicate:<id>`, and
  `deferred_finding_id_unknown:<id>`. On any invalid deferred input, all open findings remain
  required, `deferred_items=[]`, and the result is `EXTERNAL_EVIDENCE_INVALID` (or missing status
  with the same validation errors when the manifest is absent). On valid deferral, each
  `deferred_items` entry has `finding_id`, `kind`, `primary_class`, `required_classes`,
  `required_approval_scope`, `reason` (closure criteria `reason` or `remaining_gap` when available),
  and `basis` (closure criteria `basis`, `closure_criteria`, or `required_evidence` when available).

## 5. Boundary

This contract and verifier are **not** an execution approval, authority grant, runtime observation,
scientific validation, or finding closure. Deferring a finding from PRE_APPROVAL G6 evidence is
likewise neither closure nor an approval/execution grant; deferred findings remain open and must
be satisfied through their closure criteria and separate authorization. Real external evidence
must be produced by the responsible owners under the Wave 19 criteria. The verifier only checks
the G6 pre-approval evidence contract. Cumulative evaluator calls remain 104; no
scorer/native/CASF/docking/worker/molecular/evaluator execution occurred in this wave.
