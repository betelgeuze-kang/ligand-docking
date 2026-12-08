//! Authored, NOT executed in the merged source-only lane.
//!
//! These tests encode the A2 contract checks plus the FC02 failure-evidence
//! checks (T18 fail-closed terminal evidence, one-shot consumption on failure,
//! partial snapshot capture, append-only per-run ledger, fsynced external log).
//! They are compiled only with `research-instrumentation`; a production build
//! sees zero tests from this file. No CI or human has executed them yet.

#![cfg(feature = "research-instrumentation")]

use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::{SystemTime, UNIX_EPOCH};

use betelgeuze_docking_search::{
    generate_geometry_candidates, search_short_range, select_candidates,
    selection_event_payload_sha256, selection_manifest_sha256, selection_sha256_hex, AnchorId,
    AnchorKind, LigandAnchor, LigandAtom, ReceptorAtom, SearchConfig, SearchErrorCode, SearchInput,
    SelectionAdmission, SelectionEvidenceRoot, SelectionExternalLogStatus, SelectionFailure,
    SelectionLockOutcome, SelectionProvenance, SelectionReceiptKind, SelectionStage,
    SelectionTerminalStatus, ShortRangeConfig, SurfaceId, SurfaceSample, Vec3,
    SELECTION_BLOCKED_ACTIVE_OWNER, SELECTION_COMMIT_STATE_UNKNOWN, SELECTION_RECOVERED_INCOMPLETE,
    SELECTION_SLOT_COUNT,
};

fn fixture() -> SearchInput {
    let mut ligand_atoms = Vec::new();
    for x in 0..4 {
        for y in 0..4 {
            for z in 0..3 {
                ligand_atoms.push(LigandAtom {
                    position_angstrom: Vec3::new(
                        (f64::from(x) - 1.5) * 2.5,
                        (f64::from(y) - 1.5) * 2.5,
                        (f64::from(z) - 1.0) * 2.5,
                    ),
                    vdw_radius_angstrom: 1.7,
                    epsilon_kcal_per_mol: 0.1,
                    charge_elementary: 0.0,
                });
            }
        }
    }
    assert_eq!(ligand_atoms.len(), 48);

    let mut receptor_atoms = Vec::new();
    let golden = std::f64::consts::PI * (3.0 - 5.0f64.sqrt());
    for index in 0..648 {
        let y = 1.0 - (index as f64 / 647.0) * 2.0;
        let radius = (1.0 - y * y).sqrt();
        let theta = golden * index as f64;
        receptor_atoms.push(ReceptorAtom {
            position_angstrom: Vec3::new(theta.cos() * radius, y, theta.sin() * radius).scale(15.0),
            vdw_radius_angstrom: 1.7,
            epsilon_kcal_per_mol: 0.1,
            charge_elementary: 0.0,
        });
    }
    assert_eq!(receptor_atoms.len(), 648);

    SearchInput {
        source_seed: [0x42; 32],
        ligand_atomic_numbers: Vec::new(),
        centroid_atom_indices: None,
        legacy_all_atom_centroid: false,
        ligand_atoms,
        ligand_anchors: vec![LigandAnchor {
            id: AnchorId(1),
            atom_index: 0,
            direction: Vec3::new(0.0, 1.0, 0.0),
            kind: AnchorKind::Hydrophobe,
        }],
        receptor_atoms,
        surface_samples: vec![SurfaceSample {
            id: SurfaceId(1),
            position_angstrom: Vec3::new(0.0, 5.0, 0.0),
            outward_normal: Vec3::new(0.0, -1.0, 0.0),
            anchor_kind: AnchorKind::Hydrophobe,
        }],
    }
}

fn config() -> SearchConfig {
    SearchConfig {
        orientation_count: 64,
        generated_candidate_limit: 64,
        coarse_keep: 64,
        refinement_keep: 64,
        top_k: 10,
        refinement_steps: 12,
        ..SearchConfig::default()
    }
}

fn complete_permutation(indices: &[usize]) -> bool {
    let mut sorted = indices.to_vec();
    sorted.sort_unstable();
    sorted == (0..SELECTION_SLOT_COUNT).collect::<Vec<_>>()
}

fn unique_root(label: &str) -> SelectionEvidenceRoot {
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .expect("clock after epoch")
        .as_nanos();
    let path = std::env::temp_dir().join(format!(
        "o24-fc02-{label}-{}-{nanos}",
        std::process::id()
    ));
    SelectionEvidenceRoot::open(&path).expect("test evidence root opens")
}

fn digest(hex: &str) -> [u8; 32] {
    assert_eq!(hex.len(), 64);
    let mut bytes = [0u8; 32];
    for (index, byte) in bytes.iter_mut().enumerate() {
        *byte = u8::from_str_radix(&hex[index * 2..index * 2 + 2], 16).expect("hex digest");
    }
    bytes
}

fn provenance() -> SelectionProvenance {
    SelectionProvenance::new(
        [0x44; 32],
        digest("0637893dfd200150187cbbf1e612ad01c8ccf8eaaf566365405334745064d938"),
        selection_manifest_sha256("merged-authored-test"),
        [0x55; 32],
    )
    .expect("provenance digests are non-zero")
}

fn hex_digest(value: [u8; 32]) -> String {
    let mut text = String::with_capacity(64);
    for byte in value {
        text.push_str(&format!("{byte:02x}"));
    }
    text
}

fn read_hex(path: &PathBuf) -> String {
    let bytes = std::fs::read(path).expect("evidence file exists");
    selection_sha256_hex(&bytes)
}

/// Domain separators for the frozen evidence digests. The product hashes
/// `domain || 0x00 || u64_be(len) || payload` (`selection_digest` in
/// src/search.rs); a plain file hash is a different value, so every frozen
/// digest is recomputed here from the bytes on disk with the same framing.
const LEDGER_DOMAIN: &str = "o24.r2.selection_ledger.v1";
const RECEIPT_DOMAIN: &str = "o24.r2.selection_receipt.v1";

fn framed_digest_hex(domain: &str, bytes: &[u8]) -> String {
    let mut buffer = Vec::with_capacity(domain.len() + 1 + 8 + bytes.len());
    buffer.extend_from_slice(domain.as_bytes());
    buffer.push(0u8);
    buffer.extend_from_slice(&(bytes.len() as u64).to_be_bytes());
    buffer.extend_from_slice(bytes);
    selection_sha256_hex(&buffer)
}

fn read_framed(path: &PathBuf, domain: &str) -> String {
    framed_digest_hex(domain, &std::fs::read(path).expect("evidence bytes"))
}

fn read_text(path: &PathBuf) -> String {
    std::fs::read_to_string(path).expect("evidence text file exists")
}

fn fixture_approval() -> [u8; 32] {
    [0x11; 32]
}

#[test]
fn t01_t07_t09_t16_t20_t21_success_contract() {
    let input = fixture();
    let config = config();
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let root = unique_root("success");
    let snapshot = select_candidates(
        &input,
        &config,
        Some(15_000_000),
        [0x11; 32],
        &admission,
        &root,
        &provenance(),
    )
    .expect("selection-only entry must stop after detailed_select");

    // T02/T04: 64 rows in slot order, complete native permutations.
    assert_eq!(snapshot.rows.len(), 64);
    assert_eq!(snapshot.coarse_indices.len(), 64);
    assert_eq!(snapshot.refinement_indices.len(), 64);
    assert!(complete_permutation(&snapshot.coarse_indices));
    assert!(complete_permutation(&snapshot.refinement_indices));
    for (slot, row) in snapshot.rows.iter().enumerate() {
        assert_eq!(row.slot_index, slot);
        assert_eq!(row.coordinates_angstrom.len(), 48);
        assert!(row
            .coordinates_angstrom
            .iter()
            .all(|position| position.is_finite()));
    }

    // T03: every score is finite.
    assert!(snapshot
        .coarse_scores
        .iter()
        .all(|score| score.is_finite()));
    assert!(snapshot
        .detailed_scores
        .iter()
        .all(|score| score.is_finite()));

    // T09/T10: the entry stops before refinement and reports a success receipt.
    assert!(snapshot.selection_only);
    assert_eq!(snapshot.receipt.terminal_status, "SUCCESS");
    assert!(snapshot.receipt.has_valid_sha256());
    // T15: the receipt binds the ledger but cannot equal it (acyclic DAG).
    assert_ne!(snapshot.receipt.sha256, snapshot.ledger.sha256);
    assert_eq!(snapshot.receipt.metadata_sha256, Some(snapshot.metadata.sha256));
    assert_eq!(snapshot.receipt.ledger_sha256, Some(snapshot.ledger.sha256));

    // FC02: success writes terminal evidence and no partial snapshot.
    let evidence = &snapshot.evidence;
    assert!(evidence.partial_snapshot_path.is_none());
    assert!(evidence.partial_snapshot_sha256.is_none());
    assert_eq!(
        read_framed(&evidence.receipt_path, RECEIPT_DOMAIN),
        hex_digest(evidence.receipt_sha256)
    );
    assert_eq!(
        read_framed(&evidence.ledger_path, LEDGER_DOMAIN),
        hex_digest(evidence.ledger_document_sha256)
    );
    assert_eq!(
        snapshot.receipt.ledger_sha256,
        Some(evidence.ledger_payload_sha256)
    );
    let receipt_text = read_text(&evidence.receipt_path);
    assert!(receipt_text.contains("\"terminal_status\":\"SUCCESS\""));
    assert!(receipt_text.contains("\"receipt_kind\":\"SUCCESS_RECEIPT\""));
    let external = read_text(&evidence.external_log_path);
    assert!(external.contains(&hex_digest(evidence.receipt_sha256)));
    assert!(external.contains("\"event\":\"SUCCESS_TERMINAL\""));

    // T07/T20/T21: actual counters observed by instrumented loops equal the
    // admission's static expectation exactly, and the total is the checked sum.
    let counters = snapshot.counters;
    assert_eq!(counters.coarse_candidates_scored, 64);
    assert_eq!(counters.coarse_ligand_atom_ops, 6144);
    assert_eq!(counters.coarse_receptor_overlap_checks, 41472);
    assert_eq!(counters.detailed_candidates_scored, 64);
    assert_eq!(counters.detailed_atom_pair_checks, 1_990_656);
    assert_eq!(counters.placement_pair_checks, 0);
    assert_eq!(counters.selector_pair_checks_total, 2_032_128);
    assert_eq!(counters.placement_attempts, 64);
    assert_eq!(counters.placement_transforms, 64);
    assert_eq!(counters.placement_successes, 64);
    assert_eq!(counters.placement_failures, 0);

    // T16: geometry and product scoring are identical term-for-term.
    let geometry = generate_geometry_candidates(&input, &config)
        .expect("geometry product path must remain runnable for equivalence");
    let product = search_short_range(&input, &config, ShortRangeConfig::default())
        .expect("product path must remain runnable for equivalence");
    for row in &snapshot.rows {
        let geometry_row = geometry
            .iter()
            .find(|candidate| candidate.slot_index == row.slot_index)
            .expect("geometry row exists for every slot");
        assert_eq!(geometry_row.key, row.identity_key);
        assert_eq!(geometry_row.coordinates_angstrom, row.coordinates_angstrom);
        let product_row = product
            .candidate_rows
            .iter()
            .find(|candidate| candidate.slot_index == row.slot_index)
            .expect("product row exists for every slot");
        assert_eq!(product_row.key, row.identity_key);
        assert_eq!(
            product_row
                .coarse_score
                .expect("product coarse score")
                .to_bits(),
            row.coarse_score.to_bits()
        );
        assert_eq!(
            product_row
                .detailed_score
                .expect("product detailed score")
                .to_bits(),
            row.detailed_score.to_bits()
        );
    }
}

#[test]
fn t19_token_is_one_shot_and_consumed_on_failure() {
    let input = fixture();
    let config = config();
    let root = unique_root("one-shot");

    // R53E P0 t19 arm 1: a committed token replays its own terminal outcome.
    // The token is burned by the first run, so the replay reports the
    // historical burn (`consumed_token = true`), while the *second admission
    // object* is never consumed and no evidence is rewritten.
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    assert!(!admission.is_consumed());
    let first = select_candidates(
        &input,
        &config,
        Some(15_000_000),
        [0x19; 32],
        &admission,
        &root,
        &provenance(),
    )
    .expect("first run succeeds");
    assert!(admission.is_consumed());
    let run_directory = run_directory_of(&root, [0x19; 32]);
    let marker_before = terminal_commit_text(&run_directory);
    let receipt_before = std::fs::read(&first.evidence.receipt_path).expect("receipt");

    let replay_admission = SelectionAdmission::new_with_approval(fixture_approval());
    let replay = select_candidates(
        &input,
        &config,
        Some(15_000_000),
        [0x19; 32],
        &replay_admission,
        &root,
        &provenance(),
    )
    .expect_err("one-shot replay must be refused");
    assert_eq!(replay.code(), SearchErrorCode::InvalidConfiguration);
    assert!(
        replay.detail().contains("ALREADY_COMMITTED"),
        "{}",
        replay.detail()
    );
    assert_eq!(
        replay.failed_at_stage,
        SelectionStage::EvidenceInitialisation
    );
    // The replay reports the original outcome, never a fresh violation.
    assert_eq!(replay.terminal_status, SelectionTerminalStatus::Success);
    assert_eq!(replay.receipt_kind, SelectionReceiptKind::Success);
    assert!(
        replay.consumed_token,
        "the historical burn of the first run is reported"
    );
    assert!(
        !replay_admission.is_consumed(),
        "the replay must not consume a second admission"
    );
    assert_eq!(
        replay.run_directory.as_deref(),
        Some(run_directory.as_path())
    );
    assert!(replay.receipt_path.is_none());
    assert!(!replay.evidence_written);
    assert_eq!(terminal_commit_text(&run_directory), marker_before);
    assert_eq!(
        std::fs::read(&first.evidence.receipt_path).expect("receipt"),
        receipt_before
    );
    assert_eq!(first.evidence.run_directory, run_directory);

    // R53E P0 t19 arm 2: a failure after claim publication burns the token
    // too. The failed run owns a verified FAILURE terminal commit, so the
    // replay reports that original failure; neither the burned admission nor a
    // fresh admission may restart the token.
    let failing_admission = SelectionAdmission::new_with_approval(fixture_approval());
    let failing = select_candidates(
        &input,
        &config,
        None,
        [0x1a; 32],
        &failing_admission,
        &root,
        &provenance(),
    )
    .expect_err("null cap must fail after consuming the token");
    assert!(failing.consumed_token);
    assert!(failing_admission.is_consumed());
    assert_eq!(failing.failed_at_stage, SelectionStage::PairCapAdmission);
    assert_eq!(failing.terminal_status, SelectionTerminalStatus::Failure);
    let failed_run = run_directory_of(&root, [0x1a; 32]);
    let failed_marker = terminal_commit_text(&failed_run);
    assert!(
        failed_marker.contains("\"terminal_status\":\"FAILURE\""),
        "{failed_marker}"
    );

    let burned = select_candidates(
        &input,
        &config,
        Some(15_000_000),
        [0x1a; 32],
        &failing_admission,
        &root,
        &provenance(),
    )
    .expect_err("a burned token never restarts");
    assert!(
        burned.detail().contains("ALREADY_COMMITTED"),
        "{}",
        burned.detail()
    );
    assert_eq!(burned.terminal_status, SelectionTerminalStatus::Failure);
    assert_eq!(burned.receipt_kind, SelectionReceiptKind::Failure);
    assert_eq!(
        burned.run_directory.as_deref(),
        Some(failed_run.as_path())
    );
    assert!(!burned.evidence_written);
    assert_eq!(terminal_commit_text(&failed_run), failed_marker);

    let fresh_admission = SelectionAdmission::new_with_approval(fixture_approval());
    let fresh = select_candidates(
        &input,
        &config,
        Some(15_000_000),
        [0x1a; 32],
        &fresh_admission,
        &root,
        &provenance(),
    )
    .expect_err("a fresh admission cannot resurrect a burned token");
    assert!(
        fresh.detail().contains("ALREADY_COMMITTED"),
        "{}",
        fresh.detail()
    );
    assert!(!fresh_admission.is_consumed());
}

#[test]
fn t18_fail_closed_for_null_cap_and_forbidden_config() {
    let input = fixture();
    let search_config = config();
    let root = unique_root("fail-closed");

    let null_cap_admission = SelectionAdmission::new_with_approval(fixture_approval());
    let null_cap = select_candidates(
        &input,
        &search_config,
        None,
        [0x21; 32],
        &null_cap_admission,
        &root,
        &provenance(),
    );
    let failure = null_cap.expect_err("null cap must reject-not-admit");
    assert_eq!(failure.code(), SearchErrorCode::InvalidConfiguration);
    assert!(failure.evidence_written);
    assert!(failure.evidence_error.is_none());
    let receipt_path = failure.receipt_path.as_ref().expect("failure receipt path");
    assert_eq!(
        read_framed(receipt_path, RECEIPT_DOMAIN),
        hex_digest(failure.receipt_sha256.expect("receipt digest"))
    );
    let receipt_text = read_text(receipt_path);
    assert!(receipt_text.contains("\"terminal_status\":\"FAILURE\""));
    assert!(receipt_text.contains("\"receipt_kind\":\"FAILURE_RECEIPT\""));
    assert!(receipt_text.contains("\"failed_at_stage\":\"pair_cap_admission\""));
    assert!(!receipt_text.contains("SUCCESS_RECEIPT"));
    assert!(failure.partial_snapshot_path.is_none());
    let ledger_path = failure.failure_ledger_path.as_ref().expect("failure ledger");
    // The writer stores exactly `entry + b"\n"`: one canonical entry, one LF,
    // nothing else. The digest is the plain SHA-256 of the entry bytes alone,
    // so drop exactly that one trailing LF (never a general trim).
    let ledger_bytes = std::fs::read(ledger_path).expect("failure ledger bytes");
    let (terminator, entry_bytes) = ledger_bytes
        .split_last()
        .expect("the failure ledger is never empty");
    assert_eq!(*terminator, b'\n', "the entry is followed by exactly one LF");
    assert!(!entry_bytes.ends_with(b"\n"), "no second trailing LF");
    let entry_text = std::str::from_utf8(entry_bytes).expect("entry text");
    assert_eq!(
        entry_text,
        failure
            .failure_ledger_entry
            .as_deref()
            .expect("failure ledger entry")
    );
    assert_eq!(
        hex_digest(failure.failure_ledger_sha256.expect("ledger digest")),
        selection_sha256_hex(entry_bytes)
    );

    let mut forbidden = config();
    forbidden.export_energy_terms = true;
    let forbidden_admission = SelectionAdmission::new_with_approval(fixture_approval());
    let forbidden_result = select_candidates(
        &input,
        &forbidden,
        Some(15_000_000),
        [0x22; 32],
        &forbidden_admission,
        &root,
        &provenance(),
    );
    let failure = forbidden_result.expect_err("forbidden config must reject");
    assert_eq!(failure.code(), SearchErrorCode::InvalidConfiguration);
    assert_eq!(
        failure.failed_at_stage,
        SelectionStage::ConfigurationValidation
    );
    assert!(forbidden_admission.is_consumed());
    assert!(failure.evidence_written);
}

#[test]
fn fc02_partial_snapshot_preserves_last_valid_selection_state() {
    let input = fixture();
    let config = config();
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let root = unique_root("partial");
    // Coarse selection reserves 41_472 pair checks; the first detailed candidate
    // reserves another 1_990_656, so a 41_473 cap fails before detailed work.
    let failure = select_candidates(
        &input,
        &config,
        Some(41_473),
        [0x31; 32],
        &admission,
        &root,
        &provenance(),
    )
    .expect_err("detailed-stage cap must fail closed");

    assert_eq!(failure.code(), SearchErrorCode::CompositeWorkLimit);
    assert_eq!(
        failure.failed_at_stage,
        SelectionStage::DetailedSelection
    );
    assert_eq!(failure.terminal_status, SelectionTerminalStatus::Failure);
    assert!(failure.consumed_token);
    assert!(failure.evidence_written);

    let counters = failure.counters.expect("failure preserves actual counters");
    assert_eq!(counters.coarse_candidates_scored, 64);
    assert_eq!(counters.coarse_receptor_overlap_checks, 41_472);
    assert_eq!(counters.detailed_candidates_scored, 0);
    assert_eq!(counters.detailed_atom_pair_checks, 0);
    // selector_pair_checks_total is the observed sum (coarse + detailed), not
    // the number of detailed pairs: 41,472 coarse overlap checks, none detailed.
    assert_eq!(counters.selector_pair_checks_total, 41_472);

    let snapshot_path = failure
        .partial_snapshot_path
        .as_ref()
        .expect("selection-stage failure keeps a partial snapshot");
    let snapshot_bytes = std::fs::read(snapshot_path).expect("partial snapshot exists");
    assert!(snapshot_bytes.starts_with(b"O24R2MERGEDPARTIALSNAPSHOT\0"));
    // The writer records these fields in this order; the old fixed-size reader
    // looked for the slot count at [227..235) and could never accept this file.
    assert_eq!(&snapshot_bytes[27..31], &1u32.to_be_bytes());
    assert_eq!(&snapshot_bytes[31..35], &2u32.to_be_bytes());
    assert_eq!(&snapshot_bytes[35..39], &9u32.to_be_bytes());
    assert_eq!(&snapshot_bytes[259..267], &64u64.to_be_bytes());
    assert!(snapshot_bytes.len() > 235 + 64 * 29);
    assert_eq!(
        selection_sha256_hex(&snapshot_bytes),
        hex_digest(failure.partial_snapshot_sha256.expect("partial digest"))
    );
    // Fail-closed: the partial snapshot is never a success input.
    assert!(failure.receipt_path.is_some());
    let receipt_text = read_text(failure.receipt_path.as_ref().expect("receipt"));
    assert!(receipt_text.contains("\"terminal_status\":\"FAILURE\""));
    assert!(receipt_text.contains("\"partial_snapshot_sha256\":\""));
    assert!(!receipt_text.contains("SUCCESS_RECEIPT"));

    // Re-entry must read the failure marker and its real partial bytes back
    // through the verifier, not re-enter the selection.
    let replay = select_candidates(
        &input,
        &config,
        Some(41_473),
        [0x31; 32],
        &SelectionAdmission::new_with_approval(fixture_approval()),
        &root,
        &provenance(),
    )
    .expect_err("a committed failure token is never re-entered");
    assert_eq!(replay.code(), SearchErrorCode::InvalidConfiguration);
    assert!(replay.detail().contains("ALREADY_COMMITTED"));
    assert_eq!(
        std::fs::read(snapshot_path).expect("partial snapshot remains"),
        snapshot_bytes
    );
}

#[test]
fn fc02_failure_ledger_is_append_only_and_evidence_is_not_overwritten() {
    let input = fixture();
    let config = config();
    let root = unique_root("append");
    let first_admission = SelectionAdmission::new_with_approval(fixture_approval());
    let first = select_candidates(
        &input,
        &config,
        Some(15_000_000),
        [0x41; 32],
        &first_admission,
        &root,
        &provenance(),
    )
    .expect("first run succeeds");
    let receipt_before = std::fs::read(&first.evidence.receipt_path).expect("receipt");
    let ledger_before = std::fs::read(&first.evidence.ledger_path).expect("ledger");

    // A fresh admission object with the same token must not overwrite history.
    let second_admission = SelectionAdmission::new_with_approval(fixture_approval());
    let conflict = select_candidates(
        &input,
        &config,
        Some(15_000_000),
        [0x41; 32],
        &second_admission,
        &root,
        &provenance(),
    )
    .expect_err("existing run directory must not be overwritten");
    assert_eq!(
        conflict.failed_at_stage,
        SelectionStage::EvidenceInitialisation
    );
    assert_eq!(conflict.code(), SearchErrorCode::InvalidConfiguration);
    assert!(conflict.consumed_token);
    assert_eq!(
        conflict.run_directory.clone(),
        Some(run_directory_of(&root, [0x41; 32])),
        "ALREADY_COMMITTED names the committed run directory"
    );
    assert_eq!(
        std::fs::read(&first.evidence.receipt_path).expect("receipt still present"),
        receipt_before
    );
    assert_eq!(
        std::fs::read(&first.evidence.ledger_path).expect("ledger still present"),
        ledger_before
    );
    // A terminal replay is not a mutation: the winner's two events stay as they
    // are and the replay appends nothing (D-B: no claim, journal, receipt or
    // external-log record is changed by an ALREADY_COMMITTED return).
    let external = read_text(&first.evidence.external_log_path);
    assert!(external.contains("\"event\":\"SUCCESS_TERMINAL\""));
    assert!(!external.contains("\"event\":\"EVIDENCE_CONFLICT\""), "{external}");
    assert_eq!(external.lines().count(), 2, "only the winner's two events");

    // A symlinked evidence root is rejected instead of followed.
    #[cfg(unix)]
    {
        let real = std::env::temp_dir().join(format!(
            "o24-fc02-real-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .expect("clock")
                .as_nanos()
        ));
        std::fs::create_dir_all(&real).expect("real root");
        let link = std::env::temp_dir().join(format!(
            "o24-fc02-link-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .expect("clock")
                .as_nanos()
        ));
        std::os::unix::fs::symlink(&real, &link).expect("symlink");
        let rejected = SelectionEvidenceRoot::open(&link);
        assert!(rejected.is_err(), "symlinked evidence root must be rejected");
        std::fs::remove_file(&link).ok();
        std::fs::remove_dir_all(&real).ok();
    }
}

#[test]
fn fc02_concurrent_duplicate_token_is_rejected() {
    let root = unique_root("concurrent");
    // The harness creates the evidence skeleton before any writer runs; doing
    // it inside the race would make both threads collide on directory
    // creation (`create_dir_verified` never reuses an existing directory).
    let locks = runs_directory(&root).join("locks");
    std::fs::create_dir_all(&locks).expect("locks directory");
    let admission = Arc::new(SelectionAdmission::new_with_approval(fixture_approval()));
    let shared = Arc::new(Mutex::new(Vec::<Result<String, SelectionFailure>>::new()));
    std::thread::scope(|scope| {
        for _ in 0..2 {
            let admission = Arc::clone(&admission);
            let shared = Arc::clone(&shared);
            let root = &root;
            scope.spawn(move || {
                let outcome = select_candidates(
                    &fixture(),
                    &config(),
                    Some(15_000_000),
                    [0x51; 32],
                    &admission,
                    root,
                    &provenance(),
                )
                .map(|snapshot| hex_digest(snapshot.receipt.sha256));
                shared.lock().expect("outcome lock").push(outcome);
            });
        }
    });
    let outcomes = shared.lock().expect("outcome lock");
    assert_eq!(outcomes.len(), 2);
    let successes = outcomes.iter().filter(|result| result.is_ok()).count();
    let rejections: Vec<&SelectionFailure> =
        outcomes.iter().filter_map(|result| result.as_ref().err()).collect();
    assert_eq!(successes, 1, "exactly one concurrent caller may consume the token");
    assert_eq!(rejections.len(), 1, "the duplicate caller must be rejected");
    let rejection = rejections[0];
    // The loser is rejected once the token has evidence: ALREADY_COMMITTED when
    // the winner published first, RECOVERED_INCOMPLETE when it saw the claim
    // mid-run, BLOCKED_ACTIVE_OWNER if its flock attempt raced the writer.
    assert_eq!(
        rejection.failed_at_stage,
        SelectionStage::EvidenceInitialisation,
        "{}",
        rejection.detail()
    );
    assert!(
        ["ALREADY_COMMITTED", "RECOVERED_INCOMPLETE", "BLOCKED_ACTIVE_OWNER"]
            .iter()
            .any(|needle| rejection.detail().contains(needle)),
        "{}",
        rejection.detail()
    );
    assert!(!rejection.evidence_written);
    assert!(admission.is_consumed());
}

// ---------------------------------------------------------------------------
// P0 durability: TOCTOU-resistant creation and terminal-commit atomicity.
//
// Authored, NOT executed. Every test below fails closed at compile time if the
// descriptor-pinned creation, atomic publish or terminal-commit marker is
// removed from `selection_api`.
// ---------------------------------------------------------------------------

fn runs_directory(root: &SelectionEvidenceRoot) -> PathBuf {
    let runs = root.path().join("runs");
    std::fs::create_dir_all(&runs).expect("runs directory");
    runs
}

fn staging_directory(root: &SelectionEvidenceRoot) -> PathBuf {
    let staging = runs_directory(root).join(".staging");
    std::fs::create_dir_all(&staging).expect("staging directory");
    staging
}

/// Canonical V2 INCOMPLETE marker: keys are byte-sorted because the
/// canonical validator rejects any other object order.
fn incomplete_marker_text(token: [u8; 32]) -> String {
    format!(
        "{{\"admission_token_sha256\":\"{}\",\"created_at\":\"2026-12-05T00:00:00Z\",\"domain\":\"o24.r2.selection_terminal_commit.v1.1\",\"envelope_sha256\":null,\"event_payload_sha256\":null,\"evidence_complete\":false,\"ledger_sha256\":null,\"receipt_sha256\":null,\"schema\":\"betelgeuze.docking_selection_terminal_commit/1.1.0-acd2\",\"terminal_status\":\"INCOMPLETE\"}}",
        hex_digest(token)
    )
}

/// Change exactly one hex digit inside the first 64-character hex run, keeping
/// the JSON schema and length intact so the digest comparison is reached.
fn mutate_one_hex(text: &str) -> String {
    let bytes = text.as_bytes();
    let mut run = 0usize;
    let mut start = None;
    for (index, byte) in bytes.iter().enumerate() {
        if byte.is_ascii_hexdigit() {
            run += 1;
            if run == 64 {
                start = Some(index - 63);
                break;
            }
        } else {
            run = 0;
        }
    }
    let start = start.expect("document contains a 64-character hex digest");
    let mut mutated = text.to_owned();
    let digit = mutated.as_bytes()[start] as char;
    let replacement = if digit == '0' { "1" } else { "0" };
    mutated.replace_range(start..start + 1, replacement);
    mutated
}

fn run_directory_of(root: &SelectionEvidenceRoot, token: [u8; 32]) -> PathBuf {
    runs_directory(root).join(hex_digest(token))
}

fn terminal_commit_text(run_directory: &PathBuf) -> String {
    read_text(&run_directory.join("terminal-commit.json"))
}

/// Simulate an interrupted writer: a staged directory with one document but no
/// terminal commit, plus a published-looking directory with no commit either.
fn stage_interrupted_run(root: &SelectionEvidenceRoot, token: [u8; 32]) -> PathBuf {
    let staged = staging_directory(root).join(format!("{}-999-1", hex_digest(token)));
    std::fs::create_dir_all(&staged).expect("staged run directory");
    std::fs::write(staged.join("metadata.json"), b"{\"partial\":true}").expect("staged file");
    staged
}

#[test]
fn p0_success_run_is_terminal_committed_and_staging_is_empty() {
    let input = fixture();
    let config = config();
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let root = unique_root("p0-success-commit");
    let token = [0x61; 32];
    let snapshot = select_candidates(
        &input,
        &config,
        Some(15_000_000),
        token,
        &admission,
        &root,
        &provenance(),
    )
    .expect("success");

    // The reported run directory only exists because the publish happened.
    let run_directory = run_directory_of(&root, token);
    assert_eq!(snapshot.evidence.run_directory, run_directory);
    assert!(run_directory.is_dir());
    for file in [
        "metadata.json",
        "ledger.json",
        "receipt.json",
        "envelope.json",
        "terminal-commit.json",
    ] {
        assert!(run_directory.join(file).is_file(), "{file} must exist");
    }
    let commit = terminal_commit_text(&run_directory);
    assert!(commit.contains("\"terminal_status\":\"SUCCESS\""));
    assert!(commit.contains("\"evidence_complete\":true"));
    assert!(commit.contains(&format!("\"admission_token_sha256\":\"{}\"", hex_digest(token))));

    // The private staging area is never left behind as a run directory.
    let staging = root.path().join("runs").join(".staging");
    let leftovers = std::fs::read_dir(&staging)
        .expect("staging directory exists")
        .count();
    assert_eq!(leftovers, 0, "no staged directory may survive a commit");
}

#[test]
fn p0_failure_run_is_terminal_committed_with_complete_evidence() {
    let input = fixture();
    let config = config();
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let root = unique_root("p0-failure-commit");
    let token = [0x62; 32];
    let failure = select_candidates(
        &input,
        &config,
        None,
        token,
        &admission,
        &root,
        &provenance(),
    )
    .expect_err("null cap must reject");

    assert!(failure.evidence_written);
    let run_directory = run_directory_of(&root, token);
    assert_eq!(failure.run_directory.as_ref(), Some(&run_directory));
    let commit = terminal_commit_text(&run_directory);
    assert!(commit.contains("\"terminal_status\":\"FAILURE\""));
    assert!(commit.contains("\"evidence_complete\":true"));
    // The canonical DAG is unchanged: the envelope binds the receipt and the
    // ledger never names a receipt. Since P0-1 the failure ledger is written
    // and verified first, and the receipt binds the digest of that persisted
    // ledger, so the receipt's ledger binding is non-null and acyclic.
    let receipt = read_text(failure.receipt_path.as_ref().expect("receipt"));
    let ledger = read_text(&run_directory.join("ledger.json"));
    let envelope = read_text(&run_directory.join("envelope.json"));
    assert!(receipt.contains("\"terminal_status\":\"FAILURE\""));
    assert!(receipt.contains("\"ledger_sha256\":\""));
    assert!(!receipt.contains("\"ledger_sha256\":null"));
    assert!(envelope.contains(&format!(
        "\"receipt_sha256\":\"{}\"",
        hex_digest(failure.receipt_sha256.expect("receipt digest"))
    )));
    assert!(!ledger.contains("receipt_sha256"));
}

#[test]
fn p0_interrupted_staging_directory_is_marked_incomplete_and_never_restarted() {
    let root = unique_root("p0-staging-recovery");
    let token = [0x63; 32];
    let staged = stage_interrupted_run(&root, token);
    let claim = read_hex(&staged.join("metadata.json"));

    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let failure = select_candidates(
        &fixture(),
        &config(),
        Some(15_000_000),
        token,
        &admission,
        &root,
        &provenance(),
    )
    .expect_err("a token with interrupted evidence must not be restarted");

    // No durable claim exists for this token: the product takes the claim-less
    // recovery path and refuses to touch anything (D-B contract, Gate 5 R3).
    assert_eq!(failure.code(), SearchErrorCode::InternalInvariant);
    assert_eq!(failure.failed_at_stage, SelectionStage::EvidenceInitialisation);
    assert!(
        failure.detail().starts_with("SELECTION_RECOVERY_REQUIRED"),
        "{}",
        failure.detail()
    );
    assert!(
        failure.detail().contains(&hex_digest(token)),
        "{}",
        failure.detail()
    );
    assert!(failure.receipt_path.is_none());
    assert!(failure.run_directory.is_none());
    assert!(!failure.consumed_token);
    assert!(!failure.evidence_written);
    // Neither the staged evidence nor the marker was rewritten.
    assert_eq!(read_hex(&staged.join("metadata.json")), claim);
    assert!(!staged.join("terminal-commit.json").exists());
    assert!(!run_directory_of(&root, token).exists());
}

#[test]
fn p0_published_run_without_commit_is_marked_incomplete_without_overwrite() {
    let root = unique_root("p0-published-recovery");
    let token = [0x64; 32];
    let run_directory = run_directory_of(&root, token);
    std::fs::create_dir_all(&run_directory).expect("run directory");
    std::fs::write(run_directory.join("metadata.json"), b"{\"uncommitted\":true}")
        .expect("uncommitted metadata");
    let claim = read_hex(&run_directory.join("metadata.json"));

    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let failure = select_candidates(
        &fixture(),
        &config(),
        Some(15_000_000),
        token,
        &admission,
        &root,
        &provenance(),
    )
    .expect_err("an uncommitted run directory must not be reused");

    // No durable claim exists for this token: the claim-less recovery path
    // refuses to mutate the uncommitted run directory or invent a marker.
    assert_eq!(failure.code(), SearchErrorCode::InternalInvariant);
    assert_eq!(failure.failed_at_stage, SelectionStage::EvidenceInitialisation);
    assert!(
        failure.detail().starts_with("SELECTION_RECOVERY_REQUIRED"),
        "{}",
        failure.detail()
    );
    assert!(
        failure.detail().contains(&hex_digest(token)),
        "{}",
        failure.detail()
    );
    assert!(failure.receipt_path.is_none());
    assert!(failure.run_directory.is_none());
    assert!(!failure.consumed_token);
    assert!(!failure.evidence_written);
    // Nothing that already existed was rewritten and no success appeared.
    assert_eq!(read_hex(&run_directory.join("metadata.json")), claim);
    assert!(!run_directory.join("terminal-commit.json").exists());
    assert!(!run_directory.join("receipt.json").exists());
    assert!(!run_directory.join("ledger.json").exists());
}

#[cfg(unix)]
#[test]
fn p0_symlinked_run_directory_is_rejected_without_writing_through_it() {
    let root = unique_root("p0-symlink-run");
    let token = [0x65; 32];
    let victim = std::env::temp_dir().join(format!(
        "o24-p0-victim-{}-{}",
        std::process::id(),
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("clock")
            .as_nanos()
    ));
    std::fs::create_dir_all(&victim).expect("victim directory");
    let run_path = run_directory_of(&root, token);
    std::os::unix::fs::symlink(&victim, &run_path).expect("symlinked run directory");

    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let failure = select_candidates(
        &fixture(),
        &config(),
        Some(15_000_000),
        token,
        &admission,
        &root,
        &provenance(),
    )
    .expect_err("a symlinked run directory must be rejected");

    assert_eq!(failure.failed_at_stage, SelectionStage::EvidenceInitialisation);
    assert_eq!(failure.terminal_status, SelectionTerminalStatus::ContractViolation);
    assert!(failure.receipt_path.is_none());
    // Nothing was ever created through the link.
    assert_eq!(std::fs::read_dir(&victim).expect("victim readable").count(), 0);
    std::fs::remove_file(&run_path).ok();
    std::fs::remove_dir_all(&victim).ok();
}

#[cfg(unix)]
#[test]
fn p0_symlinked_external_log_is_never_followed() {
    let root = unique_root("p0-symlink-log");
    let victim = std::env::temp_dir().join(format!(
        "o24-p0-log-victim-{}-{}",
        std::process::id(),
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("clock")
            .as_nanos()
    ));
    std::fs::write(&victim, b"").expect("victim log");
    let log = root.external_log_path();
    std::os::unix::fs::symlink(&victim, &log).expect("symlinked log");

    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let token = [0x66; 32];
    let failure = select_candidates(
        &fixture(),
        &config(),
        Some(15_000_000),
        token,
        &admission,
        &root,
        &provenance(),
    )
    .expect_err("the external append must fail closed");

    // The refusal is confined to the external projection: the symlink is never
    // followed (the victim stays empty and the link itself is untouched), while
    // the internal evidence set is written in full and aborts the run.
    assert!(failure.evidence_written, "internal evidence is written in full");
    assert!(failure.evidence_error.is_some(), "the refused append is reported");
    assert_eq!(failure.terminal_status, SelectionTerminalStatus::Aborted);
    assert!(std::fs::read(&victim).expect("victim unchanged").is_empty());
    assert!(
        std::fs::symlink_metadata(&log)
            .expect("log link")
            .file_type()
            .is_symlink(),
        "the product never replaces the symlink with a regular file"
    );
    let directory = failure.run_directory.as_ref().expect("published aborted run");
    let commit = read_text(&directory.join("terminal-commit.json"));
    assert!(commit.contains("\"terminal_status\":\"ABORTED\""), "{commit}");
    assert!(commit.contains("\"evidence_complete\":true"), "{commit}");
    std::fs::remove_file(&log).ok();
    std::fs::remove_file(&victim).ok();
}

#[test]
fn p0_recovery_sweep_marks_stale_and_skips_fresh_directories() {
    let root = unique_root("p0-sweep");
    let stale_token = [0x67; 32];
    let fresh_token = [0x68; 32];
    let stale = run_directory_of(&root, stale_token);
    std::fs::create_dir_all(&stale).expect("stale run directory");
    std::fs::write(stale.join("ledger.json"), b"{}").expect("stale ledger");
    let fresh = run_directory_of(&root, fresh_token);
    std::fs::create_dir_all(&fresh).expect("fresh run directory");

    // Age the stale directory beyond the recovery grace window.
    let aged = SystemTime::now()
        .checked_sub(std::time::Duration::from_secs(3_600))
        .expect("clock");
    let handle = std::fs::File::open(&stale).expect("stale directory handle");
    handle.set_modified(aged).expect("age stale directory");
    drop(handle);

    let marked = root.recover_incomplete_runs().expect("recovery sweep");
    assert_eq!(marked, vec![stale.clone()]);
    let commit = terminal_commit_text(&stale);
    assert!(commit.contains("\"terminal_status\":\"INCOMPLETE\""));
    assert!(!fresh.join("terminal-commit.json").exists());

    // A second sweep is idempotent: the marker is never rewritten.
    let again = root.recover_incomplete_runs().expect("second sweep");
    assert!(again.is_empty());
}

#[test]
fn p0_token_reuse_after_success_never_overwrites_committed_evidence() {
    let root = unique_root("p0-reuse-after-success");
    let token = [0x69; 32];
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let first = select_candidates(
        &fixture(),
        &config(),
        Some(15_000_000),
        token,
        &admission,
        &root,
        &provenance(),
    )
    .expect("first run succeeds");

    let run_directory = run_directory_of(&root, token);
    let before: Vec<(String, Vec<u8>)> = ["metadata.json", "ledger.json", "receipt.json", "envelope.json"]
        .into_iter()
        .map(|file| {
            let path = run_directory.join(file);
            (file.to_owned(), std::fs::read(&path).expect("committed file"))
        })
        .collect();
    let commit_before = terminal_commit_text(&run_directory);

    let second_admission = SelectionAdmission::new_with_approval(fixture_approval());
    let conflict = select_candidates(
        &fixture(),
        &config(),
        Some(15_000_000),
        token,
        &second_admission,
        &root,
        &provenance(),
    )
    .expect_err("a committed token may never be reused");
    // R53E P0: a committed token replays its successful terminal outcome. The
    // token is historically burned by the first run; this call consumes no new
    // admission and publishes no new evidence.
    assert_eq!(conflict.code(), SearchErrorCode::InvalidConfiguration);
    assert!(
        conflict.detail().contains("ALREADY_COMMITTED"),
        "{}",
        conflict.detail()
    );
    assert_eq!(
        conflict.failed_at_stage,
        SelectionStage::EvidenceInitialisation
    );
    assert_eq!(conflict.terminal_status, SelectionTerminalStatus::Success);
    assert!(conflict.consumed_token);
    assert!(!second_admission.is_consumed());
    assert_eq!(
        conflict.run_directory.as_deref(),
        Some(run_directory.as_path())
    );
    assert!(conflict.receipt_path.is_none());
    assert!(!conflict.evidence_written);

    for (file, bytes) in before {
        let path = run_directory.join(&file);
        assert_eq!(std::fs::read(&path).expect("committed file"), bytes, "{file} changed");
    }
    assert_eq!(terminal_commit_text(&run_directory), commit_before);
    assert!(commit_before.contains("\"terminal_status\":\"SUCCESS\""));
    assert_eq!(first.evidence.run_directory, run_directory);
}
// ---------------------------------------------------------------------------

/// P0 FAILURE_LEDGER_RECEIPT_BINDING: the failure ledger exists and is written
/// before the receipt, the receipt binds the written ledger document digest,
/// the ledger never references the receipt, and the envelope binds the receipt.
#[test]
fn p0_failure_receipt_binds_the_written_ledger_digest() {
    let input = fixture();
    let config = config();
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let root = unique_root("p0-bind");
    let failure = select_candidates(
        &input,
        &config,
        Some(41_473),
        [0x61; 32],
        &admission,
        &root,
        &provenance(),
    )
    .expect_err("detailed-stage cap must fail closed");

    assert_eq!(failure.failed_at_stage, SelectionStage::DetailedSelection);
    assert_eq!(failure.terminal_status, SelectionTerminalStatus::Failure);
    assert!(failure.evidence_written, "{:?}", failure.evidence_error);

    let ledger_path = failure.ledger_path.as_ref().expect("failure ledger written first");
    let ledger_text = read_text(ledger_path);
    let ledger_digest = hex_digest(
        failure
            .ledger_document_sha256
            .expect("failure ledger document digest"),
    );
    assert_eq!(
        failure.ledger_payload_sha256,
        failure.ledger_document_sha256,
        "the failure lane exposes exactly one ledger digest"
    );

    let receipt_text = read_text(failure.receipt_path.as_ref().expect("failure receipt"));
    assert!(
        receipt_text.contains(&format!("\"ledger_sha256\":\"{ledger_digest}\"")),
        "receipt must bind the ledger digest that was written: {receipt_text}"
    );
    assert!(
        !ledger_text.contains("receipt_sha256"),
        "the failure ledger must not reference the receipt (no self-hash/cycle)"
    );

    let envelope_text = read_text(failure.envelope_path.as_ref().expect("failure envelope"));
    let receipt_digest = hex_digest(failure.receipt_sha256.expect("failure receipt digest"));
    assert!(
        envelope_text.contains(&format!("\"receipt_sha256\":\"{receipt_digest}\"")),
        "envelope must bind the receipt"
    );

    // Receipt and ledger agree on one terminal status and one failure reason.
    for text in [&receipt_text, &ledger_text] {
        assert!(text.contains("\"terminal_status\":\"FAILURE\""));
        assert!(text.contains("\"failure_reason\":\"composite_work_limit:"));
    }
    assert!(failure
        .failure_ledger_entry
        .as_ref()
        .expect("failure journal entry")
        .contains(&format!("\"ledger_payload_sha256\":\"{ledger_digest}\"")));
}

/// P0 FAILURE_CAP_COUNTER_LOSS: an admitted cap and its actual reservation are
/// preserved verbatim in failure evidence; an unknown cap is explicit null (and
/// a zero reservation), never zero.
#[test]
fn p0_failure_counters_preserve_admitted_cap_and_reserved() {
    let input = fixture();
    let config = config();
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let root = unique_root("p0-cap");
    let failure = select_candidates(
        &input,
        &config,
        Some(41_473),
        [0x62; 32],
        &admission,
        &root,
        &provenance(),
    )
    .expect_err("detailed-stage cap must fail closed");
    let receipt_text = read_text(failure.receipt_path.as_ref().expect("failure receipt"));
    let ledger_text = read_text(failure.ledger_path.as_ref().expect("failure ledger"));
    for text in [&receipt_text, &ledger_text] {
        assert!(
            text.contains("\"pair_cap\":41473"),
            "admitted cap must be preserved: {text}"
        );
        assert!(
            text.contains("\"selector_pair_checks_reserved\":41472"),
            "actual reservation must be preserved: {text}"
        );
        assert!(
            text.contains("\"selector_pair_checks_total\":41472"),
            "a rejected selector still reports the observed pair checks: {text}"
        );
    }

    let null_admission = SelectionAdmission::new_with_approval(fixture_approval());
    let null_root = unique_root("p0-null-cap");
    let null_failure = select_candidates(
        &input,
        &config,
        None,
        [0x63; 32],
        &null_admission,
        &null_root,
        &provenance(),
    )
    .expect_err("null cap must fail closed before any selection work");
    assert_eq!(null_failure.failed_at_stage, SelectionStage::PairCapAdmission);
    assert!(null_failure.evidence_written, "{:?}", null_failure.evidence_error);
    let null_receipt = read_text(null_failure.receipt_path.as_ref().expect("null-cap receipt"));
    assert!(
        null_receipt.contains("\"pair_cap\":null"),
        "an unknown cap is explicit null: {null_receipt}"
    );
    assert!(null_receipt.contains("\"selector_pair_checks_reserved\":0"));
    assert!(!null_receipt.contains("\"pair_cap\":0"), "an unknown cap is never zero");
}

/// P0 FAILURE_CAP_COUNTER_LOSS on the success path: the admitted cap and the
/// final reservation (which equals the observed total) survive into evidence.
#[test]
fn p0_success_counters_report_admitted_cap_and_reservation() {
    let input = fixture();
    let config = config();
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let root = unique_root("p0-success-cap");
    let snapshot = select_candidates(
        &input,
        &config,
        Some(15_000_000),
        [0x64; 32],
        &admission,
        &root,
        &provenance(),
    )
    .expect("success under a sufficient cap");
    assert!(snapshot
        .receipt
        .json
        .contains("\"pair_cap\":15000000"));
    assert!(
        snapshot
            .receipt
            .json
            .contains("\"selector_pair_checks_reserved\":2032128"),
        "success receipt reserved value must be the actual reservation"
    );
    assert_eq!(snapshot.counters.selector_pair_checks_total, 2_032_128);
    assert!(snapshot
        .receipt
        .json
        .contains("\"selector_pair_checks_total\":2032128"));
}

// ---------------------------------------------------------------------------
// P0-A~D authored scenarios (source-only lane: authored, never executed here).
// ---------------------------------------------------------------------------

/// P0-C: a second writer that presents a token whose lock is held by a live
/// owner is blocked before any evidence file is written, and the live lock is
/// left untouched.
#[test]
fn p0_acd_same_token_reentry_while_owner_active_writes_no_evidence() {
    let token = [0x71u8; 32];
    let root = unique_root("acd-live-owner");
    let locks = runs_directory(&root).join("locks");
    std::fs::create_dir_all(&locks).expect("lock parent");
    // R53E P0 lock fixture: the product lock is a kernel flock on
    // `runs/locks/<token>.flock`; the diagnostic owner record lives inside
    // that file, never in a `<token>.lock/` directory.
    let lock_path = locks.join(format!("{}.flock", hex_digest(token)));
    let owner = live_lock_owner(token);
    let held = hold_flock(&lock_path);
    {
        use std::io::Write as _;
        let mut handle = &held;
        handle.write_all(owner.as_bytes()).expect("owner record");
        handle.sync_all().expect("durable owner record");
    }

    let failure = select_candidates(
        &fixture(),
        &config(),
        Some(15_000_000),
        token,
        &SelectionAdmission::new_with_approval(fixture_approval()),
        &root,
        &provenance(),
    )
    .expect_err("a live owner must block the token without touching evidence");

    assert_eq!(failure.code(), SearchErrorCode::InvalidConfiguration);
    assert!(
        failure.detail().starts_with(SELECTION_BLOCKED_ACTIVE_OWNER),
        "{}",
        failure.detail()
    );
    assert!(
        failure
            .detail()
            .contains(&format!("pid {}", std::process::id())),
        "the blocked owner must name the live holder: {}",
        failure.detail()
    );
    assert_eq!(
        failure.lock_outcome,
        Some(SelectionLockOutcome::BlockedActiveOwner)
    );
    assert!(!failure.consumed_token);
    assert!(!failure.evidence_written);
    assert!(failure.run_directory.is_none());
    assert!(!root.path().join("failure-events.jsonl").exists());
    assert!(!root.path().join("runs").join(hex_digest(token)).exists());
    let staging = staging_directory(&root);
    assert_eq!(
        std::fs::read_dir(&staging)
            .map(|entries| entries.count())
            .unwrap_or(0),
        0
    );
    // The contender never truncates or rewrites the live owner record, and the
    // kernel lock is still held by this process.
    assert_eq!(
        std::fs::read_to_string(&lock_path).expect("owner survives"),
        owner
    );
    let probe = std::fs::OpenOptions::new()
        .read(true)
        .write(true)
        .open(&lock_path)
        .expect("probe the held lock");
    assert!(
        rustix::fs::flock(&probe, rustix::fs::FlockOperation::NonBlockingLockExclusive).is_err(),
        "the fixture must keep the kernel lock held"
    );
    drop(held);
}

/// P0-B/C arm 1: a run that was published but never received a terminal marker
/// is crash residue. The next attempt verifies the durable claim, marks the
/// directory INCOMPLETE, burns the token and reports RECOVERED_INCOMPLETE. The
/// historical documents keep their exact bytes, the external event stream gains
/// no record, and only the marker is added.
#[test]
fn p0_acd_crash_after_publish_before_marker_is_incomplete_and_burned() {
    let token = [0x72u8; 32];
    let root = unique_root("acd-crash-publish");
    let snapshot = select_candidates(
        &fixture(),
        &config(),
        Some(15_000_000),
        token,
        &SelectionAdmission::new_with_approval(fixture_approval()),
        &root,
        &provenance(),
    )
    .expect("success run before the crash");
    let run_directory = snapshot.evidence.run_directory.clone();
    let documents: Vec<(String, Vec<u8>)> = [
        "metadata.json",
        "ledger.json",
        "receipt.json",
        "envelope.json",
        "event-payload.json",
    ]
    .into_iter()
    .map(|file| {
        let path = run_directory.join(file);
        (file.to_owned(), std::fs::read(&path).expect("published document"))
    })
    .collect();
    // The successful run already projected its two records (STARTED,
    // SUCCESS_TERMINAL) into the external event stream.
    let events_before =
        std::fs::read(root.path().join("failure-events.jsonl")).expect("success event stream");
    // Simulate the crash window: the directory published, the marker never
    // committed.
    std::fs::remove_file(run_directory.join("terminal-commit.json")).expect("remove marker");

    let failure = select_candidates(
        &fixture(),
        &config(),
        Some(15_000_000),
        token,
        &SelectionAdmission::new_with_approval(fixture_approval()),
        &root,
        &provenance(),
    )
    .expect_err("a published run without a marker is never reusable");

    assert_eq!(failure.code(), SearchErrorCode::InvalidConfiguration);
    assert!(
        failure.detail().starts_with(SELECTION_RECOVERED_INCOMPLETE),
        "{}",
        failure.detail()
    );
    assert_eq!(
        failure.lock_outcome,
        Some(SelectionLockOutcome::RecoveredIncomplete)
    );
    assert_eq!(
        failure.failed_at_stage,
        SelectionStage::EvidenceInitialisation
    );
    assert!(failure.consumed_token);
    assert!(!failure.evidence_written);
    assert!(failure.run_directory.is_none());
    let marker = std::fs::read_to_string(run_directory.join("terminal-commit.json"))
        .expect("incomplete marker");
    assert!(
        marker.contains("\"terminal_status\":\"INCOMPLETE\""),
        "{marker}"
    );
    assert!(marker.contains("\"evidence_complete\":false"), "{marker}");
    for (file, bytes) in documents {
        assert_eq!(
            std::fs::read(run_directory.join(&file)).expect("document survives"),
            bytes,
            "{file} changed"
        );
    }
    // The recovery attempt appends no event of its own; the stream keeps
    // exactly the successful run's two records.
    let events_after =
        std::fs::read(root.path().join("failure-events.jsonl")).expect("event stream survives");
    assert_eq!(
        events_after, events_before,
        "recovery must not append an event"
    );
    assert_eq!(
        String::from_utf8_lossy(&events_after).lines().count(),
        2,
        "only the successful run's records exist"
    );
    let staging = staging_directory(&root);
    assert_eq!(
        std::fs::read_dir(&staging)
            .map(|entries| entries.count())
            .unwrap_or(0),
        0
    );

    // The burned token never restarts, and the marker is never rewritten.
    let again = select_candidates(
        &fixture(),
        &config(),
        Some(15_000_000),
        token,
        &SelectionAdmission::new_with_approval(fixture_approval()),
        &root,
        &provenance(),
    )
    .expect_err("the burned token never restarts");
    assert!(
        again.detail().starts_with(SELECTION_RECOVERED_INCOMPLETE),
        "{}",
        again.detail()
    );
    assert_eq!(
        std::fs::read_to_string(run_directory.join("terminal-commit.json"))
            .expect("incomplete marker"),
        marker
    );
}

/// P0-B/C arm 2: marker-less evidence that no durable claim can vouch for is
/// never mutated. The attempt fails closed with `SELECTION_RECOVERY_REQUIRED`
/// and writes no marker, claim, receipt, or external log entry.
#[test]
fn p0_acd_claimless_incomplete_directory_requires_recovery() {
    let token = [0x78u8; 32];
    let root = unique_root("acd-crash-no-claim");
    let run_directory = root.path().join("runs").join(hex_digest(token));
    std::fs::create_dir_all(&run_directory).expect("run directory");
    let staged = b"{\"staged\":\"success document\"}\n";
    std::fs::write(run_directory.join("metadata.json"), staged).expect("staged metadata");

    let failure = select_candidates(
        &fixture(),
        &config(),
        Some(15_000_000),
        token,
        &SelectionAdmission::new_with_approval(fixture_approval()),
        &root,
        &provenance(),
    )
    .expect_err("incomplete evidence without a verified claim requires recovery");

    assert_eq!(failure.code(), SearchErrorCode::InternalInvariant);
    assert!(
        failure.detail().starts_with("SELECTION_RECOVERY_REQUIRED"),
        "{}",
        failure.detail()
    );
    assert_eq!(
        failure.failed_at_stage,
        SelectionStage::EvidenceInitialisation
    );
    assert_eq!(failure.lock_outcome, None);
    assert!(!failure.consumed_token);
    assert!(!failure.evidence_written);
    assert!(failure.run_directory.is_none());
    assert!(failure.receipt_path.is_none());
    assert!(
        !run_directory.join("terminal-commit.json").exists(),
        "recovery-required must not create a marker"
    );
    assert_eq!(
        std::fs::read(run_directory.join("metadata.json")).expect("staged document survives"),
        &staged[..]
    );
    assert!(!root.path().join("failure-events.jsonl").exists());
    let staging = staging_directory(&root);
    assert_eq!(
        std::fs::read_dir(&staging)
            .map(|entries| entries.count())
            .unwrap_or(0),
        0
    );
}

/// P0-D: the terminal commit is authoritative. When the external log append
/// fails after the commit, the run reports DEFERRED (never a flipped result),
/// and recovery appends the event exactly once by `event_id`.
#[test]
fn p0_acd_committed_terminal_with_deferred_external_log_reconciles_once() {
    let token = [0x73u8; 32];
    let root = unique_root("acd-deferred-log");
    let snapshot = select_candidates(
        &fixture(),
        &config(),
        Some(15_000_000),
        token,
        &SelectionAdmission::new_with_approval(fixture_approval()),
        &root,
        &provenance(),
    )
    .expect("success run");
    assert_eq!(
        snapshot.external_log_status,
        SelectionExternalLogStatus::Appended
    );
    let log = root.external_log_path();
    let committed = std::fs::read_to_string(&log).expect("external log");
    assert_eq!(committed.lines().count(), 2);

    // Block the log path with a directory: the append fails closed as DEFERRED
    // while the terminal commit stays authoritative.
    std::fs::remove_file(&log).expect("remove log");
    std::fs::create_dir(&log).expect("block the log path");
    let deferred = root
        .reconcile_external_log()
        .expect("reconciler tolerates a deferred append");
    assert_eq!(deferred.examined, 1);
    assert_eq!(deferred.appended, 0);
    assert_eq!(deferred.deferred, 1);
    assert!(!deferred.is_complete());
    let marker_text = read_text(&snapshot.evidence.run_directory.join("terminal-commit.json"));
    assert!(
        marker_text.contains("\"terminal_status\":\"SUCCESS\""),
        "{marker_text}"
    );
    assert!(
        marker_text.contains("\"evidence_complete\":true"),
        "{marker_text}"
    );

    // Recovery re-projects the terminal event once; the next pass is a no-op.
    std::fs::remove_dir(&log).expect("unblock the log path");
    // The reconciler restores the terminal projection only: the STARTED record
    // the test deleted is not reconstructed, so the recovered log carries a
    // single SUCCESS_TERMINAL line.
    let first = root.reconcile_external_log().expect("reconcile");
    assert_eq!(
        (first.appended, first.already_present, first.deferred),
        (1, 0, 0)
    );
    let once = read_text(&log);
    assert_eq!(once.lines().count(), 1, "{once}");
    assert!(once.contains("\"event\":\"SUCCESS_TERMINAL\""), "{once}");
    let second = root.reconcile_external_log().expect("reconcile again");
    assert_eq!(
        (second.appended, second.already_present, second.deferred),
        (0, 1, 0)
    );
    assert_eq!(read_text(&log), once);
}


// ---------------------------------------------------------------------------
// ACD2 transaction contract: external lock plus immutable claim, versioned
// terminal marker that binds a one-way external event payload, and legacy 1.0
// marker compatibility. Authored only; nothing here has been executed.
// ---------------------------------------------------------------------------

/// Extract a `"name":"value"` string field from canonical evidence text.
fn marker_field(text: &str, name: &str) -> String {
    let needle = format!("\"{name}\":\"");
    let start = text
        .find(&needle)
        .unwrap_or_else(|| panic!("field {name} is missing from {text}"));
    let rest = &text[start + needle.len()..];
    let end = rest.find('"').expect("field value is terminated");
    rest[..end].to_owned()
}

/// `key=value` owner file for a lock held by this very live process, so the
/// contention path is exercised against a provably live owner.
fn live_lock_owner(token: [u8; 32]) -> String {
    let stat = std::fs::read_to_string("/proc/self/stat").expect("/proc/self/stat");
    let close = stat.rfind(')').expect("stat comm field");
    let process_start = stat[close + 1..]
        .split_whitespace()
        .nth(19)
        .expect("stat starttime field");
    format!(
        "schema_id=o24.r2.selection_writer_lock/1.0.0\npid={}\nprocess_start={process_start}\ntoken={}\nrun_id=acd2-live-owner\ncreated_at=2026-01-01T00:00:00Z\n",
        std::process::id(),
        hex_digest(token)
    )
}

/// Rewrite a committed 1.1 marker as the nine-field legacy 1.0 marker, keeping
/// the digests it references byte for byte.
fn legacy_terminal_commit_text(marker: &str) -> String {
    format!(
        "{{\"admission_token_sha256\":\"{}\",\"created_at\":\"{}\",\"domain\":\"o24.r2.selection_terminal_commit.v1\",\"envelope_sha256\":\"{}\",\"evidence_complete\":true,\"ledger_sha256\":\"{}\",\"receipt_sha256\":\"{}\",\"schema\":\"betelgeuze.docking_selection_terminal_commit/1.0.0-a2-merged\",\"terminal_status\":\"SUCCESS\"}}",
        marker_field(marker, "admission_token_sha256"),
        marker_field(marker, "created_at"),
        marker_field(marker, "envelope_sha256"),
        marker_field(marker, "ledger_sha256"),
        marker_field(marker, "receipt_sha256"),
    )
}

/// Condition 1: the claim is immutable, lives under `runs/locks/`, and is never
/// written inside the run directory (it precedes any staging directory).
#[test]
fn acd2_token_claim_is_external_immutable_and_outside_the_run_directory() {
    let token = [0x81u8; 32];
    let root = unique_root("acd2-claim");
    let snapshot = select_candidates(
        &fixture(),
        &config(),
        Some(15_000_000),
        token,
        &SelectionAdmission::new_with_approval(fixture_approval()),
        &root,
        &provenance(),
    )
    .expect("success run");

    let token_hex = hex_digest(token);
    let claim = runs_directory(&root)
        .join("locks")
        .join(format!("{token_hex}.claim.json"));
    assert!(claim.is_file(), "the claim is created under runs/locks");
    let claim_text = read_text(&claim);
    assert!(
        claim_text.contains("\"schema\":\"o24.r2.selection_token_claim/1.1.0-acd2\""),
        "{claim_text}"
    );
    assert!(
        claim_text.contains(&format!("\"admission_token_sha256\":\"{token_hex}\"")),
        "{claim_text}"
    );
    assert!(
        claim_text.contains(&format!(
            "\"run_directory\":\"{}\"",
            snapshot.evidence.run_directory.display()
        )),
        "{claim_text}"
    );
    assert!(
        claim_text.contains(&format!("\"evidence_root\":\"{}\"", root.path().display())),
        "{claim_text}"
    );
    assert!(!snapshot.evidence.run_directory.join("claim.json").exists());
    assert!(!snapshot
        .evidence
        .run_directory
        .join(format!("{token_hex}.claim.json"))
        .exists());
    assert_eq!(
        std::fs::read_dir(staging_directory(&root))
            .map(|entries| entries.count())
            .unwrap_or(0),
        0,
        "no staging residue is left behind"
    );

    // The claim is immutable: reconciliation of the external log never rewrites
    // it, and the run directory keeps the legacy four document names plus the
    // new event payload.
    let before = read_text(&claim);
    let report = root.reconcile_external_log().expect("reconcile");
    assert_eq!(report.examined, 1);
    assert_eq!(read_text(&claim), before);
    assert!(snapshot
        .evidence
        .run_directory
        .join("event-payload.json")
        .is_file());
}

/// Condition 1: lock contention blocks with `token_consumed == false` and
/// writes neither a claim nor any other evidence.
#[test]
fn acd2_lock_contention_writes_no_claim_and_consumes_nothing() {
    let token = [0x82u8; 32];
    let root = unique_root("acd2-lock-contention");
    let locks = runs_directory(&root).join("locks");
    std::fs::create_dir_all(&locks).expect("locks directory");
    // R53E P0 lock fixture: the 1.1 lane takes a kernel flock on
    // `runs/locks/<token>.flock`; the owner record lives inside that file.
    let lock_path = locks.join(format!("{}.flock", hex_digest(token)));
    let owner = live_lock_owner(token);
    let held = hold_flock(&lock_path);
    {
        use std::io::Write as _;
        let mut handle = &held;
        handle.write_all(owner.as_bytes()).expect("live owner record");
        handle.sync_all().expect("durable owner record");
    }

    let failure = select_candidates(
        &fixture(),
        &config(),
        Some(15_000_000),
        token,
        &SelectionAdmission::new_with_approval(fixture_approval()),
        &root,
        &provenance(),
    )
    .expect_err("a live owner blocks the token");

    assert_eq!(failure.code(), SearchErrorCode::InvalidConfiguration);
    assert!(
        failure.detail().starts_with(SELECTION_BLOCKED_ACTIVE_OWNER),
        "{}",
        failure.detail()
    );
    assert!(
        failure
            .detail()
            .contains(&format!("pid {}", std::process::id())),
        "the blocked owner must name the live holder: {}",
        failure.detail()
    );
    assert_eq!(
        failure.lock_outcome,
        Some(SelectionLockOutcome::BlockedActiveOwner)
    );
    assert_eq!(
        failure.failed_at_stage,
        SelectionStage::EvidenceInitialisation
    );
    assert!(!failure.consumed_token);
    assert!(!failure.evidence_written);
    assert!(
        !locks
            .join(format!("{}.claim.json", hex_digest(token)))
            .exists(),
        "no claim is written on contention"
    );
    assert!(!run_directory_of(&root, token).exists());
    assert!(!root.path().join("failure-events.jsonl").exists());
    assert_eq!(
        std::fs::read_to_string(&lock_path).expect("owner survives"),
        owner
    );
    assert_eq!(
        std::fs::read_dir(staging_directory(&root))
            .map(|entries| entries.count())
            .unwrap_or(0),
        0
    );
    drop(held);
}

/// Condition 4: a legacy nine-field marker without an event payload still
/// parses, reconciles, and never re-enters selection.
#[test]
fn acd2_legacy_terminal_marker_without_event_payload_is_accepted() {
    let token = [0x83u8; 32];
    let root = unique_root("acd2-legacy-marker");
    let snapshot = select_candidates(
        &fixture(),
        &config(),
        Some(15_000_000),
        token,
        &SelectionAdmission::new_with_approval(fixture_approval()),
        &root,
        &provenance(),
    )
    .expect("success run");
    let run_directory = snapshot.evidence.run_directory.clone();
    let marker_path = run_directory.join("terminal-commit.json");
    let payload_path = run_directory.join("event-payload.json");
    let marker = read_text(&marker_path);
    assert!(marker.contains("\"event_payload_sha256\":\""));
    assert!(payload_path.is_file());

    std::fs::write(&marker_path, legacy_terminal_commit_text(&marker)).expect("legacy marker");
    std::fs::remove_file(&payload_path).expect("legacy runs have no payload");

    // A legacy marker binds no payload, and the event id derives from the
    // marker digest; rewriting the marker therefore yields a new id, so the
    // first pass appends the terminal projection once. A second pass over the
    // same legacy marker is the idempotent no-op. Deduplicating the
    // pre-rewrite terminal would be a separate cross-version contract.
    let first = root
        .reconcile_external_log()
        .expect("a legacy marker is accepted without a payload");
    assert_eq!(first.examined, 1);
    assert_eq!(
        (first.appended, first.already_present, first.deferred),
        (1, 0, 0)
    );
    let second = root
        .reconcile_external_log()
        .expect("the legacy marker reconciles idempotently");
    assert_eq!(
        (second.appended, second.already_present, second.deferred),
        (0, 1, 0)
    );

    // Re-entering a legacy-marked token is a separate cross-version contract,
    // not part of legacy read + idempotency; it is tracked as an open policy
    // item and is not asserted here.
    let legacy_bytes = std::fs::read(&marker_path).expect("legacy marker bytes");
    assert!(!payload_path.exists());
    assert_eq!(
        read_text(&marker_path).as_bytes(),
        legacy_bytes.as_slice(),
        "the legacy marker keeps its exact bytes"
    );
    assert_eq!(
        read_text(&root.external_log_path()).lines().count(),
        1 + 1 + 1,
        "STARTED, the historical terminal, and one re-projected terminal"
    );
}

/// Condition 3: the 1.1 marker binds the payload digest, the payload cannot
/// reference the marker or an event id, and the envelope keeps three fields.
#[test]
fn acd2_marker_binds_one_way_event_payload_digest() {
    let token = [0x84u8; 32];
    let root = unique_root("acd2-payload-digest");
    let snapshot = select_candidates(
        &fixture(),
        &config(),
        Some(15_000_000),
        token,
        &SelectionAdmission::new_with_approval(fixture_approval()),
        &root,
        &provenance(),
    )
    .expect("success run");
    let run_directory = snapshot.evidence.run_directory.clone();
    let marker = read_text(&run_directory.join("terminal-commit.json"));
    let payload_bytes =
        std::fs::read(run_directory.join("event-payload.json")).expect("event payload");
    let payload = String::from_utf8(payload_bytes.clone()).expect("payload is utf-8");

    assert_eq!(
        marker_field(&marker, "schema"),
        "betelgeuze.docking_selection_terminal_commit/1.1.0-acd2"
    );
    assert_eq!(
        marker_field(&marker, "domain"),
        "o24.r2.selection_terminal_commit.v1.1"
    );
    assert_eq!(
        marker_field(&marker, "admission_token_sha256"),
        hex_digest(token)
    );
    assert_eq!(
        marker_field(&marker, "event_payload_sha256"),
        selection_event_payload_sha256(&payload_bytes)
    );
    assert_eq!(marker.matches("\":").count(), 10, "{marker}");

    assert!(!payload.contains("event_id"), "{payload}");
    assert!(!payload.contains("terminal_commit"), "{payload}");
    assert!(!payload.contains("event_payload_sha256"), "{payload}");
    assert!(payload.starts_with("{\"admission_token_sha256\":\""), "{payload}");
    assert_eq!(
        marker_field(&payload, "schema_id"),
        "betelgeuze.docking_selection_event_payload/1.1.0-acd2"
    );

    // Outbox state is marker-side only; the envelope stays exactly
    // `schema, domain, receipt_sha256`.
    let envelope = read_text(&run_directory.join("envelope.json"));
    assert_eq!(envelope.matches("\":").count(), 3, "{envelope}");
    assert!(envelope.contains("\"receipt_sha256\""));
    assert!(!envelope.contains("event"), "{envelope}");
}

/// Condition 3: a missing or corrupted payload makes the commit state unknown.
/// The marker is never overwritten and the token is never restarted.
#[test]
fn acd2_corrupt_or_missing_event_payload_is_commit_state_unknown() {
    fn exercise(label: &str, token: [u8; 32], remove_payload: bool) {
        let root = unique_root(label);
        let snapshot = select_candidates(
            &fixture(),
            &config(),
            Some(15_000_000),
            token,
            &SelectionAdmission::new_with_approval(fixture_approval()),
            &root,
            &provenance(),
        )
        .expect("success run");
        let run_directory = snapshot.evidence.run_directory.clone();
        let marker_path = run_directory.join("terminal-commit.json");
        let payload_path = run_directory.join("event-payload.json");
        let marker_bytes = std::fs::read(&marker_path).expect("marker bytes");
        if remove_payload {
            std::fs::remove_file(&payload_path).expect("remove payload");
        } else {
            std::fs::write(&payload_path, b"{\"corrupted\":true}\n").expect("corrupt payload");
        }
        let payload_bytes = std::fs::read(&payload_path).ok();

        assert!(
            root.reconcile_external_log().is_err(),
            "{label}: an unverifiable payload must not reconcile"
        );
        let failure = select_candidates(
            &fixture(),
            &config(),
            Some(15_000_000),
            token,
            &SelectionAdmission::new_with_approval(fixture_approval()),
            &root,
            &provenance(),
        )
        .expect_err("the commit state is unknown");
        assert_eq!(failure.code(), SearchErrorCode::InternalInvariant);
        assert!(
            failure.detail().starts_with(SELECTION_COMMIT_STATE_UNKNOWN),
            "{label}: {}",
            failure.detail()
        );
        assert_eq!(
            failure.terminal_status,
            SelectionTerminalStatus::ContractViolation
        );
        assert_eq!(
            failure.failed_at_stage,
            SelectionStage::EvidenceInitialisation
        );
        assert!(failure.consumed_token);
        assert!(failure.lock_outcome.is_none());
        assert_eq!(
            std::fs::read(&marker_path).expect("marker is unchanged"),
            marker_bytes
        );
        assert_eq!(
            std::fs::read(&payload_path).ok(),
            payload_bytes,
            "{label}: the payload is never rewritten"
        );
    }

    exercise("acd2-payload-corrupt", [0x85u8; 32], false);
    exercise("acd2-payload-missing", [0x86u8; 32], true);
}

/// Condition 3: when the terminal evidence is complete but the external append
/// is deferred, the committed outcome and marker stay untouched and recovery
/// appends the same event id exactly once.
#[test]
fn acd2_deferred_terminal_event_keeps_the_committed_outcome() {
    let token = [0x87u8; 32];
    let root = unique_root("acd2-deferred-terminal");
    let locks = runs_directory(&root).join("locks");
    std::fs::create_dir_all(&locks).expect("locks directory");
    // R53E P0 lock fixture: the external log lock is a kernel flock on
    // `runs/locks/log.lock.flock`, so only the terminal projection can be
    // deferred here; the STARTED record is a plain log append.
    let log_lock_path = locks.join("log.lock.flock");
    let log_owner = live_lock_owner([0u8; 32]);
    let held_log_lock = hold_flock(&log_lock_path);
    {
        use std::io::Write as _;
        let mut handle = &held_log_lock;
        handle.write_all(log_owner.as_bytes()).expect("log owner");
        handle.sync_all().expect("durable log owner");
    }

    let snapshot = select_candidates(
        &fixture(),
        &config(),
        Some(15_000_000),
        token,
        &SelectionAdmission::new_with_approval(fixture_approval()),
        &root,
        &provenance(),
    )
    .expect("a deferred projection never flips the committed result");
    assert_eq!(
        snapshot.external_log_status,
        SelectionExternalLogStatus::Deferred
    );
    let run_directory = snapshot.evidence.run_directory.clone();
    let marker = read_text(&run_directory.join("terminal-commit.json"));
    assert!(
        marker.contains("\"terminal_status\":\"SUCCESS\""),
        "{marker}"
    );
    assert!(
        marker.contains("\"evidence_complete\":true"),
        "{marker}"
    );
    assert!(run_directory.join("event-payload.json").is_file());
    let log = root.external_log_path();
    assert_eq!(read_text(&log).lines().count(), 1, "only STARTED is logged");

    drop(held_log_lock);
    let first = root.reconcile_external_log().expect("reconcile");
    assert_eq!(
        (first.appended, first.already_present, first.deferred),
        (1, 0, 0)
    );
    assert_eq!(read_text(&log).lines().count(), 2);
    let second = root.reconcile_external_log().expect("reconcile again");
    assert_eq!(
        (second.appended, second.already_present, second.deferred),
        (0, 1, 0)
    );
}

// ---------------------------------------------------------------------------
// R35: kernel flock ownership, durable claim, dirfd publication, one-way
// outbox and typed commit-state outcomes. Authored only, never executed here.
// ---------------------------------------------------------------------------

fn hold_flock(path: &std::path::Path) -> std::fs::File {
    let file = std::fs::OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(path)
        .unwrap();
    rustix::fs::flock(&file, rustix::fs::FlockOperation::NonBlockingLockExclusive).unwrap();
    file
}

/// Read the external log, treating only `NotFound` as "absent". Any other
/// read error must fail the test instead of comparing two `None`s.
fn read_optional_log(path: &Path) -> Option<Vec<u8>> {
    match std::fs::read(path) {
        Ok(bytes) => Some(bytes),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => None,
        Err(error) => panic!("failed to read {}: {error}", path.display()),
    }
}

fn claim_path(root: &SelectionEvidenceRoot, token: [u8; 32]) -> PathBuf {
    runs_directory(root)
        .join("locks")
        .join(format!("{}.claim.json", hex_digest(token)))
}

fn select_with_cap(
    root: &SelectionEvidenceRoot,
    admission: &SelectionAdmission,
    token: [u8; 32],
    pair_cap: Option<u64>,
) -> Result<betelgeuze_docking_search::SelectionSnapshot, SelectionFailure> {
    select_candidates(
        &fixture(),
        &config(),
        pair_cap,
        token,
        admission,
        root,
        &provenance(),
    )
}

#[test]
fn r35_success_event_payload_is_one_way_and_written_before_marker() {
    let root = unique_root("r35-success-payload");
    let token = digest("a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1");
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let snapshot =
        select_with_cap(&root, &admission, token, Some(15_000_000)).expect("success run");
    let run = run_directory_of(&root, token);
    let payload = read_text(&run.join("event-payload.json"));
    assert!(payload.contains("\"event\":\"SUCCESS_TERMINAL\""));
    assert!(!payload.contains("event_id"));
    assert!(!payload.contains("terminal_commit_sha256"));
    let marker = terminal_commit_text(&run);
    let bound = marker_field(&marker, "event_payload_sha256");
    assert_eq!(bound, selection_event_payload_sha256(payload.as_bytes()));
    let envelope = read_text(&run.join("envelope.json"));
    assert_eq!(envelope.matches(':').count(), 3);
    assert_eq!(
        snapshot.external_log_status,
        SelectionExternalLogStatus::Appended
    );
}

#[test]
fn r35_failure_event_payload_is_written_before_marker_too() {
    let root = unique_root("r35-failure-payload");
    let token = digest("b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2");
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let failure = select_with_cap(&root, &admission, token, Some(1))
        .expect_err("pair cap of one must abort the run");
    assert!(failure.consumed_token);
    let run = run_directory_of(&root, token);
    let payload = read_text(&run.join("event-payload.json"));
    assert!(payload.contains("\"event\":\"FAILURE_TERMINAL\""));
    assert!(!payload.contains("event_id"));
    let marker = terminal_commit_text(&run);
    assert_eq!(
        marker_field(&marker, "event_payload_sha256"),
        selection_event_payload_sha256(payload.as_bytes())
    );
}

#[test]
fn r35_claim_is_published_under_locks_before_staging() {
    let root = unique_root("r35-claim");
    let token = digest("c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3");
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let _ = select_with_cap(&root, &admission, token, Some(15_000_000)).expect("success run");
    let claim = claim_path(&root, token);
    let text = read_text(&claim);
    assert!(text.contains("\"schema\":\"o24.r2.selection_token_claim/1.1.0-acd2\""));
    assert!(text.contains(&format!("\"admission_token_sha256\":\"{}\"", hex_digest(token))));
    assert!(text.contains("\"approval_sha256\":\""));
    assert!(text.contains("\"contract_sha256\":\""));
    assert!(text.contains("\"evidence_root\":\""));
    let staging = staging_directory(&root);
    let leftovers = std::fs::read_dir(&staging)
        .map(|entries| entries.flatten().count())
        .unwrap_or(0);
    assert_eq!(leftovers, 0);
}

#[test]
fn r35_lock_contention_writes_no_claim() {
    let root = unique_root("r35-contention");
    let token = digest("d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4d4");
    let locks = runs_directory(&root).join("locks");
    std::fs::create_dir_all(&locks).unwrap();
    let held = hold_flock(&locks.join(format!("{}.flock", hex_digest(token))));
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let failure = select_with_cap(&root, &admission, token, Some(15_000_000))
        .expect_err("kernel flock must block the second writer");
    assert_eq!(failure.code(), SearchErrorCode::InvalidConfiguration);
    assert!(failure.detail().contains(SELECTION_BLOCKED_ACTIVE_OWNER));
    assert!(!failure.consumed_token);
    assert!(!admission.is_consumed());
    assert_eq!(
        failure.lock_outcome,
        Some(SelectionLockOutcome::BlockedActiveOwner)
    );
    assert!(!claim_path(&root, token).exists());
    drop(held);
}

#[test]
fn r35_legacy_terminal_returns_already_committed() {
    let root = unique_root("r35-legacy-already");
    let token = digest("e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5");
    let _ = select_with_cap(&root, &SelectionAdmission::new_with_approval(fixture_approval()), token, Some(15_000_000))
        .expect("success run");
    let run = run_directory_of(&root, token);
    let marker = terminal_commit_text(&run);
    std::fs::write(run.join("terminal-commit.json"), legacy_terminal_commit_text(&marker)).unwrap();
    std::fs::remove_file(run.join("event-payload.json")).unwrap();
    let before = terminal_commit_text(&run);
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let failure = select_with_cap(&root, &admission, token, Some(15_000_000))
        .expect_err("a committed token is never re-entered");
    assert!(failure.detail().contains("ALREADY_COMMITTED"));
    assert_eq!(failure.code(), SearchErrorCode::InvalidConfiguration);
    assert!(failure.consumed_token);
    assert_eq!(terminal_commit_text(&run), before);
}

#[test]
fn r36_incomplete_marker_ignores_residual_partial_file() {
    let root = unique_root("r36-incomplete-partial");
    let token = digest("d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1");
    let _ = select_with_cap(
        &root,
        &SelectionAdmission::new_with_approval(fixture_approval()),
        token,
        Some(15_000_000),
    )
    .expect("success run");
    let run = run_directory_of(&root, token);
    let marker = incomplete_marker_text(token);
    std::fs::write(run.join("terminal-commit.json"), marker).unwrap();
    std::fs::write(run.join("partial-snapshot.bin"), b"residual").unwrap();
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let failure = select_with_cap(&root, &admission, token, Some(15_000_000))
        .expect_err("a verified INCOMPLETE marker is never restarted");
    assert!(failure.detail().contains(SELECTION_RECOVERED_INCOMPLETE));
    assert!(failure.consumed_token);
    assert_eq!(
        std::fs::read(run.join("partial-snapshot.bin")).unwrap(),
        b"residual"
    );
}

#[test]
fn r35_dirfd_publish_keeps_each_written_inode() {
    let root = unique_root("r35-publish");
    let token = digest("f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6f6");
    let _ = select_with_cap(&root, &SelectionAdmission::new_with_approval(fixture_approval()), token, Some(15_000_000))
        .expect("success run");
    let run = run_directory_of(&root, token);
    for name in ["metadata.json", "ledger.json", "receipt.json", "envelope.json", "event-payload.json"] {
        let path = run.join(name);
        assert!(path.is_file(), "{name} must be published");
        assert!(!std::fs::symlink_metadata(&path).unwrap().file_type().is_symlink());
    }
    assert!(run.join("terminal-commit.json").is_file());
}

#[test]
fn r35_missing_envelope_fails_closed_as_commit_state_unknown() {
    let root = unique_root("r35-dag");
    let token = digest("a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7");
    let _ = select_with_cap(&root, &SelectionAdmission::new_with_approval(fixture_approval()), token, Some(15_000_000))
        .expect("success run");
    let run = run_directory_of(&root, token);
    std::fs::remove_file(run.join("envelope.json")).unwrap();
    let error = root.reconcile_external_log().expect_err("a broken DAG is never projected");
    assert!(error.detail().contains(SELECTION_COMMIT_STATE_UNKNOWN));
}

#[test]
fn r35_corrupt_payload_is_commit_state_unknown_on_reentry() {
    let root = unique_root("r35-corrupt-payload");
    let token = digest("b8b8b8b8b8b8b8b8b8b8b8b8b8b8b8b8b8b8b8b8b8b8b8b8b8b8b8b8b8b8b8b8");
    let _ = select_with_cap(&root, &SelectionAdmission::new_with_approval(fixture_approval()), token, Some(15_000_000))
        .expect("success run");
    let run = run_directory_of(&root, token);
    std::fs::write(run.join("event-payload.json"), b"{\"tampered\":true}").unwrap();
    let error = root.reconcile_external_log().expect_err("payload mismatch must fail closed");
    assert!(error.detail().contains(SELECTION_COMMIT_STATE_UNKNOWN));
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let failure = select_with_cap(&root, &admission, token, Some(15_000_000))
        .expect_err("an unknown commit state is never restarted");
    assert!(failure.detail().contains(SELECTION_COMMIT_STATE_UNKNOWN));
    assert!(failure.consumed_token);
}

#[test]
fn r35_deferred_append_keeps_the_committed_outcome() {
    let root = unique_root("r35-deferred");
    let token = digest("c9c9c9c9c9c9c9c9c9c9c9c9c9c9c9c9c9c9c9c9c9c9c9c9c9c9c9c9c9c9c9c9");
    let locks = runs_directory(&root).join("locks");
    std::fs::create_dir_all(&locks).unwrap();
    let held = hold_flock(&locks.join("log.lock.flock"));
    let snapshot = select_with_cap(&root, &SelectionAdmission::new_with_approval(fixture_approval()), token, Some(15_000_000))
        .expect("terminal evidence must survive a deferred append");
    assert_eq!(
        snapshot.external_log_status,
        SelectionExternalLogStatus::Deferred
    );
    let run = run_directory_of(&root, token);
    assert!(terminal_commit_text(&run).contains("\"terminal_status\":\"SUCCESS\""));
    drop(held);
    let report = root.reconcile_external_log().expect("reconcile after unlock");
    assert_eq!(report.appended, 1);
    assert!(report.is_complete());
}

#[test]
fn r35_torn_last_log_line_fails_closed() {
    let root = unique_root("r35-torn");
    let token = digest("d10d10d10d10d10d10d10d10d10d10d10d10d10d10d10d10d10d10d10d10d10d");
    let _ = select_with_cap(&root, &SelectionAdmission::new_with_approval(fixture_approval()), token, Some(15_000_000))
        .expect("success run");
    let external = root.external_log_path();
    let mut text = std::fs::read_to_string(&external).unwrap();
    text.push_str("{\"event\":\"SUCCESS_TERMINAL\"");
    std::fs::write(&external, text).unwrap();
    let report = root
        .reconcile_external_log()
        .expect("a torn tail is reported, never repaired");
    assert!(report.deferred > 0, "a torn tail must be surfaced as deferred");
}

#[test]
fn r35_missing_approval_is_rejected_before_claim() {
    let root = unique_root("r35-no-approval");
    let token = digest("abababababababababababababababababababababababababababababababab");
    let failure = select_with_cap(
        &root,
        &SelectionAdmission::new(),
        token,
        Some(15_000_000),
    )
    .expect_err("an approval-less admission must not start a new run");
    assert!(failure.error.detail().contains("APPROVAL_REQUIRED"), "{}", failure.error.detail());
    assert!(!failure.consumed_token);
    assert!(!failure.evidence_written);
    assert!(!run_directory_of(&root, token).exists());
    assert!(!root
        .path()
        .join("runs/locks")
        .join(format!("{}.claim.json", hex_digest(token)))
        .exists());
}

#[test]
fn r35_same_token_different_approval_preserves_original_claim() {
    let root = unique_root("r35-claim-conflict");
    let token = digest("cdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcd");
    let first = SelectionAdmission::new_with_approval([0x11; 32]);
    let _ = select_with_cap(&root, &first, token, Some(15_000_000))
        .expect("the first approval must complete the synthetic run");
    let run_directory = run_directory_of(&root, token);
    let claim_path = root
        .path()
        .join("runs/locks")
        .join(format!("{}.claim.json", hex_digest(token)));
    let before = std::fs::read(&claim_path).expect("claim exists");
    std::fs::remove_dir_all(&run_directory).expect("remove the terminal run so the claim is the only evidence");
    let second = SelectionAdmission::new_with_approval([0x22; 32]);
    let failure = select_with_cap(&root, &second, token, Some(15_000_000))
        .expect_err("a different approval must not reuse the claim");
    assert!(failure.error.detail().contains("approved by another digest"), "{}", failure.error.detail());
    assert_eq!(failure.terminal_status, SelectionTerminalStatus::ContractViolation);
    assert!(!failure.consumed_token, "the second call is not consumed");
    assert!(!second.is_consumed(), "the second admission is not consumed");
    assert!(!failure.evidence_written);
    assert_eq!(std::fs::read(&claim_path).expect("claim remains"), before);
    assert!(!run_directory.exists(), "no selection evidence is re-entered");
}

#[test]
fn r41_d15_lock_io_failure_is_unconsumed_without_external_log() {
    let root = unique_root("r41-d15-lock-io");
    let token = digest("efefefefefefefefefefefefefefefefefefefefefefefefefefefefefefefef");
    let runs = runs_directory(&root);
    std::fs::write(runs.join("locks"), b"not-a-directory").expect("locks blocker");
    let admission = SelectionAdmission::new();
    let failure = select_with_cap(&root, &admission, token, Some(15_000_000))
        .expect_err("creating the locks directory must fail");
    assert!(!failure.consumed_token, "the token was never consumed");
    assert!(!admission.is_consumed(), "the admission was never consumed");
    assert!(!failure.evidence_written, "no evidence was written");
    assert_eq!(
        failure.external_log_status,
        SelectionExternalLogStatus::NotAttempted
    );
    assert!(
        !root.path().join("failure-events.jsonl").exists(),
        "an initialisation I/O failure before the claim must not touch the external log"
    );
    assert!(!claim_path(&root, token).exists());
    assert!(!run_directory_of(&root, token).exists());
}

#[test]
fn r41_d17_committed_unreadable_claim_is_commit_state_unknown() {
    let root = unique_root("r41-d17-unreadable-claim");
    let token = digest("f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0");
    let first = SelectionAdmission::new_with_approval(fixture_approval());
    let _ = select_with_cap(&root, &first, token, Some(15_000_000)).expect("success run");
    let run = run_directory_of(&root, token);
    let claim = claim_path(&root, token);
    let marker_before = std::fs::read(run.join("terminal-commit.json")).expect("marker");
    let log_path = root.path().join("failure-events.jsonl");
    let log_before = read_optional_log(&log_path);
    std::fs::remove_file(&claim).expect("remove claim file");
    std::fs::create_dir(&claim).expect("replace claim with a directory");
    std::fs::write(claim.join("blocker"), b"x").expect("claim blocker");
    let second = SelectionAdmission::new_with_approval(fixture_approval());
    let failure = select_with_cap(&root, &second, token, Some(15_000_000))
        .expect_err("a committed token with an unreadable claim is never restarted");
    assert!(
        failure.error.detail().contains(SELECTION_COMMIT_STATE_UNKNOWN),
        "{}",
        failure.error.detail()
    );
    // `consumed_token` here is historical: the token was burned by the first,
    // successful run and can never be reused. It does not mean this call
    // consumed the second admission, which must stay unconsumed.
    assert!(failure.consumed_token, "the token is historically burned");
    assert!(!second.is_consumed(), "the second admission is never consumed");
    assert_eq!(
        std::fs::read(run.join("terminal-commit.json")).expect("marker remains"),
        marker_before
    );
    assert_eq!(read_optional_log(&log_path), log_before);
    assert!(claim.is_dir(), "the claim path is never rewritten");
}

fn success_run_for(label: &str, token_byte: u8) -> (SelectionEvidenceRoot, [u8; 32], PathBuf) {
    let root = unique_root(label);
    let token = digest(&format!("{token_byte:02x}").repeat(32));
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    select_with_cap(&root, &admission, token, Some(15_000_000)).expect("success run");
    let run = run_directory_of(&root, token);
    (root, token, run)
}

fn failure_run_for(label: &str, token_byte: u8) -> (SelectionEvidenceRoot, [u8; 32], PathBuf) {
    let root = unique_root(label);
    let token = digest(&format!("{token_byte:02x}").repeat(32));
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let _ = select_with_cap(&root, &admission, token, Some(41_473))
        .expect_err("detailed selection cap must fail");
    let run = run_directory_of(&root, token);
    (root, token, run)
}

fn reenter_failure(root: &SelectionEvidenceRoot, token: [u8; 32]) -> SelectionFailure {
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let failure = select_with_cap(root, &admission, token, Some(15_000_000))
        .expect_err("the tampered evidence must not restart");
    assert!(!admission.is_consumed(), "re-entry must not consume admission");
    assert!(
        failure.error.detail().contains(SELECTION_COMMIT_STATE_UNKNOWN),
        "{}",
        failure.error.detail()
    );
    failure
}

#[test]
fn r41_d02_metadata_bytes_changed_is_commit_state_unknown() {
    let (root, token, run) = success_run_for("r41-d02", 0xa2);
    let metadata = run.join("metadata.json");
    let original = read_text(&metadata);
    let mutated = mutate_one_hex(&original);
    assert_eq!(mutated.len(), original.len());
    std::fs::write(&metadata, mutated).expect("tamper metadata");
    let failure = reenter_failure(&root, token);
    assert!(
        failure.detail().contains("metadata_sha256"),
        "{}",
        failure.detail()
    );
}

#[test]
fn r41_d03_success_metadata_deleted_is_commit_state_unknown() {
    let (root, token, run) = success_run_for("r41-d03", 0xa3);
    std::fs::remove_file(run.join("metadata.json")).expect("remove metadata");
    reenter_failure(&root, token);
}

#[test]
fn r41_d04_metadata_schema_changed_is_commit_state_unknown() {
    let (root, token, run) = success_run_for("r41-d04", 0xa4);
    let metadata = run.join("metadata.json");
    let text = read_text(&metadata);
    assert!(text.contains("\"schema\""), "metadata carries a schema field");
    std::fs::write(&metadata, text.replace("\"schema\"", "\"schema_damaged\""))
        .expect("damage metadata schema");
    reenter_failure(&root, token);
}

#[test]
fn r41_d06_partial_bytes_changed_is_commit_state_unknown() {
    let (root, token, run) = failure_run_for("r41-d06", 0xa6);
    let partial = run.join("partial-snapshot.bin");
    let mut bytes = std::fs::read(&partial).expect("partial snapshot");
    bytes[300] ^= 0x01;
    std::fs::write(&partial, bytes).expect("tamper partial");
    reenter_failure(&root, token);
}

#[test]
fn r41_d08_referenced_partial_deleted_is_commit_state_unknown() {
    let (root, token, run) = failure_run_for("r41-d08", 0xa8);
    std::fs::remove_file(run.join("partial-snapshot.bin")).expect("remove partial");
    reenter_failure(&root, token);
}

#[test]
fn r41_d12_required_event_payload_digest_null_is_commit_state_unknown() {
    let (root, token, run) = success_run_for("r41-d12", 0xa9);
    let marker = run.join("terminal-commit.json");
    let text = read_text(&marker);
    let key = "\"event_payload_sha256\":";
    let colon = text.find(key).expect("marker has a payload digest") + key.len();
    let value_start = colon + text[colon..].find('"').expect("payload digest is text");
    let value_end = value_start + 1 + text[value_start + 1..].find('"').expect("digest closes");
    let mutated = format!("{}null{}", &text[..colon], &text[value_end + 1..]);
    std::fs::write(&marker, mutated).expect("null the payload digest");
    reenter_failure(&root, token);
}

#[test]
fn r41_d01_success_writer_output_is_accepted_by_reader() {
    let (root, token, _run) = success_run_for("r41-d01", 0xa1);
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let failure = select_with_cap(&root, &admission, token, Some(15_000_000))
        .expect_err("a committed success is never restarted");
    assert!(failure.detail().contains("ALREADY_COMMITTED"), "{}", failure.detail());
    assert!(!admission.is_consumed());
}

#[test]
fn r41_d10_incomplete_marker_without_partial_is_recovered() {
    let (root, token, run) = success_run_for("r41-d10", 0xaa);
    let marker = incomplete_marker_text(token);
    std::fs::write(run.join("terminal-commit.json"), marker).unwrap();
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let failure = select_with_cap(&root, &admission, token, Some(15_000_000))
        .expect_err("a verified INCOMPLETE marker is never restarted");
    assert!(failure.detail().contains(SELECTION_RECOVERED_INCOMPLETE), "{}", failure.detail());
    assert!(failure.consumed_token);
    assert!(!admission.is_consumed());
    assert!(!run.join("partial-snapshot.bin").exists());
}

#[test]
fn r53e_short_plan_is_rejected_before_snapshot_assembly() {
    // A 63-candidate plan cannot reach SnapshotAssembly by construction: the
    // configuration needs a coarse budget of 64 while the generated limit is
    // 63, which configuration validation rejects, and the 64-slot preflight
    // (src/search.rs:7149) rejects every smaller plan before placement. The
    // guarantee this test pins is the early rejection, not an assembly-stage
    // failure, so the name states the rejection it actually observes. The
    // admitted-then-incomplete SnapshotAssembly case stays unverified and is
    // tracked separately; a pass here does not cover it.
    let root = unique_root("r53e-incomplete");
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let mut config = config();
    config.generated_candidate_limit = SELECTION_SLOT_COUNT - 1;
    assert_eq!(
        config.coarse_keep, SELECTION_SLOT_COUNT,
        "the fixture keeps a 64-slot coarse budget"
    );
    let failure = select_candidates(
        &fixture(),
        &config,
        Some(15_000_000),
        [0xe1; 32],
        &admission,
        &root,
        &provenance(),
    )
    .expect_err("a plan smaller than the slot count must be rejected up front");
    assert_eq!(failure.code(), SearchErrorCode::InvalidConfiguration);
    assert_eq!(
        failure.failed_at_stage,
        SelectionStage::ConfigurationValidation
    );
    assert!(
        failure
            .detail()
            .contains("coarse_keep must be within the generated candidate budget"),
        "{}",
        failure.detail()
    );
}

#[test]
fn r53e_admitted_plan_reaches_snapshot_assembly() {
    // Control for the admitted-then-assembled contract: the same 64-slot input
    // that the short-plan test never lets past ConfigurationValidation passes
    // admission, counters and caps, and snapshot assembly returns 64 rows.
    let root = unique_root("r53e-assembly-control");
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let token = [0xe2; 32];
    let snapshot =
        select_with_cap(&root, &admission, token, Some(15_000_000)).expect("snapshot assembly");
    assert_eq!(snapshot.rows.len(), SELECTION_SLOT_COUNT);
    assert_eq!(snapshot.coarse_indices.len(), SELECTION_SLOT_COUNT);
    assert_eq!(snapshot.refinement_indices.len(), SELECTION_SLOT_COUNT);
    assert_eq!(snapshot.counters.selector_pair_checks_total, 2_032_128);
    assert!(snapshot.receipt.json.contains("\"pair_cap\":15000000"));
    assert!(read_text(&snapshot.evidence.receipt_path).contains("SUCCESS_RECEIPT"));
    let run = run_directory_of(&root, token);
    assert!(run.join("terminal-commit.json").exists());
    assert!(
        !run.join("partial-snapshot.bin").exists(),
        "success evidence carries no partial snapshot"
    );
    assert!(admission.is_consumed());
}

#[test]
fn r53e_duplicate_refinement_slot_fails_at_snapshot_assembly() {
    // Failure arm: reach the same point as the control, then duplicate one
    // refinement index so the final permutation check returns a real
    // SnapshotAssembly error. This is the admitted-then-failed case the
    // short-plan test explicitly does not cover.
    let root = unique_root("r53e-assembly-failure");
    let admission = SelectionAdmission::new_with_approval(fixture_approval());
    let token = [0xe3; 32];
    betelgeuze_docking_search::selection_test_seam::arm_duplicate_refinement_slot();
    let failure = select_with_cap(&root, &admission, token, Some(15_000_000))
        .expect_err("a duplicated refinement slot must fail inside snapshot assembly");
    assert_eq!(failure.failed_at_stage, SelectionStage::SnapshotAssembly);
    assert_eq!(failure.code(), SearchErrorCode::InternalInvariant);
    assert_eq!(
        failure.terminal_status,
        SelectionTerminalStatus::ContractViolation
    );
    assert!(
        failure
            .detail()
            .contains("refinement slots contains a duplicate index"),
        "{}",
        failure.detail()
    );
    // This admission was accepted and therefore consumed; the failure keeps the
    // historical burn flag, and only re-entry could consume anything else.
    assert!(failure.consumed_token);
    assert!(admission.is_consumed());
    let counters = failure.counters.expect("counters at the failure point");
    assert_eq!(counters.selector_pair_checks_total, 2_032_128);
    assert!(failure.evidence_written, "{:?}", failure.evidence_error);

    let run = failure
        .run_directory
        .clone()
        .expect("a staged failure publishes its run directory");
    let partial_digest = failure
        .partial_snapshot_sha256
        .expect("partial snapshot digest");
    let partial_path = failure
        .partial_snapshot_path
        .clone()
        .expect("partial snapshot path");
    let bytes = std::fs::read(&partial_path).expect("partial snapshot bytes");
    assert!(bytes.starts_with(b"O24R2MERGEDPARTIALSNAPSHOT\0"));
    assert_eq!(&bytes[27..31], &1u32.to_be_bytes(), "partial version");
    assert_eq!(
        &bytes[31..35],
        &3u32.to_be_bytes(),
        "contract violation terminal tag"
    );
    assert_eq!(
        &bytes[35..39],
        &12u32.to_be_bytes(),
        "snapshot assembly stage tag"
    );
    // Header layout: magic | version | terminal tag | stage tag | three flag
    // bytes | token/seed/input/config digests | completion flags | counters.
    let flags = bytes[170];
    assert_eq!(flags & !0b1_1111, 0, "only the five documented flags are set");
    assert_ne!(flags & 0b0000_1, 0, "counters present");
    assert_ne!(flags & 0b0001_0, 0, "placement completed");
    assert_ne!(flags & 0b0010_0, 0, "coarse completed");
    assert_ne!(flags & 0b0100_0, 0, "detailed completed");
    assert_ne!(flags & 0b1000_0, 0, "counters sealed");
    assert_eq!(selection_sha256_hex(&bytes), hex_digest(partial_digest));

    // Re-entry: the committed failure token never re-enters selection.
    let second = SelectionAdmission::new_with_approval(fixture_approval());
    let replay = select_with_cap(&root, &second, token, Some(15_000_000))
        .expect_err("a committed failure token is never re-entered");
    assert!(replay.detail().contains("ALREADY_COMMITTED"), "{}", replay.detail());
    assert!(replay.consumed_token);
    // A replay is rejected at admission-token recovery, before this call would
    // consume its admission object, so the second object stays unconsumed.
    assert!(!second.is_consumed());
    assert_eq!(replay.run_directory.clone(), Some(run.clone()));
    assert_eq!(
        std::fs::read(&partial_path).expect("partial snapshot remains"),
        bytes
    );

    // The seam is one-shot: an unrelated token still assembles normally.
    let third = SelectionAdmission::new_with_approval(fixture_approval());
    let snapshot = select_with_cap(&root, &third, [0xe4; 32], Some(15_000_000))
        .expect("the arming is consumed by the failed run");
    assert_eq!(snapshot.rows.len(), SELECTION_SLOT_COUNT);
}
