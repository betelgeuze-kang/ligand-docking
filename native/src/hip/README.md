# HIP safe provider

`hip_safe` is the deterministic ROCm qualification lane for the native compute
ABI. It uses binary64 arithmetic, a fixed serial device accumulation order,
explicit kernel completion, no floating-point atomics, no fast-math flags, and
no CPU fallback. The initial provider intentionally favors auditability over
throughput. The separately selected `hip_fast` lane preserves the existing
persistent-context, batched parallel implementation, but it remains
non-authoritative until parity against `rust_cpu` and `hip_safe` is frozen for
each qualified GPU architecture.

The first qualified toolchain is ROCm 6.0.2 / HIP 6.0.32831 on `gfx1030`.
The trusted qualification workflow materializes device libraries from the
matching AMD package
`rocm-device-libs_1.0.0.60002-115~22.04_amd64.deb` whose frozen package SHA-256
is `02feb9e107c7b3c567e73bab6671c3c67c94376cb1e93dd598f069e961f6ea81`.
The repository's legacy ROCm 5.7.1 bitcode fallback is intentionally never
searched or accepted by this provider.

The native fixed64 docking slice now covers Scorer v1, pose validity, stable
Top-K/direct-RMSD clustering, geometric admission, and bounded torsion V7 in
both `hip_safe` and `hip_fast`. Torsion V7 keeps the receptor/topology context
resident on the selected device, evaluates all 64 candidate rows without
denominator deletion,
returns typed per-row failures and complete move/coordinate evidence, and
leaves molecular execution, rank mutation, pose emission, and claim authority
false. The C++ reference and Rust CPU providers remain independent parity
oracles; no HIP error may select either provider as a runtime fallback.

ABI 1.11 also executes ScorerV1 -> pose validity -> stable Top-K through one
persistent downstream handle on `hip_safe` or `hip_fast`. The host boundary
derives the exact scorer-failure binding and canonical coordinate identities;
all three device stages must succeed before any caller output is committed.
The gfx1030 suite compares the complete composed result with `rust_cpu` and
requires bit-identical repeated device runs.

ABI 1.12 places the existing rigid, V7, and downstream device providers behind
one persistent refinement-to-ranking handle. The wrapper never copies a stage
to a CPU fallback: each selected HIP lane executes rigid -> V7 -> ScorerV1 ->
validity -> Top-K -> direct-RMSD clustering on its own compiled providers,
while a shared host selection step preserves all 64 rows and commits every
output transactionally. Device parity covers final coordinates, quaternions,
failure stages, score terms, validity, rank, cluster membership, and stable
representative evidence.

ABI 1.13 adds a persistent pre/post-refinement geometric-admission device
context. One serial thread per fixed64 slot performs the frozen full-Cartesian
vdW traversal, sphere-overlap proxy, and pocket-escape calculation without
atomics or denominator deletion. The exact 0.55 boundary, typed failure codes,
all integer counts, floating metrics within the qualified binary64 envelope,
and bit-identical repeated device rows are checked against the independent CPU
implementations.

Builds without a complete ROCm compiler/runtime link a fail-closed stub and
report the backend unavailable. A compiled provider still reports unavailable
unless the requested device ordinal is visible to the HIP runtime. Synthetic
device parity does not authorize molecular execution, benchmark publication,
Stage 0 admission, or product claims.

## ScorerV2 + 3D affinity-grid batch provider (ABI v1)

`native/src/hip/provider.h` defines
`BG_HIP_SCORER_V2_AFFINITY_GRID_PROVIDER_ABI_VERSION` (v1) together with
versioned descriptors for the ScorerV2 receptor context, ligand query, batch
request, per-row score terms, and batch output. The provider API is available
for two explicit lanes:

* `hip_safe` — `bg_hip_safe_scorer_v2_affinity_grid_{create,destroy,score_batch}`
  and `bg_hip_safe_scorer_v2_affinity_grid_provider_is_available_v1`. This is
  the deterministic binary64 parity lane: per-ligand accumulation follows a
  fixed canonical receptor/ligand/internal-pair/box order, uses no fast-math or
  fused multiply-add contraction, explicitly synchronizes after the kernel,
  and reports availability only for a qualified ROCm device. Its numerical
  parity basis is `rust_cpu` (binary64).
* `hip_fast` — `bg_hip_fast_scorer_v2_affinity_grid_{create,destroy,score_batch}`
  and `bg_hip_fast_scorer_v2_affinity_grid_provider_is_available_v1`. This is
  the multi-ligand batch dispatch lane: one kernel launch processes up to 256
  ligand queries in parallel, while each ligand keeps the same deterministic
  accumulation order for repeatability. It remains non-authoritative until
  per-architecture parity with `hip_safe`/`rust_cpu` is qualified.

The scoring terms match the ScorerV2 term vector
`[gauss1, gauss2, repulsion, hydrophobic, hbond, elec, internal, box_wall]`
with `total_score` as their ordered sum; descriptors are zero-reserved,
bounded, finite-validated, and fail closed on invalid input. The
`betelgeuze_engine_v2.docking.hip_affinity_provider` Python module exposes the
fail-closed status probe and ctypes batch wrapper.

Building the real HIP provider is opt-in with `BG_ENABLE_HIP=ON` (and the
reviewed ROCm 6.0.2 toolchain for `hip_safe`). In CPU-only or uncompiled
environments the provider is replaced by the fail-closed stub
`scorer_v2_affinity_stub.cpp`: probes report unavailable and create/score
return `BG_STATUS_BACKEND_UNAVAILABLE`. There is no CPU fallback in either
the native ABI or the Python provider; unavailable calls raise
`HipBackendUnavailableError`.

All outputs remain research/geometric diagnostics only:
`claim_safe=False`, `calibrated=False`, and `scientifically_validated=False`.
No binding-affinity, docking-accuracy, or product-claim authority is asserted.

## ROCm RPATH and clean-environment verification

Qualified HIP builds resolve the ROCm runtime without relying on
`LD_LIBRARY_PATH`. `native/CMakeLists.txt` sets explicit `BUILD_RPATH` and
`INSTALL_RPATH` target properties for `betelgeuze_engine` to the discovered
`${BG_HIP_ROCM_ROOT}/lib` directory (with `BUILD_WITH_INSTALL_RPATH` avoiding
an empty RUNPATH component from CMake 3.22 install rewrites), and the
standalone `libbetelgeuze_hip_provider.so` custom link passes the same ROCm
lib directory via `-Wl,-rpath`. Both `libbetelgeuze_engine.so` and
`libbetelgeuze_hip_provider.so` must resolve `libamdhip64.so.6` under
`env -u LD_LIBRARY_PATH` as checked by `readelf -d` and `ldd`.

`tests/unit/test_step7_hip_rocm.py` and its report generator discover the
provider library only from an explicit `BETELGEUZE_HIP_PROVIDER_LIBRARY` path
or an explicit report CLI `--library` path. They never guess `/tmp` build
directories: without an explicit library, real-device cases skip with a clear
reason while checked-in report validation and fail-closed stub tests still
run with zero failures. The checked-in
`benchmarks/docking_search_v2/evidence/wave4_hip_rocm_report.json` remains
claim-blocked evidence (`claim_safe=False`, `calibrated=False`,
`scientifically_validated=False`).

## Phase 2 design direction

The Phase 1 per-call batch lane is parity-qualified but slower than Rust CPU
on small N=10/50/200 workloads. The proposed opt-in Phase 2 design for
persistent receptor/grid residency and 1,000–10,000 VRAM-resident poses is
documented in
[`docs/adr/ADR-0001-persistent-receptor-grid-gpu-batch.md`](../../../docs/adr/ADR-0001-persistent-receptor-grid-gpu-batch.md).
It remains a design proposal only: default off, CPU-only fail-closed with no
CPU fallback, zero-torch product runtime, and all scientific claim flags
false.
