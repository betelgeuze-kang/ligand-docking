# Phase 2.1 — 설치·권한·CLI 계약 통합

상태: 로컬 통합 완료. 원격 push/PR/merge는 수행하지 않았다.

기준: `1851d8a7a1645dea9d20f2ae9340b2243774a2b5` (PR #644 merge).
통합 작업본: `/home/betelgeuze/Documents/ligand-docking-phase2-1`,
branch `agent/refactor-phase2-1`.

## 1. 이번 라운드의 목표

1. facade/CLI의 권한 경계를 읽기 전용 기본값과 명시적 실행 opt-in으로
   명확히 한다.
2. root product wheel과 Engine v2 wheel의 파일·설정 자산·console script
   소유권을 정리한다.
3. CLI 예제·인수 전달·공통 오류 계약과 `RunRequest`/`RunReceipt` 검증을
   문서와 테스트에 고정한다.

새 도킹 알고리즘, 새 채점 기능, 제품 실행, 물리 계산은 이번 범위에 포함하지
않았다.

## 2. 반영 내용

### W1 — 권한 경계

- `betelgeuze_app/facade.py`와 `cli.py`에 `allow_execution` 경계를 추가했다.
- 기본값은 읽기 전용이다. `engine-v2 verify-result`/`verify-bundle`은
  `--output`이 없을 때만 기본 위임된다.
- 쓰기, standalone 명령, docking 실행, 알 수 없는 dispatch 명령은 facade
  옵션 `--allow-execution`이 있어야 한다.
- capability의 `claim_safe`, `scientific_validation`, `customer_execution`
  류 플래그는 계속 `False`이며 실행 허용과 과학적 검증을 혼동하지 않는다.
- 상세: `permissions.md`.

### W2 — 패키징

- root `pyproject.toml`: `config*` package discovery와
  `product_capability_matrix.yaml` package-data를 추가했다.
- `betelgeuze-dock`은 product dispatcher
  (`betelgeuze_product.docking_cli:main`)가 소유한다.
- Engine wheel에서 중복 `betelgeuze-dock`을 제거하고, standalone 명령을
  보존하기 위해 고유 이름
  `betelgeuze-engine-v2-standalone = betelgeuze_engine_v2.standalone_cli:main`
  을 추가했다. `betelgeuze-engine-v2` canonical dispatch는 유지한다.
- `tools/verify_phase2_1_packaging.py`는 선언·wheel 자산·console script·
  설치 `pip --target` smoke를 정적으로/로컬에서 검증한다.
- 상세: `packaging.md`.

### W3 — CLI·계약

- CLI pass-through를 argparse 이전에 처리하여 receiver 토큰 순서와
  `--help`/오류 소유권을 보존했다.
- 두 도움말 표면이 같은 pass-through 명령을 노출하고, receiver 오류는
  facade 오류로 바꾸지 않는다.
- `RunRequest`/`RunReceipt` 검증과 schema/golden 계약을 보강했다.
- 상세: `contracts-cli.md`와 `docs/refactoring/phase-2/facade.md`.

### MAIN 통합

- W1/W2/W3 커밋을 `agent/refactor-phase2-1`에 순서대로 통합했다.
- W3 적용 시 `betelgeuze_app/cli.py` 충돌을 해소하여 pass-through의 토큰
  보존과 W1 권한 경계를 함께 유지했다.
- W3의 인수 전달 테스트는 standalone 호출에 `--allow-execution`을 명시하도록
  조정했다.
- Engine-only 설치에서 standalone 명령이 사라지지 않도록 고유 script alias,
  packaging 검증, 공개 API 문서 예시를 함께 반영했다.

## 3. 검증 결과

### 통합 테스트

통합 작업본에서 아래 8개 영역을 실행했다.

```text
138 passed in 3.26s
```

포함 영역: facade golden, permission boundary, CLI compatibility, facade
contracts, Phase 2.1 packaging, product capability matrix, product CLI,
product capability surface.

개별 작업본 기록은 W1 `48 passed`, W2 `57 passed`, W3 `102 passed`였다.
통합본은 중복을 제거한 합집합으로 138개를 실행하였다.

### 패키징 검증

`python3 tools/verify_phase2_1_packaging.py --output-dir /tmp/w2-verify-integration`
실행 결과:

- `ok: true`, `errors: []`
- root wheel: `config/product_capability_matrix.yaml` 존재 및 source와 byte-identical
- install smoke: `install_smoke.errors: []`
- root scripts 8개, engine scripts 2개
- root/engine script 중복 0개
- root wheel의 `betelgeuze_engine_v2/`: 190 files
- `betelgeuze-engine-v2` canonical dispatch 유지

별도 Engine wheel canonical build는 W2 환경에서 필수 setuptools/wheel 버전
부재로 실행하지 않았고, metadata inspection용 staging build만 확인했다.
root wheel 수정본은 실제 빌드·설치 smoke까지 통과했다.

## 4. 남은 위험과 후속

1. **Engine v2 파일 ownership 중복:** root product wheel과 Engine wheel이
   `betelgeuze_engine_v2/` 190개 파일을 byte-identical로 중복 포함한다.
   구조적 분리는 standalone/Docker/CI 설치 경로와 함께 설계해야 하므로 이번
   라운드에서 하지 않았다.
2. **Engine-only 기존 스크립트:** 이전 `betelgeuze-dock`을 Engine wheel에서
   호출하던 자동화는 `betelgeuze-engine-v2-standalone`으로 전환해야 한다.
3. **완전 격리 설치:** 새 venv/clean container에서의 전체 wheel 설치·import는
   아직 하지 않았다. root wheel의 `pip --target` smoke는 통과했다.
4. **Engine/canonical 빌드:** `setuptools==75.8.2`, `wheel==0.45.1`이 있는
   환경에서 Engine wheel canonical build를 별도로 확인해야 한다.
5. **성능/벤치마크 config JSON:** root/Engine wheel에 포함하지 않았다. 설치
   환경에서의 필요 여부와 계약은 후속 결정이다.
6. **3차 manifest 오류:** 지시서가 지목한 단일 대상은 특정할 수 없어 UNKNOWN
   으로 둔다. W1 Round3 `base_sha_correction` 후보와 W2 Round3
   `initial_failure_evidence.log_sha256` 정정 후보를 packaging.md에 기록했다.

## 5. 변경 파일

- `betelgeuze_app/capabilities.py`
- `betelgeuze_app/cli.py`
- `betelgeuze_app/contracts.py`
- `betelgeuze_app/facade.py`
- `pyproject.toml`
- `packaging/engine-v2/pyproject.toml`
- `tools/verify_phase2_1_packaging.py`
- `tests/golden/test_betelgeuze_app_facade.py`
- `tests/unit/test_betelgeuze_app_cli_compat.py`
- `tests/unit/test_betelgeuze_app_contracts.py`
- `tests/unit/test_betelgeuze_app_facade_permissions.py`
- `tests/unit/test_phase2_1_packaging.py`
- `docs/engine_v2_public_api.md`
- `docs/refactoring/contracts/run-receipt.schema.json`
- `docs/refactoring/phase-2/facade.md`
- `docs/refactoring/phase-2.1/README.md` (this file)
- `docs/refactoring/phase-2.1/contracts-cli.md`
- `docs/refactoring/phase-2.1/packaging.md`
- `docs/refactoring/phase-2.1/permissions.md`

원격 저장소·PR·CI·제품 실행은 변경하지 않았다.
