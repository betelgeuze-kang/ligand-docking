//! Unit 06a: external log projection and receipt binding.

#![allow(clippy::unwrap_used)]

use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};

use betelgeuze_docking_search::{
    evidence_matches_marker, marker_snapshot, parse_terminal_marker, project_verified_commit,
    publish_evidence_document, reconcile_external_log, scan_external_log, write_claim,
    write_terminal_marker, AdmissionToken, EvidenceRoot, ExternalLogStatus, ExternalRecord,
    TerminalMarker, TerminalStatus, TokenClaim, EXTERNAL_LOG_FILE, LEDGER_FILE, RECEIPT_FILE,
};

static SEQUENCE: AtomicU64 = AtomicU64::new(0);

fn root(label: &str) -> (EvidenceRoot, PathBuf) {
    let nanos = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let path = std::env::temp_dir().join(format!(
        "o24-ext-{label}-{}-{nanos}-{}",
        std::process::id(),
        SEQUENCE.fetch_add(1, Ordering::Relaxed)
    ));
    (EvidenceRoot::open(&path).unwrap(), path)
}

fn token(byte: u8) -> AdmissionToken {
    AdmissionToken::new([byte; 32])
}

fn publish(
    root_path: &PathBuf,
    token: AdmissionToken,
    receipt: &[u8],
    ledger: &[u8],
) -> TerminalMarker {
    let root = EvidenceRoot::open(root_path).unwrap();
    write_claim(&root, &TokenClaim::new(token, Some([0x5a; 32]))).unwrap();
    let receipt_sha256 = publish_evidence_document(&root, token, RECEIPT_FILE, receipt).unwrap();
    let ledger_sha256 = publish_evidence_document(&root, token, LEDGER_FILE, ledger).unwrap();
    let marker = TerminalMarker::new(
        token,
        TerminalStatus::Success,
        receipt_sha256,
        ledger_sha256,
    );
    write_terminal_marker(&root, &marker).unwrap();
    marker
}

#[test]
fn marker_binds_published_receipt_and_ledger() {
    let (root, path) = root("bind");
    let marker = publish(&path, token(0x31), b"{\"receipt\":1}", b"{\"ledger\":1}");
    assert!(evidence_matches_marker(&root, &marker).unwrap());

    std::fs::write(
        path.join("runs").join("31".repeat(32)).join(RECEIPT_FILE),
        b"tampered",
    )
    .unwrap();
    assert!(!evidence_matches_marker(&root, &marker).unwrap());

    std::fs::remove_file(path.join("runs").join("31".repeat(32)).join(LEDGER_FILE)).unwrap();
    assert!(!evidence_matches_marker(&root, &marker).unwrap());
}

#[test]
fn publication_never_overwrites() {
    let (root, path) = root("publish-once");
    publish(&path, token(0x32), b"receipt", b"ledger");
    let error = publish_evidence_document(&root, token(0x32), RECEIPT_FILE, b"other").unwrap_err();
    assert!(error.detail().contains("never overwritten"), "{error}");
}

#[test]
fn reconcile_appends_once_and_is_idempotent() {
    let (root, path) = root("reconcile");
    publish(&path, token(0x33), b"r-33", b"l-33");
    publish(&path, token(0x34), b"r-34", b"l-34");

    let first = reconcile_external_log(&root).unwrap();
    assert_eq!(
        (
            first.examined,
            first.appended,
            first.already_present,
            first.deferred
        ),
        (2, 2, 0, 0)
    );
    assert!(first.is_complete());
    let log = path.join(EXTERNAL_LOG_FILE);
    let bytes = std::fs::read(&log).unwrap();
    assert_eq!(String::from_utf8_lossy(&bytes).lines().count(), 2);
    assert!(EvidenceRoot::open(&path)
        .unwrap()
        .path()
        .join(EXTERNAL_LOG_FILE)
        .exists());

    let second = reconcile_external_log(&root).unwrap();
    assert_eq!(
        (
            second.examined,
            second.appended,
            second.already_present,
            second.deferred
        ),
        (2, 0, 2, 0)
    );
    assert_eq!(
        std::fs::read(&log).unwrap(),
        bytes,
        "the log is never rewritten"
    );
}

#[test]
fn torn_tail_defers_without_rewriting() {
    let (root, path) = root("torn");
    publish(&path, token(0x35), b"r-35", b"l-35");
    reconcile_external_log(&root).unwrap();
    let log = path.join(EXTERNAL_LOG_FILE);
    let mut bytes = std::fs::read(&log).unwrap();
    let before = bytes.clone();
    bytes.extend_from_slice(b"{\"partial\":");
    std::fs::write(&log, &bytes).unwrap();

    let scan = scan_external_log(&root).unwrap();
    assert!(scan.torn_tail);
    let record = ExternalRecord::from_snapshot(
        marker_snapshot(
            &std::fs::read(
                path.join("runs")
                    .join("35".repeat(32))
                    .join("terminal-commit.json"),
            )
            .unwrap(),
        )
        .unwrap(),
    );
    let (status, error) = project_verified_commit(&root, record.token);
    assert_eq!(status, ExternalLogStatus::Deferred);
    assert!(error.unwrap().detail().contains("torn record"));
    assert_eq!(
        std::fs::read(&log).unwrap(),
        bytes,
        "deferred append writes nothing"
    );
    let report = reconcile_external_log(&root).unwrap();
    assert_eq!(report.deferred, 1);
    assert!(!report.is_complete());
    assert_ne!(std::fs::read(&log).unwrap(), before);
}

#[test]
fn duplicate_event_with_different_digest_defers() {
    let (root, path) = root("conflict");
    publish(&path, token(0x36), b"r-36", b"l-36");
    let log = path.join(EXTERNAL_LOG_FILE);
    std::fs::create_dir_all(path.join("runs").join("locks")).unwrap();
    let marker_bytes = std::fs::read(
        path.join("runs")
            .join("36".repeat(32))
            .join("terminal-commit.json"),
    )
    .unwrap();
    let record = ExternalRecord::from_snapshot(marker_snapshot(&marker_bytes).unwrap());
    // Same event id (token, status and terminal digest), different receipt.
    let first = record.render();
    let second = first.replace(&hex(&record.receipt_sha256), &"22".repeat(32));
    std::fs::write(&log, format!("{first}\n{second}\n")).unwrap();

    let (status, error) = project_verified_commit(&root, record.token);
    assert_eq!(status, ExternalLogStatus::Deferred);
    assert!(error.unwrap().detail().contains("conflicting duplicate"));
}

#[test]
fn non_canonical_marker_is_rejected() {
    let (_, path) = root("canonical");
    publish(&path, token(0x37), b"r-37", b"l-37");
    let marker_path = path
        .join("runs")
        .join("37".repeat(32))
        .join("terminal-commit.json");
    let bytes = std::fs::read(&marker_path).unwrap();
    assert!(parse_terminal_marker(&bytes).is_some());
    let mut extra = bytes.clone();
    extra.extend_from_slice(b" ");
    assert!(parse_terminal_marker(&extra).is_none());
    let text = String::from_utf8(bytes).unwrap();
    let swapped = text.replacen("\"token\":\"", "\"token2\":\"", 1);
    assert!(parse_terminal_marker(swapped.as_bytes()).is_none());
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

#[test]
fn cross_token_substitution_is_rejected() {
    let (root, path) = root("substitute");
    let marker_a = publish(&path, token(0x61), b"receipt-a", b"ledger-a");
    let marker_b = publish(&path, token(0x62), b"receipt-b", b"ledger-b");
    let receipt_a =
        std::fs::read(path.join("runs").join("61".repeat(32)).join(RECEIPT_FILE)).unwrap();
    std::fs::write(
        path.join("runs").join("62".repeat(32)).join(RECEIPT_FILE),
        receipt_a,
    )
    .unwrap();
    assert!(evidence_matches_marker(&root, &marker_a).unwrap());
    assert!(
        !evidence_matches_marker(&root, &marker_b).unwrap(),
        "another token's receipt must never satisfy a marker"
    );
}

#[test]
fn concurrent_appends_of_different_tokens_never_interleave() {
    let (root, path) = root("concurrent");
    let mut records = Vec::new();
    for byte in 0x70..0x74u8 {
        let token = token(byte);
        write_claim(&root, &TokenClaim::new(token, Some([0x5a; 32]))).unwrap();
        let receipt =
            publish_evidence_document(&root, token, RECEIPT_FILE, format!("r-{byte}").as_bytes())
                .unwrap();
        let ledger =
            publish_evidence_document(&root, token, LEDGER_FILE, format!("l-{byte}").as_bytes())
                .unwrap();
        let marker = TerminalMarker::new(token, TerminalStatus::Success, receipt, ledger);
        write_terminal_marker(&root, &marker).unwrap();
        records.push(ExternalRecord::from_snapshot(
            marker_snapshot(
                &std::fs::read(
                    path.join("runs")
                        .join(hex(&token.bytes()))
                        .join("terminal-commit.json"),
                )
                .unwrap(),
            )
            .unwrap(),
        ));
    }
    let shared = &root;
    std::thread::scope(|scope| {
        for record in &records {
            let root = shared;
            scope.spawn(move || {
                for _ in 0..50 {
                    let (status, _) = project_verified_commit(root, record.token);
                    if status != ExternalLogStatus::Deferred {
                        return;
                    }
                    std::thread::yield_now();
                }
                panic!("append never settled");
            });
        }
    });
    let text = std::fs::read_to_string(path.join(EXTERNAL_LOG_FILE)).unwrap();
    let lines: Vec<&str> = text.lines().collect();
    assert_eq!(lines.len(), records.len());
    for line in lines {
        assert!(line.starts_with("{\"schema_id\":\""), "{line}");
        assert!(line.ends_with('}'), "torn row: {line}");
        assert!(line.contains("\"event_id\":\""));
    }
    let report = reconcile_external_log(&root).unwrap();
    assert_eq!((report.appended, report.deferred), (0, 0));
}

#[test]
fn a_released_guard_never_disturbs_the_next_owner() {
    let (root, _path) = root("successor");
    let token = token(0x7a);
    let first = root.try_lock(token).unwrap().unwrap();
    assert!(root.try_lock(token).unwrap().is_none());
    first.release().unwrap();
    let second = root
        .try_lock(token)
        .unwrap()
        .expect("the lock is free after release");
    assert!(
        root.try_lock(token).unwrap().is_none(),
        "the second owner is exclusive"
    );
    drop(second);
    assert!(
        root.try_lock(token).unwrap().is_some(),
        "closing the handle releases the kernel lock"
    );
}

#[test]
fn projecting_an_uncommitted_token_defers_without_appending() {
    let (root, path) = root("uncommitted");
    let token = token(0x6c);
    write_claim(&root, &TokenClaim::new(token, Some([0x5a; 32]))).unwrap();
    let (status, error) = project_verified_commit(&root, token);
    assert_eq!(status, ExternalLogStatus::Deferred);
    assert!(error
        .unwrap()
        .detail()
        .contains("requires committed evidence"));
    assert!(
        !path.join(EXTERNAL_LOG_FILE).exists(),
        "nothing is appended"
    );
}

#[test]
fn a_record_that_lost_its_closing_brace_defers_without_rewriting() {
    let (root, path) = root("corrupt-row");
    publish(&path, token(0x37), b"r-37", b"l-37");
    let marker_bytes = std::fs::read(
        path.join("runs")
            .join("37".repeat(32))
            .join("terminal-commit.json"),
    )
    .unwrap();
    let record = ExternalRecord::from_snapshot(marker_snapshot(&marker_bytes).unwrap());
    let log = path.join(EXTERNAL_LOG_FILE);
    std::fs::create_dir_all(path.join("runs").join("locks")).unwrap();
    let mut line = record.render();
    line.pop();
    std::fs::write(&log, format!("{line}\n")).unwrap();
    let before = std::fs::read(&log).unwrap();

    let error = scan_external_log(&root).expect_err("a broken row is not a record");
    assert!(
        error.detail().contains("complete canonical record"),
        "{error}"
    );
    let (status, error) = project_verified_commit(&root, record.token);
    assert_eq!(status, ExternalLogStatus::Deferred);
    assert!(error
        .unwrap()
        .detail()
        .contains("complete canonical record"));
    assert_eq!(
        std::fs::read(&log).unwrap(),
        before,
        "the log is never rewritten"
    );
}

#[test]
fn a_marker_outside_its_run_directory_is_not_projected() {
    let (root, path) = root("misplaced-marker");
    publish(&path, token(0x38), b"r-38", b"l-38");
    let source = path
        .join("runs")
        .join("38".repeat(32))
        .join("terminal-commit.json");
    let other = path.join("runs").join("39".repeat(32));
    std::fs::create_dir_all(&other).unwrap();
    std::fs::copy(&source, other.join("terminal-commit.json")).unwrap();

    let report = reconcile_external_log(&root).unwrap();
    assert_eq!(
        (report.examined, report.appended, report.deferred),
        (1, 1, 1)
    );
    let text = std::fs::read_to_string(path.join(EXTERNAL_LOG_FILE)).unwrap();
    assert_eq!(text.lines().count(), 1);
    assert!(text.contains(&"38".repeat(32)));
}

#[test]
fn a_forged_event_id_is_rejected() {
    let (root, path) = root("forged-id");
    publish(&path, token(0x58), b"r-58", b"l-58");
    std::fs::create_dir_all(path.join("runs").join("locks")).unwrap();
    let marker_bytes = std::fs::read(
        path.join("runs")
            .join("58".repeat(32))
            .join("terminal-commit.json"),
    )
    .unwrap();
    let record = ExternalRecord::from_snapshot(marker_snapshot(&marker_bytes).unwrap());
    let line = record
        .render()
        .replace(&record.event_id(), &"ab".repeat(32));
    std::fs::write(path.join(EXTERNAL_LOG_FILE), format!("{line}\n")).unwrap();

    let (status, error) = project_verified_commit(&root, record.token);
    assert_eq!(status, ExternalLogStatus::Deferred);
    assert!(error
        .unwrap()
        .detail()
        .contains("event id does not match its record"));
}

#[test]
fn same_event_id_with_a_different_receipt_defers_on_append() {
    let (root, path) = root("payload-conflict");
    publish(&path, token(0x59), b"r-59", b"l-59");
    std::fs::create_dir_all(path.join("runs").join("locks")).unwrap();
    let marker_bytes = std::fs::read(
        path.join("runs")
            .join("59".repeat(32))
            .join("terminal-commit.json"),
    )
    .unwrap();
    let record = ExternalRecord::from_snapshot(marker_snapshot(&marker_bytes).unwrap());
    let other = record
        .render()
        .replace(&hex(&record.receipt_sha256), &"33".repeat(32));
    std::fs::write(path.join(EXTERNAL_LOG_FILE), format!("{other}\n")).unwrap();

    let (status, error) = project_verified_commit(&root, record.token);
    assert_eq!(status, ExternalLogStatus::Deferred);
    assert!(error
        .unwrap()
        .detail()
        .contains("already exists with a different payload"));
}
