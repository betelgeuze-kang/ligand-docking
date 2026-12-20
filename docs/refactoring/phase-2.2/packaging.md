# Phase 2.2 packaging: Engine CI 명령 호환성과 소유권 검증

## 범위와 기준

이 문서는 Phase 2.2 W2 레인(`agent/refactor-phase2-2-w2`, base
`c2d4638bc6896b70a17747283dcd53b221954cf9`)의 Engine standalone 명령 호환성,
wheel/설치 소유권, canonical Engine wheel 재현, root/Engine 중복 파일 재산출
결과를 기록한다.

- 실제 docking/product 실행은 하지 않았다. Engine wheel 설치는 격리된 임시
  venv에서만 수행했고, CLI 실행은 `--help`와 합성 fixture를 사용하는 기존
  packaging smoke에 한정했다.
- Phase 2.1 worktree와 다른 작업본, W1/W3 소유 `betelgeuze_app` 코드는
  수정하지 않았다.
- 원격 push, merge, PR 생성, CI 수동 실행은 하지 않았다.

## 콘솔 스크립트 소유권

두 pyproject와 실제 wheel metadata/설치된 `bin/`을 정적으로 대조한 결과는
다음과 같다.

| 명령 | 소유 distribution | pyproject 정의 | 실제 대상 | Phase 2.2 처리 |
|---|---|---|---|---|
| `betelgeuze-engine-v2` | `betelgeuze-engine-v2` | `packaging/engine-v2/pyproject.toml:32` | `betelgeuze_engine_v2.cli_dispatch:main` | Engine 소유 유지 |
| `betelgeuze-engine-v2-standalone` | `betelgeuze-engine-v2` | `packaging/engine-v2/pyproject.toml:33` | `betelgeuze_engine_v2.standalone_cli:main` | smoke/CI 대상을 새 이름으로 정렬 |
| `betelgeuze-dock` | `betelgeuze-md-product` | root `pyproject.toml:20` | `betelgeuze_product.docking_cli:main` | product 소유 유지, Engine에서 제거된 상태 확인 |

확인된 사실:

- Root wheel에는 `betelgeuze-dock`이 있고 Engine의 두 명령은 없다.
- Engine wheel에는 `betelgeuze-engine-v2`와
  `betelgeuze-engine-v2-standalone`이 있고 `betelgeuze-dock`은 없다.
- Engine-only venv에는 두 Engine 명령만 설치됐고 `betelgeuze-dock`은 없었다.
- Product-only venv에는 `betelgeuze-dock`을 포함한 root 소유 명령이 설치됐고
  두 Engine 명령은 없었다.

## 변경 내용

### 1. Engine standalone smoke 대상 수정

`tools/run_engine_v2_standalone_cli_wheel_smoke.py`는 더 이상
`betelgeuze-dock` entrypoint를 찾지 않는다.

- `tools/run_engine_v2_standalone_cli_wheel_smoke.py:23`에
  `ENGINE_STANDALONE_CLI = "betelgeuze-engine-v2-standalone"`을 정의했다.
- `installed_cli_path()` (`tools/run_engine_v2_standalone_cli_wheel_smoke.py:124-128`)가
  실행 중인 Python의 `bin/`에서 새 standalone 스크립트를 계산한다.
- `run()`은 `installed_cli_path()`로 CLI를 찾고, 누락 시
  `installed betelgeuze-engine-v2-standalone entry point is missing`으로
  실패한다 (`tools/run_engine_v2_standalone_cli_wheel_smoke.py:138-142`).
- `_run()`의 실패 메시지는 실제 CLI 이름을 사용한다
  (`tools/run_engine_v2_standalone_cli_wheel_smoke.py:106-121`).

### 2. 정적 소유권 검사 도구

`tools/verify_engine_v2_command_ownership.py`를 추가했다. 기본 실행은 다음을
검사하며, 누락/불일치는 0이 아닌 종료 코드와 `errors` JSON으로 실패한다.

- 두 pyproject의 script 표와 기대 target (`validate_declared_scripts`,
  `tools/verify_engine_v2_command_ownership.py:68`).
- 실제 Engine/root wheel의 `.dist-info/entry_points.txt`와 금지 명령
  (`validate_engine_wheel` `:146`, `validate_root_wheel` `:167`).
- 설치된 Engine-only/product-only venv의 `bin/`과 distribution metadata
  (`validate_engine_install` `:215`, `validate_product_install` `:259`).
- smoke tool이 `betelgeuze-engine-v2-standalone`을 사용하고
  `betelgeuze-dock`을 참조하지 않는지 (`validate_smoke_tool` `:308`).
- package workflow가 두 Engine 명령 설치 확인, `betelgeuze-dock` 부재 확인,
  standalone `--help` 호출을 포함하는지와 main workflow의 smoke 경로
  (`validate_workflows` `:323`).

사용 예:

```bash
python3 tools/verify_engine_v2_command_ownership.py \
  --engine-wheel <artifact>/engine-dist-a/betelgeuze_engine_v2-0.2.0rc5-py3-none-any.whl \
  --root-wheel <artifact>/root-dist/betelgeuze_md_product-0.1.0-py3-none-any.whl \
  --engine-venv /tmp/w2-phase2-2-install-venv \
  --product-venv /tmp/w2-phase2-2-product-venv
```

실제 검증 결과는 `ok: true`, `errors: []`였고, wheel 두 개와 설치 venv 두 개의
scripts가 모두 기대와 일치했다. JSON은
`/home/betelgeuze/Documents/ligand-docking-phase2-2-artifacts.QUY2yh/W2/ownership-verification.json`
에 보존했다.

### 3. 테스트

`tests/unit/test_phase2_2_command_ownership.py:25-195`에 10개 테스트를
추가했다.

- pyproject ownership, synthetic Engine/root wheel, Engine-only/product-only
  venv, smoke CLI 경로/실패 메시지, workflow 누락 감지, CI sparse-checkout과
  Python 3.10용 `tomli` pin을 검증한다.
- 실행 결과: 아래 "검증 결과" 참조. 기존 테스트는 삭제·약화하지 않았다.

### 4. CI workflow

`.github/workflows/ci-engine-v2-package.yml`을 수정했다.

- sparse checkout에 `tools/run_engine_v2_standalone_cli_wheel_smoke.py`,
  `tools/verify_engine_v2_command_ownership.py`, root `pyproject.toml`을
  추가하고, 검증기가 읽는 main workflow도 포함했다
  (`.github/workflows/ci-engine-v2-package.yml:48-51`).
- wheel 빌드 후 ownership 정적 검사 단계를 추가했다
  (`.github/workflows/ci-engine-v2-package.yml:99-101`).
- 설치 확인에 standalone 존재와 `betelgeuze-dock` 부재를 추가했다
  (`.github/workflows/ci-engine-v2-package.yml:119-120`).
- 설치된 standalone CLI의 `--help`를 추가했다
  (`.github/workflows/ci-engine-v2-package.yml:210`).
- 검증기가 Python 3.10에서도 동작하도록 `tomli==2.0.1`을 기존 pinned
  dependency 목록에 추가했다 (`.github/workflows/ci-engine-v2-package.yml:72`).

`.github/workflows/ci-engine-v2-main.yml`은 smoke tool 경로가 그대로이므로
경로를 바꾸지 않았다. smoke 호출은
`.github/workflows/ci-engine-v2-main.yml:1012`에서 같은 tool을 실행하고,
tool이 내부적으로 새 standalone entrypoint를 찾는다. 관련 경로 필터/컴파일
참조도 lines 101, 334, 625에서 같은 tool을 가리킨다.

## Canonical Engine wheel 빌드 재현

Phase 2.1 문서(`docs/refactoring/phase-2.1/packaging.md:18-21,259-261`)는
canonical Engine 빌드가 `setuptools==75.8.2`, `wheel==0.45.1`을 요구하지만
당시 host에 없어 실행하지 못했다고 기록했다. 이번 라운드에서는 해당 버전을
고정한 임시 빌드 venv를 만들어 `--no-isolation` 빌드를 재현했다.

실행한 명령:

```bash
cd /home/betelgeuze/Documents/ligand-docking-phase2-2-w2
python3 -m venv /tmp/w2-phase2-2-build-venv-repro
/tmp/w2-phase2-2-build-venv-repro/bin/python -m pip install \
  'build==1.2.2.post1' 'setuptools==75.8.2' 'wheel==0.45.1'
/tmp/w2-phase2-2-build-venv-repro/bin/python \
  tools/build_engine_v2_wheel.py \
  --repository-root . \
  --output-dir \
  /home/betelgeuze/Documents/ligand-docking-phase2-2-artifacts.QUY2yh/W2/engine-dist-repro
```

결과:

- `betelgeuze_engine_v2-0.2.0rc5-py3-none-any.whl` 생성 (195 members,
  1,332,092 bytes).
- sha256:
  `4a96019eac0c01445968830c354ba3bbbbf9a54e969304c0063bc9ebf400a69b`.
- 동일 명령으로 만든 `engine-dist-a`, `engine-dist-b`, `engine-dist-repro`의
  wheel이 모두 바이트 동일했다 (`cmp` 성공).
- wheel의 `entry_points.txt`:

```text
[console_scripts]
betelgeuze-engine-v2 = betelgeuze_engine_v2.cli_dispatch:main
betelgeuze-engine-v2-standalone = betelgeuze_engine_v2.standalone_cli:main
```

- 빌드 venv에는 `build 1.2.2.post1`, `setuptools 75.8.2`, `wheel 0.45.1`,
  `packaging 26.4`, `pyproject_hooks 1.3.3`, `tomli 2.5.0`이 설치됐다.
- 이 빌드는 host Python 3.10.12에서만 확인했다. Engine의
  `requires-python = ">=3.10,<3.13"` 중 3.11/3.12 빌드는 미검증이다.

증거 파일:
`build-venv-install.log`, `build-venv-repro-packages.txt`,
`build-engine-repro.log`, `engine-dist-repro/`, `engine-wheel-sha256.txt`.

## 격리 설치와 실행 검증

### Engine-only venv

```bash
python3 -m venv --system-site-packages /tmp/w2-phase2-2-install-venv
/tmp/w2-phase2-2-install-venv/bin/python -m pip install --no-deps \
  /home/betelgeuze/Documents/ligand-docking-phase2-2-artifacts.QUY2yh/W2/engine-dist-a/betelgeuze_engine_v2-0.2.0rc5-py3-none-any.whl
/tmp/w2-phase2-2-install-venv/bin/python -m pip show betelgeuze-engine-v2
/tmp/w2-phase2-2-install-venv/bin/betelgeuze-engine-v2 --help
/tmp/w2-phase2-2-install-venv/bin/betelgeuze-engine-v2-standalone --help
```

결과:

- 설치 exit 0. `pip show`에서
  `Location: /tmp/w2-phase2-2-install-venv/lib/python3.10/site-packages`,
  `Requires: cryptography, numpy, torch` 확인.
- `bin/`에는 `betelgeuze-engine-v2`, `betelgeuze-engine-v2-standalone`만
  있고 `betelgeuze-dock`은 없음을 확인했다.
- 두 명령 모두 `--help` exit 0. canonical 명령은
  `dock-canonical`, `pocket-from-reference`, `verify-result`,
  `verify-bundle`을 표시했다.
- **잔여 위험:** standalone `--help`의 usage/prog는 여전히
  `usage: betelgeuze-dock`으로 표시된다. 원인은 Engine 소스의
  `betelgeuze_engine_v2/standalone_cli.py:83`의
  `STANDALONE_CLI_ID = "betelgeuze-dock/1.0.0"`와
  `standalone_cli.py:2291`의 `prog="betelgeuze-dock"`이다. 이 파일은 이번
  허용 수정 범위 밖이며 과학/Engine CLI 계약 문자열일 수 있어 변경하지 않았다.
  실행 entrypoint 소유권은 정상이나 사용자 도움말과 receipt 식별자의 레거시
  이름은 후속 CLI 계약 정리에서 수정해야 한다.

### 합성 standalone smoke

Engine-only venv에서 `betelgeuze-dock`이 없는 상태로 기존 smoke tool을
실행했다.

```bash
cd /tmp
/tmp/w2-phase2-2-install-venv/bin/python \
  /home/betelgeuze/Documents/ligand-docking-phase2-2-w2/tools/run_engine_v2_standalone_cli_wheel_smoke.py \
  --work-dir \
  /home/betelgeuze/Documents/ligand-docking-phase2-2-artifacts.QUY2yh/W2/smoke-work \
  --forbid-import-root /home/betelgeuze/Documents/ligand-docking-phase2-2-w2
```

결과: exit 0. 합성 fixture 산출물 `ligand-input.json`, `pocket.json`,
`receptor-input.json`, `receptor.json`, `report.json`, `result.json`,
`verification.json`이 생성됐다. 실제 분자/제품 docking이나 scorer/MD는
실행하지 않았다.

### Product-only venv

```bash
python3 -m venv --system-site-packages /tmp/w2-phase2-2-product-venv
/tmp/w2-phase2-2-product-venv/bin/python -m pip install --no-deps \
  /home/betelgeuze/Documents/ligand-docking-phase2-2-artifacts.QUY2yh/W2/root-dist/betelgeuze_md_product-0.1.0-py3-none-any.whl
```

결과: 설치는 exit 0. `betelgeuze-dock`을 포함한 root 소유 8개 console script가
설치됐고 `betelgeuze-engine-v2`, `betelgeuze-engine-v2-standalone`은 없었다.
product CLI는 실행하지 않았다.

### 의존성/venv 제약

- 설치 검증은 host의 의존성을 재사용하기 위해
  `--system-site-packages`를 사용했다. 따라서 "의존성까지 완전히 깨끗한" venv
  검증은 아니다. 실제 CI package workflow는 isolated venv에서 pin된
  cryptography/numpy/torch를 설치하지만 이번 라운드에서 CI를 실행하지 않았으므로
  clean dependency install은 **UNKNOWN**이다.
- 이 venv에서 `pip check`는 Engine 의존성이 아닌 host/system-site 패키지
  불일치(posebusters/rdkit, faster-whisper/onnxruntime, opencv/numpy,
  nglview/ipywidgets, jupyter-packaging/setuptools)를 보고해 exit 1이었다.
  Engine의 직접 의존성은 별도로 확인했고 모두 만족했다
  (`cryptography 46.0.5`, `numpy 1.26.4`, `torch 2.6.0+rocm6.1`; evidence
  `engine-dependencies-satisfied.txt`).
- canonical Engine wheel 공급 인덱스/배포 경로는 이번에도 확인하지 않았다.
  빌드 성공이 공급 가능성을 뜻하지는 않는다.

## Root/Engine 중복 파일

현재 기준 재산출 결과는 Phase 2.1과 동일하게 **190개**다.

- Root wheel 575 members 중 190개가 Engine wheel 195 members와 경로가 같고
  내용도 바이트 동일하다. 모두 `betelgeuze_engine_v2/` 아래에 있다.
- 공통 경로 중 내용이 다른 파일은 0개, root-only Engine v2 파일은 0개,
  Engine-only 파일은 0개다.
- 전체 목록과 향후 분리 계획은
  [`duplicate-files.md`](duplicate-files.md)에 기록했다.

이번 라운드에서는 대규모 소유권 이동을 하지 않았다. Root wheel의 vendoring을
제거하려면 Engine wheel 공급 경로 확정과 Dockerfile/CI/requirements 동시 변경이
필요하므로, 이번에는 목록 재산출과 계획 문서화까지만 수행했다.

## 검증 결과

실행한 테스트:

```bash
python3 -m pytest -q \
  tests/unit/test_phase2_2_command_ownership.py \
  tests/unit/test_phase2_1_packaging.py \
  tests/unit/test_build_engine_v2_wheel.py \
  tests/unit/test_engine_v2_packaging_guards.py \
  tests/unit/test_engine_v2_canonical_cli_round14.py
```

결과: **35 passed** (failed 0, skipped 0; 원문 로그 `pytest-packaging.log`).

추가로 workflow/packaging 경계 테스트를 실행했다.

```bash
python3 -m pytest -q \
  tests/unit/test_github_workflow_trust_boundaries.py \
  tests/unit/test_engine_v2_native_packaging.py
```

결과: **92 passed**. 두 실행 모두 원문 로그를
`/home/betelgeuze/Documents/ligand-docking-phase2-2-artifacts.QUY2yh/W2/pytest-packaging.log`,
`pytest-workflow-native.log`에 보존했다.

정적 검사:

```bash
python3 tools/verify_engine_v2_command_ownership.py \
  --engine-wheel /home/betelgeuze/Documents/ligand-docking-phase2-2-artifacts.QUY2yh/W2/engine-dist-a/betelgeuze_engine_v2-0.2.0rc5-py3-none-any.whl \
  --root-wheel /home/betelgeuze/Documents/ligand-docking-phase2-2-artifacts.QUY2yh/W2/root-dist/betelgeuze_md_product-0.1.0-py3-none-any.whl \
  --engine-venv /tmp/w2-phase2-2-install-venv \
  --product-venv /tmp/w2-phase2-2-product-venv
```

결과: exit 0, `ok: true`, `errors: []`.

## 남은 위험과 UNKNOWN

1. **Standalone CLI 레거시 이름:** 실행 스크립트는 새 이름이지만 `--help`와
   `STANDALONE_CLI_ID`는 `betelgeuze-dock`을 유지한다. Engine 소스이므로 이번
   범위에서 수정하지 않았고 후속 계약 정리가 필요하다.
2. **완전 격리 의존성 설치:** `--system-site-packages`로 host 의존성을 재사용한
   설치 검증만 수행했다. clean venv에서의 dependency-complete install/smoke는
   CI 또는 후속 라운드에서 확인해야 한다.
3. **CI 미실행:** workflow를 정적으로 수정·검증했지만 GitHub Actions에서 실제
   실행하지 않았다.
4. **Python 버전:** canonical wheel 빌드와 설치 검증은 host Python 3.10.12만
   확인했다. 3.11/3.12 wheel build/install은 미검증이다.
5. **Root/Engine 중복:** 190개 파일 중복은 그대로 남아 있으며, 두 wheel 동시
   설치/uninstall 안전성도 검증하지 않았다.
6. **공급 경로:** `betelgeuze-engine-v2==0.2.0rc5`의 외부 공급 가능성은 이번
   라운드에서도 확인하지 않았다.
7. **Product 실행:** product CLI는 의도적으로 실행하지 않았으므로 product
   entrypoint의 런타임 동작은 이번 라운드 검증 대상이 아니다.

## 산출물

- `tools/run_engine_v2_standalone_cli_wheel_smoke.py`
- `tools/verify_engine_v2_command_ownership.py`
- `tests/unit/test_phase2_2_command_ownership.py`
- `.github/workflows/ci-engine-v2-package.yml`
- `docs/refactoring/phase-2.2/packaging.md`
- `docs/refactoring/phase-2.2/duplicate-files.md`
- 외부 증거/보고서:
  `/home/betelgeuze/Documents/ligand-docking-phase2-2-artifacts.QUY2yh/W2/`
