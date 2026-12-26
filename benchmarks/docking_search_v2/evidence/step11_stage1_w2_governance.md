# Step 11 Stage 1 W2 — Fail-Closed G4/G6 Data Governance Evidence

- Generated: `2026-12-26T04:10:27+00:00`
- Stage: `STAGE_1_ONLY`
- Base SHA: `275e69427abb6fb401c1e25d3d39376db6dab5ec`; worker commit SHA: `2e654057991abeb7ec1d02a0cb7ae71eca4603e5`; branch `w2/step11-stage1-governance`
- Frozen contract (read-only, main worktree): `/home/betelgeuze/분자동역학/benchmarks/docking_search_v2/evidence/step11_stage1_g4_g6_contract.json` (commit `93bece17f`, schema `betelgeuze.step11_stage1_g4_g6_contract/1.0.0`)
- All claim flags false: `claim_safe=false`, `calibrated=false`, `scientifically_validated=false`, `scientific_validity_green=false`, `product_qualified=false`

## Files created (exclusive ownership, new files only)

- `benchmarks/docking_search_v2/step11_data_governance.py`
- `docs/THIRD_PARTY_DATA_LICENSES.md`
- `benchmarks/docking_search_v2/evidence/step11_stage1_w2_governance.json`
- `benchmarks/docking_search_v2/evidence/step11_stage1_w2_governance.md`
- `tests/unit/test_step11_stage1_w2_governance.py`

No existing files modified; no workflow/rescorer/Rust/native/frozen physics/protected edits; version remains v0.13.0-beta; no raw data/binaries in git.

## Governance module

- `validate_source_license`: whitelist only `BindingDB_direct`/`BindingDB` (direct; CC BY 4.0; attribution required; ChEMBL-imported rows excluded) and `RCSB_PDB`/`RCSB_PDB_CC0` (CC0 1.0); rejects ChEMBL (share-alike/noncommercial), BioLiP/BioLiP2/HiQBind/PDBbind (NC), PubChem/PDSP, blank/unknown with structured `GovernanceError` codes.
- `validate_kd_ki_separation`: Kd/Ki normalization; separate pools pass; pooled Kd+Ki in one dataset/aggregate fails `kd_ki_pooled`; IC50/EC50/unknown/missing fail closed.
- `validate_no_surrogate_affinity`: rejects `-e_v040`, `e_v040`, `v040`, docking-energy/score, surrogate affinity field/label (`surrogate_affinity_prohibited`) while allowing explicit prohibition-policy metadata.
- `verify_mmseqs2_attestation`: verifies schema or structural ready handoff fields, existing binary, binary SHA-256 match, version/release containing/equal `15-6f452`; all missing/tamper/wrong-version cases fail closed.
- `verify_sealed_r5_vault_lock1`: verifies `LOCK1_UNTOUCHED`, all three zero run counters, every locked file exists with matching SHA-256 and no write bits (`mode & 0o222 == 0`), no symlinks/extra files; manifest/state/run/file mismatches fail closed.
- `detect_vault_tampering`: returns structured findings dict for tampered byte, writable file, extra file, missing file, symlink, manifest/vault errors; `fail_closed=true`.

## License document

`docs/THIRD_PARTY_DATA_LICENSES.md` records BindingDB direct CC BY 4.0 attribution boundary (ChEMBL-imported rows excluded/quarantined), RCSB PDB CC0 1.0, MMseqs2 15-6f452 GPL-3.0 standalone subprocess CLI (not linked into runtime, not distributed in product/Docker images), and explicit quarantine table (ChEMBL CC BY-SA 3.0, HiQBind BioLiP NC upstream, PDBbind v2020 NC, BioLiP2 NC, PubChem/PDSP/unknown).

## Real handoff artifact check

- `/tmp/step11_stage1/mmseqs_ready.json` (w3 parallel handoff, read-only): verified `ok=true`; binary exists at `/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs`; SHA-256 matches `190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7`; release `15-6f452`; receipt shape uses structural `status=ready` + `release` fields (no literal schema key), accepted fail-closed; receipt untouched.
- Sealed-R5 Lock-1 vault dir `/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1/` was not present while w2 worked; vault functions tested with temp fixtures and support list/mapping/nested manifest aliases for post-merge verification.

## Environment, resources, tests

- Environment: Python `3.10.12`, Linux x86_64, Zero-Torch import verified in subprocess (`sys.modules["torch"]=None`; module import OK, torch remains None, rdkit not imported); pure stdlib only.
- Resource estimate recorded before run: `/tmp/step11_stage1/w2_budget_estimate.json` (CPU<=2T, RAM<=4 GiB, disk growth cap 0.05 GiB, root free 120 GiB >=25, GPU jobs=0). Observed: 60 tests passed in 0.48s (wall 0.64s), CPU 100% (~1 thread), max RSS 48,036 KiB (~46.9 MiB), GPU jobs 0.
- `tests/unit/test_step11_stage1_w2_governance.py`: **60 passed in 0.48s** (log `/tmp/step11_stage1/w2_tests.log`); comprehensive positive/negative cases for every governance function; temp-dir fixtures only.
- Ruff: **All checks passed**; `git diff --check` clean.

## Honest gaps

- Stage 1 only: no model training/R4.1 weight edits, no Rust/native/frozen physics/rescorer edits, no .github/workflows edits, no version bump (v0.13.0-beta), no push/PR/tag, no Stage 2.
- CPU-only, GPU jobs=0; no Sealed-R5 docking/rescoring/inference/RMSD runs (0); only manifest/vault metadata and read-only tamper-detection code is implemented (crystal self-check belongs to w3/owner).
- Real w1/w3 MMseqs2 handoff receipt /tmp/step11_stage1/mmseqs_ready.json appeared in parallel and was verified read-only after adding structural compatibility; tests themselves use temp fixtures and do not depend on /tmp. Real Sealed-R5 Lock-1 vault manifest/directory was not present while w2 worked, so vault functions are tested on temp fixtures and accept flexible field aliases for post-merge w3 artifact verification.
- MMseqs2 real clustering was not executed by w2 (0 runs); only the attestation verifier is implemented/tested with a synthetic temp binary/receipt and the read-only real handoff receipt.
- No raw data/binaries committed; tests use tmp_path only; license document is a governance boundary, not legal advice.
- Evidence commit is separate from worker commit (worker commit 2e654057991abeb7ec1d02a0cb7ae71eca4603e5; final evidence commit reported in handoff).

- Evidence JSON SHA-256: `4670110ed2f746091346be769e434752a91dad0df2d020fafb9ab610ab946e18`
