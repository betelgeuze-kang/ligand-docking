#include <hip/hip_runtime.h>

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <limits>
#include <memory>
#include <new>
#include <type_traits>

#if !defined(BG_SCORER_V2_AFFINITY_CREATE) || \
    !defined(BG_SCORER_V2_AFFINITY_DESTROY) || \
    !defined(BG_SCORER_V2_AFFINITY_SCORE_BATCH) || \
    !defined(BG_SCORER_V2_AFFINITY_PROBE_AVAILABLE) || \
    !defined(BG_SCORER_V2_AFFINITY_LANE) || \
    !defined(BG_SCORER_V2_AFFINITY_FAST_BATCH)
#  error "native HIP scorer_v2 affinity-grid provider identity is not configured"
#endif

namespace {

constexpr size_t kAffinityV2TermCount =
    static_cast<size_t>(BG_HIP_SCORER_V2_AFFINITY_GRID_TERM_COUNT);
constexpr size_t kAffinityV2MaxBatch =
    static_cast<size_t>(BG_HIP_SCORER_V2_AFFINITY_GRID_MAX_BATCH);
constexpr size_t kAffinityV2MaxLigandAtoms =
    static_cast<size_t>(BG_HIP_SCORER_V2_AFFINITY_GRID_MAX_LIGAND_ATOMS);
constexpr size_t kAffinityV2MaxReceptorAtoms =
    static_cast<size_t>(BG_HIP_SCORER_V2_AFFINITY_GRID_MAX_RECEPTOR_ATOMS);
constexpr size_t kAffinityV2MaxInternalPairs =
    static_cast<size_t>(BG_HIP_SCORER_V2_AFFINITY_GRID_MAX_INTERNAL_PAIRS);
constexpr double kAffinityV2MaxCoordinate = 100000.0;
constexpr double kAffinityV2RadiusSafeEps = 1.0e-12;
constexpr double kAffinityV2CoulombDiv4 = 332.0637 / 4.0;
constexpr int32_t kAffinityV2RowOk = 0;
constexpr int32_t kAffinityV2RowNonFinite = 1;

void affinity_v2_clear_error(char *message, size_t capacity) noexcept {
    if (message != nullptr && capacity > 0) {
        message[0] = '\0';
    }
}

int32_t affinity_v2_fail(
    int32_t status,
    char *message,
    size_t capacity,
    const char *detail) noexcept {
    if (message != nullptr && capacity > 0) {
        std::snprintf(message, capacity, "%s", detail == nullptr ? "" : detail);
        message[capacity - 1] = '\0';
    }
    return status;
}

int32_t affinity_v2_fail_hip(
    hipError_t error,
    char *message,
    size_t capacity,
    const char *operation) noexcept {
    const int32_t status = error == hipErrorOutOfMemory
                               ? BG_STATUS_OUT_OF_MEMORY
                               : BG_STATUS_BACKEND_ERROR;
    if (message != nullptr && capacity > 0) {
        std::snprintf(
            message,
            capacity,
            "%s %s failed: %s",
            BG_SCORER_V2_AFFINITY_LANE,
            operation,
            hipGetErrorString(error));
        message[capacity - 1] = '\0';
    }
    return status;
}

template <typename Descriptor>
bool affinity_v2_valid_header(const Descriptor &descriptor) noexcept {
    return descriptor.struct_size == sizeof(Descriptor) &&
           descriptor.abi_version ==
               BG_HIP_SCORER_V2_AFFINITY_GRID_PROVIDER_ABI_VERSION;
}

template <size_t Count>
bool affinity_v2_reserved_zero(const uint64_t (&values)[Count]) noexcept {
    for (uint64_t value : values) {
        if (value != UINT64_C(0)) {
            return false;
        }
    }
    return true;
}

bool affinity_v2_finite_array(
    const double *values,
    size_t count,
    double maximum_abs) noexcept {
    if (count == 0) {
        return true;
    }
    if (values == nullptr) {
        return false;
    }
    for (size_t index = 0; index < count; ++index) {
        const double value = values[index];
        if (!std::isfinite(value) || std::abs(value) > maximum_abs) {
            return false;
        }
    }
    return true;
}

template <typename T>
bool affinity_v2_pointer_valid(const T *pointer, size_t count) noexcept {
    return count == 0 || pointer != nullptr;
}

template <typename T>
class AffinityV2DeviceBuffer final {
public:
    AffinityV2DeviceBuffer() = default;
    AffinityV2DeviceBuffer(const AffinityV2DeviceBuffer &) = delete;
    AffinityV2DeviceBuffer &operator=(const AffinityV2DeviceBuffer &) = delete;

    ~AffinityV2DeviceBuffer() {
        if (pointer_ != nullptr) {
            static_cast<void>(hipFree(pointer_));
        }
    }

    hipError_t copy_from(const T *source, size_t count) noexcept {
        if (count == 0) {
            return hipSuccess;
        }
        if (source == nullptr ||
            count > std::numeric_limits<size_t>::max() / sizeof(T)) {
            return hipErrorInvalidValue;
        }
        const size_t bytes = count * sizeof(T);
        hipError_t status =
            hipMalloc(reinterpret_cast<void **>(&pointer_), bytes);
        if (status != hipSuccess) {
            return status;
        }
        status = hipMemcpy(pointer_, source, bytes, hipMemcpyHostToDevice);
        return status;
    }

    hipError_t allocate(size_t count) noexcept {
        if (count == 0) {
            return hipSuccess;
        }
        if (count > std::numeric_limits<size_t>::max() / sizeof(T)) {
            return hipErrorInvalidValue;
        }
        return hipMalloc(
            reinterpret_cast<void **>(&pointer_), count * sizeof(T));
    }

    hipError_t copy_to(T *destination, size_t count) const noexcept {
        if (count == 0) {
            return hipSuccess;
        }
        if (destination == nullptr || pointer_ == nullptr ||
            count > std::numeric_limits<size_t>::max() / sizeof(T)) {
            return hipErrorInvalidValue;
        }
        return hipMemcpy(
            destination, pointer_, count * sizeof(T), hipMemcpyDeviceToHost);
    }

    T *get() noexcept { return pointer_; }
    const T *get() const noexcept { return pointer_; }

private:
    T *pointer_ = nullptr;
};

class AffinityV2DeviceGuard final {
public:
    AffinityV2DeviceGuard() noexcept {
        if (hipGetDevice(&previous_) == hipSuccess) {
            has_previous_ = true;
        }
    }
    AffinityV2DeviceGuard(const AffinityV2DeviceGuard &) = delete;
    AffinityV2DeviceGuard &operator=(const AffinityV2DeviceGuard &) = delete;

    ~AffinityV2DeviceGuard() {
        if (has_previous_) {
            static_cast<void>(hipSetDevice(previous_));
        }
    }

private:
    int previous_ = 0;
    bool has_previous_ = false;
};

struct AffinityV2DeviceContext final {
    size_t receptor_atom_count;
    const double *receptor_x;
    const double *receptor_y;
    const double *receptor_z;
    const double *receptor_radius;
    const double *receptor_vdw;
    const double *receptor_charge;
    const uint8_t *receptor_hydrophobic;
    const uint8_t *receptor_donor;
    const uint8_t *receptor_acceptor;
    const uint8_t *receptor_metal;
    double box_center[3];
    double box_half[3];
    double grid_spacing;
    double grid_margin;
    double r_on;
    double r_cut;
    double w_g1;
    double w_g2;
    double w_rep;
    double w_hyd;
    double w_hb;
    double w_elec;
    double w_box;
    double w_core;
    double core_vdw_ratio;
    double soft_rep_scale;
};

struct AffinityV2State final {
    int32_t device_ordinal = 0;
    AffinityV2DeviceContext device{};
    AffinityV2DeviceBuffer<double> receptor_x;
    AffinityV2DeviceBuffer<double> receptor_y;
    AffinityV2DeviceBuffer<double> receptor_z;
    AffinityV2DeviceBuffer<double> receptor_radius;
    AffinityV2DeviceBuffer<double> receptor_vdw;
    AffinityV2DeviceBuffer<double> receptor_charge;
    AffinityV2DeviceBuffer<uint8_t> receptor_hydrophobic;
    AffinityV2DeviceBuffer<uint8_t> receptor_donor;
    AffinityV2DeviceBuffer<uint8_t> receptor_acceptor;
    AffinityV2DeviceBuffer<uint8_t> receptor_metal;
};

__device__ double affinity_v2_switch(
    double r,
    double r_on,
    double r_cut) noexcept {
    if (r <= r_on) {
        return 1.0;
    }
    if (r >= r_cut) {
        return 0.0;
    }
    const double span = r_cut - r_on;
    const double t = (r - r_on) / span;
    return 1.0 - t * t * (3.0 - 2.0 * t);
}

__device__ double affinity_v2_smooth_down(
    double d,
    double lo,
    double hi) noexcept {
    if (d <= lo) {
        return 1.0;
    }
    if (d >= hi) {
        return 0.0;
    }
    const double u = (d - lo) / (hi - lo);
    return 1.0 - u * u * (3.0 - 2.0 * u);
}

__device__ double affinity_v2_base_pair(
    double d,
    bool is_hyd,
    bool is_hb,
    const AffinityV2DeviceContext &context) noexcept {
    const double g1 = exp(-4.0 * d * d);
    const double z2 = (d - 3.0) * 0.5;
    const double g2 = exp(-z2 * z2);
    const double rep = d < 0.0 ? d * d : 0.0;
    const double hyd = is_hyd ? affinity_v2_smooth_down(d, 0.5, 1.5) : 0.0;
    const double hb = is_hb ? affinity_v2_smooth_down(d, -0.7, 0.0) : 0.0;
    return context.w_g1 * g1 + context.w_g2 * g2 + context.w_rep * rep +
           context.w_hyd * hyd + context.w_hb * hb;
}

__device__ void affinity_v2_score_one(
    size_t query_index,
    const AffinityV2DeviceContext &context,
    const size_t *query_offsets,
    const double *qx,
    const double *qy,
    const double *qz,
    const double *qradius,
    const double *qvdw,
    const double *qcharge,
    const uint8_t *qhydrophobic,
    const uint8_t *qdonor,
    const uint8_t *qacceptor,
    const size_t *pair_offsets,
    const size_t *pair_i,
    const size_t *pair_j,
    const size_t *rep_pair_offsets,
    const size_t *rep_pair_i,
    const size_t *rep_pair_j,
    const double *rep_pair_r_core,
    bg_hip_scorer_v2_affinity_grid_row_v1 *rows) noexcept {
    const size_t begin = query_offsets[query_index];
    const size_t end = query_offsets[query_index + 1];
    double terms[kAffinityV2TermCount] = {0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0};
    const size_t receptor_count = context.receptor_atom_count;

    // Canonical binary64 receptor-ligand accumulation order.
    for (size_t li = begin; li < end; ++li) {
        const double lx = qx[li];
        const double ly = qy[li];
        const double lz = qz[li];
        const double lr = qradius[li];
        const double lvdw = qvdw[li];
        const bool lhyd = qhydrophobic[li] != UINT8_C(0);
        const bool ldon = qdonor[li] != UINT8_C(0);
        const bool lacc = qacceptor[li] != UINT8_C(0);
        for (size_t ri = 0; ri < receptor_count; ++ri) {
            const double dx = lx - context.receptor_x[ri];
            const double dy = ly - context.receptor_y[ri];
            const double dz = lz - context.receptor_z[ri];
            const double r2 = dx * dx + dy * dy + dz * dz;
            if (r2 >= context.r_cut * context.r_cut) {
                continue;
            }
            const double r = sqrt(r2);
            const double d = r - (lr + context.receptor_radius[ri]);
            const double s = affinity_v2_switch(r, context.r_on, context.r_cut);
            const bool rhyd = context.receptor_hydrophobic[ri] != UINT8_C(0);
            const bool rdon = context.receptor_donor[ri] != UINT8_C(0);
            const bool racc = context.receptor_acceptor[ri] != UINT8_C(0);
            const bool rmetal = context.receptor_metal[ri] != UINT8_C(0);
            const bool is_hyd = lhyd && rhyd;
            const bool is_metal_hb = lacc && rmetal;
            const bool is_l_don_r_acc = ldon && racc;
            const bool is_r_don_l_acc = lacc && rdon && !rmetal;
            const bool is_hb = is_metal_hb || is_l_don_r_acc || is_r_don_l_acc;
            const double g1 = exp(-4.0 * d * d);
            const double z2 = (d - 3.0) * 0.5;
            const double g2 = exp(-z2 * z2);
            double rep = d < 0.0 ? d * d : 0.0;
            double core = 0.0;
            if (!rmetal && context.w_core > 0.0) {
                const double r_core =
                    context.core_vdw_ratio *
                    (lvdw + context.receptor_vdw[ri]);
                if (r < r_core) {
                    const double pen = r_core - r;
                    core = context.w_core * pen * pen;
                }
            }
            const double hyd = is_hyd
                                   ? affinity_v2_smooth_down(d, 0.5, 1.5)
                                   : 0.0;
            const double hb =
                is_hb ? affinity_v2_smooth_down(d, -0.7, 0.0) : 0.0;
            terms[0] += s * (context.w_g1 * g1);
            terms[1] += s * (context.w_g2 * g2);
            terms[2] += s * (context.w_rep * rep + core);
            terms[3] += s * (context.w_hyd * hyd);
            terms[4] += s * (context.w_hb * hb);
        }
    }

    // Electrostatic proximity ladder (disabled unless w_elec != 0).
    if (context.w_elec != 0.0) {
        for (size_t li = begin; li < end; ++li) {
            const double ql = qcharge[li];
            if (ql == 0.0) {
                continue;
            }
            for (size_t ri = 0; ri < receptor_count; ++ri) {
                const double qr = context.receptor_charge[ri];
                if (qr == 0.0) {
                    continue;
                }
                const double dx = qx[li] - context.receptor_x[ri];
                const double dy = qy[li] - context.receptor_y[ri];
                const double dz = qz[li] - context.receptor_z[ri];
                const double r2 = dx * dx + dy * dy + dz * dz;
                if (r2 >= context.r_cut * context.r_cut) {
                    continue;
                }
                const double r = sqrt(r2);
                const double s = affinity_v2_switch(r, context.r_on, context.r_cut);
                const double qprod =
                    context.w_elec * kAffinityV2CoulombDiv4 * ql * qr;
                terms[5] += s * (qprod / (r2 + 1.0));
            }
        }
    }

    // Intra-ligand heavy-atom pairs (canonical flattened internal pair list).
    const size_t pair_begin = pair_offsets[query_index];
    const size_t pair_end = pair_offsets[query_index + 1];
    for (size_t pi = pair_begin; pi < pair_end; ++pi) {
        const size_t li = begin + pair_i[pi];
        const size_t lj = begin + pair_j[pi];
        const double dx = qx[li] - qx[lj];
        const double dy = qy[li] - qy[lj];
        const double dz = qz[li] - qz[lj];
        const double r2 = dx * dx + dy * dy + dz * dz;
        if (r2 >= context.r_cut * context.r_cut) {
            continue;
        }
        const double r = sqrt(r2);
        const double d = r - (qradius[li] + qradius[lj]);
        const double s = affinity_v2_switch(r, context.r_on, context.r_cut);
        const bool i_hyd = qhydrophobic[li] != UINT8_C(0);
        const bool j_hyd = qhydrophobic[lj] != UINT8_C(0);
        const bool i_don = qdonor[li] != UINT8_C(0);
        const bool j_don = qdonor[lj] != UINT8_C(0);
        const bool i_acc = qacceptor[li] != UINT8_C(0);
        const bool j_acc = qacceptor[lj] != UINT8_C(0);
        const bool is_hyd = i_hyd && j_hyd;
        const bool is_hb = (i_don && j_acc) || (i_acc && j_don);
        double f_tot = affinity_v2_base_pair(d, is_hyd, is_hb, context);
        if (context.w_core > 0.0) {
            const double r_core =
                context.core_vdw_ratio * (qvdw[li] + qvdw[lj]);
            if (r < r_core) {
                const double pen = r_core - r;
                f_tot += context.w_core * pen * pen;
            }
        }
        terms[6] += s * f_tot;
    }

    // Pure-repulsive Pauli core guard pairs (no switch factor).
    const size_t rep_begin = rep_pair_offsets[query_index];
    const size_t rep_end = rep_pair_offsets[query_index + 1];
    if (context.w_core > 0.0) {
        for (size_t pi = rep_begin; pi < rep_end; ++pi) {
            const size_t li = begin + rep_pair_i[pi];
            const size_t lj = begin + rep_pair_j[pi];
            const double r_core = rep_pair_r_core[pi];
            const double dx = qx[li] - qx[lj];
            const double dy = qy[li] - qy[lj];
            const double dz = qz[li] - qz[lj];
            const double r2 = dx * dx + dy * dy + dz * dz;
            if (r2 >= r_core * r_core) {
                continue;
            }
            const double r = sqrt(r2);
            const double pen = r_core - r;
            terms[6] += context.w_core * pen * pen;
        }
    }

    // Zero-inside soft pocket box wall.
    if (context.w_box != 0.0) {
        for (size_t li = begin; li < end; ++li) {
            const double point[3] = {qx[li], qy[li], qz[li]};
            for (size_t axis = 0; axis < 3; ++axis) {
                const double delta = point[axis] - context.box_center[axis];
                const double excess =
                    fabs(delta) - context.box_half[axis];
                if (excess > 0.0) {
                    terms[7] += context.w_box * excess * excess;
                }
            }
        }
    }

    double total = 0.0;
    for (size_t term = 0; term < kAffinityV2TermCount; ++term) {
        total += terms[term];
    }
    bg_hip_scorer_v2_affinity_grid_row_v1 &row = rows[query_index];
    row.struct_size = static_cast<uint32_t>(sizeof(row));
    row.abi_version = BG_HIP_SCORER_V2_AFFINITY_GRID_PROVIDER_ABI_VERSION;
    row.status = 0;
    row.reserved0 = 0;
    row.total_score = total;
    for (size_t term = 0; term < kAffinityV2TermCount; ++term) {
        row.score_terms[term] = terms[term];
    }
    row.grid_interaction_energy = terms[0] + terms[1] + terms[2] +
                                  terms[3] + terms[4] + terms[5];
    row.grid_box_energy = terms[7];
    for (size_t slot = 0; slot < 4; ++slot) {
        row.reserved[slot] = UINT64_C(0);
    }
    if (!(total >= -1.0e308 && total <= 1.0e308)) {
        row.status = kAffinityV2RowNonFinite;
        row.total_score = 0.0;
    }
}

__global__ void affinity_v2_affinity_grid_kernel(
    AffinityV2DeviceContext context,
    size_t query_count,
    const size_t *query_offsets,
    const double *qx,
    const double *qy,
    const double *qz,
    const double *qradius,
    const double *qvdw,
    const double *qcharge,
    const uint8_t *qhydrophobic,
    const uint8_t *qdonor,
    const uint8_t *qacceptor,
    const size_t *pair_offsets,
    const size_t *pair_i,
    const size_t *pair_j,
    const size_t *rep_pair_offsets,
    const size_t *rep_pair_i,
    const size_t *rep_pair_j,
    const double *rep_pair_r_core,
    bg_hip_scorer_v2_affinity_grid_row_v1 *rows) {
#if BG_SCORER_V2_AFFINITY_FAST_BATCH
    const size_t query_index =
        static_cast<size_t>(blockIdx.x) * static_cast<size_t>(blockDim.x) +
        static_cast<size_t>(threadIdx.x);
#else
    const size_t query_index = static_cast<size_t>(blockIdx.x);
#endif
    if (query_index >= query_count) {
        return;
    }
    affinity_v2_score_one(
        query_index,
        context,
        query_offsets,
        qx,
        qy,
        qz,
        qradius,
        qvdw,
        qcharge,
        qhydrophobic,
        qdonor,
        qacceptor,
        pair_offsets,
        pair_i,
        pair_j,
        rep_pair_offsets,
        rep_pair_i,
        rep_pair_j,
        rep_pair_r_core,
        rows);
}

bool affinity_v2_architecture_qualified(const char *observed) noexcept {
    if (observed == nullptr || observed[0] == '\0') {
        return false;
    }
#if defined(BG_HIP_SAFE_QUALIFIED_ARCHITECTURES)
    size_t observed_length = 0;
    while (observed[observed_length] != '\0' &&
           observed[observed_length] != ':') {
        ++observed_length;
    }
    const char *qualified = BG_HIP_SAFE_QUALIFIED_ARCHITECTURES;
    while (*qualified != '\0') {
        const char *token_begin = qualified;
        while (*qualified != '\0' && *qualified != ',') {
            ++qualified;
        }
        const size_t token_length =
            static_cast<size_t>(qualified - token_begin);
        if (token_length == observed_length &&
            std::strncmp(token_begin, observed, observed_length) == 0) {
            return true;
        }
        if (*qualified == ',') {
            ++qualified;
        }
    }
    return false;
#else
    return true;
#endif
}

}  // namespace

extern "C" int32_t BG_SCORER_V2_AFFINITY_PROBE_AVAILABLE(
    int32_t device_ordinal,
    uint8_t *out_available,
    char *error_message,
    size_t error_capacity) {
    affinity_v2_clear_error(error_message, error_capacity);
    if (out_available == nullptr || device_ordinal < 0) {
        return affinity_v2_fail(
            BG_STATUS_INVALID_ARGUMENT,
            error_message,
            error_capacity,
            "scorer_v2 affinity-grid availability arguments are invalid");
    }
    *out_available = UINT8_C(0);
    int runtime_version = 0;
    const hipError_t version_status = hipRuntimeGetVersion(&runtime_version);
    if (version_status != hipSuccess) {
        return affinity_v2_fail_hip(
            version_status,
            error_message,
            error_capacity,
            "runtime version query");
    }
    if (runtime_version != HIP_VERSION) {
        return BG_STATUS_OK;
    }
    int device_count = 0;
    const hipError_t count_status = hipGetDeviceCount(&device_count);
    if (count_status == hipErrorNoDevice) {
        static_cast<void>(hipGetLastError());
        return BG_STATUS_OK;
    }
    if (count_status != hipSuccess) {
        return affinity_v2_fail_hip(
            count_status, error_message, error_capacity, "device enumeration");
    }
    if (device_ordinal >= device_count) {
        return BG_STATUS_OK;
    }
    hipDeviceProp_t properties{};
    const hipError_t property_status =
        hipGetDeviceProperties(&properties, device_ordinal);
    if (property_status != hipSuccess) {
        return affinity_v2_fail_hip(
            property_status, error_message, error_capacity, "device query");
    }
    if (properties.totalGlobalMem == 0 ||
        !affinity_v2_architecture_qualified(properties.gcnArchName)) {
        return BG_STATUS_OK;
    }
    *out_available = UINT8_C(1);
    return BG_STATUS_OK;
}

extern "C" int32_t BG_SCORER_V2_AFFINITY_CREATE(
    int32_t device_ordinal,
    const bg_hip_scorer_v2_affinity_grid_context_v1 *context,
    void **out_state,
    char *error_message,
    size_t error_capacity) {
    affinity_v2_clear_error(error_message, error_capacity);
    if (out_state != nullptr) {
        *out_state = nullptr;
    }
    if (out_state == nullptr || context == nullptr) {
        return affinity_v2_fail(
            BG_STATUS_INVALID_ARGUMENT,
            error_message,
            error_capacity,
            "scorer_v2 affinity-grid create inputs must not be null");
    }
    if (!affinity_v2_valid_header(*context) ||
        !affinity_v2_reserved_zero(context->reserved) ||
        context->receptor_atom_count == 0 ||
        context->receptor_atom_count > kAffinityV2MaxReceptorAtoms ||
        !affinity_v2_finite_array(
            context->receptor_x, context->receptor_atom_count, kAffinityV2MaxCoordinate) ||
        !affinity_v2_finite_array(
            context->receptor_y, context->receptor_atom_count, kAffinityV2MaxCoordinate) ||
        !affinity_v2_finite_array(
            context->receptor_z, context->receptor_atom_count, kAffinityV2MaxCoordinate) ||
        !affinity_v2_finite_array(
            context->receptor_radius, context->receptor_atom_count, 10.0) ||
        !affinity_v2_finite_array(
            context->receptor_vdw, context->receptor_atom_count, 10.0) ||
        !affinity_v2_finite_array(
            context->receptor_charge, context->receptor_atom_count, 100.0) ||
        !affinity_v2_pointer_valid(
            context->receptor_hydrophobic, context->receptor_atom_count) ||
        !affinity_v2_pointer_valid(
            context->receptor_donor, context->receptor_atom_count) ||
        !affinity_v2_pointer_valid(
            context->receptor_acceptor, context->receptor_atom_count) ||
        !affinity_v2_pointer_valid(
            context->receptor_metal, context->receptor_atom_count) ||
        !std::isfinite(context->box_center[0]) ||
        !std::isfinite(context->box_center[1]) ||
        !std::isfinite(context->box_center[2]) ||
        !std::isfinite(context->box_half[0]) ||
        !std::isfinite(context->box_half[1]) ||
        !std::isfinite(context->box_half[2]) ||
        context->box_half[0] <= 0.0 ||
        context->box_half[1] <= 0.0 ||
        context->box_half[2] <= 0.0 ||
        !std::isfinite(context->r_on) || !std::isfinite(context->r_cut) ||
        !(context->r_on > 0.0 && context->r_on < context->r_cut) ||
        !std::isfinite(context->w_g1) || !std::isfinite(context->w_g2) ||
        !std::isfinite(context->w_rep) || !std::isfinite(context->w_hyd) ||
        !std::isfinite(context->w_hb) || !std::isfinite(context->w_elec) ||
        !std::isfinite(context->w_box) || !std::isfinite(context->w_core) ||
        !std::isfinite(context->core_vdw_ratio) ||
        !std::isfinite(context->soft_rep_scale) ||
        !std::isfinite(context->grid_spacing) ||
        !std::isfinite(context->grid_margin)) {
        return affinity_v2_fail(
            BG_STATUS_INVALID_ARGUMENT,
            error_message,
            error_capacity,
            "scorer_v2 affinity-grid context descriptor is invalid");
    }
    uint8_t available = UINT8_C(0);
    const int32_t probe_status = BG_SCORER_V2_AFFINITY_PROBE_AVAILABLE(
        device_ordinal, &available, error_message, error_capacity);
    if (probe_status != BG_STATUS_OK) {
        return probe_status;
    }
    if (available == UINT8_C(0)) {
        return affinity_v2_fail(
            BG_STATUS_BACKEND_UNAVAILABLE,
            error_message,
            error_capacity,
            "scorer_v2 affinity-grid device ordinal is unavailable");
    }
    AffinityV2DeviceGuard guard;
    const hipError_t select_status = hipSetDevice(device_ordinal);
    if (select_status != hipSuccess) {
        return affinity_v2_fail_hip(
            select_status, error_message, error_capacity, "device selection");
    }
    std::unique_ptr<AffinityV2State> state(new (std::nothrow) AffinityV2State{});
    if (!state) {
        return affinity_v2_fail(
            BG_STATUS_OUT_OF_MEMORY,
            error_message,
            error_capacity,
            "scorer_v2 affinity-grid state allocation failed");
    }
    state->device_ordinal = device_ordinal;
    const size_t count = context->receptor_atom_count;
#define BG_AFFINITY_V2_COPY(field, source)                                  \
    do {                                                                    \
        const hipError_t copy_status = state->field.copy_from((source), count); \
        if (copy_status != hipSuccess) {                                    \
            return affinity_v2_fail_hip(                                    \
                copy_status, error_message, error_capacity, #field " copy"); \
        }                                                                   \
    } while (false)
    BG_AFFINITY_V2_COPY(receptor_x, context->receptor_x);
    BG_AFFINITY_V2_COPY(receptor_y, context->receptor_y);
    BG_AFFINITY_V2_COPY(receptor_z, context->receptor_z);
    BG_AFFINITY_V2_COPY(receptor_radius, context->receptor_radius);
    BG_AFFINITY_V2_COPY(receptor_vdw, context->receptor_vdw);
    BG_AFFINITY_V2_COPY(receptor_charge, context->receptor_charge);
    BG_AFFINITY_V2_COPY(receptor_hydrophobic, context->receptor_hydrophobic);
    BG_AFFINITY_V2_COPY(receptor_donor, context->receptor_donor);
    BG_AFFINITY_V2_COPY(receptor_acceptor, context->receptor_acceptor);
    BG_AFFINITY_V2_COPY(receptor_metal, context->receptor_metal);
#undef BG_AFFINITY_V2_COPY
    state->device.receptor_atom_count = count;
    state->device.receptor_x = state->receptor_x.get();
    state->device.receptor_y = state->receptor_y.get();
    state->device.receptor_z = state->receptor_z.get();
    state->device.receptor_radius = state->receptor_radius.get();
    state->device.receptor_vdw = state->receptor_vdw.get();
    state->device.receptor_charge = state->receptor_charge.get();
    state->device.receptor_hydrophobic = state->receptor_hydrophobic.get();
    state->device.receptor_donor = state->receptor_donor.get();
    state->device.receptor_acceptor = state->receptor_acceptor.get();
    state->device.receptor_metal = state->receptor_metal.get();
    for (size_t axis = 0; axis < 3; ++axis) {
        state->device.box_center[axis] = context->box_center[axis];
        state->device.box_half[axis] = context->box_half[axis];
    }
    state->device.grid_spacing = context->grid_spacing;
    state->device.grid_margin = context->grid_margin;
    state->device.r_on = context->r_on;
    state->device.r_cut = context->r_cut;
    state->device.w_g1 = context->w_g1;
    state->device.w_g2 = context->w_g2;
    state->device.w_rep = context->w_rep;
    state->device.w_hyd = context->w_hyd;
    state->device.w_hb = context->w_hb;
    state->device.w_elec = context->w_elec;
    state->device.w_box = context->w_box;
    state->device.w_core = context->w_core;
    state->device.core_vdw_ratio = context->core_vdw_ratio;
    state->device.soft_rep_scale = context->soft_rep_scale;
    *out_state = state.release();
    return BG_STATUS_OK;
}

extern "C" void BG_SCORER_V2_AFFINITY_DESTROY(void *state_pointer) {
    if (state_pointer == nullptr) {
        return;
    }
    auto *state = static_cast<AffinityV2State *>(state_pointer);
    int previous = 0;
    const bool has_previous = hipGetDevice(&previous) == hipSuccess;
    static_cast<void>(hipSetDevice(state->device_ordinal));
    delete state;
    if (has_previous) {
        static_cast<void>(hipSetDevice(previous));
    }
}

extern "C" int32_t BG_SCORER_V2_AFFINITY_SCORE_BATCH(
    const void *state_pointer,
    const bg_hip_scorer_v2_affinity_grid_batch_v1 *batch,
    bg_hip_scorer_v2_affinity_grid_output_v1 *out_output,
    char *error_message,
    size_t error_capacity) {
    affinity_v2_clear_error(error_message, error_capacity);
    if (state_pointer == nullptr || batch == nullptr || out_output == nullptr) {
        return affinity_v2_fail(
            BG_STATUS_INVALID_ARGUMENT,
            error_message,
            error_capacity,
            "scorer_v2 affinity-grid score_batch inputs must not be null");
    }
    if (!affinity_v2_valid_header(*batch) ||
        !affinity_v2_reserved_zero(batch->reserved) ||
        !affinity_v2_valid_header(*out_output) ||
        !affinity_v2_reserved_zero(out_output->reserved) ||
        batch->query_count == 0 ||
        batch->query_count > kAffinityV2MaxBatch ||
        batch->queries == nullptr ||
        out_output->capacity < batch->query_count ||
        out_output->rows == nullptr) {
        return affinity_v2_fail(
            BG_STATUS_INVALID_ARGUMENT,
            error_message,
            error_capacity,
            "scorer_v2 affinity-grid batch/output descriptors are invalid");
    }
    out_output->evaluated_count = 0;
    const size_t query_count = batch->query_count;
    size_t total_atoms = 0;
    size_t total_pairs = 0;
    size_t total_rep_pairs = 0;
    for (size_t query_index = 0; query_index < query_count; ++query_index) {
        const bg_hip_scorer_v2_affinity_grid_ligand_query_v1 &query =
            batch->queries[query_index];
        if (!affinity_v2_valid_header(query) ||
            !affinity_v2_reserved_zero(query.reserved) ||
            query.atom_count == 0 ||
            query.atom_count > kAffinityV2MaxLigandAtoms ||
            query.internal_pair_count > kAffinityV2MaxInternalPairs ||
            query.internal_rep_only_pair_count > kAffinityV2MaxInternalPairs ||
            !affinity_v2_finite_array(
                query.position_x, query.atom_count, kAffinityV2MaxCoordinate) ||
            !affinity_v2_finite_array(
                query.position_y, query.atom_count, kAffinityV2MaxCoordinate) ||
            !affinity_v2_finite_array(
                query.position_z, query.atom_count, kAffinityV2MaxCoordinate) ||
            !affinity_v2_finite_array(
                query.radius, query.atom_count, 10.0) ||
            !affinity_v2_finite_array(query.vdw, query.atom_count, 10.0) ||
            !affinity_v2_finite_array(query.charge, query.atom_count, 100.0) ||
            !affinity_v2_pointer_valid(query.hydrophobic, query.atom_count) ||
            !affinity_v2_pointer_valid(query.donor, query.atom_count) ||
            !affinity_v2_pointer_valid(query.acceptor, query.atom_count) ||
            !affinity_v2_pointer_valid(
                query.internal_pair_i, query.internal_pair_count) ||
            !affinity_v2_pointer_valid(
                query.internal_pair_j, query.internal_pair_count) ||
            !affinity_v2_pointer_valid(
                query.internal_rep_only_pair_i,
                query.internal_rep_only_pair_count) ||
            !affinity_v2_pointer_valid(
                query.internal_rep_only_pair_j,
                query.internal_rep_only_pair_count) ||
            !affinity_v2_pointer_valid(
                query.internal_rep_only_pair_r_core,
                query.internal_rep_only_pair_count)) {
            return affinity_v2_fail(
                BG_STATUS_INVALID_ARGUMENT,
                error_message,
                error_capacity,
                "scorer_v2 affinity-grid ligand query descriptor is invalid");
        }
        for (size_t p = 0; p < query.internal_pair_count; ++p) {
            if (query.internal_pair_i[p] >= query.atom_count ||
                query.internal_pair_j[p] >= query.atom_count ||
                query.internal_pair_i[p] == query.internal_pair_j[p]) {
                return affinity_v2_fail(
                    BG_STATUS_INVALID_ARGUMENT,
                    error_message,
                    error_capacity,
                    "scorer_v2 affinity-grid ligand internal pair indices are invalid");
            }
        }
        for (size_t p = 0; p < query.internal_rep_only_pair_count; ++p) {
            const double r_core = query.internal_rep_only_pair_r_core[p];
            if (query.internal_rep_only_pair_i[p] >= query.atom_count ||
                query.internal_rep_only_pair_j[p] >= query.atom_count ||
                query.internal_rep_only_pair_i[p] ==
                    query.internal_rep_only_pair_j[p] ||
                !std::isfinite(r_core) || r_core <= 0.0 ||
                r_core > kAffinityV2MaxCoordinate) {
                return affinity_v2_fail(
                    BG_STATUS_INVALID_ARGUMENT,
                    error_message,
                    error_capacity,
                    "scorer_v2 affinity-grid ligand rep-only pair descriptors are invalid");
            }
        }
        if (total_atoms > std::numeric_limits<size_t>::max() - query.atom_count ||
            total_pairs > std::numeric_limits<size_t>::max() - query.internal_pair_count ||
            total_rep_pairs >
                std::numeric_limits<size_t>::max() - query.internal_rep_only_pair_count) {
            return affinity_v2_fail(
                BG_STATUS_CAPACITY_OVERFLOW,
                error_message,
                error_capacity,
                "scorer_v2 affinity-grid batch capacity overflow");
        }
        total_atoms += query.atom_count;
        total_pairs += query.internal_pair_count;
        total_rep_pairs += query.internal_rep_only_pair_count;
    }
    const auto *state = static_cast<const AffinityV2State *>(state_pointer);
    AffinityV2DeviceGuard guard;
    const hipError_t select_status = hipSetDevice(state->device_ordinal);
    if (select_status != hipSuccess) {
        return affinity_v2_fail_hip(
            select_status, error_message, error_capacity, "device selection");
    }

    std::unique_ptr<double[]> host_qx(new (std::nothrow) double[total_atoms]);
    std::unique_ptr<double[]> host_qy(new (std::nothrow) double[total_atoms]);
    std::unique_ptr<double[]> host_qz(new (std::nothrow) double[total_atoms]);
    std::unique_ptr<double[]> host_qradius(new (std::nothrow) double[total_atoms]);
    std::unique_ptr<double[]> host_qvdw(new (std::nothrow) double[total_atoms]);
    std::unique_ptr<double[]> host_qcharge(new (std::nothrow) double[total_atoms]);
    std::unique_ptr<uint8_t[]> host_qhyd(new (std::nothrow) uint8_t[total_atoms]);
    std::unique_ptr<uint8_t[]> host_qdon(new (std::nothrow) uint8_t[total_atoms]);
    std::unique_ptr<uint8_t[]> host_qacc(new (std::nothrow) uint8_t[total_atoms]);
    std::unique_ptr<size_t[]> host_qoffsets(new (std::nothrow) size_t[query_count + 1]);
    std::unique_ptr<size_t[]> host_poffsets(new (std::nothrow) size_t[query_count + 1]);
    std::unique_ptr<size_t[]> host_pi(new (std::nothrow) size_t[total_pairs]);
    std::unique_ptr<size_t[]> host_pj(new (std::nothrow) size_t[total_pairs]);
    std::unique_ptr<size_t[]> host_rpoffsets(new (std::nothrow) size_t[query_count + 1]);
    std::unique_ptr<size_t[]> host_rpi(new (std::nothrow) size_t[total_rep_pairs]);
    std::unique_ptr<size_t[]> host_rpj(new (std::nothrow) size_t[total_rep_pairs]);
    std::unique_ptr<double[]> host_rpr(new (std::nothrow) double[total_rep_pairs]);
    if (!host_qx || !host_qy || !host_qz || !host_qradius || !host_qvdw ||
        !host_qcharge || !host_qhyd || !host_qdon || !host_qacc ||
        !host_qoffsets || !host_poffsets || !host_rpoffsets ||
        (total_pairs > 0 && (!host_pi || !host_pj)) ||
        (total_rep_pairs > 0 && (!host_rpi || !host_rpj || !host_rpr))) {
        return affinity_v2_fail(
            BG_STATUS_OUT_OF_MEMORY,
            error_message,
            error_capacity,
            "scorer_v2 affinity-grid host staging allocation failed");
    }
    size_t atom_cursor = 0;
    size_t pair_cursor = 0;
    size_t rep_pair_cursor = 0;
    host_qoffsets[0] = 0;
    host_poffsets[0] = 0;
    host_rpoffsets[0] = 0;
    for (size_t query_index = 0; query_index < query_count; ++query_index) {
        const bg_hip_scorer_v2_affinity_grid_ligand_query_v1 &query =
            batch->queries[query_index];
        for (size_t atom = 0; atom < query.atom_count; ++atom) {
            host_qx[atom_cursor] = query.position_x[atom];
            host_qy[atom_cursor] = query.position_y[atom];
            host_qz[atom_cursor] = query.position_z[atom];
            host_qradius[atom_cursor] = query.radius[atom];
            host_qvdw[atom_cursor] = query.vdw[atom];
            host_qcharge[atom_cursor] = query.charge[atom];
            host_qhyd[atom_cursor] = query.hydrophobic[atom];
            host_qdon[atom_cursor] = query.donor[atom];
            host_qacc[atom_cursor] = query.acceptor[atom];
            ++atom_cursor;
        }
        host_qoffsets[query_index + 1] = atom_cursor;
        for (size_t pair = 0; pair < query.internal_pair_count; ++pair) {
            host_pi[pair_cursor] = query.internal_pair_i[pair];
            host_pj[pair_cursor] = query.internal_pair_j[pair];
            ++pair_cursor;
        }
        host_poffsets[query_index + 1] = pair_cursor;
        for (size_t pair = 0; pair < query.internal_rep_only_pair_count; ++pair) {
            host_rpi[rep_pair_cursor] = query.internal_rep_only_pair_i[pair];
            host_rpj[rep_pair_cursor] = query.internal_rep_only_pair_j[pair];
            host_rpr[rep_pair_cursor] = query.internal_rep_only_pair_r_core[pair];
            ++rep_pair_cursor;
        }
        host_rpoffsets[query_index + 1] = rep_pair_cursor;
    }

    AffinityV2DeviceBuffer<double> dqx, dqy, dqz, dqradius, dqvdw, dqcharge;
    AffinityV2DeviceBuffer<double> drpr;
    AffinityV2DeviceBuffer<uint8_t> dqhyd, dqdon, dqacc;
    AffinityV2DeviceBuffer<size_t> dqoffsets, dpoffsets, dpi, dpj;
    AffinityV2DeviceBuffer<size_t> drpoffsets, drpi, drpj;
    AffinityV2DeviceBuffer<bg_hip_scorer_v2_affinity_grid_row_v1> drows;
    hipError_t copy_status = dqx.copy_from(host_qx.get(), total_atoms);
    if (copy_status == hipSuccess) copy_status = dqy.copy_from(host_qy.get(), total_atoms);
    if (copy_status == hipSuccess) copy_status = dqz.copy_from(host_qz.get(), total_atoms);
    if (copy_status == hipSuccess) copy_status = dqradius.copy_from(host_qradius.get(), total_atoms);
    if (copy_status == hipSuccess) copy_status = dqvdw.copy_from(host_qvdw.get(), total_atoms);
    if (copy_status == hipSuccess) copy_status = dqcharge.copy_from(host_qcharge.get(), total_atoms);
    if (copy_status == hipSuccess) copy_status = dqhyd.copy_from(host_qhyd.get(), total_atoms);
    if (copy_status == hipSuccess) copy_status = dqdon.copy_from(host_qdon.get(), total_atoms);
    if (copy_status == hipSuccess) copy_status = dqacc.copy_from(host_qacc.get(), total_atoms);
    if (copy_status == hipSuccess) copy_status = dqoffsets.copy_from(host_qoffsets.get(), query_count + 1);
    if (copy_status == hipSuccess) copy_status = dpoffsets.copy_from(host_poffsets.get(), query_count + 1);
    if (copy_status == hipSuccess) copy_status = drpoffsets.copy_from(host_rpoffsets.get(), query_count + 1);
    if (copy_status == hipSuccess && total_pairs > 0) copy_status = dpi.copy_from(host_pi.get(), total_pairs);
    if (copy_status == hipSuccess && total_pairs > 0) copy_status = dpj.copy_from(host_pj.get(), total_pairs);
    if (copy_status == hipSuccess && total_rep_pairs > 0) copy_status = drpi.copy_from(host_rpi.get(), total_rep_pairs);
    if (copy_status == hipSuccess && total_rep_pairs > 0) copy_status = drpj.copy_from(host_rpj.get(), total_rep_pairs);
    if (copy_status == hipSuccess && total_rep_pairs > 0) copy_status = drpr.copy_from(host_rpr.get(), total_rep_pairs);
    if (copy_status == hipSuccess) copy_status = drows.allocate(query_count);
    if (copy_status != hipSuccess) {
        return affinity_v2_fail_hip(
            copy_status, error_message, error_capacity, "input staging");
    }

    const AffinityV2DeviceContext context = state->device;
#if BG_SCORER_V2_AFFINITY_FAST_BATCH
    constexpr unsigned int kFastThreads = 32U;
    const unsigned int blocks = static_cast<unsigned int>(
        (query_count + static_cast<size_t>(kFastThreads) - 1U) /
        static_cast<size_t>(kFastThreads));
    hipLaunchKernelGGL(
        affinity_v2_affinity_grid_kernel,
        dim3(blocks),
        dim3(kFastThreads),
        0,
        0,
        context,
        query_count,
        dqoffsets.get(),
        dqx.get(),
        dqy.get(),
        dqz.get(),
        dqradius.get(),
        dqvdw.get(),
        dqcharge.get(),
        dqhyd.get(),
        dqdon.get(),
        dqacc.get(),
        dpoffsets.get(),
        dpi.get(),
        dpj.get(),
        drpoffsets.get(),
        drpi.get(),
        drpj.get(),
        drpr.get(),
        drows.get());
#else
    hipLaunchKernelGGL(
        affinity_v2_affinity_grid_kernel,
        dim3(static_cast<unsigned int>(query_count)),
        dim3(1),
        0,
        0,
        context,
        query_count,
        dqoffsets.get(),
        dqx.get(),
        dqy.get(),
        dqz.get(),
        dqradius.get(),
        dqvdw.get(),
        dqcharge.get(),
        dqhyd.get(),
        dqdon.get(),
        dqacc.get(),
        dpoffsets.get(),
        dpi.get(),
        dpj.get(),
        drpoffsets.get(),
        drpi.get(),
        drpj.get(),
        drpr.get(),
        drows.get());
#endif
    hipError_t execution_status = hipGetLastError();
    if (execution_status == hipSuccess) {
        execution_status = hipDeviceSynchronize();
    }
    if (execution_status != hipSuccess) {
        return affinity_v2_fail_hip(
            execution_status, error_message, error_capacity, "kernel execution");
    }
    copy_status =
        drows.copy_to(out_output->rows, query_count);
    if (copy_status != hipSuccess) {
        return affinity_v2_fail_hip(
            copy_status, error_message, error_capacity, "output copy");
    }
    out_output->evaluated_count = query_count;
    for (size_t query_index = 0; query_index < query_count; ++query_index) {
        if (out_output->rows[query_index].status != kAffinityV2RowOk) {
            return affinity_v2_fail(
                BG_STATUS_NUMERICAL_ERROR,
                error_message,
                error_capacity,
                "scorer_v2 affinity-grid device row produced a non-finite score");
        }
    }
    return BG_STATUS_OK;
}
