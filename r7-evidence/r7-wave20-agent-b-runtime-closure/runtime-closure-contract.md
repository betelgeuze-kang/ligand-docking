# Wave 20 runtime-closure contract (Agent B)

Status: **IMPLEMENTED_STATIC_CONTRACT_SYNTHETIC_VALIDATED**.

This document defines the read-only, side-effect-free contract implemented in
`tools/r7/sf1c_wave20_runtime_closure_contract.py`. The contract does not import
or execute the product scorer, native extension, worker, bridge, CASF, docking,
or molecular modules. It only reads JSON/bytes, checks SHA-256 links, and
validates field semantics.

## Default paths

- Historical (frozen Wave 19, read-only):
  `r7-evidence/r7-wave19-agent-b-runtime-readiness/runtime-readiness.json`
- Future follow-up verification (must be supplied by MAIN/evidence producer):
  `r7-evidence/r7-sf1c-wave20-runtime-closure/runtime-verification.json`
- Future follow-up closure mapping (must be supplied by MAIN/evidence producer):
  `r7-evidence/r7-sf1c-wave20-runtime-closure/closure-mapping.json`

Agent B did **not** create either default follow-up file or their parent
directory. With no follow-up files, the real-repository result is
`met=false`, `status="MISSING_RUNTIME_CLOSURE_EVIDENCE"`, with all 9 historical
items unclosed. The Wave 19 file is pinned to SHA-256
`c64465bf47d6f5d641153ab4fdd065adbb7f8b961e99ba48575ea5d8c1ef9de4`.

## Historical Wave 19 inventory (exact order)

The follow-up files must cover exactly these 9 IDs, in the historical order:

- `UNCONFIRMED_ITEM`: `UNCONFIRMED-RUNTIME-IDENTITY`,
  `UNCONFIRMED-SCORER-IDENTITY`, `UNCONFIRMED-WORKER`,
  `UNCONFIRMED-PRODUCT-CONTEXT`
- `BLOCKING_ITEM`: `BLOCKER-01`, `BLOCKER-02`, `BLOCKER-03`, `BLOCKER-04`,
  `BLOCKER-05`

The historical validator preserves the frozen Wave 19 blocked state. The
follow-up validator does **not** require future closure records to carry
nonempty `unconfirmed_items`/`blocking_items`; closure is judged per historical
item via the exact 9 IDs above.

## Public API

### `verify_historical_runtime_readiness(evidence_root: Path, path: Path | None = None) -> dict`

Validates the pinned Wave 19 report without modifying it. A path given
explicitly may be absolute or relative to `evidence_root`; default is the
historical path above. It checks the pinned SHA-256, schema, wave, evaluator
count 104, row count 21, summary counts, baseline result, absent SF-1C
execution approval, and exact historical item IDs/order. Missing/invalid input
is returned as structured errors, never raised.

Returned keys: `ok`, `valid`, `status` (`HISTORICAL_RUNTIME_BLOCKED_STATE_PRESERVED`
or `HISTORICAL_RUNTIME_READINESS_INVALID`), `sha256`, `path`, `schema`, `wave`,
`row_count`, `evaluator_cumulative_calls`, `counts`, `unconfirmed_items`,
`blocking_items`, `unconfirmed_item_ids`, `blocking_item_ids`, `all_item_ids`,
`errors`.

### `verify_runtime_closure(evidence_root: Path, *, readiness_path=None, verification_path=None, mapping_path=None, expected_scope: str, expected_binding: Mapping[str, Any], now_utc: datetime | None = None) -> dict`

`expected_scope` must be one of:

- `REAL_EVIDENCE_SCOPE = "REAL_EXTERNAL_EVIDENCE_ONLY"` — item/receipt
  `evidence_origin` must be `"REAL_EXTERNAL"`;
- `SYNTHETIC_EVIDENCE_SCOPE = "SYNTHETIC_TEST_FIXTURE"` — item/receipt
  `evidence_origin` must be `"SYNTHETIC_TEST_FIXTURE"`.

Synthetic evidence is never accepted when `expected_scope` is real.

`expected_binding` is a mapping with:

- `target_id`: nonempty string (`"1gpk"` for the frozen SF-1C target);
- `candidate_ids`: ordered list of strings
  (`["1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231"]`);
- `input_identity`: object mapping digest/name keys to values, supplied by MAIN.

The whole binding is compared by exact canonical JSON equality (sorted object
keys, list order preserved, bool/int distinguished). Every verification item
and receipt must carry an identical `target_binding` object. Extra keys in the
object are part of the exact comparison.

`now_utc` must be timezone-aware. `None` uses current UTC. Validity windows are
inclusive (`not_before <= now_utc <= expires_at`), and `revoked` must be a
strict JSON boolean `false`.

Returned keys:

- `met` (bool): true only when historical validation, hash validation,
  semantic validation, and all 9 item closures pass.
- `status`: `RUNTIME_CLOSURE_VERIFIED`, `RUNTIME_CLOSURE_INVALID`, or
  `MISSING_RUNTIME_CLOSURE_EVIDENCE`.
- `historical_readiness_sha256`: pinned/observed historical digest.
- `hash_verified`: historical unchanged plus both follow-up files readable,
  valid JSON, and all hash links valid: both follow-up `historical_readiness_sha256`
  links; mapping `verification_sha256` == actual verification bytes SHA-256;
  all 9 receipts exist inside `evidence_root` and match verification
  `evidence_sha256`; mapping `verification_evidence_sha256` equals the linked
  receipt digest; exact item sets are present.
- `semantic_verified`: historical, scope/origin, schema/contract/version,
  approval/result, binding, validity, receipt semantics, closure status, and
  exact item-set semantics are valid. A receipt byte hash mismatch alone does
  not make semantics invalid; a semantically invalid receipt with a matching
  resealed hash does not make hash verification invalid.
- `items`: 9 entries in historical order. Each has `item_id`, `item_kind`,
  `closed`, `closure_status`, `verification_result`, `approval_status`,
  `approval_id`, `evidence_path`, `evidence_sha256`, `receipt_hash_verified`,
  `receipt_semantic_verified`, `errors`.
- `missing_items`: unclosed item summaries with `item_id`, `item_kind`,
  `reason`.
- `errors`: deduplicated structured validation errors.
- `checks`: per-link/per-semantic boolean diagnostics, including
  `historical_report_unchanged`, `verification_file_present`,
  `mapping_file_present`, `verification_json_valid`, `mapping_json_valid`,
  `verification_historical_sha_matches`, `mapping_historical_sha_matches`,
  `mapping_verification_sha_matches`, `verification_item_set_valid`,
  `mapping_item_set_valid`, `receipt_hashes_valid`,
  `mapping_receipt_hash_links_valid`, `verification_semantics_valid`,
  `mapping_semantics_valid`, `receipt_semantics_valid`,
  `all_historical_items_closed`, `hash_verified`, `semantic_verified`.
- `closed_item_ids`, `unclosed_item_ids`: deterministic historical-order lists.

For missing follow-up file(s) with otherwise valid historical/config input,
the result is `met=false`,
`status="MISSING_RUNTIME_CLOSURE_EVIDENCE"`, `hash_verified=false`,
`semantic_verified=false`, `errors=[]`, `closed_item_ids=[]`,
`unclosed_item_ids` = all 9 historical IDs, and `missing_items` contains all 9
items. No exception is raised and no file is written.

## Follow-up verification report (`runtime-verification.json`)

Top-level object:

| Field | Requirement |
| --- | --- |
| `schema` | exactly `r7-sf1c-wave20-runtime-verification/1.0.0` |
| `schema_version` (preferred) or `version` | `"1.0.0"`; if `schema_version` is present it is authoritative |
| `wave` | integer `20` |
| `evidence_scope` | must equal `expected_scope` |
| `generated_by` | nonempty string |
| `no_execution_statement` | nonempty string |
| `evaluator_cumulative_calls` | integer `104` |
| `historical_readiness_sha256` | must equal the pinned historical digest |
| `contract` | exactly `r7-sf1c-wave20-runtime-verification-record/1.0.0` |
| `items` | list with exactly one object per historical item ID (no extras, duplicates, or missing IDs) |

Each verification `items[]` object must contain:

- `item_id`, `item_kind` (must match the historical item's kind)
- `verification_contract`: `r7-sf1c-wave20-runtime-verification-record/1.0.0`
- `verification_result`: one of `PASS`, `FAIL`, `UNVERIFIED`; only `PASS`
  closes
- `approval_status`: explicit enum `APPROVED`, `PENDING`, `REJECTED`,
  `NOT_EVALUATED`, `UNVERIFIED`; only `APPROVED` closes
- `approval_id`: nonempty string
- `evidence_scope`, `evidence_origin`: exactly matching `expected_scope` and
  its origin value
- `target_binding`: exact canonical match to `expected_binding`
- `validity`: object with timezone-aware `not_before`, `expires_at`, and strict
  boolean `revoked`; must be valid at `now_utc` and not revoked
- `verification_method`: nonempty string
- `evidence_path`: normalized safe relative path inside `evidence_root` to the
  receipt JSON (no `..`, no backslashes/NUL, no symlink escape)
- `evidence_sha256`: 64 lowercase hex SHA-256 of the receipt bytes

## Receipt JSON (`evidence_path` target)

The receipt is validated independently from the verification item:

- `schema`: exactly `r7-sf1c-wave20-runtime-verification-receipt/1.0.0`
- `schema_version`: exactly `"1.0.0"`
- `item_id`: matches the verification item and historical inventory
- `item_kind`: matches the historical kind
- all semantic fields above (`verification_result`, `approval_status`,
  `approval_id`, `evidence_scope`, `evidence_origin`, `target_binding`,
  `validity`, `verification_method`) must themselves be valid and must equal
  the corresponding verification item fields (canonical equality for objects)
- receipt bytes must echo the verification item's `evidence_sha256` for hash
  verification

## Closure mapping (`closure-mapping.json`)

Top-level object:

| Field | Requirement |
| --- | --- |
| `schema` | exactly `r7-sf1c-wave20-runtime-closure-mapping/1.0.0` |
| `schema_version` (preferred) or `version` | `"1.0.0"`; if `schema_version` is present it is authoritative |
| `wave` | integer `20` |
| `evidence_scope` | must equal `expected_scope` |
| `historical_readiness_sha256` | must equal the pinned historical digest |
| `verification_sha256` | exact SHA-256 of the verification report bytes |
| `contract` | one of the documented supported IDs/versions: `"1.0.0"`, `r7-sf1c-wave20-runtime-closure-mapping/1.0.0`, or `r7-sf1c-wave20-runtime-closure-mapping-contract/1.0.0` |
| `items` | list with exactly one object per historical item ID (no extras, duplicates, or missing IDs) |

Each mapping `items[]` object must contain:

- `item_id`, `item_kind` (matching historical kind)
- `closure_status`: explicit enum `CLOSED`, `OPEN`, `FAIL`, `FAILED`,
  `UNVERIFIED`, `PENDING`; only `CLOSED` closes
- `verification_result`: must equal `"PASS"` and match the verification item
- `closure_basis`: nonempty string
- `verification_evidence_sha256`: 64 lowercase hex digest that must equal the
  verification item's `evidence_sha256` (the linked receipt digest)

## Closure rule

An item is closed only when the global gate passes (semantic headers/item sets,
historical links, and verification file link are valid), the verification item
and receipt are semantically valid, the receipt hash matches, the mapping item
is valid and `CLOSED`, and the mapping receipt digest matches the verification
item digest. `met=true` requires `hash_verified=true`, `semantic_verified=true`,
all 9 historical items closed, and no errors. No artifact in this contract
grants approval or execution authority; the evaluator cumulative count remains
104.

The contract rejects wrong/extra/missing/duplicate items, non-`CLOSED` or
non-`PASS` outcomes, non-`APPROVED` approvals, wrong target/candidate/input
bindings, synthetic-to-real promotion, unsupported schemas/contracts, expired/
revoked/unaware validity windows, invalid JSON/schema/root shapes, unsafe paths,
and historical report mutation.
