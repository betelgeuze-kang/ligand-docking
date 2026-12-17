# R7 Wave 11 SF-1A H-geometry Evidence-Missing Amendment

- 작성일: 2026-12-15
- 범위: Wave 11 SF-1A 실제 산출물 (`r7-evidence/r7-sf1a-1gpk-001/sf1a-run`)의
  `HYDROGEN_GEOMETRY_EVIDENCE_MISSING` 실패에 대한 **별도 사후 amendment**
- 상태: 원 감사 FAIL은 **그대로 보존**한다. 이 문서는 원 감사를 재작성하거나
  PASS로 바꾸지 않는다.

## 1. 원 감사 FAIL 재확인

Wave 11 독립 감사 결과는 다음과 같이 저장되어 있다.

- 감사 번들: `r7-evidence/independent-review/wave11-sf1a/`
- `audit.json` 계약: `r7-wave11-independent-sf1a-audit/1.0.0`
- `status`: **FAIL**, `exit_code`: **3**
- 실패 4건 (후보별 1건): `HYDROGEN_GEOMETRY_EVIDENCE_MISSING`
- 경고 1건: `SF1BC_NO_EXPLICIT_COUNTERS`

실패 메시지는 후보별로 다음과 같다.

```text
1gpk_159: no persisted hydrogen-geometry/1.0.0 status found in candidate record, source_record, result row, candidate arrays or progress
1gpk_182: no persisted hydrogen-geometry/1.0.0 status found in candidate record, source_record, result row, candidate arrays or progress
1gpk_194: no persisted hydrogen-geometry/1.0.0 status found in candidate record, source_record, result row, candidate arrays or progress
1gpk_231: no persisted hydrogen-geometry/1.0.0 status found in candidate record, source_record, result row, candidate arrays or progress
```

원 감사 요약값은 산출물 파일 28/28 검증, 후보 4개
(`1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231`), evaluator 호출 before/after
104/104, `scorer_called=false`였다. 원 감사는 H geometry를 **독립 재계산**해
위반 0건을 확인했지만, 요구사항은 그 상태를 **저장 산출물에 영속화**하는
것이었고 해당 증거가 없어 FAIL로 종료되었다.

Wave 12 amendment 감사 도구는 원 감사 파일과 원 SF-1A 실행 산출물의 다이제스트를
고정값과 대조하여 위 FAIL이 변경되지 않았음을 별도로 확인한다. 원 감사 JSON,
요약, pytest/ruff 로그, README는 수정하지 않았다.

## 2. 누락된 필드와 증거 부재 위치

원 감사가 검사한 위치는 후보별 다음 5곳이며, 모두 `hydrogen-geometry/1.0.0`
계약의 저장 상태가 없다.

| 위치 | 관찰된 내용 | 누락된 증거 |
| --- | --- | --- |
| `ligands/<cid>/record.json` (top-level) | `contract`, `digests`, `source_record`, `source_record_sha256`, `atom_count`, `bond_count`, `explicit_hydrogen_count` 등 | `hydrogen_geometry` 객체/상태 없음 |
| `ligands/<cid>/record.json` → `source_record` | `hydrogen_count`, `source_hydrogen_count`, `hydrogen_parent_map`, `hydrogen_parent_map_sha256`, `hydrogen_policy`, `explicit_hydrogens_preserved` 등 | geometry 계약, `accepted`, `violation_count`, 지표 없음 |
| `result.json` → `result.candidates[]` | `hydrogen_parent_map`, `prepared_coordinates`, `prepared_coordinate_sha256` 등 | `hydrogen_geometry` 없음 |
| `candidate_arrays/<cid>.json` | `hydrogen_parent_map`, `hydrogen_parent_map_sha256`, `prepared_record` 등 | `hydrogen_geometry` 없음 |
| `progress.json` → `candidates[]` | 진행 상태/해시 필드 | `hydrogen_geometry` 없음 |

즉, 후보 저장 레코드에는 H 원자 수와 H-parent 매핑만 있고, 독립 감사가
요구하는 **저장된 H geometry 판정 결과**는 어느 위치에도 없다. 파생 레코드
(`result.json`, `candidate_arrays`, `progress.json`)에도 같은 상태가 전파되지
않았다.

결측으로 확인된 계약/필드는 다음이다.

- `contract`: `hydrogen-geometry/1.0.0`
- `accepted`: `true`
- `violation_count`: `0`
- `hydrogen_count`: `19`, `heavy_atom_count`: `18`
- `maximum_bond_length_deviation_angstrom`,
  `minimum_hydrogen_contact_angstrom`
- 위반 목록(`bond_length_violations`, `angle_violations`,
  `contact_violations`, `topology_violations`)을 저장하는 경우 빈 목록

원 감사 도구는 위 항목을 찾지 못해 후보별
`HYDROGEN_GEOMETRY_EVIDENCE_MISSING`으로 실패했다.

## 3. 원본 산출물 다이제스트

원본 SF-1A 실행은 수정하지 않았다. 전체 28개 산출물 파일의 SHA-256과 검증
결과는 별도 amendment 출력 `hgeometry-amendment.json`의 `original_run.files`에
기록되어 있다. 고정 기준값은 다음과 같다.

- 원본 manifest: `r7-evidence/r7-sf1a-1gpk-001/sf1a-run/artifact_manifest.json`
- manifest SHA-256:
  `2156edc7d43b801fba4cbfe3107687801a20bb6223ba38931825fbbce199dbd3`

주요 원본 파일 다이제스트:

| 파일 | SHA-256 |
| --- | --- |
| `result.json` | `fb70da27e23d2fc95aafa4586e5a5d1dc373957725614c39924e5d3d5d01d4c9` |
| `approval.json` | `5fbccf78c6bcc3a1da09e363beaa15a543af51251469d5e8ec34e13348ca3c76` |
| `claim_receipt.json` | `b584371e617b0e9fbb075305a1cdca8d2a6b1c1bc344ad146032c5e658012eba` |
| `failure_ledger.json` | `204b4fc037f065cdecb0f7c94c646a9d2b1a96f29f7d1ce21b4924db6eb9d107` |
| `ligands/1gpk_159/topology.json` | `3f0a7c55df2061e97b651e8a8d23b945d8bd4de819d2df55bc19a6eb0222044c` |
| `ligands/1gpk_159/record.json` | `0b04d68a6d2377bc2b2b71b477deb314023378afb988bd5840b041d96a738148` |
| `ligands/1gpk_159/coordinates.npy` | `8c2027a6bac53425c8b6603e513272d2c9249b05c6140718496e92b088ca3322` |
| `ligands/1gpk_182/coordinates.npy` | `e5914c421199c7f3d32dca71ed6c23f6774465380f51dfae17259e08178fa9a8` |
| `ligands/1gpk_194/coordinates.npy` | `90ba6060495325391eadf7cd4b5e59df5b0352efe56030393e3d08751864efaf` |
| `ligands/1gpk_231/coordinates.npy` | `f71fc42ab1760d2ce7bb6a51f8e0897e1bbb00bc349a377cc983264ea06ae31e` |
| `receptor/coordinates.npy` | `9af48dc87f600e23733555ae5439fc91cb8a4378e5ad3cf1ed5083a27cf4bfe2` |
| `receptor/record.json` | `2795b4f504cf21d5293c34ae61b33b439f6b181c11967da74bba354ec95d890d` |
| `reference/coordinates.npy` | `7ce48fdaafa91b445a04ddb66d4cd36064687161c3dbeb878cbee4597c8b5d0f` |
| `reference/record.json` | `9f37fac32df10bd6264bb0c954ba67c095fea31a81cd0b752cbc341cb357fd8c` |
| `reference/topology.json` | `15846e23b7aea2f5dd020fdb5beee9f57bb1998f1cfc71c6e77eb270ffae50c3` |

원본 `result_sha256`은
`002eb62cade0e4c306464223f09942c79665c6d321337f4275a2a93a1e9e16e6`,
`failure_ledger_digest_sha256`은
`bdfdf95afa681b21a2ad54cf9f841d8a9b1adabe7c8d15a1c64aa0da6890b656`이다.
manifest에는 `file_digests` 28개와 `artifact_files` 28개가 있으며, Wave 12
도구가 28/28의 실제 파일 SHA-256을 다시 대조했다.

원 감사 번들도 보존한다. 고정한 파일 다이제스트는 다음과 같다.

| 파일 | SHA-256 |
| --- | --- |
| `wave11-sf1a/FILE-SHA.tsv` | `a08036ae3fc2cd4b03280a29b0ba55e454bb80ddefd102d0878cb3ff9b503d23` |
| `wave11-sf1a/README.md` | `fb78d291effe9bd828129b12182d07d814f4c8ba67f31b88fe867da7830319ee` |
| `wave11-sf1a/audit.json` | `e2a34851246fb92d845c9be7da3866b64d6bd8d5babacc38a88dd5d90ec3ce9b` |
| `wave11-sf1a/audit-stdout.json` | `e2a34851246fb92d845c9be7da3866b64d6bd8d5babacc38a88dd5d90ec3ce9b` |
| `wave11-sf1a/audit-summary.txt` | `31909c418b9e2b59713ffcd1f42bb9ce64aa3bd7b96a19c6b710615b911e5625` |
| `wave11-sf1a/pytest-wave11.txt` | `d7253109236e278acada478da5f7c5c31f8b4c3116ef1c3c079670eda612b25b` |
| `wave11-sf1a/ruff-wave11.txt` | `5b18764a3ac409af2bbfec2a8c1d4dd48a0c2e610932de4b08d75f5429a6fc46` |

## 4. 별도 사후 독립 재계산 amendment

원 감사 실패를 해소하거나 원 산출물을 변경하지 않고, 저장된 원본
토폴로지/좌표만으로 H geometry를 별도로 재계산해 증거로 남긴다.

- 도구: `tools/r7/audit_w11_hgeometry_amendment.py`
- 계약: `r7-w11-hgeometry-evidence-amendment/1.0.0`
  (감사 출력 계약: `r7-w11-hgeometry-amendment-audit/1.0.0`)
- 출력: `r7-evidence/independent-review/wave12/hgeometry-amendment/hgeometry-amendment.json`
- amendment 전용 manifest:
  `r7-evidence/independent-review/wave12/hgeometry-amendment/FILE-SHA.tsv`
- 입력: 저장된 SF-1A 산출물만 사용. CASF/PDB/SDF는 열지 않고 native scorer를
  호출하지 않는다.
- 기준: `hydrogen-geometry/1.0.0`, X-H 결합 길이 허용 0.10 Å, H-X-H 각도 허용
  12.0°, 비결합 H-H 최소 접촉 1.20 Å.

사후 재계산 결과(후보별):

| 후보 | H | heavy | 위반 수 | 최대 결합 길이 편차 (Å) | 최소 H-H 접촉 (Å) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `1gpk_159` | 19 | 18 | 0 | 0.020027772214057826 | 1.5977323659958005 |
| `1gpk_182` | 19 | 18 | 0 | 0.020032806311461426 | 1.681905898170652 |
| `1gpk_194` | 19 | 18 | 0 | 0.02002795371150201 | 1.5643107898745652 |
| `1gpk_231` | 19 | 18 | 0 | 0.020055926290823756 | 1.6819946300097377 |

이 재계산은 원 감사가 이미 계산한 값과 일치하며, 저장 산출물에 증거가 없다는
사실을 바꾸지 않는다. **원 감사 상태는 여전히 FAIL이다.** 이 JSON은 원
번들·원 실행 디렉터리에 쓰지 않으며, 별도 manifest로 관리해 원 증거와
분리한다.

## 5. 정책 (명시)

- SF-1A를 재실행하지 않는다.
- 원 감사 FAIL을 소급 PASS로 바꾸지 않는다.
- 기존 receipt/approval/result/failure ledger와 원 산출물을 변경하지 않는다.
- 사후 재계산은 별도 amendment로만 관리하며, 자체 manifest를 가진다.
- 원 Wave 11 감사와 원 SF-1A 실행의 다이제스트가 달라지면 amendment 감사는
  FAIL한다.

## 6. 향후 실행에서 영속화해야 할 것

향후 SF-1A 준비 실행은 후보별 H geometry 상태를 저장 산출물에 명시적으로
남겨야 한다.

1. `ligands/<cid>/record.json`(및 `source_record`)에
   `hydrogen_geometry` 상태를 저장한다.
   - `contract: "hydrogen-geometry/1.0.0"`
   - `accepted`, `violation_count`, `hydrogen_count`, `heavy_atom_count`
   - `maximum_bond_length_deviation_angstrom`,
     `minimum_hydrogen_contact_angstrom`
   - 위반 목록(있는 경우 빈 목록 포함)
2. 같은 상태를 `result.json` 후보 행, `candidate_arrays/<cid>.json`,
   `progress.json`에도 전파한다.
3. 명시적 SF-1B/SF-1C 호출 카운터를 저장한다.
   - `sf1b_called: false`, `sf1c_called: false`를 result/claim 증거에 기록
   - Wave 11 경고 `SF1BC_NO_EXPLICIT_COUNTERS` 해소 목적
4. 기존 SF-1A 산출물은 재사용하지 않는다. 영속화 요건을 갖춘 새 실행 산출물
   또는 새 run id로 대체한다.

## 7. 재현 및 검증

```bash
cd /home/betelgeuze/분자동역학/.worktrees/r6

python3 tools/r7/audit_w11_hgeometry_amendment.py \
  --json-out r7-evidence/independent-review/wave12/hgeometry-amendment/hgeometry-amendment.json

python3 -m pytest -q \
  tests/unit/test_r7_independent_wave12_hgeometry_amendment.py

python3 -m ruff check \
  tools/r7/audit_w11_hgeometry_amendment.py \
  tests/unit/test_r7_independent_wave12_hgeometry_amendment.py

python3 tools/r7/validate_r7_evidence.py \
  --manifest r7-evidence/independent-review/wave12/hgeometry-amendment/FILE-SHA.tsv
```

## 8. 미해결 사항

- 원 Wave 11 감사는 설계상 계속 FAIL이다. 이 amendment는 결측 증거의 사후
  재계산 기록일 뿐, 원 산출물에 저장 증거를 추가하지 않는다.
- `SF1BC_NO_EXPLICIT_COUNTERS` 경고는 원 증거에서 그대로 남아 있다. 앞으로의
  실행에서 명시적 카운터를 저장해야 해소된다.
- 원본 SF-1A의 재실행·재감사는 별도 Wave/승인에서만 수행한다.
