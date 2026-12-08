//! Research-only candidate allocation policies (B3-G G1c-1).
//!
//! The allocator decides *which* (orientation, anchor-combination) rows occupy
//! the bounded candidate slots. It never sees scores, energies, refined
//! coordinates, reference poses, RMSD targets, or benchmark labels: only the
//! input geometry (surface positions and receptor centroid) is used.
//!
//! Baseline (`G0`) reproduces the engine's historical diagonal traversal
//! exactly, so a research build with the baseline policy is a replay of the
//! default allocation order.

use crate::anchors::AnchorCombination;
use crate::model::{SearchConfig, SearchInput};
use crate::{Orientation, SearchError, SearchErrorCode, Vec3};

/// Snapshot records are keyed by `(orientation, combination)` *and* by the
/// exact coordinate that was classified. A query at a different coordinate must
/// fail closed instead of silently returning the keyed status.
pub(crate) const EXACT_CENTROID_TOLERANCE_ANGSTROM: f64 = 1.0e-6;
/// Hard resource caps for snapshot consumption. These are deliberately far
/// below the model's 512 x 65,536 combination ceiling so a malformed or
/// adversarial snapshot cannot force an unbounded allocation.
///
/// The limits are a value (not a const generic) so tests can exercise the
/// production parsing code with tiny caps, while the public environment only
/// ever exposes the production value.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct AllocationLimits {
    pub max_snapshot_bytes: usize,
    pub max_snapshot_records: usize,
    pub max_provider_queries: usize,
}

pub(crate) const PRODUCTION_LIMITS: AllocationLimits = AllocationLimits {
    max_snapshot_bytes: 64 * 1_024 * 1_024,
    max_snapshot_records: 1_000_000,
    max_provider_queries: 1_000_000,
};


/// Frozen allocation policies. The selector is a process-level env override so
/// the default (non-research) build keeps its historical behaviour.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum AllocationPolicy {
    BaselineG0,
    ReceptorExposure,
    OrientationStratified,
    G2F1Mixed,
}

impl AllocationPolicy {
    pub(crate) fn from_env() -> Self {
        match std::env::var("B3G_ALLOCATION_POLICY").as_deref() {
            Ok("G1_POCKET_EXPOSURE") => Self::ReceptorExposure,
            Ok("G1_ORIENTATION_STRATIFIED") => Self::OrientationStratified,
            Ok("G2_F1_MIXED") => Self::G2F1Mixed,
            _ => Self::BaselineG0,
        }
    }

    #[allow(dead_code)]
    pub(crate) fn id(self) -> &'static str {
        match self {
            Self::BaselineG0 => "G0_BASELINE",
            Self::ReceptorExposure => "G1_POCKET_EXPOSURE",
            Self::OrientationStratified => "G1_ORIENTATION_STRATIFIED",
            Self::G2F1Mixed => "G2_F1_MIXED",
        }
    }
}

/// Constraint-region judgement supplied by a version-bound provider.
///
/// The real provider is the Python ConstraintSpace; this module never
/// re-implements its arithmetic. When no provider is supplied every candidate
/// is `Unknown`, and the mixed policy falls back to the deterministic G0 fill.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum RegionStatus {
    Feasible,
    Unresolved,
    Unknown,
    Infeasible,
}

impl RegionStatus {
    pub fn label(self) -> &'static str {
        match self {
            Self::Feasible => "FEASIBLE",
            Self::Unresolved => "UNRESOLVED",
            Self::Unknown => "UNKNOWN",
            Self::Infeasible => "INFEASIBLE",
        }
    }

}

pub(crate) trait ConstraintRegionProvider {
    /// Coordinate-aware query used by the allocator. Every provider must
    /// implement this method directly: there is no index-only default and no
    /// fallback that could ignore the queried coordinate. The returned record
    /// carries the queried position, status, and region id as one atomic
    /// judgement.
    fn query_at(
        &self,
        combination: &AnchorCombination,
        oi: usize,
        ci: usize,
        position: Vec3,
        candidate_key: &str,
        geometry_sha256: Option<&str>,
    ) -> Result<AllocationQuery, SearchError>;

    /// Whether a real provider is attached for this run. A G2 allocation without
    /// an attached provider must fail closed instead of silently degrading to G0.
    fn available(&self) -> bool {
        true
    }
    fn digest(&self) -> String {
        "UNKNOWN_PROVIDER".to_string()
    }
    fn validate(&self, _orientation_count: usize, _combination_count: usize) -> Result<(), SearchError> {
        Ok(())
    }
    /// Number of provider query attempts made so far. Snapshot providers
    /// override this; stateless test doubles default to zero.
    fn query_count(&self) -> usize {
        0
    }
    fn query_success_count(&self) -> usize {
        0
    }
    fn snapshot_digest(&self) -> String {
        "UNBOUND".to_string()
    }
}


#[allow(dead_code)]
#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) struct SnapshotIntegrity {
    pub row_digest: String,
    pub snapshot_digest: String,
}

impl SnapshotProvider {
    #[allow(dead_code)]
    pub(crate) fn integrity(&self) -> SnapshotIntegrity {
        SnapshotIntegrity {
            row_digest: self.digest.clone(),
            snapshot_digest: self.snapshot_digest.clone(),
        }
    }
}

/// Research-only provider backed by an immutable classification snapshot file.
///
/// Format (text, one record per line):
///   digest <provider-digest>
///   <orientation_index> <combination_index> <status> <region_id|-1> <x> <y> <z>
/// status: 0=FEASIBLE 1=INFEASIBLE 2=UNRESOLVED 3=UNKNOWN.
///
/// The stored `(x, y, z)` is the exact coordinate that was classified. A query
/// at a different coordinate is a hard error: returning the keyed status while
/// ignoring the coordinate would break the binding between the classification
/// and the pose that produced it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) struct SnapshotIdentity {
    pub search_input_sha256: String,
    pub search_config_sha256: String,
    pub candidate_universe_sha256: String,
    pub centroid_definition_sha256: String,
    pub constraintspace_sha256: String,
}

impl SnapshotIdentity {
    fn from_lines(lines: &[&str]) -> Result<Option<Self>, SearchError> {
        let mut input = None;
        let mut config = None;
        let mut universe = None;
        let mut centroid = None;
        let mut constraintspace = None;
        for line in lines {
            let mut parts = line.split_whitespace();
            match parts.next() {
                Some("identity_input") => input = parts.next().map(str::to_string),
                Some("identity_config") => config = parts.next().map(str::to_string),
                Some("identity_universe") => universe = parts.next().map(str::to_string),
                Some("identity_centroid") => centroid = parts.next().map(str::to_string),
                Some("identity_constraintspace") => {
                    constraintspace = parts.next().map(str::to_string)
                }
                _ => {}
            }
        }
        match (input, config, universe, centroid, constraintspace) {
            (None, None, None, None, None) => Ok(None),
            (Some(search_input_sha256), Some(search_config_sha256), Some(candidate_universe_sha256), Some(centroid_definition_sha256), Some(constraintspace_sha256)) => {
                Ok(Some(Self {
                    search_input_sha256,
                    search_config_sha256,
                    candidate_universe_sha256,
                    centroid_definition_sha256,
                    constraintspace_sha256,
                }))
            }
            _ => Err(SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "G2 snapshot identity header is incomplete",
            )),
        }
    }

    fn validate(&self, expected: &Self) -> Result<(), SearchError> {
        for (name, actual, wanted) in [
            (
                "search_input",
                &self.search_input_sha256,
                &expected.search_input_sha256,
            ),
            (
                "search_config",
                &self.search_config_sha256,
                &expected.search_config_sha256,
            ),
            (
                "candidate_universe",
                &self.candidate_universe_sha256,
                &expected.candidate_universe_sha256,
            ),
            (
                "centroid_definition",
                &self.centroid_definition_sha256,
                &expected.centroid_definition_sha256,
            ),
            (
                "constraintspace",
                &self.constraintspace_sha256,
                &expected.constraintspace_sha256,
            ),
        ] {
            if actual != wanted {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    format!(
                        "G2 snapshot {name} identity mismatch: stored {actual}, expected {wanted}"
                    ),
                ));
            }
        }
        Ok(())
    }
}

#[derive(Clone, Debug, PartialEq)]
struct SnapshotRecord {
    position: Vec3,
    status: RegionStatus,
    region_id: Option<u32>,
    candidate_key: Option<String>,
    geometry_sha256: Option<String>,
}

pub(crate) struct SnapshotProvider {
    digest: String,
    snapshot_digest: String,
    snapshot_version: u8,
    identity: Option<SnapshotIdentity>,
    records: std::collections::BTreeMap<(usize, usize), SnapshotRecord>,
    geometry_manifest_sha256: Option<String>,
    queries: std::sync::atomic::AtomicUsize,
    query_successes: std::sync::atomic::AtomicUsize,
}

#[allow(dead_code)]
impl SnapshotProvider {
    /// Load a snapshot without binding it to a live run. This is the historical
    /// replay path: v1 snapshots (digest-only) and unbound v2 snapshots are
    /// accepted here, but must never be promoted to a live allocation.
    pub(crate) fn load(path: &str) -> Result<Self, SearchError> {
        Self::load_with_limits(path, PRODUCTION_LIMITS, None, None)
    }

    /// Load and immediately bind a v2 snapshot to the expected run identity.
    /// A v1 snapshot is rejected: historical replay is explicit and separate.
    pub(crate) fn load_bound(
        path: &str,
        expected: &SnapshotIdentity,
    ) -> Result<Self, SearchError> {
        Self::load_with_limits(path, PRODUCTION_LIMITS, Some(expected), None)
    }

    /// Strict live load with an independently trusted canonical snapshot digest.
    pub(crate) fn load_bound_checked(
        path: &str,
        expected: &SnapshotIdentity,
        expected_snapshot_digest: Option<&str>,
    ) -> Result<Self, SearchError> {
        Self::load_with_limits(path, PRODUCTION_LIMITS, Some(expected), expected_snapshot_digest)
    }

    fn load_with_limits(
        path: &str,
        limits: AllocationLimits,
        expected: Option<&SnapshotIdentity>,
        expected_snapshot_digest: Option<&str>,
    ) -> Result<Self, SearchError> {
        // Read at most one byte past the cap. Checking metadata first is not
        // sufficient: the file can grow between stat and read.
        let mut file = std::fs::File::open(path).map_err(|error| {
            SearchError::new(
                SearchErrorCode::AllocationOverflow,
                format!("G2 snapshot unreadable: {error}"),
            )
        })?;
        let metadata = file.metadata().map_err(|error| {
            SearchError::new(
                SearchErrorCode::AllocationOverflow,
                format!("G2 snapshot metadata unreadable: {error}"),
            )
        })?;
        if !metadata.is_file() {
            return Err(SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "G2 snapshot must be a regular file",
            ));
        }
        let mut bytes = Vec::new();
        let mut reader = std::io::Read::take(&mut file, (limits.max_snapshot_bytes as u64) + 1);
        std::io::Read::read_to_end(&mut reader, &mut bytes).map_err(|error| {
            SearchError::new(
                SearchErrorCode::AllocationOverflow,
                format!("G2 snapshot read failed: {error}"),
            )
        })?;
        if bytes.len() > limits.max_snapshot_bytes {
            return Err(SearchError::new(
                SearchErrorCode::AllocationOverflow,
                format!(
                    "G2 snapshot exceeds byte cap: {} > {}",
                    bytes.len(),
                    limits.max_snapshot_bytes
                ),
            ));
        }
        let text = String::from_utf8(bytes).map_err(|_| {
            SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "G2 snapshot is not valid UTF-8",
            )
        })?;
        Self::parse_text(&text, limits, expected, expected_snapshot_digest)
    }

    fn parse_text(
        text: &str,
        limits: AllocationLimits,
        expected: Option<&SnapshotIdentity>,
        expected_snapshot_digest: Option<&str>,
    ) -> Result<Self, SearchError> {
        let strict = expected.is_some();
        let mut digest = String::new();
        let mut snapshot_digest_header = String::new();
        let mut version: Option<String> = None;
        let mut geometry_manifest_header = String::new();
        let mut identity_lines: Vec<&str> = Vec::new();
        let mut seen_headers: std::collections::BTreeSet<&str> = std::collections::BTreeSet::new();
        let mut records = std::collections::BTreeMap::new();
        let mut row_count = 0usize;
        let mut seen_record = false;
        let mut header_order: Vec<&str> = Vec::new();
        let mut canonical_lines: Vec<&str> = Vec::new();
        for raw in text.lines() {
            let line = raw.trim();
            if line.is_empty() {
                continue;
            }
            let mut parts = line.split_whitespace();
            let first = parts.next().unwrap_or_default();
            let is_header = first == "digest"
                || first == "snapshot_digest"
                || first == "snapshot_version"
                || first == "geometry_manifest_sha256"
                || first.starts_with("identity_");
            if is_header {
                if seen_record {
                    return Err(SearchError::new(
                        SearchErrorCode::AllocationOverflow,
                        "G2 snapshot header appears after a record",
                    ));
                }
                if !seen_headers.insert(first) {
                    return Err(SearchError::new(
                        SearchErrorCode::AllocationOverflow,
                        format!("G2 snapshot has a duplicate {first} header"),
                    ));
                }
                header_order.push(first);
                match first {
                    "digest" => digest = parts.next().unwrap_or_default().to_string(),
                    "snapshot_digest" => {
                        snapshot_digest_header = parts.next().unwrap_or_default().to_string()
                    }
                    "snapshot_version" => {
                        version = Some(parts.next().unwrap_or_default().to_string())
                    }
                    "geometry_manifest_sha256" => {
                        geometry_manifest_header = parts.next().unwrap_or_default().to_string()
                    }
                    _ => {
                        identity_lines.push(line);
                        let _ = parts.next();
                    }
                }
                if parts.next().is_some() {
                    return Err(SearchError::new(
                        SearchErrorCode::AllocationOverflow,
                        format!("G2 snapshot header has trailing fields: {first}"),
                    ));
                }
                if first != "digest" && first != "snapshot_digest" {
                    canonical_lines.push(line);
                }
                continue;
            }
            if first.parse::<usize>().is_err() {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    format!("G2 snapshot has an unknown field: {first}"),
                ));
            }
            seen_record = true;
            let oi: usize = first.parse().map_err(|_| {
                SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "G2 snapshot has a malformed orientation index",
                )
            })?;
            let ci: usize = parts
                .next()
                .and_then(|value| value.parse().ok())
                .ok_or_else(|| {
                    SearchError::new(SearchErrorCode::AllocationOverflow, "G2 snapshot has a malformed record")
                })?;
            let code: u8 = parts
                .next()
                .and_then(|value| value.parse().ok())
                .ok_or_else(|| {
                    SearchError::new(SearchErrorCode::AllocationOverflow, "G2 snapshot has a malformed record")
                })?;
            let status = match code {
                0 => RegionStatus::Feasible,
                1 => RegionStatus::Infeasible,
                2 => RegionStatus::Unresolved,
                3 => RegionStatus::Unknown,
                _ => {
                    return Err(SearchError::new(
                        SearchErrorCode::AllocationOverflow,
                        "G2 snapshot has an invalid status code",
                    ))
                }
            };
            let region_id: i64 = parts
                .next()
                .and_then(|value| value.parse().ok())
                .ok_or_else(|| {
                    SearchError::new(SearchErrorCode::AllocationOverflow, "G2 snapshot has a malformed record")
                })?;
            let region_id = match region_id {
                -1 => None,
                0..=4_294_967_295 => Some(region_id as u32),
                _ => {
                    return Err(SearchError::new(
                        SearchErrorCode::AllocationOverflow,
                        "G2 snapshot region ID is outside -1 or u32 range",
                    ))
                }
            };
            let x: f64 = parts
                .next()
                .and_then(|value| value.parse().ok())
                .unwrap_or(f64::NAN);
            let y: f64 = parts
                .next()
                .and_then(|value| value.parse().ok())
                .unwrap_or(f64::NAN);
            let z: f64 = parts
                .next()
                .and_then(|value| value.parse().ok())
                .unwrap_or(f64::NAN);
            if !x.is_finite() || !y.is_finite() || !z.is_finite() {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "G2 snapshot has a non-finite coordinate",
                ));
            }
            let candidate_key = parts.next().map(str::to_string);
            let geometry_sha256 = parts.next().map(str::to_string);
            if strict && candidate_key.is_none() {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "G2 v2 snapshot record is missing its candidate key",
                ));
            }
            if strict && version.as_deref() == Some("3") {
                let g = geometry_sha256.as_deref().ok_or_else(|| {
                    SearchError::new(
                        SearchErrorCode::AllocationOverflow,
                        "G2 v3 snapshot record is missing its pose geometry digest",
                    )
                })?;
                if g.len() != 64 || !g.bytes().all(|b| b.is_ascii_hexdigit()) {
                    return Err(SearchError::new(
                        SearchErrorCode::AllocationOverflow,
                        "G2 v3 snapshot pose geometry digest is malformed",
                    ));
                }
            }
            if parts.next().is_some() {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "G2 snapshot record has trailing fields",
                ));
            }
            if records.contains_key(&(oi, ci)) {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    format!("G2 snapshot has a duplicate key ({oi},{ci})"),
                ));
            }
            if row_count >= limits.max_snapshot_records {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    format!(
                        "G2 snapshot exceeds record cap ({})",
                        limits.max_snapshot_records
                    ),
                ));
            }
            records.insert(
                (oi, ci),
                SnapshotRecord {
                    position: Vec3::new(x, y, z),
                    status,
                    region_id,
                    candidate_key,
                    geometry_sha256,
                },
            );
            row_count += 1;
            canonical_lines.push(line);
        }
        let is_v3 = version.as_deref() == Some("3");
        if strict {
            let mut wanted = vec![
                "snapshot_version",
                "identity_input",
                "identity_config",
                "identity_universe",
                "identity_centroid",
                "identity_constraintspace",
            ];
            if is_v3 {
                wanted.push("geometry_manifest_sha256");
            }
            wanted.push("digest");
            if header_order != wanted {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    format!(
                        "G2 live snapshot headers are not in canonical order: {header_order:?}"
                    ),
                ));
            }
            if version.as_deref() != Some("2") && version.as_deref() != Some("3") {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "G2 live snapshot must declare snapshot_version 2 or 3",
                ));
            }
            for required in [
                "identity_input",
                "identity_config",
                "identity_universe",
                "identity_centroid",
                "identity_constraintspace",
            ] {
                if !seen_headers.contains(required) {
                    return Err(SearchError::new(
                        SearchErrorCode::AllocationOverflow,
                        format!("G2 live snapshot is missing required header {required}"),
                    ));
                }
            }
            if is_v3 && !seen_headers.contains("geometry_manifest_sha256") {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "G2 v3 snapshot is missing geometry_manifest_sha256",
                ));
            }
        } else if let Some(version) = version.as_deref() {
            if version != "2" && version != "3" {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "G2 snapshot has an unsupported snapshot_version",
                ));
            }
        }
        let payload = text
            .lines()
            .map(str::trim)
            .filter(|line| {
                !line.is_empty()
                    && !line.starts_with("digest ")
                    && !line.starts_with("snapshot_digest ")
                    && !line.starts_with("snapshot_version ")
                    && !line.starts_with("geometry_manifest_sha256 ")
                    && !line.starts_with("identity_")
            })
            .collect::<Vec<_>>()
            .join("\n");
        let recomputed = sha256_hex(payload.as_bytes());
        if !digest.is_empty() && digest.to_ascii_lowercase() != recomputed {
            return Err(SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "G2 snapshot digest does not match its payload",
            ));
        }
        if digest.is_empty() || records.is_empty() {
            return Err(SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "G2 snapshot is missing a digest or records",
            ));
        }
        let canonical = canonical_lines.join("\n");
        let snapshot_digest = sha256_hex(canonical.as_bytes());
        if !snapshot_digest_header.is_empty()
            && snapshot_digest_header.to_ascii_lowercase() != snapshot_digest
        {
            return Err(SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "G2 snapshot canonical digest does not match its content",
            ));
        }
        if let Some(expected_digest) = expected_snapshot_digest {
            if expected_digest.to_ascii_lowercase() != snapshot_digest {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "G2 snapshot content digest does not match the trusted digest",
                ));
            }
        }
        if is_v3 {
            if geometry_manifest_header.len() != 64
                || !geometry_manifest_header.bytes().all(|b| b.is_ascii_hexdigit())
            {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "G2 v3 snapshot geometry manifest digest is malformed",
                ));
            }
            let mut manifest_rows = Vec::with_capacity(records.len());
            for ((oi, ci), record) in &records {
                let key = record.candidate_key.as_deref().unwrap_or_default();
                let geometry = record.geometry_sha256.as_deref().unwrap_or_default();
                manifest_rows.push(format!("{oi} {ci} {key} {geometry}"));
            }
            let manifest_body = format!("pose-geometry-manifest-v1\n{}", manifest_rows.join("\n"));
            let recomputed_manifest = sha256_hex(manifest_body.as_bytes());
            if geometry_manifest_header.to_ascii_lowercase() != recomputed_manifest {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "G2 v3 snapshot geometry manifest does not bind its rows",
                ));
            }
        }
        let identity = SnapshotIdentity::from_lines(&identity_lines)?;
        if let Some(expected) = expected {
            let Some(stored) = identity.as_ref() else {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "G2 live allocation requires a v2 identity-bound snapshot",
                ));
            };
            stored.validate(expected)?;
        }
        Ok(Self {
            digest,
            snapshot_digest,
            snapshot_version: version.as_deref().and_then(|v| v.parse().ok()).unwrap_or(1),
            identity,
            records,
            geometry_manifest_sha256: if is_v3 { Some(geometry_manifest_header) } else { None },
            queries: std::sync::atomic::AtomicUsize::new(0),
            query_successes: std::sync::atomic::AtomicUsize::new(0),
        })
    }

    /// Live pose-aware load: v3 only, with an independently trusted
    /// geometry-manifest digest. Centroid-only v2 snapshots are historical
    /// replay material and must never reach a live G2 allocation.
    pub(crate) fn load_live_pose_aware(
        path: &str,
        expected: &SnapshotIdentity,
        expected_snapshot_digest: &str,
        expected_geometry_manifest: &str,
    ) -> Result<Self, SearchError> {
        let provider = Self::load_bound_checked(
            path,
            expected,
            Some(expected_snapshot_digest),
        )?;
        if provider.snapshot_version != 3 {
            return Err(SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "G2 live pose-aware allocation rejects non-v3 snapshots",
            ));
        }
        let stored = provider.geometry_manifest_sha256.as_deref().ok_or_else(|| {
            SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "G2 live pose-aware allocation requires geometry_manifest_sha256",
            )
        })?;
        if !is_canonical_digest(expected_geometry_manifest)
            || !stored.eq_ignore_ascii_case(expected_geometry_manifest)
        {
            return Err(SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "G2 live pose-aware geometry manifest does not match the trusted digest",
            ));
        }
        Ok(provider)
    }

    pub(crate) fn identity(&self) -> Option<&SnapshotIdentity> {
        self.identity.as_ref()
    }

    pub(crate) fn snapshot_digest(&self) -> &str {
        &self.snapshot_digest
    }

    pub(crate) fn query_count(&self) -> usize {
        self.queries.load(std::sync::atomic::Ordering::Relaxed)
    }

    pub(crate) fn query_success_count(&self) -> usize {
        self.query_successes
            .load(std::sync::atomic::Ordering::Relaxed)
    }

    pub(crate) fn status_at(
        &self,
        orientation_index: usize,
        combination_index: usize,
    ) -> Result<RegionStatus, SearchError> {
        self.records
            .get(&(orientation_index, combination_index))
            .map(|record| record.status)
            .ok_or_else(|| {
                SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    format!("G2 snapshot missing key ({orientation_index},{combination_index})"),
                )
            })
    }
}

pub(crate) fn sha256_hex(bytes: &[u8]) -> String {
    let mut hasher = crate::sha256::Sha256::new();
    hasher.update(bytes);
    let digest = hasher.finalize();
    let mut out = String::with_capacity(64);
    for byte in digest {
        out.push_str(&format!("{byte:02x}"));
    }
    out
}

impl SnapshotProvider {
    pub(crate) fn validate_universe(
        &self,
        orientation_count: usize,
        combination_count: usize,
    ) -> Result<(), SearchError> {
        for oi in 0..orientation_count {
            for ci in 0..combination_count {
                if !self.records.contains_key(&(oi, ci)) {
                    return Err(SearchError::new(
                        SearchErrorCode::AllocationOverflow,
                        format!("G2 snapshot does not cover candidate universe ({oi},{ci})"),
                    ));
                }
            }
        }
        for (oi, ci) in self.records.keys() {
            if *oi >= orientation_count || *ci >= combination_count {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    format!("G2 snapshot has a key outside the candidate universe ({oi},{ci})"),
                ));
            }
        }
        Ok(())
    }
}

impl ConstraintRegionProvider for SnapshotProvider {
    fn available(&self) -> bool {
        true
    }
    fn query_count(&self) -> usize {
        self.query_count()
    }
    fn query_success_count(&self) -> usize {
        self.query_success_count()
    }
    fn snapshot_digest(&self) -> String {
        self.snapshot_digest.clone()
    }
    fn digest(&self) -> String {
        self.digest.clone()
    }
    fn validate(&self, orientation_count: usize, combination_count: usize) -> Result<(), SearchError> {
        self.validate_universe(orientation_count, combination_count)
    }
    fn query_at(
        &self,
        _combination: &AnchorCombination,
        orientation_index: usize,
        combination_index: usize,
        position: Vec3,
        candidate_key: &str,
        geometry_sha256: Option<&str>,
    ) -> Result<AllocationQuery, SearchError> {
        self.queries
            .fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        if !position.is_finite() {
            return Err(SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "G2 query position is not finite",
            ));
        }
        let key = (orientation_index, combination_index);
        let record = self.records.get(&key).ok_or_else(|| {
            SearchError::new(
                SearchErrorCode::AllocationOverflow,
                format!(
                    "G2 snapshot missing coordinate for key ({orientation_index},{combination_index})"
                ),
            )
        })?;
        if let Some(stored_key) = record.candidate_key.as_deref() {
            if stored_key != candidate_key {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    format!(
                        "G2 snapshot candidate key mismatch for ({orientation_index},{combination_index}): stored {stored_key}, queried {candidate_key}"
                    ),
                ));
            }
        }
        if let Some(stored) = record.geometry_sha256.as_deref() {
            let supplied = geometry_sha256.ok_or_else(|| {
                SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    format!(
                        "G2 v3 snapshot pose geometry digest is required for key ({orientation_index},{combination_index})"
                    ),
                )
            })?;
            if !stored.eq_ignore_ascii_case(supplied) {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    format!(
                        "G2 v3 snapshot pose geometry mismatch for key ({orientation_index},{combination_index}): stored {stored}, queried {supplied}"
                    ),
                ));
            }
        }
        let delta = Vec3::new(
            position.x - record.position.x,
            position.y - record.position.y,
            position.z - record.position.z,
        )
        .norm();
        if delta > EXACT_CENTROID_TOLERANCE_ANGSTROM {
            return Err(SearchError::new(
                SearchErrorCode::AllocationOverflow,
                format!(
                    "G2 snapshot coordinate mismatch for key ({orientation_index},{combination_index}): queried {position:?}, stored {:?}, delta {delta:.12} A",
                    record.position
                ),
            ));
        }
        self.query_successes
            .fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        Ok(AllocationQuery {
            position,
            status: record.status,
            region_id: record.region_id,
            geometry_sha256: record.geometry_sha256.clone(),
        })
    }
}

pub(crate) struct UnknownProvider;

impl ConstraintRegionProvider for UnknownProvider {
    fn query_at(
        &self,
        _combination: &AnchorCombination,
        _oi: usize,
        _ci: usize,
        _position: Vec3,
        _candidate_key: &str,
        geometry_sha256: Option<&str>,
    ) -> Result<AllocationQuery, SearchError> {
        Err(SearchError::new(
            SearchErrorCode::AllocationOverflow,
            "provider unavailable: fail closed (no silent G0 fallback)",
        ))
    }
    fn available(&self) -> bool {
        false
    }
}

/// One allocated slot as exported for offline audit (research only).
#[derive(Clone, Debug, PartialEq)]
pub struct AllocationEntry {
    pub slot_index: usize,
    pub allocation_order: usize,
    pub orientation_index: usize,
    pub combination_index: usize,
    pub candidate_key: String,
    pub allocation_source: &'static str,
    pub region: RegionStatus,
    pub region_id: Option<u32>,
    pub query_position: Option<Vec3>,
    pub position_kind: &'static str,
    pub geometry_score: f64,
    pub provider_digest: String,
    /// Number of provider query attempts for this allocation. It is repeated on
    /// each row so the PyO3 manifest remains a flat list; the receipt treats the
    /// first row as the allocation-level value.
    pub provider_query_count: usize,
    pub provider_query_success_count: usize,
    pub provider_snapshot_digest: String,
    pub geometry_sha256: Option<String>,
}

/// Provenance label for one allocated slot.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum AllocationSource {
    /// Deterministic non-provider allocation (G0 baseline or G1 policies).
    Baseline,
    /// First half of the budget, replayed from the historical G0 diagonal.
    G0Reserved,
    /// F1 half selected from the FEASIBLE set.
    F1Selected,
    /// Deterministic G0-order fill used after the FEASIBLE set is exhausted.
    G0Fill,
}

impl AllocationSource {
    pub(crate) fn label(self) -> &'static str {
        match self {
            Self::Baseline => "G0_BASELINE",
            Self::G0Reserved => "G0_RESERVED",
            Self::F1Selected => "F1_SELECTED",
            Self::G0Fill => "G0_FILL",
        }
    }
}

/// One provider judgement recorded while the allocator planned a slot.
///
/// `position` is exactly the coordinate passed to `ConstraintRegionProvider::query_at`:
/// the exact transformed heavy-atom centroid of the candidate pose. It is never
/// a surface proxy and it is never recomputed after the query for observability.
#[derive(Clone, Debug, PartialEq)]
pub(crate) struct AllocationQuery {
    pub position: Vec3,
    pub status: RegionStatus,
    pub region_id: Option<u32>,
    pub geometry_sha256: Option<String>,
}

/// One deterministic allocation row.
///
/// `query` is `Some` only when the allocator actually called the provider for
/// this row. G0/G1 baseline rows never query the provider and therefore carry
/// no fabricated coordinate.
#[derive(Clone, Debug, PartialEq)]
pub(crate) struct AllocationSlot {
    pub orientation_index: usize,
    pub combination_index: usize,
    pub source: AllocationSource,
    pub query: Option<AllocationQuery>,
}

/// Complete allocation decision plus the provider identity it consumed.
#[derive(Clone, Debug, PartialEq)]
pub struct AllocationPlan {
    pub slots: Vec<AllocationSlot>,
    pub provider_digest: String,
    pub provider_query_count: usize,
    pub provider_query_success_count: usize,
    pub provider_snapshot_digest: String,
}

fn receptor_centroid(input: &SearchInput) -> Vec3 {
    if input.receptor_atoms.is_empty() {
        return Vec3::new(0.0, 0.0, 0.0);
    }
    let n = input.receptor_atoms.len() as f64;
    let mut x = 0.0;
    let mut y = 0.0;
    let mut z = 0.0;
    for atom in &input.receptor_atoms {
        x += atom.position_angstrom.x;
        y += atom.position_angstrom.y;
        z += atom.position_angstrom.z;
    }
    Vec3::new(x / n, y / n, z / n)
}

/// Exposure proxy: distance from the receptor centroid to the primary surface
/// sample. Larger means the anchor sits farther out, i.e. more exposed.
fn exposure(input: &SearchInput, centroid: Vec3, combination: &AnchorCombination) -> f64 {
    match input.surface_samples.get(combination.primary.surface_index) {
        Some(sample) => {
            let dx = sample.position_angstrom.x - centroid.x;
            let dy = sample.position_angstrom.y - centroid.y;
            let dz = sample.position_angstrom.z - centroid.z;
            (dx * dx + dy * dy + dz * dz).sqrt()
        }
        None => 0.0,
    }
}

/// Deterministic allocation order as a list of (orientation_index,
/// combination_index) pairs of length exactly `budget.min(orientation_count *
/// combination_count)`.
pub(crate) fn provider_from_env(
    input: &SearchInput,
    config: &SearchConfig,
    combinations: &[AnchorCombination],
) -> Result<Box<dyn ConstraintRegionProvider>, SearchError> {
    match std::env::var("B3G_SNAPSHOT_PATH") {
        Ok(path) if !path.trim().is_empty() => {
            let expected = expected_snapshot_identity(input, config, combinations)?;
            if !is_canonical_digest(&expected.constraintspace_sha256) {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "G2 live allocation requires a canonical constraintspace identity digest (UNBOUND/labels are rejected)",
                ));
            }
            let trusted = std::env::var("B3G_SNAPSHOT_DIGEST").map_err(|_| {
                SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "G2 live allocation requires B3G_SNAPSHOT_DIGEST (trusted digest is mandatory)",
                )
            })?;
            let trusted = trusted.trim();
            if trusted.is_empty() || !is_canonical_digest(trusted) {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "G2 live allocation requires a canonical 64-hex B3G_SNAPSHOT_DIGEST",
                ));
            }
            let manifest = std::env::var("B3G_GEOMETRY_MANIFEST").map_err(|_| {
                SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "live G2 requires B3G_GEOMETRY_MANIFEST (pose-aware v3 only)",
                )
            })?;
            let manifest = manifest.trim();
            if !is_canonical_digest(manifest) {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "live G2 requires a canonical 64-hex B3G_GEOMETRY_MANIFEST",
                ));
            }
            Ok(Box::new(SnapshotProvider::load_live_pose_aware(
                path.trim(),
                &expected,
                trusted,
                manifest,
            )?))
        }
        _ => Ok(Box::new(UnknownProvider)),
    }
}

pub(crate) fn expected_snapshot_identity(
    input: &SearchInput,
    config: &SearchConfig,
    combinations: &[AnchorCombination],
) -> Result<SnapshotIdentity, SearchError> {
    let cs = std::env::var("B3G_CS_IDENTITY").unwrap_or_else(|_| "UNBOUND".to_string());
    Ok(SnapshotIdentity {
        search_input_sha256: hex32(&input.canonical_sha256()),
        search_config_sha256: hex32(&config.canonical_sha256()),
        candidate_universe_sha256: candidate_universe_sha256(config, combinations),
        centroid_definition_sha256: centroid_definition_sha256(input),
        constraintspace_sha256: cs,
    })
}

pub(crate) fn is_canonical_digest(value: &str) -> bool {
    value.len() == 64 && value.bytes().all(|byte| byte.is_ascii_hexdigit())
}

pub(crate) fn hex32(bytes: &[u8; 32]) -> String {
    let mut out = String::with_capacity(64);
    for byte in bytes {
        out.push_str(&format!("{byte:02x}"));
    }
    out
}

pub(crate) fn candidate_universe_sha256(
    config: &SearchConfig,
    combinations: &[AnchorCombination],
) -> String {
    let mut body = format!("v1|{}|{}", config.orientation_count, combinations.len());
    for combination in combinations {
        body.push('|');
        body.push_str(&format!(
            "{}:{}",
            combination.primary.ligand_anchor_index, combination.primary.surface_index
        ));
        if let Some(secondary) = combination.secondary {
            body.push_str(&format!(
                ":{}-{}",
                secondary.ligand_anchor_index, secondary.surface_index
            ));
        } else {
            body.push_str(":-");
        }
    }
    sha256_hex(body.as_bytes())
}

pub(crate) fn centroid_definition_sha256(input: &SearchInput) -> String {
    #[cfg(feature = "research-instrumentation")]
    {
        let Some(indices) = input.centroid_atom_indices.as_deref() else {
            return sha256_hex(b"centroid-all-atoms-v1");
        };
        let mut body = format!(
            "centroid-mask-v2|{}|{}|",
            input.ligand_atoms.len(),
            input.ligand_atomic_numbers.len()
        );
        for value in &input.ligand_atomic_numbers {
            body.push_str(&value.to_string());
            body.push(',');
        }
        body.push('|');
        body.push_str(&indices.len().to_string());
        body.push('|');
        for value in indices {
            body.push_str(&value.to_string());
            body.push(',');
        }
        sha256_hex(body.as_bytes())
    }
    #[cfg(not(feature = "research-instrumentation"))]
    {
        let _ = input;
        sha256_hex(b"centroid-all-atoms-v1")
    }
}

/// Deterministic allocation plan for the research build.
///
/// The plan carries the exact provider query records produced by the allocator.
/// The placement generator consumes the same rows; the manifest is a projection
/// of this plan and never re-queries the provider or recomputes centroids.
fn admit_universe(
    orientation_count: usize,
    combination_count: usize,
    policy: AllocationPolicy,
    limits: AllocationLimits,
) -> Result<usize, SearchError> {
    let full = orientation_count
        .checked_mul(combination_count)
        .ok_or_else(|| {
            SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "candidate slot count overflowed",
            )
        })?;
    // The provider query cap is a G2 contract. G0/G1 do not attach a provider
    // and must keep their historical universe behaviour.
    if policy == AllocationPolicy::G2F1Mixed && full > limits.max_provider_queries {
        return Err(SearchError::new(
            SearchErrorCode::AllocationOverflow,
            format!(
                "candidate universe admission rejected: {full} > provider query cap {}",
                limits.max_provider_queries
            ),
        ));
    }
    Ok(full)
}

pub fn plan(
    input: &SearchInput,
    config: &SearchConfig,
    orientation_values: &[Orientation],
    combinations: &[AnchorCombination],
    budget: usize,
    policy: AllocationPolicy,
) -> Result<AllocationPlan, SearchError> {
    // Admission is checked before any snapshot is opened. A missing snapshot
    // must not turn an over-cap universe into a file-read error.
    let _ = admit_universe(
        orientation_values.len(),
        combinations.len(),
        policy,
        PRODUCTION_LIMITS,
    )?;
    if policy != AllocationPolicy::G2F1Mixed {
        let provider = UnknownProvider;
        return plan_with_provider_limits(
            input,
            config,
            orientation_values,
            combinations,
            budget,
            policy,
            &provider,
            PRODUCTION_LIMITS,
        );
    }
    // Heavy metadata is admitted before the snapshot path is opened. A bad
    // new-G2 input must not be able to probe or load a provider file.
    let _ = crate::surface::ligand_centroid_for_input(input)?;
    let provider = provider_from_env(input, config, combinations)?;
    plan_with_provider_limits(
        input,
        config,
        orientation_values,
        combinations,
        budget,
        policy,
        provider.as_ref(),
        PRODUCTION_LIMITS,
    )
}

#[cfg(test)]
pub(crate) fn plan_with_provider(
    input: &SearchInput,
    config: &SearchConfig,
    orientation_values: &[Orientation],
    combinations: &[AnchorCombination],
    budget: usize,
    policy: AllocationPolicy,
    provider: &dyn ConstraintRegionProvider,
) -> Result<AllocationPlan, SearchError> {
    plan_with_provider_limits(
        input,
        config,
        orientation_values,
        combinations,
        budget,
        policy,
        provider,
        PRODUCTION_LIMITS,
    )
}

pub(crate) fn plan_with_provider_limits(
    input: &SearchInput,
    config: &SearchConfig,
    orientation_values: &[Orientation],
    combinations: &[AnchorCombination],
    budget: usize,
    policy: AllocationPolicy,
    provider: &dyn ConstraintRegionProvider,
    limits: AllocationLimits,
) -> Result<AllocationPlan, SearchError> {
    let orientation_count = orientation_values.len();
    let combination_count = combinations.len();
    let full = admit_universe(orientation_count, combination_count, policy, limits)?;
    let allocated = budget.min(full);
    if policy == AllocationPolicy::G2F1Mixed && combination_count > 0 && orientation_count > 0 {
        // Validate the heavy-atom contract before touching the provider.
        let seed_heavy_centroid = crate::surface::ligand_centroid_for_input(input)?;
        provider.validate(orientation_count, combination_count)?;
        let provider_digest = provider.digest();
        let slots = mixed_slots(
            input,
            orientation_count,
            combinations,
            allocated,
            provider,
            |oi, ci| {
                let combination = &combinations[ci];
                let (position, geometry_sha256) = crate::surface::placement_centroid_and_geometry(
                    input,
                    config,
                    seed_heavy_centroid,
                    orientation_values[oi].quaternion,
                    combination,
                )?;
                let mut query = provider.query_at(
                    combination,
                    oi,
                    ci,
                    position,
                    &candidate_key_for(input, combination),
                    Some(&geometry_sha256),
                )?;
                query.geometry_sha256 = Some(geometry_sha256);
                Ok(query)
            },
        )?;
        return Ok(AllocationPlan {
            slots,
            provider_digest,
            provider_query_count: provider.query_count(),
            provider_query_success_count: provider.query_success_count(),
            provider_snapshot_digest: provider.snapshot_digest(),
        });
    }
    let pairs = order_pairs(
        input,
        orientation_count,
        combinations,
        allocated,
        policy,
        provider,
    )?;
    let slots = pairs
        .into_iter()
        .map(|(orientation_index, combination_index)| AllocationSlot {
            orientation_index,
            combination_index,
            source: AllocationSource::Baseline,
            query: None,
        })
        .collect();
    Ok(AllocationPlan {
        slots,
        provider_digest: provider.digest(),
        provider_query_count: provider.query_count(),
        provider_query_success_count: provider.query_success_count(),
        provider_snapshot_digest: provider.snapshot_digest(),
    })
}

/// Compatibility pair view over the deterministic baseline policies.
///
/// This is used by the frozen G0/G1 replay tests. Production placement consumes
/// `plan()` so the exact-centroid query records are preserved.
#[cfg(test)]
pub(crate) fn order(
    input: &SearchInput,
    orientation_count: usize,
    combinations: &[AnchorCombination],
    budget: usize,
    policy: AllocationPolicy,
) -> Result<Vec<(usize, usize)>, SearchError> {
    let provider: Box<dyn ConstraintRegionProvider> = if policy == AllocationPolicy::G2F1Mixed {
        provider_from_env(
            input,
            &SearchConfig { orientation_count, ..SearchConfig::default() },
            combinations,
        )?
    } else {
        Box::new(UnknownProvider)
    };
    let combination_count = combinations.len();
    let full = orientation_count
        .checked_mul(combination_count)
        .ok_or_else(|| {
            SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "candidate slot count overflowed",
            )
        })?;
    let allocated = budget.min(full);
    if policy == AllocationPolicy::G2F1Mixed && orientation_count > 0 && combination_count > 0 {
        // Compatibility path only: test callers have no SearchConfig. The
        // provider contract is coordinate-keyed, so the default clearance only
        // changes the audited coordinate, never the selected rows.
        let config = SearchConfig {
            orientation_count,
            ..SearchConfig::default()
        };
        let orientation_values = crate::orientations(input.source_seed, orientation_count)?;
        let plan = plan_with_provider(
            input,
            &config,
            &orientation_values,
            combinations,
            budget,
            policy,
            provider.as_ref(),
        )?;
        return Ok(plan
            .slots
            .into_iter()
            .map(|slot| (slot.orientation_index, slot.combination_index))
            .collect());
    }
    order_pairs(
        input,
        orientation_count,
        combinations,
        allocated,
        policy,
        provider.as_ref(),
    )
}

fn order_pairs(
    input: &SearchInput,
    orientation_count: usize,
    combinations: &[AnchorCombination],
    allocated: usize,
    policy: AllocationPolicy,
    _provider: &dyn ConstraintRegionProvider,
) -> Result<Vec<(usize, usize)>, SearchError> {
    let combination_count = combinations.len();
    if policy == AllocationPolicy::BaselineG0
        || combination_count == 0
        || orientation_count == 0
    {
        return Ok(diagonal_order(allocated, orientation_count, combination_count));
    }
    let centroid = receptor_centroid(input);
    let full = orientation_count * combination_count;
    let mut scored: Vec<(usize, usize, f64)> = Vec::with_capacity(full);
    for oi in 0..orientation_count {
        for (ci, combination) in combinations.iter().enumerate() {
            scored.push((oi, ci, exposure(input, centroid, combination)));
        }
    }
    scored.sort_by(|a, b| {
        b.2.partial_cmp(&a.2)
            .unwrap_or(std::cmp::Ordering::Equal)
            .then(a.0.cmp(&b.0))
            .then(a.1.cmp(&b.1))
    });

    if policy == AllocationPolicy::ReceptorExposure {
        return Ok(scored
            .into_iter()
            .take(allocated)
            .map(|(oi, ci, _)| (oi, ci))
            .collect());
    }

    // G1_ORIENTATION_STRATIFIED: floor quota per orientation, remainder to the
    // lowest orientation indices, then round-robin emission.
    let base = allocated / orientation_count;
    let remainder = allocated % orientation_count;
    let quota = |oi: usize| base + usize::from(oi < remainder);
    let mut per_orientation: Vec<Vec<usize>> = vec![Vec::new(); orientation_count];
    for (oi, ci, _score) in scored {
        if per_orientation[oi].len() < quota(oi) {
            per_orientation[oi].push(ci);
        }
    }
    let mut out = Vec::with_capacity(allocated);
    let mut cursor = vec![0usize; orientation_count];
    loop {
        let mut emitted = false;
        for oi in 0..orientation_count {
            if cursor[oi] < per_orientation[oi].len() {
                out.push((oi, per_orientation[oi][cursor[oi]]));
                cursor[oi] += 1;
                emitted = true;
            }
        }
        if !emitted {
            break;
        }
    }
    out.truncate(allocated);
    Ok(out)
}

fn diagonal_order(
    allocated: usize,
    orientation_count: usize,
    combination_count: usize,
) -> Vec<(usize, usize)> {
    (0..allocated)
        .map(|slot_index| {
            let orientation_index = slot_index % orientation_count;
            let epoch = slot_index / orientation_count;
            let combination_index =
                ((orientation_index * combination_count) / orientation_count + epoch)
                    % combination_count;
            (orientation_index, combination_index)
        })
        .collect()
}

fn round_robin(group: &mut Vec<(usize, usize)>) -> Vec<(usize, usize)> {
    group.sort_unstable();
    let mut rows: std::collections::BTreeMap<usize, Vec<usize>> = std::collections::BTreeMap::new();
    for &(oi, ci) in group.iter() {
        rows.entry(oi).or_default().push(ci);
    }
    let max_rows = rows.values().map(Vec::len).max().unwrap_or(0);
    let mut out = Vec::with_capacity(group.len());
    for row in 0..max_rows {
        for (_oi, list) in rows.iter() {
            if let Some(ci) = list.get(row) {
                out.push((*_oi, *ci));
            }
        }
    }
    out
}

/// Mixed G0/F1 allocator.
///
/// Every provider judgement is produced by the supplied `query` closure, which
/// computes the exact candidate centroid before calling the provider. The
/// returned slots therefore own the actual queried coordinates; the manifest is
/// a pure projection and never issues a second provider call.
fn mixed_slots<F>(
    input: &SearchInput,
    orientation_count: usize,
    combinations: &[AnchorCombination],
    allocated: usize,
    provider: &dyn ConstraintRegionProvider,
    mut query: F,
) -> Result<Vec<AllocationSlot>, SearchError>
where
    F: FnMut(usize, usize) -> Result<AllocationQuery, SearchError>,
{
    if !provider.available() {
        return Err(SearchError::new(
            SearchErrorCode::AllocationOverflow,
            "G2 provider unavailable: fail closed (no silent G0 fallback)",
        ));
    }
    let combination_count = combinations.len();
    if allocated == 0 || orientation_count == 0 || combination_count == 0 {
        return Ok(Vec::new());
    }
    let keep = allocated / 2;
    // Canonical combination order: enumeration order must not change allocation.
    let mut canonical: Vec<usize> = (0..combination_count).collect();
    // Must match the generator's canonical combination order
    // (anchors.rs): surface id first, then ligand anchor id, then secondary pair.
    let surface_id = |ci: usize| input.surface_samples[combinations[ci].primary.surface_index].id;
    let anchor_id = |ci: usize| input.ligand_anchors[combinations[ci].primary.ligand_anchor_index].id;
    let pair_ids = |p: crate::anchors::AnchorPair| {
        (
            input.surface_samples[p.surface_index].id,
            input.ligand_anchors[p.ligand_anchor_index].id,
        )
    };
    canonical.sort_by_key(|i| {
        let c = &combinations[*i];
        (surface_id(*i), anchor_id(*i), c.secondary.map(pair_ids))
    });
    let mut seen = std::collections::BTreeSet::new();
    for i in 0..combination_count {
        let c = &combinations[canonical[i]];
        let key = (
            surface_id(canonical[i]),
            anchor_id(canonical[i]),
            c.secondary.map(pair_ids),
        );
        if !seen.insert(key) {
            return Err(SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "duplicate candidate key in allocation universe",
            ));
        }
    }
    // G0 prefix is also defined over the canonical combination order, so a
    // caller-side enumeration permutation cannot change the allocated set.
    let g0 = diagonal_order(allocated, orientation_count, combination_count);
    let mut out: Vec<AllocationSlot> = Vec::with_capacity(allocated);
    let mut mask = vec![false; orientation_count * combination_count];
    for &(oi, k) in g0[..keep].iter() {
        mask[oi * combination_count + k] = true;
        let ci = canonical[k];
        let judgement = query(oi, ci)?;
        out.push(AllocationSlot {
            orientation_index: oi,
            combination_index: ci,
            source: AllocationSource::G0Reserved,
            query: Some(judgement),
        });
    }
    // First integrated policy: only FEASIBLE candidates enter the F1 half.
    // UNRESOLVED/UNKNOWN/INFEASIBLE are never consumed as F1 evidence; their
    // coverage comes from the preserved G0 prefix and the deterministic fill.
    let mut records: std::collections::BTreeMap<(usize, usize), AllocationQuery> =
        std::collections::BTreeMap::new();
    let mut feasible: Vec<(usize, usize)> = Vec::new();
    for oi in 0..orientation_count {
        for k in 0..combination_count {
            if mask[oi * combination_count + k] {
                continue;
            }
            let ci = canonical[k];
            let judgement = query(oi, ci)?;
            if judgement.status == RegionStatus::Feasible {
                feasible.push((oi, k));
            }
            records.insert((oi, k), judgement);
        }
    }
    for (oi, k) in round_robin(&mut feasible) {
        if out.len() >= allocated {
            break;
        }
        let ci = canonical[k];
        let judgement = records.get(&(oi, k)).cloned().ok_or_else(|| {
            SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "G2 feasible judgement missing from query record",
            )
        })?;
        out.push(AllocationSlot {
            orientation_index: oi,
            combination_index: ci,
            source: AllocationSource::F1Selected,
            query: Some(judgement),
        });
    }
    // G0_DETERMINISTIC_FILL: never fall short of the exact budget.
    if out.len() < allocated {
        for &(oi, k) in g0.iter().skip(keep) {
            if out.len() >= allocated {
                break;
            }
            let ci = canonical[k];
            if out
                .iter()
                .any(|slot| slot.orientation_index == oi && slot.combination_index == ci)
            {
                continue;
            }
            let judgement = records.get(&(oi, k)).cloned().ok_or_else(|| {
                SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "G2 fill judgement missing from query record",
                )
            })?;
            out.push(AllocationSlot {
                orientation_index: oi,
                combination_index: ci,
                source: AllocationSource::G0Fill,
                query: Some(judgement),
            });
        }
    }
    Ok(out)
}

#[cfg(test)]
mod g2_checks {
    use std::path::PathBuf;
    use std::sync::atomic::AtomicU64;

    use super::*;
    use crate::anchors::AnchorPair;
    use crate::model::{AnchorId, AnchorKind, LigandAnchor, SurfaceId, SurfaceSample};

    /// Each fixture gets its own directory: shared file names under the system
    /// temp dir made concurrent tests with equal payloads race on one path.
    fn scratch_join(name: impl AsRef<std::path::Path>) -> PathBuf {
        static SEQ: AtomicU64 = AtomicU64::new(0);
        let directory = std::env::temp_dir().join(format!(
            "o24-g2-{}-{}",
            std::process::id(),
            SEQ.fetch_add(1, std::sync::atomic::Ordering::Relaxed)
        ));
        std::fs::create_dir_all(&directory).expect("scratch directory");
        directory.join(name)
    }

    struct Fixture {
        feasible_surfaces: Vec<usize>,
    }

    impl ConstraintRegionProvider for Fixture {
        fn query_at(
            &self,
            combination: &AnchorCombination,
            _oi: usize,
            _ci: usize,
            position: Vec3,
            _candidate_key: &str,
            geometry_sha256: Option<&str>,
        ) -> Result<AllocationQuery, SearchError> {
            Ok(AllocationQuery {
                position,
                status: if self.feasible_surfaces.contains(&combination.primary.surface_index) {
                    RegionStatus::Feasible
                } else {
                    RegionStatus::Unknown
                },
                region_id: None,
                geometry_sha256: None,
            })
        }
    }

    fn combination(surface_index: usize) -> AnchorCombination {
        AnchorCombination {
            primary: AnchorPair {
                ligand_anchor_index: 0,
                surface_index,
            },
            secondary: None,
        }
    }

    fn input(surface_count: usize) -> SearchInput {
        SearchInput {
            legacy_all_atom_centroid: true,
            ligand_atomic_numbers: Vec::new(),
            centroid_atom_indices: None,
            source_seed: [7u8; 32],
            ligand_atoms: vec![crate::model::LigandAtom {
                position_angstrom: Vec3::new(0.0, 0.0, 0.0),
                vdw_radius_angstrom: 1.7,
                epsilon_kcal_per_mol: 0.2,
                charge_elementary: 0.0,
            }],
            ligand_anchors: vec![LigandAnchor {
                id: AnchorId(0),
                atom_index: 0,
                direction: Vec3::new(1.0, 0.0, 0.0),
                kind: AnchorKind::HydrogenBondAcceptor,
            }],
            surface_samples: (0..surface_count)
                .map(|i| SurfaceSample {
                    id: SurfaceId(i as u32),
                    position_angstrom: Vec3::new(8.0 + i as f64, i as f64 * 0.5, 0.0),
                    outward_normal: Vec3::new(1.0, 0.0, 0.0),
                    anchor_kind: AnchorKind::HydrogenBondAcceptor,
                })
                .collect(),
            receptor_atoms: vec![crate::model::ReceptorAtom {
                position_angstrom: Vec3::new(-8.0, 0.0, 0.0),
                vdw_radius_angstrom: 1.7,
                epsilon_kcal_per_mol: 0.2,
                charge_elementary: 0.0,
            }],
        }
    }

    fn combos(n: usize) -> Vec<AnchorCombination> {
        (0..n).map(combination).collect()
    }

    fn plan_result(
        input: &SearchInput,
        orientation_count: usize,
        combinations: &[AnchorCombination],
        budget: usize,
        provider: &dyn ConstraintRegionProvider,
    ) -> Result<AllocationPlan, SearchError> {
        let config = SearchConfig {
            orientation_count,
            ..SearchConfig::default()
        };
        let orientation_values = crate::orientations(input.source_seed, orientation_count)?;
        plan_with_provider(
            input,
            &config,
            &orientation_values,
            combinations,
            budget,
            AllocationPolicy::G2F1Mixed,
            provider,
        )
    }

    fn plan_of(
        input: &SearchInput,
        orientation_count: usize,
        combinations: &[AnchorCombination],
        budget: usize,
        provider: &dyn ConstraintRegionProvider,
    ) -> AllocationPlan {
        plan_result(input, orientation_count, combinations, budget, provider).unwrap()
    }

    fn order_with_provider(
        input: &SearchInput,
        orientation_count: usize,
        combinations: &[AnchorCombination],
        budget: usize,
        _policy: AllocationPolicy,
        provider: &dyn ConstraintRegionProvider,
    ) -> Result<Vec<(usize, usize)>, SearchError> {
        plan_result(input, orientation_count, combinations, budget, provider).map(|plan| {
            plan.slots
                .into_iter()
                .map(|slot| (slot.orientation_index, slot.combination_index))
                .collect()
        })
    }

    #[test]
    fn s01_g0_replay_is_exact() {
        let input = input(32);
        let c = combos(32);
        let g0 = order(&input, 64, &c, 1024, AllocationPolicy::BaselineG0).unwrap();
        let mixed = order_with_provider(
            &input,
            64,
            &c,
            1024,
            AllocationPolicy::G2F1Mixed,
            &Fixture { feasible_surfaces: vec![] },
        )
        .unwrap();
        assert_eq!(mixed.len(), 1024);
        assert_eq!(&mixed[..512], &g0[..512]);
    }

    #[test]
    fn s02_exact_budget_and_unique() {
        let input = input(32);
        let c = combos(32);
        let out = order_with_provider(&input, 64, &c, 1024, AllocationPolicy::G2F1Mixed, &Fixture { feasible_surfaces: vec![0] }).unwrap();
        assert_eq!(out.len(), 1024);
        let mut sorted = out.clone();
        sorted.sort_unstable();
        sorted.dedup();
        assert_eq!(sorted.len(), out.len());
    }

    #[test]
    fn s03_feasible_first() {
        let input = input(32);
        let c = combos(32);
        let out = order_with_provider(&input, 64, &c, 64, AllocationPolicy::G2F1Mixed, &Fixture { feasible_surfaces: vec![0] }).unwrap();
        // 32 G0 prefix + 32 F1 slots; feasible surfaces must dominate the F1 half.
        let f1 = &out[32..];
        assert!(f1.iter().all(|(_, ci)| *ci == 0), "feasible-only universe expected");
    }

    #[test]
    fn s04_shortfall_fills_deterministically() {
        let input = input(2);
        let c = combos(2);
        let out = order_with_provider(&input, 2, &c, 8, AllocationPolicy::G2F1Mixed, &Fixture { feasible_surfaces: vec![] }).unwrap();
        assert_eq!(out.len(), 4); // full universe is 2*2
        let again = order_with_provider(&input, 2, &c, 8, AllocationPolicy::G2F1Mixed, &Fixture { feasible_surfaces: vec![] }).unwrap();
        assert_eq!(out, again);
    }

    #[test]
    fn s05_missing_provider_fails_closed() {
        let input = input(8);
        let c = combos(8);
        let err = order_with_provider(&input, 64, &c, 1024, AllocationPolicy::G2F1Mixed, &UnknownProvider).unwrap_err();
        assert_eq!(err.code(), SearchErrorCode::AllocationOverflow);
        assert!(err.detail().contains("provider unavailable"));
    }

    #[test]
    fn s06_manifest_strata() {
        let input = input(32);
        let c = combos(32);
        let provider = Fixture { feasible_surfaces: vec![0] };
        let plan = plan_of(&input, 64, &c, 1024, &provider);
        let entries = manifest(&input, &c, &plan).unwrap();
        assert_eq!(entries.len(), 1024);
        assert_eq!(entries.iter().filter(|e| e.allocation_source == "G0_RESERVED").count(), 512);
        assert!(entries.iter().any(|e| e.allocation_source == "F1_SELECTED"));
        assert!(entries.iter().any(|e| e.region == RegionStatus::Feasible));
        assert!(entries.iter().all(|e| e.position_kind == "EXACT_CENTROID"));
        assert!(entries.iter().all(|e| e.query_position.expect("queried slot").x.is_finite()));
    }

    #[test]
    fn s07_repeat_is_deterministic() {
        let input = input(32);
        let c = combos(32);
        let a = order_with_provider(&input, 64, &c, 1024, AllocationPolicy::G2F1Mixed, &Fixture { feasible_surfaces: vec![0, 1] }).unwrap();
        let b = order_with_provider(&input, 64, &c, 1024, AllocationPolicy::G2F1Mixed, &Fixture { feasible_surfaces: vec![0, 1] }).unwrap();
        assert_eq!(a, b);
    }

    #[test]
    fn s08_empty_provider_falls_back_to_g0_fill() {
        let input = input(32);
        let c = combos(32);
        let g0 = order(&input, 64, &c, 1024, AllocationPolicy::BaselineG0).unwrap();
        let out = order_with_provider(&input, 64, &c, 1024, AllocationPolicy::G2F1Mixed, &Fixture { feasible_surfaces: vec![] }).unwrap();
        assert_eq!(&out[..512], &g0[..512]);
        assert_eq!(out.len(), 1024);
    }

    #[test]
    fn s09_status_order_is_feasible_unresolved_unknown() {
        struct Ranked;
        impl ConstraintRegionProvider for Ranked {
            fn query_at(
                &self,
                combination: &AnchorCombination,
                _oi: usize,
                _ci: usize,
                position: Vec3,
                _candidate_key: &str,
                geometry_sha256: Option<&str>,
            ) -> Result<AllocationQuery, SearchError> {
                Ok(AllocationQuery {
                    position,
                    status: match combination.primary.surface_index % 3 {
                        0 => RegionStatus::Feasible,
                        1 => RegionStatus::Unresolved,
                        _ => RegionStatus::Unknown,
                    },
                    region_id: None,
                    geometry_sha256: geometry_sha256.map(str::to_string),
                })
            }
        }
        let input = input(3);
        let c = combos(3);
        let out = order_with_provider(&input, 8, &c, 16, AllocationPolicy::G2F1Mixed, &Ranked).unwrap();
        assert_eq!(out.len(), 16);
        let f1 = &out[8..];
        let ranks: Vec<u8> = f1
            .iter()
            .map(|(_, ci)| match ci % 3 { 0 => 0u8, 1 => 1, _ => 2 })
            .collect();
        assert!(ranks.windows(2).all(|w| w[0] <= w[1]), "F1 half must be rank ordered");
    }

    #[test]
    fn s10_policy_ids_and_default_are_stable() {
        assert_eq!(AllocationPolicy::BaselineG0.id(), "G0_BASELINE");
        assert_eq!(AllocationPolicy::G2F1Mixed.id(), "G2_F1_MIXED");
        std::env::remove_var("B3G_ALLOCATION_POLICY");
        assert_eq!(AllocationPolicy::from_env(), AllocationPolicy::BaselineG0);
    }
    #[test]
    fn s11_odd_budget_splits_deterministically() {
        let input = input(32);
        let c = combos(32);
        let out = order_with_provider(&input, 64, &c, 7, AllocationPolicy::G2F1Mixed, &Fixture { feasible_surfaces: vec![0] }).unwrap();
        assert_eq!(out.len(), 7);
        let again = order_with_provider(&input, 64, &c, 7, AllocationPolicy::G2F1Mixed, &Fixture { feasible_surfaces: vec![0] }).unwrap();
        assert_eq!(out, again);
    }

    #[test]
    fn s12_more_orientations_than_slots() {
        let input = input(4);
        let c = combos(4);
        let out = order_with_provider(&input, 16, &c, 5, AllocationPolicy::G2F1Mixed, &Fixture { feasible_surfaces: vec![0] }).unwrap();
        assert_eq!(out.len(), 5);
        let mut uniq = out.clone();
        uniq.sort_unstable();
        uniq.dedup();
        assert_eq!(uniq.len(), out.len());
    }

    #[test]
    fn s13_g0_prefix_rows_per_orientation() {
        let input = input(32);
        let c = combos(32);
        let out = order_with_provider(&input, 64, &c, 1024, AllocationPolicy::G2F1Mixed, &Fixture { feasible_surfaces: vec![] }).unwrap();
        let mut per = std::collections::BTreeMap::new();
        for (oi, _) in &out[..512] {
            *per.entry(*oi).or_insert(0usize) += 1;
        }
        assert_eq!(per.len(), 64);
        assert!(per.values().all(|v| *v == 8));
    }

    #[test]
    fn s14_manifest_rejects_non_finite_geometry() {
        let input = input(8);
        let c = combos(8);
        let provider = Fixture { feasible_surfaces: vec![] };
        let mut plan = plan_of(&input, 64, &c, 16, &provider);
        plan.slots[0].query = Some(AllocationQuery {
            position: Vec3::new(f64::NAN, 0.0, 0.0),
            status: RegionStatus::Feasible,
            region_id: None,
            geometry_sha256: None,
        });
        let err = manifest(&input, &c, &plan).unwrap_err();
        assert!(err.detail().contains("not finite"));
    }

    fn key_of(combinations: &[AnchorCombination], oi: usize, ci: usize) -> (usize, usize, usize, Option<(usize, usize)>) {
        let c = &combinations[ci];
        (
            oi,
            c.primary.ligand_anchor_index,
            c.primary.surface_index,
            c.secondary.map(|s| (s.ligand_anchor_index, s.surface_index)),
        )
    }

    #[test]
    fn s15_combination_enumeration_permutation_is_irrelevant_for_f1() {
        let input = input(32);
        let forward = combos(32);
        let mut reversed = forward.clone();
        reversed.reverse();
        let a = order_with_provider(&input, 64, &forward, 64, AllocationPolicy::G2F1Mixed, &Fixture { feasible_surfaces: vec![0, 1, 2] }).unwrap();
        let b = order_with_provider(&input, 64, &reversed, 64, AllocationPolicy::G2F1Mixed, &Fixture { feasible_surfaces: vec![0, 1, 2] }).unwrap();
        let half = a.len() / 2;
        let mut ka: Vec<_> = a[half..].iter().map(|(oi, ci)| key_of(&forward, *oi, *ci)).collect();
        let mut kb: Vec<_> = b[half..].iter().map(|(oi, ci)| key_of(&reversed, *oi, *ci)).collect();
        ka.sort();
        kb.sort();
        assert_eq!(ka, kb);
    }

    #[test]
    fn s16_duplicate_candidate_key_is_rejected() {
        let input = input(4);
        let dup = vec![combination(0), combination(0), combination(1), combination(2)];
        let err = order_with_provider(&input, 4, &dup, 8, AllocationPolicy::G2F1Mixed, &Fixture { feasible_surfaces: vec![0] }).unwrap_err();
        assert!(err.detail().contains("duplicate candidate key"));
    }

    #[test]
    fn s17_manifest_does_not_change_allocation() {
        let input = input(32);
        let c = combos(32);
        let provider = Fixture { feasible_surfaces: vec![0] };
        let a = order_with_provider(&input, 64, &c, 64, AllocationPolicy::G2F1Mixed, &provider).unwrap();
        let plan = plan_of(&input, 64, &c, 64, &provider);
        let m = manifest(&input, &c, &plan).unwrap();
        assert_eq!(m.len(), a.len());
        let b = order_with_provider(&input, 64, &c, 64, AllocationPolicy::G2F1Mixed, &provider).unwrap();
        assert_eq!(a, b);
    }

    #[test]
    fn s18_g0_prefix_uses_generator_canonical_order() {
        // Surface ids deliberately reversed relative to array index.
        let mut input = input(8);
        for (i, sample) in input.surface_samples.iter_mut().enumerate() {
            sample.id = crate::SurfaceId((7 - i) as u32);
        }
        let c = combos(8);
        let mixed = order_with_provider(
            &input,
            4,
            &c,
            64,
            AllocationPolicy::G2F1Mixed,
            &Fixture { feasible_surfaces: vec![] },
        )
        .unwrap();
        // Canonical order is surface-id ascending: indices 7,6,...,0.
        let mut expected: Vec<usize> = (0..8).rev().collect();
        let mut g0 = diagonal_order(64, 4, 8);
        let mut canon = Vec::new();
        for &(oi, k) in g0.iter() {
            canon.push((oi, expected[k]));
        }
        assert_eq!(&mixed[..32], &canon[..32]);
        expected.clear();
        g0.clear();
    }

    #[test]
    fn s19_snapshot_provider_fails_closed() {
        let payload = "0 0 0 -1 1.0 2.0 3.0\n0 1 3 -1 4.0 5.0 6.0";
        let digest = sha256_hex(payload.as_bytes());
        let path = scratch_join("b3g_snapshot_s19.txt");
        std::fs::write(&path, format!("digest {digest}\n{payload}\n")).unwrap();
        let provider = SnapshotProvider::load(path.to_str().unwrap()).unwrap();
        assert!(provider.available());
        assert_eq!(provider.digest(), digest);
        assert_eq!(provider.status_at(0, 0).unwrap(), RegionStatus::Feasible);
        assert_eq!(provider.status_at(0, 1).unwrap(), RegionStatus::Unknown);
        assert!(provider.status_at(0, 2).is_err());
        assert!(provider.validate_universe(1, 2).is_ok());
        assert!(provider.validate_universe(2, 2).is_err());
        let bad = scratch_join("b3g_snapshot_s19_bad.txt");
        std::fs::write(&bad, "0 0 9 -1 0 0 0\n").unwrap();
        assert!(SnapshotProvider::load(bad.to_str().unwrap()).is_err());
        let _ = std::fs::remove_file(path);
        let _ = std::fs::remove_file(bad);
    }

    #[test]
    fn s20_snapshot_digest_mismatch_is_rejected() {
        let payload = "0 0 0 -1 1.0 2.0 3.0";
        let path = scratch_join("b3g_snapshot_s20.txt");
        std::fs::write(&path, format!("digest {}\n{payload}\n", "0".repeat(64))).unwrap();
        assert!(SnapshotProvider::load(path.to_str().unwrap()).is_err());
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn s21_snapshot_duplicate_key_is_rejected() {
        let payload = "0 0 0 -1 1.0 2.0 3.0\n0 0 1 -1 1.0 2.0 3.0";
        let digest = sha256_hex(payload.as_bytes());
        let path = scratch_join("b3g_snapshot_s21.txt");
        std::fs::write(&path, format!("digest {digest}\n{payload}\n")).unwrap();
        assert!(SnapshotProvider::load(path.to_str().unwrap()).is_err());
        let _ = std::fs::remove_file(path);
    }

    fn snapshot_file(
        input: &SearchInput,
        orientation_count: usize,
        combinations: &[AnchorCombination],
        rows: &[(usize, usize, u8)],
    ) -> std::path::PathBuf {
        let config = SearchConfig {
            orientation_count,
            ..SearchConfig::default()
        };
        let orientation_values = crate::orientations(input.source_seed, orientation_count).unwrap();
        let seed_centroid = crate::surface::ligand_centroid(input);
        let payload = rows
            .iter()
            .map(|(oi, ci, st)| {
                let position = crate::surface::placement_centroid(
                    input,
                    &config,
                    seed_centroid,
                    orientation_values[*oi].quaternion,
                    &combinations[*ci],
                )
                .unwrap();
                format!(
                    "{oi} {ci} {st} -1 {:.12} {:.12} {:.12}",
                    position.x, position.y, position.z
                )
            })
            .collect::<Vec<_>>()
            .join("\n");
        let digest = sha256_hex(payload.as_bytes());
        let path = scratch_join(format!("b3g_snap_{}", &digest[..12]));
        std::fs::write(&path, format!("digest {digest}\n{payload}\n")).unwrap();
        path
    }

    #[test]
    fn s24_snapshot_line_order_is_irrelevant() {
        let input = input(4);
        let c = combos(4);
        let mut rows: Vec<(usize, usize, u8)> =
            (0..2).flat_map(|oi| (0..4).map(move |ci| (oi, ci, 0u8))).collect();
        let forward = snapshot_file(&input, 2, &c, &rows);
        rows.reverse();
        let reversed = snapshot_file(&input, 2, &c, &rows);
        let a = SnapshotProvider::load(forward.to_str().unwrap()).unwrap();
        let b = SnapshotProvider::load(reversed.to_str().unwrap()).unwrap();
        let oa = order_with_provider(&input, 2, &c, 8, AllocationPolicy::G2F1Mixed, &a).unwrap();
        let ob = order_with_provider(&input, 2, &c, 8, AllocationPolicy::G2F1Mixed, &b).unwrap();
        assert_eq!(oa, ob);
        let mut ea = manifest(&input, &c, &plan_of(&input, 2, &c, 8, &a)).unwrap();
        let mut eb = manifest(&input, &c, &plan_of(&input, 2, &c, 8, &b)).unwrap();
        for entry in ea.iter_mut().chain(eb.iter_mut()) {
            entry.provider_digest.clear();
            entry.provider_snapshot_digest.clear();
        }
        assert_eq!(ea, eb);
    }

    #[test]
    fn s31_snapshot_provider_binds_status_to_exact_coordinate() {
        let input = input(4);
        let c = combos(4);
        let rows = vec![(0usize, 0usize, 0u8)];
        let path = snapshot_file(&input, 1, &c, &rows);
        let provider = SnapshotProvider::load(path.to_str().unwrap()).unwrap();
        let config = SearchConfig {
            orientation_count: 1,
            ..SearchConfig::default()
        };
        let orientation = crate::orientations(input.source_seed, 1).unwrap();
        let seed_centroid = crate::surface::ligand_centroid_for_input(&input).unwrap();
        let exact = crate::surface::placement_centroid(
            &input,
            &config,
            seed_centroid,
            orientation[0].quaternion,
            &c[0],
        )
        .unwrap();
        assert_eq!(
            provider
                .query_at(&c[0], 0, 0, exact, "ligand:s0:-", None)
                .unwrap()
                .status,
            RegionStatus::Feasible
        );
        let mismatched = Vec3::new(exact.x + 1.0e-3, exact.y, exact.z);
        assert!(
            provider.query_at(&c[0], 0, 0, mismatched, "ligand:s0:-", None).is_err(),
            "a snapshot status must not be returned for a different query coordinate"
        );
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn s25_odd_budget_and_short_slot_contract() {
        let input = input(4);
        let c = combos(4);
        let a = order_with_provider(&input, 3, &c, 5, AllocationPolicy::G2F1Mixed, &Fixture { feasible_surfaces: vec![0] }).unwrap();
        assert_eq!(a.len(), 5);
        assert_eq!(a.iter().map(|(o, i)| (*o, *i)).collect::<std::collections::BTreeSet<_>>().len(), 5);
        let b = order_with_provider(&input, 3, &c, 2, AllocationPolicy::G2F1Mixed, &Fixture { feasible_surfaces: vec![0] }).unwrap();
        assert_eq!(b.len(), 2);
    }



    #[test]
    fn d1_bounded_read_accepts_exact_limit_and_rejects_limit_plus_one() {
        let input = input(4);
        let c = combos(4);
        let path = snapshot_file(&input, 1, &c, &[(0, 0, 0)]);
        let bytes = std::fs::read(&path).unwrap().len();
        let exact = AllocationLimits {
            max_snapshot_bytes: bytes,
            ..PRODUCTION_LIMITS
        };
        assert!(SnapshotProvider::load_with_limits(path.to_str().unwrap(), exact, None, None).is_ok());
        let short = AllocationLimits {
            max_snapshot_bytes: bytes - 1,
            ..PRODUCTION_LIMITS
        };
        assert!(SnapshotProvider::load_with_limits(path.to_str().unwrap(), short, None, None).is_err());
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn d1_snapshot_record_cap_boundary_is_enforced() {
        let input = input(4);
        let c = combos(4);
        let rows = vec![(0usize, 0usize, 0u8), (0usize, 1usize, 0u8)];
        let path = snapshot_file(&input, 1, &c, &rows);
        let two = AllocationLimits {
            max_snapshot_records: 2,
            ..PRODUCTION_LIMITS
        };
        assert!(SnapshotProvider::load_with_limits(path.to_str().unwrap(), two, None, None).is_ok());
        let one = AllocationLimits {
            max_snapshot_records: 1,
            ..PRODUCTION_LIMITS
        };
        assert!(SnapshotProvider::load_with_limits(path.to_str().unwrap(), one, None, None).is_err());
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn d1_universe_admission_uses_checked_multiplication_and_cap() {
        let exact = AllocationLimits {
            max_provider_queries: 6,
            ..PRODUCTION_LIMITS
        };
        assert_eq!(admit_universe(2, 3, AllocationPolicy::G2F1Mixed, exact).unwrap(), 6);
        let short = AllocationLimits {
            max_provider_queries: 5,
            ..PRODUCTION_LIMITS
        };
        assert!(admit_universe(2, 3, AllocationPolicy::G2F1Mixed, short).is_err());
        assert!(admit_universe(usize::MAX, 2, AllocationPolicy::G2F1Mixed, PRODUCTION_LIMITS).is_err());
        assert_eq!(
            admit_universe(2, 3, AllocationPolicy::BaselineG0, short).unwrap(),
            6
        );
    }

    #[test]
    fn d1_provider_query_attempt_counter_distinguishes_success() {
        let input = input(4);
        let c = combos(4);
        let path = snapshot_file(&input, 1, &c, &[(0, 0, 0)]);
        let provider = SnapshotProvider::load(path.to_str().unwrap()).unwrap();
        let config = SearchConfig {
            orientation_count: 1,
            ..SearchConfig::default()
        };
        let orientation = crate::orientations(input.source_seed, 1).unwrap();
        let seed = crate::surface::ligand_centroid_for_input(&input).unwrap();
        let exact = crate::surface::placement_centroid(
            &input,
            &config,
            seed,
            orientation[0].quaternion,
            &c[0],
        )
        .unwrap();
        assert!(provider.query_at(&c[0], 0, 0, exact, "ligand:s0:-", None).is_ok());
        assert!(provider
            .query_at(&c[0], 0, 0, Vec3::new(exact.x + 1.0e-3, exact.y, exact.z), "ligand:s0:-", None)
            .is_err());
        assert_eq!(provider.query_count(), 2);
        assert_eq!(provider.query_success_count(), 1);
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn d2_strict_v2_rejects_unknown_duplicate_and_missing_key() {
        let input = input(4);
        let c = combos(4);
        let config = SearchConfig {
            orientation_count: 1,
            ..SearchConfig::default()
        };
        let rows = vec![(0usize, 0usize, 0u8)];
        let (path, identity) = snapshot_file_bound(&input, &config, &c, &rows);
        let text = std::fs::read_to_string(&path).unwrap();
        assert!(SnapshotProvider::load_bound(path.to_str().unwrap(), &identity).is_ok());

        let unknown = format!("bogus header\n{text}");
        let p = scratch_join("b3g_d2_unknown.txt");
        std::fs::write(&p, unknown).unwrap();
        assert!(SnapshotProvider::load_bound(p.to_str().unwrap(), &identity).is_err());

        let duplicate = text.replacen(
            &format!("identity_input {}\n", identity.search_input_sha256),
            &format!("identity_input {}\nidentity_input {}\n", identity.search_input_sha256, identity.search_input_sha256),
            1,
        );
        let p = scratch_join("b3g_d2_duplicate.txt");
        std::fs::write(&p, duplicate).unwrap();
        assert!(SnapshotProvider::load_bound(p.to_str().unwrap(), &identity).is_err());

        let mut lines: Vec<String> = text.lines().map(str::to_string).collect();
        if let Some(row) = lines.iter_mut().find(|line| line.starts_with("0 0 ")) {
            let mut fields: Vec<&str> = row.split_whitespace().collect();
            fields.pop();
            *row = fields.join(" ");
        }
        let p = scratch_join("b3g_d2_nokey.txt");
        std::fs::write(&p, lines.join("\n")).unwrap();
        assert!(SnapshotProvider::load_bound(p.to_str().unwrap(), &identity).is_err());
        for p in [p] { let _ = std::fs::remove_file(p); }
    }

    #[test]
    fn d2_expected_snapshot_digest_mismatch_is_rejected() {
        let input = input(4);
        let c = combos(4);
        let config = SearchConfig {
            orientation_count: 1,
            ..SearchConfig::default()
        };
        let (path, identity) = snapshot_file_bound(&input, &config, &c, &[(0, 0, 0)]);
        let wrong = "00".repeat(32);
        assert!(SnapshotProvider::load_bound_checked(path.to_str().unwrap(), &identity, Some(&wrong)).is_err());
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn d2_missing_or_unsupported_version_and_identity_are_rejected() {
        let input = input(4);
        let c = combos(4);
        let config = SearchConfig {
            orientation_count: 1,
            ..SearchConfig::default()
        };
        let (path, identity) = snapshot_file_bound(&input, &config, &c, &[(0, 0, 0)]);
        let text = std::fs::read_to_string(&path).unwrap();
        let no_version = text
            .lines()
            .filter(|line| !line.starts_with("snapshot_version "))
            .collect::<Vec<_>>()
            .join("\n");
        let p = scratch_join("b3g_d2_noversion.txt");
        std::fs::write(&p, no_version).unwrap();
        assert!(SnapshotProvider::load_bound(p.to_str().unwrap(), &identity).is_err());

        let v3 = text.replacen("snapshot_version 2", "snapshot_version 3", 1);
        let p = scratch_join("b3g_d2_v3.txt");
        std::fs::write(&p, v3).unwrap();
        assert!(SnapshotProvider::load_bound(p.to_str().unwrap(), &identity).is_err());

        let no_identity = text
            .lines()
            .filter(|line| !line.starts_with("identity_centroid "))
            .collect::<Vec<_>>()
            .join("\n");
        let p = scratch_join("b3g_d2_noidentity.txt");
        std::fs::write(&p, no_identity).unwrap();
        assert!(SnapshotProvider::load_bound(p.to_str().unwrap(), &identity).is_err());
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn d2_expected_snapshot_digest_detects_header_tampering() {
        let input = input(4);
        let c = combos(4);
        let config = SearchConfig {
            orientation_count: 1,
            ..SearchConfig::default()
        };
        let (path, identity) = snapshot_file_bound(&input, &config, &c, &[(0, 0, 0)]);
        let provider = SnapshotProvider::load_bound(path.to_str().unwrap(), &identity).unwrap();
        let integrity = provider.integrity();
        assert_eq!(integrity.row_digest, provider.digest());
        let text = std::fs::read_to_string(&path).unwrap();
        let tampered = text.replacen(
            &identity.search_config_sha256,
            &"11".repeat(32),
            1,
        );
        let p = scratch_join("b3g_d2_tampered_header.txt");
        std::fs::write(&p, tampered).unwrap();
        assert!(SnapshotProvider::load_bound_checked(
            p.to_str().unwrap(),
            &identity,
            Some(&integrity.snapshot_digest)
        )
        .is_err());
        let _ = std::fs::remove_file(path);
        let _ = std::fs::remove_file(p);
    }

    #[test]
    fn d4_coordinate_tolerance_boundary_is_strict() {
        let input = input(4);
        let c = combos(4);
        let config = SearchConfig {
            orientation_count: 1,
            ..SearchConfig::default()
        };
        let path = snapshot_file(&input, 1, &c, &[(0, 0, 0)]);
        let provider = SnapshotProvider::load(path.to_str().unwrap()).unwrap();
        let orientation = crate::orientations(input.source_seed, 1).unwrap();
        let seed = crate::surface::ligand_centroid_for_input(&input).unwrap();
        let exact = crate::surface::placement_centroid(
            &input,
            &config,
            seed,
            orientation[0].quaternion,
            &c[0],
        )
        .unwrap();
        let inside = Vec3::new(
            exact.x + EXACT_CENTROID_TOLERANCE_ANGSTROM * 0.999,
            exact.y,
            exact.z,
        );
        let outside = Vec3::new(
            exact.x + EXACT_CENTROID_TOLERANCE_ANGSTROM * 1.001,
            exact.y,
            exact.z,
        );
        assert!(provider.query_at(&c[0], 0, 0, inside, "ligand:s0:-", None).is_ok());
        assert!(provider.query_at(&c[0], 0, 0, outside, "ligand:s0:-", None).is_err());
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn d1_g0_and_g1_ignore_g2_query_cap() {
        let input = input(4);
        let c = combos(4);
        let orientations = crate::orientations(input.source_seed, 2).unwrap();
        let tiny = AllocationLimits {
            max_provider_queries: 1,
            ..PRODUCTION_LIMITS
        };
        for policy in [AllocationPolicy::BaselineG0, AllocationPolicy::ReceptorExposure] {
            let plan = plan_with_provider_limits(
                &input,
                &SearchConfig { orientation_count: 2, ..SearchConfig::default() },
                &orientations,
                &c,
                4,
                policy,
                &UnknownProvider,
                tiny,
            )
            .unwrap();
            assert_eq!(plan.slots.len(), 4);
            assert_eq!(plan.provider_query_count, 0);
        }
    }

    #[test]
    fn d1_g2_admission_precedes_provider_load() {
        let input = input(4);
        let c = combos(4);
        let orientations = crate::orientations(input.source_seed, 2).unwrap();
        let tiny = AllocationLimits {
            max_provider_queries: 1,
            ..PRODUCTION_LIMITS
        };
        let error = plan_with_provider_limits(
            &input,
            &SearchConfig { orientation_count: 2, ..SearchConfig::default() },
            &orientations,
            &c,
            4,
            AllocationPolicy::G2F1Mixed,
            &UnknownProvider,
            tiny,
        )
        .unwrap_err();
        assert!(error.detail().contains("provider query cap"), "{error:?}");
    }

    #[test]
    fn d2_trusted_digest_is_mandatory_for_live_g2() {
        let input = input(4);
        let c = combos(4);
        let config = SearchConfig {
            orientation_count: 1,
            ..SearchConfig::default()
        };
        let (path, identity) = snapshot_file_bound(&input, &config, &c, &[(0, 0, 0)]);
        let orientations = crate::orientations(input.source_seed, 1).unwrap();
        std::env::set_var("B3G_SNAPSHOT_PATH", &path);
        std::env::set_var("B3G_CS_IDENTITY", &identity.constraintspace_sha256);
        for value in ["", "bad", "00"] {
            std::env::set_var("B3G_SNAPSHOT_DIGEST", value);
            assert!(plan(&input, &config, &orientations, &c, 1, AllocationPolicy::G2F1Mixed).is_err());
        }
        std::env::remove_var("B3G_SNAPSHOT_DIGEST");
        assert!(plan(&input, &config, &orientations, &c, 1, AllocationPolicy::G2F1Mixed).is_err());
        std::env::remove_var("B3G_SNAPSHOT_PATH");
        std::env::remove_var("B3G_CS_IDENTITY");
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn d2_row_tamper_with_recomputed_digest_is_rejected_by_trusted_digest() {
        let input = input(4);
        let c = combos(4);
        let config = SearchConfig {
            orientation_count: 1,
            ..SearchConfig::default()
        };
        let (path, identity) = snapshot_file_bound(&input, &config, &c, &[(0, 0, 0)]);
        let provider = SnapshotProvider::load_bound(path.to_str().unwrap(), &identity).unwrap();
        let trusted = provider.integrity().snapshot_digest;
        let text = std::fs::read_to_string(&path).unwrap();
        let mut lines: Vec<String> = text.lines().map(str::to_string).collect();
        let row_index = lines.iter().position(|line| line.starts_with("0 0 ")).unwrap();
        lines[row_index] = lines[row_index].replacen(" 0 0 ", " 1 0 ", 1);
        let payload = lines
            .iter()
            .filter(|line| !line.starts_with("digest ") && !line.starts_with("snapshot_version ") && !line.starts_with("identity_"))
            .cloned()
            .collect::<Vec<_>>()
            .join("\n");
        let new_digest = sha256_hex(payload.as_bytes());
        for line in lines.iter_mut() {
            if line.starts_with("digest ") {
                *line = format!("digest {new_digest}");
            }
        }
        let p = scratch_join("b3g_d2_row_tamper.txt");
        std::fs::write(&p, lines.join("\n")).unwrap();
        assert!(SnapshotProvider::load_bound_checked(
            p.to_str().unwrap(),
            &identity,
            Some(&trusted)
        )
        .is_err());
        let _ = std::fs::remove_file(path);
        let _ = std::fs::remove_file(p);
    }

    #[test]
    fn d2_header_trailing_token_and_region_overflow_are_rejected() {
        let input = input(4);
        let c = combos(4);
        let config = SearchConfig {
            orientation_count: 1,
            ..SearchConfig::default()
        };
        let (path, identity) = snapshot_file_bound(&input, &config, &c, &[(0, 0, 0)]);
        let text = std::fs::read_to_string(&path).unwrap();
        let trailing = text.replacen("snapshot_version 2", "snapshot_version 2 extra", 1);
        let p = scratch_join("b3g_d2_trailing_header.txt");
        std::fs::write(&p, trailing).unwrap();
        assert!(SnapshotProvider::load_bound(p.to_str().unwrap(), &identity).is_err());
        let overflow = text.replacen(" 0 -1 ", " 0 4294967296 ", 1);
        let p = scratch_join("b3g_d2_region_overflow.txt");
        std::fs::write(&p, overflow).unwrap();
        assert!(SnapshotProvider::load_bound(p.to_str().unwrap(), &identity).is_err());
        let _ = std::fs::remove_file(path);
        let _ = std::fs::remove_file(p);
    }

    #[test]
    fn d3_live_allocation_rejects_unbound_and_label_constraintspace_identity() {
        let input = input(4);
        let c = combos(4);
        let config = SearchConfig {
            orientation_count: 1,
            ..SearchConfig::default()
        };
        let (path, _identity) = snapshot_file_bound(&input, &config, &c, &[(0, 0, 0)]);
        std::env::set_var("B3G_SNAPSHOT_PATH", &path);
        std::env::set_var("B3G_CS_IDENTITY", "UNBOUND");
        let orientations = crate::orientations(input.source_seed, 1).unwrap();
        assert!(plan(&input, &config, &orientations, &c, 1, AllocationPolicy::G2F1Mixed).is_err());
        std::env::set_var("B3G_CS_IDENTITY", "C06_SYNTHETIC_CS");
        assert!(plan(&input, &config, &orientations, &c, 1, AllocationPolicy::G2F1Mixed).is_err());
        std::env::remove_var("B3G_SNAPSHOT_PATH");
        std::env::remove_var("B3G_CS_IDENTITY");
        let _ = std::fs::remove_file(path);
    }

    struct TableProvider {
        rows: std::collections::BTreeMap<(usize, usize), RegionStatus>,
    }

    impl ConstraintRegionProvider for TableProvider {
        fn query_at(
            &self,
            _combination: &AnchorCombination,
            oi: usize,
            ci: usize,
            position: Vec3,
            _candidate_key: &str,
            geometry_sha256: Option<&str>,
        ) -> Result<AllocationQuery, SearchError> {
            let status = self
                .rows
                .get(&(oi, ci))
                .copied()
                .ok_or_else(|| SearchError::new(SearchErrorCode::AllocationOverflow, format!("table missing {oi}/{ci}")))?;
            Ok(AllocationQuery {
                position,
                status,
                region_id: None,
                geometry_sha256: None,
            })
        }
    }

    #[test]
    fn s27_snapshot_and_direct_provider_orders_are_identical() {
        let orientations = 8usize;
        let combo_count = 16usize;
        let mut rows = Vec::new();
        let mut table = std::collections::BTreeMap::new();
        for oi in 0..orientations {
            for ci in 0..combo_count {
                let st = if (oi + ci) % 5 == 0 { 0u8 } else { 2u8 };
                rows.push((oi, ci, st));
                table.insert((oi, ci), if st == 0 { RegionStatus::Feasible } else { RegionStatus::Unresolved });
            }
        }
        let input = input(32);
        let c = combos(combo_count);
        let path = snapshot_file(&input, orientations, &c, &rows);
        let snap = SnapshotProvider::load(path.to_str().unwrap()).unwrap();
        let direct = TableProvider { rows: table };
        let a = order_with_provider(&input, orientations, &c, 96, AllocationPolicy::G2F1Mixed, &snap).unwrap();
        let b = order_with_provider(&input, orientations, &c, 96, AllocationPolicy::G2F1Mixed, &direct).unwrap();
        assert_eq!(a, b);
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn s30_g2_changes_candidate_set_under_constrained_budget() {
        let orientations = 2usize;
        let combo_count = 12usize;
        let budget = 12usize;
        let input = input(32);
        let c = combos(combo_count);

        // Scenario A: eight FEASIBLE candidates, enough to fill the F1 half.
        let mut rows = Vec::new();
        let mut feasible = std::collections::BTreeSet::new();
        for oi in 0..orientations {
            for ci in 0..combo_count {
                let st = if (oi + ci) % 3 == 0 { 0u8 } else { 2u8 };
                if st == 0 {
                    feasible.insert((oi, ci));
                }
                rows.push((oi, ci, st));
            }
        }
        let path = snapshot_file(&input, orientations, &c, &rows);
        let snap = SnapshotProvider::load(path.to_str().unwrap()).unwrap();
        let g0 = order(&input, orientations, &c, budget, AllocationPolicy::BaselineG0).unwrap();
        let plan = plan_result(&input, orientations, &c, budget, &snap).unwrap();
        let entries = manifest(&input, &c, &plan).unwrap();
        assert_eq!(g0.len(), budget);
        assert_eq!(plan.slots.len(), budget);
        assert_eq!(entries.len(), budget);

        let prefix = budget / 2;
        let g0_reserved: Vec<(usize, usize)> = entries
            .iter()
            .filter(|e| e.allocation_source == "G0_RESERVED")
            .map(|e| (e.orientation_index, e.combination_index))
            .collect();
        let f1_selected: Vec<(usize, usize)> = entries
            .iter()
            .filter(|e| e.allocation_source == "F1_SELECTED")
            .map(|e| (e.orientation_index, e.combination_index))
            .collect();
        let g0_fill: Vec<(usize, usize)> = entries
            .iter()
            .filter(|e| e.allocation_source == "G0_FILL")
            .map(|e| (e.orientation_index, e.combination_index))
            .collect();
        assert_eq!(g0_reserved.len(), prefix);
        assert_eq!(g0_reserved, g0[..prefix].to_vec(), "G0 prefix must be the exact historical prefix");
        assert!(!f1_selected.is_empty());
        assert!(
            f1_selected.iter().all(|pair| feasible.contains(pair)),
            "every F1_SELECTED candidate must be independently FEASIBLE"
        );
        assert!(g0_fill.is_empty(), "no fill is required when FEASIBLE covers the F1 half");
        let sets = [
            g0_reserved.iter().copied().collect::<std::collections::BTreeSet<_>>(),
            f1_selected.iter().copied().collect::<std::collections::BTreeSet<_>>(),
            g0_fill.iter().copied().collect::<std::collections::BTreeSet<_>>(),
        ];
        assert_eq!(
            sets[0].len() + sets[1].len() + sets[2].len(),
            budget,
            "G0_RESERVED, F1_SELECTED and G0_FILL must be pairwise disjoint and cover the budget"
        );
        let g0_set: std::collections::BTreeSet<_> = g0.iter().copied().collect();
        let g2_set: std::collections::BTreeSet<_> = plan
            .slots
            .iter()
            .map(|slot| (slot.orientation_index, slot.combination_index))
            .collect();
        assert_eq!(g2_set.len(), budget);
        assert_ne!(g0_set, g2_set, "G2 must change the selected set under a constrained budget");

        // Scenario B: shortfall. Only one FEASIBLE candidate exists, so the F1
        // half must be completed by deterministic G0-order fill.
        let mut short_rows = Vec::new();
        let mut short_feasible = std::collections::BTreeSet::new();
        for oi in 0..orientations {
            for ci in 0..combo_count {
                let st = if (oi, ci) == (1, 5) { 0u8 } else { 2u8 };
                if st == 0 {
                    short_feasible.insert((oi, ci));
                }
                short_rows.push((oi, ci, st));
            }
        }
        let short_path = snapshot_file(&input, orientations, &c, &short_rows);
        let short_snap = SnapshotProvider::load(short_path.to_str().unwrap()).unwrap();
        let short_g0 = order(&input, orientations, &c, budget, AllocationPolicy::BaselineG0).unwrap();
        let short_plan = plan_result(&input, orientations, &c, budget, &short_snap).unwrap();
        let short_entries = manifest(&input, &c, &short_plan).unwrap();
        let short_f1: Vec<(usize, usize)> = short_entries
            .iter()
            .filter(|e| e.allocation_source == "F1_SELECTED")
            .map(|e| (e.orientation_index, e.combination_index))
            .collect();
        let short_fill: Vec<(usize, usize)> = short_entries
            .iter()
            .filter(|e| e.allocation_source == "G0_FILL")
            .map(|e| (e.orientation_index, e.combination_index))
            .collect();
        assert_eq!(short_f1, vec![(1, 5)]);
        assert_eq!(short_fill.len(), prefix - 1);
        // Fill must be the first unused G0 candidates after the reserved prefix,
        // preserving G0 order.
        let mut expected_fill = Vec::new();
        for pair in &short_g0[prefix..] {
            if !short_feasible.contains(pair) && !expected_fill.contains(pair) {
                expected_fill.push(*pair);
                if expected_fill.len() == prefix - 1 {
                    break;
                }
            }
        }
        assert_eq!(short_fill, expected_fill, "G0_FILL must follow the G0 order after the prefix");
        let short_g0_reserved: Vec<(usize, usize)> = short_entries
            .iter()
            .filter(|e| e.allocation_source == "G0_RESERVED")
            .map(|e| (e.orientation_index, e.combination_index))
            .collect();
        assert_eq!(short_g0_reserved, short_g0[..prefix].to_vec());
        let all: std::collections::BTreeSet<_> = short_entries
            .iter()
            .map(|e| (e.orientation_index, e.combination_index))
            .collect();
        assert_eq!(all.len(), budget);
        assert!(!all.iter().any(|pair| short_f1.contains(pair) && short_fill.contains(pair)));
        let _ = std::fs::remove_file(path);
        let _ = std::fs::remove_file(short_path);
    }
    #[test]
    fn s26_g2_allocator_consumes_snapshot_and_preserves_g0_prefix() {
        let orientations = 8usize;
        let combo_count = 16usize;
        let mut rows = Vec::new();
        for oi in 0..orientations {
            for ci in 0..combo_count {
                let status = if ci < 4 { 0u8 } else { 2u8 };
                rows.push((oi, ci, status));
            }
        }
        let input = input(32);
        let c = combos(combo_count);
        let path = snapshot_file(&input, orientations, &c, &rows);
        let allocated = 96usize;
        let provider = SnapshotProvider::load(path.to_str().unwrap()).unwrap();
        let mixed = order_with_provider(&input, orientations, &c, allocated, AllocationPolicy::G2F1Mixed, &provider).unwrap();
        assert_eq!(mixed.len(), allocated);
        let reserved = mixed.iter().filter(|(oi, ci)| provider.status_at(*oi, *ci).map(|s| s == RegionStatus::Feasible).unwrap_or(false)).count();
        assert!(reserved > 0, "allocator must consume FEASIBLE snapshot rows");
        let unique: std::collections::BTreeSet<_> = mixed.iter().copied().collect();
        assert_eq!(unique.len(), allocated);
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn s23_snapshot_non_finite_position_is_rejected() {
        let payload = "0 0 0 -1 NaN 2.0 3.0";
        let digest = sha256_hex(payload.as_bytes());
        let path = scratch_join("b3g_snapshot_s23.txt");
        std::fs::write(&path, format!("digest {digest}\n{payload}\n")).unwrap();
        assert!(SnapshotProvider::load(path.to_str().unwrap()).is_err());
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn s22_snapshot_universe_coverage_is_enforced() {
        let payload = "0 0 0 -1 1.0 2.0 3.0";
        let digest = sha256_hex(payload.as_bytes());
        let path = scratch_join("b3g_snapshot_s22.txt");
        std::fs::write(&path, format!("digest {digest}\n{payload}\n")).unwrap();
        let provider = SnapshotProvider::load(path.to_str().unwrap()).unwrap();
        assert!(provider.validate_universe(1, 1).is_ok());
        assert!(provider.validate_universe(1, 2).is_err());
        let _ = std::fs::remove_file(path);
    }

    fn snapshot_file_bound(
        input: &SearchInput,
        config: &SearchConfig,
        combinations: &[AnchorCombination],
        rows: &[(usize, usize, u8)],
    ) -> (std::path::PathBuf, SnapshotIdentity) {
        let orientation_values =
            crate::orientations(input.source_seed, config.orientation_count).unwrap();
        let seed_centroid = crate::surface::ligand_centroid_for_input(input).unwrap();
        let payload = rows
            .iter()
            .map(|(oi, ci, st)| {
                let position = crate::surface::placement_centroid(
                    input,
                    config,
                    seed_centroid,
                    orientation_values[*oi].quaternion,
                    &combinations[*ci],
                )
                .unwrap();
                let key = candidate_key_for(input, &combinations[*ci]);
                format!(
                    "{oi} {ci} {st} -1 {:.12} {:.12} {:.12} {key}",
                    position.x, position.y, position.z
                )
            })
            .collect::<Vec<_>>()
            .join("\n");
        let digest = sha256_hex(payload.as_bytes());
        let identity = expected_snapshot_identity(input, config, combinations).unwrap();
        let text = format!(
            "snapshot_version 2\nidentity_input {}\nidentity_config {}\nidentity_universe {}\nidentity_centroid {}\nidentity_constraintspace {}\ndigest {digest}\n{payload}\n",
            identity.search_input_sha256,
            identity.search_config_sha256,
            identity.candidate_universe_sha256,
            identity.centroid_definition_sha256,
            identity.constraintspace_sha256
        );
        let path = scratch_join(format!("b3g_bound_{}", &digest[..12]));
        std::fs::write(&path, text).unwrap();
        (path, identity)
    }

    fn snapshot_file_v3(
        input: &SearchInput,
        config: &SearchConfig,
        combinations: &[AnchorCombination],
        rows: &[(usize, usize, u8)],
    ) -> (std::path::PathBuf, SnapshotIdentity) {
        let orientation_values =
            crate::orientations(input.source_seed, config.orientation_count).unwrap();
        let seed_centroid = crate::surface::ligand_centroid_for_input(input).unwrap();
        let mut payload_rows = Vec::with_capacity(rows.len());
        let mut manifest_rows = Vec::with_capacity(rows.len());
        for (oi, ci, st) in rows {
            let (position, geometry) = crate::surface::placement_centroid_and_geometry(
                input,
                config,
                seed_centroid,
                orientation_values[*oi].quaternion,
                &combinations[*ci],
            )
            .unwrap();
            let key = candidate_key_for(input, &combinations[*ci]);
            payload_rows.push(format!(
                "{oi} {ci} {st} -1 {:.12} {:.12} {:.12} {key} {geometry}",
                position.x, position.y, position.z
            ));
            manifest_rows.push(format!("{oi} {ci} {key} {geometry}"));
        }
        let payload = payload_rows.join("\n");
        let digest = sha256_hex(payload.as_bytes());
        let identity = expected_snapshot_identity(input, config, combinations).unwrap();
        let geometry_manifest = sha256_hex(
            format!("pose-geometry-manifest-v1\n{}", manifest_rows.join("\n")).as_bytes(),
        );
        let text = format!(
            "snapshot_version 3\nidentity_input {}\nidentity_config {}\nidentity_universe {}\nidentity_centroid {}\nidentity_constraintspace {}\ngeometry_manifest_sha256 {geometry_manifest}\ndigest {digest}\n{payload}\n",
            identity.search_input_sha256,
            identity.search_config_sha256,
            identity.candidate_universe_sha256,
            identity.centroid_definition_sha256,
            identity.constraintspace_sha256
        );
        let path = scratch_join(format!("b3g_v3_{}", &digest[..12]));
        std::fs::write(&path, text).unwrap();
        (path, identity)
    }

    #[test]
    fn p0_v3_geometry_manifest_must_bind_rows() {
        let input = input(4);
        let c = combos(4);
        let config = SearchConfig {
            orientation_count: 1,
            ..SearchConfig::default()
        };
        let rows: Vec<(usize, usize, u8)> =
            (0..4).map(|ci| (0usize, ci, 0u8)).collect();
        let (path, identity) = snapshot_file_v3(&input, &config, &c, &rows);
        let text = std::fs::read_to_string(&path).unwrap();
        let zero = "0".repeat(64);
        let tampered = text.replacen(
            &text
                .lines()
                .find(|line| line.starts_with("geometry_manifest_sha256 "))
                .unwrap()
                .to_string(),
            &format!("geometry_manifest_sha256 {zero}"),
            1,
        );
        let bad = scratch_join("b3g_v3_bad_manifest.txt");
        std::fs::write(&bad, tampered).unwrap();
        let error = SnapshotProvider::load_bound(bad.to_str().unwrap(), &identity).err().expect("manifest mismatch must fail");
        assert!(error.detail().contains("geometry manifest"), "{error:?}");
    }

    #[test]
    fn v05_live_v3_snapshot_selects_feasible_f1() {
        let input = input(4);
        let c = combos(4);
        let config = SearchConfig {
            orientation_count: 1,
            ..SearchConfig::default()
        };
        let rows: Vec<(usize, usize, u8)> = (0..4).map(|ci| (0usize, ci, 0u8)).collect();
        let (path, identity) = snapshot_file_v3(&input, &config, &c, &rows);
        let text = std::fs::read_to_string(&path).unwrap();
        let bound = SnapshotProvider::load_bound(path.to_str().unwrap(), &identity).unwrap();
        let digest = bound.snapshot_digest().to_string();
        let geometry = text
            .lines()
            .find_map(|line| line.strip_prefix("geometry_manifest_sha256 "))
            .unwrap()
            .to_string();
        let provider =
            SnapshotProvider::load_live_pose_aware(path.to_str().unwrap(), &identity, &digest, &geometry).unwrap();
        let plan = plan_of(&input, 1, &c, 8, &provider);
        let selected = plan
            .slots
            .iter()
            .filter(|slot| slot.source == AllocationSource::F1Selected)
            .count();
        assert!(selected > 0, "expected feasible F1 selection");
        assert_eq!(plan.slots.len(), 4);
        assert_eq!(plan.provider_query_success_count, plan.provider_query_count);
        let mut seen = std::collections::BTreeSet::new();
        for slot in &plan.slots {
            assert!(seen.insert((slot.orientation_index, slot.combination_index)));
            assert_eq!(slot.query.as_ref().unwrap().status, RegionStatus::Feasible);
        }
        for slot in &plan.slots {
            if slot.source == AllocationSource::F1Selected {
                assert_eq!(slot.query.as_ref().unwrap().status, RegionStatus::Feasible);
                assert!(slot.query.as_ref().unwrap().position.x.is_finite());
            }
        }
    }

    #[test]
    fn p0_v3_geometry_manifest_rejects_row_digest_edit() {
        let input = input(4);
        let c = combos(4);
        let config = SearchConfig {
            orientation_count: 1,
            ..SearchConfig::default()
        };
        let rows: Vec<(usize, usize, u8)> =
            (0..4).map(|ci| (0usize, ci, 0u8)).collect();
        let (path, _identity) = snapshot_file_v3(&input, &config, &c, &rows);
        let text = std::fs::read_to_string(&path).unwrap();
        let mut lines: Vec<String> = text.lines().map(str::to_string).collect();
        let record = lines.iter_mut().find(|line| line.split_whitespace().count() == 9).unwrap();
        let mut fields: Vec<String> = record.split_whitespace().map(str::to_string).collect();
        let geo = fields.last_mut().unwrap();
        let last = geo.pop().unwrap();
        geo.push(if last == 'a' { 'b' } else { 'a' });
        *record = fields.join(" ");
        let bad = scratch_join("b3g_v3_bad_row.txt");
        std::fs::write(&bad, lines.join("\n")).unwrap();
        assert!(SnapshotProvider::load(bad.to_str().unwrap()).is_err());
    }

    #[test]
    fn p0_live_pose_aware_rejects_v2_snapshot() {
        let input = input(4);
        let c = combos(4);
        let rows: Vec<(usize, usize, u8)> =
            (0..4).map(|ci| (0usize, ci, 0u8)).collect();
        let path = snapshot_file(&input, 1, &c, &rows);
        let identity = expected_snapshot_identity(&input, &SearchConfig { orientation_count: 1, ..SearchConfig::default() }, &c).unwrap();
        let error = SnapshotProvider::load_live_pose_aware(
            path.to_str().unwrap(),
            &identity,
            "0".repeat(64).as_str(),
            "0".repeat(64).as_str(),
        )
        .err()
        .expect("v2 must be rejected");
        assert!(error.detail().contains("snapshot") || error.detail().contains("v3"), "{error:?}");
    }

    #[test]
    fn p0_live_pose_aware_requires_matching_manifest() {
        let input = input(4);
        let c = combos(4);
        let config = SearchConfig {
            orientation_count: 1,
            ..SearchConfig::default()
        };
        let rows: Vec<(usize, usize, u8)> =
            (0..4).map(|ci| (0usize, ci, 0u8)).collect();
        let (path, identity) = snapshot_file_v3(&input, &config, &c, &rows);
        let text = std::fs::read_to_string(&path).unwrap();
        let header = text
            .lines()
            .find(|line| line.starts_with("geometry_manifest_sha256 "))
            .unwrap()
            .split_whitespace()
            .nth(1)
            .unwrap()
            .to_string();
        let snapshot_digest = SnapshotProvider::load_bound(path.to_str().unwrap(), &identity)
            .unwrap()
            .snapshot_digest()
            .to_string();
        let error = SnapshotProvider::load_live_pose_aware(
            path.to_str().unwrap(),
            &identity,
            &snapshot_digest,
            &"0".repeat(64),
        )
        .err()
        .expect("manifest mismatch must be rejected");
        assert!(error.detail().contains("manifest"), "{error:?}");
        assert_eq!(header.len(), 64);
    }

    #[test]
    fn r3_v3_snapshot_binds_pose_geometry_digest() {
        let input = input(4);
        let c = combos(4);
        let config = SearchConfig {
            orientation_count: 1,
            ..SearchConfig::default()
        };
        let rows: Vec<(usize, usize, u8)> =
            (0..4).map(|ci| (0usize, ci, 0u8)).collect();
        let (path, identity) = snapshot_file_v3(&input, &config, &c, &rows);
        let provider = SnapshotProvider::load_bound(path.to_str().unwrap(), &identity).unwrap();
        provider.validate_universe(1, 4).unwrap();
        let orientations = crate::orientations(input.source_seed, 1).unwrap();
        let seed = crate::surface::ligand_centroid_for_input(&input).unwrap();
        let (position, geometry) = crate::surface::placement_centroid_and_geometry(
            &input, &config, seed, orientations[0].quaternion, &c[0],
        ).unwrap();
        let key = candidate_key_for(&input, &c[0]);
        provider.query_at(&c[0], 0, 0, position, &key, Some(&geometry)).unwrap();
        assert!(provider.query_at(&c[0], 0, 0, position, &key, None).is_err());
        let mut bad = geometry.clone();
        bad.replace_range(0..1, if geometry.starts_with('0') { "1" } else { "0" });
        assert!(provider.query_at(&c[0], 0, 0, position, &key, Some(&bad)).is_err());
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn r2_load_bound_accepts_matching_identity() {
        let input = input(4);
        let c = combos(4);
        let config = SearchConfig {
            orientation_count: 2,
            ..SearchConfig::default()
        };
        let rows: Vec<(usize, usize, u8)> =
            (0..2).flat_map(|oi| (0..4).map(move |ci| (oi, ci, 0u8))).collect();
        let (path, identity) = snapshot_file_bound(&input, &config, &c, &rows);
        let provider = SnapshotProvider::load_bound(path.to_str().unwrap(), &identity).unwrap();
        assert!(provider.identity().is_some());
        assert_eq!(provider.query_count(), 0);
        provider.validate_universe(2, 4).unwrap();
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn r2_load_bound_rejects_identity_mismatch() {
        let input = input(4);
        let c = combos(4);
        let config = SearchConfig {
            orientation_count: 2,
            ..SearchConfig::default()
        };
        let rows: Vec<(usize, usize, u8)> =
            (0..2).flat_map(|oi| (0..4).map(move |ci| (oi, ci, 0u8))).collect();
        let (path, mut identity) = snapshot_file_bound(&input, &config, &c, &rows);
        identity.search_input_sha256 = "0".repeat(64);
        assert!(SnapshotProvider::load_bound(path.to_str().unwrap(), &identity).is_err());
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn r2_live_load_rejects_unbound_v1_snapshot() {
        let input = input(4);
        let c = combos(4);
        let rows: Vec<(usize, usize, u8)> =
            (0..2).flat_map(|oi| (0..4).map(move |ci| (oi, ci, 0u8))).collect();
        let path = snapshot_file(&input, 2, &c, &rows);
        let config = SearchConfig {
            orientation_count: 2,
            ..SearchConfig::default()
        };
        let identity = expected_snapshot_identity(&input, &config, &c).unwrap();
        assert!(SnapshotProvider::load_bound(path.to_str().unwrap(), &identity).is_err());
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn r5_query_at_rejects_candidate_key_mismatch() {
        let input = input(4);
        let c = combos(4);
        let config = SearchConfig {
            orientation_count: 1,
            ..SearchConfig::default()
        };
        let rows = vec![(0usize, 0usize, 0u8)];
        let (path, identity) = snapshot_file_bound(&input, &config, &c, &rows);
        let provider = SnapshotProvider::load_bound(path.to_str().unwrap(), &identity).unwrap();
        let orientation = crate::orientations(input.source_seed, 1).unwrap();
        let seed = crate::surface::ligand_centroid_for_input(&input).unwrap();
        let position = crate::surface::placement_centroid(
            &input,
            &config,
            seed,
            orientation[0].quaternion,
            &c[0],
        )
        .unwrap();
        let key = candidate_key_for(&input, &c[0]);
        provider.query_at(&c[0], 0, 0, position, &key, None).unwrap();
        assert_eq!(provider.query_count(), 1);
        assert!(provider.query_at(&c[0], 0, 0, position, "wrong:key:-", None).is_err());
        let _ = std::fs::remove_file(path);
    }


}


#[cfg(feature = "research-instrumentation")]
struct AllFeasibleProvider;

#[cfg(feature = "research-instrumentation")]
impl ConstraintRegionProvider for AllFeasibleProvider {
    fn query_at(
        &self,
        _combination: &AnchorCombination,
        _oi: usize,
        _ci: usize,
        position: Vec3,
        _candidate_key: &str,
        geometry_sha256: Option<&str>,
    ) -> Result<AllocationQuery, SearchError> {
        if !position.is_finite() {
            return Err(SearchError::new(
                SearchErrorCode::NonFiniteInput,
                "admission query position must be finite",
            ));
        }
        Ok(AllocationQuery {
            position,
            status: RegionStatus::Feasible,
            region_id: None,
            geometry_sha256: None,
        })
    }
    fn available(&self) -> bool { true }
    fn digest(&self) -> String { "C0_ADMISSION_ALL_FEASIBLE".to_string() }
}

/// Enumerate every G2 admission query for a target without a provider or native search.
/// Research-only C0 helper: it runs the frozen placement/allocator path and returns
/// (orientation_index, combination_index, exact centroid, candidate_key) rows.
#[cfg(feature = "research-instrumentation")]
pub fn enumerate_admission_queries(
    input: &SearchInput,
    config: &SearchConfig,
) -> Result<Vec<(usize, usize, Vec3, String)>, SearchError> {
    let orientation_values = crate::orientations(input.source_seed, config.orientation_count)?;
    let set = crate::anchors::compatible_combinations(input, config)?;
    let seed_centroid = crate::surface::ligand_centroid_for_input(input)?;
    let mut rows = Vec::with_capacity(
        orientation_values
            .len()
            .saturating_mul(set.combinations.len()),
    );
    let provider = AllFeasibleProvider;
    let _ = mixed_slots(
        input,
        orientation_values.len(),
        &set.combinations,
        config.generated_candidate_limit,
        &provider,
        |oi, ci| {
            let position = crate::surface::placement_centroid(
                input,
                config,
                seed_centroid,
                orientation_values[oi].quaternion,
                &set.combinations[ci],
            )?;
            rows.push((
                oi,
                ci,
                position,
                candidate_key_for(input, &set.combinations[ci]),
            ));
            Ok(AllocationQuery {
                position,
                status: RegionStatus::Feasible,
                region_id: None,
                geometry_sha256: None,
            })
        },
    )?;
    Ok(rows)
}

/// Search-independent native geometry export for C1-F2 classification.
#[cfg(feature = "research-instrumentation")]
#[derive(Clone, Debug)]
pub struct PoseGeometryExport {
    pub orientation_index: usize,
    pub combination_index: usize,
    pub candidate_key: String,
    pub heavy_centroid: Vec3,
    pub coordinates_angstrom: Vec<Vec3>,
    pub geometry_sha256: String,
}

/// Enumerate every candidate pose geometry without running search, evaluator,
/// refinement, or RMSD. This is the single native source of truth for CS input.
#[cfg(feature = "research-instrumentation")]
pub fn enumerate_pose_geometry_export(
    input: &SearchInput,
    config: &SearchConfig,
) -> Result<Vec<PoseGeometryExport>, SearchError> {
    let orientation_values = crate::orientations(input.source_seed, config.orientation_count)?;
    let set = crate::anchors::compatible_combinations(input, config)?;
    let seed_centroid = crate::surface::ligand_centroid_for_input(input)?;
    let mut rows = Vec::with_capacity(
        orientation_values.len().saturating_mul(set.combinations.len()),
    );
    for (oi, orientation) in orientation_values.iter().enumerate() {
        for (ci, combination) in set.combinations.iter().enumerate() {
            let (heavy_centroid, coordinates_angstrom, geometry_sha256) =
                crate::surface::placement_geometry_export(
                    input,
                    config,
                    seed_centroid,
                    orientation.quaternion,
                    combination,
                )?;
            rows.push(PoseGeometryExport {
                orientation_index: oi,
                combination_index: ci,
                candidate_key: candidate_key_for(input, combination),
                heavy_centroid,
                coordinates_angstrom,
                geometry_sha256,
            });
        }
    }
    Ok(rows)
}

/// Enumerate the pose-aware geometry manifest for every G2 query. Research-only
/// C1-V-R P0 helper: Placement Core computes both the exact centroid and the
/// all-atom pose digest; callers must not recompute either in Python.
#[cfg(feature = "research-instrumentation")]
pub fn enumerate_pose_geometry_manifest(
    input: &SearchInput,
    config: &SearchConfig,
) -> Result<Vec<(usize, usize, String, String)>, SearchError> {
    let orientation_values = crate::orientations(input.source_seed, config.orientation_count)?;
    let set = crate::anchors::compatible_combinations(input, config)?;
    let seed_centroid = crate::surface::ligand_centroid_for_input(input)?;
    let mut rows = Vec::with_capacity(
        orientation_values
            .len()
            .saturating_mul(set.combinations.len()),
    );
    for (oi, orientation) in orientation_values.iter().enumerate() {
        for (ci, combination) in set.combinations.iter().enumerate() {
            let (_position, geometry) = crate::surface::placement_centroid_and_geometry(
                input,
                config,
                seed_centroid,
                orientation.quaternion,
                combination,
            )?;
            rows.push((oi, ci, candidate_key_for(input, combination), geometry));
        }
    }
    Ok(rows)
}

pub(crate) fn candidate_key_for(input: &SearchInput, combination: &AnchorCombination) -> String {
    let ligand_id = input
        .ligand_anchors
        .get(combination.primary.ligand_anchor_index)
        .map(|anchor| anchor.id.0 as i64)
        .unwrap_or(-1);
    let surface_id = input
        .surface_samples
        .get(combination.primary.surface_index)
        .map(|sample| sample.id.0 as i64)
        .unwrap_or(-1);
    let (secondary_ligand, secondary_surface) = match combination.secondary {
        Some(pair) => (
            input
                .ligand_anchors
                .get(pair.ligand_anchor_index)
                .map(|anchor| anchor.id.0 as i64)
                .unwrap_or(-1),
            input
                .surface_samples
                .get(pair.surface_index)
                .map(|sample| sample.id.0 as i64)
                .unwrap_or(-1),
        ),
        None => (-1, -1),
    };
    format!("{ligand_id}:{surface_id}:{secondary_ligand}:{secondary_surface}")
}

pub fn manifest(
    input: &SearchInput,
    combinations: &[AnchorCombination],
    plan: &AllocationPlan,
) -> Result<Vec<AllocationEntry>, SearchError> {
    let centroid = receptor_centroid(input);
    let mut out = Vec::with_capacity(plan.slots.len());
    for (slot_index, slot) in plan.slots.iter().enumerate() {
        let combination = combinations.get(slot.combination_index).ok_or_else(|| {
            SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "manifest combination out of range",
            )
        })?;
        let geometry_score = exposure(input, centroid, combination);
        if !geometry_score.is_finite() {
            return Err(SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "manifest geometry score is not finite",
            ));
        }
        let (query_position, position_kind, region, region_id) = match &slot.query {
            Some(judgement) => {
                if !(judgement.position.x.is_finite()
                    && judgement.position.y.is_finite()
                    && judgement.position.z.is_finite())
                {
                    return Err(SearchError::new(
                        SearchErrorCode::AllocationOverflow,
                        "manifest query position is not finite",
                    ));
                }
                (
                    Some(judgement.position),
                    "EXACT_CENTROID",
                    judgement.status,
                    judgement.region_id,
                )
            }
            None => (
                None,
                "NOT_QUERIED",
                RegionStatus::Unknown,
                None,
            ),
        };
        out.push(AllocationEntry {
            slot_index,
            allocation_order: slot_index,
            orientation_index: slot.orientation_index,
            combination_index: slot.combination_index,
            candidate_key: candidate_key_for(input, combination),
            allocation_source: slot.source.label(),
            region,
            region_id,
            query_position,
            position_kind,
            geometry_score,
            provider_digest: plan.provider_digest.clone(),
            provider_query_count: plan.provider_query_count,
            provider_query_success_count: plan.provider_query_success_count,
            provider_snapshot_digest: plan.provider_snapshot_digest.clone(),
        geometry_sha256: slot.query.as_ref().and_then(|query| query.geometry_sha256.clone()),
        });
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::anchors::AnchorPair;
    use crate::model::{AnchorId, AnchorKind, LigandAnchor, SurfaceId, SurfaceSample};

    fn combination(surface_index: usize) -> AnchorCombination {
        AnchorCombination {
            primary: AnchorPair {
                ligand_anchor_index: 0,
                surface_index,
            },
            secondary: None,
        }
    }

    fn input(surface_positions: &[f64]) -> SearchInput {
        SearchInput {
            legacy_all_atom_centroid: true,
            ligand_atomic_numbers: Vec::new(),
            centroid_atom_indices: None,
            source_seed: [7u8; 32],
            ligand_atoms: vec![crate::model::LigandAtom {
                position_angstrom: Vec3::new(0.0, 0.0, 0.0),
                vdw_radius_angstrom: 1.7,
                epsilon_kcal_per_mol: 0.2,
                charge_elementary: 0.0,
            }],
            ligand_anchors: vec![LigandAnchor {
                id: AnchorId(0),
                atom_index: 0,
                direction: Vec3::new(1.0, 0.0, 0.0),
                kind: AnchorKind::HydrogenBondDonor,
            }],
            receptor_atoms: vec![crate::model::ReceptorAtom {
                position_angstrom: Vec3::new(0.0, 0.0, 0.0),
                vdw_radius_angstrom: 1.7,
                epsilon_kcal_per_mol: 0.2,
                charge_elementary: 0.0,
            }],
            surface_samples: surface_positions
                .iter()
                .map(|p| SurfaceSample {
                    id: SurfaceId(0),
                    position_angstrom: Vec3::new(*p, 0.0, 0.0),
                    outward_normal: Vec3::new(1.0, 0.0, 0.0),
                    anchor_kind: AnchorKind::HydrogenBondDonor,
                })
                .collect(),
        }
    }

    #[test]
    fn baseline_matches_historical_diagonal() {
        let input = input(&[10.0, 20.0, 30.0]);
        let combinations: Vec<_> = (0..3).map(combination).collect();
        let allocation = order(&input, 4, &combinations, 12, AllocationPolicy::BaselineG0).unwrap();
        assert_eq!(allocation.len(), 12);
        for (slot, (oi, ci)) in allocation.iter().enumerate() {
            let expected_ci = ((oi * 3) / 4 + slot / 4) % 3;
            assert_eq!(*oi, slot % 4);
            assert_eq!(*ci, expected_ci);
        }
    }

    #[test]
    fn baseline_replay_matches_for_many_shapes() {
        let input = input(&[1.0, 2.0, 3.0]);
        for &orientations in &[1usize, 3, 4, 8, 64] {
            for &combination_count in &[1usize, 2, 7, 64] {
                for &budget in &[0usize, 1, 5, 100, 1024] {
                    let combinations: Vec<_> =
                        (0..combination_count).map(combination).collect();
                    let allocation = order(&input, orientations, &combinations, budget, AllocationPolicy::BaselineG0).unwrap();
                    let full = orientations * combination_count;
                    assert_eq!(allocation.len(), budget.min(full));
                    let mut unique = std::collections::BTreeSet::new();
                    for slot in 0..allocation.len() {
                        let (oi, ci) = allocation[slot];
                        assert_eq!(oi, slot % orientations);
                        assert_eq!(ci, ((oi * combination_count) / orientations + slot / orientations) % combination_count);
                        assert!(unique.insert(allocation[slot]));
                    }
                }
            }
        }
    }

    #[test]
    fn exposure_prefers_far_surface() {
        let input = input(&[1.0, 100.0, 5.0]);
        let combinations: Vec<_> = (0..3).map(combination).collect();
        let allocation = order(&input, 1, &combinations, 1, AllocationPolicy::ReceptorExposure).unwrap();
        assert_eq!(allocation, vec![(0, 1)]);
    }

    #[test]
    fn stratified_quota_is_exact_and_unique() {
        let input = input(&[1.0, 2.0, 3.0, 4.0]);
        let combinations: Vec<_> = (0..4).map(combination).collect();
        let allocation = order(&input, 4, &combinations, 10, AllocationPolicy::OrientationStratified).unwrap();
        assert_eq!(allocation.len(), 10);
        let mut unique = std::collections::BTreeSet::new();
        for pair in &allocation {
            assert!(unique.insert(*pair));
        }
        for oi in 0..4 {
            assert!(allocation.iter().filter(|(o, _)| *o == oi).count() >= 2);
        }
    }
}

#[cfg(test)]
mod c02_checks {
    use super::*;
    use crate::model::{AnchorId, AnchorKind, LigandAnchor, LigandAtom, ReceptorAtom, SurfaceId, SurfaceSample};
    use std::cell::RefCell;
    use std::collections::HashMap;
    use std::fs;

    struct RecordingProvider {
        positions: RefCell<Vec<((usize, usize), Vec3)>>,
    }

    impl RecordingProvider {
        fn new() -> Self {
            Self {
                positions: RefCell::new(Vec::new()),
            }
        }
    }

    impl ConstraintRegionProvider for RecordingProvider {
        fn query_at(
            &self,
            _combination: &AnchorCombination,
            oi: usize,
            ci: usize,
            position: Vec3,
            _candidate_key: &str,
            geometry_sha256: Option<&str>,
        ) -> Result<AllocationQuery, SearchError> {
            if !position.x.is_finite() || !position.y.is_finite() || !position.z.is_finite() {
                return Err(SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "C02 recording position is not finite",
                ));
            }
            self.positions.borrow_mut().push(((oi, ci), position));
            Ok(AllocationQuery {
                position,
                status: RegionStatus::Feasible,
                region_id: Some(0),
                geometry_sha256: geometry_sha256.map(str::to_string),
            })
        }

        fn available(&self) -> bool {
            true
        }

        fn digest(&self) -> String {
            "C02_RECORDING_PROVIDER".to_string()
        }

        fn validate(
            &self,
            orientation_count: usize,
            combination_count: usize,
        ) -> Result<(), SearchError> {
            if orientation_count != 2 || combination_count != 12 {
                return Err(SearchError::new(
                    SearchErrorCode::InvalidConfiguration,
                    "C02 fixture requires 2 orientations x 12 combinations",
                ));
            }
            Ok(())
        }

    }

    fn c02_input() -> SearchInput {
        let receptor_atoms = (0..12)
            .map(|k| {
                let theta = 2.0 * std::f64::consts::PI * k as f64 / 12.0;
                ReceptorAtom {
                    position_angstrom: Vec3::new(
                        13.0 * theta.cos(),
                        13.0 * theta.sin(),
                        1.5 * (k % 3) as f64 - 1.5,
                    ),
                    vdw_radius_angstrom: 2.0,
                    epsilon_kcal_per_mol: 0.15,
                    charge_elementary: -0.2,
                }
            })
            .collect();
        let ligand_atoms = [
            Vec3::new(0.0, 0.0, 0.0),
            Vec3::new(0.15, 0.0, 0.0),
            Vec3::new(-0.15, 0.0, 0.0),
            Vec3::new(0.0, 0.15, 0.0),
        ]
        .into_iter()
        .map(|position_angstrom| LigandAtom {
            position_angstrom,
            vdw_radius_angstrom: 1.6,
            epsilon_kcal_per_mol: 0.2,
            charge_elementary: 0.1,
        })
        .collect();
        let surface_samples = (0..12)
            .map(|k| {
                let theta = 2.0 * std::f64::consts::PI * k as f64 / 24.0;
                let position = Vec3::new(
                    6.0 * theta.cos(),
                    6.0 * theta.sin(),
                    -2.0 + 4.0 * ((k / 8) as f64 / 3.0),
                );
                let normal = Vec3::new(-position.x, -position.y, -position.z);
                let length = normal.norm();
                SurfaceSample {
                    id: SurfaceId(k as u32),
                    position_angstrom: position,
                    outward_normal: Vec3::new(normal.x / length, normal.y / length, normal.z / length),
                    anchor_kind: AnchorKind::Hydrophobe,
                }
            })
            .collect();
        SearchInput {
            legacy_all_atom_centroid: true,
            ligand_atomic_numbers: Vec::new(),
            centroid_atom_indices: None,
            source_seed: [7u8; 32],
            ligand_atoms,
            ligand_anchors: vec![LigandAnchor {
                id: AnchorId(0),
                atom_index: 0,
                direction: Vec3::new(1.0, 0.0, 0.0),
                kind: AnchorKind::Hydrophobe,
            }],
            receptor_atoms,
            surface_samples,
        }
    }

    fn c02_config() -> SearchConfig {
        SearchConfig {
            orientation_count: 2,
            generated_candidate_limit: 24,
            coarse_keep: 24,
            refinement_keep: 24,
            top_k: 5,
            refinement_steps: 1,
            placement_clearance_angstrom: 1.5,
            ..SearchConfig::default()
        }
    }

    fn c02_plan(
        input: &SearchInput,
        combinations: &[AnchorCombination],
        provider: &dyn ConstraintRegionProvider,
    ) -> AllocationPlan {
        let config = c02_config();
        let orientation_values = crate::orientations(input.source_seed, 2).unwrap();
        plan_with_provider(
            input,
            &config,
            &orientation_values,
            combinations,
            24,
            AllocationPolicy::G2F1Mixed,
            provider,
        )
        .unwrap()
    }

    #[test]
    fn h1_heavy_mask_is_exact_and_missing_mask_fails_closed() {
        let mut input = c02_input();
        input.legacy_all_atom_centroid = false;
        input.ligand_atomic_numbers = vec![1, 6, 1, 8];
        assert!(crate::surface::ligand_centroid_for_input(&input).is_err());
        input.centroid_atom_indices = Some(vec![1, 3]);
        let heavy = crate::surface::ligand_centroid_for_input(&input).unwrap();
        let expected = Vec3::new(
            (input.ligand_atoms[1].position_angstrom.x + input.ligand_atoms[3].position_angstrom.x) / 2.0,
            (input.ligand_atoms[1].position_angstrom.y + input.ligand_atoms[3].position_angstrom.y) / 2.0,
            (input.ligand_atoms[1].position_angstrom.z + input.ligand_atoms[3].position_angstrom.z) / 2.0,
        );
        assert!((heavy.minus(expected)).norm() < 1.0e-12);
    }

    #[test]
    fn h1_mask_must_equal_heavy_set_and_be_canonical() {
        let mut input = c02_input();
        input.legacy_all_atom_centroid = false;
        input.ligand_atomic_numbers = vec![1, 6, 1, 8];
        for mask in [vec![1], vec![0, 1, 3], vec![1, 3, 0], vec![3, 1], vec![1, 1, 3], vec![1, 4]] {
            input.centroid_atom_indices = Some(mask);
            assert!(crate::surface::ligand_centroid_for_input(&input).is_err());
        }
        input.centroid_atom_indices = Some(vec![1, 3]);
        assert!(crate::surface::ligand_centroid_for_input(&input).is_ok());
    }

    #[test]
    fn gate_b_common_validator_rejects_invalid_metadata_everywhere() {
        let mut input = c02_input();
        input.legacy_all_atom_centroid = false;
        input.centroid_atom_indices = Some(vec![0]);
        assert!(crate::surface::validate_centroid_metadata(&input).is_err());

        input.ligand_atomic_numbers = vec![1, 6, 1, 8];
        input.centroid_atom_indices = Some(vec![1, 3]);
        assert!(crate::surface::validate_centroid_metadata(&input).is_ok());
        input.centroid_atom_indices = Some(vec![1, 3, 0]);
        assert!(crate::surface::validate_centroid_metadata(&input).is_err());
        input.centroid_atom_indices = Some(vec![1, 3]);
        input.legacy_all_atom_centroid = true;
        assert!(crate::surface::validate_centroid_metadata(&input).is_err());
    }

    #[test]
    fn gate_b_missing_metadata_is_allowed_for_legacy_inputs() {
        let mut input = c02_input();
        input.legacy_all_atom_centroid = true;
        assert!(crate::surface::validate_centroid_metadata(&input).is_ok());
        input.legacy_all_atom_centroid = false;
        assert!(crate::surface::validate_centroid_metadata(&input).is_ok());
    }

    #[test]
    fn h2_deuterium_and_tritium_are_excluded_because_z_is_one() {
        let mut input = c02_input();
        input.legacy_all_atom_centroid = false;
        input.ligand_atomic_numbers = vec![1, 6, 1, 8];
        // Z=1 covers protium, deuterium and tritium; only Z>1 enters the centroid.
        input.centroid_atom_indices = Some(vec![1, 3]);
        assert!(crate::surface::ligand_centroid_for_input(&input).is_ok());
        input.centroid_atom_indices = Some(vec![0, 1, 3]);
        assert!(crate::surface::ligand_centroid_for_input(&input).is_err());
    }

    #[test]
    fn h1_centroid_identity_binds_atomic_numbers_and_mask() {
        let mut input = c02_input();
        input.legacy_all_atom_centroid = false;
        input.centroid_atom_indices = Some(vec![0, 1]);
        let legacy = centroid_definition_sha256(&input);
        input.ligand_atomic_numbers = vec![6, 6, 1, 1];
        let with_elements = centroid_definition_sha256(&input);
        assert_ne!(legacy, with_elements);
        input.centroid_atom_indices = Some(vec![0]);
        assert_ne!(with_elements, centroid_definition_sha256(&input));
    }

    #[test]
    #[ignore = "C02 exact-centroid dump is executed explicitly with the approved fixture"]
    fn c02_dump_exact_centroids() {
        let input = c02_input();
        let config = c02_config();
        let combinations = crate::anchors::compatible_combinations(&input, &config)
            .unwrap()
            .combinations;
        assert_eq!(combinations.len(), 12);
        let recording = RecordingProvider::new();
        let plan = c02_plan(&input, &combinations, &recording);
        assert_eq!(plan.slots.len(), 24);
        assert_eq!(recording.positions.borrow().len(), 24);
        let mut body = String::new();
        for slot in &plan.slots {
            let query = slot
                .query
                .as_ref()
                .expect("every C02 slot must carry an actual provider query");
            let key = candidate_key_for(&input, &combinations[slot.combination_index]);
            body.push_str(&format!(
                "{} {} {:.12} {:.12} {:.12} {} {}\n",
                slot.orientation_index,
                slot.combination_index,
                query.position.x,
                query.position.y,
                query.position.z,
                key,
                slot.source.label()
            ));
        }
        let digest = sha256_hex(body.as_bytes());
        let path = std::env::var("B3G_C02_DUMP").expect("B3G_C02_DUMP must name the dump path");
        fs::write(path, format!("digest {digest}\n{body}")).unwrap();
    }

    #[test]
    #[ignore = "C02 snapshot replay is executed explicitly after the approved CS classification"]
    fn c02_replay_snapshot_binds_exact_centroids() {
        let input = c02_input();
        let config = c02_config();
        let combinations = crate::anchors::compatible_combinations(&input, &config)
            .unwrap()
            .combinations;
        let dump_path =
            std::env::var("B3G_C02_DUMP").expect("B3G_C02_DUMP must name the centroid dump");
        let snapshot_path =
            std::env::var("B3G_SNAPSHOT_PATH").expect("B3G_SNAPSHOT_PATH must name the snapshot");
        let text = fs::read_to_string(&dump_path).unwrap();
        let mut expected = HashMap::new();
        for line in text.lines() {
            if line.trim().is_empty() || line.starts_with("digest ") {
                continue;
            }
            let fields: Vec<&str> = line.split_whitespace().collect();
            let oi: usize = fields[0].parse().unwrap();
            let ci: usize = fields[1].parse().unwrap();
            let position = Vec3::new(
                fields[2].parse().unwrap(),
                fields[3].parse().unwrap(),
                fields[4].parse().unwrap(),
            );
            assert!(
                expected.insert((oi, ci), position).is_none(),
                "duplicate centroid key ({oi},{ci})"
            );
        }
        assert_eq!(expected.len(), 24);

        let provider = SnapshotProvider::load(&snapshot_path).unwrap();
        let plan = c02_plan(&input, &combinations, &provider);
        let entries = manifest(&input, &combinations, &plan).unwrap();
        assert_eq!(entries.len(), 24);
        let mut max_delta = 0.0_f64;
        for entry in &entries {
            let key = (entry.orientation_index, entry.combination_index);
            let expected_position = expected
                .get(&key)
                .unwrap_or_else(|| panic!("missing expected centroid for {key:?}"));
            let delta = entry.query_position.expect("queried slot").minus(*expected_position).norm();
            assert!(
                delta <= 1.0e-6,
                "manifest query_position for {key:?} differs by {delta} A"
            );
            max_delta = max_delta.max(delta);
            assert_eq!(entry.position_kind, "EXACT_CENTROID");
        }
        let selected: Vec<_> = entries
            .iter()
            .filter(|entry| entry.allocation_source == "F1_SELECTED")
            .collect();
        assert!(
            selected
                .iter()
                .all(|entry| entry.region == RegionStatus::Feasible),
            "F1_SELECTED must be a subset of FEASIBLE"
        );
        assert!(entries.iter().any(|entry| entry.allocation_source == "G0_RESERVED"));
        println!("C02_MAX_DELTA {max_delta:.12}");
        assert_eq!(
            entries
                .iter()
                .filter(|entry| entry.allocation_source == "G0_FILL")
                .count()
                + selected.len()
                + entries
                    .iter()
                    .filter(|entry| entry.allocation_source == "G0_RESERVED")
                    .count(),
            24
        );
    }

    #[test]
    fn r4_centroid_mask_changes_provider_query_coordinate() {
        let mut input = c02_input();
        input.legacy_all_atom_centroid = false;
        input.ligand_atomic_numbers = vec![6, 8, 1, 1];
        input.centroid_atom_indices = Some(vec![0, 1]);
        let config = c02_config();
        let c = crate::anchors::compatible_combinations(&input, &config)
            .unwrap()
            .combinations;
        let provider = RecordingProvider::new();
        plan_with_provider(
            &input,
            &config,
            &crate::orientations(input.source_seed, config.orientation_count).unwrap(),
            &c,
            24,
            AllocationPolicy::G2F1Mixed,
            &provider,
        )
        .unwrap();
        let masked = crate::surface::ligand_centroid_for_input(&input).unwrap();
        let all = crate::surface::ligand_centroid(&input);
        assert!((masked.minus(all)).norm() > 1.0e-9);
        assert_eq!(provider.positions.borrow().len(), 24);
    }

    #[test]
    fn p0_empty_metadata_is_rejected_before_provider_load() {
        let mut input = c02_input();
        input.legacy_all_atom_centroid = false;
        let config = c02_config();
        let combinations = crate::anchors::compatible_combinations(&input, &config)
            .unwrap()
            .combinations;
        let orientations = crate::orientations(input.source_seed, config.orientation_count).unwrap();
        std::env::set_var("B3G_SNAPSHOT_PATH", "/definitely/not/a/snapshot");
        let error = plan(
            &input,
            &config,
            &orientations,
            &combinations,
            24,
            AllocationPolicy::G2F1Mixed,
        )
        .unwrap_err();
        std::env::remove_var("B3G_SNAPSHOT_PATH");
        assert!(
            error.detail().contains("explicit heavy-atom metadata"),
            "unexpected error: {}",
            error.detail()
        );
    }

    #[test]
    fn p0_mask_without_atomic_numbers_is_rejected() {
        let mut input = c02_input();
        input.legacy_all_atom_centroid = false;
        input.centroid_atom_indices = Some(vec![0, 1]);
        let error = crate::surface::ligand_centroid_for_input(&input).unwrap_err();
        assert!(
            error.detail().contains("requires ligand_atomic_numbers"),
            "unexpected error: {}",
            error.detail()
        );
    }

    #[test]
    fn p0_all_heavy_explicit_metadata_is_accepted() {
        let mut input = c02_input();
        input.legacy_all_atom_centroid = false;
        input.ligand_atomic_numbers = vec![6, 6, 6, 6];
        input.centroid_atom_indices = Some(vec![0, 1, 2, 3]);
        let config = c02_config();
        let combinations = crate::anchors::compatible_combinations(&input, &config)
            .unwrap()
            .combinations;
        let provider = RecordingProvider::new();
        let plan = plan_with_provider(
            &input,
            &config,
            &crate::orientations(input.source_seed, config.orientation_count).unwrap(),
            &combinations,
            24,
            AllocationPolicy::G2F1Mixed,
            &provider,
        )
        .unwrap();
        assert_eq!(plan.slots.len(), 24);
    }

    #[test]
    fn p0_explicit_all_heavy_metadata_matches_legacy_query_coordinates() {
        let legacy = c02_input();
        let config = c02_config();
        let combinations = crate::anchors::compatible_combinations(&legacy, &config)
            .unwrap()
            .combinations;
        let orientations = crate::orientations(legacy.source_seed, config.orientation_count).unwrap();
        let legacy_provider = RecordingProvider::new();
        let legacy_plan = plan_with_provider(
            &legacy,
            &config,
            &orientations,
            &combinations,
            24,
            AllocationPolicy::G2F1Mixed,
            &legacy_provider,
        )
        .unwrap();

        let mut explicit = c02_input();
        explicit.legacy_all_atom_centroid = false;
        explicit.ligand_atomic_numbers = vec![6, 6, 6, 6];
        explicit.centroid_atom_indices = Some(vec![0, 1, 2, 3]);
        let explicit_provider = RecordingProvider::new();
        let explicit_plan = plan_with_provider(
            &explicit,
            &config,
            &orientations,
            &combinations,
            24,
            AllocationPolicy::G2F1Mixed,
            &explicit_provider,
        )
        .unwrap();
        for (left, right) in legacy_plan.slots.iter().zip(&explicit_plan.slots) {
            assert_eq!(left.orientation_index, right.orientation_index);
            assert_eq!(left.combination_index, right.combination_index);
            let a = left.query.as_ref().unwrap().position;
            let b = right.query.as_ref().unwrap().position;
            assert!((a.minus(b)).norm() < 1.0e-12);
        }
    }

    #[test]
    fn p0_pose_geometry_export_carries_coordinates_and_centroid() {
        let input = c02_input();
        let config = c02_config();
        let rows = enumerate_pose_geometry_export(&input, &config).unwrap();
        assert_eq!(rows.len(), 24);
        let heavy: Vec<usize> = (0..4).collect();
        for row in &rows {
            assert_eq!(row.coordinates_angstrom.len(), input.ligand_atoms.len());
            assert_eq!(row.geometry_sha256.len(), 64);
            let mut sum = Vec3::new(0.0, 0.0, 0.0);
            for index in &heavy {
                sum = sum.plus(row.coordinates_angstrom[*index]);
            }
            let centroid = sum.scale(1.0 / heavy.len() as f64);
            assert!((centroid.minus(row.heavy_centroid)).norm() <= 1e-9);
        }
    }

    #[test]
    fn p0_pose_geometry_manifest_is_deterministic_and_ordered() {
        let input = c02_input();
        let config = c02_config();
        let a = enumerate_pose_geometry_manifest(&input, &config).unwrap();
        let b = enumerate_pose_geometry_manifest(&input, &config).unwrap();
        assert_eq!(a, b);
        assert_eq!(a.len(), 24);
        assert!(a.iter().all(|(_, _, _, digest)| digest.len() == 64));
        let mut sorted = a.clone();
        sorted.sort_by_key(|(oi, ci, _, _)| (*oi, *ci));
        assert_eq!(a, sorted);
    }

    #[test]
    fn p0_canonical_centroid_golden_digest() {
        let mut input = c02_input();
        input.legacy_all_atom_centroid = false;
        input.ligand_atomic_numbers = vec![1, 6, 1, 8];
        input.centroid_atom_indices = Some(vec![1, 3]);
        assert_eq!(
            centroid_definition_sha256(&input),
            "019dfd80bff02d9273e71e06f14e90ffcf31c2bb26c7c1474e48ff58a3c7407e"
        );
    }

    #[test]
    fn p0_g0_and_g1_do_not_require_metadata() {
        let mut input = c02_input();
        input.legacy_all_atom_centroid = false;
        let config = c02_config();
        let combinations = crate::anchors::compatible_combinations(&input, &config)
            .unwrap()
            .combinations;
        let orientations = crate::orientations(input.source_seed, config.orientation_count).unwrap();
        for policy in [AllocationPolicy::BaselineG0, AllocationPolicy::ReceptorExposure] {
            let plan = plan(&input, &config, &orientations, &combinations, 12, policy).unwrap();
            assert_eq!(plan.slots.len(), 12);
            assert!(plan.slots.iter().all(|slot| slot.query.is_none()));
        }
    }

}

#[cfg(test)]
mod c06_checks {
    use super::*;
    use crate::model::{
        AnchorId, AnchorKind, LigandAnchor, LigandAtom, ReceptorAtom, SurfaceId, SurfaceSample,
    };
    use std::cell::RefCell;
    use std::fmt::Write as _;
    use std::fs;

    struct C06Provider {
        queries: RefCell<Vec<((usize, usize), Vec3, String)>>,
    }

    impl C06Provider {
        fn new() -> Self {
            Self {
                queries: RefCell::new(Vec::new()),
            }
        }
    }

    impl ConstraintRegionProvider for C06Provider {
        fn query_at(
            &self,
            _combination: &AnchorCombination,
            oi: usize,
            ci: usize,
            position: Vec3,
            candidate_key: &str,
            geometry_sha256: Option<&str>,
        ) -> Result<AllocationQuery, SearchError> {
            self.queries
                .borrow_mut()
                .push(((oi, ci), position, candidate_key.to_string()));
            Ok(AllocationQuery {
                position,
                status: RegionStatus::Feasible,
                region_id: None,
                geometry_sha256: None,
            })
        }
    }

    fn c06_input() -> SearchInput {
        let receptor_atoms = (0..12)
            .map(|k| {
                let theta = 2.0 * std::f64::consts::PI * k as f64 / 12.0;
                ReceptorAtom {
                    position_angstrom: Vec3::new(
                        13.0 * theta.cos(),
                        13.0 * theta.sin(),
                        1.5 * (k % 3) as f64 - 1.5,
                    ),
                    vdw_radius_angstrom: 2.0,
                    epsilon_kcal_per_mol: 0.15,
                    charge_elementary: -0.2,
                }
            })
            .collect();
        let ligand_atoms = [
            Vec3::new(0.0, 0.0, 0.0),
            Vec3::new(0.15, 0.0, 0.0),
            Vec3::new(-0.15, 0.0, 0.0),
            Vec3::new(0.0, 0.15, 0.0),
        ]
        .into_iter()
        .map(|position_angstrom| LigandAtom {
            position_angstrom,
            vdw_radius_angstrom: 1.6,
            epsilon_kcal_per_mol: 0.2,
            charge_elementary: 0.1,
        })
        .collect();
        let surface_samples = (0..12)
            .map(|k| {
                let theta = 2.0 * std::f64::consts::PI * k as f64 / 12.0;
                let z = -2.0 + 4.0 * ((k / 8) as f64 / 3.0);
                let radius = if k % 2 == 0 { 4.5 } else { 6.0 };
                SurfaceSample {
                    id: SurfaceId(k as u32),
                    position_angstrom: Vec3::new(radius * theta.cos(), radius * theta.sin(), z),
                    outward_normal: Vec3::new(theta.cos(), theta.sin(), 0.0),
                    anchor_kind: AnchorKind::Hydrophobe,
                }
            })
            .collect();
        SearchInput {
            legacy_all_atom_centroid: true,
            ligand_atomic_numbers: Vec::new(),
            centroid_atom_indices: None,
            source_seed: [7u8; 32],
            ligand_atoms,
            ligand_anchors: vec![LigandAnchor {
                id: AnchorId(0),
                atom_index: 0,
                direction: Vec3::new(1.0, 0.0, 0.0),
                kind: AnchorKind::Hydrophobe,
            }],
            receptor_atoms,
            surface_samples,
        }
    }

    fn c06_config() -> SearchConfig {
        SearchConfig {
            orientation_count: 2,
            generated_candidate_limit: 12,
            coarse_keep: 12,
            refinement_keep: 12,
            top_k: 5,
            refinement_steps: 1,
            placement_clearance_angstrom: 1.5,
            ..SearchConfig::default()
        }
    }

    #[test]
    #[ignore = "C06 exact-centroid dump is executed only under the C06 approval"]
    fn c06_dump_exact_centroids() {
        let input = c06_input();
        let config = c06_config();
        let combinations = crate::anchors::compatible_combinations(&input, &config)
            .unwrap()
            .combinations;
        let orientation_values = crate::orientations(input.source_seed, 2).unwrap();
        let provider = C06Provider::new();
        plan_with_provider(
            &input,
            &config,
            &orientation_values,
            &combinations,
            12,
            AllocationPolicy::G2F1Mixed,
            &provider,
        )
        .unwrap();
        let identity = expected_snapshot_identity(&input, &config, &combinations).unwrap();
        let mut text = String::new();
        writeln!(text, "snapshot_version 2").unwrap();
        writeln!(text, "identity_input {}", identity.search_input_sha256).unwrap();
        writeln!(text, "identity_config {}", identity.search_config_sha256).unwrap();
        writeln!(text, "identity_universe {}", identity.candidate_universe_sha256).unwrap();
        writeln!(text, "identity_centroid {}", identity.centroid_definition_sha256).unwrap();
        writeln!(
            text,
            "identity_constraintspace {}",
            identity.constraintspace_sha256
        )
        .unwrap();
        let mut rows = 0usize;
        for ((oi, ci), position, key) in provider.queries.borrow().iter() {
            writeln!(
                text,
                "{oi} {ci} {:.12} {:.12} {:.12} {key}",
                position.x, position.y, position.z
            )
            .unwrap();
            rows += 1;
        }
        assert_eq!(rows, 24);
        let path = std::env::var("B3G_C06_DUMP").expect("B3G_C06_DUMP must name the dump path");
        fs::write(path, text).unwrap();
    }

    #[test]
    #[ignore = "C06 replay is executed after the approved live CS classification"]
    fn c06_replay_snapshot_binds_exact_centroids() {
        let input = c06_input();
        let config = c06_config();
        let combinations = crate::anchors::compatible_combinations(&input, &config)
            .unwrap()
            .combinations;
        let dump_path = std::env::var("B3G_C06_DUMP").expect("B3G_C06_DUMP must name the dump");
        let text = fs::read_to_string(&dump_path).unwrap();
        let mut expected = std::collections::BTreeMap::new();
        for line in text.lines() {
            let fields: Vec<&str> = line.split_whitespace().collect();
            if fields.len() != 6 || fields[0] == "snapshot_version" || fields[0].starts_with("identity_") {
                continue;
            }
            let oi: usize = fields[0].parse().unwrap();
            let ci: usize = fields[1].parse().unwrap();
            let position = Vec3::new(
                fields[2].parse().unwrap(),
                fields[3].parse().unwrap(),
                fields[4].parse().unwrap(),
            );
            expected.insert((oi, ci), position);
        }
        assert_eq!(expected.len(), 24);

        let plan = plan(
            &input,
            &config,
            &crate::orientations(input.source_seed, 2).unwrap(),
            &combinations,
            12,
            AllocationPolicy::G2F1Mixed,
        )
        .unwrap();
        let manifest = manifest(&input, &combinations, &plan).unwrap();
        assert_eq!(manifest.len(), 12);
        for entry in &manifest {
            let position = entry.query_position.expect("C06 manifest must be queried");
            let wanted = expected
                .get(&(entry.orientation_index, entry.combination_index))
                .expect("C06 snapshot key must exist");
            assert!(
                position.minus(*wanted).norm() <= EXACT_CENTROID_TOLERANCE_ANGSTROM,
                "C06 manifest query position does not match dump"
            );
            assert_eq!(entry.position_kind, "EXACT_CENTROID");
        }
        let f1: Vec<_> = manifest
            .iter()
            .filter(|entry| entry.allocation_source == "F1_SELECTED")
            .collect();
        let g0_reserved = manifest
            .iter()
            .filter(|entry| entry.allocation_source == "G0_RESERVED")
            .count();
        let g0_fill = manifest
            .iter()
            .filter(|entry| entry.allocation_source == "G0_FILL")
            .count();
        let max_delta = manifest
            .iter()
            .map(|entry| {
                entry
                    .query_position
                    .map(|position| {
                        position
                            .minus(*expected.get(&(entry.orientation_index, entry.combination_index)).unwrap())
                            .norm()
                    })
                    .unwrap_or(f64::INFINITY)
            })
            .fold(0.0f64, f64::max);
        eprintln!(
            "C06 f1={} g0_reserved={} g0_fill={} total={} max_delta={max_delta:.12}",
            f1.len(),
            g0_reserved,
            g0_fill,
            manifest.len()
        );
        assert_eq!(manifest.len(), 12);
        assert_eq!(g0_reserved, 6);
        assert_eq!(g0_fill, 0);
        assert_eq!(f1.len(), 6);
        assert_eq!(plan.provider_query_count, 24);
        assert_eq!(plan.provider_query_success_count, 24);
        assert!(f1.iter().all(|entry| entry.region == RegionStatus::Feasible));
        let g0 = order(
            &input,
            2,
            &combinations,
            12,
            AllocationPolicy::BaselineG0,
        )
        .unwrap();
        let independent_prefix: std::collections::BTreeSet<_> =
            g0.into_iter().take(6).collect();
        assert!(
            f1.iter().all(|entry| !independent_prefix
                .contains(&(entry.orientation_index, entry.combination_index))),
            "F1_SELECTED must be disjoint from the independently generated G0 prefix"
        );
        assert!(manifest.iter().any(|entry| entry.region == RegionStatus::Infeasible));
    }
}
