# R7 SF-1B → SF-1C Product Bridge Amendment

- Contract: `r7-sf1c-product-bridge-amendment/1.0.0`
- Bridge module: `betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py`
- Bridge contract: `r7-sf1c-product-bridge/1.0.0`
- Scope: Wave 13, Agent B deliverable for CONTRACT-CONFLICT-001
- Status: development-only authorization; **does not authorize execution**

## 1. Purpose and authorization

Wave 12's compatibility audit found that the SF-1B prepared-context form is not the
real product-form scoring context.  SF-1B deliberately uses a compact
14-key authenticated context, a 46-character proposal identity, and its own
reference/system digest bindings.  The product scorer and worker instead require:

- an `ExternalScoringContext` with `charge_model`,
  `ligand_partial_charges_sha256`, `ExternalLigandTopology`,
  `ExternalReferenceBinding`, problem/search fingerprints, receptor atom count,
  and pocket binding;
- a product `DockingProposal` fingerprint, not the SF-1B proposal key;
- an `ExternalPoseInput` with the product topology, partial-charge, reference,
  and context fingerprints;
- the pure product worker request envelope from `build_worker_payload`.

This amendment explicitly authorizes a **one-way adapter** at
`betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py`
(CONTRACT-CONFLICT-001).  The adapter may consume a loaded SF-1A run plus
caller-supplied product authority inputs and produce product-form artifacts.
It does **not** relax or replace SF-1B's authenticated context contract; SF-1B
contexts and proposal identities remain valid only inside their own contract.
No SF-1B module, SF-1A artifact, worker, scorer, or readiness gate is modified
by this authorization.

## 2. Authorized inputs and required caller authority

`build_product_bridge(...)` requires an explicit, already-authorized set of
caller inputs.  The bridge refuses to infer or fabricate any of them:

1. A loaded SF-1A run (`LoadedSF1ARun`) whose preparation is complete, whose
   target is `1gpk`, and whose bound candidate set matches its saved ligand
   records.
2. `ProductBridgeAuthority`: target, manifest digest, SF-1A approval ID and
   digest, source-authority ID/digest/receipt/artifact path.  These values are
   checked against the SF-1A run.  This is a **source approval** reference, not
   an SF-1C execution approval.
3. A `ScorerIdentityPin`, `ScorerV1Config`, `ScorerBackendOptions`, and a
   matching `ScorerBackendReceipt` for the product scorer.  The bridge verifies
   their internal identity, receipt projections, and native-pin binding; it
   never synthesizes a scorer identity or calls the scorer.
4. A caller-supplied, approved `PocketDefinition` bound to the product
   coordinate frame and the SF-1A receptor pocket artifact digest.
5. The SF-1A run's own reference molecule/record, used to derive the product
   reference binding.

Missing or inconsistent inputs raise deterministic `ProductBridgeError` codes.
The bridge never starts a worker, imports/loads/executes a scorer or native
extension, or calls scoring/docking.  It reads only the already-loaded SF-1A
artifacts plus the static scorer-pin files required by
`verify_scorer_identity_pin` (scorer source, native-extension bytes, and
`Cargo.lock`); it does not import, load, or execute the native extension.

## 3. Identity and provenance separation

| Concern | SF-1B form | Product form (this bridge) |
| --- | --- | --- |
| Context | 14-key authenticated SF-1B context | `ExternalScoringContext`, rebuilt via `create_external_scoring_context` and structurally preflighted |
| Proposal identity | 46-char SF-1B proposal key | product `DockingProposal.fingerprint_sha256` |
| Reference | SF-1B reference identity digest | `ExternalReferenceBinding` derived from the SF-1A reference record and reference molecule |
| Ligand topology | SF-1B ligand system identity | `ExternalLigandTopology` with structure and system digests |
| Partial charges | not in SF-1B context | explicitly pinned Gasteiger charge model and canonical digest |

SF-1B proposal keys are preserved **only** as audit provenance in
`result.sf1b_provenance` and evidence (`sf1b_proposal_identity_sha256`).  They
are not reused as product proposal fingerprints.  Conversely, the product
proposal fingerprint is the only identity used by product proposals, worker
requests, and the candidate scoring adapter.

The product reference binding uses the documented scheme
`r7-sf1c-reference-binding-v1` with schema IDs:

- `r7-sf1c-reference-ligand/1.0.0`
- `r7-sf1c-reference-residue/1.0.0`
- `r7-sf1c-reference-frame/1.0.0`

The reference ligand digest is computed from the SF-1A reference molecule, its
coordinate-frame record, mapping digest, and target/reference metadata.  It is
not a pass-through of the SF-1B reference digest.  The product coordinate
frame algorithm is `sha256-canonical-json-frame-v1`.  The pocket method is
pinned as `r7-pdbqt-pocket` / `1.0.0`.

## 4. Partial-charge model and scientific limitation

The bridge computes RDKit Gasteiger partial charges with a fixed 12-iteration
protocol and labels the model exactly as:

`rdkit-gasteiger-v1-iterations-12/rdkit-<rdkit-version>`

The charge digest is `sha256` over canonical JSON
(`r7-sf1c-partial-charge-digest/1.0.0`) and is included in both the product
context and every `ExternalPoseInput`.  All candidates in one target must share
the same topology and charge identity; the bridge fails closed otherwise.

**Scientific limitation (must not be overstated):** Gasteiger charges are a
fast heuristic, not a validated docking charge model or a scientifically
validated parameter set.  The charge model and RDKit version are pinned so the
result is reproducible, but the result remains `claim_safe=false` and
`scientifically_validated=false`.  This bridge is not a scientific validation
or a product-potency claim.

## 5. What the bridge emits (blocker closure map)

`build_product_bridge(...)` returns a `ProductBridgeResult` containing:

- product `ExternalScoringContext`, receptor/target ligand systems, topology,
  charge evidence, reference binding, problem/search fingerprints, receptor
  atom count, pocket digest;
- per-candidate `PreparedCandidateScoringInput` (candidate pose input,
  product proposal, adapter identity) and the candidate ingestion adapter path
  `external_real_scorer_inputs.prepare_candidate_scoring_inputs`;
- product `DockingProposal` objects and product proposal fingerprints;
- pure worker request payloads built with `build_worker_payload(...)`, with a
  local pure structural preflight (`preflight_worker_request(...)`) and **no**
  worker or scorer invocation;
- SF-1B provenance mapping for audit;
- blocker/gap evidence keyed by the Wave 12 finding IDs:

| Finding | Bridge evidence |
| --- | --- |
| `CTX-SCHEMA-001` | product context, schema, field set, round-trip check |
| `PROPOSAL-IDENTITY-001` | product proposal fingerprints and SF-1B provenance separation |
| `CONTRACT-CONFLICT-001` | this amendment contract and adapter module binding |
| `LIGAND-TOPOLOGY-001` | `ExternalLigandTopology` from SF-1A ligand structures |
| `LIGAND-CHARGE-001` | pinned Gasteiger model label, canonical charge digest, explicit scientific limitation |
| `LIGAND-REFERENCE-001` | product `ExternalReferenceBinding` with documented schemes |
| `CANDIDATE-POSE-001` | per-candidate `ExternalPoseInput` from SF-1A coordinates/topology |
| `CANDIDATE-INGESTION-001` | adapter path and per-candidate prepared scoring inputs |
| `SCORER-IDENTITY-001` | explicit scorer pin/config/options/receipt binding |
| `WORKER-REQUEST-001` | pure `build_worker_payload` request envelope and preflight |
| `PRODUCT-WORKER-BUG-001` | target ligand/receptor/topology identity checks matching the worker's product contract, without invoking the worker |

Gaps `DOC-CONTRACT-001`, `RECEPTOR-DIGEST-001`, `CANDIDATE-SCOPE-001`, and
`PRODUCT-INTEGRATION-001` are also populated in `result.gap_evidence`.

## 6. Explicit non-authorization

This amendment and the bridge:

- do **not** authorize or perform real docking, real scoring, worker execution,
  native extension loading, or network/file mutation;
- do **not** create, modify, or substitute SF-1C execution approvals, nor merge
  SF-1B approval with SF-1C execution approval; SF-1B approval remains the
  separate source-approval authority referenced above;
- do **not** modify SF-1B contracts, SF-1B evidence, Wave 12 evidence, readiness
  gates, worker code, or scorer code;
- do **not** claim product qualification, scientific validation, or customer
  release readiness.

Any real execution, approval issuance, or production integration requires its
own separately reviewed and approved Wave 13+ artifact and explicit execution
authorization.
