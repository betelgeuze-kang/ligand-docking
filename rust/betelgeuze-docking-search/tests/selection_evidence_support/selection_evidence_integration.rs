//! Integrated failure and concurrency verification for durable selection evidence.
//!
//! Every cross-process case runs through the O24 child harness: this test binary
//! re-executes itself with `--exact <module>::evidence_child_worker`, and the worker acts
//! only when `O24_EVIDENCE_CHILD_ROOT` is set. Children report through files so
//! the parent asserts on outcomes instead of printed output.
//!
//! The suite covers the six windows the evidence store must survive: two
//! processes racing for one token, a holder that dies after the claim, a
//! truncated or garbage terminal marker, a filesystem that refuses the write,
//! repeated recovery of the same evidence, and two processes reclaiming one
//! abandoned owner file.
#![cfg(target_os = "linux")]

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, ExitStatus, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant};

use betelgeuze_docking_search::{
    persisted_decision, publish_evidence_document, write_claim, write_terminal_marker,
    AdmissionDecision, AdmissionToken, EvidenceRoot, EvidenceWrite, SearchErrorKind,
    SelectionAdmission, TerminalMarker, TerminalStatus, TokenClaim, LEDGER_FILE, RECEIPT_FILE,
};

const CHILD_ROOT: &str = "O24_EVIDENCE_CHILD_ROOT";
const CHILD_TOKEN: &str = "O24_EVIDENCE_CHILD_TOKEN";
const CHILD_APPROVAL: &str = "O24_EVIDENCE_CHILD_APPROVAL";
const CHILD_MODE: &str = "O24_EVIDENCE_CHILD_MODE";
const CHILD_OUT: &str = "O24_EVIDENCE_CHILD_OUT";
const CHILD_GO: &str = "O24_EVIDENCE_CHILD_GO";
const CHILD_RELEASE: &str = "O24_EVIDENCE_CHILD_RELEASE";

/// Test name of the child harness. An integration-test crate is the test crate
/// root of `tests/search_contract.rs`, so the filter needs the module prefix.
const CHILD_TEST: &str = "selection_evidence_integration::evidence_child_worker";

/// Upper bound for one child transition (start, exit, or report).
const CHILD_DEADLINE: Duration = Duration::from_secs(30);

#[test]
fn concurrent_processes_produce_exactly_one_claim() {
    let temp = TempRoot::new("claim-race");
    let cases = temp.cases();
    let token = token(0x11);
    let approval = [0x21; 32];
    let go = cases.join("go");
    let mut children = Vec::new();
    for label in ["a", "b", "c", "d"] {
        children.push(spawn_child(ChildSpec {
            root: temp.path(),
            token,
            approval: Some(approval),
            mode: "race",
            cases: &cases,
            label,
            go: Some(&go),
            release: None,
        }));
    }
    for child in &children {
        wait_for_path(&child.ready_path(), CHILD_DEADLINE, "child ready");
    }
    fs::write(&go, b"go\n").expect("go signal");

    let mut reports = Vec::new();
    for child in &mut children {
        let status = child.wait(CHILD_DEADLINE);
        assert!(
            status.success(),
            "child {} failed\n{}",
            child.label,
            child.log_text()
        );
        reports.push(child.report());
    }

    let written = reports
        .iter()
        .filter(|report| report.as_str() == "claim=written")
        .count();
    assert_eq!(written, 1, "reports: {reports:?}");
    for report in &reports {
        assert!(
            matches!(
                report.as_str(),
                "claim=written" | "claim=blocked" | "claim=exists"
            ),
            "unexpected child report {report:?}"
        );
    }

    let claim = TokenClaim::new(token, Some(approval));
    let claim_path = temp.root().claim_path(token);
    let claim_bytes = fs::read(&claim_path).expect("the winner claim exists");
    assert!(claim.matches(&claim_bytes));
    // A process that shows up after the winner is gone sees the claim and is
    // never allowed to replace it: the same "exists" answer a loser reports.
    assert_eq!(
        write_claim(temp.root(), &claim),
        Ok(EvidenceWrite::AlreadyExists)
    );
    assert_eq!(fs::read(&claim_path).expect("the claim stays"), claim_bytes);
    let locks = temp.path().join("runs").join("locks");
    assert_eq!(
        directory_entries(&locks),
        vec![format!("{}.claim.json", hex32(token.bytes()))],
        "only the winner's claim may survive in the lock directory"
    );
}

#[test]
fn a_process_that_dies_after_the_claim_is_recovered_and_leaves_the_claim_untouched() {
    let temp = TempRoot::new("claim-crash");
    let cases = temp.cases();
    let token = token(0x31);
    let approval = [0x41; 32];
    let admission = SelectionAdmission::new_with_approval(token, approval);
    let mut child = spawn_child(ChildSpec {
        root: temp.path(),
        token,
        approval: Some(approval),
        mode: "crash-after-claim",
        cases: &cases,
        label: "crash",
        go: None,
        release: None,
    });
    let child_pid = child.id();
    let status = child.wait(CHILD_DEADLINE);
    assert_eq!(
        status.code(),
        Some(1),
        "the child must die without unwinding\n{}",
        child.log_text()
    );
    assert_eq!(child.report(), "claim=written");

    let claim = TokenClaim::new(token, Some(approval));
    let claim_path = temp.root().claim_path(token);
    let claim_bytes = fs::read(&claim_path).expect("the claim survives the crash");
    assert!(claim.matches(&claim_bytes));
    assert!(!temp.root().terminal_marker_path(token).exists());
    assert_eq!(
        persisted_decision(temp.root(), &admission),
        Ok(AdmissionDecision::RecoveredIncomplete)
    );
    assert_eq!(
        fs::read(&claim_path).expect("the claim re-reads"),
        claim_bytes,
        "recovery must not rewrite the claim"
    );

    // The crashed holder left its owner file behind. The pid is gone, so the
    // next process reclaims it and nothing of the dead holder survives.
    let lock_path = temp.root().lock_path(token);
    let owner = fs::read_to_string(&lock_path).expect("the dead owner file survives");
    assert_eq!(
        owner.lines().next(),
        Some(format!("pid={child_pid}").as_str())
    );
    assert!(owner.lines().any(|line| line.starts_with("nonce=")));
    assert!(!Path::new("/proc").join(child_pid.to_string()).exists());
    let guard = temp
        .root()
        .try_lock(token)
        .expect("the dead owner is reclaimable")
        .expect("the dead owner is reclaimed");
    assert_eq!(guard.path(), lock_path.as_path());
    guard.release().expect("the reclaimed lock releases");
    assert!(!lock_path.exists());
    assert_eq!(
        fs::read(&claim_path).expect("the claim stays"),
        claim_bytes,
        "reclaiming the lock must not touch the claim"
    );
}

#[test]
fn truncated_and_garbage_markers_are_fail_closed_and_left_in_place() {
    let temp = TempRoot::new("corrupt-marker");
    let root = temp.root();
    let token = token(0x51);
    let approval = [0x61; 32];
    let admission = SelectionAdmission::new_with_approval(token, approval);
    assert_eq!(
        write_claim(root, &TokenClaim::new(token, Some(approval))),
        Ok(EvidenceWrite::Written)
    );

    let valid =
        TerminalMarker::new(token, TerminalStatus::Success, [0x71; 32], [0x81; 32]).render();
    let marker_path = root.terminal_marker_path(token);
    fs::create_dir_all(root.run_directory(token)).expect("run directory");
    let mut corruptions: Vec<Vec<u8>> = [0usize, 14, 40, valid.len() / 2, valid.len() - 1]
        .into_iter()
        .map(|cut| valid.as_bytes()[..cut].to_vec())
        .collect();
    corruptions.push(b"{\"schema_id\":\"o24.engine_v2.terminal_marker/1.1.0\"}\n".to_vec());
    corruptions.push(format!("{valid}trailing").into_bytes());
    for corrupt in corruptions {
        fs::write(&marker_path, &corrupt).expect("corrupt marker write");
        assert_eq!(
            persisted_decision(root, &admission),
            Ok(AdmissionDecision::CommitStateUnknown),
            "corrupt marker {:?} must fail closed",
            String::from_utf8_lossy(&corrupt)
        );
        assert_eq!(
            fs::read(&marker_path).expect("the corrupt marker stays"),
            corrupt,
            "the store must never repair a marker silently"
        );
    }

    // Tightening the parse must not reject the canonical record.
    let receipt = publish_evidence_document(root, token, RECEIPT_FILE, b"r-51").expect("receipt");
    let ledger = publish_evidence_document(root, token, LEDGER_FILE, b"l-51").expect("ledger");
    let valid = TerminalMarker::new(token, TerminalStatus::Success, receipt, ledger).render();
    fs::write(&marker_path, valid.as_bytes()).expect("valid marker write");
    assert_eq!(
        persisted_decision(root, &admission),
        Ok(AdmissionDecision::AlreadyCommitted)
    );
    assert_eq!(
        fs::read(&marker_path).expect("the valid marker stays"),
        valid.as_bytes()
    );
}

#[test]
fn permission_failures_are_explicit_io_errors() {
    let temp = TempRoot::new("permission");
    let root = temp.root();
    let token = token(0x91);
    let marker = TerminalMarker::new(token, TerminalStatus::Failure, [0x01; 32], [0x02; 32]);

    // A token run directory that exists as a regular file refuses the marker.
    let run_directory = root.run_directory(token);
    fs::write(&run_directory, b"not a directory").expect("blocking file");
    let error = write_terminal_marker(root, &marker).expect_err("the marker write fails");
    assert_eq!(error.kind(), SearchErrorKind::Io);
    assert!(error.is_io());
    fs::remove_file(&run_directory).expect("restore the run directory");

    let locks = temp.path().join("runs").join("locks");
    if bypasses_directory_modes(&locks) {
        eprintln!(
            "permission test skipped: the process writes into a 0o500 directory (root or ACL bypass)"
        );
        return;
    }
    let original_mode = fs::metadata(&locks)
        .expect("locks metadata")
        .permissions()
        .mode()
        & 0o7777;
    fs::set_permissions(&locks, fs::Permissions::from_mode(0o500)).expect("lock down the locks");
    let claim_error = write_claim(root, &TokenClaim::new(token, None));
    let lock_error = root.try_lock(token);
    fs::set_permissions(&locks, fs::Permissions::from_mode(original_mode)).expect("restore locks");
    let claim_error = claim_error.expect_err("the claim write fails");
    assert_eq!(claim_error.kind(), SearchErrorKind::Io);
    let lock_error = lock_error.expect_err("the lock create fails");
    assert_eq!(lock_error.kind(), SearchErrorKind::Io);

    // An unreadable claim is an explicit I/O error, not a silent "absent".
    assert_eq!(
        write_claim(root, &TokenClaim::new(token, None)),
        Ok(EvidenceWrite::Written)
    );
    let claim_path = root.claim_path(token);
    fs::set_permissions(&claim_path, fs::Permissions::from_mode(0o000)).expect("close the claim");
    let read_error = persisted_decision(root, &SelectionAdmission::new(token));
    fs::set_permissions(&claim_path, fs::Permissions::from_mode(0o600)).expect("reopen the claim");
    let read_error = read_error.expect_err("the claim read fails");
    assert_eq!(read_error.kind(), SearchErrorKind::Io);
}

#[test]
fn repeated_recovery_reads_the_same_decision_and_never_rewrites_evidence() {
    let temp = TempRoot::new("idempotent");
    let root = temp.root();
    let token = token(0xa1);
    let approval = [0xb1; 32];
    let admission = SelectionAdmission::new_with_approval(token, approval);
    assert_eq!(
        write_claim(root, &TokenClaim::new(token, Some(approval))),
        Ok(EvidenceWrite::Written)
    );
    let claim_path = root.claim_path(token);
    let marker_path = root.terminal_marker_path(token);
    let locks = temp.path().join("runs").join("locks");
    let claim_bytes = fs::read(&claim_path).expect("claim bytes");
    let locks_before = directory_entries(&locks);

    let first = persisted_decision(root, &admission).expect("first recovery");
    let second = persisted_decision(root, &admission).expect("second recovery");
    assert_eq!(first, AdmissionDecision::RecoveredIncomplete);
    assert_eq!(first, second);
    assert!(
        !admission.is_consumed(),
        "recovery must not consume the admission"
    );
    assert_eq!(fs::read(&claim_path).expect("claim re-reads"), claim_bytes);
    assert!(!marker_path.exists());
    assert_eq!(directory_entries(&locks), locks_before);

    // A committed token resolves identically on every read as well.
    let receipt = publish_evidence_document(root, token, RECEIPT_FILE, b"r-a1").expect("receipt");
    let ledger = publish_evidence_document(root, token, LEDGER_FILE, b"l-a1").expect("ledger");
    let marker = TerminalMarker::new(token, TerminalStatus::Success, receipt, ledger);
    assert_eq!(
        write_terminal_marker(root, &marker),
        Ok(EvidenceWrite::Written)
    );
    let marker_bytes = fs::read(&marker_path).expect("marker bytes");
    let committed = persisted_decision(root, &admission).expect("committed decision");
    assert_eq!(committed, AdmissionDecision::AlreadyCommitted);
    assert_eq!(
        persisted_decision(root, &admission),
        Ok(AdmissionDecision::AlreadyCommitted)
    );
    assert_eq!(fs::read(&claim_path).expect("claim stays"), claim_bytes);
    assert_eq!(
        fs::read(&marker_path).expect("marker stays"),
        marker_bytes,
        "repeated reads must not rewrite the marker"
    );
    assert_eq!(marker_bytes, marker.render().as_bytes());
}

#[test]
fn a_dead_owner_is_reclaimed_and_two_reclaimers_never_both_hold_the_lock() {
    let temp = TempRoot::new("reclaim-race");
    let root = temp.root();
    let cases = temp.cases();
    let token = token(0xe1);
    let lock_path = root.lock_path(token);

    // A pid that no /proc entry can have is reclaimed by the next attempt.
    fs::write(&lock_path, b"pid=4294967295\n").expect("synthetic dead owner");
    let guard = root
        .try_lock(token)
        .expect("reclaim attempt")
        .expect("a dead owner is reclaimed");
    assert_eq!(guard.path(), lock_path.as_path());
    guard.release().expect("release the reclaimed lock");
    assert!(!lock_path.exists());

    // A child that dies while holding the lock leaves a real dead owner behind.
    let mut crashed = spawn_child(ChildSpec {
        root: temp.path(),
        token,
        approval: None,
        mode: "stale-lock",
        cases: &cases,
        label: "stale",
        go: None,
        release: None,
    });
    let dead_pid = crashed.id();
    let status = crashed.wait(CHILD_DEADLINE);
    assert!(
        status.success(),
        "stale child failed\n{}",
        crashed.log_text()
    );
    assert_eq!(crashed.report(), "lock=held");
    let owner = fs::read_to_string(&lock_path).expect("the dead owner file survives");
    assert_eq!(
        owner.lines().next(),
        Some(format!("pid={dead_pid}").as_str())
    );
    assert!(owner.lines().any(|line| line.starts_with("nonce=")));
    assert!(!Path::new("/proc").join(dead_pid.to_string()).exists());

    // Two processes reclaim the same dead owner at the same instant. The winner
    // holds the lock until both report, so "busy" proves that the loser never
    // shared it.
    let go = cases.join("go");
    let release = cases.join("release");
    let mut first = spawn_child(ChildSpec {
        root: temp.path(),
        token,
        approval: None,
        mode: "reclaim",
        cases: &cases,
        label: "reclaim-a",
        go: Some(&go),
        release: Some(&release),
    });
    let mut second = spawn_child(ChildSpec {
        root: temp.path(),
        token,
        approval: None,
        mode: "reclaim",
        cases: &cases,
        label: "reclaim-b",
        go: Some(&go),
        release: Some(&release),
    });
    wait_for_path(&first.ready_path(), CHILD_DEADLINE, "first reclaimer ready");
    wait_for_path(
        &second.ready_path(),
        CHILD_DEADLINE,
        "second reclaimer ready",
    );
    fs::write(&go, b"go\n").expect("go signal");
    let first_report = first.wait_for_report(CHILD_DEADLINE);
    let second_report = second.wait_for_report(CHILD_DEADLINE);
    let winner_pid = if first_report == "lock=acquired" {
        assert_eq!(
            second_report, "lock=busy",
            "both reclaimers acquired the lock"
        );
        first.id()
    } else {
        assert_eq!(
            first_report, "lock=busy",
            "unexpected reports {first_report:?} / {second_report:?}"
        );
        assert_eq!(
            second_report, "lock=acquired",
            "unexpected reports {first_report:?} / {second_report:?}"
        );
        second.id()
    };
    let winner_owner = fs::read_to_string(&lock_path).expect("the winner owner file");
    assert_eq!(
        winner_owner.lines().next(),
        Some(format!("pid={winner_pid}").as_str())
    );
    assert!(winner_owner.lines().any(|line| line.starts_with("nonce=")));
    assert!(
        Path::new("/proc").join(winner_pid.to_string()).exists(),
        "the winner must still hold the lock while the loser reports"
    );

    fs::write(&release, b"release\n").expect("release signal");
    assert!(
        first.wait(CHILD_DEADLINE).success(),
        "first reclaimer failed\n{}",
        first.log_text()
    );
    assert!(
        second.wait(CHILD_DEADLINE).success(),
        "second reclaimer failed\n{}",
        second.log_text()
    );
    assert!(!lock_path.exists());
    assert_eq!(
        directory_entries(&temp.path().join("runs").join("locks")),
        Vec::<String>::new(),
        "no owner, lease, or scratch file may survive"
    );
}

/// Child harness: no-op unless the parent re-executed this binary for one case.
#[test]
fn evidence_child_worker() {
    let Ok(root_path) = std::env::var(CHILD_ROOT) else {
        return;
    };
    let mode = std::env::var(CHILD_MODE).expect("child mode");
    let token = AdmissionToken::new(parse_hex32(
        &std::env::var(CHILD_TOKEN).expect("child token"),
    ));
    let approval = std::env::var(CHILD_APPROVAL)
        .ok()
        .map(|value| parse_hex32(&value));
    let out = PathBuf::from(std::env::var(CHILD_OUT).expect("child out"));
    let root = EvidenceRoot::open(&root_path).expect("child evidence root opens");
    if let Ok(go) = std::env::var(CHILD_GO) {
        fs::write(out.with_extension("ready"), b"ready\n").expect("child ready");
        wait_for_path(Path::new(&go), Duration::from_secs(20), "go signal");
    }
    match mode.as_str() {
        "race" => {
            let report = race_child(&root, token, approval);
            write_report(&out, &report);
        }
        "crash-after-claim" => crash_after_claim(&root, token, approval, &out),
        "stale-lock" => stale_lock(&root, token, &out),
        "exit-after-lock" => {
            let guard = root.try_lock(token).expect("exit child lock");
            assert!(guard.is_some(), "exit child owns the lock");
            write_report(&out, "locked");
            // Skip every destructor: the owner file must survive as a crash trace.
            std::process::exit(0);
        }
        "reclaim" => reclaim_child(&root, token, &out),
        other => panic!("unknown child mode: {other}"),
    }
}

fn race_child(root: &EvidenceRoot, token: AdmissionToken, approval: Option<[u8; 32]>) -> String {
    let Some(guard) = root.try_lock(token).expect("race child lock") else {
        return "claim=blocked".to_owned();
    };
    let claim = TokenClaim::new(token, approval);
    let report = match write_claim(root, &claim).expect("race child claim") {
        EvidenceWrite::Written => "claim=written",
        EvidenceWrite::AlreadyExists => "claim=exists",
    };
    drop(guard);
    report.to_owned()
}

fn crash_after_claim(
    root: &EvidenceRoot,
    token: AdmissionToken,
    approval: Option<[u8; 32]>,
    out: &Path,
) -> ! {
    let _guard = root
        .try_lock(token)
        .expect("crash child lock")
        .expect("crash child owns the lock");
    assert_eq!(
        write_claim(root, &TokenClaim::new(token, approval)).expect("crash child claim"),
        EvidenceWrite::Written
    );
    write_report(out, "claim=written");
    // Exit without unwinding: destructors never run, so the owner file and the
    // claim stay behind exactly as they would after a kill.
    std::process::exit(1)
}

fn stale_lock(root: &EvidenceRoot, token: AdmissionToken, out: &Path) -> ! {
    let _guard = root
        .try_lock(token)
        .expect("stale child lock")
        .expect("stale child owns the lock");
    write_report(out, "lock=held");
    // Exit without unwinding so the owner file survives for the reclaim race.
    std::process::exit(0)
}

fn reclaim_child(root: &EvidenceRoot, token: AdmissionToken, out: &Path) {
    let release = PathBuf::from(std::env::var(CHILD_RELEASE).expect("child release"));
    match root.try_lock(token).expect("reclaim child lock") {
        Some(guard) => {
            write_report(out, "lock=acquired");
            wait_for_path(&release, Duration::from_secs(25), "release signal");
            guard.release().expect("reclaim child release");
        }
        None => write_report(out, "lock=busy"),
    }
}

fn write_report(out: &Path, report: &str) {
    fs::write(out, format!("{report}\n")).expect("child report");
}

fn token(byte: u8) -> AdmissionToken {
    AdmissionToken::new([byte; 32])
}

fn hex32(bytes: [u8; 32]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(64);
    for byte in bytes {
        out.push(char::from(DIGITS[usize::from(byte >> 4)]));
        out.push(char::from(DIGITS[usize::from(byte & 0x0f)]));
    }
    out
}

fn parse_hex32(text: &str) -> [u8; 32] {
    assert_eq!(text.len(), 64, "the child token is 64 hex digits");
    let mut out = [0u8; 32];
    for (index, pair) in text.as_bytes().chunks_exact(2).enumerate() {
        out[index] = (hex_digit(pair[0]) << 4) | hex_digit(pair[1]);
    }
    out
}

fn hex_digit(byte: u8) -> u8 {
    match byte {
        b'0'..=b'9' => byte - b'0',
        b'a'..=b'f' => byte - b'a' + 10,
        other => panic!("unexpected hex digit {:?}", char::from(other)),
    }
}

fn directory_entries(directory: &Path) -> Vec<String> {
    let mut entries = fs::read_dir(directory)
        .expect("the directory reads")
        .map(|entry| {
            entry
                .expect("the directory entry reads")
                .file_name()
                .to_string_lossy()
                .into_owned()
        })
        .collect::<Vec<_>>();
    entries.sort();
    entries
}

fn wait_for_path(path: &Path, timeout: Duration, what: &str) {
    let deadline = Instant::now() + timeout;
    loop {
        if path.exists() {
            return;
        }
        assert!(
            Instant::now() < deadline,
            "timed out after {timeout:?} waiting for {what} at {}",
            path.display()
        );
        std::thread::sleep(Duration::from_millis(5));
    }
}

/// Probe whether this process bypasses directory write bits (root or ACLs).
fn bypasses_directory_modes(directory: &Path) -> bool {
    let probe = directory.join("mode-probe");
    fs::create_dir(&probe).expect("probe directory");
    fs::set_permissions(&probe, fs::Permissions::from_mode(0o500)).expect("probe mode");
    let writable = fs::write(probe.join("probe"), b"probe").is_ok();
    fs::set_permissions(&probe, fs::Permissions::from_mode(0o700)).expect("probe restore");
    let _ = fs::remove_dir_all(&probe);
    writable
}

struct TempRoot {
    path: PathBuf,
    root: EvidenceRoot,
}

impl TempRoot {
    fn new(label: &str) -> Self {
        static COUNTER: AtomicU64 = AtomicU64::new(0);
        let unique = COUNTER.fetch_add(1, Ordering::Relaxed);
        let path = std::env::temp_dir().join(format!(
            "o24-evidence-it-{label}-{}-{unique}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&path);
        let root = EvidenceRoot::open(&path).expect("evidence root opens");
        Self { path, root }
    }

    fn root(&self) -> &EvidenceRoot {
        &self.root
    }

    fn path(&self) -> &Path {
        &self.path
    }

    fn cases(&self) -> PathBuf {
        let cases = self.path.join("cases");
        fs::create_dir_all(&cases).expect("case directory");
        cases
    }
}

impl Drop for TempRoot {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.path);
    }
}

struct ChildSpec<'a> {
    root: &'a Path,
    token: AdmissionToken,
    approval: Option<[u8; 32]>,
    mode: &'a str,
    cases: &'a Path,
    label: &'a str,
    go: Option<&'a Path>,
    release: Option<&'a Path>,
}

struct ChildCase {
    label: String,
    child: Child,
    out: PathBuf,
    log: PathBuf,
}

impl ChildCase {
    fn id(&self) -> u32 {
        self.child.id()
    }

    fn ready_path(&self) -> PathBuf {
        self.out.with_extension("ready")
    }

    fn report(&self) -> String {
        let text = fs::read_to_string(&self.out).unwrap_or_else(|error| {
            panic!(
                "child {} produced no report ({error})\n{}",
                self.label,
                self.log_text()
            )
        });
        text.trim().to_owned()
    }

    fn wait_for_report(&self, timeout: Duration) -> String {
        let deadline = Instant::now() + timeout;
        loop {
            if let Ok(text) = fs::read_to_string(&self.out) {
                if text.ends_with('\n') {
                    return text.trim().to_owned();
                }
            }
            if Instant::now() > deadline {
                panic!(
                    "child {} did not report within {timeout:?}\n{}",
                    self.label,
                    self.log_text()
                );
            }
            std::thread::sleep(Duration::from_millis(5));
        }
    }

    fn wait(&mut self, timeout: Duration) -> ExitStatus {
        let deadline = Instant::now() + timeout;
        loop {
            if let Some(status) = self.child.try_wait().expect("child status") {
                return status;
            }
            if Instant::now() > deadline {
                let _ = self.child.kill();
                let _ = self.child.wait();
                panic!(
                    "child {} did not exit within {timeout:?}\n{}",
                    self.label,
                    self.log_text()
                );
            }
            std::thread::sleep(Duration::from_millis(5));
        }
    }

    fn log_text(&self) -> String {
        fs::read_to_string(&self.log).unwrap_or_default()
    }
}

impl Drop for ChildCase {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn spawn_child(spec: ChildSpec<'_>) -> ChildCase {
    let out = spec.cases.join(format!("{}.out", spec.label));
    let log_path = spec.cases.join(format!("{}.log", spec.label));
    let log = fs::File::create(&log_path).expect("child log");
    let log_err = log.try_clone().expect("child log clone");
    let mut command = Command::new(std::env::current_exe().expect("test executable"));
    command
        .args(["--exact", CHILD_TEST, "--nocapture"])
        .env(CHILD_ROOT, spec.root)
        .env(CHILD_TOKEN, hex32(spec.token.bytes()))
        .env(CHILD_MODE, spec.mode)
        .env(CHILD_OUT, &out)
        .stdin(Stdio::null())
        .stdout(Stdio::from(log))
        .stderr(Stdio::from(log_err));
    if let Some(approval) = spec.approval {
        command.env(CHILD_APPROVAL, hex32(approval));
    }
    if let Some(go) = spec.go {
        command.env(CHILD_GO, go);
    }
    if let Some(release) = spec.release {
        command.env(CHILD_RELEASE, release);
    }
    let child = command.spawn().expect("the child test process spawns");
    ChildCase {
        label: spec.label.to_owned(),
        child,
        out,
        log: log_path,
    }
}

#[test]
fn a_killed_holder_is_reclaimed_after_its_process_exits() {
    let temp = TempRoot::new("killed-holder");
    let cases = temp.cases();
    let token = token(0x14);
    let mut holder = spawn_child(ChildSpec {
        root: temp.path(),
        token,
        approval: None,
        mode: "exit-after-lock",
        cases: &cases,
        label: "holder",
        go: None,
        release: None,
    });
    assert_eq!(holder.wait_for_report(CHILD_DEADLINE), "locked");
    assert!(holder.wait(CHILD_DEADLINE).success());

    let owner_path = temp
        .path()
        .join("runs")
        .join("locks")
        .join(format!("{}.flock", hex32(token.bytes())));
    let owner = fs::read_to_string(&owner_path).expect("dead owner file remains");
    let dead_pid = owner
        .lines()
        .next()
        .and_then(|line| line.strip_prefix("pid="))
        .and_then(|value| value.parse::<u32>().ok())
        .expect("owner record names the dead process");
    assert_ne!(dead_pid, std::process::id());

    let root = EvidenceRoot::open(temp.path()).expect("root");
    let guard = root
        .try_lock(token)
        .expect("reclaim after death")
        .expect("the dead owner is reclaimed");
    let rewritten = fs::read_to_string(&owner_path).expect("owner record");
    assert_eq!(
        rewritten
            .lines()
            .next()
            .and_then(|line| line.strip_prefix("pid=")),
        Some(std::process::id().to_string().as_str()),
        "the new owner replaced the crashed owner atomically"
    );
    drop(guard);
}
