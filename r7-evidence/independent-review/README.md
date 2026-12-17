# R7 Independent QA Review (Agent C)

Snapshot: 2026-12-15 ~02:02 +09:00, worktree
`/home/betelgeuze/분자동역학/.worktrees/r6`.

Scope: independent tests and read-only audit tooling only. No product source,
existing tests, or evidence under `r7-evidence/r7-1a*/r7-1b*/r7-sf-impl/` were
modified. All fixtures are synthetic; no CASF inputs, NativeScorerV1 calls,
docking, minimization, scoring, or production activation were performed.

## Added files

Tests:
- `tests/unit/test_r7_independent_correspondence_contract.py` (32)
- `tests/unit/test_r7_independent_selection_rules.py` (80; includes 8 pocket-gate cases)
- `tests/unit/test_r7_independent_context_integrity.py` (17)
- `tests/unit/test_r7_independent_scoring_input.py` (28)
- `tests/unit/test_r7_independent_scoring_batch.py` (14; batch-seam tests)
- `tests/unit/test_r7_independent_audit_metrics.py` (45)
- `tests/unit/test_r7_independent_audit_rows.py` (37)
- `tests/unit/test_r7_independent_evidence_validator.py` (36)
- `tests/integration/test_r7_independent_failure_accounting.py` (6)

Tools:
- `tools/r7/audit_r7_metrics.py` — `r7-independent-metrics/1.0.0`
- `tools/r7/audit_r7_rows.py` — `r7-independent-rows-audit/1.2.0`
- `tools/r7/validate_r7_evidence.py` — `r7-independent-evidence/1.1.0`

Evidence outputs: this directory (validation/reproduction/row-audit JSON,
synthetic metrics fixtures, `metrics-synthetic.json`, logs).

## Test results (current HEAD snapshot, 2026-12-15 02:02 +09:00)

Independent suite: **295 collected, 295 passed, 0 failed**.

| File | Result |
| --- | --- |
| unit correspondence contract | 32 passed |
| unit selection rules (incl. pocket gate) | 80 passed |
| unit context integrity (incl. F1 guard) | 17 passed |
| unit scoring input integrity | 28 passed |
| unit scoring batch seam | 14 passed |
| unit metrics audit | 45 passed |
| unit rows audit | 37 passed |
| unit evidence validator | 36 passed |
| integration failure accounting | 6 passed |

F1 is now fixed in current HEAD: the correspondence runner fails any pocket
status other than `SUBSET_VERIFIED`, and the selection rules require
`pocket_status == "SUBSET_VERIFIED"` before PRIMARY. The independent F1 guard
passes; new selection-rule cases assert that missing, partial, unknown and
blank pocket statuses are all `EXCLUDED_POCKET_EVIDENCE`. Product source was not
edited by Agent C.

## Audit runs on existing evidence (read-only)

SHA manifest verification (`validate-*.json`), regenerated after the REV6
change:

| Evidence | Checked | OK | HASH_MISMATCH |
| --- | ---: | ---: | ---: |
| r7-1a2 | 82 | 79 | 3 |
| r7-1a3b | 46 | 42 | 4 |
| r7-1b | 8 | 4 | 4 |
| r7-1b-rev2 | 13 | 9 | 4 |
| r7-1b-rev3 | 15 | 10 | 5 |
| r7-1b-rev4 | 27 | 18 | 9 |
| r7-1b5 | 21 | 15 | 6 |
| r7-1b6 | 14 | 8 | 6 |

r7-1b6 mismatches are exactly the files Agent A changed after that manifest
was pinned: `betelgeuze_engine_v2/docking/r7_selection_rules.py`,
`tools/r7/run_coordinate_correspondence.py`,
`tools/r7/verify_rev6_contract.py`, `tests/unit/test_r7_1b6_contract.py`,
`r7-evidence/r7-1b6/verification.json`, and `r7-evidence/r7-1b6/verification.md`.
Those bundles need re-pinning by their owner after the round freezes.

Reproduction of stored summaries/eligibility rows (`reproduce-*.json`):
- r7-1b: eligibility 2940 mismatches, summary 31 mismatches
- r7-1b-rev2: eligibility 801 mismatches, summary 9 mismatches
- r7-1b-rev3: eligibility MATCH, summary 4 mismatches
- r7-1b-rev4: eligibility MATCH, summary 3 mismatches
- r7-1b5: eligibility MATCH, summary 3 mismatches

Row audits (`rows-*.json`): PASS (0 violations) for r7-1b6 verification rows,
r7-1b5, r7-1b, r7-1b-rev3 and r7-1b-rev4 eligibility rows. r7-1b-rev2
eligibility rows could not be audited: legacy schema lacks
`correspondence_status` (strict audit error recorded in `logs/`).

Synthetic metrics audit (`metrics-synthetic.json`, exit 0, `audit_ok: true`):
Top-1 = Top-5 = 2/3; RMSD n=6, min 0.8, mean 2.2333, median 2.0, max 4.0;
pairwise inversion pairs=4, inversions=1, rate=0.25, Top-1 change rate=1/3;
denominator aggregate attempted=6, scored=5, failed=1, ineligible=0,
not_attempted=0, total=6, consistent=true.

## Findings

**F1 (High, now RESOLVED by Agent A REV6; regression guard retained)**
Previously a partially matched receptor pocket was promoted to a `PASS`
correspondence row and could become `PRIMARY`. Current HEAD blocks this:
- `tools/r7/run_coordinate_correspondence.py:370-373` fails every pocket status
  other than `SUBSET_VERIFIED`.
- `betelgeuze_engine_v2/docking/r7_selection_rules.py:362-377` excludes rows
  whose `pocket_status` is not `SUBSET_VERIFIED` with
  `EXCLUDED_POCKET_EVIDENCE`.
- Guard tests:
  `tests/unit/test_r7_independent_context_integrity.py::test_finding_f1_partial_receptor_subset_must_not_be_primary`,
  plus
  `tests/unit/test_r7_independent_selection_rules.py::test_primary_requires_verified_pocket_evidence`
  (missing, partial, unknown, blank, lowercase) and
  `::test_partial_pocket_is_excluded_even_with_valid_mapping_and_frame`.

**F2 (Medium, stale evidence pins)**
All eight historical/new `FILE-SHA.tsv` manifests no longer verify against
current product files (table above). For r7-1b6 the drift is exactly Agent A's
REV6 edit set. The audit reports this fail-closed as HASH_MISMATCH; bundles
must be treated as frozen snapshots or re-pinned by their owner.

**F3 (Medium, reproducibility drift)**
Stored summaries for r7-1b/r7-1b-rev2/r7-1b-rev3/r7-1b-rev4/r7-1b5 do not
reproduce field-for-field under the current rules contract (eligibility rows
match for rev3/rev4/1b5 only). The audit reports these as MISMATCH rather than
silently accepting them.

**F4 (Low, audit limitation)**
`r7-evidence/r7-1b-rev2/eligibility.rows.tsv` predates the correspondence
schema and has no `correspondence_status` column; the strict row audit exits 2
for that table. Other legacy bundles use the current columns.

**F5 (Info, QA tool self-fix, resolved)**
The initial metrics tool counted per-candidate rank displacement instead of
unordered pairwise inversions and used candidate count as the pair denominator.
Fixed to pairwise inversions with `n*(n-1)/2` pairs (single-candidate targets
have 0 pairs), ranks must be a permutation of `1..n`; regression tests added
(cycle, full reversal, single-candidate case). Metrics tests: 45 passed.

**F6 (Info, batch seam verification, no defect found)**
New `tests/unit/test_r7_independent_scoring_batch.py` (14 passed) exercises
Agent B's existing `external_scoring_batch.py` / `successor_score_record.py`
seam with synthetic inputs: candidate context/receptor mixing is rejected
before any scorer call (`POCKET_CONTEXT_MISMATCH`); cross-target candidate
mixing is rejected (`IDENTITY_MISMATCH`); duplicate candidate ids and proposal
indices fail closed; identical successor geometry is accounted twice rather
than silently deduplicated; original-pose rows cannot become successor score
records (`ORIGINAL_SCORE_INHERITANCE`); scorer receipts aliasing search
receipts are rejected (`SCORE_NOT_INDEPENDENT`); failed successor rows map to
their own failure with no score; mixed prep/score/non-finite outcomes preserve
the denominator. No defect was observed in those modules.

## Reproduce

```bash
cd /home/betelgeuze/분자동역학/.worktrees/r6
python3 -m pytest tests/unit/test_r7_independent_*.py \
  tests/integration/test_r7_independent_*.py -q
python3 -m pytest tests/unit/test_r7_independent_scoring_batch.py -q
python3 -m pytest tests/unit/test_r7_independent_context_integrity.py::test_finding_f1_partial_receptor_subset_must_not_be_primary -q
python3 tools/r7/validate_r7_evidence.py \
  --manifest r7-evidence/r7-1b6/FILE-SHA.tsv --root .
python3 tools/r7/audit_r7_rows.py --rows r7-evidence/r7-1b6/verification.rows.tsv \
  --json-out r7-evidence/independent-review/rows-r7-1b6_verification.rows.json
python3 tools/r7/audit_r7_metrics.py \
  --ranks r7-evidence/independent-review/synthetic/ranks.tsv \
  --inversions-original r7-evidence/independent-review/synthetic/ranks.tsv \
  --inversions-successor r7-evidence/independent-review/synthetic/successor.tsv \
  --denominators r7-evidence/independent-review/synthetic/denominators.tsv \
  --denominator r7-evidence/independent-review/synthetic/declared-targets.txt \
  --json-out r7-evidence/independent-review/metrics-synthetic.json
```

## Manifest

`FILE-SHA.tsv` pins the files under this directory using
`sha256<TAB>path` lines (modern two-column header). It excludes itself and the
validation report `validate-independent-review.json` generated after pinning.
Verify with:

```bash
python3 tools/r7/validate_r7_evidence.py \
  --manifest r7-evidence/independent-review/FILE-SHA.tsv --root .
```

## Remaining work once Agent A/B finalize

- Re-run the full independent suite against the final REV6/A+B snapshot.
- F1 guard is passing and must stay fail-closed; re-run it after any further
  selection-rule or runner change.
- Re-verify/re-pin evidence manifests and reproduction summaries generated
  under the final selection/rules contracts (r7-1b6 now has 6 HASH_MISMATCH
  files from Agent A's REV6 edit).
- If Agent B adds a batch runner writing evidence rows (beyond the current
  module seam), add integration coverage for batch row/denominator persistence;
  the current 14 batch-seam tests pass against the present modules.
