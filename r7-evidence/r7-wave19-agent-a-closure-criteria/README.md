# Wave 19 Agent A — SF1B→SF1C 데이터 계약 closure criteria (static / no execution)

## 목적
Wave 18에서 유지된 116행 provenance matrix와 15 findings를 기준으로, 남은 **8 blocker + 1 gap(총 9 items)** 각각의
closure dependency와 종결 조건을 확정한다. 이 산출물은 **criteria/analysis only**이며 실제 제품 object, authority,
runtime observation, scientific validation을 생성하거나 finding을 종결/재분류하지 않는다.

## 결과 요약
- Open items: **9** (8 `BLOCKER` + 1 `GAP`) — 모두 `status: OPEN`
- Wave 18 primary classes: `AUTHORITY_REQUIRED` 5, `RUNTIME_REQUIRED` 3, `SCIENTIFIC_REQUIRED` 1
- Required classes: `RUNTIME_REQUIRED` 9, `AUTHORITY_REQUIRED` 5, `SCIENTIFIC_REQUIRED` 2
- Wave 18 rows (116): `SOURCE_CONVERTER_VERIFIED` 58, `RUNTIME_REQUIRED` 33, `AUTHORITY_REQUIRED` 21, `SCIENTIFIC_REQUIRED` 4
- Wave 19에서 종결/재분류된 item: **0**
- Wave 18에서 보존된 resolved finding 6개(예: `LIGAND-REFERENCE-001`, `CONTRACT-CONFLICT-001`, `PRODUCT-WORKER-BUG-001`,
  `DOC-CONTRACT-001`, `RECEPTOR-DIGEST-001`, `CANDIDATE-SCOPE-001`)는 reopen/변경하지 않는다.
- 현재 저장 증거만으로 software converter가 추가로 종결할 수 있는 항목은 없다. 모든 9 item은 아래의 실제 증거/승인/
  scientific 검증 없이는 `OPEN`을 유지한다.

## 9개 item과 primary/required class
| finding_id | kind | primary class | required classes |
|---|---|---|---|
| CTX-SCHEMA-001 | BLOCKER | AUTHORITY_REQUIRED | RUNTIME_REQUIRED, AUTHORITY_REQUIRED, SCIENTIFIC_REQUIRED |
| PROPOSAL-IDENTITY-001 | BLOCKER | RUNTIME_REQUIRED | RUNTIME_REQUIRED |
| LIGAND-TOPOLOGY-001 | BLOCKER | RUNTIME_REQUIRED | RUNTIME_REQUIRED |
| LIGAND-CHARGE-001 | BLOCKER | SCIENTIFIC_REQUIRED | RUNTIME_REQUIRED, SCIENTIFIC_REQUIRED |
| CANDIDATE-POSE-001 | BLOCKER | RUNTIME_REQUIRED | RUNTIME_REQUIRED |
| CANDIDATE-INGESTION-001 | BLOCKER | AUTHORITY_REQUIRED | RUNTIME_REQUIRED, AUTHORITY_REQUIRED |
| SCORER-IDENTITY-001 | BLOCKER | AUTHORITY_REQUIRED | RUNTIME_REQUIRED, AUTHORITY_REQUIRED |
| WORKER-REQUEST-001 | BLOCKER | AUTHORITY_REQUIRED | RUNTIME_REQUIRED, AUTHORITY_REQUIRED |
| PRODUCT-INTEGRATION-001 | GAP | AUTHORITY_REQUIRED | RUNTIME_REQUIRED, AUTHORITY_REQUIRED |

각 item의 `closure-criteria.json` 항목은 (1) Wave 18 상태와 class, (2) 필요한 실제 증거·승인·검증 종류,
(3) 역할 수준의 validation owner(실명 없음), (4) 객관적 closure/pass criteria, (5) synthetic/static 증거만으로
종결 불가능함, (6) 남은 gap과 next step, (7) 승인 경계를 기록한다.

## 종결 기준의 핵심
- `LIGAND-TOPOLOGY-001`: all-atom topology 구조 자체는 pinned SF1A에서 파생 가능하지만, 제품 `system_sha256`은
  charged ligand system을 요구하며 Gasteiger charge 계산은 승인된 runtime/scientific gate에 속한다. 따라서 static
  converter로는 종결할 수 없다.
- `PROPOSAL-IDENTITY-001`, `CANDIDATE-POSE-001`: product proposal/pose identity는 complete product context
  fingerprint, scorer/identity, charge/topology/runtime evidence에 의존한다. synthetic inequality/read-only matrix만으로
  종결하지 않는다.
- `LIGAND-CHARGE-001`: charge model/description은 scientific validation 대상이며(RDKit Gasteiger 가정 포함),
  저장 SF1A는 formal-charge-only다. scientific validator의 실제 결정 없이 값을 채우지 않는다.
- `CTX-SCHEMA-001`, `CANDIDATE-INGESTION-001`, `SCORER-IDENTITY-001`, `WORKER-REQUEST-001`,
  `PRODUCT-INTEGRATION-001`: scope에 맞는 명시적 authority 승인, caller-supplied scorer identity/backend/receipt,
  authorized runtime materialization이 필요하다. Wave 14–18의 과거 gate snapshot은 현재 승인이 아니며,
  `production=HOLD`, `sf1c_real_scoring=NOT_AUTHORIZED`, `sf1c_execution_authorized=false`,
  cumulative evaluator calls `104`를 그대로 인용한다.

## 구성 파일
- `closure-criteria.json` (schema `r7-wave19-sf1c-closure-criteria/1.0.0`): 9 items, closure criteria, role glossary,
  historical gate snapshot (read-only citation), Wave 18 references.
- `closure-criteria.tsv`: 9-row machine-readable mirror of the JSON items.
- `README.md`: this overview.
- `no-execution-statement.md`: no real execution statement.
- `validation-report.json`: output of `tools/r7/audit_sf1c_wave19_closure_criteria.py`.
- `test-log.txt`: `tests/unit/test_r7_wave19_closure_criteria.py` execution log (static tests only).
- `FILE-SHA.tsv`: SHA-256 manifest of the Wave 19 evidence files.

## Read-only inputs / immutability
Wave 14–18 evidence (README, audit reports, provenance matrices, manifests) is read-only. `Wave18` manifest has 10 entries
and is fully verified; Wave 14–17 evidence entries are verified against their frozen manifests. Wave 19 baseline
`r7-evidence/r7-wave19-baseline/FILE-SHA.tsv` (511 entries) hash is referenced and verified. No shared source, existing
test, Wave 14–18 artifact, external scorer/runner, B/MAIN-owned file, or baseline was modified.

## 검증
```bash
python3 tools/r7/audit_sf1c_wave19_closure_criteria.py
pytest -q tests/unit/test_r7_wave19_closure_criteria.py
```
The validator checks schema, exact 9 IDs/kinds/counts against Wave 18 report and TSV, class/dependency fields,
role-level owners, no closures, TSV mirror, reference hashes, historical snapshots, frozen evidence manifests, and
Wave 19 baseline. Tests use only static reads and synthetic in-memory mutations; no real scorer, native, CASF, docking,
molecular, or evaluator call is made. Cumulative evaluator calls remain 104.
