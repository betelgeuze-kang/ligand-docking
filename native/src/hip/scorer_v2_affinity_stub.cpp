/* Fail-closed CPU-only stub for the ScorerV2 + 3D affinity-grid HIP provider.
 *
 * Compiles into the native engine when the ROCm/HIP provider is not built.
 * Every probe reports unavailable and every create/score call returns
 * BG_STATUS_BACKEND_UNAVAILABLE with an explicit diagnostic.  No CPU scoring
 * fallback is ever selected from this boundary.
 */
#include "provider.h"

#include <cstddef>
#include <cstdint>
#include <cstdio>

namespace {

void clear_error(char *message, size_t capacity) noexcept {
    if (message != nullptr && capacity > 0) {
        message[0] = '\0';
    }
}

int32_t fail(
    int32_t status,
    char *message,
    size_t capacity,
    const char *detail) noexcept {
    if (message != nullptr && capacity > 0) {
        std::snprintf(
            message,
            capacity,
            "%s",
            detail == nullptr ? "" : detail);
        message[capacity - 1] = '\0';
    }
    return status;
}

const char *unavailable_detail(const char *lane) noexcept {
    if (lane != nullptr && lane[0] != '\0') {
        return lane;
    }
    return "hip_scorer_v2_affinity_grid";
}

int32_t probe_unavailable(
    const char *lane,
    int32_t device_ordinal,
    uint8_t *out_available,
    char *error_message,
    size_t error_capacity) noexcept {
    clear_error(error_message, error_capacity);
    if (out_available == nullptr || device_ordinal < 0) {
        return fail(
            BG_STATUS_INVALID_ARGUMENT,
            error_message,
            error_capacity,
            "scorer_v2 affinity-grid provider availability arguments are invalid");
    }
    *out_available = UINT8_C(0);
    char detail[256]{};
    std::snprintf(
        detail,
        sizeof(detail),
        "hip_backend_unavailable: %s scorer_v2 3D affinity grid provider is not compiled "
        "(fail_closed_stub; build with BG_ENABLE_HIP=ON and a visible qualified ROCm device; "
        "CPU fallback is disabled)",
        unavailable_detail(lane));
    return fail(
        BG_STATUS_BACKEND_UNAVAILABLE,
        error_message,
        error_capacity,
        detail);
}

int32_t create_unavailable(
    const char *lane,
    const bg_hip_scorer_v2_affinity_grid_context_v1 *context,
    void **out_state,
    char *error_message,
    size_t error_capacity) noexcept {
    clear_error(error_message, error_capacity);
    if (out_state != nullptr) {
        *out_state = nullptr;
    }
    if (out_state == nullptr || context == nullptr) {
        return fail(
            BG_STATUS_INVALID_ARGUMENT,
            error_message,
            error_capacity,
            "scorer_v2 affinity-grid provider create inputs must not be null");
    }
    char detail[256]{};
    std::snprintf(
        detail,
        sizeof(detail),
        "hip_backend_unavailable: %s scorer_v2 3D affinity grid provider is not compiled "
        "(fail_closed_stub; build with BG_ENABLE_HIP=ON; CPU fallback is disabled)",
        unavailable_detail(lane));
    return fail(
        BG_STATUS_BACKEND_UNAVAILABLE,
        error_message,
        error_capacity,
        detail);
}

int32_t score_unavailable(
    const char *lane,
    const void *state,
    const bg_hip_scorer_v2_affinity_grid_batch_v1 *batch,
    bg_hip_scorer_v2_affinity_grid_output_v1 *out_output,
    char *error_message,
    size_t error_capacity) noexcept {
    clear_error(error_message, error_capacity);
    if (state == nullptr || batch == nullptr || out_output == nullptr) {
        return fail(
            BG_STATUS_INVALID_ARGUMENT,
            error_message,
            error_capacity,
            "scorer_v2 affinity-grid provider score-batch arguments must not be null");
    }
    char detail[256]{};
    std::snprintf(
        detail,
        sizeof(detail),
        "hip_backend_unavailable: %s scorer_v2 3D affinity grid provider is not compiled "
        "(fail_closed_stub; no CPU fallback is permitted)",
        unavailable_detail(lane));
    return fail(
        BG_STATUS_BACKEND_UNAVAILABLE,
        error_message,
        error_capacity,
        detail);
}

}  // namespace

extern "C" int32_t bg_hip_safe_scorer_v2_affinity_grid_provider_is_available_v1(
    int32_t device_ordinal,
    uint8_t *out_available,
    char *error_message,
    size_t error_capacity) {
    return probe_unavailable(
        "hip_safe", device_ordinal, out_available, error_message, error_capacity);
}

extern "C" int32_t bg_hip_fast_scorer_v2_affinity_grid_provider_is_available_v1(
    int32_t device_ordinal,
    uint8_t *out_available,
    char *error_message,
    size_t error_capacity) {
    return probe_unavailable(
        "hip_fast", device_ordinal, out_available, error_message, error_capacity);
}

extern "C" int32_t bg_hip_safe_scorer_v2_affinity_grid_create(
    int32_t device_ordinal,
    const bg_hip_scorer_v2_affinity_grid_context_v1 *context,
    void **out_state,
    char *error_message,
    size_t error_capacity) {
    if (device_ordinal < 0) {
        if (out_state != nullptr) {
            *out_state = nullptr;
        }
        clear_error(error_message, error_capacity);
        return fail(
            BG_STATUS_INVALID_ARGUMENT,
            error_message,
            error_capacity,
            "scorer_v2 affinity-grid device ordinal must be non-negative");
    }
    return create_unavailable(
        "hip_safe", context, out_state, error_message, error_capacity);
}

extern "C" void bg_hip_safe_scorer_v2_affinity_grid_destroy(void *state) {
    static_cast<void>(state);
}

extern "C" int32_t bg_hip_safe_scorer_v2_affinity_grid_score_batch(
    const void *state,
    const bg_hip_scorer_v2_affinity_grid_batch_v1 *batch,
    bg_hip_scorer_v2_affinity_grid_output_v1 *out_output,
    char *error_message,
    size_t error_capacity) {
    return score_unavailable(
        "hip_safe", state, batch, out_output, error_message, error_capacity);
}

extern "C" int32_t bg_hip_fast_scorer_v2_affinity_grid_create(
    int32_t device_ordinal,
    const bg_hip_scorer_v2_affinity_grid_context_v1 *context,
    void **out_state,
    char *error_message,
    size_t error_capacity) {
    if (device_ordinal < 0) {
        if (out_state != nullptr) {
            *out_state = nullptr;
        }
        clear_error(error_message, error_capacity);
        return fail(
            BG_STATUS_INVALID_ARGUMENT,
            error_message,
            error_capacity,
            "scorer_v2 affinity-grid device ordinal must be non-negative");
    }
    return create_unavailable(
        "hip_fast", context, out_state, error_message, error_capacity);
}

extern "C" void bg_hip_fast_scorer_v2_affinity_grid_destroy(void *state) {
    static_cast<void>(state);
}

extern "C" int32_t bg_hip_fast_scorer_v2_affinity_grid_score_batch(
    const void *state,
    const bg_hip_scorer_v2_affinity_grid_batch_v1 *batch,
    bg_hip_scorer_v2_affinity_grid_output_v1 *out_output,
    char *error_message,
    size_t error_capacity) {
    return score_unavailable(
        "hip_fast", state, batch, out_output, error_message, error_capacity);
}
