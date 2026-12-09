//! Unit 06b: publish -> marker boundary, corruption, and legacy rejection.

#![allow(clippy::unwrap_used)]

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

use betelgeuze_docking_search::{
    persisted_decision, publish_evidence_document, reconcile_external_log, write_claim,
    write_terminal_marker, AdmissionDecision, AdmissionToken, EvidenceRoot, EvidenceWrite,
    SelectionAdmission, TerminalMarker, TerminalStatus, TokenClaim, EXTERNAL_LOG_FILE, LEDGER_FILE,
    RECEIPT_FILE,
};

static SEQUENCE: AtomicU64 = AtomicU64::new(0);

fn root(label: &str) -> (EvidenceRoot, PathBuf) {
    let nanos = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let path = std::env::temp_dir().join(format!(
        "o24-life-{label}-{}-{nanos}-{}",
        std::process::id(),
        SEQUENCE.fetch_add(1, Ordering::Relaxed)
    ));
    (EvidenceRoot::open(&path).unwrap(), path)
}

fn token(byte: u8) -> AdmissionToken {
    AdmissionToken::new([byte; 32])
}

fn marker_path(path: &Path, token: AdmissionToken) -> PathBuf {
    path.join("runs")
        .join(
            token
                .bytes()
                .iter()
                .map(|b| format!("{b:02x}"))
                .collect::<String>(),
        )
        .join("terminal-commit.json")
}

#[test]
fn published_evidence_without_marker_is_recoverable_and_never_republished() {
    let (root, path) = root("boundary");
    let token = token(0x51);
    let admission = SelectionAdmission::new_with_approval(token, [0xaa; 32]);
    write_claim(&root, &TokenClaim::new(token, Some([0xaa; 32]))).unwrap();
    let receipt = publish_evidence_document(&root, token, RECEIPT_FILE, b"r-51").unwrap();
    let ledger = publish_evidence_document(&root, token, LEDGER_FILE, b"l-51").unwrap();

    assert_eq!(
        persisted_decision(&root, &admission).unwrap(),
        AdmissionDecision::RecoveredIncomplete,
        "published evidence without a marker is incomplete and the token is burned"
    );
    assert!(!admission.is_consumed());
    let error = publish_evidence_document(&root, token, RECEIPT_FILE, b"second").unwrap_err();
    assert!(error.detail().contains("never overwritten"), "{error}");
    assert_eq!(
        std::fs::read(
            path.join("runs")
                .join(hex(&token.bytes()))
                .join(RECEIPT_FILE)
        )
        .unwrap(),
        b"r-51"
    );

    let marker = TerminalMarker::new(token, TerminalStatus::Success, receipt, ledger);
    write_terminal_marker(&root, &marker).unwrap();
    assert_eq!(
        persisted_decision(&root, &admission).unwrap(),
        AdmissionDecision::AlreadyCommitted
    );
}

#[test]
fn reconcile_projects_a_committed_marker_once_and_leaves_it_alone() {
    let (root, path) = root("project");
    let token = token(0x52);
    write_claim(&root, &TokenClaim::new(token, Some([0x5a; 32]))).unwrap();
    let receipt = publish_evidence_document(&root, token, RECEIPT_FILE, b"r-52").unwrap();
    let ledger = publish_evidence_document(&root, token, LEDGER_FILE, b"l-52").unwrap();
    let marker = TerminalMarker::new(token, TerminalStatus::Success, receipt, ledger);
    write_terminal_marker(&root, &marker).unwrap();
    let marker_bytes = std::fs::read(marker_path(&path, token)).unwrap();

    let first = reconcile_external_log(&root).unwrap();
    assert_eq!((first.examined, first.appended, first.deferred), (1, 1, 0));
    let second = reconcile_external_log(&root).unwrap();
    assert_eq!(
        (second.examined, second.appended, second.already_present),
        (1, 0, 1)
    );
    assert_eq!(
        std::fs::read(marker_path(&path, token)).unwrap(),
        marker_bytes
    );
    assert_eq!(
        std::fs::read(path.join(EXTERNAL_LOG_FILE))
            .unwrap()
            .iter()
            .filter(|b| **b == b'\n')
            .count(),
        1
    );
}

#[test]
fn a_torn_log_defers_projection_but_never_touches_the_marker() {
    let (root, path) = root("deferred");
    let token = token(0x53);
    write_claim(&root, &TokenClaim::new(token, Some([0x5a; 32]))).unwrap();
    let receipt = publish_evidence_document(&root, token, RECEIPT_FILE, b"r-53").unwrap();
    let ledger = publish_evidence_document(&root, token, LEDGER_FILE, b"l-53").unwrap();
    let marker = TerminalMarker::new(token, TerminalStatus::Failure, receipt, ledger);
    write_terminal_marker(&root, &marker).unwrap();
    let marker_bytes = std::fs::read(marker_path(&path, token)).unwrap();
    std::fs::write(path.join(EXTERNAL_LOG_FILE), b"{\"partial\":").unwrap();

    let report = reconcile_external_log(&root).unwrap();
    assert_eq!((report.appended, report.deferred), (0, 1));
    assert!(!report.is_complete());
    assert_eq!(
        std::fs::read(marker_path(&path, token)).unwrap(),
        marker_bytes
    );
}

#[test]
fn truncated_or_unknown_version_markers_fail_closed() {
    let (root, path) = root("corrupt");
    let token = token(0x54);
    let admission = SelectionAdmission::new_with_approval(token, [0xbb; 32]);
    write_claim(&root, &TokenClaim::new(token, Some([0xbb; 32]))).unwrap();
    let receipt = publish_evidence_document(&root, token, RECEIPT_FILE, b"r-54").unwrap();
    let ledger = publish_evidence_document(&root, token, LEDGER_FILE, b"l-54").unwrap();
    let marker = TerminalMarker::new(token, TerminalStatus::Success, receipt, ledger);
    write_terminal_marker(&root, &marker).unwrap();

    let full = std::fs::read(marker_path(&path, token)).unwrap();
    let truncated = &full[..full.len() / 2];
    std::fs::write(marker_path(&path, token), truncated).unwrap();
    assert_eq!(
        persisted_decision(&root, &admission).unwrap(),
        AdmissionDecision::CommitStateUnknown,
        "a truncated marker must not be accepted as a completion"
    );

    let legacy = format!(
        "{{\"schema_id\":\"o24.engine_v2.terminal_marker/1.0.0\",\"token\":\"{}\",\"terminal_status\":\"SUCCESS\",\"receipt_sha256\":\"{}\",\"ledger_sha256\":\"{}\",\"event_payload_sha256\":\"{}\",\"evidence_complete\":true}}\n",
        hex(&token.bytes()),
        hex(&receipt),
        hex(&ledger),
        "cc".repeat(32)
    );
    std::fs::write(marker_path(&path, token), legacy.as_bytes()).unwrap();
    assert_eq!(
        persisted_decision(&root, &admission).unwrap(),
        AdmissionDecision::CommitStateUnknown
    );
    let report = reconcile_external_log(&root).unwrap();
    assert_eq!((report.examined, report.appended), (0, 0));
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

#[test]
fn a_marker_without_a_claim_is_unknown_and_not_projected() {
    let (root, path) = root("marker-only");
    let token = token(0x55);
    let admission = SelectionAdmission::new_with_approval(token, [0xcc; 32]);
    let receipt = publish_evidence_document(&root, token, RECEIPT_FILE, b"r-55").unwrap();
    let ledger = publish_evidence_document(&root, token, LEDGER_FILE, b"l-55").unwrap();
    let marker = TerminalMarker::new(token, TerminalStatus::Success, receipt, ledger);
    write_terminal_marker(&root, &marker).unwrap();
    let marker_bytes = std::fs::read(marker_path(&path, token)).unwrap();

    assert_eq!(
        persisted_decision(&root, &admission).unwrap(),
        AdmissionDecision::CommitStateUnknown,
        "a marker that no claim authenticates must not authorize a rerun"
    );
    let report = reconcile_external_log(&root).unwrap();
    assert_eq!(
        (report.examined, report.appended, report.deferred),
        (0, 0, 1)
    );
    assert_eq!(
        std::fs::read(marker_path(&path, token)).unwrap(),
        marker_bytes,
        "a rejected projection never edits the evidence"
    );
}

#[test]
fn a_truncated_claim_is_unknown_for_admission_and_projection() {
    let (root, _path) = root("truncated-claim");
    let token = token(0x6b);
    let approval = [0x6c; 32];
    let admission = SelectionAdmission::new_with_approval(token, approval);
    let claim = TokenClaim::new(token, Some(approval));
    assert_eq!(write_claim(&root, &claim), Ok(EvidenceWrite::Written));
    let claim_path = root.claim_path(token);
    let text = std::fs::read(&claim_path).unwrap();
    let truncated = text[..text.len() - 1].to_vec();
    std::fs::write(&claim_path, &truncated).unwrap();

    assert_eq!(
        persisted_decision(&root, &admission),
        Ok(AdmissionDecision::CommitStateUnknown),
        "a claim one byte short is not a claim"
    );
    let report = reconcile_external_log(&root).unwrap();
    assert_eq!(report.examined, 0);
    assert_eq!(
        std::fs::read(&claim_path).unwrap(),
        truncated,
        "the corrupt claim is preserved, never repaired"
    );
}

#[test]
fn tampered_evidence_is_unknown_and_never_projected() {
    let (root, path) = root("tampered");
    let token = token(0x56);
    let admission = SelectionAdmission::new_with_approval(token, [0xdd; 32]);
    write_claim(&root, &TokenClaim::new(token, Some([0xdd; 32]))).unwrap();
    let receipt = publish_evidence_document(&root, token, RECEIPT_FILE, b"r-56").unwrap();
    let ledger = publish_evidence_document(&root, token, LEDGER_FILE, b"l-56").unwrap();
    let marker = TerminalMarker::new(token, TerminalStatus::Success, receipt, ledger);
    write_terminal_marker(&root, &marker).unwrap();
    std::fs::write(
        path.join("runs")
            .join(hex(&token.bytes()))
            .join(RECEIPT_FILE),
        b"substituted",
    )
    .unwrap();

    assert_eq!(
        persisted_decision(&root, &admission).unwrap(),
        AdmissionDecision::CommitStateUnknown,
        "a receipt that no longer matches the marker must fail closed"
    );
    let report = reconcile_external_log(&root).unwrap();
    assert_eq!(
        (report.examined, report.appended, report.deferred),
        (0, 0, 1)
    );
    assert!(
        std::fs::read(path.join(EXTERNAL_LOG_FILE))
            .unwrap_or_default()
            .is_empty(),
        "a failed projection writes no event"
    );
}

#[test]
fn evidence_without_claim_or_marker_is_unknown() {
    let (root, _path) = root("trace-only");
    let token = token(0x57);
    let admission = SelectionAdmission::new_with_approval(token, [0xee; 32]);
    publish_evidence_document(&root, token, RECEIPT_FILE, b"r-57").unwrap();

    assert_eq!(
        persisted_decision(&root, &admission).unwrap(),
        AdmissionDecision::CommitStateUnknown,
        "published evidence with no claim is a trace, not an empty store"
    );
}
