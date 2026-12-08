# Engine V2 제품 정본 확인 (5축) — 0콜, 읽기 전용

기준: main `6d7e3b700`. GPT §5의 5축 교차 확인.

| 축 | 확인 내용 | 증거 | 판정 |
|---|---|---|---|
| 제품 실행 경로 | Python 패키지가 네이티브 엔진을 호출 | `betelgeuze_engine_v2/docking/search_v2.py`, `docking/scorer_v1.py`, `benchmark/blind_stage0.py`가 `betelgeuze_engine_v2_native` import | **YES** |
| 빌드 구조 | 제품 crate가 네이티브 wheel의 의존성 | `rust_engine_v2/Cargo.toml`: `betelgeuze-docking-search = { path = "../rust/betelgeuze-docking-search" }`, cdylib `betelgeuze_engine_v2_native` | **YES** |
| 배포 구조 | 릴리스 workflow가 이 엔진을 패키징 | `.github/workflows/ci-engine-v2-release-candidate.yml` → `tools/build_engine_v2_native_wheel.py`(maturin, rust_engine_v2 manifest) | **YES** |
| CI 구조 | main 보호 규칙 필수 검사 | `main` protection required contexts 21개(ai-reference, independent-wheel, release-matrix, post-merge-contracts, runtime-checkpoint-contracts, static-analysis, repository-hygiene 등) | **YES(간접)** |
| 설계 권위 | ADR/로드맵/과업 문서 | `docs/ai/tasks/TASK-engine-v2-stage0-blind-admission.md`, `docs/roadmaps/engine-v2-scientific-evidence-roadmap.md`(baseline main@9a60048) | **YES** |

## 결론

- **Engine V2 = 제품 정본**. O24 후보(selection-API 연구 계보, search.rs 13k)는 별도 계보이며 직접 병합 대상이 아니다.
- 단, main 보호 규칙 필수 검사에 `ci-docking-search-v2`는 포함되지 않는다(간접 확인). 이식 시 CI는 PR 경로 필터로 실행된다.
- GPT 지시대로 (a) 기능 단위 이식 + (d) 연구 계보 보존이 성립한다.
