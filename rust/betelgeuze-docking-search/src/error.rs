use core::fmt;

/// Stable categories that callers can handle without parsing diagnostics.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[non_exhaustive]
pub enum SearchErrorCode {
    EmptyLigand,
    EmptySurface,
    MissingLigandAnchor,
    TooManyItems,
    InvalidConfiguration,
    NonFiniteInput,
    InvalidRadius,
    InvalidAtomParameter,
    InvalidDirection,
    AtomIndexOutOfRange,
    DuplicateIdentifier,
    NoCompatibleAnchors,
    AllocationOverflow,
    CompositeWorkLimit,
    Evaluator,
    NonFiniteEvaluation,
    InternalInvariant,
}

/// Whether a failure came from verifying in-memory or stored state, or from the
/// filesystem and process environment. Callers that reconcile durable evidence
/// must not collapse these two classes into one state.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[non_exhaustive]
pub enum SearchErrorKind {
    Verification,
    Io,
}

/// A validation, allocation, evaluator, or search failure.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SearchError {
    code: SearchErrorCode,
    detail: String,
    kind: SearchErrorKind,
}

impl SearchError {
    #[must_use]
    pub fn new(code: SearchErrorCode, detail: impl Into<String>) -> Self {
        Self {
            code,
            detail: detail.into(),
            kind: SearchErrorKind::Verification,
        }
    }

    /// A failure raised while reading or writing the filesystem or process
    /// environment. The code is still the caller-facing category; the kind is
    /// what evidence reconciliation branches on.
    #[must_use]
    pub fn io(code: SearchErrorCode, detail: impl Into<String>) -> Self {
        Self {
            code,
            detail: detail.into(),
            kind: SearchErrorKind::Io,
        }
    }

    #[must_use]
    pub const fn kind(&self) -> SearchErrorKind {
        self.kind
    }

    #[must_use]
    pub fn is_io(&self) -> bool {
        matches!(self.kind, SearchErrorKind::Io)
    }

    #[must_use]
    pub const fn code(&self) -> SearchErrorCode {
        self.code
    }

    #[must_use]
    pub fn detail(&self) -> &str {
        &self.detail
    }
}

impl fmt::Display for SearchError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(formatter, "{:?}: {}", self.code, self.detail)
    }
}

impl std::error::Error for SearchError {}

/// Error returned by a user-supplied native energy/force evaluator.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct EvaluationError {
    detail: String,
}

impl EvaluationError {
    #[must_use]
    pub fn new(detail: impl Into<String>) -> Self {
        Self {
            detail: detail.into(),
        }
    }

    #[must_use]
    pub fn detail(&self) -> &str {
        &self.detail
    }
}

impl fmt::Display for EvaluationError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str(&self.detail)
    }
}

impl std::error::Error for EvaluationError {}

#[cfg(test)]
mod tests {
    use super::{SearchError, SearchErrorCode, SearchErrorKind};

    #[test]
    fn new_constructor_is_verification() {
        let error = SearchError::new(SearchErrorCode::InvalidConfiguration, "bad config");
        assert_eq!(error.kind(), SearchErrorKind::Verification);
        assert!(!error.is_io());
        assert_eq!(error.code(), SearchErrorCode::InvalidConfiguration);
        assert_eq!(error.detail(), "bad config");
        assert_eq!(error.to_string(), "InvalidConfiguration: bad config");
    }

    #[test]
    fn io_constructor_preserves_code_and_marks_kind() {
        let error = SearchError::io(SearchErrorCode::InternalInvariant, "read failed");
        assert_eq!(error.kind(), SearchErrorKind::Io);
        assert!(error.is_io());
        assert_eq!(error.code(), SearchErrorCode::InternalInvariant);
        assert_eq!(error.to_string(), "InternalInvariant: read failed");
    }

    #[test]
    fn same_code_and_detail_with_different_kind_are_not_equal() {
        let verification = SearchError::new(SearchErrorCode::Evaluator, "x");
        let io = SearchError::io(SearchErrorCode::Evaluator, "x");
        assert_ne!(verification, io);
    }
}
