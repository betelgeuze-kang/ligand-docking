//! Admission lifecycle for durable selection evidence.
//!
//! This is the engine-side contract slice of O24's admission state machine: an
//! admission object owns one token, approving authority is caller-supplied, and
//! the entry decision depends only on what evidence already exists for the
//! token. The decision is pure here; reading or writing evidence belongs to the
//! evidence unit that will sit on top of it.

/// An admission token: the durable identity of one selection attempt.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct AdmissionToken([u8; 32]);

impl AdmissionToken {
    #[must_use]
    pub const fn new(bytes: [u8; 32]) -> Self {
        Self(bytes)
    }

    #[must_use]
    pub const fn bytes(&self) -> [u8; 32] {
        self.0
    }
}

/// A caller-owned admission. Consuming it records that this call admitted work.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SelectionAdmission {
    token: AdmissionToken,
    approval_sha256: Option<[u8; 32]>,
    consumed: bool,
}

impl SelectionAdmission {
    /// An admission without approving authority.
    #[must_use]
    pub const fn new(token: AdmissionToken) -> Self {
        Self {
            token,
            approval_sha256: None,
            consumed: false,
        }
    }

    /// An admission backed by an approving authority digest.
    #[must_use]
    pub const fn new_with_approval(token: AdmissionToken, approval_sha256: [u8; 32]) -> Self {
        Self {
            token,
            approval_sha256: Some(approval_sha256),
            consumed: false,
        }
    }

    #[must_use]
    pub const fn token(&self) -> AdmissionToken {
        self.token
    }

    #[must_use]
    pub const fn approval_sha256(&self) -> Option<[u8; 32]> {
        self.approval_sha256
    }

    /// Mark the admission consumed. Returns true when this call consumed it.
    pub fn consume(&mut self) -> bool {
        let newly = !self.consumed;
        self.consumed = true;
        newly
    }

    #[must_use]
    pub const fn is_consumed(&self) -> bool {
        self.consumed
    }
}

/// What durable evidence already exists for the admission token.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum StoredTokenEvidence {
    /// No marker, claim, journal, or receipt.
    Absent,
    /// A verified terminal marker exists for the token.
    Committed,
    /// Incomplete evidence exists. `claim_verified` reports whether the claim
    /// file parsed and matched the admission's approval digest.
    Incomplete { claim_verified: bool },
    /// The store or a record could not be read unambiguously.
    Unreadable,
}

/// The entry decision for one admission.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum AdmissionDecision {
    /// No prior evidence and approving authority present: admit and consume.
    Ready,
    /// The token was already committed: replay the stored outcome.
    AlreadyCommitted,
    /// Incomplete evidence with a verified claim: burn it and recover.
    RecoveredIncomplete,
    /// Incomplete evidence without a verified claim and no approval: refuse.
    RecoveryRequired,
    /// No approving authority: refuse before touching evidence.
    ApprovalRequired,
    /// Evidence exists but cannot be judged: fail closed.
    CommitStateUnknown,
}

/// Decide how an admission enters the evidence store.
///
/// Decision order follows the O24 contract: committed evidence wins, then
/// unreadable evidence, then incomplete evidence (approval-gated), then the
/// approval requirement for an absent token.
#[must_use]
pub fn admission_decision(
    evidence: StoredTokenEvidence,
    admission: &SelectionAdmission,
) -> AdmissionDecision {
    match evidence {
        StoredTokenEvidence::Committed => AdmissionDecision::AlreadyCommitted,
        StoredTokenEvidence::Unreadable => AdmissionDecision::CommitStateUnknown,
        StoredTokenEvidence::Incomplete { claim_verified } => {
            if claim_verified {
                if admission.approval_sha256().is_some() {
                    AdmissionDecision::RecoveredIncomplete
                } else {
                    AdmissionDecision::RecoveryRequired
                }
            } else {
                AdmissionDecision::CommitStateUnknown
            }
        }
        StoredTokenEvidence::Absent => {
            if admission.approval_sha256().is_some() {
                AdmissionDecision::Ready
            } else {
                AdmissionDecision::ApprovalRequired
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::{
        admission_decision, AdmissionDecision, AdmissionToken, SelectionAdmission,
        StoredTokenEvidence,
    };

    fn token() -> AdmissionToken {
        AdmissionToken::new([0x5a; 32])
    }

    #[test]
    fn absent_token_with_approval_is_ready_and_consumes_once() {
        let mut admission = SelectionAdmission::new_with_approval(token(), [0x11; 32]);
        assert_eq!(
            admission_decision(StoredTokenEvidence::Absent, &admission),
            AdmissionDecision::Ready
        );
        assert!(!admission.is_consumed());
        assert!(admission.consume());
        assert!(admission.is_consumed());
        assert!(!admission.consume(), "re-consume is a no-op");
    }

    #[test]
    fn absent_token_without_approval_requires_approval() {
        let admission = SelectionAdmission::new(token());
        assert_eq!(
            admission_decision(StoredTokenEvidence::Absent, &admission),
            AdmissionDecision::ApprovalRequired
        );
    }

    #[test]
    fn committed_token_replays_the_stored_outcome() {
        let admission = SelectionAdmission::new(token());
        assert_eq!(
            admission_decision(StoredTokenEvidence::Committed, &admission),
            AdmissionDecision::AlreadyCommitted
        );
        assert!(
            !admission.is_consumed(),
            "replay must not consume this admission"
        );
    }

    #[test]
    fn incomplete_evidence_needs_a_verified_claim_and_approval() {
        let approved = SelectionAdmission::new_with_approval(token(), [0x11; 32]);
        let bare = SelectionAdmission::new(token());
        assert_eq!(
            admission_decision(
                StoredTokenEvidence::Incomplete {
                    claim_verified: true
                },
                &approved
            ),
            AdmissionDecision::RecoveredIncomplete
        );
        assert_eq!(
            admission_decision(
                StoredTokenEvidence::Incomplete {
                    claim_verified: true
                },
                &bare
            ),
            AdmissionDecision::RecoveryRequired
        );
        assert_eq!(
            admission_decision(
                StoredTokenEvidence::Incomplete {
                    claim_verified: false
                },
                &approved
            ),
            AdmissionDecision::CommitStateUnknown
        );
    }

    #[test]
    fn unreadable_evidence_fails_closed() {
        let admission = SelectionAdmission::new_with_approval(token(), [0x11; 32]);
        assert_eq!(
            admission_decision(StoredTokenEvidence::Unreadable, &admission),
            AdmissionDecision::CommitStateUnknown
        );
    }

    #[test]
    fn approval_digest_is_preserved_verbatim() {
        let admission = SelectionAdmission::new_with_approval(token(), [0x22; 32]);
        assert_eq!(admission.approval_sha256(), Some([0x22; 32]));
        assert_eq!(admission.token(), token());
    }
}
