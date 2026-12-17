# Wave 11 독립 QA: SF-1A 저장 산출물 감사

## 범위

- 작업 위치: `/home/betelgeuze/분자동역학/.worktrees/r6`
- 대상: SF-1A preparation runner가 저장한 산출물 디렉터리
  (`r7-evidence/r7-sf1a-1gpk-001/sf1a-run`)
- 원본 CASF/PDB/SDF/pickle 입력은 열지 않았다. 감사 도구는 저장 산출물과 JSON/NPY만 읽는다.
- 제품 코드는 수정하지 않았다. 신규 감사 도구, 단위 테스트, 이 증거 번들만 작성했다.

## 산출물

- `tools/r7/audit_sf1a_run_artifacts.py`: 읽기 전용 정적 감사기
  - 종료 코드: `0` PASS, `2` invalid input (실행 디렉터리/매니페스트 없음, 매니페스트 JSON 파손),
    `3` audit failure
  - 사용법: `python3 tools/r7/audit_sf1a_run_artifacts.py <RUN_DIR> [--json-out <PATH>]`
  - JSON 보고서는 표준출력, 사람용 요약은 표준오류로 출력한다.
- `tests/unit/test_r7_independent_wave11_audit.py`: tmp_path 합성 fixture 전용 단위 테스트
- `audit.json`: 실제 SF-1A 실행에 대한 JSON 보고서
- `audit-summary.txt`: 실제 실행에 대한 사람용 요약
- `pytest-wave11.txt`, `ruff-wave11.txt`: 테스트/정적 검사 로그
- `FILE-SHA.tsv`: 이 감사 번들 및 도구/테스트의 SHA-256 목록

## 감사 항목

- `artifact_manifest.json`의 `complete=true`, 고정 후보 4개
  (`1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231`)와 `artifact_files`/`file_digests` 일치,
  실제 파일 SHA-256/크기 검증
- 후보별 저장 토폴로지/레코드/좌표 일관성: 원자 37개, heavy 18개, H 19개,
  조성 `C15H19N2O`, 형식 전하 합 `+1`, 원자 순서, H-parent 매핑, 유한 float64 좌표,
  sanitization/hybridization 정책, H geometry 상태
- 공통 receptor/reference 레코드 및 후보 간 동일성, pocket 정의, `preparation_binding_sha256`
- `claim_receipt`, `failure_ledger`, `progress`, `candidate_arrays`, `receptor_reference`
- supervisor 결과와 evaluator before/after `104`, `scorer_called=false`, SF-1B/C 호출 0
- 합성 fixture 변조 검출: 좌표 1-bit 변경, 결합 차수, 형식 전하, H-parent, 후보 스왑,
  수용체 스왑, 참조 좌표 변경, 부분/불완전 입력

## 실제 실행 결과

- 감사 종료 코드: **3 (FAIL)**
- 검증된 산출물 파일: **28/28**
- evaluator 호출: before **104**, after **104**
- SF-1B/SF-1C 호출: **0 / 0** (`scorer_called=false`)
- 후보별 독립 H geometry 재계산: 4개 후보 모두 위반 0건
  (최대 결합 길이 편차 약 0.02003 Å, 최소 H-H 접촉 1.564–1.682 Å)
- 감사 실패 4건: 각 후보에서 **저장된 hydrogen-geometry 상태가 없음**
  (`HYDROGEN_GEOMETRY_EVIDENCE_MISSING`).
  레코드, source_record, 결과 행, candidate arrays, progress 어디에도
  `hydrogen-geometry/1.0.0` 계약의 영속화된 상태/판정이 없다.
  독립 재계산은 통과하지만, 요구사항은 저장 산출물에 그 상태가 남아 있는 것이다.
- 경고 1건: `SF1BC_NO_EXPLICIT_COUNTERS` — 명시적 `sf1b_called`/`sf1c_called`
  필드가 없어 `scorer_called=false`와 evaluator 카운터 불변으로만 확인했다.

## 재현 명령

```bash
cd /home/betelgeuze/분자동역학/.worktrees/r6
python3 tools/r7/audit_sf1a_run_artifacts.py r7-evidence/r7-sf1a-1gpk-001/sf1a-run \
  --json-out r7-evidence/independent-review/wave11-sf1a/audit.json

python3 -m pytest -q tests/unit/test_r7_independent_wave11_audit.py
python3 -m ruff check tools/r7/audit_sf1a_run_artifacts.py \
  tests/unit/test_r7_independent_wave11_audit.py

python3 tools/r7/validate_r7_evidence.py \
  --manifest r7-evidence/independent-review/wave11-sf1a/FILE-SHA.tsv
```

## 미해결 사항

1. 제품의 SF-1A 저장 산출물에 후보별 hydrogen-geometry 상태를 영속화해야 한다.
   현재 감사기는 이를 필수 증거로 요구하므로 실제 실행은 계속 FAIL이다.
2. SF-1B/SF-1C 비호출을 명시적으로 남기는 카운터 필드가 있으면 좋다.
   현재는 evaluator 카운터 불변과 `scorer_called=false`에 의존한다.
