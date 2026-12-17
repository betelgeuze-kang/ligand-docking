# R7 SF-1B → SF-1C Static Compatibility Review (Wave 12)

**Status:** COMPLETE — **verdict BLOCKED** (0 scorer calls; read-only review)
**Audit tool:** `tools/r7/audit_sf1b_sf1c_compatibility.py`
**Audit JSON:** `r7-evidence/r7-sf1b-sf1c-compat-w12/audit-report.json`
**Source lock:** hashes of every inspected product/SF-1B file are recorded in the audit JSON
`source_files` and in the evidence `FILE-SHA.tsv`.

## 1. Scope and method

The review answers whether the SF-1B outputs (authenticated common context and candidate
`proposal_identity_sha256` values) are directly usable by the product scoring path:
`external_real_scorer_adapter`, `external_real_scorer_inputs`,
`external_real_scorer_worker`, `external_scoring_context`, `external_pose_adapter`,
`external_candidate_ingestion`, `external_target_context_contract`, and the native
`DockingProposal` fingerprint.

The audit is intentionally static:

- product and SF-1B sources are parsed with `ast`; product modules are **not imported**;
- stored SF-1A artifacts are read as JSON only (the SF-1A run directory is never written);
- no `NativeScorerV1`, scorer, native extension, RDKit model, CASF input, minimization,
  docking, or evaluator is called — the report records `scorer_calls: 0`,
  `native_scorer_calls: 0`, and `product_modules_imported: []`;
- no product, SF-1B, SF-1C, or SF-1A file was modified.

Inputs:

- stored run: `r7-evidence/r7-sf1a-1gpk-001/sf1a-run/`
  (`artifact_manifest.json` SHA-256
  `2156edc7d43b801fba4cbfe3107687801a20bb6223ba38931825fbbce199dbd3`);
- SF-1B modules and CLI: `betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py`,
  `r7_sf1b_prepared_run.py`, `r7_sf1a_artifact_store.py`,
  `tools/r7/run_sf1b_prepared_reentry.py`;
- SF-1B contracts: `docs/r7/R7-SF-1B-PREPARED-CONTEXT-CONTRACT.md`,
  `docs/r7/R7-SF-1B-EXECUTION-REQUEST.md`;
- product scoring path modules listed in Section 2.

## 2. Verdict

| Status | Count |
|---|---:|
| BLOCKER | 11 |
| GAP | 4 |
| PASS | 2 |
| **Total** | **17** |

`summary.sf1c_direct_use_ready` is `false`. SF-1B outputs **cannot** be passed directly to the
product adapter or the native worker, and the SF-1B context **cannot** be rebuilt from the
SF-1B outputs alone without inventing fields.

### Answers to the four review questions

1. **Does `proposal_identity_sha256` equal the product `DockingProposal` fingerprint?**
   **No.** SF-1B's identity is a *preparation-level binding* identity. It includes
   `prep.docking_proposal_fingerprint(bound)` (contract
   `r7-sf1a-docking-proposal-fingerprint/1.0.0`,
   `r7_1gpk_preparation.py:192`, `:1339`, `:1364`) embedded in a 9-key SHA-256. The product
   `DockingProposal` fingerprint (`proposals.py:64`, `:80`, schema
   `betelgeuze.engine_v2_docking_proposal/2.1.0`) is computed by `_proposal_fingerprint` over
   13 keys including pose transforms. The key intersections are **empty**; the SF-1B identity
   lacks `coordinate_fingerprint_sha256`, `seed`, `torsion_angles`, `rotation`, `translation`,
   `proposal_index`, `problem_fingerprint_sha256`, `search_space_fingerprint_sha256`, etc.
   It may only be kept as provenance.

2. **Can the authenticated common context be passed to or rebuilt by the product path without
   re-reading SF-1A files or inventing fields?**
   **No.** The SF-1B `AuthenticatedContext` contract is
   `r7-sf1b-prepared-context/1.1.0` (`r7_sf1b_prepared_context.py:36`); the product requires
   `ExternalScoringContext` contract `r7-sf-external-scoring-context/1.0.0` and schema
   `betelgeuze.r7_sf_external_scoring_context/1.0.0`
   (`external_scoring_context.py:37`, `:43`; worker schema at `:50`). The product field set
   is 14 fields plus `schema_id` in `to_dict`; SF-1B is missing 11 fields and has 10
   SF-1B-only fields. The worker's `_reconstruct_context` constructor kwargs exactly equal the
   14 product fields; its schema and exact round-trip checks reject the SF-1B object
   (`external_real_scorer_worker.py:50`, `:340`, `:348`, `:404`). Rebuilding from SF-1A
   would still require an approved target/context loader and fields not present in SF-1A:
   partial-charge model/digest, product reference binding, scorer identity/config, and
   problem/search-space fingerprints (see `SCORER-IDENTITY-001`). No product scoring module
   references SF-1B (`product_scoring_references_to_sf1b: []`).

3. **Did the external candidate adapter accept SF-1A prepared ligand records, and what identity
   does `candidate_proposal_identities` emit versus what the native scorer needs?**
   **No.** There is no SF-1B/SF-1A → `ExternalPoseInput` converter in product code. The
   external candidate path accepts `ExternalCandidateSource` (posed pickle source) and
   `adapt_external_pose` (`external_candidate_contract.py:48`,
   `external_candidate_ingestion.py:332`, `:482`, `external_pose_adapter.py:591`), requiring
   coordinates, elements, topology digest, partial-charge digest, reference digest, atom
   mapping, context fingerprint, coordinate frame, units, and source receipts. SF-1A
   `r7-sf1a-molecule-artifact/1.0.0` records contain topology/coordinates but no partial
   charges, no atom names, and only a reference `mapping_sha256` (no
   `reference_ligand_sha256`, `reference_residue_sha256`, or `coordinate_frame_id`).
   `candidate_proposal_identities` emits a 9-key preparation-binding SHA-256 (documented in
   `PROPOSAL-IDENTITY-001`), not a product pose/proposal fingerprint; the native scorer needs
   the product `DockingProposal.fingerprint_sha256` built from actual pose coordinates and
   transforms via `adapt_external_pose` (`external_pose_adapter.py:591`,
   `proposals.py:64`).

4. **Area classifications:** see Section 3.

## 3. Findings by area

### PASS

| ID | Area | Evidence / detail |
|---|---|---|
| `SF1A-ARTIFACTS-001` | Stored SF-1A artifacts | Manifest `COMPLETED`, 4/4 candidates complete, required candidates `1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231`; `result.scorer_status=BLOCKED`, `runner_scorer_called=false`; audit JSON read-only. |
| `CANDIDATE-IDENTITY-GRANULARITY-001` | Candidate identity granularity | Per-candidate deterministic identities present and bound in pinned order (`r7_sf1b_prepared_context.py:656`, `:681`, `:693`); usable as provenance only. |

### BLOCKER

| ID | Area | Required finding / evidence |
|---|---|---|
| `CTX-SCHEMA-001` | Authenticated common context schema | SF-1B context keys vs product `ExternalScoringContext` keys differ. Missing: `charge_model`, `ligand_partial_charges_sha256`, `ligand_topology`, `problem_fingerprint_sha256`, `receptor_atom_count`, `reference`, `schema_id`, `scorer_config_sha256`, `scorer_id`, `scorer_version`, `search_space_fingerprint_sha256`. Extra SF-1B keys: `artifact_sha256`, `bound_set_digest_sha256`, `candidate_bindings`, `common_target_sha256`, `ligand_system_sha256`, `receptor_coordinates_sha256`, `receptor_identity_sha256`, `reference_coordinates_sha256`, `reference_identity_sha256`, `reference_sha256`. Evidence: `r7_sf1b_prepared_context.py:36`, `:461`, `:481`; `external_scoring_context.py:37`, `:43`, `:280`; worker `:50`, `:340`, `:348`, `:404`. |
| `PROPOSAL-IDENTITY-001` | Proposal identity | SF-1B 9-key identity vs product `_proposal_fingerprint` 13-key payload; **zero intersection**. SF-1B embeds preparation-level fingerprint contract `r7-sf1a-docking-proposal-fingerprint/1.0.0` (`r7_1gpk_preparation.py:192`, `:1339`, `:1364`), not the product pose fingerprint (`proposals.py:64`, `:80`). Evidence: `r7_sf1b_prepared_context.py:656`, `:681`. |
| `CONTRACT-CONFLICT-001` | SF-1C execution contract | The execution request says SF-1C consumes only the SF-1B result + SF-1A artifacts (`R7-SF-1B-EXECUTION-REQUEST.md:189`), must not recompute/change proposal identities (`:208`), and must use the context/proposal identity unchanged (`:216`). The product path requires a new `ExternalScoringContext` and a product `DockingProposal` fingerprint that SF-1B does not emit (`external_scoring_context.py:280`, `external_pose_adapter.py:591`, `proposals.py:64`). |
| `LIGAND-TOPOLOGY-001` | Ligand topology | SF-1B context has only `ligand_system_sha256` (`r7_sf1b_prepared_context.py:461`, `:656`); product needs `ExternalLigandTopology` with `elements`, `bonds`, `formal_charges`, `system_sha256` (`external_scoring_context.py:280`-`:281`; worker `:260`; serialization `:156`). Stored SF-1A run shares one topology artifact across all 4 candidates, but the product schema digest and fields are not emitted in the context. |
| `LIGAND-CHARGE-001` | Ligand charge binding | SF-1B has no `charge_model` or `ligand_partial_charges_sha256`; SF-1A candidates contain no partial-charge keys (`ligands/1gpk_159/record.json`, `topology.json`), only `formal-charge/1.0.0` metadata. Product candidate preparation requires a partial-charge digest (`external_pose_adapter.py:591`, `external_real_scorer_inputs.py:762`; context `external_scoring_context.py:280`, `:288`). |
| `LIGAND-REFERENCE-001` | Reference ligand binding | SF-1B context has no `reference` binding. SF-1A reference record has `mapping_sha256` (`5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645`) but no product `reference_ligand_sha256`, `reference_residue_sha256`, or `coordinate_frame_id`; the product needs `ExternalReferenceBinding` (`external_scoring_context.py:280`, `:288`; `external_pose_adapter.py:591`; SF-1B `r7_sf1b_prepared_context.py:461`, `:520`). |
| `CANDIDATE-POSE-001` | External candidate pose adapter | SF-1B candidate identity lacks 12 of the 14 `ExternalPoseInput` fields: `atom_mapping`, `context_fingerprint_sha256`, `coordinate_frame_id`, `coordinates`, `elements`, `partial_charges_sha256`, `proposal_index`, `reference_sha256`, `source_kind`, `source_receipt_sha256`, `target_id`, `units` (`external_pose_adapter.py:591`, `:248`; `external_candidate_ingestion.py:332`; `external_real_scorer_inputs.py:762`). |
| `CANDIDATE-INGESTION-001` | External candidate ingestion | Product ingestion is built around `ExternalCandidateSource` (posed source) and `adapt_external_pose` (`external_candidate_contract.py:48`; `external_candidate_ingestion.py:482`, `:332`); no SF-1A prepared-ligand ingestion adapter exists. SF-1A records have contract `r7-sf1a-molecule-artifact/1.0.0`, no partial charges. |
| `SCORER-IDENTITY-001` | Scorer identity / authority binding | SF-1B context has no scorer fields. Missing: `scorer_id`, `scorer_version`, `scorer_config_sha256`, `problem_fingerprint_sha256`, `search_space_fingerprint_sha256` (`r7_sf1b_prepared_context.py:461`; `external_scoring_context.py:280`; inputs `external_real_scorer_inputs.py:663`, `:762`; adapter `:272`; target contract `external_target_context_contract.py:240`). These cannot be fabricated. |
| `WORKER-REQUEST-001` | Native worker request | SF-1B dry-run contract is `r7-sf1b-native-worker-request/1.0.0` (`r7_sf1b_prepared_run.py:20`, payload at `:45`, `:60`) vs product `r7-sf1-native-scorer-worker-request/1.0.0` (worker `:38`). Missing keys: `authority_input_receipt_sha256`, `backend_options`, `backend_receipt`, `backend_receipt_sha256`, `config_fingerprint_sha256`, `context_fingerprint_sha256`, `external_proposal`, `proposal_fingerprint_sha256`, `scorer_backend`, `scorer_config`, `scorer_context_fingerprint_sha256`, `scorer_pin`, `target`. Product target requires `receptor_system`, `ligand_system`, `pocket`, model indices, and margin (`worker:260`, `:294`). Extra SF-1B keys: `bound_set_digest_sha256`, `candidates`, `evaluator_calls`, `scorer_called`. |
| `PRODUCT-WORKER-BUG-001` | Product native worker path | Pre-existing product defect found statically: `_run_worker` compares `canonical_system_sha256(ligand) != context.ligand_system_sha256` (`external_real_scorer_worker.py:1304`), but `ExternalScoringContext` has no `ligand_system_sha256` field (`external_scoring_context.py:280`-`:284`). The correct authority-based comparison exists at `:661` (`authority.ligand_system_sha256`). The worker/reconstruction path relevant to context binding is at `:1088`. Not executed (0 scorer calls). |

### GAP

| ID | Area | Required finding / evidence |
|---|---|---|
| `DOC-CONTRACT-001` | SF-1B contract documentation | `R7-SF-1B-PREPARED-CONTEXT-CONTRACT.md:15` states context contract `1.0.0` while code `r7_sf1b_prepared_context.py:36` and the execution request (`R7-SF-1B-EXECUTION-REQUEST.md:162`) use `1.1.0`. Document line `:79` calls the preparation fingerprint a "DockingProposal fingerprint"; it is not the product `DockingProposal` fingerprint (`r7_1gpk_preparation.py:1339`; `proposals.py:64`). |
| `RECEPTOR-DIGEST-001` | Receptor context digest | Product requires `receptor_system_sha256` as the canonical reconstructed receptor system digest (`external_scoring_context.py:280`; worker `:1088`, `:617`; serialization `:156`). SF-1B has both `receptor_identity_sha256` and `receptor_system_sha256` (`r7_sf1b_prepared_context.py:461`, `:520`), but an approved adapter must map/verify the correct field; this is not a pass-through without re-verification. |
| `CANDIDATE-SCOPE-001` | Target/candidate context scope | SF-1B common context has one shared ligand system for the target; all 4 stored candidates share topology artifact/digest and charge digest. A product context is per-target with a single `ligand_topology`, and the registry is keyed only by target_id (`external_scoring_context.py:511`). Future candidates with differing topology/charge could not be represented without a contract revision. |
| `PRODUCT-INTEGRATION-001` | Product integration surface | No product scoring module mentions SF-1B; no approved SF-1A/SF-1B → `TargetContextInputs` / `PreparedTargetScoringInputs` loader exists (`external_target_context_contract.py:240`, `external_real_scorer_inputs.py:762`, `external_real_scorer_adapter.py:272`). Product modules scanned: `external_scoring_context.py`, `external_pose_adapter.py`, `external_candidate_ingestion.py`, `external_candidate_contract.py`, `external_target_context_contract.py`, `external_real_scorer_inputs.py`, `external_real_scorer_worker.py`, `external_real_scorer_adapter.py`. |

## 4. Field-level comparison

### 4.1 Common context

Product `ExternalScoringContext` fields (14) + `schema_id` in `to_dict`:

`target_id`, `receptor_system_sha256`, `receptor_atom_count`, `ligand_topology`,
`ligand_partial_charges_sha256`, `charge_model`, `reference`,
`pocket_definition_sha256`, `scorer_id`, `scorer_version`, `scorer_config_sha256`,
`problem_fingerprint_sha256`, `search_space_fingerprint_sha256`, `contract`, and
`schema_id = "betelgeuze.r7_sf_external_scoring_context/1.0.0"`.

SF-1B `AuthenticatedContext` fields (14):

`contract`, `target_id`, `receptor_system_sha256`, `receptor_coordinates_sha256`,
`pocket_definition_sha256`, `reference_sha256`, `common_target_sha256`,
`bound_set_digest_sha256`, `candidate_bindings`, `receptor_identity_sha256`,
`ligand_system_sha256`, `reference_coordinates_sha256`, `reference_identity_sha256`,
`artifact_sha256`.

Missing from SF-1B: the 11 fields listed in `CTX-SCHEMA-001`. The product worker constructor
requires exactly the 14 product kwargs (audit confirms `worker_constructor_kwargs_missing: []`,
`worker_constructor_kwargs_extra: []`), so the SF-1B object cannot be passed through.

Nested schemas:

- Product `ExternalLigandTopology`: `elements`, `bonds`, `formal_charges`, `system_sha256`.
  SF-1B context has none of these; SF-1A `topology.json` has element/charge/bond data but
  its digest scheme is a preparation digest, not the product topology `system_sha256`.
- Product `ExternalReferenceBinding`: `reference_ligand_sha256`,
  `reference_residue_sha256`, `mapping_sha256`, `coordinate_frame_id`. SF-1A has only
  `mapping_sha256` (plus a `coordinate_frame` provenance string, not `coordinate_frame_id`).

### 4.2 Candidate / proposal identity

SF-1B `candidate_proposal_identities` emits, per candidate:

`contract`, `candidate_id`, `docking_proposal_fingerprint_sha256`,
`authenticated_context_sha256`, `topology_sha256`, `charge_sha256`,
`prepared_ligand_sha256`, `atom_count`, `heavy_atom_count` (9 keys).

Product `_proposal_fingerprint` payload (13 keys):

`schema_id`, `proposal_index`, `seed`, `problem_fingerprint_sha256`,
`search_space_fingerprint_sha256`, `coordinate_fingerprint_sha256`,
`parent_proposal_fingerprint_sha256`, `refiner_id`, `refiner_version`,
`refinement_receipt_sha256`, `torsion_angles`, `rotation`, `translation`.

The intersection is empty. SF-1B's embedded `docking_proposal_fingerprint_sha256` uses
`r7-sf1a-docking-proposal-fingerprint/1.0.0` (preparation-level bound-set fingerprint) and
must not be reported as the product proposal fingerprint.

### 4.3 Worker request

Product worker request (contract `r7-sf1-native-scorer-worker-request/1.0.0`) top-level keys:

`contract`, `target_id`, `context`, `context_fingerprint_sha256`,
`scorer_context_fingerprint_sha256`, `authority_input_receipt_sha256`,
`config_fingerprint_sha256`, `proposal_fingerprint_sha256`, `backend_receipt_sha256`,
`scorer_pin`, `scorer_config`, `scorer_backend`, `backend_options`, `backend_receipt`,
`external_proposal`, `target`.

SF-1B dry-run payload (contract `r7-sf1b-native-worker-request/1.0.0`) keys:

`contract`, `target_id`, `context`, `candidates`, `bound_set_digest_sha256`,
`scorer_called`, `evaluator_calls`.

SF-1B is missing 13 product keys, including `target` and `external_proposal`; its target has
none of the product target fields (`receptor_system`, `ligand_system`, `pocket`,
`receptor_model_index`, `ligand_model_index`, `receptor_margin_angstrom`).

## 5. Stored SF-1A artifact observations

- `artifact_manifest.json`: `COMPLETED`, all 4 required candidates present, no failed
  candidates. `result.json`: `scorer_status=BLOCKED`, `scorer_called=false`,
  evaluator calls 0.
- All 4 candidates share one topology artifact and one topology digest; all share the same
  charge digest (`formal-charge/1.0.0`). No candidate record/topology file contains
  partial-charge keys or atom-name keys.
- Reference record: product binding incomplete — only `mapping_sha256` is present;
  `reference_ligand_sha256`, `reference_residue_sha256`, and `coordinate_frame_id` are
  absent.
- Receptor record: contains preparation receptor digests; whether a given SF-1B field equal
  the product canonical system digest must be checked in an approved adapter
  (`RECEPTOR-DIGEST-001`), not assumed.

## 6. Required fixes list for a future approved wave

These are **not** authorized in Wave 12 and were not applied. Each item is tied to an audit
finding ID.

### P0 — contract and schema decisions (must precede any SF-1C scoring)

1. **`CONTRACT-CONFLICT-001`** — Amend `docs/r7/R7-SF-1B-EXECUTION-REQUEST.md` in a future
   approved wave to explicitly authorize a product-context/proposal adapter (or revise the
   SF-1B artifact contract to emit native product artifacts). Preserve SF-1B identities as
   provenance. Do not silently rebuild or rename fields under the current contract.
2. **`CTX-SCHEMA-001`** — Add an explicit adapter that emits the exact
   `ExternalScoringContext` schema (including `schema_id`), or revise the SF-1B contract.
   Passing `AuthenticatedContext` unchanged is rejected by
   `external_real_scorer_worker._reconstruct_context` (schema check and exact round-trip).
3. **`DOC-CONTRACT-001`** — Update `R7-SF-1B-PREPARED-CONTEXT-CONTRACT.md` to version
   `1.1.0` and rename/clarify the preparation fingerprint as a preparation-level proposal
   binding fingerprint, explicitly not the product `DockingProposal` fingerprint.

### P0 — required product-context adapter

4. **`LIGAND-TOPOLOGY-001`** — An approved SF-1B→SF-1C adapter must re-read SF-1A
   `topology.json` and emit product `ExternalLigandTopology` (`elements`, `bonds`,
   `formal_charges`, `system_sha256` computed with the product schema digest). The SF-1B
   context alone is insufficient.
5. **`LIGAND-CHARGE-001`** — Obtain an approved partial-charge model (or formally pin the
   existing charge model in the product contract), store/compute
   `ligand_partial_charges_sha256`, and emit the approved product fields. This is not
   derivable from SF-1B outputs or the current SF-1A records.
6. **`LIGAND-REFERENCE-001`** — Construct `ExternalReferenceBinding` from SF-1A reference
   ligand/residue/mapping artifacts using the product reference digest scheme and
   `coordinate_frame_id`; do not pass SF-1B reference digests or the SF-1A
   `coordinate_frame` string through as the product binding. If the mapping digest scheme
   is declared authoritative, pin that contract explicitly.
7. **`RECEPTOR-DIGEST-001`** — Map product `receptor_system_sha256` from the verified SF-1B
   receptor identity (documented as preparation provenance for
   `receptor_system_sha256`), and re-verify the digest against the reconstructed receptor
   before scoring.
8. **`SCORER-IDENTITY-001`** — Supply the scorer pin/config and construct
   `TargetContextInputs` (including scorer identity, problem/search-space fingerprints) from
   an approved target loader. Never fabricate these values.
9. **`PRODUCT-INTEGRATION-001`** — Add an approved loader/adapter that emits product
   `TargetContextInputs`/`PreparedTargetScoringInputs`/`ExternalScoringContext` from
   SF-1A/SF-1B artifacts with explicit digest and authority checks; update the SF-1B/SF-1C
   contracts to allow the required re-reading/rebuilding.
10. **`CANDIDATE-SCOPE-001`** — Explicitly project the common ligand topology/charge/
    reference binding to one product per-target context and verify every candidate pose
    input binds to that context. If future candidates differ in topology/charges, revise the
    target-only registry contract in an approved wave.

### P0 — candidate pose conversion

11. **`PROPOSAL-IDENTITY-001`** — Do not equate or recompute SF-1B identities as product
    proposal fingerprints. Build the product `ExternalPoseInput` and `DockingProposal` from
    actual pose coordinates/transforms via `adapt_external_pose`, then use
    `DockingProposal.fingerprint_sha256`; retain SF-1B identity separately as provenance.
12. **`CANDIDATE-POSE-001`** — SF-1C needs an approved candidate converter that reads SF-1A
    prepared coordinates/topology (not only SF-1B digests), constructs a valid
    `ExternalPoseInput` bound to the product context, then calls `adapt_external_pose`.
    Do not pass SF-1B candidate bindings directly to the external adapter.
13. **`CANDIDATE-INGESTION-001`** — Add an SF-1A→`ExternalPoseInput` adapter (with explicit
    topology/charge/reference/atom-mapping binding checks) or restrict SF-1C to a source kind
    whose contract is satisfied. The current product ingestion path only handles
    `ExternalCandidateSource`.

### P0 — worker request and product bug

14. **`WORKER-REQUEST-001`** — Replace the SF-1B dry-run payload with the actual product
    request builder: build `external_proposal` from `adapt_external_pose`, include the
    product context/scorer pin/config/backend receipt and a complete target object
    (`receptor_system`, `ligand_system`, `pocket`, model indices, margin). The SF-1B dry-run
    request cannot be submitted to the native worker.
15. **`PRODUCT-WORKER-BUG-001`** — In an approved product-code wave, fix the worker's ligand
    identity check at `external_real_scorer_worker.py:1304` to use the intended existing
    authority/context field (the authority-based comparison at `:661` is the reference
    pattern) and add a regression test. This audit did not execute the worker or any scorer.

## 7. Reproducibility

```bash
python3 tools/r7/audit_sf1b_sf1c_compatibility.py \
  --repo-root . \
  --sf1a-run r7-evidence/r7-sf1a-1gpk-001/sf1a-run \
  --json-out r7-evidence/r7-sf1b-sf1c-compat-w12/audit-report.json

python3 -m pytest tests/unit/test_r7_sf1b_sf1c_compat_w12.py -q
python3 -m ruff check tools/r7/audit_sf1b_sf1c_compatibility.py \
  tests/unit/test_r7_sf1b_sf1c_compat_w12.py
python3 tools/r7/validate_r7_evidence.py \
  --manifest r7-evidence/r7-sf1b-sf1c-compat-w12/FILE-SHA.tsv
```

No scorer, native extension, RDKit model, CASF payload, minimization, docking, or evaluator
call is performed by any command above. The SF-1A run directory is read-only and covered by
the audit snapshot and manifest.
