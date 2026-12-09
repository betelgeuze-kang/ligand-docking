//! Opt-in Engine V2 selection transaction (unit 07).
//!
//! The transaction owns the token lock from state classification through commit
//! verification, executes at most one engine attempt, publishes create-new
//! evidence, and projects only verified commits to the derived external log.
//! Nothing here is wired into the default product path.

use crate::identity;
use crate::model::{SearchConfig, SearchInput, SearchResult};
use crate::search_short_range;
use crate::selection_admission::{AdmissionToken, SelectionAdmission};
use crate::selection_evidence::{
    publish_evidence_document, read_stored_evidence, read_terminal_marker, write_claim,
    write_terminal_marker, EvidenceRoot, EvidenceWrite, StoredEvidenceState, TerminalMarker,
    TerminalStatus, TokenClaim, LEDGER_FILE, RECEIPT_FILE,
};
use crate::selection_evidence_codec::{
    bind_commit, CodecError, RunEnvelope, RunIdentity, SelectionApproval,
};
use crate::selection_external_log::{project_verified_commit, ExternalLogStatus};
use crate::short_range::ShortRangeConfig;

/// Canonical run envelope document name inside a run directory.
pub const RUN_ENVELOPE_FILE: &str = "run-envelope.json";
/// Canonical approval document name next to the run directory.
pub const SELECTION_APPROVAL_FILE: &str = "selection-approval.json";

const STORED_RECEIPT_SCHEMA_ID: &str = "o24.engine_v2.selection_receipt_document/1.0.0";
const STORED_LEDGER_SCHEMA_ID: &str = "o24.engine_v2.selection_ledger_document/1.0.0";
const SHORT_RANGE_EVALUATOR_ID: &str = "betelgeuze_short_range_analytic/1.0.0";

/// Whether *this call* consumed an admission.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ConsumedState {
    /// The call recorded consumption of the admission object.
    Consumed,
    /// The call did not consume an admission.
    NotConsumed,
    /// The call could not determine whether consumption was recorded.
    Unknown,
}

/// Durable claim state judged from storage within the supported failure model.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum DurableClaimState {
    /// A valid claim is stored.
    Present,
    /// A valid claim is provably absent.
    Absent,
    /// The claim's existence or validity cannot be determined (fail closed).
    Unknown,
}

/// Why a transaction never reached the engine.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum NotAttemptedReason {
    /// The envelope/approval/digest binding was rejected.
    ApprovalRejected,
    /// The evaluator identity is not confirmed for a transactional run.
    IdentityUnconfirmed,
    /// The envelope describes a legacy execution contract.
    LegacyExecutionRefused,
    /// Another writer holds the token lock.
    Blocked,
    /// Stored evidence exists that this transaction may not re-execute.
    StateUnknown,
    /// A precondition outside the run itself failed.
    PreconditionFailed,
}

/// How a transaction failed.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TransactionFailure {
    /// Stable machine-readable classification.
    pub kind: &'static str,
    /// Human-readable detail; never an authority source.
    pub detail: String,
}

impl TransactionFailure {
    fn new(kind: &'static str, detail: impl Into<String>) -> Self {
        Self {
            kind,
            detail: detail.into(),
        }
    }
}

/// The judged record attached to every outcome.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct TransactionRecord {
    /// Whether this call consumed an admission.
    pub admission_consumed_this_call: Option<ConsumedState>,
    /// Durable claim state judged during the call.
    pub durable_claim: Option<DurableClaimState>,
    /// Engine attempts performed by this call (0 or 1).
    pub engine_attempts_this_call: u8,
    /// Evaluator calls reported by the engine attempt (0 when none ran).
    pub evaluator_calls: u64,
    /// Whether the evidence now satisfies structural *and* semantic binding.
    pub evidence_persisted: bool,
    /// Stored terminal status, reported verbatim.
    pub terminal_status: Option<String>,
    /// Run identity when the envelope/approval binding was established.
    pub run_identity: Option<RunIdentity>,
    /// Digest of the stored receipt document.
    pub receipt_sha256: Option<[u8; 32]>,
    /// Digest of the stored ledger document.
    pub ledger_sha256: Option<[u8; 32]>,
    /// Digest of the stored terminal marker document.
    pub marker_sha256: Option<[u8; 32]>,
    /// External projection status.
    pub external_log: Option<ExternalLogStatus>,
    /// Lock-release or projection cleanup detail; never reverses a commit.
    pub cleanup_error: Option<String>,
}

/// The transaction outcome.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum TransactionOutcome {
    /// This call executed the engine and committed the evidence.
    EngineCommitted { record: TransactionRecord },
    /// The token already carries a verified commit; nothing ran.
    AlreadyCommitted { record: TransactionRecord },
    /// The engine ran and failed before any commit.
    EngineFailed {
        record: TransactionRecord,
        failure: TransactionFailure,
    },
    /// The engine aborted on its own terms: claim kept, no marker written.
    EngineAborted {
        record: TransactionRecord,
        reason: String,
    },
    /// A fixed64 lane invariant was violated: nothing is committed.
    EngineFixed64InvariantsViolated {
        record: TransactionRecord,
        rollback: RollbackReport,
    },
    /// The transaction was refused before the engine ran.
    NotAttempted {
        record: TransactionRecord,
        reason: NotAttemptedReason,
    },
    /// Commit or stored-evidence judgement is unknown; fail closed.
    CommitStateUnknown {
        record: TransactionRecord,
        failure: TransactionFailure,
    },
}

/// Why the engine stopped without producing a commit.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum EngineStop {
    /// The engine failed in a way that writes no evidence commit.
    Failed(TransactionFailure),
    /// The engine aborted on its own terms; the durable claim stays and no
    /// terminal marker is written.
    Aborted(String),
    /// A fixed64 lane invariant was violated; nothing is committed.
    Fixed64InvariantsViolated(RollbackReport),
}

/// Description of the state the engine rolled back to on an invariant
/// violation. The transaction writes no evidence either way.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct RollbackReport {
    /// Human-readable rollback description.
    pub detail: String,
}

/// A resolved request: canonical envelope, approval, and the exact data objects
/// whose digests the envelope binds.
#[derive(Clone, Debug, PartialEq)]
pub struct RunRequest {
    /// The canonical envelope carried by the run.
    pub envelope: RunEnvelope,
    /// The envelope file bytes exactly as delivered (digest source).
    pub envelope_file_bytes: Vec<u8>,
    /// The approval bound to that envelope file.
    pub approval: SelectionApproval,
    /// The immutable input the envelope binds.
    pub input: SearchInput,
    /// The immutable configuration the envelope binds.
    pub config: SearchConfig,
}

/// Engine output as stored: canonical documents and the call count.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct EngineOutput {
    /// Canonical stored receipt document.
    pub receipt_document: Vec<u8>,
    /// Canonical stored ledger document.
    pub ledger_document: Vec<u8>,
    /// Evaluator calls made by the engine attempt.
    pub evaluator_calls: u64,
}

fn not_attempted(mut record: TransactionRecord, reason: NotAttemptedReason) -> TransactionOutcome {
    record.engine_attempts_this_call = 0;
    TransactionOutcome::NotAttempted { record, reason }
}

fn unknown_commit(
    mut record: TransactionRecord,
    kind: &'static str,
    detail: impl Into<String>,
) -> TransactionOutcome {
    record.evidence_persisted = false;
    TransactionOutcome::CommitStateUnknown {
        record,
        failure: TransactionFailure::new(kind, detail),
    }
}

fn sha256_plain(bytes: &[u8]) -> [u8; 32] {
    let mut hash = crate::sha256::Sha256::new();
    hash.update(bytes);
    hash.finalize()
}

fn hex(bytes: &[u8]) -> String {
    let mut text = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        let _ = std::fmt::Write::write_fmt(&mut text, format_args!("{byte:02x}"));
    }
    text
}

/// Build the canonical stored receipt document from a shipped result.
fn receipt_document(result: &SearchResult) -> Vec<u8> {
    let receipt = &result.receipt;
    format!(
        "{{\"schema_id\":\"{STORED_RECEIPT_SCHEMA_ID}\",\"evaluator_id\":\"{}\",\"evaluator_config_sha256\":\"{}\",\"input_sha256\":\"{}\",\"config_sha256\":\"{}\"}}\n",
        receipt.evaluator_id,
        hex(&receipt.evaluator_config_sha256),
        hex(&receipt.input_sha256),
        hex(&receipt.config_sha256),
    )
    .into_bytes()
}

/// Build the canonical stored ledger document bound to the receipt document.
fn ledger_document(result: &SearchResult, receipt_file_sha256: [u8; 32]) -> Vec<u8> {
    let receipt = &result.receipt;
    format!(
        "{{\"schema_id\":\"{STORED_LEDGER_SCHEMA_ID}\",\"receipt_file_sha256\":\"{}\",\"search_receipt_sha256\":\"{}\",\"evaluator_call_count\":{}}}\n",
        hex(&receipt_file_sha256),
        hex(&receipt.receipt_sha256),
        receipt.evaluator_call_count,
    )
    .into_bytes()
}

/// The shipped engine path: one short-range search.
fn engine_output_from_input(
    input: &SearchInput,
    config: &SearchConfig,
) -> Result<EngineOutput, EngineStop> {
    let result = match search_short_range(input, config, ShortRangeConfig::default()) {
        Ok(result) => result,
        Err(error) => {
            return Err(EngineStop::Failed(TransactionFailure::new(
                "engine",
                error.to_string(),
            )))
        }
    };
    let receipt_document = receipt_document(&result);
    let receipt_sha256 = sha256_plain(&receipt_document);
    let ledger_document = ledger_document(&result, receipt_sha256);
    Ok(EngineOutput {
        receipt_document,
        ledger_document,
        evaluator_calls: result.receipt.evaluator_call_count as u64,
    })
}

/// Execute one transaction for `request` against `root`.
///
/// The engine call is the shipped short-range search; nothing in the default
/// product path calls this function.
#[must_use]
pub fn run_selection_once(root: &EvidenceRoot, request: &RunRequest) -> TransactionOutcome {
    run_with_engine(root, request, engine_output_from_input)
}

fn run_with_engine<F>(root: &EvidenceRoot, request: &RunRequest, engine: F) -> TransactionOutcome
where
    F: FnOnce(&SearchInput, &SearchConfig) -> Result<EngineOutput, EngineStop>,
{
    let token = AdmissionToken::new(request.envelope.token());
    let mut record = TransactionRecord {
        admission_consumed_this_call: Some(ConsumedState::NotConsumed),
        durable_claim: Some(DurableClaimState::Unknown),
        ..TransactionRecord::default()
    };

    // 1-2. Envelope and approval must be the exact canonical documents.
    let Ok(parsed_envelope) = RunEnvelope::parse(&request.envelope_file_bytes) else {
        return not_attempted(record, NotAttemptedReason::ApprovalRejected);
    };
    if parsed_envelope != request.envelope {
        return not_attempted(record, NotAttemptedReason::ApprovalRejected);
    }
    if request.approval.envelope_file_sha256() != sha256_plain(&request.envelope_file_bytes) {
        return not_attempted(record, NotAttemptedReason::ApprovalRejected);
    }
    if request.approval.envelope_sha256() != request.envelope.envelope_sha256() {
        return not_attempted(record, NotAttemptedReason::ApprovalRejected);
    }
    let approval_sha256 = request.approval.approval_sha256();

    // 3. The digests must belong to the same data objects the engine receives.
    if identity::input_sha256(&request.input) != request.envelope.input_sha256()
        || identity::config_sha256(&request.config) != request.envelope.config_sha256()
    {
        return not_attempted(record, NotAttemptedReason::ApprovalRejected);
    }
    if request.envelope.evaluator_config_sha256()
        != crate::identity::short_range_config_sha256(ShortRangeConfig::default())
    {
        return not_attempted(record, NotAttemptedReason::ApprovalRejected);
    }

    // 4-5. Confirmed evaluator identity and the V7 execution guard.
    let evaluator_id = request.envelope.evaluator_id();
    if evaluator_id.to_ascii_lowercase().contains("v7") {
        return not_attempted(record, NotAttemptedReason::LegacyExecutionRefused);
    }
    if evaluator_id != SHORT_RANGE_EVALUATOR_ID {
        return not_attempted(record, NotAttemptedReason::IdentityUnconfirmed);
    }
    record.run_identity = Some(RunIdentity::compute(
        request.envelope.token(),
        request.envelope.envelope_sha256(),
        approval_sha256,
    ));

    // 6. State classification under the token lock.
    let mut admission = SelectionAdmission::new_with_approval(token, approval_sha256);
    let lock = match root.try_lock(token) {
        Ok(Some(lock)) => lock,
        Ok(None) => {
            record.durable_claim = Some(DurableClaimState::Unknown);
            return not_attempted(record, NotAttemptedReason::Blocked);
        }
        Err(_) => {
            record.durable_claim = Some(DurableClaimState::Unknown);
            return unknown_commit(record, "lock", "token lock could not be acquired");
        }
    };

    match read_stored_evidence(root, token, Some(approval_sha256)) {
        Ok(StoredEvidenceState::Pristine) => {
            record.durable_claim = Some(DurableClaimState::Absent);
        }
        Ok(StoredEvidenceState::Incomplete) => {
            record.durable_claim = Some(DurableClaimState::Present);
            return not_attempted(record, NotAttemptedReason::StateUnknown);
        }
        Ok(StoredEvidenceState::Inconsistent) | Ok(StoredEvidenceState::Unreadable) => {
            record.durable_claim = Some(DurableClaimState::Unknown);
            return unknown_commit(record, "state", "stored evidence is not authentic");
        }
        Ok(StoredEvidenceState::Committed) => {
            record.durable_claim = Some(DurableClaimState::Present);
            return replay_committed(root, token, approval_sha256, request, record);
        }
        Err(error) => {
            record.durable_claim = Some(DurableClaimState::Unknown);
            return unknown_commit(
                record,
                "state",
                format!("stored evidence unreadable: {error}"),
            );
        }
    }

    // 7. Claim publication is the consumption record.
    let claim = TokenClaim::new(token, Some(approval_sha256));
    match write_claim(root, &claim) {
        Ok(EvidenceWrite::Written) => {
            let newly = admission.consume();
            record.admission_consumed_this_call = Some(if newly {
                ConsumedState::Consumed
            } else {
                ConsumedState::Unknown
            });
            record.durable_claim = Some(DurableClaimState::Present);
        }
        Ok(EvidenceWrite::AlreadyExists) => {
            record.durable_claim = Some(DurableClaimState::Present);
            return match read_stored_evidence(root, token, Some(approval_sha256)) {
                Ok(StoredEvidenceState::Committed) => {
                    replay_committed(root, token, approval_sha256, request, record)
                }
                _ => unknown_commit(record, "claim", "claim exists without a verified commit"),
            };
        }
        Err(_) => {
            record.durable_claim = Some(DurableClaimState::Unknown);
            record.admission_consumed_this_call = Some(ConsumedState::Unknown);
            return unknown_commit(record, "claim", "claim publication is unverifiable");
        }
    }

    // 8. One engine attempt; failure keeps the claim and writes no marker.
    record.engine_attempts_this_call = 1;
    let output = match engine(&request.input, &request.config) {
        Ok(output) => output,
        Err(EngineStop::Failed(failure)) => {
            record.admission_consumed_this_call = Some(ConsumedState::Consumed);
            return TransactionOutcome::EngineFailed { record, failure };
        }
        Err(EngineStop::Aborted(reason)) => {
            record.admission_consumed_this_call = Some(ConsumedState::Consumed);
            return TransactionOutcome::EngineAborted { record, reason };
        }
        Err(EngineStop::Fixed64InvariantsViolated(rollback)) => {
            record.admission_consumed_this_call = Some(ConsumedState::Consumed);
            return TransactionOutcome::EngineFixed64InvariantsViolated { record, rollback };
        }
    };
    record.evaluator_calls = match record.evaluator_calls.checked_add(output.evaluator_calls) {
        Some(total) => total,
        None => return unknown_commit(record, "engine", "evaluator call count overflowed"),
    };

    // 9. Commit: receipt -> ledger -> marker, create-new only.
    let receipt_sha256 =
        match publish_evidence_document(root, token, RECEIPT_FILE, &output.receipt_document) {
            Ok(digest) => digest,
            Err(_) => return unknown_commit(record, "commit", "receipt publication failed"),
        };
    record.receipt_sha256 = Some(receipt_sha256);
    let ledger_sha256 =
        match publish_evidence_document(root, token, LEDGER_FILE, &output.ledger_document) {
            Ok(digest) => digest,
            Err(_) => return unknown_commit(record, "commit", "ledger publication failed"),
        };
    record.ledger_sha256 = Some(ledger_sha256);
    let marker = TerminalMarker::new(
        token,
        TerminalStatus::Success,
        receipt_sha256,
        ledger_sha256,
    );
    match write_terminal_marker(root, &marker) {
        Ok(_) => {}
        Err(_) => return unknown_commit(record, "commit", "terminal marker publication failed"),
    }
    record.marker_sha256 = Some(marker.sha256());

    // 10. Re-verify structural and semantic binding while the lock is held.
    let committed = verify_commit(root, token, approval_sha256, request, &record);
    match committed {
        Ok(()) => {
            record.evidence_persisted = true;
            record.terminal_status = Some(TerminalStatus::Success.id().to_owned());
        }
        Err(failure) => {
            record.admission_consumed_this_call = Some(ConsumedState::Consumed);
            return TransactionOutcome::CommitStateUnknown { record, failure };
        }
    }

    // 11. Release the lock; a cleanup error never reverses the commit.
    match lock.release() {
        Ok(()) | Err(_) => {}
    }

    // 12. Project only the verified commit to the derived external log.
    let (status, _error) = project_verified_commit(root, token);
    record.external_log = Some(status);
    record.admission_consumed_this_call = Some(ConsumedState::Consumed);
    TransactionOutcome::EngineCommitted { record }
}

fn replay_committed(
    root: &EvidenceRoot,
    token: AdmissionToken,
    approval_sha256: [u8; 32],
    request: &RunRequest,
    mut record: TransactionRecord,
) -> TransactionOutcome {
    record.admission_consumed_this_call = Some(ConsumedState::NotConsumed);
    match verify_commit(root, token, approval_sha256, request, &record) {
        Ok(()) => {
            record.evidence_persisted = true;
            record.engine_attempts_this_call = 0;
            if let Ok(Some(bytes)) = read_terminal_marker(root, token) {
                if let Some(snapshot) = crate::selection_evidence::marker_snapshot(&bytes) {
                    record.terminal_status = Some(snapshot.terminal_status.id().to_owned());
                }
            }
            TransactionOutcome::AlreadyCommitted { record }
        }
        Err(failure) => unknown_commit(record, failure.kind, failure.detail),
    }
}

fn verify_commit(
    root: &EvidenceRoot,
    token: AdmissionToken,
    approval_sha256: [u8; 32],
    request: &RunRequest,
    record: &TransactionRecord,
) -> Result<(), TransactionFailure> {
    let marker_bytes = read_terminal_marker(root, token)
        .map_err(|error| TransactionFailure::new("state", format!("marker unreadable: {error}")))?
        .ok_or_else(|| TransactionFailure::new("state", "marker is absent"))?;
    let receipt_bytes =
        std::fs::read(root.run_directory(token).join(RECEIPT_FILE)).map_err(|error| {
            TransactionFailure::new("state", format!("receipt unreadable: {error}"))
        })?;
    let ledger_bytes = std::fs::read(root.run_directory(token).join(LEDGER_FILE))
        .map_err(|error| TransactionFailure::new("state", format!("ledger unreadable: {error}")))?;
    match bind_commit(
        request.envelope.token(),
        Some(approval_sha256),
        Some(&request.approval),
        Some(&request.envelope),
        &marker_bytes,
        &receipt_bytes,
        &ledger_bytes,
    ) {
        Ok(identity) => {
            let _ = identity;
            let _ = record;
            Ok(())
        }
        Err(error) => Err(TransactionFailure::new("codec", codec_detail(error))),
    }
}

fn codec_detail(error: CodecError) -> String {
    match error {
        CodecError::Malformed(reason) | CodecError::Mismatch(reason) => reason.to_owned(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{
        AnchorId, AnchorKind, LigandAnchor, LigandAtom, ReceptorAtom, SurfaceId, SurfaceSample,
    };
    use crate::selection_evidence_codec::RUN_ENVELOPE_SCHEMA_ID;
    use crate::Vec3;
    use std::sync::atomic::{AtomicUsize, Ordering};

    const MARKER_NAME: &str = "terminal-commit.json";

    fn token() -> [u8; 32] {
        [0xE5; 32]
    }

    fn unique_root(label: &str) -> EvidenceRoot {
        let nanos = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .expect("clock")
            .as_nanos();
        let path =
            std::env::temp_dir().join(format!("o24-u7-{label}-{}-{nanos}", std::process::id()));
        EvidenceRoot::open(path).expect("evidence root")
    }

    fn fixture_input() -> SearchInput {
        SearchInput {
            source_seed: [0x42; 32],
            ligand_atoms: vec![
                LigandAtom {
                    position_angstrom: Vec3::new(-0.5, 0.0, 0.0),
                    vdw_radius_angstrom: 0.5,
                    epsilon_kcal_per_mol: 0.2,
                    charge_elementary: 0.1,
                },
                LigandAtom {
                    position_angstrom: Vec3::new(0.5, 0.0, 0.0),
                    vdw_radius_angstrom: 0.5,
                    epsilon_kcal_per_mol: 0.2,
                    charge_elementary: -0.1,
                },
            ],
            ligand_anchors: vec![LigandAnchor {
                id: AnchorId(7),
                atom_index: 0,
                direction: Vec3::new(0.0, -1.0, 0.0),
                kind: AnchorKind::HydrogenBondDonor,
            }],
            receptor_atoms: vec![ReceptorAtom {
                position_angstrom: Vec3::new(0.0, 8.0, 0.0),
                vdw_radius_angstrom: 0.5,
                epsilon_kcal_per_mol: 0.2,
                charge_elementary: 0.2,
            }],
            surface_samples: vec![SurfaceSample {
                id: SurfaceId(11),
                position_angstrom: Vec3::new(0.5, 0.0, 0.0),
                outward_normal: Vec3::new(0.0, 2.0, 0.0),
                anchor_kind: AnchorKind::HydrogenBondAcceptor,
            }],
        }
    }

    fn fixture_config() -> SearchConfig {
        SearchConfig {
            refinement_steps: 0,
            ..SearchConfig::default()
        }
    }

    fn envelope_for(input: &SearchInput, config: &SearchConfig, evaluator_id: &str) -> RunEnvelope {
        RunEnvelope::new(
            "run.1",
            token(),
            input.canonical_sha256(),
            crate::identity::config_sha256(config),
            evaluator_id,
            crate::identity::short_range_config_sha256(ShortRangeConfig::default()),
            "2026-12-09T00:00:00Z",
        )
        .expect("envelope")
    }

    fn request_for(envelope: RunEnvelope) -> RunRequest {
        let input = fixture_input();
        let config = fixture_config();
        let approval = SelectionApproval::new(
            &envelope,
            envelope.render().as_bytes(),
            "approval-1",
            "2026-12-09T00:00:01Z",
            "trusted-local-caller",
        )
        .expect("approval");
        RunRequest {
            envelope_file_bytes: envelope.render().into_bytes(),
            envelope,
            approval,
            input,
            config,
        }
    }

    fn fixture_request() -> RunRequest {
        let input = fixture_input();
        let config = fixture_config();
        let envelope = envelope_for(&input, &config, SHORT_RANGE_EVALUATOR_ID);
        request_for(envelope)
    }

    fn engine_output(envelope: &RunEnvelope) -> EngineOutput {
        let receipt = format!(
            "{{\"schema_id\":\"{STORED_RECEIPT_SCHEMA_ID}\",\"evaluator_id\":\"{}\",\"evaluator_config_sha256\":\"{}\",\"input_sha256\":\"{}\",\"config_sha256\":\"{}\"}}\n",
            envelope.evaluator_id(),
            hex(&envelope.evaluator_config_sha256()),
            hex(&envelope.input_sha256()),
            hex(&envelope.config_sha256()),
        )
        .into_bytes();
        let receipt_digest = sha256_plain(&receipt);
        let ledger = format!(
            "{{\"schema_id\":\"{STORED_LEDGER_SCHEMA_ID}\",\"receipt_file_sha256\":\"{}\",\"search_receipt_sha256\":\"{}\",\"evaluator_call_count\":3}}\n",
            hex(&receipt_digest),
            hex(&[0x77; 32]),
        )
        .into_bytes();
        EngineOutput {
            receipt_document: receipt,
            ledger_document: ledger,
            evaluator_calls: 3,
        }
    }

    fn run_with_counter(
        root: &EvidenceRoot,
        request: &RunRequest,
        calls: &AtomicUsize,
        succeed: bool,
    ) -> TransactionOutcome {
        run_with_engine(root, request, |input, config| {
            calls.fetch_add(1, Ordering::SeqCst);
            if succeed {
                Ok(engine_output(&request.envelope))
            } else {
                let _ = (input, config);
                Err(EngineStop::Failed(TransactionFailure::new(
                    "engine",
                    "fixture engine failure",
                )))
            }
        })
    }

    fn record_of(outcome: &TransactionOutcome) -> &TransactionRecord {
        match outcome {
            TransactionOutcome::EngineCommitted { record }
            | TransactionOutcome::AlreadyCommitted { record }
            | TransactionOutcome::EngineFailed { record, .. }
            | TransactionOutcome::EngineAborted { record, .. }
            | TransactionOutcome::EngineFixed64InvariantsViolated { record, .. }
            | TransactionOutcome::NotAttempted { record, .. }
            | TransactionOutcome::CommitStateUnknown { record, .. } => record,
        }
    }

    #[test]
    fn approval_mismatch_is_rejected_before_the_engine_runs() {
        let root = unique_root("approval");
        let mut request = fixture_request();
        let foreign = RunEnvelope::new(
            "run.2",
            token(),
            request.input.canonical_sha256(),
            crate::identity::config_sha256(&request.config),
            SHORT_RANGE_EVALUATOR_ID,
            crate::identity::short_range_config_sha256(ShortRangeConfig::default()),
            "2026-12-09T00:00:00Z",
        )
        .expect("foreign envelope");
        request.approval = request_for(foreign).approval;
        let calls = AtomicUsize::new(0);
        let outcome = run_with_counter(&root, &request, &calls, true);
        assert!(matches!(
            outcome,
            TransactionOutcome::NotAttempted {
                reason: NotAttemptedReason::ApprovalRejected,
                ..
            }
        ));
        assert_eq!(calls.load(Ordering::SeqCst), 0);
        assert_eq!(
            record_of(&outcome).admission_consumed_this_call,
            Some(ConsumedState::NotConsumed)
        );
    }

    #[test]
    fn a_changed_input_digest_is_rejected() {
        let root = unique_root("digest");
        let mut request = fixture_request();
        request.input.ligand_atoms[0].position_angstrom = Vec3::new(-0.6, 0.0, 0.0);
        let calls = AtomicUsize::new(0);
        let outcome = run_with_counter(&root, &request, &calls, true);
        assert!(matches!(
            outcome,
            TransactionOutcome::NotAttempted {
                reason: NotAttemptedReason::ApprovalRejected,
                ..
            }
        ));
        assert_eq!(calls.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn an_unconfirmed_evaluator_identity_is_rejected() {
        let root = unique_root("identity");
        let envelope = envelope_for(
            &fixture_input(),
            &fixture_config(),
            "caller-supplied-evaluator",
        );
        let request = request_for(envelope);
        let calls = AtomicUsize::new(0);
        let outcome = run_with_counter(&root, &request, &calls, true);
        assert!(matches!(
            outcome,
            TransactionOutcome::NotAttempted {
                reason: NotAttemptedReason::IdentityUnconfirmed,
                ..
            }
        ));
        assert_eq!(calls.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn a_v7_envelope_is_refused_as_a_legacy_contract() {
        let root = unique_root("legacy");
        let envelope = envelope_for(
            &fixture_input(),
            &fixture_config(),
            "betelgeuze.v7.contract/1",
        );
        let request = request_for(envelope);
        let calls = AtomicUsize::new(0);
        let outcome = run_with_counter(&root, &request, &calls, true);
        assert!(matches!(
            outcome,
            TransactionOutcome::NotAttempted {
                reason: NotAttemptedReason::LegacyExecutionRefused,
                ..
            }
        ));
        assert_eq!(calls.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn a_held_token_lock_blocks_the_run() {
        let root = unique_root("blocked");
        let request = fixture_request();
        let held = root
            .try_lock(AdmissionToken::new(token()))
            .expect("lock")
            .expect("free");
        let calls = AtomicUsize::new(0);
        let outcome = run_with_counter(&root, &request, &calls, true);
        assert!(matches!(
            outcome,
            TransactionOutcome::NotAttempted {
                reason: NotAttemptedReason::Blocked,
                ..
            }
        ));
        assert_eq!(calls.load(Ordering::SeqCst), 0);
        drop(held);
    }

    #[test]
    fn a_successful_run_commits_and_projects_once() {
        let root = unique_root("success");
        let request = fixture_request();
        let calls = AtomicUsize::new(0);
        let outcome = run_with_counter(&root, &request, &calls, true);
        let record = record_of(&outcome);
        assert!(
            matches!(outcome, TransactionOutcome::EngineCommitted { .. }),
            "{outcome:?}"
        );
        assert_eq!(calls.load(Ordering::SeqCst), 1);
        assert_eq!(
            record.admission_consumed_this_call,
            Some(ConsumedState::Consumed)
        );
        assert_eq!(record.durable_claim, Some(DurableClaimState::Present));
        assert_eq!(record.engine_attempts_this_call, 1);
        assert_eq!(record.evaluator_calls, 3);
        assert!(record.evidence_persisted);
        assert_eq!(record.terminal_status.as_deref(), Some("SUCCESS"));
        assert_eq!(record.external_log, Some(ExternalLogStatus::Appended));
        let directory = root.run_directory(AdmissionToken::new(token()));
        assert!(directory.join("receipt.json").is_file());
        assert!(directory.join("ledger.json").is_file());
        assert!(directory.join(MARKER_NAME).is_file());
        let log = std::fs::read_to_string(root.path().join("failure-events.jsonl")).expect("log");
        assert_eq!(log.lines().count(), 1);
    }

    #[test]
    fn evidence_without_a_commit_blocks_execution() {
        let root = unique_root("conflict");
        let token = AdmissionToken::new(token());
        std::fs::create_dir_all(root.run_directory(token)).expect("run dir");
        std::fs::write(root.run_directory(token).join("receipt.json"), b"{}").expect("receipt");
        let request = fixture_request();
        let calls = AtomicUsize::new(0);
        let outcome = run_with_counter(&root, &request, &calls, true);
        let record = record_of(&outcome);
        assert!(
            matches!(outcome, TransactionOutcome::CommitStateUnknown { .. }),
            "{outcome:?}"
        );
        assert_eq!(
            record.admission_consumed_this_call,
            Some(ConsumedState::NotConsumed)
        );
        assert_eq!(record.engine_attempts_this_call, 0);
        assert_eq!(calls.load(Ordering::SeqCst), 0);
        assert_eq!(
            std::fs::read(root.run_directory(token).join("receipt.json")).expect("receipt"),
            b"{}"
        );
    }

    #[test]
    fn a_lost_ledger_after_commit_is_commit_state_unknown() {
        let root = unique_root("lost-ledger");
        let request = fixture_request();
        let first = AtomicUsize::new(0);
        assert!(matches!(
            run_with_counter(&root, &request, &first, true),
            TransactionOutcome::EngineCommitted { .. }
        ));
        let token = AdmissionToken::new(token());
        std::fs::remove_file(root.run_directory(token).join("ledger.json")).expect("ledger");
        let second = AtomicUsize::new(0);
        let outcome = run_with_counter(&root, &request, &second, true);
        assert!(
            matches!(outcome, TransactionOutcome::CommitStateUnknown { .. }),
            "{outcome:?}"
        );
        assert_eq!(second.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn an_aborted_engine_keeps_the_claim_and_writes_no_marker() {
        let root = unique_root("aborted");
        let request = fixture_request();
        let calls = AtomicUsize::new(0);
        let outcome = run_with_engine(&root, &request, |_, _| {
            calls.fetch_add(1, Ordering::SeqCst);
            Err(EngineStop::Aborted("stopped by the caller".to_owned()))
        });
        let record = record_of(&outcome);
        assert!(
            matches!(outcome, TransactionOutcome::EngineAborted { .. }),
            "{outcome:?}"
        );
        assert_eq!(calls.load(Ordering::SeqCst), 1);
        assert_eq!(
            record.admission_consumed_this_call,
            Some(ConsumedState::Consumed)
        );
        assert_eq!(record.durable_claim, Some(DurableClaimState::Present));
        assert_eq!(record.engine_attempts_this_call, 1);
        assert!(!record.evidence_persisted);
        assert_eq!(record.terminal_status, None);
        assert!(!root
            .run_directory(AdmissionToken::new(token()))
            .join(MARKER_NAME)
            .exists());
        let restarted = AtomicUsize::new(0);
        let retry = run_with_counter(&root, &request, &restarted, true);
        assert!(
            matches!(
                retry,
                TransactionOutcome::NotAttempted {
                    reason: NotAttemptedReason::StateUnknown,
                    ..
                }
            ),
            "{retry:?}"
        );
        assert_eq!(restarted.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn a_fixed64_invariant_violation_writes_no_evidence() {
        let root = unique_root("fixed64");
        let request = fixture_request();
        let outcome = run_with_engine(&root, &request, |_, _| {
            Err(EngineStop::Fixed64InvariantsViolated(RollbackReport {
                detail: "lane 7 offset mismatch".to_owned(),
            }))
        });
        let record = record_of(&outcome);
        assert!(
            matches!(
                outcome,
                TransactionOutcome::EngineFixed64InvariantsViolated { .. }
            ),
            "{outcome:?}"
        );
        assert!(!record.evidence_persisted);
        assert_eq!(
            record.admission_consumed_this_call,
            Some(ConsumedState::Consumed)
        );
        assert_eq!(record.durable_claim, Some(DurableClaimState::Present));
        assert!(!root
            .run_directory(AdmissionToken::new(token()))
            .join(RECEIPT_FILE)
            .exists());
    }

    #[test]
    fn a_killed_engine_holder_leaves_the_claim_and_blocks_restart() {
        let root = unique_root("kill9");
        let mut child = spawn_selection_child(&root, "hold-engine", None);
        let ready = root.path().join("engine-started");
        for _ in 0..100 {
            if ready.is_file() {
                break;
            }
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
        assert!(ready.is_file(), "child engine did not start");
        let _ = child.kill();
        let _ = child.wait();
        let token = AdmissionToken::new(token());
        assert!(
            root.claim_path(token).is_file(),
            "claim must survive the kill"
        );
        assert!(!root.run_directory(token).join(MARKER_NAME).exists());
        let request = fixture_request();
        let calls = AtomicUsize::new(0);
        let outcome = run_with_counter(&root, &request, &calls, true);
        assert!(
            matches!(
                outcome,
                TransactionOutcome::NotAttempted {
                    reason: NotAttemptedReason::StateUnknown,
                    ..
                }
            ),
            "{outcome:?}"
        );
        assert_eq!(calls.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn a_receipt_without_a_marker_after_a_crash_is_commit_state_unknown() {
        let root = unique_root("receipt-crash");
        let token = AdmissionToken::new(token());
        let request = fixture_request();
        write_claim(
            &root,
            &TokenClaim::new(token, Some(request.approval.approval_sha256())),
        )
        .expect("claim");
        let output = engine_output(&request.envelope);
        publish_evidence_document(&root, token, RECEIPT_FILE, &output.receipt_document)
            .expect("receipt");
        let calls = AtomicUsize::new(0);
        let outcome = run_with_counter(&root, &request, &calls, true);
        assert!(
            matches!(
                outcome,
                TransactionOutcome::NotAttempted {
                    reason: NotAttemptedReason::StateUnknown,
                    ..
                }
            ),
            "{outcome:?}"
        );
        assert_eq!(calls.load(Ordering::SeqCst), 0);
        assert!(root.run_directory(token).join(RECEIPT_FILE).is_file());
        assert!(!root.run_directory(token).join(MARKER_NAME).exists());
    }

    #[test]
    fn two_processes_contend_for_one_token_and_only_one_engine_runs() {
        let root = unique_root("contend");
        let out_a = root.path().join("child-a.out");
        let out_b = root.path().join("child-b.out");
        let mut a = spawn_selection_child(&root, "run", Some(&out_a));
        let mut b = spawn_selection_child(&root, "run", Some(&out_b));
        let _ = a.wait();
        let _ = b.wait();
        let text_a = std::fs::read_to_string(&out_a).expect("child a");
        let text_b = std::fs::read_to_string(&out_b).expect("child b");
        let committed = u8::from(text_a.contains("EngineCommitted"))
            + u8::from(text_b.contains("EngineCommitted"));
        assert_eq!(
            committed, 1,
            "exactly one child commits: {text_a} | {text_b}"
        );
        let other = if text_a.contains("EngineCommitted") {
            &text_b
        } else {
            &text_a
        };
        assert!(
            other.contains("Blocked") || other.contains("AlreadyCommitted"),
            "loser must be Blocked or AlreadyCommitted: {other}"
        );
        let token = AdmissionToken::new(token());
        assert!(root.run_directory(token).join(MARKER_NAME).is_file());
    }

    fn spawn_selection_child(
        root: &EvidenceRoot,
        mode: &str,
        out: Option<&std::path::Path>,
    ) -> std::process::Child {
        let mut command = std::process::Command::new(std::env::current_exe().expect("test binary"));
        command
            .arg("--exact")
            .arg("selection_run::tests::selection_child_worker")
            .arg("--nocapture")
            .env("O24_S7_CHILD_MODE", mode)
            .env("O24_S7_ROOT", root.path())
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null());
        if let Some(out) = out {
            command.env("O24_S7_OUT", out);
        }
        command.spawn().expect("child")
    }

    #[test]
    fn selection_child_worker() {
        let Ok(mode) = std::env::var("O24_S7_CHILD_MODE") else {
            return;
        };
        let root_path = std::env::var("O24_S7_ROOT").expect("root");
        let root = EvidenceRoot::open(root_path).expect("open root");
        let request = fixture_request();
        match mode.as_str() {
            "hold-engine" => {
                std::fs::write(root.path().join("engine-started"), b"1").expect("ready marker");
                let _ = run_with_engine(&root, &request, |_, _| {
                    std::thread::sleep(std::time::Duration::from_secs(30));
                    Ok(engine_output(&request.envelope))
                });
            }
            "run" => {
                let calls = AtomicUsize::new(0);
                let outcome = run_with_counter(&root, &request, &calls, true);
                if let Ok(path) = std::env::var("O24_S7_OUT") {
                    std::fs::write(path, format!("{outcome:?}")).expect("write outcome");
                }
            }
            _ => {}
        }
    }

    #[test]
    fn repeated_replays_are_idempotent_and_never_project_twice() {
        let root = unique_root("replays");
        let request = fixture_request();
        let first = AtomicUsize::new(0);
        assert!(matches!(
            run_with_counter(&root, &request, &first, true),
            TransactionOutcome::EngineCommitted { .. }
        ));
        for _ in 0..3 {
            let calls = AtomicUsize::new(0);
            let outcome = run_with_counter(&root, &request, &calls, true);
            assert!(
                matches!(outcome, TransactionOutcome::AlreadyCommitted { .. }),
                "{outcome:?}"
            );
            assert_eq!(calls.load(Ordering::SeqCst), 0);
        }
        let log = std::fs::read_to_string(root.path().join("failure-events.jsonl")).expect("log");
        assert_eq!(log.lines().count(), 1);
    }

    #[test]
    fn a_replay_is_already_committed_without_an_engine_call() {
        let root = unique_root("replay");
        let request = fixture_request();
        let first = AtomicUsize::new(0);
        assert!(matches!(
            run_with_counter(&root, &request, &first, true),
            TransactionOutcome::EngineCommitted { .. }
        ));
        let second = AtomicUsize::new(0);
        let outcome = run_with_counter(&root, &request, &second, true);
        let record = record_of(&outcome);
        assert!(
            matches!(outcome, TransactionOutcome::AlreadyCommitted { .. }),
            "{outcome:?}"
        );
        assert_eq!(second.load(Ordering::SeqCst), 0);
        assert_eq!(
            record.admission_consumed_this_call,
            Some(ConsumedState::NotConsumed)
        );
        assert_eq!(record.engine_attempts_this_call, 0);
        assert_eq!(record.terminal_status.as_deref(), Some("SUCCESS"));
        assert!(record.evidence_persisted);
        let log = std::fs::read_to_string(root.path().join("failure-events.jsonl")).expect("log");
        assert_eq!(log.lines().count(), 1);
    }

    #[test]
    fn a_claim_without_evidence_forbids_execution() {
        let root = unique_root("incomplete");
        let request = fixture_request();
        let approval = request.approval.approval_sha256();
        write_claim(
            &root,
            &TokenClaim::new(AdmissionToken::new(token()), Some(approval)),
        )
        .expect("claim");
        let calls = AtomicUsize::new(0);
        let outcome = run_with_counter(&root, &request, &calls, true);
        assert!(matches!(
            outcome,
            TransactionOutcome::NotAttempted {
                reason: NotAttemptedReason::StateUnknown,
                ..
            }
        ));
        assert_eq!(calls.load(Ordering::SeqCst), 0);
        assert!(!root
            .run_directory(AdmissionToken::new(token()))
            .join(MARKER_NAME)
            .exists());
    }

    #[test]
    fn an_unreadable_marker_is_commit_state_unknown() {
        let root = unique_root("corrupt-marker");
        let request = fixture_request();
        let approval = request.approval.approval_sha256();
        write_claim(
            &root,
            &TokenClaim::new(AdmissionToken::new(token()), Some(approval)),
        )
        .expect("claim");
        std::fs::create_dir_all(root.run_directory(AdmissionToken::new(token()))).expect("run dir");
        std::fs::write(
            root.run_directory(AdmissionToken::new(token()))
                .join(MARKER_NAME),
            b"{not-a-marker}\n",
        )
        .expect("marker");
        let calls = AtomicUsize::new(0);
        let outcome = run_with_counter(&root, &request, &calls, true);
        assert!(
            matches!(outcome, TransactionOutcome::CommitStateUnknown { .. }),
            "{outcome:?}"
        );
        assert_eq!(calls.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn an_engine_failure_keeps_the_claim_and_blocks_retries() {
        let root = unique_root("engine-failure");
        let request = fixture_request();
        let calls = AtomicUsize::new(0);
        let outcome = run_with_counter(&root, &request, &calls, false);
        let record = record_of(&outcome);
        assert!(
            matches!(outcome, TransactionOutcome::EngineFailed { .. }),
            "{outcome:?}"
        );
        assert_eq!(calls.load(Ordering::SeqCst), 1);
        assert_eq!(
            record.admission_consumed_this_call,
            Some(ConsumedState::Consumed)
        );
        assert!(!record.evidence_persisted);
        assert!(!root
            .run_directory(AdmissionToken::new(token()))
            .join(MARKER_NAME)
            .exists());
        let retry_calls = AtomicUsize::new(0);
        let retry = run_with_counter(&root, &request, &retry_calls, true);
        assert!(matches!(
            retry,
            TransactionOutcome::NotAttempted {
                reason: NotAttemptedReason::StateUnknown,
                ..
            }
        ));
        assert_eq!(retry_calls.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn a_claim_publication_failure_is_commit_state_unknown() {
        let root = unique_root("claim-failure");
        let request = fixture_request();
        let claim_path = root.claim_path(AdmissionToken::new(token()));
        std::fs::create_dir_all(&claim_path).expect("claim directory");
        let calls = AtomicUsize::new(0);
        let outcome = run_with_counter(&root, &request, &calls, true);
        assert!(
            matches!(outcome, TransactionOutcome::CommitStateUnknown { .. }),
            "{outcome:?}"
        );
        assert_eq!(calls.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn a_deferred_projection_never_reverses_the_commit() {
        let root = unique_root("deferred");
        let request = fixture_request();
        let log_lock = root.try_log_lock().expect("log lock").expect("free");
        let calls = AtomicUsize::new(0);
        let outcome = run_with_counter(&root, &request, &calls, true);
        let record = record_of(&outcome);
        assert!(
            matches!(outcome, TransactionOutcome::EngineCommitted { .. }),
            "{outcome:?}"
        );
        assert!(record.evidence_persisted);
        assert_eq!(record.external_log, Some(ExternalLogStatus::Deferred));
        drop(log_lock);
        let (status, _) = project_verified_commit(&root, AdmissionToken::new(token()));
        assert_eq!(status, ExternalLogStatus::Appended);
    }

    #[test]
    fn a_substituted_receipt_turns_a_replay_into_commit_state_unknown() {
        let root = unique_root("substitution");
        let request = fixture_request();
        let first = AtomicUsize::new(0);
        assert!(matches!(
            run_with_counter(&root, &request, &first, true),
            TransactionOutcome::EngineCommitted { .. }
        ));
        std::fs::write(
            root.run_directory(AdmissionToken::new(token()))
                .join(RECEIPT_FILE),
            b"{\"schema_id\":\"tampered\"}\n",
        )
        .expect("tamper");
        let replay = AtomicUsize::new(0);
        let outcome = run_with_counter(&root, &request, &replay, true);
        assert!(
            matches!(outcome, TransactionOutcome::CommitStateUnknown { .. }),
            "{outcome:?}"
        );
        assert_eq!(replay.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn run_identity_binds_the_token_envelope_and_approval() {
        let root = unique_root("identity-record");
        let request = fixture_request();
        let calls = AtomicUsize::new(0);
        let outcome = run_with_counter(&root, &request, &calls, true);
        let expected = RunIdentity::compute(
            token(),
            request.envelope.envelope_sha256(),
            request.approval.approval_sha256(),
        );
        assert_eq!(record_of(&outcome).run_identity.as_ref(), Some(&expected));
    }

    #[test]
    fn envelope_schema_is_the_unit7_contract() {
        assert_eq!(
            RUN_ENVELOPE_SCHEMA_ID,
            "o24.engine_v2.selection_run_envelope/1.0.0"
        );
    }
}
