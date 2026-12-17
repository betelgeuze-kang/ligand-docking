# R7-SF — external-candidate scoring feasibility (static audit + design)

Status: **static audit and design submitted; no scoring executed**
Contract: `r7-sf-audit/1.1.0` (REV2: corrected verdicts and duplicate evidence)
Evidence: `r7-evidence/r7-sf/audit.json`

This stage asks whether the existing engine scorer can score frozen external
candidates (CASF poses and R7-1B successors) **without** running the engine
search, and what contract that would need. Nothing below was executed against
molecules; every claim cites source lines from the audit.

## 1. Answers to the six review questions

| # | question | verdict | evidence |
| --- | --- | --- | --- |
| 1 | Can the existing scorer accept an external candidate without an engine search? | **API_SUPPORTED / EXTERNAL_PATH_NOT_VERIFIED** | `ChemistryPoseScorerV1.score(proposal)` (`scorer_v1.py:1690`) only needs a `DockingProposal` built from coordinates (`proposals.py:274`, `coordinate_fingerprint_sha256` at `proposals.py:73`); the scorer itself never searches. The benchmark already ranks pre-existing candidates (`public_redocking_benchmark.py:4244`). **However** `scorer_v1.py:1301` verifies the proposal's coordinate shape, torsion arrays, problem fingerprint and search-space fingerprint, and no path converting an external CASF candidate into a contract-valid `DockingProposal` has been verified yet; that conversion contract is designed in §4 but not implemented or tested. |
| 2 | Are a common receptor and per-pose pocket inputs separable? | **PARTIAL** | `build_authenticated_known_pocket_docking_problem(receptor_system, ligand_system, pocket, ...)` (`authority.py:1460`) derives a receptor subset per pocket around the pocket centre (`authority.py:1533`). The receptor *system* is shared and identity-bound, but each distinct pocket needs its own authority; no external-successor path builds that yet. |
| 3 | Can topology / reference / charge identity be kept per target? | **SUPPORTED** | The scorer rejects cross-wired systems via `canonical_system_sha256` (`scorer_v1.py:960`), and the authority binds receptor/ligand/pocket/coordinate-frame identities (`authority.py:760`-`790`). A carrier can record the same digests without rebuilding them per pose. |
| 4 | Can original and successor scores be recorded separately? | **MISSING in the sealed result** | `CandidateEvidenceV1` has a single `score_binary64_hex` (`pipeline.py:1351`) and a `refinement_receipt`; there is no successor-score field. R7-6 already keeps successors `NOT_SCORED`; a successor score must live in a new opt-in carrier, never overwrite the sealed receipt. |
| 5 | Are failure / duplicate / unscored denominators maintained? | **PARTIAL** | Every attempt is a candidate row with `status ∈ {success, failure}` (`pipeline.py:1375`) and `error_code` (`pipeline.py:1356`), so the attempt denominator survives. Byte-identical duplicate groups (7 confirmed groups in `r7-evidence/r7-0/duplicate-groups.sha256.tsv`; earlier 32-group claim was inflated by mixing mapping-digest duplicates and coordinate duplicates, which are separate metrics) and the 4ivc copy set are *not* represented; unscored successors are outside the sealed result entirely. |
| 6 | Can per-target call caps and cost be sized? | **PARTIAL** | Infrastructure caps exist: batch `64` (`scorer_v1.py:74`), receptor bond bound `1_000_000` (`scorer_v1.py:71`); planning numbers come from R7-1B (numbered candidates 1gpk 64, 2xb8 69, 3b27 71, 3uo4 85, 4ivc 71 = 360). Per-target wall-clock needs one timing sample, which is **not authorised**. |

## 2. Fixed evaluation principle

For every target, the **PRIMARY** comparison (original pose vs successor) must use
one common receptor, pocket, ligand reference, charge assignment and scorer
context. Results obtained with a per-candidate pocket or a per-candidate receptor
are a separate diagnostic group and never enter the PRIMARY table. This is the
6YQW context-mixing lesson (pocket/receptor identity drift) fixed in the contract.

## 3. Proposed R7-SF execution contract (design only)

Input carrier (frozen, no reinterpretation):

```
target_id, receptor_system (shared, sha256), ligand_topology_sha256,
reference_sha256, ligand_charges_sha256, pocket_definition (per pose),
candidate_coordinates, candidate_fingerprint_sha256,
source_kind ∈ {ORIGINAL_POSE, SUCCESSOR}
```

Score path per candidate:

1. `build_authenticated_known_pocket_docking_problem(receptor, ligand, pocket)`
   once per pose pocket (receptor carrier reused);
2. `ChemistryPoseScorerV1.score(DockingProposal(...))` — no pipeline, no search;
3. record `score_status ∈ {SCORED, SCORE_FAILED(code), NOT_ELIGIBLE, NOT_ATTEMPTED}`.

Denominators (must be written explicitly):

| bucket | definition |
| --- | --- |
| attempted | candidate rows handed to the scorer |
| scored | `SCORED` |
| failed | `SCORE_FAILED` with code |
| ineligible | R7-1B eligibility not PRIMARY/sensitivity (e.g. copy, legacy) |
| not_attempted | listed but excluded before scoring |

Duplicates (`r7-evidence/r7-0/duplicate-groups.sha256.tsv`) and 4ivc copies stay
separate flags, never silently merged into the scored denominator.

Caps (proposal):

- 1 scorer instantiation per target; batch ≤ 64; 1 score call per candidate; no retry;
- hard stop on the frozen per-target candidate count (360 overall);
- an evaluator-call counter is incremented per `score()` invocation and frozen
  before/after (current cumulative counter: 104).

## 4. External candidate → DockingProposal conversion contract (design)

Goal: feed a frozen external coordinate set to `ChemistryPoseScorerV1.score()`
without running search, while keeping every identity the scorer checks.

Inputs (all frozen, read-only):

| input | binding |
| --- | --- |
| candidate coordinates | per-pose xyz, element order matching the ligand topology |
| ligand topology | `canonical_system_sha256` of the prepared ligand system |
| ligand bond graph / charges | same identity as the topology (no re-derivation per pose) |
| shared receptor system + pocket | target-level authority digest, reused for all poses |
| coordinate reference | target reference frame digest (R7-1B `mapping_sha256` + reference identity) |
| source kind | `ORIGINAL_POSE` or `SUCCESSOR`, with source receipt digest |

Conversion steps (must be explicit and fail-closed):

1. `validate_candidate_identity(candidate)` — element order, heavy-atom count,
   topology digest, coordinate fingerprint; any mismatch → `INVALID_CANDIDATE`.
2. Build the ligand system once per target (topology + charges), attach pose
   coordinates **without** rebuilding bonds or charges.
3. Build/reuse the target pocket authority once (common receptor context);
   per-candidate pocket is rejected for PRIMARY.
4. Construct `DockingProposal` (coordinates, torsion placeholder/array as the
   scorer requires, problem fingerprint, search-space fingerprint) and record
   the construction receipt (digests + contract version).
5. Call `ChemistryPoseScorerV1.score()` exactly once; record `SCORED` or
   `SCORE_FAILED(code)`; never substitute an unvalidated proposal.

Rejection codes (closed set): `INVALID_CANDIDATE`, `IDENTITY_MISMATCH`,
`POCKET_CONTEXT_MISMATCH`, `PROPOSAL_CONTRACT_UNSUPPORTED`,
`SCORE_FAILED_PROPOSAL_VALIDATION`, `NOT_ATTEMPTED`.

This contract is **not implemented** and **not executed**; only its design is
approved for R7-1B REV5 static deliverables.

## 5. What is blocked

- real scoring of any candidate (including successors): **HOLD**;
- rebuilding authorities for the 370 frozen files: **HOLD** (depends on the real
  re-deserialisation decision);
- production activation and commit/merge/push: **HOLD**.

The next approval needed is one synthetic scorer smoke run against a frozen
authority to verify the six answers end-to-end, before any real target is scored.
