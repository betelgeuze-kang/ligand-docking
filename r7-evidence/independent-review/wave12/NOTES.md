# Wave 12 Independent QA Notes (Agent C)

## 범위

- 원본 Wave 11 SF-1A 산출물 (`r7-evidence/r7-sf1a-1gpk-001/sf1a-run`)은 읽기만 했다.
- 원본 Wave 11 독립 감사 번들 (`r7-evidence/independent-review/wave11-sf1a/`)은 수정하지 않았다.
- 제품 소스는 수정하지 않았다. 작성한 파일은 감사 도구, 테스트, 문서, 이 증거 번들뿐이다.
- NativeScorerV1 호출 0회, 실제 CASF 로드 없음, docking/minimization 없음.
- 커밋/병합/푸시 없음.

## 산출물

- `tools/r7/audit_sf1b_reentry_w12.py`: 저장된 SF-1A 산출물에 대한 독립 SF-1B audit
  (manifest 무결성, 후보 순서, ligand atom count/charge/topology/H-parent/reference binding,
  SF-1B preconditions, 순수 변환 함수를 이용한 context/proposal identity 재계산 및 무결성).
- `tests/unit/test_r7_independent_wave12_sf1b.py`: 합성 SF-1A run 및 tamper fixture 테스트.
  좌표 1-bit, 결합 차수, 형식 전하, H-parent, 동일 atom 수 후보 스왑, receptor 스왑,
  reference 좌표 변경, 부분 산출물, cross-candidate mix를 검출한다.
- `tools/r7/audit_w11_hgeometry_amendment.py`: 원 SF-1A run과 Wave 11 audit FAIL의
  불변성 확인 + 저장 산출물 기반 H geometry 별도 사후 재계산.
- `tests/unit/test_r7_independent_wave12_hgeometry_amendment.py`: amendment 감사 테스트.
- `docs/r7/R7-W11-HGEOMETRY-EVIDENCE-AMENDMENT.md`: Wave 11 결측 증거 amendment 문서.
- `audit-sf1b-reentry.json`: 실제 저장 SF-1A run에 대한 SF-1B 감사 JSON.
- `audit-sf1b-reentry-summary.txt`: SF-1B 감사 요약.
- `reentry-sf1b.json`: 저장 산출물만으로 생성한 SF-1B reentry payload
  (`r7-sf1b-reentry/1.0.0`).
- `hgeometry-amendment/hgeometry-amendment.json`: H geometry amendment 감사 JSON.
- `hgeometry-amendment/FILE-SHA.tsv`: amendment 전용 manifest.
- `pytest.log`, `ruff.log`: 대상 테스트/정적 검사 로그.
- `FILE-SHA.tsv`: 이 Wave 12 번들 및 관련 도구/테스트/문서의 SHA-256 목록
  (관례상 manifest 자신은 포함하지 않음).

## 실행 결과

- SF-1B 감사: **PASS**, exit 0, failures 0, 경고 1건
  (`SF1BC_NO_EXPLICIT_COUNTERS`). 후보 4개, manifest SHA-256
  `2156edc7d43b801fba4cbfe3107687801a20bb6223ba38931825fbbce199dbd3`.
  순수 reentry rebuild 및 저장 `reentry-sf1b.json`과의 비교가 모두 통과했다.
- H geometry amendment 감사: **PASS**, exit 0. 원 SF-1A manifest 불변,
  산출물 28/28 파일 불변, 파일 집합 불변, 원 산출물 내 H geometry 증거 부재 확인,
  Wave 11 번들 7/7 파일 고정 다이제스트 일치, 원 감사 FAIL/exit 3 및
  4개 `HYDROGEN_GEOMETRY_EVIDENCE_MISSING` + 경고 보존 확인.
  후보 4개 사후 재계산 모두 H 19 / heavy 18 / 위반 0 / `accepted=true`.
- 테스트: **16 passed** (SF-1B 12개 + amendment 4개).
- ruff: **All checks passed!**

## 검증 명령

```bash
cd /home/betelgeuze/분자동역학/.worktrees/r6

python3 tools/r7/audit_sf1b_reentry_w12.py \
  --run-dir r7-evidence/r7-sf1a-1gpk-001/sf1a-run \
  --expected-manifest-sha256 2156edc7d43b801fba4cbfe3107687801a20bb6223ba38931825fbbce199dbd3 \
  --reentry-json r7-evidence/independent-review/wave12/reentry-sf1b.json \
  --json-out r7-evidence/independent-review/wave12/audit-sf1b-reentry.json

python3 tools/r7/audit_w11_hgeometry_amendment.py \
  --json-out r7-evidence/independent-review/wave12/hgeometry-amendment/hgeometry-amendment.json

python3 -m pytest -q \
  tests/unit/test_r7_independent_wave12_sf1b.py \
  tests/unit/test_r7_independent_wave12_hgeometry_amendment.py

python3 -m ruff check \
  tools/r7/audit_sf1b_reentry_w12.py \
  tools/r7/audit_w11_hgeometry_amendment.py \
  tests/unit/test_r7_independent_wave12_sf1b.py \
  tests/unit/test_r7_independent_wave12_hgeometry_amendment.py

python3 tools/r7/validate_r7_evidence.py \
  --manifest r7-evidence/independent-review/wave12/FILE-SHA.tsv

python3 tools/r7/validate_r7_evidence.py \
  --manifest r7-evidence/independent-review/wave12/hgeometry-amendment/FILE-SHA.tsv
```

## 미해결/갭

1. 원 Wave 11 감사는 여전히 FAIL이다. 이 Wave 12는 사후 재계산을 별도
   amendment로 기록했을 뿐이며, 원 산출물에 저장 H geometry 상태를 추가하거나
   소급 PASS를 부여하지 않는다.
2. `SF1BC_NO_EXPLICIT_COUNTERS` 경고는 원 증거에 그대로 남아 있다. 향후 SF-1A
   실행이 명시적 SF-1B/SF-1C 카운터와 H geometry 상태를 영속화해야 해소된다.
3. SF-1B 감사는 실제 Wave 11 run의 고정 다이제스트/레시피 상수에 결박되어 있다.
   합성 테스트는 합성 fixture 값으로 기대 상수를 monkeypatch해 검증한다.
4. SF-1B 감사는 재계산된 context/proposal identity가 저장 산출물 입력 변조에
   대해 fail-closed임을 합성 변조 테스트와 순수 함수 테스트로 확인했다.
   단, 실제 scorer 호출이나 docking은 수행하지 않는다.
