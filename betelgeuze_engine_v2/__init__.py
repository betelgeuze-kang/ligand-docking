"""Independent Engine v2 reference package (PEP 562 lazy exports).

Torch is not imported on the zero-PyTorch v2 inference path. Legacy torch/stack
surfaces are imported lazily when their public symbols or legacy installers are
requested.
"""

from __future__ import annotations

# A HIP-qualified or compiled native wheel must bind its reviewed runtime
# before any legacy Python surface imports PyTorch. CPU-only or absent native
# wheels stay optional here, while an installed wheel that fails with OSError
# (or a missing transitive dependency) fails fatally on first import and is
# never retried.
import importlib as _native_importlib

try:
    _native_importlib.import_module("betelgeuze_engine_v2_native")
except ModuleNotFoundError as _native_import_error:
    if _native_import_error.name != "betelgeuze_engine_v2_native":
        raise
    del _native_import_error
del _native_importlib

# Preload intentionally runs before the package exports below.
# ruff: noqa: E402
import importlib as _importlib

import sys as _sys

from .contracts import (
    ALL_ATOM_SCHEMA_ID,
    CHECKPOINT_SCHEMA_VERSION,
    DISTRIBUTION_NAME,
    DISTRIBUTION_VERSION,
    ENGINE_API_VERSION,
    ENGINE_RESULT_SCHEMA_VERSION,
    RUNTIME_INPUT_SCHEMA_VERSION,
    VERSION_TAXONOMY,
    ClaimStage,
    QuantityDescriptor,
    UNCALIBRATED_ENERGY,
    UNCALIBRATED_FORCE,
)

__version__ = ENGINE_API_VERSION

_LAZY_EXPORTS = {
    'ATOM_FEATURE_NAMES': ('.features', 'ATOM_FEATURE_NAMES'),
    'ATOM_FEATURE_SCHEMA_VERSION': ('.features', 'ATOM_FEATURE_SCHEMA_VERSION'),
    'ATTESTED_INPUT_BOUND_VERIFICATION_SCHEMA_ID': ('.execution_parameter_attestation', 'ATTESTED_INPUT_BOUND_VERIFICATION_SCHEMA_ID'),
    'AllAtomSystem': ('.molecular', 'AllAtomSystem'),
    'Atom': ('.molecular', 'Atom'),
    'AtomFeatureBatch': ('.features', 'AtomFeatureBatch'),
    'AttestedInputBoundVerificationReceipt': ('.execution_parameter_attestation', 'AttestedInputBoundVerificationReceipt'),
    'Bond': ('.molecular', 'Bond'),
    'CLI_EXECUTION_PARAMETERS_SCHEMA_ID': ('.execution_parameter_attestation', 'CLI_EXECUTION_PARAMETERS_SCHEMA_ID'),
    'CURRENT_V7_FIXED64_PROFILE_ID': ('.docking.pipeline', 'CURRENT_V7_FIXED64_PROFILE_ID'),
    'CandidateEvidenceV1': ('.docking.pipeline', 'CandidateEvidenceV1'),
    'Chain': ('.molecular', 'Chain'),
    'ClaimBlocker': ('.engine', 'ClaimBlocker'),
    'CompactNeighborList': ('.geometry', 'CompactNeighborList'),
    'DIAGNOSTIC_BENCHMARK_SCOPE': ('.docking.consumers', 'DIAGNOSTIC_BENCHMARK_SCOPE'),
    'DOCKING_SEARCH_FINGERPRINT_SCHEMA_ID': ('.docking.search_fingerprint_material', 'DOCKING_SEARCH_FINGERPRINT_SCHEMA_ID'),
    'DOCKING_SEARCH_RESULT_SCHEMA_ID': ('.docking.search_fingerprint_material', 'DOCKING_SEARCH_RESULT_SCHEMA_ID'),
    'DockingPipeline': ('.docking.pipeline', 'DockingPipeline'),
    'DockingPipelineError': ('.docking.pipeline', 'DockingPipelineError'),
    'DockingPipelineProfileV1': ('.docking.pipeline', 'DockingPipelineProfileV1'),
    'DockingPipelineRequestV1': ('.docking.pipeline', 'DockingPipelineRequestV1'),
    'DockingPipelineResultV1': ('.docking.pipeline', 'DockingPipelineResultV1'),
    'EXTERNAL_AUTHORITY_BLOCKERS': ('.docking.pipeline', 'EXTERNAL_AUTHORITY_BLOCKERS'),
    'EnergyCompositionResult': ('.physics', 'EnergyCompositionResult'),
    'EnergyForcePrediction': ('.ai', 'EnergyForcePrediction'),
    'EnergyTermResult': ('.physics', 'EnergyTermResult'),
    'EngineExecutionProvenance': ('.engine', 'EngineExecutionProvenance'),
    'ExecutionParameterAttestationError': ('.execution_parameter_attestation', 'ExecutionParameterAttestationError'),
    'IndependentEngineV2': ('.engine', 'IndependentEngineV2'),
    'IndependentEngineV2Config': ('.engine', 'IndependentEngineV2Config'),
    'IndependentEngineV2Result': ('.engine', 'IndependentEngineV2Result'),
    'IndependentPhysicsProvider': ('.physics', 'IndependentPhysicsProvider'),
    'KinematicResult': ('.ai', 'KinematicResult'),
    'LocalEnergyConfig': ('.ai', 'LocalEnergyConfig'),
    'LocalEnergyTerms': ('.ai', 'LocalEnergyTerms'),
    'MAX_COMPACT_ATOMS_PER_CELL': ('.geometry', 'MAX_COMPACT_ATOMS_PER_CELL'),
    'MAX_COMPACT_NEIGHBORS': ('.geometry', 'MAX_COMPACT_NEIGHBORS'),
    'MAX_FIXED_PROJECTION_RANK': ('.physics', 'MAX_FIXED_PROJECTION_RANK'),
    'MolecularIntegrityError': ('.stack_round3_molecular', 'MolecularIntegrityError'),
    'MolecularValidationError': ('.molecular', 'MolecularValidationError'),
    'NEIGHBOR_SCHEMA_VERSION': ('.geometry', 'NEIGHBOR_SCHEMA_VERSION'),
    'NativeCpuParityError': ('.docking.native_cpu_parity', 'NativeCpuParityError'),
    'NativeFixed64CliAdapter': ('.docking.native_fixed64_consumers', 'NativeFixed64CliAdapter'),
    'NativeFixed64ConsumerError': ('.docking.native_fixed64_consumers', 'NativeFixed64ConsumerError'),
    'NativeFixed64DiagnosticBenchmarkAdapter': ('.docking.native_fixed64_consumers', 'NativeFixed64DiagnosticBenchmarkAdapter'),
    'NativeFixed64EvidenceV1': ('.docking.native_fixed64_consumers', 'NativeFixed64EvidenceV1'),
    'NativeFixed64EvidenceV2': ('.docking.native_fixed64_consumers', 'NativeFixed64EvidenceV2'),
    'NativeFixed64EvidenceV3': ('.docking.native_fixed64_consumers', 'NativeFixed64EvidenceV3'),
    'NativeFixed64ProductShadowAdapter': ('.docking.native_fixed64_consumers', 'NativeFixed64ProductShadowAdapter'),
    'NativeFixed64PythonApi': ('.docking.native_fixed64_consumers', 'NativeFixed64PythonApi'),
    'NativeRepositorySyntheticD0CpuParityReceiptV1': ('.docking.native_cpu_parity', 'NativeRepositorySyntheticD0CpuParityReceiptV1'),
    'NeighborBuildDiagnostics': ('.geometry', 'NeighborBuildDiagnostics'),
    'NeighborOverflowError': ('.geometry', 'NeighborOverflowError'),
    'PIPELINE_CLAIM_BLOCKERS': ('.docking.pipeline', 'PIPELINE_CLAIM_BLOCKERS'),
    'ParityAwareLocalEnergyModel': ('.ai', 'ParityAwareLocalEnergyModel'),
    'PhysicsGateResult': ('.ai', 'PhysicsGateResult'),
    'PhysicsGateThresholds': ('.ai', 'PhysicsGateThresholds'),
    'PhysicsLossWeights': ('.ai', 'PhysicsLossWeights'),
    'PhysicsObjectiveResult': ('.ai', 'PhysicsObjectiveResult'),
    'ProjectionDiagnostics': ('.physics', 'ProjectionDiagnostics'),
    'ProjectionRankError': ('.physics', 'ProjectionRankError'),
    'REFERENCE_CLAIM_BLOCKERS': ('.engine', 'REFERENCE_CLAIM_BLOCKERS'),
    'REFERENCE_EXECUTION_MODE': ('.engine', 'REFERENCE_EXECUTION_MODE'),
    'REPOSITORY_SYNTHETIC_D0_CPU_PARITY_POLICY_SHA256': ('.docking.native_cpu_parity', 'REPOSITORY_SYNTHETIC_D0_CPU_PARITY_POLICY_SHA256'),
    'REPOSITORY_SYNTHETIC_D0_CPU_PARITY_PROFILE_ID': ('.docking.native_cpu_parity', 'REPOSITORY_SYNTHETIC_D0_CPU_PARITY_PROFILE_ID'),
    'REPOSITORY_SYNTHETIC_D0_CPU_PARITY_SCHEMA_ID': ('.docking.native_cpu_parity', 'REPOSITORY_SYNTHETIC_D0_CPU_PARITY_SCHEMA_ID'),
    'REPOSITORY_SYNTHETIC_D0_NATIVE_ACKNOWLEDGMENT': ('.docking.native_cpu_parity', 'REPOSITORY_SYNTHETIC_D0_NATIVE_ACKNOWLEDGMENT'),
    'RIGID_PROJECTION_NOTE': ('.engine', 'RIGID_PROJECTION_NOTE'),
    'RadiusGraphConfig': ('.geometry', 'RadiusGraphConfig'),
    'Residue': ('.molecular', 'Residue'),
    'SCORER_SOURCE_OBSERVATION_MODE': ('.scorer_source_observation', 'SCORER_SOURCE_OBSERVATION_MODE'),
    'SCORER_SOURCE_OBSERVATION_SCHEMA_ID': ('.scorer_source_observation', 'SCORER_SOURCE_OBSERVATION_SCHEMA_ID'),
    'SEALED_CANONICAL_COMPONENT_BINDING': ('.docking.pipeline', 'SEALED_CANONICAL_COMPONENT_BINDING'),
    'SOURCE_OBSERVED_INPUT_BOUND_VERIFICATION_SCHEMA_ID': ('.scorer_source_observation', 'SOURCE_OBSERVED_INPUT_BOUND_VERIFICATION_SCHEMA_ID'),
    'SYNTHETIC_D0_FIXTURE_ID': ('.docking.pipeline', 'SYNTHETIC_D0_FIXTURE_ID'),
    'SYNTHETIC_D0_FIXTURE_MANIFEST_SHA256': ('.docking.pipeline', 'SYNTHETIC_D0_FIXTURE_MANIFEST_SHA256'),
    'SYNTHETIC_D0_FIXTURE_ONLY_BLOCKER': ('.docking.pipeline', 'SYNTHETIC_D0_FIXTURE_ONLY_BLOCKER'),
    'SYNTHETIC_D0_FIXTURE_REQUEST_SHA256': ('.docking.pipeline', 'SYNTHETIC_D0_FIXTURE_REQUEST_SHA256'),
    'SYNTHETIC_ONLY_ACKNOWLEDGMENT': ('.docking.pipeline', 'SYNTHETIC_ONLY_ACKNOWLEDGMENT'),
    'ScorerSourceObservationError': ('.scorer_source_observation', 'ScorerSourceObservationError'),
    'ScorerSourceObservationReceipt': ('.scorer_source_observation', 'ScorerSourceObservationReceipt'),
    'SearchFingerprintMaterialError': ('.docking.search_fingerprint_material', 'SearchFingerprintMaterialError'),
    'SourceObservedInputBoundVerificationReceipt': ('.scorer_source_observation', 'SourceObservedInputBoundVerificationReceipt'),
    'SparseNeighborGraph': ('.ai', 'SparseNeighborGraph'),
    'StandaloneConsumerEnvelopeV1': ('.docking.consumers', 'StandaloneConsumerEnvelopeV1'),
    'StandaloneDiagnosticBenchmarkAdapter': ('.docking.consumers', 'StandaloneDiagnosticBenchmarkAdapter'),
    'StandaloneDockingPythonApi': ('.docking.consumers', 'StandaloneDockingPythonApi'),
    'StandaloneProductShadowAdapter': ('.docking.consumers', 'StandaloneProductShadowAdapter'),
    'StructureProvenance': ('.molecular', 'StructureProvenance'),
    'SyntheticD0FixtureAdmissionV1': ('.docking.pipeline', 'SyntheticD0FixtureAdmissionV1'),
    'TemporalRollout': ('.ai', 'TemporalRollout'),
    'TemporalStateGNN': ('.ai', 'TemporalStateGNN'),
    'TorsionTopologyGNN': ('.ai', 'TorsionTopologyGNN'),
    'UNVERIFIED_COMPONENT_BINDING': ('.docking.pipeline', 'UNVERIFIED_COMPONENT_BINDING'),
    'UNVERIFIED_COMPONENT_BLOCKER': ('.docking.pipeline', 'UNVERIFIED_COMPONENT_BLOCKER'),
    'UNVERIFIED_SIDE_EFFECT_BLOCKER': ('.docking.pipeline', 'UNVERIFIED_SIDE_EFFECT_BLOCKER'),
    'UnitCell': ('.molecular', 'UnitCell'),
    'ValidationReport': ('.molecular', 'ValidationReport'),
    'axis_angle_matrix': ('.ai', 'axis_angle_matrix'),
    'build_compact_radius_graph': ('.geometry', 'build_compact_radius_graph'),
    'build_deterministic_atom_features': ('.features', 'build_deterministic_atom_features'),
    'canonical_coordinates_sha256': ('.molecular', 'canonical_coordinates_sha256'),
    'canonical_system_sha256': ('.molecular', 'canonical_system_sha256'),
    'canonical_topology_sha256': ('.molecular', 'canonical_topology_sha256'),
    'chemical_graph_sha256': ('.molecular', 'chemical_graph_sha256'),
    'compose_energy_terms': ('.physics', 'compose_energy_terms'),
    'evaluate_physics_gates': ('.ai', 'evaluate_physics_gates'),
    'fixed_rank_orthogonal_complement': ('.physics', 'fixed_rank_orthogonal_complement'),
    'fixed_rank_projection_adjoint': ('.physics', 'fixed_rank_projection_adjoint'),
    'indexed_topology_sha256': ('.molecular', 'indexed_topology_sha256'),
    'physics_informed_objective': ('.ai', 'physics_informed_objective'),
    'project_rigid_body_forces': ('.physics', 'project_rigid_body_forces'),
    'recompute_search_fingerprint_sha256': ('.docking.search_fingerprint_material', 'recompute_search_fingerprint_sha256'),
    'repository_synthetic_d0_fixture_admission': ('.docking.pipeline', 'repository_synthetic_d0_fixture_admission'),
    'require_valid_all_atom_system': ('.molecular', 'require_valid_all_atom_system'),
    'run_internal_cpu_reference': ('.engine', 'run_internal_cpu_reference'),
    'run_native_fixed64_surface': ('.docking.native_fixed64_consumers', 'run_native_fixed64_surface'),
    'run_repository_synthetic_d0_cpu_parity': ('.docking.native_cpu_parity', 'run_repository_synthetic_d0_cpu_parity'),
    'run_standalone_docking': ('.docking.consumers', 'run_standalone_docking'),
    'source_bound_topology_sha256': ('.molecular', 'source_bound_topology_sha256'),
    'torsion_tree_forward_kinematics': ('.ai', 'torsion_tree_forward_kinematics'),
    'validate_all_atom_system': ('.molecular', 'validate_all_atom_system'),
    'install_execution_parameter_attestation': ('.execution_parameter_attestation', '_install_execution_parameter_attestation'),
    'install_scorer_source_observation': ('.scorer_source_observation', '_install_scorer_source_observation'),
    'install_search_fingerprint_material': ('.docking.search_fingerprint_material', '_install_search_fingerprint_material'),
    'install_stack_round1_hardening': ('.stack_round1_hardening', '_install_stack_round1_hardening'),
    'install_stack_round1_minimization_compat': ('.stack_round1_minimization_compat', '_install_stack_round1_minimization_compat'),
    'install_stack_round2_evaluator': ('.stack_round2_evaluator', '_install_stack_round2_evaluator'),
    'install_stack_round3_integrity_compat': ('.stack_round3_integrity_compat', '_install_stack_round3_integrity_compat'),
    'install_stack_round3_list_compat': ('.stack_round3_list_compat', '_install_stack_round3_list_compat'),
    'install_stack_round3_molecular': ('.stack_round3_molecular', '_install_stack_round3_molecular'),
}

_LEGACY_STATE: dict[str, object] = {}

_LEGACY_CORE_SUBMODULES = {"molecular", "io", "docking", "contracts", "_array_backend"}
_LEGACY_SHA_NAMES = {
    "VERIFIED_SOURCE_RUNTIME_HARDENING_SHA256",
    "STACK_ROUND1_HARDENING_SHA256",
    "STACK_ROUND1_MINIMIZATION_COMPAT_SHA256",
    "STACK_ROUND2_EVALUATOR_SHA256",
    "STACK_ROUND3_MOLECULAR_SHA256",
    "STACK_ROUND3_INTEGRITY_COMPAT_SHA256",
    "STACK_ROUND3_LIST_COMPAT_SHA256",
    "SEARCH_FINGERPRINT_MATERIAL_SHA256",
    "EXECUTION_PARAMETER_ATTESTATION_SHA256",
    "SCORER_SOURCE_OBSERVATION_SHA256",
}


_INSTALLED_STEPS: set[str] = set()
_IN_PROGRESS_STEPS: set[str] = set()


def _module_is_initializing(module_name: str) -> bool:
    mod = _sys.modules.get(module_name)
    if mod is None:
        return False
    spec = getattr(mod, "__spec__", None)
    return bool(getattr(spec, "_initializing", False))


def _run_legacy_step(
    step_key: str,
    state_name: str,
    loader,
    *,
    defer_if_initializing: tuple[str, ...] = (),
) -> None:
    if step_key in _INSTALLED_STEPS or step_key in _IN_PROGRESS_STEPS:
        return
    if any(_module_is_initializing(mod_name) for mod_name in defer_if_initializing):
        return
    _IN_PROGRESS_STEPS.add(step_key)
    try:
        _LEGACY_STATE[state_name] = loader()
    except ImportError as exc:
        if "partially initialized module" in str(exc):
            return
        raise
    else:
        _INSTALLED_STEPS.add(step_key)
    finally:
        _IN_PROGRESS_STEPS.discard(step_key)


def _ensure_legacy_installers() -> None:
    """Run the historical torch-era stack installers lazily and re-entrantly."""
    if _LEGACY_STATE.get("installed"):
        return
    # Keep original ordering and SHA receipts while deferring any step whose
    # target module is currently mid-import so submodule-first imports never
    # trigger circular ImportErrors.
    if "vsh" not in _INSTALLED_STEPS:
        if hasattr(_sys, "_betelgeuze_reference_minimization_validation_source_finder"):
            def _load_vsh() -> str:
                from .runtime_snapshot_hardening import (
                    install_verified_source_runtime_hardening as _install_vsh,
                )
                return _install_vsh()
            _run_legacy_step("vsh", "VERIFIED_SOURCE_RUNTIME_HARDENING_SHA256", _load_vsh)
        else:
            _LEGACY_STATE["VERIFIED_SOURCE_RUNTIME_HARDENING_SHA256"] = ""
            _INSTALLED_STEPS.add("vsh")

    def _load_i1() -> str:
        from .stack_round1_hardening import install_stack_round1_hardening as _i1
        return _i1()

    def _load_i2() -> str:
        from .stack_round1_minimization_compat import (
            install_stack_round1_minimization_compat as _i2,
        )
        return _i2()

    def _load_i3() -> str:
        from .stack_round2_evaluator import install_stack_round2_evaluator as _i3
        return _i3()

    def _load_i4() -> str:
        from .stack_round3_molecular import install_stack_round3_molecular as _i4
        return _i4()

    def _load_i5() -> str:
        from .stack_round3_integrity_compat import (
            install_stack_round3_integrity_compat as _i5,
        )
        return _i5()

    def _load_i6() -> str:
        from .stack_round3_list_compat import install_stack_round3_list_compat as _i6
        return _i6()

    def _load_i7() -> str:
        from .docking.search_fingerprint_material import (
            install_search_fingerprint_material as _i7,
        )
        return _i7()

    def _load_i8() -> str:
        from .execution_parameter_attestation import (
            install_execution_parameter_attestation as _i8,
        )
        return _i8()

    def _load_i9() -> str:
        from .scorer_source_observation import install_scorer_source_observation as _i9
        return _i9()

    _run_legacy_step("i1", "STACK_ROUND1_HARDENING_SHA256", _load_i1)
    _run_legacy_step("i2", "STACK_ROUND1_MINIMIZATION_COMPAT_SHA256", _load_i2)
    _run_legacy_step(
        "i3",
        "STACK_ROUND2_EVALUATOR_SHA256",
        _load_i3,
        defer_if_initializing=(
            "betelgeuze_engine_v2.benchmark.public_evaluator",
            "betelgeuze_engine_v2.benchmark.public_evaluator_authenticated",
        ),
    )
    _run_legacy_step("i4", "STACK_ROUND3_MOLECULAR_SHA256", _load_i4)
    _run_legacy_step("i5", "STACK_ROUND3_INTEGRITY_COMPAT_SHA256", _load_i5)
    _run_legacy_step("i6", "STACK_ROUND3_LIST_COMPAT_SHA256", _load_i6)
    _run_legacy_step(
        "i7",
        "SEARCH_FINGERPRINT_MATERIAL_SHA256",
        _load_i7,
        defer_if_initializing=("betelgeuze_engine_v2.docking.search_fingerprint_material",),
    )
    _run_legacy_step(
        "i8",
        "EXECUTION_PARAMETER_ATTESTATION_SHA256",
        _load_i8,
        defer_if_initializing=(
            "betelgeuze_engine_v2.reference_pocket",
            "betelgeuze_engine_v2.input_bound_verifier",
            "betelgeuze_engine_v2.execution_parameter_attestation",
        ),
    )
    _run_legacy_step(
        "i9",
        "SCORER_SOURCE_OBSERVATION_SHA256",
        _load_i9,
        defer_if_initializing=(
            "betelgeuze_engine_v2.reference_pocket",
            "betelgeuze_engine_v2.input_bound_verifier",
            "betelgeuze_engine_v2.scorer_source_observation",
        ),
    )
    if len(_INSTALLED_STEPS) >= 10:
        _LEGACY_STATE["installed"] = True


def __getattr__(name: str):
    if name in _LEGACY_SHA_NAMES:
        _ensure_legacy_installers()
        value = _LEGACY_STATE.get(name, "")
        globals()[name] = value
        return value
    if name in _LEGACY_STATE:
        value = _LEGACY_STATE[name]
        globals()[name] = value
        return value
    spec = _LAZY_EXPORTS.get(name)
    if spec is not None:
        mod_name, attr = spec
        if name.startswith("install_") or mod_name.startswith(".molecular"):
            module = _importlib.import_module(mod_name, __name__)
        else:
            _ensure_legacy_installers()
            module = _importlib.import_module(mod_name, __name__)
        value = getattr(module, attr)
        globals()[name] = value
        return value
    # Allow ``from betelgeuze_engine_v2 import <submodule>`` without eager torch.
    if not name.startswith("__"):
        if name == "stack_round3_integrity_compat":
            _ensure_legacy_installers()
        try:
            module = _importlib.import_module(f".{name}", __name__)
        except ModuleNotFoundError:
            module = None
        if module is not None:
            globals()[name] = module
            return module
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = [
    'ALL_ATOM_SCHEMA_ID',
    'ATOM_FEATURE_NAMES',
    'ATOM_FEATURE_SCHEMA_VERSION',
    'ATTESTED_INPUT_BOUND_VERIFICATION_SCHEMA_ID',
    'CHECKPOINT_SCHEMA_VERSION',
    'CURRENT_V7_FIXED64_PROFILE_ID',
    'CLI_EXECUTION_PARAMETERS_SCHEMA_ID',
    'DISTRIBUTION_NAME',
    'DISTRIBUTION_VERSION',
    'DOCKING_SEARCH_FINGERPRINT_SCHEMA_ID',
    'DOCKING_SEARCH_RESULT_SCHEMA_ID',
    'ENGINE_API_VERSION',
    'ENGINE_RESULT_SCHEMA_VERSION',
    'EXECUTION_PARAMETER_ATTESTATION_SHA256',
    'MAX_COMPACT_ATOMS_PER_CELL',
    'MAX_COMPACT_NEIGHBORS',
    'MAX_FIXED_PROJECTION_RANK',
    'NEIGHBOR_SCHEMA_VERSION',
    'REFERENCE_CLAIM_BLOCKERS',
    'REFERENCE_EXECUTION_MODE',
    'RIGID_PROJECTION_NOTE',
    'RUNTIME_INPUT_SCHEMA_VERSION',
    'SCORER_SOURCE_OBSERVATION_MODE',
    'SCORER_SOURCE_OBSERVATION_SCHEMA_ID',
    'SCORER_SOURCE_OBSERVATION_SHA256',
    'SEARCH_FINGERPRINT_MATERIAL_SHA256',
    'SOURCE_OBSERVED_INPUT_BOUND_VERIFICATION_SCHEMA_ID',
    'STACK_ROUND1_HARDENING_SHA256',
    'STACK_ROUND1_MINIMIZATION_COMPAT_SHA256',
    'STACK_ROUND2_EVALUATOR_SHA256',
    'STACK_ROUND3_INTEGRITY_COMPAT_SHA256',
    'STACK_ROUND3_LIST_COMPAT_SHA256',
    'STACK_ROUND3_MOLECULAR_SHA256',
    'VERIFIED_SOURCE_RUNTIME_HARDENING_SHA256',
    'VERSION_TAXONOMY',
    'AllAtomSystem',
    'Atom',
    'AtomFeatureBatch',
    'AttestedInputBoundVerificationReceipt',
    'Bond',
    'Chain',
    'ClaimBlocker',
    'ClaimStage',
    'CompactNeighborList',
    'EnergyCompositionResult',
    'EnergyForcePrediction',
    'EnergyTermResult',
    'EngineExecutionProvenance',
    'EXTERNAL_AUTHORITY_BLOCKERS',
    'PIPELINE_CLAIM_BLOCKERS',
    'ExecutionParameterAttestationError',
    'IndependentEngineV2',
    'IndependentEngineV2Config',
    'IndependentEngineV2Result',
    'DockingPipeline',
    'DockingPipelineError',
    'DockingPipelineProfileV1',
    'DockingPipelineRequestV1',
    'DockingPipelineResultV1',
    'CandidateEvidenceV1',
    'SEALED_CANONICAL_COMPONENT_BINDING',
    'SYNTHETIC_D0_FIXTURE_ID',
    'SYNTHETIC_D0_FIXTURE_MANIFEST_SHA256',
    'SYNTHETIC_D0_FIXTURE_ONLY_BLOCKER',
    'SYNTHETIC_D0_FIXTURE_REQUEST_SHA256',
    'SYNTHETIC_ONLY_ACKNOWLEDGMENT',
    'UNVERIFIED_COMPONENT_BINDING',
    'UNVERIFIED_COMPONENT_BLOCKER',
    'UNVERIFIED_SIDE_EFFECT_BLOCKER',
    'SyntheticD0FixtureAdmissionV1',
    'repository_synthetic_d0_fixture_admission',
    'DIAGNOSTIC_BENCHMARK_SCOPE',
    'StandaloneConsumerEnvelopeV1',
    'StandaloneDiagnosticBenchmarkAdapter',
    'StandaloneDockingPythonApi',
    'StandaloneProductShadowAdapter',
    'run_standalone_docking',
    'NativeFixed64CliAdapter',
    'NativeFixed64ConsumerError',
    'NativeFixed64DiagnosticBenchmarkAdapter',
    'NativeFixed64EvidenceV1',
    'NativeFixed64EvidenceV2',
    'NativeFixed64EvidenceV3',
    'NativeFixed64ProductShadowAdapter',
    'NativeFixed64PythonApi',
    'run_native_fixed64_surface',
    'NativeCpuParityError',
    'NativeRepositorySyntheticD0CpuParityReceiptV1',
    'REPOSITORY_SYNTHETIC_D0_CPU_PARITY_POLICY_SHA256',
    'REPOSITORY_SYNTHETIC_D0_CPU_PARITY_PROFILE_ID',
    'REPOSITORY_SYNTHETIC_D0_CPU_PARITY_SCHEMA_ID',
    'REPOSITORY_SYNTHETIC_D0_NATIVE_ACKNOWLEDGMENT',
    'run_repository_synthetic_d0_cpu_parity',
    'IndependentPhysicsProvider',
    'KinematicResult',
    'LocalEnergyConfig',
    'LocalEnergyTerms',
    'MolecularIntegrityError',
    'MolecularValidationError',
    'NeighborBuildDiagnostics',
    'NeighborOverflowError',
    'ParityAwareLocalEnergyModel',
    'PhysicsGateResult',
    'PhysicsGateThresholds',
    'PhysicsLossWeights',
    'PhysicsObjectiveResult',
    'ProjectionDiagnostics',
    'ProjectionRankError',
    'QuantityDescriptor',
    'RadiusGraphConfig',
    'Residue',
    'ScorerSourceObservationError',
    'ScorerSourceObservationReceipt',
    'SearchFingerprintMaterialError',
    'SourceObservedInputBoundVerificationReceipt',
    'SparseNeighborGraph',
    'StructureProvenance',
    'TemporalRollout',
    'TemporalStateGNN',
    'TorsionTopologyGNN',
    'UNCALIBRATED_ENERGY',
    'UNCALIBRATED_FORCE',
    'UnitCell',
    'ValidationReport',
    'axis_angle_matrix',
    'build_compact_radius_graph',
    'build_deterministic_atom_features',
    'canonical_coordinates_sha256',
    'canonical_system_sha256',
    'canonical_topology_sha256',
    'chemical_graph_sha256',
    'compose_energy_terms',
    'evaluate_physics_gates',
    'fixed_rank_orthogonal_complement',
    'fixed_rank_projection_adjoint',
    'indexed_topology_sha256',
    'physics_informed_objective',
    'project_rigid_body_forces',
    'recompute_search_fingerprint_sha256',
    'require_valid_all_atom_system',
    'run_internal_cpu_reference',
    'source_bound_topology_sha256',
    'torsion_tree_forward_kinematics',
    'validate_all_atom_system',
]

# Preserve the historical eager-installer behavior for legacy processes that
# already imported torch before Engine v2; pure NumPy inference processes never
# enter this branch.
if _sys.modules.get("torch") is not None:
    _ensure_legacy_installers()
