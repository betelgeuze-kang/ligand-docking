# Step 10 Wave 10C Phase A — Day-0 Checkpoint v2 Contract (Frozen)

- Base commit: `cb5696f42f94fa0f7bfac2c88fac033a999ac710`
- Schema: `betelgeuze.vs_streaming_checkpoint/2.0.0`, `checkpoint_format_version = "2.0.0"`
- Required header fields: `type="header"`, `schema_id`, `checkpoint_format_version`,
  `receptor_sha256`, `ligand_manifest_sha256`, `pocket_sha256`, `engine_build_sha256`,
  `rescorer_weights_sha256` (str|null), `feature_schema_version` (str|null),
  `store_top_pose_coords` (bool), `signature`, `signature_sha256`.
- Error model: `CheckpointError(ValueError)` with message prefix
  `<error_code>: ...`; codes `checkpoint_version_mismatch`,
  `checkpoint_signature_mismatch`, `checkpoint_corrupted`, `checkpoint_duplicate_batch`.
- Legacy `1.0.0` checkpoints rejected (`checkpoint_version_mismatch`), never mixed.
- Trailing incomplete newline-less fragment may be safely discarded/rewritten;
  any malformed complete/mid-file line, `result_sha256` mismatch, or missing
  required top-pose coordinates when `store_top_pose_coords=True` is
  `checkpoint_corrupted`. Duplicate `batch_index` is `checkpoint_duplicate_batch`.
- Required streamer helpers: `compute_engine_build_sha256()`,
  `canonical_pocket_sha256(pocket)`, `ligand_manifest_sha256(...)`.
- `async_overlap` auto-disabled when `batch_size < 128`, default `False`.
- R4 direct native inference via `betelgeuze_engine_v2_native.score_r4_pose_vs_batch`
  when `rescorer_r4_weights_path` supplied (Zero-Torch).
- Phase A boundaries: no training/R4.1, no sealed evaluation, no long 5k/10k GPU stress,
  `VS_STREAM_MAX_LIGANDS = 5000` unchanged, all claim flags `False`.
