# R7-SF-1A 공통 receptor·pocket 준비 정책 (MAIN, Wave 7)

Status: `STATIC_POLICY` — 실제 파일 로드·분자 준비·receptor 가공은 실행 승인 전까지
HOLD. Evaluator 호출 0회(누적 104회 유지).

## 1. 목적

SF-1A에서 후보 4개가 공유할 **하나의 1gpk receptor·pocket·reference 계약**을
실행 전에 고정한다. 후보별로 receptor가 달라지거나, 기본 설정을 바꾸거나,
실패 시 자동 대체 경로를 타지 않도록 fail-closed 정책을 선언한다.

## 2. 입력 동결 근거

| 항목 | 값 |
|---|---|
| target | `1gpk` |
| 동결 complex PDB | `1gpk_complex.pdb`, 448,983 bytes, SHA-256 `e4efd937f39279557144d91ea773da1b695c02611d6bc955e6ab6160ee575d08` |
| frame freeze SHA-256 | `a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30` |
| reference ligand | `HUP:A:1540 ` (trailing space 포함) |
| reference mapping SHA-256 | `5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645` |
| reference heavy atoms | 18 (C15N2O) |
| 동결 2-Mol tuple 원본 | SF-1A runner의 격리 loader seam (Mol0 ligand, Mol1 pocket diagnostic) |
| 후보 후보군 | `1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231` (순서 고정) |
| 후보 원본 좌표 | 37 atoms = 18 heavy + 19 H, C15H19N2O, 모두 `PRESERVE_EXPLICIT_H` 경로 |
| 좌표계 | `ATOM` universe, Å, `CARTESIAN_FROZEN_COMPLEX` frame |

모든 파일 경로는 frozen manifest에서 읽은 상대/동결 경로를 사용하며, 실제 로드는
별도 승인 후에만 수행한다.

## 3. Receptor 선택 정책

1. Receptor 원자는 동결 `1gpk_complex.pdb`의 **protein polymer ATOM 레코드**만
   대상으로 한다. 외부 PDB·AlphaFold·편집본을 사용하지 않는다.
2. 원자 순서는 PDB 등장 순서를 보존하고, chain/residue/atom 순서를 재정렬하지
   않는다. 좌표는 불변(bit-identical)이며 어떤 최소화·이동도 수행하지 않는다.
3. **Receptor 수소는 추가하지 않는다** (`heavy_atom_only` receptor context).
   수소 첨가·protonation 상태 재추정은 이번 계약 범위 밖이며, 필요 시 별도
   계약·승인으로 분리한다. Receptor charge/typing은 기존 scorer backend가
   context identity 위에서 재현하는 계약을 따른다.
4. **Altloc**: 한 원자에 altloc이 있으면 occupancy가 높은 것을 선택하고, 동률이면
   알파벳 최소 altloc(`A` 우선)를 선택한다. 버린 altloc atom 수를 evidence에 기록한다.
5. **Insertion code**는 보존한다. 잔기 번호 재매핑을 하지 않는다.
6. **누락 원자/잔기**: 파일에 없는 atom/residue는 모델링하지 않는다. 누락을
   감지하면 evidence에 immutable missing record로 남기고, fail-closed 여부는
   preflight 계약에서 판단한다(자동 재구성·추정 금지).
7. **비표준 잔기·배당·보조분자**: protein polymer가 아닌 hetero record
   (`NAG` 4개: B:1, B:2, A:1536, A:1539, 각 14 atom C8N1O5 등)는 receptor에서
   제외하고 exclusion ledger에 남긴다. `HUP:A:1540`은 reference ligand로만 사용한다.
8. **물**: 결정학 물 분자는 receptor·pocket에 포함하지 않는다. 제외 개수를
   evidence에 기록한다. 단, pocket 정의가 명시적으로 water를 요구하는 별도
   계약은 이번 범위에서 금지한다.
9. 모든 선택은 결정적이며 같은 입력으로 두 번 실행하면 atom index/좌표/SHA가
   동일해야 한다.

## 4. Pocket 및 reference 정책

- Pocket은 동결 2-Mol tuple의 `Mol1`을 **진단용으로만** 보존한다(삭제·수정 금지).
  `pocket_definition_sha256`은 `r7-sf1a-pocket-definition/1.0.0`, universe `ATOM`,
  pocket index 목록, receptor system digest로 고정한다.
- Reference ligand는 `HUP:A:1540 `의 heavy atom 18개 좌표를 동결 complex에서
  그대로 취한 것만 사용하며, 후보 atom mapping은 REV7 mapping SHA
  (`2f009ea8…0b4`, `82edaf39…4f`, `3163bc79…67`, `e626e7a6…2e`)로 결속한다.
- Reference 좌표에 어떤 정렬·이동·최소화도 허용하지 않는다. 좌표계는 후보
  후보군과 동일한 `ATOM` universe여야 한다.
- Common receptor/reference는 후보 4개에 대해 단 한 번만 생성해 재사용한다.
  후보별로 별도의 receptor를 만들거나 context를 재생성하면 그 실행은 거절한다.

## 5. Ligand 준비 정책 (참조)

- SF-1A 기본: `PRESERVE_EXPLICIT_H` — 37 atom(18 heavy+19 H) 입력의 원자 순서·
  좌표를 보존하고 기하·화학 검증만 수행한다.
- 대안 비교용 `REBUILD_H_FROM_HEAVY`는 별도 실험으로만 허용하며 SF-1A 기본값이
  아니다(자동 전환 금지).
- 실패 시 자동 재생성·repair·fallback 금지. 자세한 기하 검증은
  `docs/r7/R7-1GPK-PREPARATION-CONTRACT.md`(REV2)를 따른다.

## 6. 실패 처리 및 기록

| 상황 | 처리 |
|---|---|
| SHA mismatch (complex/freeze/reference/manifest) | 즉시 중단, `SHA_MISMATCH` 기록 |
| Mol0 ligand 역할 불일치, Mol1 누락 | 즉시 중단 |
| altloc/잔기/원자 수 모호성 | fail-closed, 선택 금지 |
| 후보별 준비 실패 | 해당 후보 실패로 회계, 다른 후보의 자동 보정·재시도 없음 |
| qualification 불확실 | 실행 중단, 기존 산출물 덮어쓰기 금지 |

## 7. 산출물 (SF-1A)

- 후보별 prepared ligand record: 원자 순서·좌표·topology·charge·atom typing digest,
  H geometry 검증 결과.
- 공통 receptor system record(atom universe, atom 수, 좌표 SHA, 제외 ledger),
  pocket definition record, reference binding record.
- 후보별 실패 행 포함 ledger 및 단일 사용 claim receipt. scorer 호출 없음,
  evaluator 0회.
- 산출물 재로딩 시 SHA·원자 mapping·순서 검증을 통과해야 하며, 실패하면 사용할 수 없다.

## 8. 승인 전 상태

이 문서는 정책 고정 문서이며 실행 승인이 아니다. 실제 CASF 분자 로드·준비,
수소 재생성, protonation 재추정, 최소화, 도킹, scorer 호출, production 활성화는
모두 별도 승인 대상이다.
