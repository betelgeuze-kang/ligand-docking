# Phase 2.1 packaging: product and Engine v2 wheel ownership

## Scope and state

- Worktree: `/home/betelgeuze/Documents/ligand-docking-phase2-1-w2`
- Branch: `agent/refactor-phase2-1-w2`
- Base: `1851d8a7a1645dea9d20f2ae9340b2243774a2b5`
- Date: 2026-12-20 (Asia/Seoul)
- Status: local packaging slice only. No push, merge, PR, CI run, Docker run,
  or scientific/product execution was performed.

이 문서는 두 배포 wheel의 실제 내용과 정적 메타데이터를 비교한 결과, 이번
라운드에 적용한 최소 수정, 깨끗한 환경 설치 검증 설계, 그리고 기존 3차
manifest 오류 조사 결과를 기록한다.

## 1. Wheel ownership inspection

두 wheel은 `python3 -m build --wheel --no-isolation`로 임시 staging 트리에서
실제로 만들고, zip 멤버·`METADATA`·`entry_points.txt`를 검사했다. Engine v2
wheel은 canonical 빌드 스크립트가 요구하는 `setuptools==75.8.2`,
`wheel==0.45.1`가 현재 환경에 없어 metadata inspection 용도로만
`--skip-dependency-check` staging 빌드를 사용했다. 이는 canonical Engine
릴리스 빌드 성공을 의미하지 않는다.

| 항목 | `betelgeuze-md-product` (`pyproject.toml`) | `betelgeuze-engine-v2` (`packaging/engine-v2/pyproject.toml`) |
| --- | --- | --- |
| Distribution / version | `betelgeuze-md-product` / `0.1.0` | `betelgeuze-engine-v2` / `0.2.0rc5` |
| Wheel 멤버 수 (수정 후) | 576 | 195 |
| `betelgeuze_engine_v2/` | 190 files | 190 files |
| `betelgeuze_engine/` | 84 files | 0 |
| `betelgeuze_product/` | 158 files | 0 |
| `config/` | 1 file (`product_capability_matrix.yaml`) | 0 |
| Console scripts | 8개 (아래 표) | 2개 (`betelgeuze-engine-v2`, `betelgeuze-engine-v2-standalone`) |
| `Requires-Dist` | `requirements-package.txt` 11 pins; extras `research`, `assay-development` | `cryptography==46.0.5`, `numpy>=1.26,<3`, `torch==2.6.0`; Linux x86_64 native extra `betelgeuze-engine-v2-native==0.2.0rc6` |

### Root wheel top-level ownership (after change)

| Top-level | Files |
| --- | ---: |
| `betelgeuze_product` | 158 |
| `betelgeuze_app` | 5 |
| `betelgeuze_cameo` | 24 |
| `betelgeuze_cleanup` | 2 |
| `betelgeuze_engine` | 84 |
| `betelgeuze_engine_v2` | 190 |
| `api` | 54 |
| `core` | 34 |
| `betelgeuze_ai_md` | 18 |
| `config` | 1 |
| `betelgeuze_md_product-0.1.0.dist-info` | 6 |

### 제품 wheel console scripts (수정 후)

| Script | Target |
| --- | --- |
| `betelgeuze-app` | `betelgeuze_app.cli:main` |
| `betelgeuze-cameo` | `betelgeuze_cameo.cli:main` |
| `betelgeuze-cleanup` | `betelgeuze_cleanup.cli:main` |
| `betelgeuze-comparison` | `betelgeuze_product.installed_synthetic_comparison:main` |
| `betelgeuze-comparison-receipt` | `betelgeuze_product.comparison_receipts:main` |
| `betelgeuze-dock` | `betelgeuze_product.docking_cli:main` |
| `betelgeuze-prepared-fourier` | `betelgeuze_product.cpu_refinement_fourier_v1.workflow:main` |
| `betelgeuze-product` | `betelgeuze_product.cli:main` |

Engine wheel console scripts (수정 후): `betelgeuze-engine-v2 =
betelgeuze_engine_v2.cli_dispatch:main`와 `betelgeuze-engine-v2-standalone =
betelgeuze_engine_v2.standalone_cli:main`이다.

### 중복 ownership 결론

- 두 wheel은 `betelgeuze_engine_v2/`의 190개 파일을 **모두** 포함하며, 190개
  파일의 내용도 서로 byte-identical이다. 즉 파일 ownership 중복은 수정 후에도
  남아 있다.
- Root wheel은 이 190개 파일을 product wheel에 vendoring/bundling하는 형태이며,
  `betelgeuze_engine_v2`를 distribution dependency로 선언하지 않는다. Engine
  wheel도 root product를 의존하지 않는다. 이 상태에서는 하나의 환경에 두 wheel을
  함께 설치할 때 파일 충돌과 버전 혼재가 가능하고, 한 wheel을 uninstall하면
  다른 wheel이 필요로 하는 `betelgeuze_engine_v2/` 파일을 지울 수 있다.
- 이번 라운드에서는 이 구조적 중복을 해소하지 않았다. Root wheel에서 Engine
  소스를 제거하면 standalone product의 `betelgeuze-dock` fallback과
  `Dockerfile.product`의 단일 wheel 설치가 깨질 수 있고, Engine wheel 의존성
  공급 경로도 확정되지 않았으며, 파일 이동은 "대규모 구조 이동"에 해당한다.
  따라서 Python dependency 추가·vendoring 경로 변경·Docker/CI 변경을 이번
  범위에서 임의로 하지 않고 후속 제안으로 남긴다.

## 2. Applied minimal changes

### 2.1 Product config asset

Root `pyproject.toml`:

- line 37: `[tool.setuptools.packages.find]`의 `include`에 `"config*"` 추가.
- line 43: `[tool.setuptools.package-data]`에
  `config = ["product_capability_matrix.yaml"]` 추가.

Root wheel에는 `config/`에 Python 파일이 없고 `product_capability_matrix.yaml`
하나만 있으므로 `config`는 setuptools namespace package로 포함되고, YAML은
package data로 wheel에 들어간다. 빌드 후 root wheel의
`config/product_capability_matrix.yaml`은 source와 byte-identical임을 확인했다.
Source SHA-256은
`e986c973b380b79490adbed7ecec104f437ee1537ed5074c2d6145b0568e1cf3`이다.

Facade의 설치 경로 계약은 `betelgeuze_app/capabilities.py:19-20`
(`DEFAULT_ROOT = Path(__file__).resolve().parents[1]`,
`PRODUCT_MATRIX_RELATIVE_PATH = "config/product_capability_matrix.yaml"`)이다.
Root wheel을 `site-packages`에 풀면 YAML은
`site-packages/config/product_capability_matrix.yaml`에 위치하고, 이는
`DEFAULT_ROOT / PRODUCT_MATRIX_RELATIVE_PATH`와 일치한다. 설치 후 subprocess
smoke에서 `capabilities.__file__`, `DEFAULT_ROOT`, `matrix_exists=True`를
확인했다. 이번 수정은 `facade.py`/`cli.py`나 `capabilities.py`를 변경하지
않았다.

`config/`의 나머지 자산(예: `engine_v2_cpu_performance_profile.json` 등
performance/benchmark 설정)은 root/engine wheel에 포함되지 않는다. 이들은
제품 facade의 기본 capability matrix에는 필요하지 않고, repository-root
performance qualification/benchmark 경로에서 참조되므로 이번 라운드에서는
추가하지 않았다. 이 자산들이 installed Engine v2 wheel에서도 필요한지,
필요하다면 어떤 설치 위치를 계약으로 할지는 미검증/후속 결정이다.

### 2.2 Console script collision

이전 상태:

- Root product wheel: `betelgeuze-dock = betelgeuze_product.docking_cli:main`
- Engine wheel: `betelgeuze-dock = betelgeuze_engine_v2.standalone_cli:main`

수정: `packaging/engine-v2/pyproject.toml`의 Engine wheel `betelgeuze-dock`
script 선언을 제거하고, standalone Engine command를 위한 고유 이름
`betelgeuze-engine-v2-standalone = betelgeuze_engine_v2.standalone_cli:main`를
추가했다. Engine wheel에는 canonical dispatch command
`betelgeuze-engine-v2 = betelgeuze_engine_v2.cli_dispatch:main`도 유지된다.
Root product wheel의 `betelgeuze-dock`은 product dispatcher ownership으로
명확해졌다.

호환성 주의:

- `betelgeuze-engine-v2` wheel만 설치한 사용자는 기존 `betelgeuze-dock` 대신
  canonical dispatch에는 `betelgeuze-engine-v2`, 파일 지향 standalone 명령에는
  `betelgeuze-engine-v2-standalone`을 사용한다. `docs/engine_v2_public_api.md`의
  Engine 예시도 새 standalone 이름으로 정리했다. 제품 wheel의 `betelgeuze-dock`은
  제품 dispatcher로 유지되며 standalone 명령은 Engine standalone CLI로 위임된다.
- Product `betelgeuze-dock`은 기존처럼 prepared-command routing을 유지하고,
  해당 경로가 아니면 Engine standalone으로 fallback한다. `betelgeuze_app`
  pass-through script는 별도로 유지된다.

## 3. Cleaner-environment verification design

추가한 `tools/verify_phase2_1_packaging.py`가 다음 순서를 수행한다.

1. `pyproject.toml`과 `packaging/engine-v2/pyproject.toml`을 정적으로 읽어
   script 중복, package discovery, config package-data 선언을 검사한다.
2. Source tree를 임시 staging 디렉터리에 복사하고(Repository에 `build/` 또는
   `*.egg-info`를 만들지 않음) `python3 -m build --wheel --no-isolation`로 root
   wheel을 만든다.
3. Wheel zip에서 다음을 검증한다.
   - `config/product_capability_matrix.yaml` 존재 및 source와 SHA-256 일치;
   - `betelgeuze-dock`이 product target인지;
   - Engine owned script가 root wheel에 섞이지 않았는지;
   - root wheel의 Engine member count를 보고.
4. 별도 `--target` 디렉터리에 `pip install --no-deps --no-compile
   --disable-pip-version-check`로 wheel을 설치하고, repository 밖 cwd와
   `PYTHONPATH=<target>`을 사용하는 별도 Python subprocess에서
   `betelgeuze_app.capabilities`만 import한다. `capabilities.__file__`이
   `<target>/betelgeuze_app/capabilities.py`인지, matrix가 설치 target의
   `config/` 아래에서 존재하고 읽히는지 확인한다.
5. `--skip-install-smoke`를 주면 4단계만 생략한다. Script 자체는 제품 CLI,
   docking, scorer/evaluator, MD를 실행하지 않는다.

한계: 이 검증은 현재 host의 Python 환경에서 수행되며 격리된 새 venv/container
설치가 아니다. Network index, PyPI, CI, Docker image build, Engine canonical
build는 검증하지 않았다.

### 실행 결과

```text
$ cd /home/betelgeuze/Documents/ligand-docking-phase2-1-w2
$ python3 tools/verify_phase2_1_packaging.py --output-dir /tmp/w2-verify-final
exit 0
ok: true
errors: []
wheel config_asset_present: true
wheel config_asset_matches_source: true
wheel engine_v2_member_count: 190
wheel engine_v1_member_count: 84
install_smoke: capabilities_file=/tmp/w2-verify-final/install-target/betelgeuze_app/capabilities.py
install_smoke: default_root=/tmp/w2-verify-final/install-target
install_smoke: matrix_exists: true
warning: product wheel still bundles betelgeuze_engine_v2 source
```

추가한 packaging 회귀 테스트:

```text
python3 -m pytest -q tests/unit/test_phase2_1_packaging.py
4 passed in 0.37s
```

관련 기존 테스트 포함 실행:

```text
python3 -m pytest -q \
  tests/unit/test_phase2_1_packaging.py \
  tests/unit/test_engine_v2_packaging_guards.py \
  tests/unit/test_engine_v2_release_candidate.py \
  tests/unit/test_engine_v2_canonical_cli_round14.py \
  tests/unit/test_build_engine_v2_wheel.py \
  tests/unit/test_engine_v2_release_integration_cut_d.py \
  tests/unit/test_product_capability_matrix.py \
  tests/golden/test_betelgeuze_app_facade.py
57 passed in 5.04s
```

## 4. Existing 3rd-round manifest error record

지시서의 "기존 3차 manifest 오류"는 파일 경로가 명시되지 않아 **단일 대상
특정 불가(UNKNOWN)**이다. 저장소와 관련 산출물에서 3차 라운드와 관련된 정정
흔적 두 건을 확인했으며, 어느 것도 이번 라운드에서 새로 수정하지 않았다.

### Candidate A: W1 Round 3 manifest의 base/start SHA 정정 기록 (원본 Round 2 manifest 보존)

- 위치:
  `/mnt/193005ba-8531-4d0b-87c2-43c01ee2ce25/docking-p0-33aa4cfd/round3-evidence/w1/manifest.json`
- 필드: `base_sha_correction`
- 내용: W1 Round 2 manifest는 `base_sha`와 `start_sha`를 모두
  `fca29e561b0319392b3a548dc662c8253107aa88`로 기록했지만, 공통 spec의
  `base_sha`는 `b1ed53c56fc07d6239695eb5b3e4c942a3f07d07`, W1 Round 3
  `start_sha`는 `77cf067fcc80753739d0c27016d104eefdd1709b`이다. W1 Round 3
  manifest가 `base_sha`(branch 원래 base)와 `start_sha`(해당 round 시작 HEAD)의
  의미를 정정 기록했고, Round 2 manifest/증거는 불변으로 보존했다.
- 교차 근거:
  `/mnt/193005ba-8531-4d0b-87c2-43c01ee2ce25/docking-p0-33aa4cfd/docking-p0-w1/docs/p0/w1_round3_review.md:18-26`.

### Candidate B: W2 Round 3 manifest의 `initial_failure_evidence.log_sha256` 정정 기록

- 위치:
  `/mnt/193005ba-8531-4d0b-87c2-43c01ee2ce25/docking-p0-33aa4cfd/round3-evidence/w2/manifest.json`
- 필드: `initial_failure_evidence.log_sha256`
- 정정 전 값:
  `0369f630e7fb8dd17095d2b9f5da3541bae611a5cc2683584d1c78cfc9381838`
- 정정 후 값:
  `0369f630e7fb8dd17095d2b9f5da3541bae611a5cc2683584d1d78cfc9381838`
- 실제 `round3_new_tests.log`의 SHA-256은 정정 후 값과 일치한다. Manifest
  파일은 2026-12-19 22:36:06 경에 해당 필드만 정정되었고, 원문 failure log
  자체는 보존되어 있다. 정정 전 manifest의 별도 backup 파일은
  `round3-evidence/`에서 발견되지 않았으므로 "원본 보존"은 정정 전 manifest
  파일에 대해서는 확인되지 않는다(UNKNOWN). 정정 전/후 값과 근거는 이 기록에
  남긴다.

두 후보 모두 원본 증거 파일과 기존 보고서를 덮어쓰지 않았다. 후속 중앙 검토에서
"기존 3차 manifest 오류"가 어느 항목을 가리키는지 확정해야 하며, 현재는 위 두
기록을 모두 제출한다.

## 5. Not verified / follow-ups

1. **파일 ownership 중복 해소:** root wheel과 Engine wheel이
   `betelgeuze_engine_v2/` 190개 파일을 byte-identical로 중복 포함한다. 해소
   방안(Engine wheel 의존성화, product vendoring 경로 분리, product wheel에서
   Engine 제거 후 Docker/CI 설치 경로 변경 등)은 대규모 변경이므로 미적용.
2. **Canonical Engine wheel build:** `tools/build_engine_v2_wheel.py`가 요구하는
   `setuptools==75.8.2`/`wheel==0.45.1`가 현재 host에 없어 canonical build는
   실행하지 못했다. Engine wheel 검사는 `--skip-dependency-check` staging
   build임을 명시한다.
3. **완전 격리 설치:** 새 venv/clean container에서의 wheel 설치·import는
   수행하지 않았다. Script의 `pip --target` smoke만 수행했다.
4. **Engine/config 자산 범위:** root/engine wheel에 performance/benchmark용
   config JSON이 포함되지 않는다. 설치 환경에서의 필요 여부와 계약은 미정.
5. **Engine script 호환성:** Engine wheel의 `betelgeuze-dock`은 제품 소유로
   이전되었고 standalone 명령은 `betelgeuze-engine-v2-standalone`으로 노출된다.
   기존 Engine-only 설치 스크립트를 호출하던 자동화는 새 이름으로 전환해야 한다.
6. **Manifest 대상 확정:** 위 4절의 두 후보 중 지시 대상 단일 확정은 UNKNOWN.

## 6. Changed files in this round

- `pyproject.toml` (config package discovery + package-data)
- `packaging/engine-v2/pyproject.toml` (Engine wheel's duplicate
  `betelgeuze-dock` script 제거, `betelgeuze-engine-v2-standalone` 추가)
- `tools/verify_phase2_1_packaging.py` (new)
- `tests/unit/test_phase2_1_packaging.py` (new)
- `docs/refactoring/phase-2.1/packaging.md` (this file)
- `docs/engine_v2_public_api.md` (Engine standalone script examples updated
  during integration)
