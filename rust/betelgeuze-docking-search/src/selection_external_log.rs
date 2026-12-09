//! External terminal log: a derived, append-only projection of markers.
//!
//! The terminal marker is the single authority. This log records one row per
//! completed terminal marker so other systems can observe completions without
//! reading the evidence tree. It is never authoritative and is never rewritten:
//! a torn tail or a duplicate id with a different digest is reported as a
//! deferred projection, not repaired silently.

use crate::selection_admission::AdmissionToken;
use crate::selection_evidence::{
    marker_snapshot, read_optional, read_stored_evidence, read_terminal_marker, MarkerSnapshot,
    StoredEvidenceState, TerminalStatus,
};
use crate::sha256::Sha256;
use crate::{EvidenceRoot, SearchError, SearchErrorCode};
use std::collections::{BTreeMap, BTreeSet};

/// Name of the external log file inside the evidence root.
pub const EXTERNAL_LOG_FILE: &str = "failure-events.jsonl";
/// Schema id of one external event row.
pub const EXTERNAL_EVENT_SCHEMA_ID: &str = "o24.engine_v2.external_event/1.0.0";

/// Outcome of one projection attempt.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ExternalLogStatus {
    Appended,
    AlreadyPresent,
    Deferred,
    NotAttempted,
}

impl ExternalLogStatus {
    #[must_use]
    pub const fn id(self) -> &'static str {
        match self {
            Self::Appended => "APPENDED",
            Self::AlreadyPresent => "ALREADY_PRESENT",
            Self::Deferred => "DEFERRED",
            Self::NotAttempted => "NOT_ATTEMPTED",
        }
    }
}

/// One external event derived from a completed marker.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct ExternalRecord {
    pub token: AdmissionToken,
    pub terminal_status: TerminalStatus,
    pub terminal_sha256: [u8; 32],
    pub receipt_sha256: [u8; 32],
    pub ledger_sha256: [u8; 32],
}

impl ExternalRecord {
    /// Build the projection record for a completed marker.
    #[must_use]
    pub const fn from_snapshot(snapshot: MarkerSnapshot) -> Self {
        Self {
            token: snapshot.token,
            terminal_status: snapshot.terminal_status,
            terminal_sha256: snapshot.terminal_sha256,
            receipt_sha256: snapshot.receipt_sha256,
            ledger_sha256: snapshot.ledger_sha256,
        }
    }

    /// Stable event identity for this completion.
    ///
    /// Every field is length-prefixed (u64 big endian) after a fixed domain
    /// tag, so no two field tuples can produce the same byte stream.
    #[must_use]
    pub fn event_id(&self) -> String {
        let token = self.token.bytes();
        let digest = hex(&self.terminal_sha256);
        let status = self.terminal_status.id();
        let mut hash = Sha256::new();
        hash.update(b"o24.engine_v2.external_event_id/1.0.0");
        for field in [token.as_slice(), digest.as_bytes(), status.as_bytes()] {
            hash.update(&(field.len() as u64).to_be_bytes());
            hash.update(field);
        }
        hex(&hash.finalize())
    }

    /// Canonical JSON line (no trailing newline).
    #[must_use]
    pub fn render(&self) -> String {
        format!(
            "{{\"schema_id\":\"{EXTERNAL_EVENT_SCHEMA_ID}\",\"event_id\":\"{}\",\"token\":\"{}\",\"terminal_status\":\"{}\",\"terminal_sha256\":\"{}\",\"receipt_sha256\":\"{}\",\"ledger_sha256\":\"{}\"}}",
            self.event_id(),
            hex(&self.token.bytes()),
            self.terminal_status.id(),
            hex(&self.terminal_sha256),
            hex(&self.receipt_sha256),
            hex(&self.ledger_sha256)
        )
    }
}

/// Scan result for the external log.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct ExternalLogScan {
    pub event_ids: BTreeSet<String>,
    /// Full parsed record per event id, for payload equality.
    pub records: BTreeMap<String, ExternalRecord>,
    pub duplicate_conflict: bool,
    pub torn_tail: bool,
}

/// Counters for one reconcile sweep.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct SelectionExternalLogReconcileReport {
    pub examined: u64,
    pub appended: u64,
    pub already_present: u64,
    pub deferred: u64,
}

impl SelectionExternalLogReconcileReport {
    /// True when nothing was deferred.
    #[must_use]
    pub const fn is_complete(&self) -> bool {
        self.deferred == 0
    }
}

/// Scan the external log.
pub fn scan_external_log(root: &EvidenceRoot) -> Result<ExternalLogScan, SearchError> {
    let path = root.path().join(EXTERNAL_LOG_FILE);
    let Some(bytes) = read_optional(&path)? else {
        return Ok(ExternalLogScan::default());
    };
    let text = std::str::from_utf8(&bytes)
        .map_err(|_| commit_state_unknown("external log is not UTF-8"))?;
    if text.is_empty() {
        return Ok(ExternalLogScan::default());
    }
    let mut scan = ExternalLogScan::default();
    let mut lines: Vec<&str> = text.split('\n').collect();
    if lines.last() == Some(&"") {
        lines.pop();
    } else {
        scan.torn_tail = true;
        lines.pop();
    }
    for line in lines {
        if !canonical_record_line(line) {
            return Err(commit_state_unknown(
                "external log record is not a complete canonical record",
            ));
        }
        let Some(event_id) = parse_field(line, "event_id") else {
            return Err(commit_state_unknown("external log record has no event id"));
        };
        if !canonical_hex64(event_id) {
            return Err(commit_state_unknown(
                "external log record has a malformed event id",
            ));
        }
        let Some(token) = parse_field(line, "token").and_then(parse_hex_32_strict) else {
            return Err(commit_state_unknown(
                "external log record has a malformed token",
            ));
        };
        let Some(status) = parse_field(line, "terminal_status").and_then(parse_terminal_status)
        else {
            return Err(commit_state_unknown(
                "external log record has an unknown terminal status",
            ));
        };
        let Some(terminal_sha256) =
            parse_field(line, "terminal_sha256").and_then(parse_hex_32_strict)
        else {
            return Err(commit_state_unknown(
                "external log record has a malformed terminal digest",
            ));
        };
        let Some(receipt_sha256) =
            parse_field(line, "receipt_sha256").and_then(parse_hex_32_strict)
        else {
            return Err(commit_state_unknown(
                "external log record has a malformed receipt digest",
            ));
        };
        let Some(ledger_sha256) = parse_field(line, "ledger_sha256").and_then(parse_hex_32_strict)
        else {
            return Err(commit_state_unknown(
                "external log record has a malformed ledger digest",
            ));
        };
        let record = ExternalRecord {
            token: AdmissionToken::new(token),
            terminal_status: status,
            terminal_sha256,
            receipt_sha256,
            ledger_sha256,
        };
        if record.event_id() != event_id {
            return Err(commit_state_unknown(
                "external log event id does not match its record",
            ));
        }
        if let Some(previous) = scan.records.get(event_id) {
            if previous != &record {
                scan.duplicate_conflict = true;
            }
        }
        scan.records.entry(event_id.to_owned()).or_insert(record);
        scan.event_ids.insert(event_id.to_owned());
    }
    Ok(scan)
}

/// Project a verified terminal commit into the external log.
///
/// This is the only public projection entry point: the record is derived from
/// committed evidence (claim + marker bound to receipt/ledger), never from a
/// caller-supplied record.
pub fn project_verified_commit(
    root: &EvidenceRoot,
    token: AdmissionToken,
) -> (ExternalLogStatus, Option<SearchError>) {
    match project_token(root, token) {
        Ok(outcome) => (outcome.status, outcome.error),
        Err(error) => (ExternalLogStatus::Deferred, Some(error)),
    }
}

/// Outcome of validating and projecting one token.
struct ProjectionOutcome {
    committed: bool,
    status: ExternalLogStatus,
    error: Option<SearchError>,
}

/// Validate one token's evidence and project it inside the token lock.
///
/// The lock order is fixed: token lock, then log lock. Unit 07 commits under the
/// same token lock, so projection never re-acquires it and cannot self-defer.
fn project_token(
    root: &EvidenceRoot,
    token: AdmissionToken,
) -> Result<ProjectionOutcome, SearchError> {
    let _lock = match root.try_lock(token)? {
        Some(lock) => lock,
        None => {
            return Ok(ProjectionOutcome {
                committed: false,
                status: ExternalLogStatus::Deferred,
                error: Some(SearchError::new(
                    SearchErrorCode::InvalidConfiguration,
                    "external log projection deferred; the evidence lock is held",
                )),
            })
        }
    };
    let state = read_stored_evidence(root, token, None)?;
    if state != StoredEvidenceState::Committed {
        return Ok(ProjectionOutcome {
            committed: false,
            status: ExternalLogStatus::Deferred,
            error: Some(commit_state_unknown(
                "external log projection requires committed evidence",
            )),
        });
    }
    let marker = match read_terminal_marker(root, token)? {
        Some(bytes) => bytes,
        None => {
            return Ok(ProjectionOutcome {
                committed: true,
                status: ExternalLogStatus::Deferred,
                error: Some(commit_state_unknown(
                    "external log projection requires a terminal marker",
                )),
            })
        }
    };
    let Some(snapshot) = marker_snapshot(&marker) else {
        return Ok(ProjectionOutcome {
            committed: true,
            status: ExternalLogStatus::Deferred,
            error: Some(commit_state_unknown(
                "external log projection requires a canonical terminal marker",
            )),
        });
    };
    if snapshot.token != token {
        return Ok(ProjectionOutcome {
            committed: true,
            status: ExternalLogStatus::Deferred,
            error: Some(commit_state_unknown(
                "terminal marker names a different token",
            )),
        });
    }
    let (status, error) = append_under_token_lock(root, &ExternalRecord::from_snapshot(snapshot));
    Ok(ProjectionOutcome {
        committed: true,
        status,
        error,
    })
}

/// Append one event while the caller holds the token lock.
///
/// Private: only `project_token` reaches this low-level append. The log lock
/// serializes writers from different tokens so rows never interleave.
fn append_under_token_lock(
    root: &EvidenceRoot,
    record: &ExternalRecord,
) -> (ExternalLogStatus, Option<SearchError>) {
    let _log_lock = match root.try_log_lock() {
        Ok(Some(lock)) => lock,
        Ok(None) => {
            return (
                ExternalLogStatus::Deferred,
                Some(SearchError::new(
                    SearchErrorCode::InvalidConfiguration,
                    "external log append deferred; the log lock is held",
                )),
            )
        }
        Err(error) => return (ExternalLogStatus::Deferred, Some(error)),
    };
    let scan = match scan_external_log(root) {
        Ok(scan) => scan,
        Err(error) => return (ExternalLogStatus::Deferred, Some(error)),
    };
    if scan.torn_tail {
        return (
            ExternalLogStatus::Deferred,
            Some(commit_state_unknown(
                "external log ends with a torn record; it is never rewritten",
            )),
        );
    }
    if scan.duplicate_conflict {
        return (
            ExternalLogStatus::Deferred,
            Some(commit_state_unknown(
                "external log holds conflicting duplicate event ids",
            )),
        );
    }
    let event_id = record.event_id();
    if let Some(existing) = scan.records.get(&event_id) {
        if existing == record {
            return (ExternalLogStatus::AlreadyPresent, None);
        }
        return (
            ExternalLogStatus::Deferred,
            Some(commit_state_unknown(
                "external event already exists with a different payload",
            )),
        );
    }
    match append_log_line(root, &format!("{}\n", record.render())) {
        Ok(()) => (ExternalLogStatus::Appended, None),
        Err(error) => (ExternalLogStatus::Deferred, Some(error)),
    }
}

/// Append one canonical line; the evidence root is crate-private.
fn append_log_line(root: &EvidenceRoot, text: &str) -> Result<(), SearchError> {
    let path = root.root_path().join(EXTERNAL_LOG_FILE);
    let mut file = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(&path)
        .map_err(|_| io_error("external log cannot be opened for append"))?;
    std::io::Write::write_all(&mut file, text.as_bytes())
        .map_err(|_| io_error("external log record cannot be written"))?;
    file.sync_all()
        .map_err(|_| io_error("external log record cannot be synchronized"))
}

/// Reconcile every completed marker into the external log.
pub fn reconcile_external_log(
    root: &EvidenceRoot,
) -> Result<SelectionExternalLogReconcileReport, SearchError> {
    let runs = root.runs_directory();
    let mut report = SelectionExternalLogReconcileReport::default();
    let entries = match std::fs::read_dir(&runs) {
        Ok(entries) => entries,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(report),
        Err(_) => return Err(io_error("selection evidence runs directory cannot be read")),
    };
    for entry in entries {
        let entry =
            entry.map_err(|_| io_error("selection evidence runs directory cannot be read"))?;
        let path = entry.path();
        if !path.is_dir() || path.file_name().and_then(std::ffi::OsStr::to_str) == Some("locks") {
            continue;
        }
        let Some(bytes) = read_optional(&path.join("terminal-commit.json"))? else {
            continue;
        };
        let Some(snapshot) = marker_snapshot(&bytes) else {
            // A marker that cannot be parsed is reported, not silently skipped.
            report.deferred += 1;
            continue;
        };
        // A valid marker copied into another run directory must not become a
        // completion event for that directory's token.
        if path != root.run_directory(snapshot.token) {
            report.deferred += 1;
            continue;
        }
        // Projection validates the evidence and writes under the token lock;
        // inconsistent or unreadable stores are reported and left byte-identical.
        let outcome = project_token(root, snapshot.token)?;
        if outcome.committed {
            report.examined += 1;
        }
        match outcome.status {
            ExternalLogStatus::Appended => report.appended += 1,
            ExternalLogStatus::AlreadyPresent => report.already_present += 1,
            ExternalLogStatus::Deferred | ExternalLogStatus::NotAttempted => {
                report.deferred += 1;
            }
        }
        let _ = outcome.error;
    }
    Ok(report)
}

/// True when `line` is exactly the canonical external-event record.
///
/// The scanner must not accept a row just because it still carries an event id:
/// a lost closing brace or a truncated field leaves a line that JSONL consumers
/// cannot read, and treating it as present would report a completion that no
/// reader can observe.
#[must_use]
fn canonical_record_line(line: &str) -> bool {
    let Some(rest) = line.strip_prefix("{\"schema_id\":\"") else {
        return false;
    };
    let Some(rest) = rest.strip_prefix(EXTERNAL_EVENT_SCHEMA_ID) else {
        return false;
    };
    let Some(rest) = rest.strip_prefix("\",\"event_id\":\"") else {
        return false;
    };
    let Some((event_id, rest)) = take_quoted(rest) else {
        return false;
    };
    let Some(rest) = rest.strip_prefix(",\"token\":\"") else {
        return false;
    };
    let Some((token, rest)) = take_quoted(rest) else {
        return false;
    };
    let Some(rest) = rest.strip_prefix(",\"terminal_status\":\"") else {
        return false;
    };
    let Some((status, rest)) = take_quoted(rest) else {
        return false;
    };
    let Some(rest) = rest.strip_prefix(",\"terminal_sha256\":\"") else {
        return false;
    };
    let Some((terminal_sha256, rest)) = take_quoted(rest) else {
        return false;
    };
    let Some(rest) = rest.strip_prefix(",\"receipt_sha256\":\"") else {
        return false;
    };
    let Some((receipt_sha256, rest)) = take_quoted(rest) else {
        return false;
    };
    let Some(rest) = rest.strip_prefix(",\"ledger_sha256\":\"") else {
        return false;
    };
    let Some((ledger_sha256, rest)) = take_quoted(rest) else {
        return false;
    };
    rest == "}"
        && event_id.len() == 64
        && token.len() == 64
        && !status.is_empty()
        && terminal_sha256.len() == 64
        && receipt_sha256.len() == 64
        && ledger_sha256.len() == 64
}

/// Read one JSON string value; canonical records never need escapes.
fn take_quoted(text: &str) -> Option<(&str, &str)> {
    let end = text.find('"')?;
    let value = text.get(..end)?;
    if value.contains('\\') || value.chars().any(|c| c.is_control()) {
        return None;
    }
    let rest = text.get(end + 1..)?;
    Some((value, rest))
}

fn parse_field<'a>(line: &'a str, key: &str) -> Option<&'a str> {
    let needle = format!("\"{key}\":\"");
    let start = line.find(&needle)? + needle.len();
    let rest = &line[start..];
    let end = rest.find('"')?;
    Some(&rest[..end])
}

/// True for exactly 64 lowercase hex digits.
fn canonical_hex64(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
}

/// Parse a digest only when its text is canonical lowercase hex.
fn parse_hex_32_strict(value: &str) -> Option<[u8; 32]> {
    if !canonical_hex64(value) {
        return None;
    }
    parse_hex_32(value)
}

/// Map the stored status text back to the terminal status.
fn parse_terminal_status(value: &str) -> Option<TerminalStatus> {
    match value {
        "SUCCESS" => Some(TerminalStatus::Success),
        "FAILURE" => Some(TerminalStatus::Failure),
        "ABORTED" => Some(TerminalStatus::Aborted),
        "CONTRACT_VIOLATION" => Some(TerminalStatus::ContractViolation),
        _ => None,
    }
}

fn parse_hex_32(value: &str) -> Option<[u8; 32]> {
    if value.len() != 64 {
        return None;
    }
    let mut bytes = [0u8; 32];
    for (index, slot) in bytes.iter_mut().enumerate() {
        *slot = u8::from_str_radix(value.get(index * 2..index * 2 + 2)?, 16).ok()?;
    }
    Some(bytes)
}

fn hex(bytes: &[u8]) -> String {
    let mut text = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        use std::fmt::Write as _;
        let _ = write!(text, "{byte:02x}");
    }
    text
}

fn io_error(detail: &'static str) -> SearchError {
    SearchError::io(SearchErrorCode::Evaluator, detail)
}

fn commit_state_unknown(detail: &'static str) -> SearchError {
    SearchError::new(SearchErrorCode::InternalInvariant, detail)
}
