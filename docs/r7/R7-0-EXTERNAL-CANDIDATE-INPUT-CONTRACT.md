# 외부 후보 입력 계약 (external-casf-posed-candidate/1.0.0)

작성 2026-12-14 · 설계 단계 · 역직렬화 미승인

## 1. 모집단 분리

CASF의 저장 후보는 **엔진 검색으로 생성된 후보가 아니다**. 따라서:

- 엔진 `search_row`/`receipt`/`selection` 계약을 부여하지 않는다.
- synthetic D0 admission을 요구하는 `DockingPipeline` 경로로 실행하지 않는다.
- 후보 출처(`source_kind=casf_posed_pickle`)와 파일 SHA를 계약의 1급 필드로 둔다.

## 2. 동결 매니페스트

`docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv` (370행):

| 열 | 의미 |
| --- | --- |
| target | 표적 ID (lowercase pdb id) |
| file | 데이터 디렉터리 내 파일명(경로 구분자 금지) |
| sha256 | 파일 전체 sha256 |
| bytes | 파일 크기 |
| header8 | 첫 8바이트 hex (전부 `80 04` = pickle proto 4) |
| sha_group | SHA 그룹 ID (`gNNN`) |
| duplicate_of | 같은 SHA의 첫 파일(중복이 아니면 `-`) |
| role | `numbered_candidate` / `ligand_alias` |

별첨 `docs/r7/R7-0-DUPLICATE-GROUPS.tsv`: 중복 7그룹(참조 별칭 5, 번호 중복 2).

## 3. 계약 스키마 (구현: `external_candidate_contract.py`)

- `ExternalCandidateSource`: target_id, file_name, sha256, size_bytes, header8_hex,
  source_kind, **engine_search_receipt_sha256(반드시 None)**, contract.
  - target/file/sha/size/header 검증, `8004` 매직 강제, **엔진 receipt 주입 시 거절**.
- `ExternalCandidateBatch`: 동일 target 후보 tuple + `original_denominator`
  (바이트 기준 후보 수와 정확히 일치해야 함) + `unique_sha_denominator` 제공.
- `inspect_posed_pickle(path)`: 바이트만 읽어 sha/size/header8 반환. **역직렬화 없음.**

## 4. 검증 순서 (고정)

1. 파일 존재·경로 검사(디렉터리 탈출 금지).
2. 크기·SHA256 → 동결 매니페스트와 **정확히 일치**해야 함.
3. header8 = `8004...` (pickle proto 4) 확인.
4. 배치 계약: target 일치, 파일명 중복 없음, denominator 일치.
5. (별도 승인 후에만) 격리 loader로 역직렬화·분자 구성 검사.

1–4단계는 순수 바이트 검사이며 채점·분자 로딩·DoF 변경이 없다.

## 5. 격리 loader 설계 (미승인·설계만)

실제 pickle 역직렬화는 **별도 심의** 대상이다. 승인 시 다음 조건을 고정한다:

- 별도 프로세스: `python3 -I -s -S` (site/user site 차단), 데이터 디렉터리는 읽기 전용.
- 네트워크 차단: `unshare -n` (가능한 환경) 또는 동등 sandbox.
- 자원 제한: 메모리 2 GiB, CPU 120초, 열린 파일 수 64, 쓰기 디렉터리 없음.
- 프로젝트 코드 import 금지(loader 단독 실행), 입력은 파일 경로 1개.
- 출력은 JSON 1줄(성공: atom count, element multiset, 좌표 finite, sha; 실패: 사유 코드).
- 파일 1개 실패 → 해당 표적 중단, 원인·파일 SHA 기록, 배치 삭제 금지(분모 보존).
- loader는 `pickle.loads`를 그대로 쓰지 않고 `Unpickler.find_class` allowlist를
  통과한 RDKit 기본 타입만 허용한다(역직렬화 RCE 표면 축소).

## 6. 금지 사항

- CASF 후보에 엔진 search/selection/refinement receipt를 생성·부여.
- native RMSD를 정렬·동점·필터에 사용.
- 점수 기반 사후 후보 제거(원본 360 분모 삭제 금지).
- 동결 매니페스트에 없는 파일을 후보로 추가.
