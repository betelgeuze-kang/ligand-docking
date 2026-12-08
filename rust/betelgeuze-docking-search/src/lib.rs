//! Deterministic, bounded docking-search primitives owned by Betelgeuze.
//!
//! The crate is deliberately independent of Python, benchmark oracles, external
//! solvers, and serialization frameworks. Public models use canonical angstrom,
//! radian, kcal/mol, and kcal/(mol·angstrom) units so a thin FFI bridge can
//! convert ordinary vectors without sharing an implementation with an oracle.

mod anchors;
#[cfg(feature = "research-instrumentation")]
pub mod allocation;
#[cfg(feature = "research-instrumentation")]
pub mod backtracking;
pub use anchors::{compatible_combinations, AnchorCombination, AnchorPair};
mod cluster;
mod error;
mod geometry;
mod identity;
mod model;
mod prune;
mod receipt;
mod refine;
#[cfg(feature = "research-instrumentation")]
mod trajectory;
mod search;
mod sha256;
mod short_range;
mod so3;
mod surface;
#[cfg(feature = "research-instrumentation")]
pub mod targets;
mod validity;

pub use error::{EvaluationError, SearchError, SearchErrorCode};
pub use geometry::{Quaternion, Vec3};
#[cfg(feature = "research-instrumentation")]
pub use model::RefinementPolicy;
pub use model::{
    AnchorId, AnchorKind, CandidateKey, CandidateReason, CandidateRow, CandidateStatus,
    EnergyForceEvaluator, LigandAnchor, LigandAtom, PlacementMode, RankedPose, ReceptorAtom,
    SearchConfig, SearchInput, SearchResult, SurfaceId, SurfaceSample, MAX_ANCHOR_COMBINATIONS,
    MAX_CANDIDATE_COORDINATES, MAX_COMPATIBLE_SINGLE_ANCHOR_PAIRS, MAX_EVALUATION_DETAIL_BYTES,
    MAX_GENERATED_CANDIDATES, MAX_LEDGER_PAYLOAD_BYTES, MAX_LIGAND_ANCHORS, MAX_LIGAND_ATOMS,
    MAX_ORIENTATIONS, MAX_PAIR_EVALUATIONS, MAX_RECEPTOR_ATOMS, MAX_REFINEMENT_STEPS,
    MAX_SURFACE_SAMPLES, MAX_TOP_K,
};
pub use receipt::SearchReceipt;
pub use prune::SelectionCounters;
#[cfg(feature = "research-instrumentation")]
pub use search::{
    select_candidates, selection_error_code_name, selection_event_payload_sha256,
    selection_manifest_sha256, selection_sha256_hex,
    SelectionAdmission, SelectionEnvelope, SelectionEvidence, SelectionEvidenceRoot,
    SelectionExternalLogReconcileReport, SelectionExternalLogStatus, SelectionFailure,
    SelectionLedger, SelectionLockOutcome,
    SelectionMetadata, SelectionProvenance,
    SelectionReceipt, SelectionReceiptKind, SelectionRow, SelectionSnapshot, SelectionStage,
    SelectionTerminalStatus, SELECTION_BLOCKED_ACTIVE_OWNER, SELECTION_CLAIM_SCHEMA_ID,
    SELECTION_COMMIT_STATE_UNKNOWN, SELECTION_EVIDENCE_CONFLICT,
    SELECTION_EVIDENCE_ROOT_ENV, SELECTION_EVIDENCE_SCHEMA_ID,
    SELECTION_EVENT_PAYLOAD_SCHEMA_ID, SELECTION_EXTERNAL_LOG_SCHEMA_ID,
    SELECTION_FAILURE_LEDGER_SCHEMA_ID,
    SELECTION_LEDGER_SCHEMA_ID, SELECTION_PINNED_LIGAND_ATOMS, SELECTION_PINNED_RECEPTOR_ATOMS,
    SELECTION_RECEIPT_SCHEMA_ID, SELECTION_RECOVERED_INCOMPLETE, SELECTION_SCHEMA_ID,
    SELECTION_SLOT_COUNT, SELECTION_TERMINAL_COMMIT_V2_SCHEMA_ID,
};
pub use search::{generate_geometry_candidates, generate_geometry_candidates_with_ledger, search, search_default, search_short_range, GeometryCandidate, GeometryFailure};
#[cfg(feature = "research-instrumentation")]
pub use search::{search_default_with_trajectory, search_short_range_with_trajectory};
#[cfg(feature = "research-instrumentation")]
pub use trajectory::{
    CandidateRunStatus, Trajectory, TrajectoryAtomMapping, TrajectoryIdentity,
    TRAJECTORY_SCHEMA_ID,
};
pub use short_range::{ShortRangeConfig, ShortRangeEvaluator};
#[cfg(feature = "research-instrumentation")]
pub use refine::{
    research_backtracking_policy_identity, research_refine_backtracking, research_refine_trace,
    research_refine_trajectory,
    ResearchBacktrackingTrajectory, ResearchFinalObservation, ResearchRefinementTrace,
    ResearchRefinementTrajectory,
};
#[cfg(feature = "research-instrumentation")]
pub use short_range::EnergyTerms;
pub use so3::{orientations, Orientation};

/// Frozen contract for deterministic search inputs, stage ordering, and receipts.
pub const SEARCH_SCHEMA_ID: &str = "betelgeuze.docking_search/2.0.0";

/// Frozen receipt schema for stage denominators and bounded allocations.
pub const SEARCH_RECEIPT_SCHEMA_ID: &str = "betelgeuze.docking_search_receipt/2.0.0";

/// Coulomb conversion factor in kcal·angstrom/(mol·e²).
pub const COULOMB_KCAL_ANGSTROM_PER_MOL_E2: f64 = 332.063_713_299;
