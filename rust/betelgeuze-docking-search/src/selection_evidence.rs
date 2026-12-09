//! Persistent admission evidence: the token claim and the terminal marker.
//!
//! The claim is the single authority for "this token is being executed"; the
//! terminal marker records *completed* evidence and references the receipt and
//! ledger digests. The external log stays a derived projection (unit 05) and is
//! never authoritative here.
//!
//! Writes are create-new only: a live root is never overwritten. The token lock
//! becomes visible only after its owner pid is recorded, and an abandoned lock
//! is reclaimed through an atomic rename that exactly one reclaimer can win.
//! Reads are fail-closed: an unreadable file becomes an explicit I/O error, not
//! a silent "absent", and a marker must be the complete canonical record. The
//! module records no timestamps so equal inputs produce equal bytes.

use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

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

/// Distinguishes private lock scratch files within one process.
static LOCK_TEMP_COUNTER: AtomicU64 = AtomicU64::new(0);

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
    /// The lock is an owner file published atomically once its pid is recorded;
    /// it is released by removing the file. A holder whose process is gone is
    /// reclaimed once, through a rename only one reclaimer can win. Returns
    /// `Ok(None)` while another live process holds it, or while the owner file
    /// cannot prove that its owner is dead.
    pub fn try_lock(&self, token: AdmissionToken) -> Result<Option<EvidenceLock>, SearchError> {
        self.try_lock_path(&self.lock_path(token))
    }

    /// Guard the shared external-log append with its own lock file.
    pub fn try_log_lock(&self) -> Result<Option<EvidenceLock>, SearchError> {
        self.try_lock_path(&self.runs_directory().join("locks").join("log.lock"))
    }

    fn try_lock_path(&self, path: &Path) -> Result<Option<EvidenceLock>, SearchError> {
        for _ in 0..8 {
            match create_owner_file(path) {
                Ok(nonce) => {
                    return Ok(Some(EvidenceLock {
                        path: path.to_path_buf(),
                        nonce,
                        released: false,
                    }))
                }
                Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {
                    match lock_owner_state(path)? {
                        LockOwner::Alive | LockOwner::Unverified => return Ok(None),
                        LockOwner::Dead => reclaim_stale_lock(path)?,
                        LockOwner::Gone => {}
                    }
                }
                Err(_) => return Err(io_error("selection evidence lock file cannot be created")),
            }
        }
        // A contested reclaim that never settles is treated as contended so the
        // caller fails toward exclusion instead of spinning.
        Ok(None)
    }

    #[must_use]
    pub fn claim_path(&self, token: AdmissionToken) -> PathBuf {
        self.path
            .join("runs")
            .join("locks")
            .join(format!("{}{CLAIM_SUFFIX}", hex(token.bytes())))
    }

    /// Root of all per-token run directories.
    #[must_use]
    pub fn runs_directory(&self) -> PathBuf {
        self.path.join("runs")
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
    nonce: String,
    released: bool,
}

impl Drop for EvidenceLock {
    fn drop(&mut self) {
        if self.released {
            return;
        }
        let _ = remove_owned_file(&self.path, &self.nonce);
    }
}

/// Remove the owner file only while `nonce` still owns it.
///
/// Returns an I/O error when the file exists but cannot be inspected or removed,
/// so an explicit `release` can report a lock that is still held. A vanished
/// file is treated as already released.
fn remove_owned_file(path: &Path, nonce: &str) -> Result<(), SearchError> {
    let text = match fs::read_to_string(path) {
        Ok(text) => text,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(()),
        Err(_) => return Err(io_error("lock owner file cannot be read for release")),
    };
    if lock_owner_nonce(&text).is_none_or(|owner| owner != nonce) {
        return Ok(());
    }
    match fs::remove_file(path) {
        Ok(()) => Ok(()),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(()),
        Err(_) => Err(io_error("lock owner file cannot be removed")),
    }
}

impl EvidenceLock {
    /// Path of the lock file this guard holds.
    #[must_use]
    pub fn path(&self) -> &Path {
        &self.path
    }

    /// Release the lock explicitly.
    ///
    /// Propagates inspection/removal failures instead of reporting success for
    /// a lock that is still owned by this process. Dropping the guard keeps the
    /// best-effort behaviour.
    pub fn release(mut self) -> Result<(), SearchError> {
        let result = remove_owned_file(&self.path, &self.nonce);
        self.released = true;
        result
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

    /// True when `bytes` is a canonical claim for `token`, whatever approval it records.
    #[must_use]
    pub fn records_token(bytes: &[u8], token: AdmissionToken) -> bool {
        let Ok(text) = std::str::from_utf8(bytes) else {
            return false;
        };
        let prefix = format!(
            "{{\"schema_id\":\"{CLAIM_SCHEMA_ID}\",\"token\":\"{}\"",
            hex(token.bytes())
        );
        text.starts_with(&prefix)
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

/// Unified verdict for the durable evidence of one admission token.
///
/// The admission path and the external-log reconciler read the same verdict so
/// that a state one of them accepts can never be rejected by the other.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum StoredEvidenceState {
    /// No claim, no marker, and no published evidence for the token.
    Pristine,
    /// A claim that records the token exists, but no terminal marker.
    Incomplete,
    /// Claim, marker, and receipt/ledger binding all agree.
    Committed,
    /// Files exist but their combination or binding contradicts itself.
    Inconsistent,
    /// Files exist but cannot be parsed or read as the expected documents.
    Unreadable,
}

/// Read the stored evidence for `token` and classify it.
///
/// `approval_sha256` is the approval of the caller when one exists; when it is
/// `None` (the reconciler has no admission) the claim only has to record the
/// token. Every contradiction fails toward `Inconsistent`; unparsable or
/// unreadable documents fail toward `Unreadable`.
pub fn read_stored_evidence(
    root: &EvidenceRoot,
    token: AdmissionToken,
    approval_sha256: Option<[u8; 32]>,
) -> Result<StoredEvidenceState, SearchError> {
    let claim = read_claim(root, token)?;
    let marker = read_terminal_marker(root, token)?;
    let trace = run_directory_has_evidence(root, token)?;
    let claim_ok = claim.as_deref().is_some_and(|bytes| match approval_sha256 {
        Some(approval) => TokenClaim::new(token, Some(approval)).matches(bytes),
        None => TokenClaim::records_token(bytes, token),
    });
    let state = match (claim, marker) {
        (None, None) => {
            if trace {
                StoredEvidenceState::Inconsistent
            } else {
                StoredEvidenceState::Pristine
            }
        }
        // A marker without a claim cannot be authenticated; the run is not
        // retried either, so the token is unknown until an operator inspects it.
        (None, Some(bytes)) => match marker_snapshot(&bytes) {
            None => StoredEvidenceState::Unreadable,
            Some(_) => StoredEvidenceState::Inconsistent,
        },
        (Some(_), None) => {
            if claim_ok {
                StoredEvidenceState::Incomplete
            } else {
                StoredEvidenceState::Inconsistent
            }
        }
        (Some(_), Some(bytes)) => match marker_snapshot(&bytes) {
            None => StoredEvidenceState::Unreadable,
            Some(snapshot) if snapshot.token != token => StoredEvidenceState::Inconsistent,
            Some(snapshot) => {
                if !claim_ok || !marker_bound_to_evidence(root, &snapshot)? {
                    StoredEvidenceState::Inconsistent
                } else {
                    StoredEvidenceState::Committed
                }
            }
        },
    };
    Ok(state)
}

fn run_directory_has_evidence(
    root: &EvidenceRoot,
    token: AdmissionToken,
) -> Result<bool, SearchError> {
    let directory = root.run_directory(token);
    Ok(read_optional(&directory.join(RECEIPT_FILE))?.is_some()
        || read_optional(&directory.join(LEDGER_FILE))?.is_some())
}

fn marker_bound_to_evidence(
    root: &EvidenceRoot,
    snapshot: &MarkerSnapshot,
) -> Result<bool, SearchError> {
    let directory = root.run_directory(snapshot.token);
    let (Some(receipt), Some(ledger)) = (
        read_optional(&directory.join(RECEIPT_FILE))?,
        read_optional(&directory.join(LEDGER_FILE))?,
    ) else {
        return Ok(false);
    };
    Ok(digest(&receipt) == snapshot.receipt_sha256 && digest(&ledger) == snapshot.ledger_sha256)
}

/// Resolve the admission decision from persisted evidence.
///
/// The decision is pure: it reads the claim, the marker, and the published
/// receipt/ledger, never consumes the admission object, and fails closed on any
/// state the unified reader cannot authenticate.
pub fn persisted_decision(
    root: &EvidenceRoot,
    admission: &SelectionAdmission,
) -> Result<AdmissionDecision, SearchError> {
    let state = read_stored_evidence(root, admission.token(), admission.approval_sha256())?;
    let evidence = match state {
        StoredEvidenceState::Pristine => StoredTokenEvidence::Absent,
        StoredEvidenceState::Incomplete => StoredTokenEvidence::Incomplete {
            claim_verified: true,
        },
        StoredEvidenceState::Committed => StoredTokenEvidence::Committed,
        StoredEvidenceState::Inconsistent | StoredEvidenceState::Unreadable => {
            StoredTokenEvidence::Unreadable
        }
    };
    Ok(admission_decision(evidence, admission))
}

/// Liveness of the pid recorded in an existing owner file.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum LockOwner {
    /// The recorded pid still has a `/proc` entry.
    Alive,
    /// The recorded pid is gone.
    Dead,
    /// The owner file vanished after the create attempt; retry the create.
    Gone,
    /// The owner file exists but does not record a pid. It proves nothing, so
    /// it is never reclaimed: two live holders are worse than one stuck token.
    Unverified,
}

/// Publish the owner record at `path` only once its pid is on disk.
///
/// A plain create-then-write exposes an empty owner file for a few syscalls,
/// and a concurrent contender would read "no pid" as an abandoned lock. Writing
/// a private file and linking it into place makes the lock either absent or
/// owned by a verifiable pid.
fn create_owner_file(path: &Path) -> std::io::Result<String> {
    let unique = LOCK_TEMP_COUNTER.fetch_add(1, Ordering::Relaxed);
    let nanos = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_or(0, |duration| duration.as_nanos());
    let nonce = format!("{:x}{:x}{:x}", std::process::id(), unique, nanos);
    let name = path
        .file_name()
        .and_then(|name| name.to_str())
        .unwrap_or("lock");
    let temp = path.with_file_name(format!(".{name}.{}-{unique}.tmp", std::process::id()));
    let mut file = fs::File::create(&temp)?;
    let written = file
        .write_all(format!("pid={}\nnonce={nonce}\n", std::process::id()).as_bytes())
        .and_then(|()| file.sync_all());
    drop(file);
    let linked = match written {
        Ok(()) => fs::hard_link(&temp, path),
        Err(error) => Err(error),
    };
    let _ = fs::remove_file(&temp);
    linked.map(|()| nonce)
}

fn lock_owner_state(path: &Path) -> Result<LockOwner, SearchError> {
    match fs::read_to_string(path) {
        Ok(text) => Ok(match lock_pid(&text) {
            Some(pid) if Path::new("/proc").join(pid.to_string()).exists() => LockOwner::Alive,
            Some(_) => LockOwner::Dead,
            None => LockOwner::Unverified,
        }),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(LockOwner::Gone),
        Err(_) => Err(io_error("selection evidence lock cannot be inspected")),
    }
}

fn lock_owner_nonce(text: &str) -> Option<&str> {
    text.lines()
        .find_map(|line| line.strip_prefix("nonce="))
        .map(str::trim)
}

fn lock_pid(text: &str) -> Option<u32> {
    text.lines()
        .next()
        .and_then(|line| line.strip_prefix("pid="))
        .and_then(|value| value.trim().parse::<u32>().ok())
}

/// Move an abandoned owner file out of the lock path atomically.
///
/// Only the reclaimer whose rename succeeds may discard the stale record; a
/// loser sees `NotFound` and retries the create. Removing the owner file in
/// place would let two reclaimers both delete each other's fresh owner file and
/// leave two live holders for one token.
fn reclaim_stale_lock(path: &Path) -> Result<(), SearchError> {
    // A unique quarantine name keeps two reclaimers from sharing (and one
    // deleting) the same successor file: only the process that renamed the
    // stale owner removes it, and the loser sees `NotFound` and retries.
    static RECLAIM_SEQUENCE: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
    let sequence = RECLAIM_SEQUENCE.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
    let quarantine = path.with_extension(format!("stale.{}.{sequence}", std::process::id()));
    match fs::rename(path, &quarantine) {
        Ok(()) => {
            let _ = fs::remove_file(&quarantine);
            Ok(())
        }
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(()),
        Err(_) => Err(io_error(
            "stale selection evidence lock cannot be reclaimed",
        )),
    }
}

/// Test-only shorthand: a complete canonical marker record.
#[cfg(test)]
fn marker_is_recognized(bytes: &[u8]) -> bool {
    parse_terminal_marker(bytes).is_some()
}

/// Parse a terminal marker; only the complete canonical document is accepted.
#[must_use]
pub fn parse_terminal_marker(bytes: &[u8]) -> Option<TerminalMarker> {
    let text = std::str::from_utf8(bytes).ok()?;
    let rest = text
        .strip_prefix("{\"schema_id\":\"")?
        .strip_prefix(TERMINAL_MARKER_SCHEMA_ID)?
        .strip_prefix("\",\"token\":\"")?;
    let (token, rest) = take_hex32(rest)?;
    let rest = rest.strip_prefix("\",\"terminal_status\":\"")?;
    let (terminal_status, rest) = take_status(rest)?;
    let rest = rest.strip_prefix("\",\"receipt_sha256\":\"")?;
    let (receipt_sha256, rest) = take_hex32(rest)?;
    let rest = rest.strip_prefix("\",\"ledger_sha256\":\"")?;
    let (ledger_sha256, rest) = take_hex32(rest)?;
    let rest = rest.strip_prefix("\",\"evidence_complete\":true}\n")?;
    if !rest.is_empty() {
        return None;
    }
    Some(TerminalMarker::new(
        AdmissionToken::new(token),
        terminal_status,
        receipt_sha256,
        ledger_sha256,
    ))
}

fn take_hex32(value: &str) -> Option<([u8; 32], &str)> {
    let head = value.get(..64)?;
    let tail = value.get(64..)?;
    Some((parse_hex32(head)?, tail))
}

fn parse_hex32(value: &str) -> Option<[u8; 32]> {
    let bytes = value.as_bytes();
    if bytes.len() != 64 {
        return None;
    }
    let mut out = [0u8; 32];
    for (index, pair) in bytes.chunks_exact(2).enumerate() {
        out[index] = (hex_digit(pair[0])? << 4) | hex_digit(pair[1])?;
    }
    Some(out)
}

fn hex_digit(byte: u8) -> Option<u8> {
    match byte {
        b'0'..=b'9' => Some(byte - b'0'),
        b'a'..=b'f' => Some(byte - b'a' + 10),
        _ => None,
    }
}

fn take_status(value: &str) -> Option<(TerminalStatus, &str)> {
    [
        (TerminalStatus::Success, "SUCCESS"),
        (TerminalStatus::Failure, "FAILURE"),
        (TerminalStatus::Aborted, "ABORTED"),
        (TerminalStatus::ContractViolation, "CONTRACT_VIOLATION"),
    ]
    .into_iter()
    .find_map(|(status, id)| value.strip_prefix(id).map(|rest| (status, rest)))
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
        // Claim plus marker plus published evidence: committed.
        let receipt =
            publish_evidence_document(&root, token(21), RECEIPT_FILE, b"r-21").expect("receipt");
        let ledger =
            publish_evidence_document(&root, token(21), LEDGER_FILE, b"l-21").expect("ledger");
        let marker = TerminalMarker::new(token(21), TerminalStatus::Success, receipt, ledger);
        assert_eq!(
            write_terminal_marker(&root, &marker),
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
        let receipt =
            publish_evidence_document(&root, token(55), RECEIPT_FILE, b"r-55").expect("receipt");
        let ledger =
            publish_evidence_document(&root, token(55), LEDGER_FILE, b"l-55").expect("ledger");
        assert_eq!(
            write_terminal_marker(
                &root,
                &TerminalMarker::new(token(55), TerminalStatus::Success, receipt, ledger)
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
    fn truncated_marker_record_is_never_recognized() {
        let marker = marker(57);
        let rendered = marker.render();
        assert!(marker_is_recognized(rendered.as_bytes()));
        for cut in [0, 1, 14, 40, rendered.len() / 2, rendered.len() - 1] {
            assert!(
                !marker_is_recognized(&rendered.as_bytes()[..cut]),
                "a record truncated at {cut} bytes must not count as committed"
            );
        }
        assert!(!marker_is_recognized(format!("{rendered}x").as_bytes()));
    }

    #[test]
    fn unverifiable_owner_file_is_not_reclaimed() {
        let root = fixture_root("lock-unverified");
        let path = root.lock_path(token(58));
        fs::write(&path, b"garbage").expect("corrupt owner");
        assert!(root.try_lock(token(58)).expect("attempt").is_none());
        assert_eq!(fs::read(&path).expect("owner survives"), b"garbage");
        fs::write(&path, b"").expect("empty owner");
        assert!(root.try_lock(token(58)).expect("attempt").is_none());
        fs::remove_file(&path).expect("cleanup");
    }

    #[test]
    fn leftover_quarantine_does_not_block_reclaim() {
        let root = fixture_root("lock-quarantine");
        let path = root.lock_path(token(59));
        let quarantine = path.with_extension("stale");
        fs::write(&path, b"pid=4294967295\n").expect("stale lock");
        fs::write(&quarantine, b"pid=4294967295\n").expect("leftover quarantine");
        let guard = root.try_lock(token(59)).expect("reclaim").expect("guard");
        drop(guard);
        assert!(!path.exists(), "the stale owner is reclaimed");
        assert!(
            quarantine.exists(),
            "an unrelated artifact is never deleted by recovery"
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

    #[test]
    fn explicit_release_removes_the_owner_file() {
        let root = fixture_root("release-ok");
        let guard = root.try_lock(token(31)).expect("lock").expect("acquired");
        let path = guard.path().to_path_buf();
        assert!(guard.release().is_ok());
        assert!(!path.exists());
    }

    #[test]
    fn explicit_release_reports_an_owner_file_it_cannot_remove() {
        let root = fixture_root("release-error");
        let guard = root.try_lock(token(32)).expect("lock").expect("acquired");
        let path = guard.path().to_path_buf();
        std::fs::remove_file(&path).expect("owner file");
        std::fs::create_dir(&path).expect("placeholder directory");
        let error = guard
            .release()
            .expect_err("a directory is not removable as a file");
        assert!(
            error.detail().contains("lock owner file cannot be"),
            "{error}"
        );
        let _ = std::fs::remove_dir(&path);
    }
}

/// Evidence documents a terminal marker binds by digest.
pub const RECEIPT_FILE: &str = "receipt.json";
pub const LEDGER_FILE: &str = "ledger.json";

/// Marker fields plus the digest of the marker document itself.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct MarkerSnapshot {
    pub token: AdmissionToken,
    pub terminal_status: TerminalStatus,
    pub terminal_sha256: [u8; 32],
    pub receipt_sha256: [u8; 32],
    pub ledger_sha256: [u8; 32],
}

/// Parse marker bytes and recover the fields the projection needs.
#[must_use]
pub fn marker_snapshot(bytes: &[u8]) -> Option<MarkerSnapshot> {
    let marker = parse_terminal_marker(bytes)?;
    Some(MarkerSnapshot {
        token: marker.token(),
        terminal_status: marker.terminal_status(),
        terminal_sha256: marker.sha256(),
        receipt_sha256: marker.receipt_sha256(),
        ledger_sha256: marker.ledger_sha256(),
    })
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
    let directory = root.run_directory(marker.token());
    let receipt = read_optional(&directory.join(RECEIPT_FILE))?;
    let ledger = read_optional(&directory.join(LEDGER_FILE))?;
    let (Some(receipt), Some(ledger)) = (receipt, ledger) else {
        return Ok(false);
    };
    Ok(digest(&receipt) == marker.receipt_sha256() && digest(&ledger) == marker.ledger_sha256())
}

fn digest(bytes: &[u8]) -> [u8; 32] {
    let mut hash = Sha256::new();
    hash.update(bytes);
    hash.finalize()
}
