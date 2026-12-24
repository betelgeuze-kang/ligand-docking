#ifndef BETELGEUZE_NATIVE_DYNAMICS_POST_RELAX_H
#define BETELGEUZE_NATIVE_DYNAMICS_POST_RELAX_H

/*
 * Bounded deterministic post-docking damped-step / max-displacement C ABI.
 *
 * The helper is a small, allocation-free-at-the-ABI-boundary companion for
 * the optional Python post-relaxation path.  It uses binary64 scalars only,
 * performs explicit finiteness checks, and is deterministic for a given input
 * buffer.  For each iteration k (zero based) it proposes
 *
 *     displacement_atom = - (step_size / (1 + k)) * gradient_atom
 *
 * relative to the original coordinates, projects each atom's cumulative
 * displacement vector onto the Euclidean ball of radius
 * max_displacement_angstrom, and commits the projected coordinates.  The
 * supplied gradient is held constant (no objective callback is evaluated), so
 * final_gradient_norm is the norm of the damped gradient direction used by the
 * final iteration.  Passing max_iterations=1 performs one bounded projected
 * damped step and is the mode used by the Python ctypes bridge.
 * Output coordinates are staged internally before being copied out, so the
 * out_coordinates buffer may safely alias the input coordinate/gradient
 * buffers.
 */

#include "../../../include/betelgeuze/engine.h"

#if defined(__cplusplus)
extern "C" {
#endif

#define BG_POST_RELAX_ABI_VERSION UINT32_C(1)
#define BG_POST_RELAX_ABI_VERSION_MAJOR UINT32_C(1)
#define BG_POST_RELAX_ABI_VERSION_MINOR UINT32_C(0)
#define BG_POST_RELAX_MAX_ATOMS UINT64_C(4096)
#define BG_POST_RELAX_MAX_ITERATIONS UINT32_C(4096)

typedef struct bg_post_relax_step_request_v1 {
    uint32_t struct_size;
    uint32_t abi_version;
    const double *coordinates;
    const double *gradient;
    double *out_coordinates;
    uint64_t atom_count;
    double step_size;
    double max_displacement_angstrom;
    double gradient_tolerance;
    uint32_t max_iterations;
    uint32_t reserved0;
    uint64_t reserved[2];
} bg_post_relax_step_request_v1;

typedef struct bg_post_relax_step_result_v1 {
    uint32_t struct_size;
    uint32_t abi_version;
    double initial_coordinate_norm;
    double final_coordinate_norm;
    double initial_gradient_norm;
    double final_gradient_norm;
    double max_atom_displacement_angstrom;
    double last_step_size;
    uint64_t iterations;
    uint32_t converged;
    uint32_t reserved0;
    uint64_t reserved[2];
} bg_post_relax_step_result_v1;

BG_API uint32_t BG_CALL bg_post_relax_abi_version(void) BG_NOEXCEPT;
BG_API uint32_t BG_CALL bg_post_relax_abi_version_major(void) BG_NOEXCEPT;
BG_API uint32_t BG_CALL bg_post_relax_abi_version_minor(void) BG_NOEXCEPT;
BG_API const char *BG_CALL bg_post_relax_abi_version_string(void) BG_NOEXCEPT;

BG_API bg_status BG_CALL bg_post_relax_step_request_v1_init(
    bg_post_relax_step_request_v1 *request,
    size_t caller_struct_size,
    uint32_t caller_abi_version) BG_NOEXCEPT;
BG_API bg_status BG_CALL bg_post_relax_step_result_v1_init(
    bg_post_relax_step_result_v1 *result,
    size_t caller_struct_size,
    uint32_t caller_abi_version) BG_NOEXCEPT;

BG_API bg_status BG_CALL bg_post_relax_damped_step_v1(
    const bg_post_relax_step_request_v1 *request,
    bg_post_relax_step_result_v1 *result) BG_NOEXCEPT;

#if defined(__cplusplus)
} /* extern "C" */
#endif

#endif /* BETELGEUZE_NATIVE_DYNAMICS_POST_RELAX_H */
