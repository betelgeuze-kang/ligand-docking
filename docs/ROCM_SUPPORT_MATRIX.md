# ROCm Support Matrix (Wave 10C Phase A observed values)

All claim flags remain `False`; this document records the locally tested
hardware/software stack and fail-closed contracts. It is not a claim of broad
GPU support.

## Observed test host / GPU

- GPU: **AMD Radeon RX 6900 XT**, `gcnArchName=gfx1030`, `major=10`, `minor=3`,
  `multiProcessorCount=40`, `maxThreadsPerBlock=1024`, `totalGlobalMem=17163091968`
  bytes (~15.98 GiB).
- **Actual `hipDeviceProp_t::warpSize = 32`** (queried via compiled HIP probe
  `/tmp/step10_wave10C/warp_probe` run under `flock /tmp/step10_wave10C/gpu.lock`;
  output `/tmp/step10_wave10C/warp_probe_output.txt`).
- HIP runtime `60032831`, HIP driver `60032831`, ROCm toolkit `/opt/rocm-6.0.2`
  (`hipcc` from `/opt/rocm-6.0.2/bin`), device bitcode from
  `rocm-device-libs_1.0.0.60002-115~22.04_amd64.deb`
  (sha256 `02feb9e107c7b3c567e73bab6671c3c67c94376cb1e93dd598f069e961f6ea81`).
- Python 3.10; native Rust extension isolated build `x86-64-v3`
  (wheel sha256 `8256df16da1358e88c040f7522429e03f8bc4ac74f67ddc8f64f5703af8a7259`,
  module sha256 `8f519f52c3d3cb4a33aebf7454489d009310f0b00ffe5e5a69e6c65807996eb9`).
- HIP ILS provider library (base kernel unchanged):
  `/tmp/step10_wave10C/w3_cmake_build/native/libbetelgeuze_hip_ils_provider.so`
  sha256 `515d54b0706306b8b901be6f387abc9548ee4cb475b7056d463f77eba2f4c7c1`;
  stub sha256 `32a132f043352cc19616998403eff6288e8c20536455d73830db4d9530be6f75`;
  RUNPATH `/opt/rocm-6.0.2/lib:/opt/rocm-6.0.2/lib`; `env -u LD_LIBRARY_PATH ldd`
  resolves `/opt/rocm-6.0.2/lib/libamdhip64.so.6`.
- Probe compilation/run used `--offload-arch=gfx1030` with ROCm 6.0.2 bitcode;
  probe execution and all bounded GPU tests ran under
  `flock /tmp/step10_wave10C/gpu.lock`.

## Compiled kernel wavefront metadata (actual, not assumed)

Extracted the embedded `hipv4-amdgcn-amd-amdhsa--gfx1030` object from the
provider `.so` (`roc-obj-ls`: offset 16384, size 363728) and inspected
`llvm-readelf --notes` + `llvm-objdump -d`:

| Kernel | `.wavefront_size` | `.private_segment_fixed_size` |
|---|---:|---:|
| `grid_radial_kernel` | 32 | 0 |
| `grid_fill_kernel` | 32 | 272 |
| `ils_search_kernel` | 32 | 2064 |
| `ils_search_subwarp_kernel` | 32 | 0 |
| `ils_merge_kernel` | 32 | 1040 |
| `ils_eval_pose_kernel` | 32 | 0 |

**Caveat:** the Wave 9/10 GPU-ILS kernels were designed and validated with a
64-lane workgroup fallback assumption (`pack_factor=1`, one 64-thread walker
workgroup). On this observed gfx1030 device the hardware warp and compiled
wavefront are **32 lanes**, so a 64-lane block executes as two 32-lane waves.
Correctness was verified by parity/determinism/accuracy tests on gfx1030, but
any future wave-level optimization must use the actual compiled wavefront size
(32) and must not assume 64 lanes.

## Supported / fail-closed contracts

- Validated locally on: **gfx1030 (AMD Radeon RX 6900 XT) with ROCm 6.0.2**.
  Other GPUs/ROCm versions are not validated here (fail-closed/unsupported
  claims remain unverified).
- VRAM guard default: **12.8 GiB** (`DEFAULT_VRAM_CAP_GIB`), below the observed
  device total (~15.98 GiB); VRAM probes use one-shot `rocm-smi` only outside
  timed GPU calls.
- Max GPU batch launch: **4096 workgroups/wave**
  (`DEFAULT_MAX_WORKGROUPS_PER_WAVE`); streamer chunks larger input batches.
- HIP provider requires `BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY` pointing to the
  built library; missing library is fail-closed (`HipIlsUnavailableError`), no
  silent CPU fallback.
- HIP ILS provider remains fail-closed for unsupported physics:
  `metal_coordination`, `keep_binding_waters`, `flex_residues` return
  `hip_ils_unsupported_physics`; `flex_residues_supported=False` in probe.
- Runtime Zero-Torch: no PyTorch import in streamer/provider/R4 native path.
- Checkpoint v2 schema `betelgeuze.vs_streaming_checkpoint/2.0.0` fails closed
  with `CheckpointError` error codes (`checkpoint_version_mismatch`,
  `checkpoint_signature_mismatch`, `checkpoint_corrupted`,
  `checkpoint_duplicate_batch`); legacy v1 checkpoints are rejected.
- ABI: provider C ABI is versioned; Python package/native module and provider
  library hashes are bound in checkpoint v2 header identity
  (`engine_build_sha256`).
