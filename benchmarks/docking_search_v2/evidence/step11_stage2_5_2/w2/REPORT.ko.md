# Stage 2.5.2 W2 작업 보고서 (한국어)

> 상태: **READY_FOR_CENTRAL_REVIEW** (중앙 수용은 별도 검토 사항이며, 이 문서는 중앙 승인 증적이 아닙니다.)

## 0. 작업 경계와 동결 검증
- 브랜치: `codex/step11-s25-w2-pockets-followup`; 작업 트리: `/home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2`.
- 사전등록: `benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w2/pre_registration.json` (SHA-256 `b9f900e50c9ded9759907ab344a1679689960975719b6ceea9fb4b11f4ec3460`, 커밋 `c955b38a1`), 새 대조군/전이 결과를 보기 전에 단독 커밋됨.
- 동결 입력 해시 검증: 사전등록에 명시된 old13 `pocket_controls.tsv`, old pre, Stage 2.5.1 new9/updated 97/431/7,233 파일 SHA-256이 모두 일치하며, 53군집 원본 `updated_cluster_results.tsv` 해시도 `sha256_manifest.json`에 포함된다.
- 비봉인/무토치: `vault_sealed=False`, `STAGE2_TRAINING_AUTHORIZED=False`, `G4_STATUS=BLOCKED`, `G6_STATUS=BLOCKED`, 5개 `claim_flags=False`, `locked_v1_exists=False`; 중앙 승인 산출물 미발급. CPU 최대 2 프로세스, MMseqs2 스레드 2.

## 1. P0 기존 대조군 동결 및 실패 3건 실제 좌표 분리 재현
- 동결 기존 13쌍: **11/13 통과**, 실패 `P_02`, `P_03`.
- 동결 Stage 2.5.1 신규 9쌍: **8/9 통과**, 실패 `N_10`; 합계 19/22.
- 실제 좌표 재현 결과(수치 허용오차 1e-5 및 call 정확 일치): `True`.

| id | pair | call | frozen | match | rmsd | overlap | resolved |
|---|---|---|---|---|---|---|---|
| P_02_MTX_NAP | P_02 | PARTIAL_DOMAIN_POCKET_OVERLAP | PARTIAL_DOMAIN_POCKET_OVERLAP | True | 0.9462811942306046 | 0.26587301587301587 | 159 |
| P_02_MTX_FOL | P_02 | SUPPORTED_DOMAIN_POCKET_OVERLAP | SUPPORTED_DOMAIN_POCKET_OVERLAP | True | 0.9462811942306046 | 0.8729281767955801 | 159 |
| P_03_AQ4_AQ4 | P_03 | INDETERMINATE_WEAK_DOMAIN_POCKET | INDETERMINATE_WEAK_DOMAIN_POCKET | True | 4.084668013473905 | 0.8853503184713376 | 278 |
| N_10_NIL_MYR | N_10 | WEAK_DOMAIN_NO_POCKET_SUPPORT | WEAK_DOMAIN_NO_POCKET_SUPPORT | True | 5.028837117483532 | 0.0 | 264 |

### P_02 (4DFR MTX vs 1RX2 NAP/FOL)
- 실제 좌표에서 정렬/도메인은 정상(CA RMSD 0.946281 Å, 159쌍)이나, 리간드 역할/선택 기대값이 어긋난다.
- 1RX2에는 NAP(cofactor_nucleotide_or_redox)와 FOL(substrate_or_product)이 모두 존재하며, NAP 기준 primary pocket overlap **0.265873**(PARTIAL), FOL 기준 **0.872928**(SUPPORTED)이다.
- 고정된 old 규칙의 실패 원인은 **구조/정렬 문제가 아니라 대조군 기대값과 리간드 역할 선택의 불일치**다. 기존 리간드 선택/임계값을 사후 변경하지 않는다.

### P_03 (1M17/4HJO AQ4)
- CA RMSD **4.084668 Å**로 동결 4.0 Å 기준을 **0.084668 Å** 초과하여 `domain_structurally_supported=False`.
- overlap 0.885350은 0.5 이상이지만 도메인 기준 미달 때문에 `INDETERMINATE_WEAK_DOMAIN_POCKET`로 판정된다. 이는 **판정 기준 경계 실패**이며 임계값을 바꾸지 않는다.

### N_10 (3CS9 NIL vs 1OPL MYR)
- CA RMSD **5.028837 Å** > 4.0, overlap **0.0**로 `WEAK_DOMAIN_NO_POCKET_SUPPORT`가 나온다.
- 기대값 `DOMAIN_ALIGNED_NO_POCKET_OVERLAP`은 도메인 구조 지지가 참이어야 성립하므로, **도메인 정렬 실패와 포켓 불일치의 복합 원인 + 동결 판정 우선순위/기대값 불일치**다.

## 2. P0 신규 독립 대조군 (fresh 9쌍)
- 사전등록으로 고정한 9쌍/18 PDB: **8/9 pairs pass strict gate**, `panel_gate_pass=False`, 실패 쌍 `['N_15']`.
- 기존 13/9/22 및 97사례, 431 hit, 2,179 대체 구조와의 PDB 겹침 **0건**; 어떤 쌍도 분모에서 제외하지 않았다.
- global nonhomolog negative는 fresh 사전등록에서 `observed_call == NO_DOMAIN_HIT`만 통과로 엄격 적용했다.
- **fresh 대조군 실패 정직 보고**: `panel_gate_pass=False`, 통과 `8/9 pairs pass strict gate`, 실패 `['N_15']`. 실패 쌍은 분모에서 제외하지 않았다.

- `N_15` (1HA2/2BXM, domain_matched_pocket_discordant_negative): 기대 `DOMAIN_ALIGNED_NO_POCKET_OVERLAP`, 실제 `SUPPORTED_DOMAIN_POCKET_OVERLAP`, primary pocket overlap `0.514706`, CA RMSD `0.289000` Å, contacts `7`. 동결 엔진의 실제 좌표 결과가 사전등록 기대와 달라 **fresh 대조군 실패**로 보존한다. 임계값/리간드/대조군/기대값을 사후 조정하지 않았다.

| pair | group | expected | observed | expected_match | gate | overlap | rmsd | ligand |
|---|---|---|---|---|---|---|---|---|
| P_12 | positive_homolog | SUPPORTED_DOMAIN_POCKET_OVERLAP | SUPPORTED_DOMAIN_POCKET_OVERLAP | True | True | 0.8311688311688312 | 0.2666797731832604 | PTS/FB2 |
| P_13 | positive_homolog | SUPPORTED_DOMAIN_POCKET_OVERLAP | SUPPORTED_DOMAIN_POCKET_OVERLAP | True | True | 0.99 | 0.43672018551357805 | S58/CEL |
| P_14 | positive_homolog | SUPPORTED_DOMAIN_POCKET_OVERLAP | SUPPORTED_DOMAIN_POCKET_OVERLAP | True | True | 0.8818897637795275 | 0.5736269993565614 | TPV/RIT |
| P_15 | positive_homolog | SUPPORTED_DOMAIN_POCKET_OVERLAP | SUPPORTED_DOMAIN_POCKET_OVERLAP | True | True | 0.8300970873786407 | 3.338773130701633 | EST/RAL |
| N_12 | nonhomolog_negative | NO_DOMAIN_HIT | NO_DOMAIN_HIT | True | True | None | None | HEM/IN7 |
| N_13 | nonhomolog_negative | NO_DOMAIN_HIT | NO_DOMAIN_HIT | True | True | None | None | BEN/F1M |
| N_14 | nonhomolog_negative | NO_DOMAIN_HIT | NO_DOMAIN_HIT | True | True | None | None | HEM/TQD |
| N_15 | domain_matched_pocket_discordant_negative | DOMAIN_ALIGNED_NO_POCKET_OVERLAP | SUPPORTED_DOMAIN_POCKET_OVERLAP | False | False | 0.5147058823529411 | 0.28900009550891337 | SWF/IMN |
| N_16 | domain_matched_pocket_discordant_negative | DOMAIN_ALIGNED_NO_POCKET_OVERLAP | DOMAIN_ALIGNED_NO_POCKET_OVERLAP | True | True | 0.0 | 0.7451680623083605 | P1Z/DZP |

## 3. P1 미해결 47건 감사
- 동결 명단: `unresolved47_roster.tsv` 47행(166 hit). 대표 판정 7/10/47/33 및 53군집은 전치 없이 유지.
- 원인 분류(166 hit):
- `DOMAIN_WEAK_OR_STRUCTURAL`: 78건
- `MISSING_OR_AMBIGUOUS_COORDINATES`: 1건
- `NO_ALTERNATIVE_PDB`: 12건
- `OTHER_DOCUMENTED`: 1건
- `POCKET_DISCORDANT`: 14건
- `STRICT_CHAIN_MAPPING_FAILED`: 60건
- strict 대체 구조 매핑 검증: 1,944개 reference-alt 쌍 / 1,588개 대체 PDB에서 strict+tolerant 체인 매칭을 실제 CIF에서 재계산했으며, 원본 행과 불일치 **0건** (`checked_rows=4848`). strict/tolerant 선택 성공 행의 실제 좌표 리간드·접촉 선택도 재검증했다.
- strict primary: 4,848 unresolved47 대체 행 중 strict 선택 성공 1행(5J47/2N27→8GFA), resolved CA 0 → **새 확정 사례 0건**. 1,944쌍 중 strict 선택 성공은 1행뿐이며 그마저 정렬/좌표 미확보(`no_resolved_ca_pairs_for_pocket_transform`).
- tolerant는 민감도 전용이며 절대 대표 판정에 대입하지 않음: 4개 사례에서 비-UNRESOLVED 호출이 있으나 strict 근거 없음(examples는 `p1_sensitivity_summary.json`에 명시). 2,179 alt PDB/7,233 hit-alt 분모 보존.
- Stage 2.5.1 → Stage 2.5.2 전이 행렬(대표, 97건): `{'EVALUATED_NO_SUPPORTED_OVERLAP': {'EVALUATED_NO_SUPPORTED_OVERLAP': 33, 'INDETERMINATE_OVERLAP': 0, 'SUPPORTED_OVERLAP': 0, 'UNRESOLVED': 0}, 'INDETERMINATE_OVERLAP': {'EVALUATED_NO_SUPPORTED_OVERLAP': 0, 'INDETERMINATE_OVERLAP': 10, 'SUPPORTED_OVERLAP': 0, 'UNRESOLVED': 0}, 'SUPPORTED_OVERLAP': {'EVALUATED_NO_SUPPORTED_OVERLAP': 0, 'INDETERMINATE_OVERLAP': 0, 'SUPPORTED_OVERLAP': 7, 'UNRESOLVED': 0}, 'UNRESOLVED': {'EVALUATED_NO_SUPPORTED_OVERLAP': 0, 'INDETERMINATE_OVERLAP': 0, 'SUPPORTED_OVERLAP': 0, 'UNRESOLVED': 47}}` — 7 SUPPORTED / 10 INDETERMINATE / 47 UNRESOLVED / 33 EVALUATED_NO_SUPPORTED_OVERLAP 대각 유지, 신규 전이 0건.
- 참고 동결 이력(Stage 2.5.0 baseline → Stage 2.5.1 updated): `{'EVALUATED_NO_SUPPORTED_OVERLAP': {'EVALUATED_NO_SUPPORTED_OVERLAP': 32, 'INDETERMINATE_OVERLAP': 0, 'SUPPORTED_OVERLAP': 0, 'UNRESOLVED': 0}, 'INDETERMINATE_OVERLAP': {'EVALUATED_NO_SUPPORTED_OVERLAP': 0, 'INDETERMINATE_OVERLAP': 5, 'SUPPORTED_OVERLAP': 0, 'UNRESOLVED': 0}, 'SUPPORTED_OVERLAP': {'EVALUATED_NO_SUPPORTED_OVERLAP': 0, 'INDETERMINATE_OVERLAP': 0, 'SUPPORTED_OVERLAP': 7, 'UNRESOLVED': 0}, 'UNRESOLVED': {'EVALUATED_NO_SUPPORTED_OVERLAP': 1, 'INDETERMINATE_OVERLAP': 5, 'SUPPORTED_OVERLAP': 0, 'UNRESOLVED': 47}}`.
- 53군집 영향표(`p1_cluster_impact.tsv`) 53행: 이전 Stage 2.5.1 대표 군집 수치와 불일치 **0건**.

## 4. W3 기계 판독 산출물과 해시
- `control_registry.tsv`: 기존 22쌍(13 old + 9 new) 기준 W3 조인용 마스터 테이블(컬럼·의미는 `CONTROL_TABLE_SPEC.ko.md`).
- `new_control_results.tsv`: Stage 2.5.2 fresh 9쌍 결과(별도 panel_id).
- `control_panel_denominators.json`: 13/9/22/fresh9/31 및 그룹별 pass/fail, 명시적 control ID, 원본 파일 SHA.
- `sha256_manifest.json`: 커밋된 모든 증적 파일 및 동결 입력/대체 CIF 해시 목록.
- `pre_registration.json`은 동결 원본이며 변경하지 않았다.

## 5. 규제/검증 명령과 한계
- 재현 명령:
  - `python3 benchmarks/docking_search_v2/step11_stage2_5_2_w2_pocket_audit.py`
  - `python3 -m pytest -q tests/unit/test_step11_stage2_5_w2_pocket_audit.py tests/unit/test_step11_stage2_5_1_w2_followup.py tests/unit/test_step11_stage2_5_2_w2_pocket_audit.py` → 28 passed (Stage 2.5.2 신규 11개 포함)
  - `python3 -m ruff check benchmarks/docking_search_v2/step11_stage2_5_2_w2_pocket_audit.py tests/unit/test_step11_stage2_5_2_w2_pocket_audit.py` → All checks passed
- 한계: P0 기존 대조군 실패 3건은 고정된 기준/기대값의 실패이며, 사후 임계값 조정 없이 그대로 보고한다. P1은 strict 규칙상 신규 확정 사례가 없으므로 47건의 UNRESOLVED를 보존하며, tolerant 결과는 민감도로만 제공한다.
- 비봉인 가드 요약: `{'vault_sealed': False, 'STAGE2_TRAINING_AUTHORIZED': False, 'G4_STATUS': 'BLOCKED', 'G6_STATUS': 'BLOCKED', 'claim_flags': {'calibrated': False, 'claim_safe': False, 'product_qualified': False, 'scientific_validity_green': False, 'scientifically_validated': False}, 'locked_v1_path': '/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1', 'locked_v1_exists': False, 'non_sealing_audit_only': True, 'stage252_w2_evidence_only': True, 'central_approval_artifact_issued': False}`.
- 소요 시간(초): `{'setup_hash_verification': 0.23, 'fresh_control_eval': 19.069, 'diagnostics_eval': 9.934, 'p1_audit': 3.734}`.
