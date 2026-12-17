# R7-1B 대응 규칙 확정 (정적 계약)

> **LEGACY_DIAGNOSTIC** — 지표(Kabsch)·유일성 결함으로 R7-1B REV2에서 대체됨. 정정은 `docs/r7/R7-1B-REV2-CONTRACT.md` 참조. 평가 모집단으로 사용 금지.

상태: **CONTRACT_FINAL (static)** — R7-1A-3B 행에 대한 자격 규칙을 확정하고 적용했다.
분자·좌표·점수는 다루지 않았다.

## 1. 권한과 입력

| 항목 | 값 |
| --- | --- |
| 권한 | 사용자 "승인"(R7-1A-3B 결과 검토 후 R7-1B 착수) |
| 입력 | `r7-evidence/r7-1a3b/run/run-r7-1a3b-frame-001.rows.tsv` (370행, SHA `b977018e…510d5`) |
| 계약 | `r7-1b-selection-rules/1.0.0` |
| 산출 | `r7-evidence/r7-1b/{eligibility.rows.tsv, summary.json, summary.md}` |

## 2. 규칙

| 우선순위 | 조건 | 자격 | 이유 |
| --- | --- | --- | --- |
| 1 | role=ligand_alias (상태 무관) | `EXCLUDED_REFERENCE_ALIAS` | 후보가 아니라 결정 리간드 참조본 |
| 2 | status=FORMAT_MISMATCH | `EXCLUDED_FORMAT_MISMATCH` | 파일 형식 불일치 |
| 3 | status=NOT_RUN | `EXCLUDED_NOT_RUN` | 예산/무결성으로 미평가 |
| 4 | status=AMBIGUOUS 또는 ligand_status=AMBIGUOUS | `EXCLUDED_LIGAND_IDENTITY_AMBIGUOUS` | 동일 리간드 잔기 복사본이 둘 이상 |
| 5 | frame_status=FRAME_INCONSISTENT | `EXCLUDED_FRAME_INCONSISTENT` | 결정 잔기 대비 ≥ 3.0 Å |
| 6 | frame_status=MAPPING_AMBIGUOUS | `SENSITIVITY_MAPPING_AMBIGUOUS` | 원자 대응 불일치(2위 0.25 Å 이내) |
| 7 | status=PASS, role=numbered_candidate | **`PRIMARY`** | frame 준수(≤3.0 Å)·대응 유일 |
| 8 | 그 밖 | `EXCLUDED_NO_EVIDENCE` | 규칙 미정의 상태 |

임계는 `ligand_residue_correspondence.frame_status`와 동일하다(≤1.0 Å consistent,
1.0–3.0 Å marginal, >3.0 Å inconsistent). `PRIMARY`는 marginal을 포함하되 `marginal`
플래그로 구분한다.

### 명시적 결정 3건

1. **4ivc(73행)는 기본 집합에서 제외한다.** A1201/B1201 두 HETATM 복사본이 모두
   frame-consistent(0.0000 Å)라 좌표만으로 체인을 고를 수 없다. 복사본 선택은
   새 권한(체인 지정)이 필요한 결정이므로, 이 계약은 선택하지 않고 `EXCLUDED_`
   `LIGAND_IDENTITY_AMBIGUOUS`로 남긴다.
2. **MAPPING_AMBIGUOUS(24행)는 sensitivity 집합으로 분리한다.** 원자 대응이 유일하지
   않은 후보의 RMSD는 잠재적으로 다른 원자 대응을 비교하므로 기본 채점 근거로 쓰지
   않는다.
3. **FRAME_INCONSISTENT(22행)는 제외한다.** 후보 pose가 결정 잔기와 3 Å 이상 떨어져
   "동일 포즈" 가정을 지지할 수 없다.

## 3. 결과 (370행)

| 자격 | 행 수 |
| --- | ---: |
| **PRIMARY** (marginal 123 포함) | **243** |
| SENSITIVITY_MAPPING_AMBIGUOUS | 24 |
| EXCLUDED_LIGAND_IDENTITY_AMBIGUOUS | 71 |
| EXCLUDED_FRAME_INCONSISTENT | 22 |
| EXCLUDED_REFERENCE_ALIAS | 10 |
| 합 | **370** |

### 표적별

| target | PRIMARY | sensitivity | excluded | 비고 |
| --- | ---: | ---: | ---: | --- |
| 1gpk | 64 | 0 | 2 | alias 2 |
| 2xb8 | 59 | 10 | 2 | excluded = alias 2 |
| 3b27 | 69 | 2 | 2 | excluded = alias 2 |
| 3uo4 | 51 | 12 | 24 | excluded = 22 frame + alias 2 |
| 4ivc | 0 | 0 | 73 | 전부 리간드 정체성 모호 |

- PRIMARY 243행 중 123행은 frame-marginal(>1.0 Å)이다. 즉 "PRIMARY"는
  "좌표 대응이 유일하고 3 Å 이내"라는 의미이며, 원자 수준 일치를 뜻하지 않는다.
- 고유 mapping SHA는 353개, PRIMARY 243행은 서로 다른 pose에 대응한다.

## 4. R7-1C에 대한 함의

- 채점 비교의 **기본 모집단은 243행**(1gpk 64, 2xb8 59, 3b27 69, 3uo4 51)이고,
  필요 시 sensitivity로 +24행을 병기할 수 있다.
- **4ivc는 기본 모집단에서 0행**이다. R7-1C에서 4ivc를 다루려면 (a) 표적에서 제외,
  (b) 복사본 선택 권한과 규칙을 새로 승인하는 것 중 하나가 필요하다.
- 이 계약은 점수·RMSD·성능을 주장하지 않는다. 모집단 정의일 뿐이다.

## 5. 재현

```
python3.10 tools/r7/derive_selection_rules.py \
  --rows r7-evidence/r7-1a3b/run/run-r7-1a3b-frame-001.rows.tsv \
  --out-dir r7-evidence/r7-1b
```

테스트: `pytest tests/unit/test_r7_1b_selection_rules.py -q` → 11 passed
(`r7-evidence/r7-1b/tests.log`).

## 6. 증거

| 파일 | 내용 |
| --- | --- |
| `r7-evidence/r7-1b/eligibility.rows.tsv` | 370행 자격·이유·marginal 플래그 |
| `r7-evidence/r7-1b/summary.json` | 집계 + 입력 SHA |
| `r7-evidence/r7-1b/summary.md` | 요약 |
| `betelgeuze_engine_v2/docking/r7_selection_rules.py` | 규칙 구현 |
| `tools/r7/derive_selection_rules.py` | 적용 도구 |
| `tests/unit/test_r7_1b_selection_rules.py` | 규칙/실데이터 회계 테스트 |
