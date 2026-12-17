# R7-1A-1 정적 입력 검증 결과

심의 승인 범위: `APPROVED_R7_1A_STATIC_VALIDATION_ONLY` (m03200, R7-0 REV3 ACCEPTED_STATIC_CLOSED).
실행 조건: 10분 이내, 원본 입력·동결 매니페스트 변경 금지.

## 1. 무엇을 검증했는가

| 검사 | 구현 | 결과 |
| --- | --- | --- |
| 입력 매니페스트 동결 SHA 확인 | `frozen_input_verifier.load_frozen_manifest` — 고정 상수 `182f37cc…bb47c`와 파일 SHA 대조 | PASS |
| 정확히 370행 | `EXPECTED_ROWS = 370`, 헤더/컬럼 8개 검사 | PASS (370) |
| 파일명 중복·누락 | 370개 파일명 unique + 실제 `data_5_sdf`에서 전부 존재 | PASS |
| 파일별 SHA·크기·헤더 | `inspect_posed_pickle`(바이트만, 역직렬화 없음)로 SHA256·size·`8004` magic 재계산 | PASS (370/370) |
| SHA 그룹 재계산 | 실제 바이트 SHA로 그룹 재계산 == 동결 매니페스트 `duplicate_of`/`sha_group` | PASS (7그룹) |
| reference/numbered 역할 구분 | `ExternalCandidateSource`가 role별 파일명 규약 강제 (`<target>_<digits>` vs `<target>`/`<target>_ligand`), 교차 표적 혼입 거절 | PASS |
| 표적별 원본·고유 분모 | 1gpk 64/64, 2xb8 69/69, 3b27 71/71, 4ivc 71/71, 3uo4 85/83; 합 360/358 | PASS |
| 결과 TSV·로그·요약 기록 | `r7-evidence/r7-1a/{rows.tsv,run.log,report.json}` | PASS |

실행 명령:

```bash
python3 tools/r7/verify_frozen_inputs.py \
  --data-dir /home/betelgeuze/분자동역학/data/public_benchmarks/pdbbind_casf_pose_affinity/data_5_sdf \
  --manifest docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv \
  --out-dir r7-evidence/r7-1a
```

실행 결과: `rows 370`, `mismatches 0`, `status PASS`, 소요 **1.6초** (10분 이내). 원본 입력과 동결 매니페스트는 수정하지 않았다.

## 2. 증거 파일 SHA256

| 파일 | SHA256 | bytes |
| --- | --- | --- |
| `docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv` | `182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c` | 41995 |
| `docs/r7/R7-0-DUPLICATE-GROUPS.tsv` | `32ac02572ac3a6a5fb6b4cd956d1a51685157f0e2a7aeb61f62dc6ebaf07d14c` | 1182 |
| `r7-evidence/r7-1a/report.json` | `87910202351ddba2b263e8ab846e25925121ef5c9630bf50d609cd36339b797e` | `1264` |
| `r7-evidence/r7-1a/rows.tsv` | `284aedfacd178a1c88917ae74d3e5ba1ea6c54b2c70fc0c580911ad193f49f67` | `6285` |
| `r7-evidence/r7-1a/run.log` | `3b3ef4e6f298fe19e682e7d563c558354bf9abc672a6be58bdfd97187fb44ae3` | `156` |

`report.json` 핵심 값: `rows=370`, `mismatches=[]`, `role_counts={numbered_candidate:360, ligand_alias:10}`, `duplicate_groups=7`.

## 3. 외부 후보 계약 보강

`betelgeuze_engine_v2/docking/external_candidate_contract.py` 변경:

- `role` 필수화: `numbered_candidate`는 `{target_id}_{digits}` 형식만, `ligand_alias`는 `{target_id}` 또는 `{target_id}_ligand`만 허용. 다른 표적 파일이 번호 후보로 들어오거나 reference 별칭이 번호 후보로 혼입되면 거절.
- batch 계약: `numbered_candidate` 원본 분모(파일 수) == 고유 후보 수(바이트 SHA), 중복은 `duplicate_groups`로만 기록, 별칭은 ensemble에 포함 0.
- 회귀 테스트 9개 통과 (기존 7 + 교차 표적/별칭 거절 2).

## 4. 격리 loader 구현 및 synthetic 검증

- 구현: `betelgeuze_engine_v2/docking/isolated_pickle_loader.py` — `sys.executable -I -S` 자식 프로세스, 생성 클래스 allowlist(builtins의 컨테이너·원시 타입만), 16 MiB·30초 제한, 객체는 반환하지 않고 `{type, len}` 메타데이터만 반환.
- synthetic 테스트 5개 통과: 일반 dict pickle 메타데이터, 비허용 global 거절, 악성 `__reduce__` 미실행(marker 파일 미생성), 크기 제한(빈 파일·과대 파일), allowlist 고정.
- 명시적 미승인: 실제 CASF pickle 역직렬화는 수행하지 않았다.

## 5. 테스트

| 파일 | 결과 |
| --- | --- |
| `test_engine_v2_r7_external_candidate_contract.py` | 9 passed |
| `test_engine_v2_r7_frozen_input_verifier.py` | 5 passed (신규) |
| `test_engine_v2_r7_isolated_pickle_loader.py` | 5 passed (신규) |
| 합계 | **19 passed** |
| R6 전체 회귀 union (23 files, `r6-evidence/r6-7/regression.r7-1a.log`) | **235 passed** |

## 6. 남은 한계와 다음 단계

- 별칭 10행(`<target>`, `<target>_ligand`)도 실제 파일이며 바이트 검증 대상에 포함되었다. 검증 코드는 전체 370행을 순회하며 별칭 파일의 SHA256·크기·헤더도 대조했다.
- 원본 번호 후보 360개와 바이트 고유 후보 358개는 서로 다른 분모다. 360은 번호 후보 파일 수(원본 분모), 358은 그중 바이트가 고유한 후보 수(고유 분모)이며, 차이 2는 3uo4의 동일 바이트 중복 쌍 두 개에서 발생한다.
- `frozen_input_verifier`는 대상 디렉터리의 모든 파일을 읽지만, 매니페스트에 없는 여분 파일은 무시한다(동결 목록 기준 검증).
- 다음 단계: **R7-1A-2** — 격리 loader를 실제 입력에 적용하는 호환성 검증. 실제 역직렬화 승인은 아직 없으므로 HOLD 상태다.
- 실제 분자 계산·스코어링·최소화·도킹은 0회였으며, 누적 NativeScorerV1 호출은 104회로 유지된다.

## 7. 판정 상태

R7-1A-1 정적 검증: **PASS** (동결 무결성 유지). R7-1A-2/R7-1A-3/R7-1B/R7-1C는 승인 전까지 HOLD.
