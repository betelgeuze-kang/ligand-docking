# R7-1A-3A 역할·구성 감사 — metadata 전용 (승인 범위)

상태: **AUDIT_COMPLETE / 역할 확정 아님(UNVERIFIED 유지)**
범위: 동결 매니페스트 370행 + R7-1A-2 실행 metadata 재분석, 데이터 생성·추출 코드 정적 추적,
`*_complex.pdb` 출처 관계 정적 조사. **pickle 재역직렬화·좌표·채점·도킹 없음.** evaluator 104 유지.

증거:
- `r7-evidence/r7-1a3a/role-audit-summary.json` (재현 스크립트: `tools/r7/audit_frozen_metadata.py`)
- `r7-evidence/r7-1a3a/role-audit-rows.json`
- `r7-evidence/r7-1a3a/static-provenance.json`
- 테스트: `tests/unit/test_r7_1a3a_metadata_audit.py` **4 passed**

## 1. 두 Mol의 역할 근거

| 근거 | Mol 0 | Mol 1 |
| --- | --- | --- |
| 수소 포함 | 370/370 **포함** | 370/370 **미포함** |
| 원자 수 | 25–46 (heavy 16–29) | 73–199 (heavy = atoms, H 없음) |
| 표적 내 구성 불변성 | **표적당 signature 1개** (5표적 전부) | 표적당 **52–76개** signature |
| 결합 수 | 26–49 (연결 그래프의 필요조건 ≥ atoms−1 충족) | 67–193 (313/370에서 < atoms−1) |
| 원소 | C,H,N,O,S,Cl (ligand-like) | C,N,O,S — 단백질 유사 조성 |
| 다중 fragment 하한 (atoms−bonds) | 1 (단일 연결) | 중앙값 1–9, 최대 **15** |

표적별 Mol0 구성: 1gpk C15H19N2O (37), 2xb8 C15H17O7 (39), 3b27 C10H9ClN4S (25), 3uo4 C23H17N4O2 (46),
4ivc C18H21N5O (45). → 표적별로 고정된 단일 ligand 정체성.

잠정 해석(확정 아님): **Mol0 = 동일 ligand의 후보별 pose**, **Mol1 = 후보별로 잘린 pocket 구조**.
Mol1은 5표적 모두 후보마다 조성이 달라지므로 표적 공통 수용체가 아니다.

## 2. 연결성 하한 (bonds ≥ atoms − 1 — 단일 연결의 **필요조건**일 뿐 충분조건 아님)

| 집합 | spanning bound 미달 |
| --- | --- |
| 전체 Mol 0 | **0 / 370** |
| 전체 Mol 1 | **313 / 370** |
| numbered candidate Mol 1 | **305 / 360 (84.72%)** |
| ligand_alias Mol 1 | 8 / 10 |

→ 동일한 다중-fragment 거절 규칙을 두 객체에 일괄 적용하면 번호 후보의 84.7%가 탈락한다.
  (Mol0의 실제 단일 fragment 여부는 아직 미검증이며, 이 하한은 필요조건만 제공한다.)
**역할별로 거절 규칙을 분리해야 한다.** Mol1의 미달은 pocket 추출의 정상 특성일 가능성이 높다.

## 3. 데이터 출처 정적 추적

- `data_5_sdf/`에는 **23,062개** 객체가 존재하고, `data_5_sdf.list`는 **22,777행**이다.
  우리 동결 부분집합은 5표적 **370파일**(manifest 370행, 실행 370 PASS).
- CASF 아카이브: `CASF-2016_docking.tar.xz`, `CASF-2016_scoring.tar.xz`가 데이터셋 루트에 있고,
  tar 멤버 목록이 `data_5_sdf/<접미사>` 형태를 포함한다.
- 저장소 코드에서 **pickle 생성기 없음**. 관련 참조는 소비 경로뿐:
  - `tools/accounting/build_pdbbind_casf_pose_affinity_results.py` — data_5_sdf 입력 참조
  - `tools/product/build_refine_tier_public_benchmark_readiness.py` — `data_5_sdf/<pose_id>[.sdf|.mol2]` 수용
  - `tools/product/build_public_benchmark_product_preflight.py` — 추출 디렉터리 존재 확인
- 결론: `data_5_sdf`는 **EXTERNAL_DERIVED_ARTIFACT / GENERATOR_UNVERIFIED**로 분류한다.
  아카이브 존재와 저장소 내 생성기 부재만으로 공식 CASF 원본 산출물임을 확정할 수 없다.
  따라서 (Mol0 pose, Mol1 pocket) 쌍의 생성 규칙은 외부 도구에 속한다.

## 4. `*_complex.pdb`와의 정적 관계

5표적 모두 `data/public_benchmarks/pdbbind_casf_pose_affinity/<target>/<target>_complex.pdb` 존재.

| 표적 | 전체 원자 | ATOM/HETATM | chain | HETATM ligand | waters | H 포함 |
| --- | --- | --- | --- | --- | --- | --- |
| 1gpk | 4,856 | 4,253 / 603 | A,B | NAG 56, HUP 18 | 529 | 없음 |
| 2xb8 | 1,186 | 1,071 / 115 | A | XNW 22, SO4 35, TRS 8 | 50 | 없음 |
| 3b27 | 2,018 | 1,707 / 311 | A | B2T 16 | 295 | 없음 |
| 3uo4 | 2,277 | 2,187 / 90 | A | 0C0 29, EDO 12 | 49 | 없음 |
| 4ivc | 4,884 | 4,613 / 271 | A,B | PTR 64(변형 잔기), 1J6 48 | 159 | 없음 |

- complex.pdb는 **수소가 없고**, Mol1은 소수(73–199원자)이므로 complex의 부분집합(pocket)일 가능성이 높다.
- Mol1 구성은 후보별로 달라지므로 complex.pdb에서 **후보 무관 공통 receptor**를 유도할 수 있는지는
  좌표 대응 검증이 필요하다(현재 HOLD).

## 5. 역할 판정 규칙 (설계 — metadata 전용)

```
R0 적격성: shape == mol_pair, 원소 객체 2개, 전부 3D·finite·shape_ok, conformers==1
          위반 시 REJECT_PAIR
R1 LIGAND 후보: has_H ∧ heavy_atoms∈[5,80] ∧ atoms≤120
          ∧ elements ⊆ {C,H,N,O,S,P,F,Cl,Br,I,Se,Si,B}
          ∧ bonds ≥ atoms−1 (단일 연결 하한)
R2 RECEPTOR/POCKET 후보: ¬has_H ∧ atoms ≥ 50 ∧ heavy==atoms
          ∧ bonds ≥ atoms−16 (fragment 하한 ≤16)
          ∧ protein-like 조성 (C 0.50–0.80, N 0.05–0.30, O 0.05–0.35, S ≤ 0.03)
R3 그 외 → UNVERIFIED (역할 미부여)
충돌(R1∧R2) → UNVERIFIED
금지: 다중-fragment 거절을 R2에 적용하지 않는다. R1에만 적용한다.
```

- 이 규칙은 **metadata만으로 후보 역할을 부여**하며, 최종 수용은 좌표 검증 단계에서 결정한다.
- 370행에 적용하면 Mol0 전부 R1, Mol1 전부 R2로 분류된다(구성 조건 충족).

## 6. 표적별 공통 receptor 확보 가능성 — 정적 판정

**판정: PLAUSIBLE_NOT_CONFIRMED**

확보 가능 근거:
1. 5/5 표적에 고정 complex.pdb가 존재한다(후보와 무관).
2. protein ATOM 레코드와 HETATM ligand가 명확히 분리되어 있다(ligand resname 식별 가능).
3. HETATM/water 제거 후 protein chain만 취하면 후보 무관 receptor context를 정의할 수 있다.

남은 위험(좌표 단계 필요, HOLD):
1. pickled Mol0 pose와 complex.pdb 좌표계 대응 미검증.
2. complex.pdb에 수소 없음 → 수용체 protonation/pH 결정 필요.
3. 1gpk(chain B, NAG), 4ivc(2 chain, PTR 변형 잔기), 3b27(EDO), 2xb8(SO4/TRS) 등 비표준 성분 처리 정책 필요.
4. CASF pose ID ↔ ligand resname 매핑 확정 필요.
5. Mol1 pocket과 complex pocket 부분집합 관계는 좌표 대조로만 확인 가능.

## 7. R2.1(6YQW) 교훈과의 연결

후보마다 receptor 원자 집합이 달라지면(6YQW R2.1, 이번 Mol1) 동일 조건 점수 비교가 불가능하다.
따라서 R7-1B(채점) 이전에 **표적별 공통 receptor 고정**과 **공통 ligand topology/reference 유지**를
계약으로 확정해야 한다.

## 8. 다음 제출물 제안

1. R7-1A-3B 좌표 대응 검증(승인 필요): complex.pdb ↔ Mol0 pose 좌표계, pocket 부분집합 대조
2. 역할 규칙을 실제 파이프라인 계약으로 승격할지 심의
3. R7-1B/C(채점·도킹)는 별도 승인

누적 evaluator 104회, production HOLD 유지.
