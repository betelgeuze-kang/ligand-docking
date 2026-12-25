#include "hip_ils_provider.h"

#include <cstdio>
#include <cstring>

namespace {
bg_hip_status stub_fail(char *err, size_t cap, const char *detail) {
  if (err != nullptr && cap > 0) {
    std::snprintf(err, cap, "%s", detail);
    err[cap - 1] = '\0';
  }
  return BG_HIP_ERR_UNAVAILABLE;
}
} // namespace

extern "C" {

bg_hip_status bg_hip_grid_build(
    const bg_hip_grid_params *, bg_hip_receptor_grid **out_grid,
    uint64_t *out_grid_bytes, float *out_build_ms,
    char *err_buf, size_t err_buf_len) {
  if (out_grid != nullptr) *out_grid = nullptr;
  if (out_grid_bytes != nullptr) *out_grid_bytes = 0;
  if (out_build_ms != nullptr) *out_build_ms = 0.0f;
  return stub_fail(err_buf, err_buf_len, "hip_ils provider unavailable: fail-closed stub (no CPU fallback)");
}

void bg_hip_grid_destroy(bg_hip_receptor_grid *) {}

bg_hip_status bg_hip_ils_search_batch(
    const bg_hip_ils_batch_params_v1 *, bg_hip_ils_batch_result_v1 **out_result,
    char *err_buf, size_t err_buf_len) {
  if (out_result != nullptr) *out_result = nullptr;
  return stub_fail(err_buf, err_buf_len, "hip_ils provider unavailable: fail-closed stub (no CPU fallback)");
}

bg_hip_status bg_hip_ils_search(
    const bg_hip_ils_batch_params_v1 *, bg_hip_ils_batch_result_v1 **out_result,
    char *err_buf, size_t err_buf_len) {
  if (out_result != nullptr) *out_result = nullptr;
  return stub_fail(err_buf, err_buf_len, "hip_ils provider unavailable: fail-closed stub (no CPU fallback)");
}

void bg_hip_ils_batch_result_destroy(bg_hip_ils_batch_result_v1 *) {}

int32_t bg_hip_ils_provider_is_available_v1(
    int32_t, uint8_t *out_available, char *device_name, size_t device_name_cap,
    char *gpu_arch, size_t gpu_arch_cap, char *error_message, size_t error_capacity) {
  if (out_available != nullptr) *out_available = 0;
  if (device_name != nullptr && device_name_cap > 0) device_name[0] = '\0';
  if (gpu_arch != nullptr && gpu_arch_cap > 0) gpu_arch[0] = '\0';
  return stub_fail(error_message, error_capacity, "hip_ils provider unavailable: fail-closed stub (no CPU fallback)");
}

bg_hip_status bg_hip_grid_get_metadata(
    const bg_hip_receptor_grid *, uint32_t[3], double[3], double *,
    uint32_t *, uint32_t *, uint32_t *, uint64_t *) {
  return BG_HIP_ERR_UNAVAILABLE;
}

bg_hip_status bg_hip_grid_copy_channel_f32(
    const bg_hip_receptor_grid *, uint32_t, float *, size_t) {
  return BG_HIP_ERR_UNAVAILABLE;
}

bg_hip_status bg_hip_grid_copy_rec_flags(
    const bg_hip_receptor_grid *, uint8_t *, size_t) {
  return BG_HIP_ERR_UNAVAILABLE;
}

bg_hip_status bg_hip_ils_eval_fixed_pose(
    const bg_hip_ils_batch_params_v1 *, uint32_t, const double[3],
    const double[4], const double *, double *, double *, double *, uint32_t *,
    char *err_buf, size_t err_buf_len) {
  return stub_fail(err_buf, err_buf_len, "hip_ils provider unavailable: fail-closed stub (no CPU fallback)");
}

int32_t bg_hip_ils_query_kernel_occupancy(
    uint32_t, uint32_t *single_blocks, uint32_t *single_regs, uint32_t *single_local,
    uint32_t, uint32_t *packed_blocks, uint32_t *packed_regs, uint32_t *packed_local) {
  if (single_blocks) *single_blocks = 0;
  if (single_regs) *single_regs = 0;
  if (single_local) *single_local = 0;
  if (packed_blocks) *packed_blocks = 0;
  if (packed_regs) *packed_regs = 0;
  if (packed_local) *packed_local = 0;
  return BG_HIP_ERR_UNAVAILABLE;
}

void bg_hip_ils_get_last_schedule_stats(
    uint32_t *pack_factor, uint32_t *packed_blocks,
    uint32_t *single_blocks, uint32_t *launch_blocks) {
  if (pack_factor) *pack_factor = 1;
  if (packed_blocks) *packed_blocks = 0;
  if (single_blocks) *single_blocks = 0;
  if (launch_blocks) *launch_blocks = 0;
}

void bg_hip_ils_get_last_stats(
    uint64_t *total_mc_evals, double *h2d_ms, double *search_kernel_ms,
    double *merge_ms, double *d2h_ms, double *host_ms,
    uint32_t *launch_count, uint32_t *total_workgroups) {
  if (total_mc_evals) *total_mc_evals = 0;
  if (h2d_ms) *h2d_ms = 0.0;
  if (search_kernel_ms) *search_kernel_ms = 0.0;
  if (merge_ms) *merge_ms = 0.0;
  if (d2h_ms) *d2h_ms = 0.0;
  if (host_ms) *host_ms = 0.0;
  if (launch_count) *launch_count = 0;
  if (total_workgroups) *total_workgroups = 0;
}

} // extern "C"
