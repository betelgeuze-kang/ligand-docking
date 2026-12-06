#![cfg(feature = "research-instrumentation")]

//! T14-A facade/native ABI matrix. The real PyO3 surface remains gated; this
//! mock freezes the public contract before the ABI is written:
//! - facade `trajectory=False` (default) is the legacy call, no keyword;
//! - facade `trajectory=True` requires a research native build whose signature
//!   advertises the keyword, sends it exactly once, and never retries;
//! - a default build rejects `true` before any native call;
//! - the low-level native binding accepts `None` (legacy) or `Some(true)`, and
//!   rejects `Some(false)` as a separate contract violation.

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum MockOutcome {
    Legacy,
    TrajectoryRequested,
    RejectedDefaultBuild,
    RejectedLegacyAbi,
    NativeError,
}

struct MockNative {
    supports_keyword: bool,
    calls: usize,
    keyword_count: usize,
    fail_on_trajectory: bool,
}

impl MockNative {
    fn research() -> Self {
        Self { supports_keyword: true, calls: 0, keyword_count: 0, fail_on_trajectory: false }
    }

    fn default_build() -> Self {
        Self { supports_keyword: false, calls: 0, keyword_count: 0, fail_on_trajectory: false }
    }

    fn call(&mut self, trajectory: Option<bool>) -> Result<MockOutcome, &'static str> {
        self.calls += 1;
        match trajectory {
            None => Ok(MockOutcome::Legacy),
            Some(false) => Ok(MockOutcome::RejectedLegacyAbi),
            Some(true) => {
                self.keyword_count += 1;
                if !self.supports_keyword {
                    return Ok(MockOutcome::RejectedDefaultBuild);
                }
                if self.fail_on_trajectory {
                    return Err("mock native trajectory failure");
                }
                Ok(MockOutcome::TrajectoryRequested)
            }
        }
    }
}

struct MockFacade {
    native: MockNative,
}

impl MockFacade {
    fn search(&mut self, trajectory: bool) -> Result<MockOutcome, &'static str> {
        if !trajectory {
            return self.native.call(None);
        }
        if !self.native.supports_keyword {
            // Capability detection happens before the native call: no retry
            // and no fallback to the legacy ABI.
            return Err("trajectory=True requires the research native extension");
        }
        self.native.call(Some(true))
    }
}

#[test]
fn matrix_false_is_single_legacy_call_without_keyword() {
    let mut facade = MockFacade { native: MockNative::research() };
    assert_eq!(facade.search(false), Ok(MockOutcome::Legacy));
    assert_eq!(facade.native.calls, 1);
    assert_eq!(facade.native.keyword_count, 0);
}

#[test]
fn matrix_true_research_sends_exactly_one_keyword() {
    let mut facade = MockFacade { native: MockNative::research() };
    assert_eq!(facade.search(true), Ok(MockOutcome::TrajectoryRequested));
    assert_eq!(facade.native.calls, 1);
    assert_eq!(facade.native.keyword_count, 1);
}

#[test]
fn matrix_true_default_rejects_before_native_call() {
    let mut facade = MockFacade { native: MockNative::default_build() };
    assert!(facade.search(true).is_err());
    assert_eq!(facade.native.calls, 0);
    assert_eq!(facade.native.keyword_count, 0);
}

#[test]
fn matrix_true_native_failure_does_not_retry_or_fallback() {
    let mut native = MockNative::research();
    native.fail_on_trajectory = true;
    let mut facade = MockFacade { native };
    assert!(facade.search(true).is_err());
    assert_eq!(facade.native.calls, 1);
    assert_eq!(facade.native.keyword_count, 1);
}

#[test]
fn matrix_low_level_none_is_legacy_and_some_false_is_rejected() {
    let mut native = MockNative::research();
    assert_eq!(native.call(None), Ok(MockOutcome::Legacy));
    assert_eq!(native.call(Some(false)), Ok(MockOutcome::RejectedLegacyAbi));
    assert_eq!(native.keyword_count, 0);
}

#[test]
fn matrix_low_level_true_on_default_build_is_explicitly_rejected() {
    let mut native = MockNative::default_build();
    assert_eq!(native.call(Some(true)), Ok(MockOutcome::RejectedDefaultBuild));
    assert_eq!(native.calls, 1);
    assert_eq!(native.keyword_count, 1);
}
