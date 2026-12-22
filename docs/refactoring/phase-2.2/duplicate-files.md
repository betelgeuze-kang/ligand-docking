# Phase 2.2 중복 wheel 파일 목록

## 재산출 결과

- 기준 후보: Phase 2.2 `agent/refactor-phase2-2-w2` (base `c2d4638bc6896b70a17747283dcd53b221954cf9`).
- Root product wheel: `betelgeuze_md_product-0.1.0-py3-none-any.whl` (575 members,
  sha256 `4f1dde997ed5d1422651ef9eae6960ac2eea4c9eb85ca1188944dfe9aab8a469`).
- Engine wheel: `betelgeuze_engine_v2-0.2.0rc5-py3-none-any.whl` (195 members,
  sha256 `4a96019eac0c01445968830c354ba3bbbbf9a54e969304c0063bc9ebf400a69b`).
- 공통 경로: 190개. 바이트 동일: 190개. 내용이 다른 공통 경로:
  0개. Root-only Engine v2 파일: 0개. Engine-only 파일: 0개.
- 공통 190개는 모두 `betelgeuze_engine_v2/` 아래에 있으며 Phase 2.1의
  190-file 중복 수와 일치한다. Root wheel은 여기에 `betelgeuze_engine/`
  (Engine v1) 84개와 product/application 코드를 추가로 포함한다.
- 두 wheel 모두 `betelgeuze_engine_v2-0.2.0rc5.dist-info`가 아닌 자신의
  distribution metadata를 사용하므로, 경로가 같아도 파일 내용은 비교 대상
  190개에 포함되지 않는다.

## 향후 분리 계획 (이번 라운드 미실행)

이번 라운드의 허용 범위는 명령 소유권과 CI/패키징 검증이며, 대규모 구조 이동은
하지 않았다. 중복은 여전히 존재하며, 한 환경에 두 wheel을 설치하면 동일 경로
파일을 두 distribution이 소유하게 되어 uninstall 시 다른 wheel의 파일을 지울
수 있다. 분리 계획은 다음과 같다.

1. **소유자 확정:** Root product wheel은 `betelgeuze_engine_v2/`를 vendoring하지
   않는다. Canonical Engine 배포(`betelgeuze-engine-v2==0.2.0rc5`)을 설치
   의존성으로 선언하고, Engine facade가 사용하는 공개 API만 유지한다.
2. **의존성 공급 경로 확정:** 사내/공개 인덱스 중 canonical Engine wheel을 공급할
   경로와 hash를 확정한다. Phase 2.1 문서에서 미확인으로 남은 `0.2.0rc5` 공급
   문제를 먼저 해소해야 root `pip install .`/Docker/CI가 깨지지 않는다.
3. **pyproject/CI 동시 변경:** Root `pyproject.toml`의 package include에서
   `betelgeuze_engine_v2*`를 제거하고 Engine 의존성을 추가하며,
   `Dockerfile.product`, package/Docker/CI 설치 경로, lock/requirements를 같은
   변경에서 갱신한다.
4. **검증:** 깨끗한 임시 venv에서 product+Engine 두 wheel을 함께 설치해
   `pip check`, `RECORD` 소유권, import, console scripts를 검증하고, Engine
   wheel uninstall이 product 파일을 파괴하지 않는지 확인한다. 이 검증 전에는
   중복 제거를 배포하지 않는다.
5. **단기 가드:** 현 상태에서는 Phase 2.1 `verify_phase2_1_packaging.py`의
   190-member 중복 경고를 유지하고, 이 문서의 목록을 기준으로 회귀를
   감지한다.

## 190개 동일 파일 목록

```text
betelgeuze_engine_v2/__init__.py
betelgeuze_engine_v2/ai/__init__.py
betelgeuze_engine_v2/ai/energy.py
betelgeuze_engine_v2/ai/physics_informed.py
betelgeuze_engine_v2/ai/sparse_graph.py
betelgeuze_engine_v2/ai/temporal.py
betelgeuze_engine_v2/ai/torsion.py
betelgeuze_engine_v2/benchmark/__init__.py
betelgeuze_engine_v2/benchmark/blind_stage0.py
betelgeuze_engine_v2/benchmark/external_baseline.py
betelgeuze_engine_v2/benchmark/fresh_redocking_holdout.py
betelgeuze_engine_v2/benchmark/global_orientation_development_contracts.py
betelgeuze_engine_v2/benchmark/global_orientation_development_decision.py
betelgeuze_engine_v2/benchmark/global_orientation_development_metrics.py
betelgeuze_engine_v2/benchmark/manifest.py
betelgeuze_engine_v2/benchmark/oracle_selection_evidence.py
betelgeuze_engine_v2/benchmark/oracle_selection_metrics.py
betelgeuze_engine_v2/benchmark/public_evaluator.py
betelgeuze_engine_v2/benchmark/public_evaluator_authenticated.py
betelgeuze_engine_v2/benchmark/public_materializer.py
betelgeuze_engine_v2/benchmark/public_protocol.py
betelgeuze_engine_v2/benchmark/public_redocking_benchmark.py
betelgeuze_engine_v2/benchmark/source_paired_clearance_activation.py
betelgeuze_engine_v2/benchmark/source_paired_clearance_artifact_consistency.py
betelgeuze_engine_v2/benchmark/source_paired_clearance_external_reservation.py
betelgeuze_engine_v2/benchmark/source_paired_clearance_one_shot_ab.py
betelgeuze_engine_v2/benchmark/source_paired_clearance_one_shot_binding.py
betelgeuze_engine_v2/benchmark/source_paired_clearance_one_shot_evidence.py
betelgeuze_engine_v2/benchmark/source_paired_clearance_one_shot_external_gate.py
betelgeuze_engine_v2/benchmark/source_paired_clearance_one_shot_full_evidence.py
betelgeuze_engine_v2/benchmark/source_paired_clearance_one_shot_legacy.py
betelgeuze_engine_v2/benchmark/source_paired_clearance_one_shot_result.py
betelgeuze_engine_v2/benchmark/source_paired_clearance_one_shot_result_binding.py
betelgeuze_engine_v2/benchmark/source_paired_clearance_one_shot_result_legacy.py
betelgeuze_engine_v2/benchmark/source_paired_clearance_one_shot_verdict_diagnostics.py
betelgeuze_engine_v2/capabilities.py
betelgeuze_engine_v2/cli.py
betelgeuze_engine_v2/cli_dispatch.py
betelgeuze_engine_v2/contracts/__init__.py
betelgeuze_engine_v2/contracts/errors.py
betelgeuze_engine_v2/contracts/schema.py
betelgeuze_engine_v2/contracts/status.py
betelgeuze_engine_v2/docking/__init__.py
betelgeuze_engine_v2/docking/authority.py
betelgeuze_engine_v2/docking/authority_rotor_compat.py
betelgeuze_engine_v2/docking/conformers.py
betelgeuze_engine_v2/docking/consumers.py
betelgeuze_engine_v2/docking/contact_validity.py
betelgeuze_engine_v2/docking/development_lineage.py
betelgeuze_engine_v2/docking/energy_refinement.py
betelgeuze_engine_v2/docking/full_pipeline_cpu_performance_v1.py
betelgeuze_engine_v2/docking/full_pipeline_cpu_performance_v1_activation.py
betelgeuze_engine_v2/docking/geometric_admission_v2.py
betelgeuze_engine_v2/docking/geometric_admission_v3.py
betelgeuze_engine_v2/docking/global_orientation.py
betelgeuze_engine_v2/docking/global_orientation_evidence.py
betelgeuze_engine_v2/docking/guided_placement.py
betelgeuze_engine_v2/docking/identity.py
betelgeuze_engine_v2/docking/interaction_refinement.py
betelgeuze_engine_v2/docking/interpretable_result.py
betelgeuze_engine_v2/docking/interpretable_scorer.py
betelgeuze_engine_v2/docking/metrics.py
betelgeuze_engine_v2/docking/mixed64_allocation.py
betelgeuze_engine_v2/docking/mixed64_operational_proposal_policy_v3.py
betelgeuze_engine_v2/docking/mixed64_operational_proposal_v3.py
betelgeuze_engine_v2/docking/mixed64_proposal_geometry_v3.py
betelgeuze_engine_v2/docking/mixed64_proposal_producer_v3.py
betelgeuze_engine_v2/docking/native_cpu_parity.py
betelgeuze_engine_v2/docking/native_fixed64_consumers.py
betelgeuze_engine_v2/docking/performance_host_preflight_v3.py
betelgeuze_engine_v2/docking/performance_qualification_v3.py
betelgeuze_engine_v2/docking/performance_sidecar.py
betelgeuze_engine_v2/docking/pipeline.py
betelgeuze_engine_v2/docking/pipeline_candidate_evidence_v2.py
betelgeuze_engine_v2/docking/placement.py
betelgeuze_engine_v2/docking/proposals.py
betelgeuze_engine_v2/docking/scorer_v1.py
betelgeuze_engine_v2/docking/scoring.py
betelgeuze_engine_v2/docking/search.py
betelgeuze_engine_v2/docking/search_fingerprint_material.py
betelgeuze_engine_v2/docking/search_v2.py
betelgeuze_engine_v2/docking/source_paired_clearance_activation.py
betelgeuze_engine_v2/docking/source_paired_clearance_selection.py
betelgeuze_engine_v2/docking/sparse_base_validity.py
betelgeuze_engine_v2/docking/synthetic_d0_fixture_admission.json
betelgeuze_engine_v2/docking/torsion_contact_refinement.py
betelgeuze_engine_v2/docking/validity.py
betelgeuze_engine_v2/engine.py
betelgeuze_engine_v2/evidence_contracts.py
betelgeuze_engine_v2/evidence_contracts_v3.py
betelgeuze_engine_v2/execution_parameter_attestation.py
betelgeuze_engine_v2/features.py
betelgeuze_engine_v2/geometry/__init__.py
betelgeuze_engine_v2/geometry/neighbors.py
betelgeuze_engine_v2/input_bound_verifier.py
betelgeuze_engine_v2/io/__init__.py
betelgeuze_engine_v2/io/pdb.py
betelgeuze_engine_v2/io/pdb_connectivity.py
betelgeuze_engine_v2/io/sdf.py
betelgeuze_engine_v2/io/sdf_policy.py
betelgeuze_engine_v2/io/writers.py
betelgeuze_engine_v2/molecular/__init__.py
betelgeuze_engine_v2/molecular/mmcif_altloc_declarations.py
betelgeuze_engine_v2/molecular/mmcif_atom_site_model_policy.py
betelgeuze_engine_v2/molecular/mmcif_biological_assembly_policy.py
betelgeuze_engine_v2/molecular/mmcif_missing_atom_residue_policy.py
betelgeuze_engine_v2/molecular/mmcif_modified_residue_declarations.py
betelgeuze_engine_v2/molecular/mmcif_nonpoly_all_atom_round_trip.py
betelgeuze_engine_v2/molecular/mmcif_nonpoly_all_atom_systems.py
betelgeuze_engine_v2/molecular/mmcif_nonpoly_atom_site_observations.py
betelgeuze_engine_v2/molecular/mmcif_nonpoly_atom_site_scalar_values.py
betelgeuze_engine_v2/molecular/mmcif_nonpoly_canonical_topology.py
betelgeuze_engine_v2/molecular/mmcif_nonpoly_component_declarations.py
betelgeuze_engine_v2/molecular/mmcif_nonpoly_component_roles.py
betelgeuze_engine_v2/molecular/mmcif_nonpoly_coordinate_values.py
betelgeuze_engine_v2/molecular/mmcif_nonpoly_hydrogen_coordinates.py
betelgeuze_engine_v2/molecular/mmcif_nonpoly_identity.py
betelgeuze_engine_v2/molecular/mmcif_nonpoly_parameter_source_binding.py
betelgeuze_engine_v2/molecular/mmcif_nonpoly_partial_charge_assignments.py
betelgeuze_engine_v2/molecular/mmcif_nonpoly_ph_protonation.py
betelgeuze_engine_v2/molecular/mmcif_nonpoly_ph_protonation_corpus.py
betelgeuze_engine_v2/molecular/mmcif_nonpoly_preparation.py
betelgeuze_engine_v2/molecular/mmcif_nonpoly_preparation_corpus.py
betelgeuze_engine_v2/molecular/mmcif_nonpoly_tautomer_selection.py
betelgeuze_engine_v2/molecular/mmcif_nonpoly_tautomer_selection_corpus.py
betelgeuze_engine_v2/molecular/mmcif_semantics.py
betelgeuze_engine_v2/molecular/mmcif_struct_conn_declarations.py
betelgeuze_engine_v2/molecular/mmcif_syntax.py
betelgeuze_engine_v2/molecular/mmcif_zero_occupancy.py
betelgeuze_engine_v2/molecular/models.py
betelgeuze_engine_v2/molecular/serialization.py
betelgeuze_engine_v2/molecular/validation.py
betelgeuze_engine_v2/parameter_source_provenance.py
betelgeuze_engine_v2/physics/__init__.py
betelgeuze_engine_v2/physics/composition.py
betelgeuze_engine_v2/physics/projection.py
betelgeuze_engine_v2/physics/reference_constrained_minimization.py
betelgeuze_engine_v2/physics/reference_diagnostics.py
betelgeuze_engine_v2/physics/reference_forcefield.py
betelgeuze_engine_v2/physics/reference_forcefield_v2.py
betelgeuze_engine_v2/physics/reference_minimization.py
betelgeuze_engine_v2/physics/reference_minimization_independent_oracle.py
betelgeuze_engine_v2/physics/reference_minimization_validation_artifact_binding.py
betelgeuze_engine_v2/physics/reference_minimization_validation_authorization.py
betelgeuze_engine_v2/physics/reference_minimization_validation_bootstrap.py
betelgeuze_engine_v2/physics/reference_minimization_validation_dependency_identity.py
betelgeuze_engine_v2/physics/reference_minimization_validation_ed25519.py
betelgeuze_engine_v2/physics/reference_minimization_validation_materializer.py
betelgeuze_engine_v2/physics/reference_minimization_validation_nonce_reservation.py
betelgeuze_engine_v2/physics/reference_minimization_validation_protocol.py
betelgeuze_engine_v2/physics/reference_minimization_validation_receipts.py
betelgeuze_engine_v2/physics/reference_minimization_validation_result_writer.py
betelgeuze_engine_v2/physics/reference_minimization_validation_review.py
betelgeuze_engine_v2/physics/reference_minimization_validation_run_start.py
betelgeuze_engine_v2/physics/reference_minimization_validation_runner.py
betelgeuze_engine_v2/physics/reference_parameter_applicability.py
betelgeuze_engine_v2/physics/reference_parameters.py
betelgeuze_engine_v2/physics/reference_solvation.py
betelgeuze_engine_v2/physics/reference_validation_artifact_binding.py
betelgeuze_engine_v2/physics/reference_validation_authorization.py
betelgeuze_engine_v2/physics/reference_validation_bootstrap.py
betelgeuze_engine_v2/physics/reference_validation_materializer.py
betelgeuze_engine_v2/physics/reference_validation_nonce_reservation.py
betelgeuze_engine_v2/physics/reference_validation_oracle.py
betelgeuze_engine_v2/physics/reference_validation_protocol.py
betelgeuze_engine_v2/physics/reference_validation_receipts.py
betelgeuze_engine_v2/physics/reference_validation_result_writer.py
betelgeuze_engine_v2/physics/reference_validation_review.py
betelgeuze_engine_v2/physics/reference_validation_run_start.py
betelgeuze_engine_v2/physics/reference_validation_runner.py
betelgeuze_engine_v2/physics/registry.py
betelgeuze_engine_v2/py.typed
betelgeuze_engine_v2/reference_pocket.py
betelgeuze_engine_v2/result_verifier.py
betelgeuze_engine_v2/result_verifier_strict.py
betelgeuze_engine_v2/runtime/__init__.py
betelgeuze_engine_v2/runtime/conditioning.py
betelgeuze_engine_v2/runtime/fingerprints.py
betelgeuze_engine_v2/runtime/vocabulary.py
betelgeuze_engine_v2/runtime_snapshot_hardening.py
betelgeuze_engine_v2/scorer_source_observation.py
betelgeuze_engine_v2/stack_round1_hardening.py
betelgeuze_engine_v2/stack_round1_minimization_compat.py
betelgeuze_engine_v2/stack_round2_evaluator.py
betelgeuze_engine_v2/stack_round3_integrity_compat.py
betelgeuze_engine_v2/stack_round3_list_compat.py
betelgeuze_engine_v2/stack_round3_molecular.py
betelgeuze_engine_v2/stack_round3_reader_compat.py
betelgeuze_engine_v2/standalone_cli.py
betelgeuze_engine_v2/truthfulness.py
```
