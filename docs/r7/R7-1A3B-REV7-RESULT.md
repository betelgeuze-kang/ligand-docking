# R7-1A-3B REV7 실행 결과 — frozen-input coordinate correspondence (단일 승인 실행)

- 승인: `APPROVED_FOR_R7_1A3B_REV7_EXECUTION_01`
- run-id: `r7-1a3b-rev7-001` (정확히 1회 실행, 재시도/백필 0)
- 작업 트리: `/home/betelgeuze/분자동역학/.worktrees/r6` (커밋/머지/푸시 없음, production default 변경 없음)
- 입력: frozen manifest 370 파일, 대상 `1gpk`/`2xb8`/`3b27`/`3uo4`/`4ivc`, numbered candidates 360, budget 900 s, 30 s/file, deserialization 최대 1회/file
- 계약: `r7-1b7-run/3.1.0`, `r7-1b7-correspondence/1.0.0`, `r7-1b7-selection-rules/1.0.0`, `r7-1b6-frame-evidence/1.0.0`, `r7-1a3b-correspondence/1.0.0`
- 최종 상태: **exit 2 / `COMPLETED_WITH_FAILURES`** — 설계상 예상된 종료(4ivc copy ambiguity 73 행 + 2xb8 FAILED 70 행). 재실행/보완하지 않음.

## 1. 승인 바인딩 검증 (sha256 전체 일치)

실행 전 8개 파일 전부 일치. 불일치 없음.

| 파일 | 기대 prefix/full | 실제 sha256 | 일치 |
| --- | --- | --- | --- |
| `docs/r7/R7-1A3B-REV7-EXECUTION-REQUEST.md` | `eb790140d39df5fc` | `eb790140d39df5fce0caeb319e1d87dceca01b4b527ae50032052560121bd2ad` | yes |
| `tools/r7/run_coordinate_correspondence.py` | `55484341b634704b` | `55484341b634704b42ddd535dea558af8e7a041dab5e332060d953fc8e35b852` | yes |
| `tools/r7/derive_selection_rules.py` | `24d0564f9c3b73cc` | `24d0564f9c3b73cccf7972124ccf85693ec62ad4ef3bf5be67cb3351a0c1cb8b` | yes |
| `betelgeuze_engine_v2/docking/r7_correspondence_contract.py` | `a0d220546108de0e` | `a0d220546108de0e2f3836e45c7c793d2fdb7927de649b4fa0a8e441b71b69dc` | yes |
| `betelgeuze_engine_v2/docking/r7_selection_rules.py` | `ef2a48f3cd316324` | `ef2a48f3cd3163243a0df874ad762f9f146d512a2417efc2fffa33ea08b4e4fb` | yes |
| `r7-evidence/r7-1b7-exec/FILE-SHA.tsv` | `f7c0ccc6b49d2c98` | `f7c0ccc6b49d2c98cdcc1e3bba998a027309ebd608b2198fc2b190e85a4c29cd` | yes |
| `docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv` | `182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c` | `182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c` | yes |
| `r7-evidence/r7-1a3b/complex-freeze.json` | `a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30` | `a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30` | yes |

## 2. 실행 명령과 종료 코드

| 단계 | 명령(요약) | 종료 코드 | 상태 | wall/elapsed |
| --- | --- | ---: | --- | --- |
| Preflight-only (claim 없음) | `python3 tools/r7/run_coordinate_correspondence.py --manifest docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv --data-dir /home/betelgeuze/분자동역학/data/public_benchmarks/pdbbind_casf_pose_affinity/data_5_sdf --complex-freeze r7-evidence/r7-1a3b/complex-freeze.json --out-dir r7-evidence/r7-1a3b-rev7 --user-site /home/betelgeuze/.local/lib/python3.10/site-packages --preflight-only` | 0 | `PREFLIGHT_OK` | 1.76 s |
| 승인 실행 1회 | 위와 동일 + `--run-id r7-1a3b-rev7-001 --budget-seconds 900` | **2** | **`COMPLETED_WITH_FAILURES`** | wall 64.43 s / elapsed 62.708 s |
| 파생 검증 | `python3 tools/r7/derive_selection_rules.py --rows r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.rows.tsv --out-dir r7-evidence/r7-1a3b-rev7/selection --mode real --result-json r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.json` | **0** | `OK` | — |
| 대상 테스트 | `python3 -m pytest tests/unit/test_r7_1b7_control.py tests/unit/test_r7_1b7_contract.py -q` | **0** | `100 passed in 2.94s` | — |

- Preflight-only 후에도 `run-*.claim` 파일이 없음을 확인한 뒤 실행했고, 실행 시 claim 파일이 생성되었다. 실행 전 기존 run 산출물은 없었다.
- 실행 stdout 요약: `{"run_id": "r7-1a3b-rev7-001", "status": "COMPLETED_WITH_FAILURES", "total_rows": 370, "pass": 227, "ambiguous": 73, "failed": 70, "format_mismatch": 0, "not_run": 0, "elapsed_seconds": 62.708}`
- 파생 stdout: `{"denominator": {"accounted_rows": 370, "ok": true, "total_rows": 370, "unaccounted_rows": 0, ...}, "primary": 135, "status": "OK"}`; `summary.json`에서 `denominator.ok = true`, `runner_record.ok = true`, `runner_record.status = COMPLETED_WITH_FAILURES`, `runner_record.total_rows = 370`.
- 파생은 `mismatch.json` 없이 exit 0이었다(상세는 8절 open issue 참조).

## 3. 대상별 집계

정의:
- **Original**: manifest의 numbered candidate 수. **Unique**: 그 numbered candidate의 sha256 bytes 고유 수(2xb8 등 중복 없음; 3uo4만 2개 중복 쌍으로 85→83).
- **Primary**: eligibility `PRIMARY`. **Sensitivity**: `SENSITIVITY_MAPPING_AMBIGUOUS`. **Unverified**: `UNIQUENESS_UNVERIFIED` + `COPY_EQUIVALENCE_UNVERIFIED`. **Excluded**: `EXCLUDED_REFERENCE_ALIAS`(target별 alias 2행). **Failed**: row `status == FAILED` (eligibility와 독립인 status 컬럼).

| Target | Original | Unique | Primary | Sensitivity | Unverified | Excluded | Failed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1gpk | 64 | 64 | 64 | 0 | 0 | 2 | 0 |
| 2xb8 | 69 | 69 | 0 | 48 | 21 | 2 | 70 |
| 3b27 | 71 | 71 | 71 | 0 | 0 | 2 | 0 |
| 3uo4 | 85 | 83 | 0 | 78 | 7 | 2 | 0 |
| 4ivc | 71 | 71 | 0 | 0 | 71 | 2 | 0 |
| **합계** | **360** | **358** | **135** | **126** | **99** | **10** | **70** |

- Unverified 내역: `UNIQUENESS_UNVERIFIED` 28 (2xb8 21, 3uo4 7) + `COPY_EQUIVALENCE_UNVERIFIED` 71 (4ivc 71).
- Failed 70은 모두 2xb8(68 numbered + 2 alias)이며, 사유는 pocket `PARTIAL_SUBSET`(70행, pocket fraction 0.7467–0.9535)이다. 2xb8의 유일한 PASS 행 `2xb8_776`도 gap 0.166352 Å로 `SENSITIVITY_MAPPING_AMBIGUOUS`다.
- 3uo4 bytes 중복 2쌍은 manifest sha256 기준이며(`85` numbered → `83` unique), 행 자체는 85 numbered + 2 alias = 87행 모두 기록되었다.

### Eligibility 전체 분포 (모든 370행, 합계 370)

| Target | PRIMARY | SENSITIVITY_MAPPING_AMBIGUOUS | UNIQUENESS_UNVERIFIED | COPY_EQUIVALENCE_UNVERIFIED | EXCLUDED_REFERENCE_ALIAS | 합계 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1gpk | 64 | 0 | 0 | 0 | 2 | 66 |
| 2xb8 | 0 | 48 | 21 | 0 | 2 | 71 |
| 3b27 | 71 | 0 | 0 | 0 | 2 | 73 |
| 3uo4 | 0 | 78 | 7 | 0 | 2 | 87 |
| 4ivc | 0 | 0 | 0 | 71 | 2 | 73 |
| **합계** | **135** | **126** | **28** | **71** | **10** | **370** |

### Status 분포

| Target | PASS | FAILED | AMBIGUOUS | 합계 |
| --- | ---: | ---: | ---: | ---: |
| 1gpk | 66 | 0 | 0 | 66 |
| 2xb8 | 1 | 70 | 0 | 71 |
| 3b27 | 73 | 0 | 0 | 73 |
| 3uo4 | 87 | 0 | 0 | 87 |
| 4ivc | 0 | 0 | 73 | 73 |
| **합계** | **227** | **70** | **73** | **370** |

`FORMAT_MISMATCH` 0, `NOT_RUN` 0. Selection flags: `FRAME_OFFSET_DIAGNOSTIC` 249, `MARGINAL_MAPPING_GAP` 126, `UNIQUENESS_EVIDENCE_INVALID` 28.

## 4. 분포/검증 지표

### Graph scope
- `ELEMENT_CONNECTIVITY_PRESERVING`: **370 / 370** (다른 graph scope 값 없음).

### Enumeration/exhaustive
- 기록된 `exhaustive=true`: **370 / 370 (100%)**; budget truncation 0.
- 그러나 row의 `visited`는 connectivity-preserving 유효 매핑 수, `total`은 순열 assignment 수로 기록되어 **`visited == total`은 139 / 370 (37.57%)**뿐이다.
  - `1/1`: 139 (1gpk 66, 3b27 73), `4/8`: 71 (2xb8), `8/32`: 87 (3uo4), `2/4`: 73 (4ivc).
  - `visited == total` 행은 정확히 135 PRIMARY + 4 alias.
- 선택 규칙은 `visited != total`인 UNIQUE_MAPPING 주장을 `UNIQUENESS_UNVERIFIED`로 fail-closed 처리했고, 그 결과 28 numbered 행(2xb8 21, 3uo4 7)이 제외성 미검증이 되었다. eligibility 완화는 하지 않았다.

### Mapping gap (Å, `selection/eligibility.rows.tsv`의 `mapping_gap_angstrom`)
- 값 존재 231 / 빈 값 139 (1gpk·3b27은 0; 2xb8 71, 3uo4 87, 4ivc 73에 존재).
- min 0.000134 · p05 0.011110 · p25 0.056866 · median 0.215455 · mean 0.255778 · p75 0.416287 · p95 0.606551 · max 1.040816.
- Histogram: [0,0.05) 53, [0.05,0.10) 28, [0.10,0.25) 45, [0.25,0.50) 74, [0.50,1.00) 29, ≥1.00 2.
- gap < 0.25: 126 (= `MARGINAL_MAPPING_GAP` 126), gap ≥ 0.25: 105 (UNIQUENESS_UNVERIFIED 28 + 4ivc 71 + alias 6).

### Docking RMSD (`docking_rmsd_to_reference`, Å, 370행)
- min 0.000000 · p05 0.437902 · p25 2.091083 · median 4.686794 · mean 10.131871 · p75 7.207647 · p95 52.810684 · max 53.926032.
- Histogram: [0,0.01) 10, [0.01,0.1) 0, [0.1,0.5) 13, [0.5,1) 32, [1,2) 32, [2,3) 26, [3,5) 87, [5,10) 120, ≥10 50.
- PRIMARY 135행만: min 0.244457 · p05 0.592073 · p25 2.013444 · median 4.019724 · mean 3.955915 · p75 5.535937 · p95 7.116679 · max 10.395039. (4ivc 73행의 docking RMSD가 큰 값 포함; copy 미검증 상태의 후보 수치임.)

### Aligned conformer RMSD (`aligned_conformer_rmsd`, Å, 370행; `best`와 전 행 동일)
- min 0.000000 · p05 0.000488 · p25 0.244856 · median 0.794434 · mean 1.005339 · p75 1.479671 · p95 2.943126 · max 3.348038.
- Histogram: [0,0.01) 61, [0.01,0.1) 6, [0.1,0.5) 48, [0.5,1) 111, [1,2) 93, [2,3) 34, [3,5) 17, ≥5 0.
- PRIMARY 135행만: min 0.000431 · p05 0.000483 · p25 0.006634 · median 0.182445 · mean 0.598576 · p75 1.275974 · p95 1.807533 · max 1.929359.

### Pocket subset verification
- 전체 **300 / 370 (81.08%)** `SUBSET_VERIFIED`; `PARTIAL_SUBSET` 70 (전부 2xb8: 68 numbered + 2 alias).
- Numbered만: **292 / 360 (81.11%)**; alias 8 / 10.
- 대상별 SUBSET_VERIFIED: 1gpk 66/66, 2xb8 1/71, 3b27 73/73, 3uo4 87/87, 4ivc 73/73.

### 4ivc copy-unverified 보존
- 4ivc numbered **71 / 71** `COPY_EQUIVALENCE_UNVERIFIED`; alias 2행 `EXCLUDED_REFERENCE_ALIAS`; 합계 73행 모두 기록·보존.
- 4ivc 73 / 73행 `ligand_status = AMBIGUOUS`, `copy_status = AMBIGUOUS`, `status = AMBIGUOUS`, `ligand_key` 빈 값(좌표로 copy 선택 없음).
- 4ivc PRIMARY 0; selection `copy_equivalence_unverified = 71`; 4ivc에서 승격/자동선택된 행 없음.

### Eligible 0 대상과 원인
| Target | PRIMARY | 원인 |
| --- | ---: | --- |
| 2xb8 | 0 | numbered 69: `SENSITIVITY_MAPPING_AMBIGUOUS` 48(gap < 0.25 Å), `UNIQUENESS_UNVERIFIED` 21(UNIQUE 주장이 `visited != total`로 거부). 68 numbered + 2 alias는 pocket `PARTIAL_SUBSET`로 `FAILED`; 유일 PASS `2xb8_776`도 mapping ambiguous(gap 0.166352 Å). |
| 3uo4 | 0 | numbered 85: `SENSITIVITY_MAPPING_AMBIGUOUS` 78, `UNIQUENESS_UNVERIFIED` 7. 87행 모두 status PASS·pocket SUBSET_VERIFIED이나 mapping uniqueness가 성립하지 않음. |
| 4ivc | 0 | numbered 71 전부 `COPY_EQUIVALENCE_UNVERIFIED`(multi-copy ligand, ligand/copy status AMBIGUOUS). copy 자동선택 없음. |

**PRIMARY 135 / 360 numbered (37.5%)**이며, 이는 실행 결과 그대로 보고한다. eligibility 기준의 사후 완화는 없다.

## 5. 검증 체크리스트

| 항목 | 결과 |
| --- | --- |
| 370 data rows (371 physical lines, header + 370) | PASS |
| 35 columns (중복 없음) | PASS |
| eligibility counts 합계 370 (135+126+28+71+10) | PASS |
| `denominator.ok=true`, accounted 370, unaccounted 0, unexpected `[]` | PASS |
| selection eligibility가 run rows와 370/370 일치 | PASS |
| 4ivc numbered 71행 전부 `COPY_EQUIVALENCE_UNVERIFIED` (alias 2행은 정상 excluded) | PASS |
| `LEGACY_DIAGNOSTIC` 0 (rows 및 selection) | PASS |
| 모든 PRIMARY 135행이 target complex pin / freeze pin / frame-evidence contract·kind·frame / frame_evidence_sha256 / mapping_sha256 / SHARED_COMPLEX_FRAME / UNIQUE_MAPPING / SUBSET_VERIFIED / PASS / `visited==total` 보유 (누락 0) | PASS |
| 모든 370행 frame_freeze_sha256 = 승인 freeze, frame_complex_sha256 = target 승인 pin, reference_frame_status = SHARED_COMPLEX_FRAME | PASS |
| `metric_contract` 전 행 `r7-1b7-correspondence/1.0.0`; `FORMAT_MISMATCH` 0, `NOT_RUN` 0 | PASS |
| 파생 `derive_selection_rules --mode real` exit 0, denominator/runner_record ok, mismatch.json 없음 | PASS |
| 승인 실행 1회만 수행(claim 1개, 재시도/백필 0) | PASS |
| 대상 테스트 100 passed (exit 0) | PASS |
| NativeScorerV1 / minimization / docking 실행 없음 | PASS |

## 6. 산출물

디렉터리 `r7-evidence/r7-1a3b-rev7/`:
- `preflight.json` (preflight stdout JSON과 동일), `preflight.stdout.log`, `preflight.stderr.log` (빈 파일), `preflight.wall.txt`
- `run-r7-1a3b-rev7-001.claim`, `run-r7-1a3b-rev7-001.json` (sha256 `9a8429a84916ca5de6dc762441881ed956e0047377fcca6bf290f86f5a8c2c19`), `run-r7-1a3b-rev7-001.preflight.json`, `run-r7-1a3b-rev7-001.rows.tsv` (sha256 `0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a`), `run-r7-1a3b-rev7-001.{stdout,stderr}.log`, `run-r7-1a3b-rev7-001.wall.txt`
- `selection/eligibility.rows.tsv`, `selection/summary.json`, `selection/summary.md`, `selection/legacy-audit.json`
- `stats.json` (기계가독 통계), `tests.log`
- `FILE-SHA.tsv` ( 생성 후 `python3 tools/r7/validate_r7_evidence.py --manifest r7-evidence/r7-1a3b-rev7/FILE-SHA.tsv`로 감사)

결과 문서: `docs/r7/R7-1A3B-REV7-RESULT.md`.

## 7. 테스트

```
python3 -m pytest tests/unit/test_r7_1b7_control.py tests/unit/test_r7_1b7_contract.py -q
```
- 종료 코드 0, **100 passed in 2.94s** (`r7-evidence/r7-1a3b-rev7/tests.log`).
- 전체 union suite는 MAIN 담당이므로 실행하지 않았다.

## 8. Open issues / 보고 사항

1. **exit 2 `COMPLETED_WITH_FAILURES`는 예상대로 기록**: 4ivc 73행 AMBIGUOUS(copy ambiguity) + 2xb8 70행 FAILED(pocket PARTIAL_SUBSET). 재시도/백필하지 않았다.
2. **eligible 수가 낮음 (PRIMARY 135/360, 37.5%)**: 2xb8·3uo4·4ivc는 eligible 0. 원인은 mapping ambiguity(126), strict uniqueness evidence 거부(28), 4ivc copy unverified(71). 완화 없이 결과로 보고.
3. **`exhaustive=true`와 `visited != total`의 불일치**: 370행 모두 `exhaustive=true`이나 231행은 row `visited`(connectivity-preserving 유효 매핑 수) < `total`(순열 수)로, 선택 규칙의 `visited == total` 요구에서 28행이 `UNIQUENESS_UNVERIFIED`가 되었다. 격리된 관찰이며 코드 수정/재실행은 하지 않았다. eligibility 해석에 영향이 크므로 MAIN의 검토 대상.
4. **`legacy-audit.json` 생성**: 실행 요청 문서 post-run check 9는 real population에서 `legacy-audit.json`이 남지 않는다고 기대했으나, 현재 `derive_selection_rules.py --mode real`은 `legacy-audit.json`을 기록했다(exit 0, denominator/runner_record ok). 내용은 `legacy_primary_rows=221`(status PASS numbered), duplicate pair `3uo4_822`/`3uo4_950`(2행), `legacy_primary_unique_mapping_sha=219` 등 진단값이며 eligibility/LEGACY_DIAGNOSTIC에는 영향 없음. 문서와 스크립트 기대의 불일치로 기록.
5. **3uo4 bytes 중복**: numbered 85 중 sha256 중복 2쌍으로 unique bytes 83. 행 수는 87(85+2 alias) 그대로 보존.
