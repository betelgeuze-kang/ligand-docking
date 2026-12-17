> **SUPERSEDED by R7-1B-REV3-CONTRACT.md (fail-closed uniqueness).**
>
# R7-1B REV2 — 대응 지표·유일성 계약 보정 (정적)

상태: **REV2 계약 확정** — R7-1B v1.0 결과는 `LEGACY_DIAGNOSTIC`으로 보존하고,
평가 모집단은 새 계약(`r7-1b2-*`)으로 재산출할 때까지 **미확정**이다.

## 1. 심의 지적과 정정

| 지적 | 정정 |
| --- | --- |
| P0-1 Kabsch RMSD를 frame 지표로 사용 | `aligned_conformer_rmsd`(형태), `docking_rmsd_to_reference`(동일 좌표계 변위), `reference_frame_status`(공유 좌표계 증거)를 **분리**. 자격 판정에는 frame 지표를 **사용하지 않는다**. |
| P0-1 22행 FRAME_INCONSISTENT 제외 | 제외 규칙 **폐기**. offset은 진단 플래그(`FRAME_OFFSET_DIAGNOSTIC`)로만 기록한다. decoy 제거는 평가 편향이다. |
| P0-2 단일 교환 기반 second-best | 개선 여부와 무관한 **대안 대응 열거**로 교체. 8원자 이하는 전수 열거, 그 이상은 "최적 쌍 하나 금지 + 재해결" 후보 + 정렬 RMSD 최소화. |
| PRIMARY 243 = 서로 다른 pose | **철회**. PRIMARY(구 계약) 243행은 mapping SHA 232개(중복 11행)이고 59행이 PARTIAL_SUBSET이다. mapping SHA는 좌표 고유성이 아니다. |
| 4ivc 0.0000 Å | reference alias 10행(4ivc 2행 포함)의 값이다. 4ivc **번호 후보 71행**의 (구) frame RMSD는 0.0442–1.7057 Å이며 0.0000은 0행이다. |

## 2. 새 계약

| 계약 | 값 |
| --- | --- |
| 대응 지표 | `r7-1b2-correspondence/1.0.0` |
| 자격 규칙 | `r7-1b2-selection-rules/1.1.0` |
| legacy 감사 | `r7-1b2-legacy-audit/1.0.0` |

### 지표 정의

| 필드 | 계산 | 용도 |
| --- | --- | --- |
| `aligned_conformer_rmsd` | 최적 중첩 후 RMSD | 형태 유사성(후보 선택·열거 기준) |
| `docking_rmsd_to_reference` | 대응 후 **중첩 없이** RMSD | 수용체 좌표계 pose 변위 |
| `centroid_offset` | 대응 centroid 거리 | 단순 변위 요약 |
| `reference_frame_status` | 입력 문서화 여부 | 공유 좌표계 증거(미제공 시 `UNVERIFIED`) |

### 유일성 판정

- 최적 대응 = 정렬 RMSD 최소 대응(전수 열거 ≤ 8원자, 그 이상은 금지-쌍 후보).
- second-best = 최적과 **다른** 대응 중 최소 정렬 RMSD(개선 여부 무관).
- `gap = second − best`; `gap < 0.25 Å`이면 `AMBIGUOUS_MAPPING`, 아니면 `UNIQUE_MAPPING`.
- 정렬 RMSD가 낮은 대안이 하나라도 있으면 모호로 기록한다(대안 정렬 RMSD가 최적보다 작을 수 있음 — 금지-쌍 탐색이 이를 포착).

### 자격 규칙 (변경점)

| 조건 | 결과 |
| --- | --- |
| alias 행 | `EXCLUDED_REFERENCE_ALIAS` |
| ligand identity 모호 | `EXCLUDED_LIGAND_IDENTITY_AMBIGUOUS` |
| metric contract 미선언(legacy) | `LEGACY_DIAGNOSTIC` — 평가 모집단 불가 |
| 새 계약 + mapping 모호 | `SENSITIVITY_MAPPING_AMBIGUOUS` |
| 새 계약 + copy 비등가 | `EXCLUDED_COPY_AMBIGUOUS` |
| 새 계약 + copy 등가 | `PRIMARY` + `SYMMETRIC_COPY_EQUIVALENT` |
| 새 계약 + frame offset 크기 | `PRIMARY` + `FRAME_OFFSET_DIAGNOSTIC` (제외 금지) |

## 3. 4ivc 복사본 대응 규칙 (설계)

- 표적이 동일 리간드의 복사본 여러 개를 가질 때, 복사본 간 정렬 RMSD ≤ **0.5 Å**이면
  **상호교환 가능(등가)** 으로 정의한다.
- 후보는 복사본 각각에 대해 대응을 계산하되, 체인을 **선택하지 않는다**. 어느 복사본에
  대응하든 대응 결과가 같으면 `SYMMETRIC_COPY_EQUIVALENT` 플래그로 PRIMARY 허용.
- 복사본끼리 등가가 아니면 `EXCLUDED_COPY_AMBIGUOUS`(체인 지정은 새 권한 필요).
- 4ivc의 alias 2행은 0.0000 Å(자기 복사본 참조)이며 번호 후보와 구분해 기록한다.

## 4. legacy 행에 적용한 결과 (재계산 없음)

| 항목 | 값 |
| --- | --- |
| 전체 행 | 370 |
| PRIMARY | 0 (metric contract 미선언 → 평가 불가) |
| LEGACY_DIAGNOSTIC | 289 |
| EXCLUDED_REFERENCE_ALIAS | 10 |
| EXCLUDED_LIGAND_IDENTITY_AMBIGUOUS | 71 |
| legacy PRIMARY(구 정의) | 243 (고유 mapping 232, 중복 11, PARTIAL 59, SUBSET 184) |
| 4ivc 번호 후보 | 71 (0.0442–1.7057 Å, 정확히 0 = 0) |

**평가 모집단은 미확정**이다. 실제 좌표 재계산은 승인되지 않았다(HOLD).

## 5. 재현

```
python3.10 tools/r7/derive_selection_rules.py \
  --rows r7-evidence/r7-1a3b/run/run-r7-1a3b-frame-001.rows.tsv \
  --out-dir r7-evidence/r7-1b-rev2
```

테스트: `r7-evidence/r7-1b-rev2/tests.log` — 21 passed(규칙 13 + 지표 8).

## 6. 증거

| 파일 | 내용 |
| --- | --- |
| `betelgeuze_engine_v2/docking/r7_correspondence_metrics.py` | 지표·유일성 계약 |
| `betelgeuze_engine_v2/docking/r7_selection_rules.py` | REV2 자격 규칙 + legacy 감사 |
| `tools/r7/derive_selection_rules.py` | 적용 도구 |
| `r7-evidence/r7-1b-rev2/eligibility.rows.tsv` | 370행 자격 |
| `r7-evidence/r7-1b-rev2/summary.json` / `summary.md` | 집계 |
| `r7-evidence/r7-1b-rev2/legacy-audit.json` | 중복·pocket·4ivc 감사 |
| `r7-evidence/r7-1b-rev2/tests.log` | 테스트 로그 |

## 7. HOLD·다음

- HOLD: 실제 입력 재역직렬화, 실제 좌표 재계산, 채점·도킹·최소화, 4ivc 체인 지정.
- 다음 승인 시: 새 계약으로 R7-1A-3B를 **재실행**(새 run id, 새 evidence)해 대응·유일성을
  재산출하고, 그 결과로만 평가 모집단을 확정한다.
