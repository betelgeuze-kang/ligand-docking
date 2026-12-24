#include "post_relax.h"

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
#include <new>
#include <vector>

namespace {

constexpr uint32_t kAbiVersion = BG_POST_RELAX_ABI_VERSION;
constexpr uint64_t kMaxAtoms = BG_POST_RELAX_MAX_ATOMS;
constexpr uint32_t kMaxIterations = BG_POST_RELAX_MAX_ITERATIONS;
constexpr double kCoordinateLimit = 100000.0;
constexpr double kNoChangeTolerance = 1.0e-15;

bool finite_number(double value) noexcept {
    return std::isfinite(value);
}

bool valid_coordinate(double value) noexcept {
    return std::isfinite(value) && std::abs(value) <= kCoordinateLimit;
}

double vector_norm(const std::vector<double> &values) noexcept {
    double sum = 0.0;
    for (double value : values) {
        sum += value * value;
    }
    if (!std::isfinite(sum)) {
        return std::numeric_limits<double>::infinity();
    }
    return std::sqrt(sum);
}

double atom_norm(
    const std::vector<double> &values,
    std::size_t atom) noexcept {
    const std::size_t base = atom * 3U;
    const double dx = values[base];
    const double dy = values[base + 1U];
    const double dz = values[base + 2U];
    return std::sqrt(dx * dx + dy * dy + dz * dz);
}

bg_status validate_request_header(
    const bg_post_relax_step_request_v1 *request) noexcept {
    if (request == nullptr) {
        return BG_STATUS_INVALID_ARGUMENT;
    }
    if (request->struct_size != sizeof(bg_post_relax_step_request_v1)) {
        return BG_STATUS_INVALID_ARGUMENT;
    }
    if (request->abi_version != kAbiVersion) {
        return BG_STATUS_ABI_MISMATCH;
    }
    if (request->reserved0 != UINT32_C(0) ||
        request->reserved[0] != UINT64_C(0) ||
        request->reserved[1] != UINT64_C(0)) {
        return BG_STATUS_INVALID_ARGUMENT;
    }
    if (request->atom_count > kMaxAtoms) {
        return BG_STATUS_CAPACITY_OVERFLOW;
    }
    if (request->max_iterations == UINT32_C(0) ||
        request->max_iterations > kMaxIterations) {
        return BG_STATUS_INVALID_ARGUMENT;
    }
    if (!finite_number(request->step_size) || request->step_size <= 0.0 ||
        !finite_number(request->max_displacement_angstrom) ||
        request->max_displacement_angstrom < 0.0 ||
        !finite_number(request->gradient_tolerance) ||
        request->gradient_tolerance < 0.0) {
        return BG_STATUS_INVALID_ARGUMENT;
    }
    if (request->atom_count > UINT64_C(0)) {
        if (request->coordinates == nullptr ||
            request->gradient == nullptr ||
            request->out_coordinates == nullptr) {
            return BG_STATUS_INVALID_ARGUMENT;
        }
    }
    return BG_STATUS_OK;
}

bg_status validate_result_header(
    const bg_post_relax_step_result_v1 *result) noexcept {
    if (result == nullptr) {
        return BG_STATUS_INVALID_ARGUMENT;
    }
    if (result->struct_size != sizeof(bg_post_relax_step_result_v1)) {
        return BG_STATUS_INVALID_ARGUMENT;
    }
    if (result->abi_version != kAbiVersion) {
        return BG_STATUS_ABI_MISMATCH;
    }
    if (result->reserved0 != UINT32_C(0) ||
        result->reserved[0] != UINT64_C(0) ||
        result->reserved[1] != UINT64_C(0)) {
        return BG_STATUS_INVALID_ARGUMENT;
    }
    return BG_STATUS_OK;
}

bg_status damped_step_impl(
    const bg_post_relax_step_request_v1 *request,
    bg_post_relax_step_result_v1 *result) noexcept {
    const std::size_t atom_count = static_cast<std::size_t>(
        request->atom_count);
    const std::size_t component_count = atom_count * 3U;
    try {
        std::vector<double> original(component_count);
        std::vector<double> gradient(component_count);
        for (std::size_t index = 0; index < component_count; ++index) {
            const double coordinate = request->coordinates[index];
            const double gradient_value = request->gradient[index];
            if (!valid_coordinate(coordinate) ||
                !std::isfinite(gradient_value)) {
                return BG_STATUS_INVALID_ARGUMENT;
            }
            original[index] = coordinate;
            gradient[index] = gradient_value;
        }
        const double initial_coordinate_norm = vector_norm(original);
        const double initial_gradient_norm = vector_norm(gradient);
        if (!std::isfinite(initial_coordinate_norm) ||
            !std::isfinite(initial_gradient_norm)) {
            return BG_STATUS_NUMERICAL_ERROR;
        }
        std::vector<double> current = original;
        uint64_t iterations = 0;
        double last_step_size = 0.0;
        double final_gradient_norm = initial_gradient_norm;
        bool converged = false;
        if (atom_count == 0 || initial_gradient_norm <= request->gradient_tolerance) {
            converged = true;
        } else if (request->max_displacement_angstrom <= 0.0) {
            converged = true;
        } else {
            for (uint32_t iteration = 0;
                 iteration < request->max_iterations;
                 ++iteration) {
                const double step_size = request->step_size /
                    (1.0 + static_cast<double>(iteration));
                if (!std::isfinite(step_size) || step_size <= 0.0) {
                    return BG_STATUS_NUMERICAL_ERROR;
                }
                bool changed = false;
                for (std::size_t atom = 0; atom < atom_count; ++atom) {
                    const std::size_t base = atom * 3U;
                    double proposed[3];
                    for (std::size_t axis = 0; axis < 3U; ++axis) {
                        const double value = current[base + axis] -
                            step_size * gradient[base + axis];
                        if (!std::isfinite(value)) {
                            return BG_STATUS_NUMERICAL_ERROR;
                        }
                        proposed[axis] = value;
                    }
                    double dx = proposed[0] - original[base];
                    double dy = proposed[1] - original[base + 1U];
                    double dz = proposed[2] - original[base + 2U];
                    const double displacement_norm =
                        std::sqrt(dx * dx + dy * dy + dz * dz);
                    if (!std::isfinite(displacement_norm)) {
                        return BG_STATUS_NUMERICAL_ERROR;
                    }
                    if (displacement_norm > request->max_displacement_angstrom) {
                        if (displacement_norm <= 0.0) {
                            dx = 0.0;
                            dy = 0.0;
                            dz = 0.0;
                        } else {
                            const double scale =
                                request->max_displacement_angstrom /
                                displacement_norm;
                            dx *= scale;
                            dy *= scale;
                            dz *= scale;
                        }
                    }
                    const double next_values[3] = {
                        original[base] + dx,
                        original[base + 1U] + dy,
                        original[base + 2U] + dz,
                    };
                    for (std::size_t axis = 0; axis < 3U; ++axis) {
                        if (!valid_coordinate(next_values[axis])) {
                            return BG_STATUS_NUMERICAL_ERROR;
                        }
                        const double difference =
                            next_values[axis] - current[base + axis];
                        if (std::abs(difference) > kNoChangeTolerance) {
                            changed = true;
                        }
                        current[base + axis] = next_values[axis];
                    }
                }
                last_step_size = step_size;
                final_gradient_norm = step_size * initial_gradient_norm;
                iterations = static_cast<uint64_t>(iteration) + UINT64_C(1);
                if (!changed) {
                    converged = true;
                    break;
                }
            }
            if (iterations == request->max_iterations && !converged) {
                const double final_gradient_norm_check =
                    vector_norm(gradient);
                if (!std::isfinite(final_gradient_norm_check)) {
                    return BG_STATUS_NUMERICAL_ERROR;
                }
            }
            // A projected coordinate update that reaches the maximum
            // displacement for every moving atom cannot make further progress.
            if (!converged) {
                bool at_bound = true;
                for (std::size_t atom = 0; atom < atom_count; ++atom) {
                    const std::size_t base = atom * 3U;
                    const double dx = current[base] - original[base];
                    const double dy =
                        current[base + 1U] - original[base + 1U];
                    const double dz =
                        current[base + 2U] - original[base + 2U];
                    const double atom_displacement =
                        std::sqrt(dx * dx + dy * dy + dz * dz);
                    if (atom_displacement + 1.0e-12 <
                        request->max_displacement_angstrom) {
                        at_bound = false;
                        break;
                    }
                }
                if (at_bound) {
                    converged = true;
                }
            }
        }
        const double final_coordinate_norm = vector_norm(current);
        if (!std::isfinite(final_coordinate_norm)) {
            return BG_STATUS_NUMERICAL_ERROR;
        }
        double max_atom_displacement = 0.0;
        for (std::size_t atom = 0; atom < atom_count; ++atom) {
            const std::size_t base = atom * 3U;
            const double dx = current[base] - original[base];
            const double dy = current[base + 1U] - original[base + 1U];
            const double dz = current[base + 2U] - original[base + 2U];
            const double displacement = std::sqrt(dx * dx + dy * dy + dz * dz);
            if (!std::isfinite(displacement)) {
                return BG_STATUS_NUMERICAL_ERROR;
            }
            if (displacement > max_atom_displacement) {
                max_atom_displacement = displacement;
            }
        }
        for (std::size_t index = 0; index < component_count; ++index) {
            request->out_coordinates[index] = current[index];
        }
        result->initial_coordinate_norm = initial_coordinate_norm;
        result->final_coordinate_norm = final_coordinate_norm;
        result->initial_gradient_norm = initial_gradient_norm;
        result->final_gradient_norm = final_gradient_norm;
        result->max_atom_displacement_angstrom = max_atom_displacement;
        result->last_step_size = last_step_size;
        result->iterations = iterations;
        result->converged = converged ? UINT32_C(1) : UINT32_C(0);
        return BG_STATUS_OK;
    } catch (const std::bad_alloc &) {
        return BG_STATUS_OUT_OF_MEMORY;
    } catch (...) {
        return BG_STATUS_INTERNAL_ERROR;
    }
}

}  // namespace

extern "C" BG_API uint32_t BG_CALL bg_post_relax_abi_version(void) BG_NOEXCEPT {
    return kAbiVersion;
}

extern "C" BG_API uint32_t BG_CALL
bg_post_relax_abi_version_major(void) BG_NOEXCEPT {
    return BG_POST_RELAX_ABI_VERSION_MAJOR;
}

extern "C" BG_API uint32_t BG_CALL
bg_post_relax_abi_version_minor(void) BG_NOEXCEPT {
    return BG_POST_RELAX_ABI_VERSION_MINOR;
}

extern "C" BG_API const char *BG_CALL
bg_post_relax_abi_version_string(void) BG_NOEXCEPT {
    return "betelgeuze.native.dynamics.post_relax/1.0.0";
}

extern "C" BG_API bg_status BG_CALL bg_post_relax_step_request_v1_init(
    bg_post_relax_step_request_v1 *request,
    size_t caller_struct_size,
    uint32_t caller_abi_version) BG_NOEXCEPT {
    if (request == nullptr ||
        caller_struct_size != sizeof(bg_post_relax_step_request_v1)) {
        return BG_STATUS_INVALID_ARGUMENT;
    }
    if (caller_abi_version != kAbiVersion) {
        return BG_STATUS_ABI_MISMATCH;
    }
    std::memset(request, 0, sizeof(*request));
    request->struct_size = static_cast<uint32_t>(sizeof(*request));
    request->abi_version = kAbiVersion;
    request->max_iterations = UINT32_C(1);
    return BG_STATUS_OK;
}

extern "C" BG_API bg_status BG_CALL bg_post_relax_step_result_v1_init(
    bg_post_relax_step_result_v1 *result,
    size_t caller_struct_size,
    uint32_t caller_abi_version) BG_NOEXCEPT {
    if (result == nullptr ||
        caller_struct_size != sizeof(bg_post_relax_step_result_v1)) {
        return BG_STATUS_INVALID_ARGUMENT;
    }
    if (caller_abi_version != kAbiVersion) {
        return BG_STATUS_ABI_MISMATCH;
    }
    std::memset(result, 0, sizeof(*result));
    result->struct_size = static_cast<uint32_t>(sizeof(*result));
    result->abi_version = kAbiVersion;
    return BG_STATUS_OK;
}

extern "C" BG_API bg_status BG_CALL bg_post_relax_damped_step_v1(
    const bg_post_relax_step_request_v1 *request,
    bg_post_relax_step_result_v1 *result) BG_NOEXCEPT {
    const bg_status request_status = validate_request_header(request);
    if (request_status != BG_STATUS_OK) {
        return request_status;
    }
    const bg_status result_status = validate_result_header(result);
    if (result_status != BG_STATUS_OK) {
        return result_status;
    }
    return damped_step_impl(request, result);
}
