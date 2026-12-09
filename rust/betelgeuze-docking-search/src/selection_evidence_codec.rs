//! Semantic binding layer for the unit 07 selection run.
//!
//! Structural binding (claim bytes, marker schema, stored-file digests) stays in
//! `selection_evidence`; this module adds canonical decoding and the B1–B9
//! semantic checks that tie a committed marker to the run that produced it.
//! Both layers must pass before evidence counts as persisted.

use crate::selection_evidence::marker_snapshot;
use crate::sha256::Sha256;
use std::fmt;

/// Canonical schema id for the run envelope document.
pub const RUN_ENVELOPE_SCHEMA_ID: &str = "o24.engine_v2.selection_run_envelope/1.0.0";
/// Canonical schema id for the approval document.
pub const SELECTION_APPROVAL_SCHEMA_ID: &str = "o24.engine_v2.selection_approval/1.0.0";
/// Framing domain for `envelope_sha256`.
pub const RUN_ENVELOPE_DOMAIN: &str = "o24.engine_v2.selection_run_envelope.v1";
/// Framing domain for `approval_sha256`.
pub const SELECTION_APPROVAL_DOMAIN: &str = "o24.engine_v2.selection_approval.v1";
/// Domain for the composed run identity digest.
pub const RUN_IDENTITY_DOMAIN: &str = "o24.engine_v2.run_identity.v1.0.0";

/// Codec failure, split so callers can keep validation and I/O apart.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CodecError {
    /// The bytes are not the exact canonical document the contract requires.
    Malformed(&'static str),
    /// The bytes decode, but the semantic binding does not hold.
    Mismatch(&'static str),
}

impl fmt::Display for CodecError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Malformed(reason) => write!(f, "evidence codec malformed: {reason}"),
            Self::Mismatch(reason) => write!(f, "evidence codec mismatch: {reason}"),
        }
    }
}

impl std::error::Error for CodecError {}

/// Envelope declaring the immutable inputs of one run.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct RunEnvelope {
    run_id: String,
    token: [u8; 32],
    input_sha256: [u8; 32],
    config_sha256: [u8; 32],
    evaluator_id: String,
    evaluator_config_sha256: [u8; 32],
    envelope_created_at: String,
}

impl RunEnvelope {
    /// Build an envelope; the token is the admission token it authorises.
    pub fn new(
        run_id: impl Into<String>,
        token: [u8; 32],
        input_sha256: [u8; 32],
        config_sha256: [u8; 32],
        evaluator_id: impl Into<String>,
        evaluator_config_sha256: [u8; 32],
        envelope_created_at: impl Into<String>,
    ) -> Result<Self, CodecError> {
        let envelope = Self {
            run_id: run_id.into(),
            token,
            input_sha256,
            config_sha256,
            evaluator_id: evaluator_id.into(),
            evaluator_config_sha256,
            envelope_created_at: envelope_created_at.into(),
        };
        envelope.validate()?;
        Ok(envelope)
    }

    /// Canonical document bytes.
    #[must_use]
    pub fn render(&self) -> String {
        format!(
            "{{\"schema_id\":\"{RUN_ENVELOPE_SCHEMA_ID}\",\"run_id\":\"{}\",\"token\":\"{}\",\"input_sha256\":\"{}\",\"config_sha256\":\"{}\",\"evaluator_id\":\"{}\",\"evaluator_config_sha256\":\"{}\",\"envelope_created_at\":\"{}\"}}\n",
            self.run_id,
            hex(&self.token),
            hex(&self.input_sha256),
            hex(&self.config_sha256),
            self.evaluator_id,
            hex(&self.evaluator_config_sha256),
            self.envelope_created_at,
        )
    }

    /// Framed digest used by the approval document and the run identity.
    #[must_use]
    pub fn envelope_sha256(&self) -> [u8; 32] {
        framed_digest(RUN_ENVELOPE_DOMAIN, self.render().as_bytes())
    }

    fn validate(&self) -> Result<(), CodecError> {
        validate_run_id(&self.run_id)?;
        validate_evaluator_id(&self.evaluator_id)?;
        validate_timestamp(&self.envelope_created_at)
    }

    /// Parse a stored envelope; only the exact canonical document is accepted.
    pub fn parse(bytes: &[u8]) -> Result<Self, CodecError> {
        let text = std::str::from_utf8(bytes).map_err(|_| CodecError::Malformed("not utf-8"))?;
        let fields = parse_object(
            text,
            &[
                "schema_id",
                "run_id",
                "token",
                "input_sha256",
                "config_sha256",
                "evaluator_id",
                "evaluator_config_sha256",
                "envelope_created_at",
            ],
        )?;
        if fields[0] != Some(RUN_ENVELOPE_SCHEMA_ID) {
            return Err(CodecError::Mismatch("envelope schema id"));
        }
        let envelope = Self {
            run_id: fields[1]
                .ok_or(CodecError::Malformed("envelope run id"))?
                .to_owned(),
            token: parse_hex_32(fields[2].ok_or(CodecError::Malformed("envelope token"))?)?,
            input_sha256: parse_hex_32(
                fields[3].ok_or(CodecError::Malformed("envelope input digest"))?,
            )?,
            config_sha256: parse_hex_32(
                fields[4].ok_or(CodecError::Malformed("envelope config digest"))?,
            )?,
            evaluator_id: fields[5]
                .ok_or(CodecError::Malformed("envelope evaluator id"))?
                .to_owned(),
            evaluator_config_sha256: parse_hex_32(
                fields[6].ok_or(CodecError::Malformed("envelope evaluator config"))?,
            )?,
            envelope_created_at: fields[7]
                .ok_or(CodecError::Malformed("envelope created at"))?
                .to_owned(),
        };
        envelope.validate()?;
        if envelope.render().as_bytes() != bytes {
            return Err(CodecError::Mismatch("envelope is not canonical"));
        }
        Ok(envelope)
    }

    /// Run id of this envelope.
    #[must_use]
    pub fn run_id(&self) -> &str {
        &self.run_id
    }

    /// Admission token this envelope authorises.
    #[must_use]
    pub fn token(&self) -> [u8; 32] {
        self.token
    }

    /// Digest of the immutable input.
    #[must_use]
    pub fn input_sha256(&self) -> [u8; 32] {
        self.input_sha256
    }

    /// Digest of the immutable configuration.
    #[must_use]
    pub fn config_sha256(&self) -> [u8; 32] {
        self.config_sha256
    }

    /// Evaluator identity.
    #[must_use]
    pub fn evaluator_id(&self) -> &str {
        &self.evaluator_id
    }

    /// Digest of the evaluator configuration.
    #[must_use]
    pub fn evaluator_config_sha256(&self) -> [u8; 32] {
        self.evaluator_config_sha256
    }
}

/// Approval binding an envelope to one authorised execution.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SelectionApproval {
    envelope_file_sha256: [u8; 32],
    envelope_sha256: [u8; 32],
    approval_id: String,
    approved_at: String,
    authority: String,
}

impl SelectionApproval {
    /// Build an approval for `envelope` as delivered in `envelope_bytes`.
    pub fn new(
        envelope: &RunEnvelope,
        envelope_bytes: &[u8],
        approval_id: impl Into<String>,
        approved_at: impl Into<String>,
        authority: impl Into<String>,
    ) -> Result<Self, CodecError> {
        let approval = Self {
            envelope_file_sha256: sha256_plain(envelope_bytes),
            envelope_sha256: envelope.envelope_sha256(),
            approval_id: approval_id.into(),
            approved_at: approved_at.into(),
            authority: authority.into(),
        };
        approval.validate()?;
        Ok(approval)
    }

    /// Canonical document bytes.
    #[must_use]
    pub fn render(&self) -> String {
        format!(
            "{{\"schema_id\":\"{SELECTION_APPROVAL_SCHEMA_ID}\",\"envelope_file_sha256\":\"{}\",\"envelope_sha256\":\"{}\",\"approval_id\":\"{}\",\"approved_at\":\"{}\",\"authority\":\"{}\"}}\n",
            hex(&self.envelope_file_sha256),
            hex(&self.envelope_sha256),
            self.approval_id,
            self.approved_at,
            self.authority,
        )
    }

    /// Framed digest stored in the claim as `approval_sha256`.
    #[must_use]
    pub fn approval_sha256(&self) -> [u8; 32] {
        framed_digest(SELECTION_APPROVAL_DOMAIN, self.render().as_bytes())
    }

    fn validate(&self) -> Result<(), CodecError> {
        validate_label("approval id", &self.approval_id)?;
        validate_label("approval authority", &self.authority)?;
        validate_timestamp(&self.approved_at)
    }

    /// Parse a stored approval; only the exact canonical document is accepted.
    pub fn parse(bytes: &[u8]) -> Result<Self, CodecError> {
        let text = std::str::from_utf8(bytes).map_err(|_| CodecError::Malformed("not utf-8"))?;
        let fields = parse_object(
            text,
            &[
                "schema_id",
                "envelope_file_sha256",
                "envelope_sha256",
                "approval_id",
                "approved_at",
                "authority",
            ],
        )?;
        if fields[0] != Some(SELECTION_APPROVAL_SCHEMA_ID) {
            return Err(CodecError::Mismatch("approval schema id"));
        }
        let approval = Self {
            envelope_file_sha256: parse_hex_32(
                fields[1].ok_or(CodecError::Malformed("approval envelope file digest"))?,
            )?,
            envelope_sha256: parse_hex_32(
                fields[2].ok_or(CodecError::Malformed("approval envelope digest"))?,
            )?,
            approval_id: fields[3]
                .ok_or(CodecError::Malformed("approval id"))?
                .to_owned(),
            approved_at: fields[4]
                .ok_or(CodecError::Malformed("approval time"))?
                .to_owned(),
            authority: fields[5]
                .ok_or(CodecError::Malformed("approval authority"))?
                .to_owned(),
        };
        approval.validate()?;
        if approval.render().as_bytes() != bytes {
            return Err(CodecError::Mismatch("approval is not canonical"));
        }
        Ok(approval)
    }

    /// Digest of the delivered envelope file bytes.
    #[must_use]
    pub fn envelope_file_sha256(&self) -> [u8; 32] {
        self.envelope_file_sha256
    }

    /// Framed digest of the canonical envelope.
    #[must_use]
    pub fn envelope_sha256(&self) -> [u8; 32] {
        self.envelope_sha256
    }

    /// Opaque approval identifier.
    #[must_use]
    pub fn approval_id(&self) -> &str {
        &self.approval_id
    }

    /// Opaque authority label; not proof of authority (trusted local caller).
    #[must_use]
    pub fn authority(&self) -> &str {
        &self.authority
    }
}

/// Composed identity of an authorised run.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct RunIdentity {
    /// Admission token.
    pub token: [u8; 32],
    /// `H(domain ‖ token ‖ envelope_sha256 ‖ approval_sha256)`.
    pub run_identity_sha256: [u8; 32],
}

impl RunIdentity {
    /// Compose the identity from the bound digests.
    #[must_use]
    pub fn compute(token: [u8; 32], envelope_sha256: [u8; 32], approval_sha256: [u8; 32]) -> Self {
        let mut hash = Sha256::new();
        hash.update(RUN_IDENTITY_DOMAIN.as_bytes());
        hash.update(&token);
        hash.update(&envelope_sha256);
        hash.update(&approval_sha256);
        Self {
            token,
            run_identity_sha256: hash.finalize(),
        }
    }

    /// Lowercase hex of the identity digest.
    #[must_use]
    pub fn hex(&self) -> String {
        hex(&self.run_identity_sha256)
    }
}

/// Bind a committed marker to its envelope, approval and stored documents.
///
/// B1/B5 marker token, B6/B7 stored receipt/ledger digests, B9 marker digest,
/// B2 approval digest, B3 envelope digests and B8 receipt/envelope semantics are
/// all required. A claim without an approval can never produce a run identity.
pub fn bind_commit(
    token: [u8; 32],
    claim_approval_sha256: Option<[u8; 32]>,
    approval: Option<&SelectionApproval>,
    envelope: Option<&RunEnvelope>,
    marker_bytes: &[u8],
    receipt_bytes: &[u8],
    ledger_bytes: &[u8],
) -> Result<RunIdentity, CodecError> {
    let marker = marker_snapshot(marker_bytes).ok_or(CodecError::Malformed(
        "marker is not a completed canonical marker",
    ))?;
    if marker.token.bytes() != token {
        return Err(CodecError::Mismatch("marker token"));
    }
    if sha256_plain(marker_bytes) != marker.terminal_sha256 {
        return Err(CodecError::Mismatch("marker digest"));
    }
    if sha256_plain(receipt_bytes) != marker.receipt_sha256 {
        return Err(CodecError::Mismatch("stored receipt digest"));
    }
    if sha256_plain(ledger_bytes) != marker.ledger_sha256 {
        return Err(CodecError::Mismatch("stored ledger digest"));
    }

    let (Some(claim_approval), Some(approval), Some(envelope)) =
        (claim_approval_sha256, approval, envelope)
    else {
        return Err(CodecError::Mismatch("approval binding unavailable"));
    };
    if approval.approval_sha256() != claim_approval {
        return Err(CodecError::Mismatch("approval digest"));
    }
    let envelope_bytes = envelope.render().into_bytes();
    if sha256_plain(&envelope_bytes) != approval.envelope_file_sha256 {
        return Err(CodecError::Mismatch("envelope file digest"));
    }
    if envelope.envelope_sha256() != approval.envelope_sha256 {
        return Err(CodecError::Mismatch("envelope digest"));
    }
    if envelope.token != token {
        return Err(CodecError::Mismatch("envelope token"));
    }
    bind_receipt_semantics(envelope, receipt_bytes)?;

    Ok(RunIdentity::compute(
        token,
        envelope.envelope_sha256(),
        claim_approval,
    ))
}

/// B8: the stored receipt repeats the envelope's immutable identities.
fn bind_receipt_semantics(envelope: &RunEnvelope, receipt_bytes: &[u8]) -> Result<(), CodecError> {
    let text = std::str::from_utf8(receipt_bytes)
        .map_err(|_| CodecError::Malformed("receipt not utf-8"))?;
    let fields = parse_object(
        text,
        &[
            "schema_id",
            "evaluator_id",
            "evaluator_config_sha256",
            "input_sha256",
            "config_sha256",
        ],
    )?;
    if fields[1] != Some(envelope.evaluator_id()) {
        return Err(CodecError::Mismatch("receipt evaluator id"));
    }
    if parse_hex_32(fields[2].ok_or(CodecError::Malformed("receipt evaluator config"))?)?
        != envelope.evaluator_config_sha256()
    {
        return Err(CodecError::Mismatch("receipt evaluator config"));
    }
    if parse_hex_32(fields[3].ok_or(CodecError::Malformed("receipt input digest"))?)?
        != envelope.input_sha256()
    {
        return Err(CodecError::Mismatch("receipt input digest"));
    }
    if parse_hex_32(fields[4].ok_or(CodecError::Malformed("receipt config digest"))?)?
        != envelope.config_sha256()
    {
        return Err(CodecError::Mismatch("receipt config digest"));
    }
    Ok(())
}

/// Parse an exact canonical `{ "key": value, ... }\n` object with a fixed key order.
fn parse_object<'a>(text: &'a str, keys: &[&str]) -> Result<Vec<Option<&'a str>>, CodecError> {
    let rest = text
        .strip_prefix('{')
        .ok_or(CodecError::Malformed("object must start with a brace"))?;
    let mut rest = rest;
    let mut values = Vec::with_capacity(keys.len());
    for (index, key) in keys.iter().enumerate() {
        let expected = format!("\"{key}\":");
        let tail = rest
            .strip_prefix(&expected)
            .ok_or(CodecError::Malformed("object keys are not canonical"))?;
        let (value, tail) = if let Some(tail) = tail.strip_prefix("null") {
            (None, tail)
        } else {
            let tail = tail
                .strip_prefix('"')
                .ok_or(CodecError::Malformed("object value is not text"))?;
            let (value, tail) = take_quoted(tail)?;
            (Some(value), tail)
        };
        values.push(value);
        rest = if index + 1 == keys.len() {
            tail.strip_prefix("}\n")
                .ok_or(CodecError::Malformed("object must end with a newline"))?
        } else {
            tail.strip_prefix(',')
                .ok_or(CodecError::Malformed("object separator"))?
        };
    }
    if !rest.is_empty() {
        return Err(CodecError::Malformed("trailing bytes after object"));
    }
    Ok(values)
}

fn take_quoted(text: &str) -> Result<(&str, &str), CodecError> {
    for (index, byte) in text.bytes().enumerate() {
        match byte {
            b'"' => return Ok((&text[..index], &text[index + 1..])),
            b'\\' | b'\n' | b'\r' | b'\t' => {
                return Err(CodecError::Malformed("quoted value contains an escape"))
            }
            _ if byte.is_ascii_control() => {
                return Err(CodecError::Malformed(
                    "quoted value contains a control byte",
                ))
            }
            _ => {}
        }
    }
    Err(CodecError::Malformed("unterminated quoted value"))
}

fn validate_run_id(value: &str) -> Result<(), CodecError> {
    if value.is_empty() || value.len() > 64 {
        return Err(CodecError::Malformed("run id length"));
    }
    if value.contains('/') || value.contains("..") {
        return Err(CodecError::Malformed("run id path characters"));
    }
    if !value
        .bytes()
        .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'.' | b'_' | b'-'))
    {
        return Err(CodecError::Malformed("run id characters"));
    }
    Ok(())
}

fn validate_label(kind: &'static str, value: &str) -> Result<(), CodecError> {
    if value.is_empty() || value.len() > 128 {
        return Err(CodecError::Malformed(kind));
    }
    if !value
        .bytes()
        .all(|byte| byte.is_ascii_graphic() && byte != b'"' && byte != b'\\' && byte != b'\'')
    {
        return Err(CodecError::Malformed(kind));
    }
    Ok(())
}

fn validate_evaluator_id(value: &str) -> Result<(), CodecError> {
    validate_label("evaluator id", value)
}

fn validate_timestamp(value: &str) -> Result<(), CodecError> {
    let bytes = value.as_bytes();
    if bytes.len() < 20
        || bytes[4] != b'-'
        || bytes[7] != b'-'
        || bytes[10] != b'T'
        || bytes[13] != b':'
        || bytes[16] != b':'
    {
        return Err(CodecError::Malformed("timestamp layout"));
    }
    let digits = |range: std::ops::Range<usize>| bytes[range].iter().all(u8::is_ascii_digit);
    if !(digits(0..4)
        && digits(5..7)
        && digits(8..10)
        && digits(11..13)
        && digits(14..16)
        && digits(17..19))
    {
        return Err(CodecError::Malformed("timestamp digits"));
    }
    let tail = &value[19..];
    let valid_tail = tail == "Z"
        || (tail.len() == 5
            && matches!(tail.as_bytes()[0], b'+' | b'-')
            && digits(20..22)
            && tail.as_bytes()[3] == b':'
            && digits(23..25));
    if !valid_tail {
        return Err(CodecError::Malformed("timestamp zone"));
    }
    Ok(())
}

fn hex(bytes: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push(DIGITS[(byte >> 4) as usize] as char);
        out.push(DIGITS[(byte & 0x0f) as usize] as char);
    }
    out
}

fn parse_hex_32(value: &str) -> Result<[u8; 32], CodecError> {
    let bytes = value.as_bytes();
    if bytes.len() != 64 {
        return Err(CodecError::Malformed("digest length"));
    }
    let mut out = [0u8; 32];
    for (index, pair) in bytes.chunks_exact(2).enumerate() {
        out[index] = (hex_digit(pair[0])? << 4) | hex_digit(pair[1])?;
    }
    Ok(out)
}

fn hex_digit(byte: u8) -> Result<u8, CodecError> {
    match byte {
        b'0'..=b'9' => Ok(byte - b'0'),
        b'a'..=b'f' => Ok(byte - b'a' + 10),
        _ => Err(CodecError::Malformed("digest hex")),
    }
}

/// Plain SHA-256 (file digest).
fn sha256_plain(bytes: &[u8]) -> [u8; 32] {
    let mut hash = Sha256::new();
    hash.update(bytes);
    hash.finalize()
}

/// Framed digest: `H(domain ‖ 0x00 ‖ u64_be(len) ‖ payload)`.
fn framed_digest(domain: &str, payload: &[u8]) -> [u8; 32] {
    let mut hash = Sha256::new();
    hash.update(domain.as_bytes());
    hash.update(&[0]);
    hash.update(&(payload.len() as u64).to_be_bytes());
    hash.update(payload);
    hash.finalize()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::selection_admission::AdmissionToken;
    use crate::selection_evidence::{TerminalMarker, TerminalStatus};

    fn token() -> [u8; 32] {
        [0xE7; 32]
    }

    fn envelope_for(run: &str) -> RunEnvelope {
        RunEnvelope::new(
            run,
            token(),
            [0x11; 32],
            [0x22; 32],
            "fixture-evaluator",
            [0x33; 32],
            "2026-12-09T00:00:00Z",
        )
        .expect("envelope")
    }

    fn receipt_for(envelope: &RunEnvelope) -> Vec<u8> {
        format!(
            "{{\"schema_id\":\"o24.engine_v2.receipt/1.0.0\",\"evaluator_id\":\"{}\",\"evaluator_config_sha256\":\"{}\",\"input_sha256\":\"{}\",\"config_sha256\":\"{}\"}}\n",
            envelope.evaluator_id(),
            hex(&envelope.evaluator_config_sha256()),
            hex(&envelope.input_sha256()),
            hex(&envelope.config_sha256()),
        )
        .into_bytes()
    }

    fn marker_for(token_bytes: [u8; 32], receipt: &[u8], ledger: &[u8]) -> Vec<u8> {
        TerminalMarker::new(
            AdmissionToken::new(token_bytes),
            TerminalStatus::Success,
            sha256_plain(receipt),
            sha256_plain(ledger),
        )
        .render()
        .into_bytes()
    }

    fn approval_for(envelope: &RunEnvelope) -> SelectionApproval {
        SelectionApproval::new(
            envelope,
            envelope.render().as_bytes(),
            "approval-1",
            "2026-12-09T00:00:01Z",
            "trusted-local-caller",
        )
        .expect("approval")
    }

    fn ledger() -> Vec<u8> {
        b"ledger\n".to_vec()
    }

    fn bind(
        envelope: &RunEnvelope,
        approval: &SelectionApproval,
        marker: &[u8],
        receipt: &[u8],
        ledger: &[u8],
    ) -> Result<RunIdentity, CodecError> {
        bind_commit(
            token(),
            Some(approval.approval_sha256()),
            Some(approval),
            Some(envelope),
            marker,
            receipt,
            ledger,
        )
    }

    #[test]
    fn envelope_round_trip_and_distinct_digests() {
        let envelope = envelope_for("run.1");
        let parsed = RunEnvelope::parse(envelope.render().as_bytes()).expect("parse");
        assert_eq!(parsed, envelope);
        assert_eq!(parsed.render(), envelope.render());
        let file = sha256_plain(envelope.render().as_bytes());
        assert_ne!(file, envelope.envelope_sha256());
    }

    #[test]
    fn envelope_parse_rejects_uppercase_hex() {
        let text = envelope_for("run.1")
            .render()
            .replace(&hex(&token()), &hex(&token()).to_uppercase());
        assert!(RunEnvelope::parse(text.as_bytes()).is_err());
    }

    #[test]
    fn envelope_parse_rejects_crlf_and_trailing_bytes() {
        let text = envelope_for("run.1").render();
        assert!(RunEnvelope::parse(text.replace('\n', "\r\n").as_bytes()).is_err());
        assert!(RunEnvelope::parse(format!("{text}x").as_bytes()).is_err());
        assert!(RunEnvelope::parse(text.trim_end_matches('\n').as_bytes()).is_err());
    }

    #[test]
    fn approval_round_trip() {
        let envelope = envelope_for("run.1");
        let approval = approval_for(&envelope);
        let parsed = SelectionApproval::parse(approval.render().as_bytes()).expect("parse");
        assert_eq!(parsed, approval);
        assert_eq!(parsed.approval_sha256(), approval.approval_sha256());
    }

    #[test]
    fn run_id_validation_rejects_separators_and_parents() {
        let build = |run: &str| {
            RunEnvelope::new(
                run,
                token(),
                [0x11; 32],
                [0x22; 32],
                "e",
                [0x33; 32],
                "2026-12-09T00:00:00Z",
            )
        };
        assert!(build("run.1").is_ok());
        assert!(build("run/1").is_err());
        assert!(build("../run").is_err());
        assert!(build("").is_err());
        assert!(build(&"a".repeat(65)).is_err());
    }

    #[test]
    fn bind_commit_accepts_a_coherent_commit_with_a_stable_run_identity() {
        let envelope = envelope_for("run.1");
        let approval = approval_for(&envelope);
        let receipt = receipt_for(&envelope);
        let ledger = ledger();
        let marker = marker_for(token(), &receipt, &ledger);
        let first = bind(&envelope, &approval, &marker, &receipt, &ledger).expect("bound");
        let second = bind(&envelope, &approval, &marker, &receipt, &ledger).expect("bound");
        assert_eq!(first, second);
        assert_eq!(first.hex(), second.hex());
    }

    #[test]
    fn bind_commit_requires_the_claim_approval_binding() {
        let envelope = envelope_for("run.1");
        let approval = approval_for(&envelope);
        let receipt = receipt_for(&envelope);
        let ledger = ledger();
        let marker = marker_for(token(), &receipt, &ledger);
        let result = bind_commit(
            token(),
            None,
            Some(&approval),
            Some(&envelope),
            &marker,
            &receipt,
            &ledger,
        );
        assert!(result.is_err());
    }

    #[test]
    fn bind_commit_detects_receipt_substitution() {
        let envelope = envelope_for("run.1");
        let approval = approval_for(&envelope);
        let receipt = receipt_for(&envelope);
        let ledger = ledger();
        let marker = marker_for(token(), &receipt, &ledger);
        let other = b"other receipt\n".to_vec();
        assert!(bind(&envelope, &approval, &marker, &other, &ledger).is_err());
    }

    #[test]
    fn bind_commit_detects_ledger_substitution() {
        let envelope = envelope_for("run.1");
        let approval = approval_for(&envelope);
        let receipt = receipt_for(&envelope);
        let ledger = ledger();
        let marker = marker_for(token(), &receipt, &ledger);
        assert!(bind(&envelope, &approval, &marker, &receipt, b"other ledger\n").is_err());
    }

    #[test]
    fn bind_commit_detects_marker_token_mismatch() {
        let envelope = envelope_for("run.1");
        let approval = approval_for(&envelope);
        let receipt = receipt_for(&envelope);
        let ledger = ledger();
        let marker = marker_for([0xE8; 32], &receipt, &ledger);
        assert!(bind(&envelope, &approval, &marker, &receipt, &ledger).is_err());
    }

    #[test]
    fn bind_commit_detects_envelope_file_digest_mismatch() {
        let envelope = envelope_for("run.1");
        let other = envelope_for("run.2");
        let approval = approval_for(&other);
        let receipt = receipt_for(&envelope);
        let ledger = ledger();
        let marker = marker_for(token(), &receipt, &ledger);
        assert!(bind(&envelope, &approval, &marker, &receipt, &ledger).is_err());
    }

    #[test]
    fn bind_commit_detects_approval_digest_mismatch() {
        let envelope = envelope_for("run.1");
        let approval = approval_for(&envelope);
        let receipt = receipt_for(&envelope);
        let ledger = ledger();
        let marker = marker_for(token(), &receipt, &ledger);
        let result = bind_commit(
            token(),
            Some([0x00; 32]),
            Some(&approval),
            Some(&envelope),
            &marker,
            &receipt,
            &ledger,
        );
        assert!(result.is_err());
    }

    #[test]
    fn bind_commit_detects_receipt_envelope_semantic_mismatch() {
        let envelope = envelope_for("run.1");
        let approval = approval_for(&envelope);
        let ledger = ledger();
        let mismatched_receipt = String::from_utf8(receipt_for(&envelope))
            .expect("utf8")
            .replace(&hex(&envelope.input_sha256()), &hex(&[0x44; 32]))
            .into_bytes();
        let marker = marker_for(token(), &mismatched_receipt, &ledger);
        assert!(bind(&envelope, &approval, &marker, &mismatched_receipt, &ledger).is_err());
    }

    #[test]
    fn bind_commit_rejects_non_canonical_marker() {
        let envelope = envelope_for("run.1");
        let approval = approval_for(&envelope);
        let receipt = receipt_for(&envelope);
        let ledger = ledger();
        let marker = marker_for(token(), &receipt, &ledger);
        let broken = String::from_utf8(marker.clone())
            .expect("utf8")
            .replace('\n', "");
        assert!(bind(&envelope, &approval, broken.as_bytes(), &receipt, &ledger).is_err());
    }
}
