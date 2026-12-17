# R7-1A 입력 검증 실행 요청서 (정적·채점 0)

요청 2026-12-14 · **실행 승인 대기** · 역직렬화 0 · scorer 0 · evaluator 104회 유지

## 1. 목적

동결 매니페스트(`R7-0-INPUT-MANIFEST-FROZEN.tsv`)와 실제 저장 파일 370개를 **바이트
단위로 대조**해 R7-0 입력 동결을 실행 가능한 형태로 확정한다.

## 2. 범위

| 항목 | 내용 |
| --- | --- |
| 대상 | `data/public_benchmarks/pdbbind_casf_pose_affinity/data_5_sdf/` 370파일 |
| 동작 | 존재·크기·SHA256·header8 비교, 중복 그룹 재계산, 분모표 생성 |
| 금지 | pickle 역직렬화, RDKit import, 분자 로딩, 파이프라인 호출, 채점, 파일 수정 |
| 산출 | `r7-evidence/r7-0/R7-1A-INPUT-VALIDATION-RESULT.tsv`, 로그, 요약 |

## 3. 실행안 (승인 시 그대로 사용)

```bash
# read-only, 저장소 코드 미호출
python3 -I <<'PY'
import hashlib, sys
from pathlib import Path
root = Path("data/public_benchmarks/pdbbind_casf_pose_affinity/data_5_sdf")
rows = [l for l in Path("docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv").read_text().splitlines() if not l.startswith("#")]
bad = []
for line in rows:
    target, name, sha, size, header, *_ = line.split("\t")
    path = root / name
    data = path.read_bytes()
    ok = (hashlib.sha256(data).hexdigest() == sha and len(data) == int(size)
          and data[:8].hex() == header)
    if not ok: bad.append(name)
print("checked", len(rows), "mismatches", len(bad), bad[:5])
sys.exit(1 if bad else 0)
PY
```

- 실제 구현 시 결과 TSV를 함께 생성하며, **바이트만 읽음**(역직렬화 없음).
- 격리: 읽기 전용, 네트워크 불사용, 프로젝트 모듈 import 없음, 시간 상한 10분.

## 4. 합격 기준

1. 370/370 SHA256·크기·header8 일치.
2. 중복 그룹 7개 재확인(참조 별칭 5 + 번호 중복 2).
3. 분모: 원본 360, 바이트 고유 358 (1gpk 64/2xb8 69/3b27 71/4ivc 71/3uo4 83).
4. 불일치 0. 1건이라도 발생 시 해당 표적 중단·기록(매니페스트 수정은 별도 승인).

## 5. 비용·상태

- 예상 wall: 2–5분(370파일, 총 ~1 MB 해시).
- scorer 호출 0, evaluator 0, 분자 로딩 0.
- 실행 후에도 R7-1B(재채점)·R7-1C(엔진 검색)는 **별도 승인**.

## 6. 승인 요청

| 항목 | 승인 여부 |
| --- | --- |
| 위 스크립트의 정적 실행 | 대기 |
| 결과 TSV·로그 저장(`r7-evidence/r7-0/`) | 대기 |
| pickle 역직렬화 | **미승인(별도 심의)** |
| 채점·도킹·최소화 | **미승인** |
