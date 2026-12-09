//! Persistent admission evidence: the token claim and the terminal marker.
//!
//! The claim is the single authority for "this token is being executed"; the
//! terminal marker records *completed* evidence and references the receipt and
//! ledger digests. The external log stays a derived projection (unit 05) and is
//! never authoritative here.
//!
//! Writes are create-new only: a live root is never overwritten. Reads are
//! fail-closed: an unreadable file becomes an explicit I/O error, not a silent
//! "absent". The module records no timestamps so equal inputs produce equal
//! bytes.

use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};

use crate::selection_admission::{
    admission_decision, AdmissionDecision, AdmissionToken, SelectionAdmission, StoredTokenEvidence,
};
use crate::sha256::Sha256;
use crate::{SearchError, SearchErrorCode};

/// Layout recorded with every claim.
pub const EVIDENCE_LAYOUT_ID: &str =
    "runs/locks/<token>.claim.json + runs/<token>/terminal-commit.json";
/// Claim schema id.
pub const CLAIM_SCHEMA_ID: &str = "o24.engine_v2.evidence_claim/1.0.0";
/// Terminal marker schema id (ACD2 generation).
pub const TERMINAL_MARKER_SCHEMA_ID: &str = "o24.engine_v2.terminal_marker/1.1.0";

const CLAIM_SUFFIX: &str = ".claim.json";
/// Suffix of the kernel lock file guarding one admission token.
pub const LOCK_FILE_SUFFIX: &str = ".flock";
const MARKER_FILE: &str = "terminal-commit.json";

/// An evidence root that owns the run layout.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct EvidenceRoot {
    path: PathBuf,
}

impl EvidenceRoot {
    /// Open (and create when missing) the runs/ and runs/locks/ directories.
    ///
    /// Fails with an I/O-kinded error when the root exists but is a file or a
    /// symlink, or when a directory cannot be created.
    pub fn open(path: impl AsRef<Path>) -> Result<Self, SearchError> {
        let path = path.as_ref().to_path_buf();
        ensure_directory(&path)?;
        ensure_directory(&path.join("runs"))?;
        ensure_directory(&path.join("runs").join("locks"))?;
        Ok(Self { path })
    }

    /// Root directory.
    #[must_use]
    pub fn path(&self) -> &Path {
        &self.path
    }

    /// Path of the kernel lock file that guards `token`.
    #[must_use]
    pub fn lock_path(&self, token: AdmissionToken) -> PathBuf {
        self.path
            .join("runs")
            .join("locks")
            .join(format!("{}{LOCK_FILE_SUFFIX}", hex(token.bytes())))
    }

    /// Try to take the exclusive token lock.
    ///
    /// The lock is an owner file created with `create_new`; it is released by
    /// removing the file. A holder whose process is gone is reclaimed once.
    /// Returns `Ok(None)` while another live process holds it.
    pub fn try_lock(&self, token: AdmissionToken) -> Result<Option<EvidenceLock>, SearchError> {
        let path = self.lock_path(token);
        for _ in 0..2 {
            match fs::OpenOptions::new()
                .create_new(true)
                .write(true)
                .open(&path)
            {
                Ok(mut file) => {
                    let owner = format!("pid={}\n", std::process::id());
                    file.write_all(owner.as_bytes())
                        .map_err(|_| io_error("selection evidence lock cannot be recorded"))?;
                    file.sync_all()
                        .map_err(|_| io_error("selection evidence lock cannot be recorded"))?;
                    return Ok(Some(EvidenceLock { path }));
                }
                Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {
                    if lock_owner_is_alive(&path) {
                        return Ok(None);
                    }
                    fs::remove_file(&path).map_err(|_| {
                        io_error("stale selection evidence lock cannot be reclaimed")
                    })?;
                }
                Err(_) => return Err(io_error("selection evidence lock file cannot be created")),
            }
        }
        self.try_lock(token)
    }

    #[must_use]
    pub fn claim_path(&self, token: AdmissionToken) -> PathBuf {
        self.path
            .join("runs")
            .join("locks")
            .join(format!("{}{CLAIM_SUFFIX}", hex(token.bytes())))
    }

    /// Append one line to the external projection log.
    pub fn append_external(&self, bytes: &[u8]) -> Result<(), SearchError> {
        ensure_directory(&self.path)?;
        let path = self
            .path
            .join(crate::selection_external_log::EXTERNAL_LOG_FILE);
        let mut file = fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(&path)
            .map_err(|_| io_error("external log cannot be opened for append"))?;
        file.write_all(bytes)
            .map_err(|_| io_error("external log record cannot be written"))?;
        file.sync_all()
            .map_err(|_| io_error("external log record cannot be synchronized"))
    }

    #[must_use]
    pub fn runs_directory(&self) -> PathBuf {
        self.path.join("runs")
    }

    #[must_use]
    pub fn run_directory(&self, token: AdmissionToken) -> PathBuf {
        self.path.join("runs").join(hex(token.bytes()))
    }

    #[must_use]
    pub fn terminal_marker_path(&self, token: AdmissionToken) -> PathBuf {
        self.run_directory(token).join(MARKER_FILE)
    }
}

/// Result of a create-new write.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum EvidenceWrite {
    Written,
    AlreadyExists,
}

/// A held kernel lock on one admission token.
///
/// The lock is advisory only between cooperating writers that use this module;
/// it is not a substitute for the claim's create-new write. Dropping the guard
/// releases the kernel lock.
#[derive(Debug)]
pub struct EvidenceLock {
    path: PathBuf,
}

impl Drop for EvidenceLock {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.path);
    }
}

impl EvidenceLock {
    /// Path of the lock file this guard holds.
    #[must_use]
    pub fn path(&self) -> &Path {
        &self.path
    }

    /// Release the lock explicitly (equivalent to dropping the guard).
    pub fn release(self) -> Result<(), SearchError> {
        fs::remove_file(&self.path).map_err(|_| io_error("selection evidence lock release failed"))
    }
}

/// Claim content: the token and the approval it binds.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TokenClaim {
    token: AdmissionToken,
    approval_sha256: Option<[u8; 32]>,
}

impl TokenClaim {
    #[must_use]
    pub const fn new(token: AdmissionToken, approval_sha256: Option<[u8; 32]>) -> Self {
        Self {
            token,
            approval_sha256,
        }
    }

    #[must_use]
    pub fn render(&self) -> String {
        let approval = match self.approval_sha256 {
            Some(digest) => format!("\"{}\"", hex(digest)),
            None => "null".to_owned(),
        };
        format!(
            "{{\"schema_id\":\"{CLAIM_SCHEMA_ID}\",\"token\":\"{}\",\"approval_sha256\":{approval},\"layout\":\"{EVIDENCE_LAYOUT_ID}\"}}\n",
            hex(self.token.bytes())
        )
    }

    /// True when the stored bytes bind this claim's token and approval.
    #[must_use]
    pub fn matches(&self, bytes: &[u8]) -> bool {
        let Ok(text) = std::str::from_utf8(bytes) else {
            return false;
        };
        text == self.render()
    }
}

/// Terminal status recorded by the marker.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum TerminalStatus {
    Success,
    Failure,
    Aborted,
    ContractViolation,
}

impl TerminalStatus {
    #[must_use]
    pub const fn id(self) -> &'static str {
        match self {
            Self::Success => "SUCCESS",
            Self::Failure => "FAILURE",
            Self::Aborted => "ABORTED",
            Self::ContractViolation => "CONTRACT_VIOLATION",
        }
    }
}

/// Completed evidence marker.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct TerminalMarker {
    token: AdmissionToken,
    terminal_status: TerminalStatus,
    receipt_sha256: [u8; 32],
    ledger_sha256: [u8; 32],
    evidence_complete: bool,
}

impl TerminalMarker {
    #[must_use]
    pub const fn new(
        token: AdmissionToken,
        terminal_status: TerminalStatus,
        receipt_sha256: [u8; 32],
        ledger_sha256: [u8; 32],
    ) -> Self {
        Self {
            token,
            terminal_status,
            receipt_sha256,
            ledger_sha256,
            evidence_complete: true,
        }
    }

    #[must_use]
    pub fn render(&self) -> String {
        format!(
            "{{\"schema_id\":\"{TERMINAL_MARKER_SCHEMA_ID}\",\"token\":\"{}\",\"terminal_status\":\"{}\",\"receipt_sha256\":\"{}\",\"ledger_sha256\":\"{}\",\"evidence_complete\":{}}}\n",
            hex(self.token.bytes()),
            self.terminal_status.id(),
            hex(self.receipt_sha256),
            hex(self.ledger_sha256),
            self.evidence_complete
        )
    }

    /// Digest of the rendered marker.
    #[must_use]
    pub fn sha256(&self) -> [u8; 32] {
        let mut hash = Sha256::new();
        hash.update(self.render().as_bytes());
        hash.finalize()
    }
}

/// Write a claim; never overwrites an existing file.
pub fn write_claim(root: &EvidenceRoot, claim: &TokenClaim) -> Result<EvidenceWrite, SearchError> {
    write_new(&root.claim_path(claim.token), claim.render().as_bytes())
}

/// Read a claim, if present. Unreadable files are I/O errors, not absence.
pub fn read_claim(
    root: &EvidenceRoot,
    token: AdmissionToken,
) -> Result<Option<Vec<u8>>, SearchError> {
    read_optional(&root.claim_path(token))
}

/// Write a terminal marker; never overwrites an existing file.
pub fn write_terminal_marker(
    root: &EvidenceRoot,
    marker: &TerminalMarker,
) -> Result<EvidenceWrite, SearchError> {
    let directory = root.run_directory(marker.token);
    ensure_directory(&directory)?;
    write_new(&directory.join(MARKER_FILE), marker.render().as_bytes())
}

/// Read a terminal marker, if present.
pub fn read_terminal_marker(
    root: &EvidenceRoot,
    token: AdmissionToken,
) -> Result<Option<Vec<u8>>, SearchError> {
    read_optional(&root.terminal_marker_path(token))
}

/// Resolve the admission decision from persisted evidence.
///
/// The decision is pure: it reads the claim and the marker, never consumes the
/// admission object, and fails closed on unreadable state.
pub fn persisted_decision(
    root: &EvidenceRoot,
    admission: &SelectionAdmission,
) -> Result<AdmissionDecision, SearchError> {
    let token = admission.token();
    let claim = read_claim(root, token)?;
    let marker = read_terminal_marker(root, token)?;
    let evidence = match (claim, marker) {
        (None, _) => StoredTokenEvidence::Absent,
        (Some(bytes), Some(marker)) => {
            let expected = TokenClaim::new(token, admission.approval_sha256());
            if expected.matches(&bytes) && marker_is_recognized(&marker) {
                StoredTokenEvidence::Committed
            } else {
                StoredTokenEvidence::Unreadable
            }
        }
        (Some(bytes), None) => {
            let expected = TokenClaim::new(token, admission.approval_sha256());
            if expected.matches(&bytes) {
                StoredTokenEvidence::Incomplete {
                    claim_verified: true,
                }
            } else {
                StoredTokenEvidence::Unreadable
            }
        }
    };
    Ok(admission_decision(evidence, admission))
}

fn lock_owner_is_alive(path: &Path) -> bool {
    let Ok(text) = fs::read_to_string(path) else {
        return false;
    };
    let Some(pid) = text
        .lines()
        .next()
        .and_then(|line| line.strip_prefix("pid="))
        .and_then(|value| value.trim().parse::<u32>().ok())
    else {
        return false;
    };
    Path::new("/proc").join(pid.to_string()).exists()
}

fn marker_is_recognized(bytes: &[u8]) -> bool {
    let prefix = format!("{{\"schema_id\":\"{TERMINAL_MARKER_SCHEMA_ID}\"");
    bytes.starts_with(prefix.as_bytes())
}

fn ensure_directory(path: &Path) -> Result<(), SearchError> {
    match fs::symlink_metadata(path) {
        Ok(metadata) if metadata.file_type().is_symlink() => Err(io_error(
            "evidence root path is a symlink; refusing to follow it",
        )),
        Ok(metadata) if metadata.is_dir() => Ok(()),
        Ok(_) => Err(io_error("evidence root path exists and is not a directory")),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => fs::create_dir_all(path)
            .map_err(|error| io_error(&format!("create evidence directory failed: {error}"))),
        Err(error) => Err(io_error(&format!(
            "inspect evidence directory failed: {error}"
        ))),
    }
}

fn write_new(path: &Path, bytes: &[u8]) -> Result<EvidenceWrite, SearchError> {
    match fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(path)
    {
        Ok(mut file) => {
            file.write_all(bytes)
                .and_then(|()| file.sync_all())
                .map_err(|error| io_error(&format!("evidence write failed: {error}")))?;
            Ok(EvidenceWrite::Written)
        }
        Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {
            Ok(EvidenceWrite::AlreadyExists)
        }
        Err(error) => Err(io_error(&format!("evidence create failed: {error}"))),
    }
}

pub(crate) fn read_optional(path: &Path) -> Result<Option<Vec<u8>>, SearchError> {
    match fs::read(path) {
        Ok(bytes) => Ok(Some(bytes)),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(None),
        Err(error) => Err(io_error(&format!("evidence read failed: {error}"))),
    }
}

fn io_error(detail: &str) -> SearchError {
    SearchError::io(SearchErrorCode::InternalInvariant, detail)
}

fn hex(bytes: [u8; 32]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(64);
    for byte in bytes {
        out.push(char::from(DIGITS[usize::from(byte >> 4)]));
        out.push(char::from(DIGITS[usize::from(byte & 0x0f)]));
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicU64, Ordering};

    static ROOT_COUNTER: AtomicU64 = AtomicU64::new(0);

    fn fixture_root(label: &str) -> EvidenceRoot {
        let unique = ROOT_COUNTER.fetch_add(1, Ordering::Relaxed);
        let path = std::env::temp_dir().join(format!(
            "o24-evidence-{label}-{}-{unique}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&path);
        EvidenceRoot::open(&path).expect("evidence root opens")
    }

    fn token(marker: u8) -> AdmissionToken {
        AdmissionToken::new([marker; 32])
    }

    fn marker(marker: u8) -> TerminalMarker {
        TerminalMarker::new(
            token(marker),
            TerminalStatus::Success,
            [marker.wrapping_add(1); 32],
            [marker.wrapping_add(2); 32],
        )
    }

    #[test]
    fn open_creates_the_run_layout() {
        let root = fixture_root("layout");
        assert!(root.path().join("runs").is_dir());
        assert!(root.path().join("runs").join("locks").is_dir());
    }

    #[test]
    fn claim_write_is_create_new_and_deterministic() {
        let root = fixture_root("claim");
        let claim = TokenClaim::new(token(7), Some([9; 32]));
        assert_eq!(write_claim(&root, &claim), Ok(EvidenceWrite::Written));
        assert_eq!(write_claim(&root, &claim), Ok(EvidenceWrite::AlreadyExists));
        let stored = read_claim(&root, token(7))
            .expect("claim reads")
            .expect("claim exists");
        assert!(claim.matches(&stored));
        let again = TokenClaim::new(token(7), Some([9; 32]));
        assert_eq!(again.render().as_bytes(), stored.as_slice());
    }

    #[test]
    fn marker_write_is_create_new_and_digest_is_stable() {
        let root = fixture_root("marker");
        let marker = marker(11);
        assert_eq!(
            write_terminal_marker(&root, &marker),
            Ok(EvidenceWrite::Written)
        );
        assert_eq!(
            write_terminal_marker(&root, &marker),
            Ok(EvidenceWrite::AlreadyExists)
        );
        let stored = read_terminal_marker(&root, token(11))
            .expect("marker reads")
            .expect("marker exists");
        assert_eq!(stored, marker.render().as_bytes());
        assert_eq!(marker.sha256(), marker.sha256());
    }

    #[test]
    fn persisted_decision_walks_the_admission_table() {
        let root = fixture_root("decision");
        let admission = SelectionAdmission::new_with_approval(token(21), [3; 32]);
        assert_eq!(
            persisted_decision(&root, &admission),
            Ok(AdmissionDecision::Ready)
        );
        // Claim only, matching the admission: recoverable.
        assert_eq!(
            write_claim(&root, &TokenClaim::new(token(21), Some([3; 32]))),
            Ok(EvidenceWrite::Written)
        );
        assert_eq!(
            persisted_decision(&root, &admission),
            Ok(AdmissionDecision::RecoveredIncomplete)
        );
        // Claim plus marker: committed.
        assert_eq!(
            write_terminal_marker(&root, &marker(21)),
            Ok(EvidenceWrite::Written)
        );
        assert_eq!(
            persisted_decision(&root, &admission),
            Ok(AdmissionDecision::AlreadyCommitted)
        );
        // The decision never consumes the admission.
        assert!(!admission.is_consumed());
    }

    #[test]
    fn mismatched_claim_is_fail_closed() {
        let root = fixture_root("mismatch");
        let admission = SelectionAdmission::new_with_approval(token(31), [4; 32]);
        assert_eq!(
            write_claim(&root, &TokenClaim::new(token(31), Some([5; 32]))),
            Ok(EvidenceWrite::Written)
        );
        assert_eq!(
            persisted_decision(&root, &admission),
            Ok(AdmissionDecision::CommitStateUnknown)
        );
    }

    #[test]
    fn missing_approval_requires_recovery_or_approval() {
        let root = fixture_root("approval");
        let admission = SelectionAdmission::new(token(41));
        assert_eq!(
            persisted_decision(&root, &admission),
            Ok(AdmissionDecision::ApprovalRequired)
        );
        assert_eq!(
            write_claim(&root, &TokenClaim::new(token(41), None)),
            Ok(EvidenceWrite::Written)
        );
        assert_eq!(
            persisted_decision(&root, &admission),
            Ok(AdmissionDecision::RecoveryRequired)
        );
    }

    #[test]
    fn lock_is_exclusive_between_open_files() {
        let root = fixture_root("lock");
        let first = root.try_lock(token(51)).expect("first lock");
        assert!(first.is_some());
        assert!(root.try_lock(token(51)).expect("second attempt").is_none());
        first.expect("guard").release().expect("release");
        assert!(root.try_lock(token(51)).expect("second lock").is_some());
    }

    #[test]
    fn dropping_the_guard_releases_the_lock() {
        let root = fixture_root("lock-drop");
        {
            let guard = root.try_lock(token(52)).expect("lock").expect("guard");
            assert_eq!(guard.path(), root.lock_path(token(52)));
        }
        assert!(root.try_lock(token(52)).expect("relock").is_some());
    }

    #[test]
    fn claim_written_before_the_crash_resumes_as_incomplete() {
        let root = fixture_root("crash-claim");
        let admission = SelectionAdmission::new_with_approval(token(53), [7; 32]);
        let guard = root.try_lock(token(53)).expect("lock").expect("guard");
        assert_eq!(
            write_claim(&root, &TokenClaim::new(token(53), Some([7; 32]))),
            Ok(EvidenceWrite::Written)
        );
        drop(guard);
        // The process died after the claim and before the marker.
        assert_eq!(
            persisted_decision(&root, &admission),
            Ok(AdmissionDecision::RecoveredIncomplete)
        );
    }

    #[test]
    fn corrupt_marker_is_fail_closed() {
        let root = fixture_root("corrupt-marker");
        let admission = SelectionAdmission::new_with_approval(token(54), [7; 32]);
        assert_eq!(
            write_claim(&root, &TokenClaim::new(token(54), Some([7; 32]))),
            Ok(EvidenceWrite::Written)
        );
        write_claim(&root, &TokenClaim::new(token(54), Some([7; 32]))).ok();
        let path = root.terminal_marker_path(token(54));
        fs::create_dir_all(path.parent().expect("parent")).expect("run dir");
        fs::write(&path, b"not a marker").expect("tamper");
        assert_eq!(
            persisted_decision(&root, &admission),
            Ok(AdmissionDecision::CommitStateUnknown)
        );
    }

    #[test]
    fn lock_and_claim_survive_a_completed_run() {
        let root = fixture_root("complete");
        let admission = SelectionAdmission::new_with_approval(token(55), [7; 32]);
        {
            let _guard = root.try_lock(token(55)).expect("lock").expect("guard");
            assert_eq!(
                write_claim(&root, &TokenClaim::new(token(55), Some([7; 32]))),
                Ok(EvidenceWrite::Written)
            );
        }
        assert_eq!(
            write_terminal_marker(
                &root,
                &TerminalMarker::new(token(55), TerminalStatus::Success, [1; 32], [2; 32])
            ),
            Ok(EvidenceWrite::Written)
        );
        assert_eq!(
            persisted_decision(&root, &admission),
            Ok(AdmissionDecision::AlreadyCommitted)
        );
        // A second process cannot claim the token again.
        assert_eq!(
            write_claim(&root, &TokenClaim::new(token(55), Some([7; 32]))),
            Ok(EvidenceWrite::AlreadyExists)
        );
    }

    #[test]
    fn stale_owner_file_is_reclaimed_once() {
        let root = fixture_root("lock-stale");
        let path = root.lock_path(token(56));
        fs::write(&path, b"pid=4294967\n").expect("stale lock");
        let guard = root.try_lock(token(56)).expect("reclaim").expect("guard");
        drop(guard);
        // A live owner is not reclaimed.
        fs::write(&path, format!("pid={}\n", std::process::id()).as_bytes()).expect("owner");
        assert!(root.try_lock(token(56)).expect("second").is_none());
        fs::remove_file(&path).expect("cleanup");
    }
}

/// Evidence documents a terminal marker binds by digest.
pub const RECEIPT_FILE: &str = "receipt.json";
pub const LEDGER_FILE: &str = "ledger.json";

impl TerminalMarker {
    #[must_use]
    pub const fn token(&self) -> AdmissionToken {
        self.token
    }

    #[must_use]
    pub const fn terminal_status(&self) -> TerminalStatus {
        self.terminal_status
    }

    #[must_use]
    pub const fn receipt_sha256(&self) -> [u8; 32] {
        self.receipt_sha256
    }

    #[must_use]
    pub const fn ledger_sha256(&self) -> [u8; 32] {
        self.ledger_sha256
    }
}

/// Marker fields recovered from a strictly canonical marker document.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct MarkerSnapshot {
    pub token: AdmissionToken,
    pub terminal_status: TerminalStatus,
    pub terminal_sha256: [u8; 32],
    pub receipt_sha256: [u8; 32],
    pub ledger_sha256: [u8; 32],
}

/// Parse terminal-marker bytes.
///
/// The document must be byte-for-byte canonical for the fields it declares:
/// any reordering, extra key, missing trailing newline or trailing byte is
/// rejected. This is the only accepted shape for a completed marker.
#[must_use]
pub fn parse_terminal_marker(bytes: &[u8]) -> Option<MarkerSnapshot> {
    let text = std::str::from_utf8(bytes).ok()?;
    let token = parse_hex_32(field(text, "token")?)?;
    let status = match field(text, "terminal_status")? {
        "SUCCESS" => TerminalStatus::Success,
        "FAILURE" => TerminalStatus::Failure,
        "ABORTED" => TerminalStatus::Aborted,
        "CONTRACT_VIOLATION" => TerminalStatus::ContractViolation,
        _ => return None,
    };
    let receipt_sha256 = parse_hex_32(field(text, "receipt_sha256")?)?;
    let ledger_sha256 = parse_hex_32(field(text, "ledger_sha256")?)?;
    let marker = TerminalMarker::new(
        AdmissionToken::new(token),
        status,
        receipt_sha256,
        ledger_sha256,
    );
    if marker.render() != text {
        return None;
    }
    Some(MarkerSnapshot {
        token: AdmissionToken::new(token),
        terminal_status: status,
        terminal_sha256: marker.sha256(),
        receipt_sha256,
        ledger_sha256,
    })
}

fn field<'a>(text: &'a str, key: &str) -> Option<&'a str> {
    let needle = format!("\"{key}\":");
    let start = text.find(&needle)? + needle.len();
    let rest = &text[start..];
    let quoted = rest.strip_prefix('"')?;
    let end = quoted.find('"')?;
    Some(&quoted[..end])
}

fn parse_hex_32(value: &str) -> Option<[u8; 32]> {
    if value.len() != 64 || !value.is_ascii() {
        return None;
    }
    let mut bytes = [0u8; 32];
    for (index, slot) in bytes.iter_mut().enumerate() {
        *slot = u8::from_str_radix(value.get(index * 2..index * 2 + 2)?, 16).ok()?;
    }
    Some(bytes)
}

/// Publish a receipt or ledger document for `token`, returning its digest.
///
/// Publication never overwrites: an existing document is a contract violation,
/// because the terminal marker is expected to bind exactly one immutable copy.
pub fn publish_evidence_document(
    root: &EvidenceRoot,
    token: AdmissionToken,
    file: &str,
    bytes: &[u8],
) -> Result<[u8; 32], SearchError> {
    let directory = root.run_directory(token);
    ensure_directory(&directory)?;
    let path = directory.join(file);
    match write_new(&path, bytes)? {
        EvidenceWrite::Written => {}
        EvidenceWrite::AlreadyExists => {
            return Err(SearchError::new(
                SearchErrorCode::InternalInvariant,
                "selection evidence document already exists; it is never overwritten",
            ))
        }
    }
    Ok(digest(bytes))
}

/// Verify that the published receipt and ledger match the marker digests.
pub fn evidence_matches_marker(
    root: &EvidenceRoot,
    marker: &TerminalMarker,
) -> Result<bool, SearchError> {
    let directory = root.run_directory(marker.token);
    let receipt = read_optional(&directory.join(RECEIPT_FILE))?;
    let ledger = read_optional(&directory.join(LEDGER_FILE))?;
    let (Some(receipt), Some(ledger)) = (receipt, ledger) else {
        return Ok(false);
    };
    Ok(digest(&receipt) == marker.receipt_sha256 && digest(&ledger) == marker.ledger_sha256)
}

fn digest(bytes: &[u8]) -> [u8; 32] {
    let mut hash = Sha256::new();
    hash.update(bytes);
    hash.finalize()
}
