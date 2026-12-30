#include "hip_ils_provider.h"

#include <hip/hip_runtime.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <mutex>
#include <string>
#include <unordered_map>
#include <vector>


struct bg_hip_receptor_grid {
  uint32_t dims[3];
  double origin[3];
  double spacing, inv_spacing, r_on, r_cut;
  double w_g1, w_g2, w_rep, w_hyd, w_hb;
  double soft_rep_scale, core_vdw_ratio, w_core;
  uint32_t n_lt, n_rec;
  float *d_channels;
  uint32_t *d_pauli_offsets;
  double *d_pauli_atoms;
  uint32_t *d_pauli_nbr_offsets;
  float *d_pauli_nbr_atoms;
  uint32_t pauli_dims[3];
  double pauli_origin[3], pauli_inv_cell, pauli_core_ratio, pauli_w_core;
  double pauli_nbr_origin[3], pauli_nbr_inv_cell, pauli_max_rec_vdw;
  uint32_t pauli_nbr_dims[3];
  uint32_t n_pauli_atoms;
  std::vector<uint8_t> host_rec_flags;
  uint64_t grid_bytes;
};

namespace {

constexpr double kPi = 3.14159265358979323846264338327950288;
constexpr double kRadialTableDr = 0.005;
constexpr double kCapStart = 400.0;
constexpr double kCapSpan = 100.0;
constexpr double kOutOfGridWallK = 50.0;
constexpr double kRSafeEps = 1.0e-12;
constexpr double kKBtKcal = 1.2;
constexpr double kBoxWallWeight = 1.0;
constexpr double kPauliCellSize = 3.2;
[[maybe_unused]] constexpr double kPauliNbrCellSize = 1.5;
[[maybe_unused]] constexpr double kPauliNbrRadius = 3.2;
constexpr uint32_t kMaxLocalArchive = BG_HIP_ILS_MAX_LOCAL_ARCHIVE;
constexpr double kLowRotorConcertedProb = 0.25;
constexpr double kLowRotorFineLocalProb = 0.15;
constexpr double kLowRotorConcertedTranslation = 1.2;
constexpr double kLowRotorFineLocalTranslation = 0.5;
constexpr double kLowRotorConcertedMaxAngle = 0.8;
constexpr double kLowRotorFineLocalMaxAngle = 0.35;

struct DeviceFailure {
  uint32_t code;
  char message[240];
};

inline void clear_error(char *message, size_t capacity) noexcept {
  if (message != nullptr && capacity > 0) {
    message[0] = '\0';
  }
}

bg_hip_status fail_status(
    int32_t status,
    char *message,
    size_t capacity,
    const char *detail) noexcept {
  if (message != nullptr && capacity > 0) {
    std::snprintf(message, capacity, "%s", detail == nullptr ? "" : detail);
    message[capacity - 1] = '\0';
  }
  return (bg_hip_status)status;
}

bg_hip_status fail_hip(
    hipError_t error,
    char *message,
    size_t capacity,
    const char *operation) noexcept {
  const int32_t status = error == hipErrorOutOfMemory
                             ? BG_HIP_ERR_OOM
                             : BG_HIP_ERR_HIP;
  if (message != nullptr && capacity > 0) {
    std::snprintf(
        message,
        capacity,
        "hip_ils %s failed: %s",
        operation == nullptr ? "operation" : operation,
        hipGetErrorString(error));
    message[capacity - 1] = '\0';
  }
  return (bg_hip_status)status;
}

// ---------------------------------------------------------------------------
// Device math matching rust_engine_v2/src/torsion_tree.rs and ils_search.rs
// ---------------------------------------------------------------------------
__device__ inline double dot3d(double ax, double ay, double az, double bx, double by, double bz) {
  return ax * bx + ay * by + az * bz;
}

__device__ inline void quat_normalize(const double q[4], double out[4]) {
  const double n = sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]);
  if (n <= 1.0e-15) {
    out[0] = 1.0; out[1] = 0.0; out[2] = 0.0; out[3] = 0.0;
  } else {
    const double inv = 1.0 / n;
    out[0] = q[0] * inv; out[1] = q[1] * inv; out[2] = q[2] * inv; out[3] = q[3] * inv;
  }
}

__device__ inline void quat_mul(const double a[4], const double b[4], double out[4]) {
  out[0] = a[0] * b[0] - a[1] * b[1] - a[2] * b[2] - a[3] * b[3];
  out[1] = a[0] * b[1] + a[1] * b[0] + a[2] * b[3] - a[3] * b[2];
  out[2] = a[0] * b[2] - a[1] * b[3] + a[2] * b[0] + a[3] * b[1];
  out[3] = a[0] * b[3] + a[1] * b[2] - a[2] * b[1] + a[3] * b[0];
}

__device__ inline void quat_exp(const double omega[3], double out[4]) {
  const double theta2 = omega[0] * omega[0] + omega[1] * omega[1] + omega[2] * omega[2];
  if (theta2 < 1.0e-16) {
    const double half2 = 0.25 * theta2;
    const double w = 1.0 - 0.5 * half2;
    const double scale = 0.5 * (1.0 - theta2 / 24.0);
    const double raw[4] = {w, omega[0] * scale, omega[1] * scale, omega[2] * scale};
    quat_normalize(raw, out);
  } else {
    const double theta = sqrt(theta2);
    const double half = 0.5 * theta;
    const double s = sin(half) / theta;
    out[0] = cos(half);
    out[1] = omega[0] * s;
    out[2] = omega[1] * s;
    out[3] = omega[2] * s;
  }
}

__device__ inline void quat_to_mat3(const double q_in[4], double m[9]) {
  double q[4];
  quat_normalize(q_in, q);
  const double w = q[0], x = q[1], y = q[2], z = q[3];
  const double xx = x * x, yy = y * y, zz = z * z;
  const double xy = x * y, xz = x * z, yz = y * z;
  const double wx = w * x, wy = w * y, wz = w * z;
  m[0] = 1.0 - 2.0 * (yy + zz); m[1] = 2.0 * (xy - wz); m[2] = 2.0 * (xz + wy);
  m[3] = 2.0 * (xy + wz); m[4] = 1.0 - 2.0 * (xx + zz); m[5] = 2.0 * (yz - wx);
  m[6] = 2.0 * (xz - wy); m[7] = 2.0 * (yz + wx); m[8] = 1.0 - 2.0 * (xx + yy);
}

__device__ inline void mat3_mul_vec(const double m[9], const double v[3], double out[3]) {
  out[0] = m[0] * v[0] + m[1] * v[1] + m[2] * v[2];
  out[1] = m[3] * v[0] + m[4] * v[1] + m[5] * v[2];
  out[2] = m[6] * v[0] + m[7] * v[1] + m[8] * v[2];
}

__device__ inline void mat3_mul_mat(const double a[9], const double b[9], double out[9]) {
  for (int r = 0; r < 3; ++r) {
    for (int c = 0; c < 3; ++c) {
      out[r * 3 + c] =
          a[r * 3 + 0] * b[0 * 3 + c] +
          a[r * 3 + 1] * b[1 * 3 + c] +
          a[r * 3 + 2] * b[2 * 3 + c];
    }
  }
}

__device__ inline void rodrigues_mat3(const double axis[3], double angle, double m[9]) {
  const double s = sin(angle);
  const double c = cos(angle);
  const double omc = 1.0 - c;
  const double ux = axis[0], uy = axis[1], uz = axis[2];
  m[0] = c + ux * ux * omc;
  m[1] = ux * uy * omc - uz * s;
  m[2] = ux * uz * omc + uy * s;
  m[3] = uy * ux * omc + uz * s;
  m[4] = c + uy * uy * omc;
  m[5] = uy * uz * omc - ux * s;
  m[6] = uz * ux * omc - uy * s;
  m[7] = uz * uy * omc + ux * s;
  m[8] = c + uz * uz * omc;
}

__device__ inline void cross3d(
    double ax, double ay, double az,
    double bx, double by, double bz,
    double out[3]) {
  out[0] = ay * bz - az * by;
  out[1] = az * bx - ax * bz;
  out[2] = ax * by - ay * bx;
}

__device__ inline double switch_and_deriv_f64(double r, double r_on, double r_cut, double &ds) {
  if (r <= r_on) { ds = 0.0; return 1.0; }
  if (r >= r_cut) { ds = 0.0; return 0.0; }
  const double inv_span = 1.0 / (r_cut - r_on);
  const double t = (r - r_on) * inv_span;
  const double s = 1.0 - t * t * (3.0 - 2.0 * t);
  ds = -6.0 * t * (1.0 - t) * inv_span;
  return s;
}

__device__ inline void smoothstep_down_f64(double d, double lo, double hi, double &val, double &dval) {
  if (d <= lo) { val = 1.0; dval = 0.0; return; }
  if (d >= hi) { val = 0.0; dval = 0.0; return; }
  const double inv_span = 1.0 / (hi - lo);
  const double u = (d - lo) * inv_span;
  val = 1.0 - u * u * (3.0 - 2.0 * u);
  dval = -6.0 * u * (1.0 - u) * inv_span;
}

struct PairWeights {
  double w_g1, w_g2, w_rep, w_hyd, w_hb, soft_rep_scale;
};

__device__ inline void pair_base_terms_f64(
    double d, bool is_hyd, bool is_hb,
    const PairWeights &w,
    double &f_tot, double &df_dd) {
  const double g1 = exp(-4.0 * d * d);
  const double dg1 = -8.0 * d * g1;
  const double z2 = (d - 3.0) * 0.5;
  const double g2 = exp(-z2 * z2);
  const double dg2 = -z2 * g2;
  double rep = 0.0, drep = 0.0;
  if (d < 0.0) { rep = d * d; drep = 2.0 * d; }
  double hyd = 0.0, dhyd = 0.0;
  if (is_hyd) { smoothstep_down_f64(d, 0.5, 1.5, hyd, dhyd); }
  double hb = 0.0, dhb = 0.0;
  if (is_hb) { smoothstep_down_f64(d, -0.7, 0.0, hb, dhb); }
  const double e_g1 = w.w_g1 * g1;
  const double e_g2 = w.w_g2 * g2;
  const double e_rep = w.w_rep * rep;
  const double e_hyd = w.w_hyd * hyd;
  const double e_hb = w.w_hb * hb;
  f_tot = e_g1 + e_g2 + e_rep + e_hyd + e_hb;
  df_dd = w.w_g1 * dg1 + w.w_g2 * dg2 + w.w_rep * drep + w.w_hyd * dhyd + w.w_hb * dhb;
}

struct SplitMix64 {
  uint64_t state;
  __device__ inline uint64_t next_u64() {
    state += 0x9e3779b97f4a7c15ull;
    uint64_t z = state;
    z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ull;
    z = (z ^ (z >> 27)) * 0x94d049bb133111ebull;
    return z ^ (z >> 31);
  }
  __device__ inline double next_f64() {
    return (double)(next_u64() >> 11) * (1.0 / (double)(1ull << 53));
  }
  __device__ inline double uniform(double lo, double hi) {
    return lo + (hi - lo) * next_f64();
  }
  __device__ inline uint32_t uniform_usize(uint32_t bound) {
    if (bound <= 1) return 0;
    return (uint32_t)(next_u64() % (uint64_t)bound);
  }
  __device__ inline void random_quaternion(double out[4]) {
    const double u1 = next_f64();
    const double u2 = next_f64() * 2.0 * kPi;
    const double u3 = next_f64() * 2.0 * kPi;
    const double r1 = sqrt(1.0 - u1);
    const double r2 = sqrt(u1);
    const double raw[4] = {r2 * cos(u3), r1 * sin(u2), r1 * cos(u2), r2 * sin(u3)};
    quat_normalize(raw, out);
  }
  __device__ inline void random_unit_vec3(double out[3]) {
    const double z = uniform(-1.0, 1.0);
    const double phi = uniform(0.0, 2.0 * kPi);
    const double r = sqrt((1.0 - z * z) > 0.0 ? (1.0 - z * z) : 0.0);
    out[0] = r * cos(phi);
    out[1] = r * sin(phi);
    out[2] = z;
  }
};

__device__ inline uint64_t worker_seed_device(uint64_t master_seed, uint32_t worker_id) {
  SplitMix64 mix;
  mix.state = master_seed ^ ((uint64_t)worker_id * 0x9e3779b97f4a7c15ull);
  return mix.next_u64();
}

// ---------------------------------------------------------------------------
// Device argument structs and per-walker workspace views
// ---------------------------------------------------------------------------
struct IlsKernelArgs {
  const bg_hip_ils_batch_params_v1* params;
  const bg_hip_ils_ligand_soa_v1* lig;

  const float* grid_channels;
  int gx, gy, gz, n_lt;
  double g_ox, g_oy, g_oz, g_spacing, g_inv_h;
  double g_max_x, g_max_y, g_max_z;

  const uint32_t* pauli_offsets;
  const double* pauli_atoms; // [n*4]: x,y,z,vdw
  const uint32_t* pauli_nbr_offsets;
  const float* pauli_nbr_atoms; // [n*4] float4 neighbor CSR
  double pn_ox, pn_oy, pn_oz, pn_inv, p_max_rec_vdw;
  int pnx_n, pny_n, pnz_n;
  int pnx, pny, pnz;
  double pox, poy, poz, pinv_cell, p_core_ratio, p_w_core;
  uint32_t p_natoms;

  uint32_t max_atoms, max_heavy, max_nodes, max_rot, max_d, sst;
  uint32_t max_internal_pairs, max_pair14;
  uint32_t bfgs_shared;
  uint32_t total_workgroups, wave_offset, n_polish, local_archive_cap;
  uint32_t grid_r_cut_valid;
  double r_on, r_cut;
  double w_g1, w_g2, w_rep, w_hyd, w_hb;

  double* ws_coords;
  double* ws_ref_local;
  double* ws_cart_grad;
  double* ws_rnodes;
  double* ws_onodes;
  double* ws_uaxes;
  double* ws_forces;
  double* ws_torques;
  double* ws_h;
  double* ws_vec;
  double* ws_states;
  uint32_t* ws_heavy_idx;
  double* ws_arch_states;
  double* ws_arch_coords;
  double* ws_pair_coeff;
  float* ws_pair_coeff_f;
  uint32_t* ws_incidence_offsets;
  uint32_t* ws_incidence_entries;
  uint32_t* ws_atom_to_heavy;
  uint32_t* ws_level_offsets;
  uint32_t* ws_level_nodes;
  uint32_t* ws_max_depth;
  double* ws_arch_energy;
  uint32_t* ws_arch_worker;
  uint32_t* ws_arch_step;
  uint32_t* ws_arch_count;
  uint32_t* ws_eval_count;

  char* out_base; // device staging output buffer
  uint32_t out_header_bytes;
  uint32_t out_rec_bytes;

  // fixed-pose diagnostic fields
  uint32_t fixed_ligand_index;
  const double* fixed_state;
  double* fixed_out_energy;
  double* fixed_out_grad;
  double* fixed_out_coords;
  uint32_t* fixed_out_n_atoms;
};

struct WalkerWorkspace {
  double* coords;
  double* ref_local;
  double* cart_grad;
  double* r_nodes;
  double* o_nodes;
  double* u_axes;
  double* forces;
  double* torques;
  double* h_inv;
  double* vec;
  double* states;
  uint32_t* heavy_idx;
  double* arch_states;
  double* arch_coords;
  double* arch_energy;
  uint32_t* arch_worker;
  uint32_t* arch_step;
  uint32_t* arch_count;
  uint32_t* eval_count;
  double* pair_coeff;
  uint32_t* incidence_offsets;
  uint32_t* incidence_entries;
  uint32_t* atom_to_heavy;
  uint32_t* level_offsets;
  uint32_t* level_nodes;
  uint32_t* max_depth;
};

struct LigandView {
  uint32_t index;
  uint32_t atom_base;
  uint32_t node_base;
  uint32_t heavy_base;
  uint32_t n_atoms;
  uint32_t n_heavy;
  uint32_t n_nodes;
  uint32_t n_rot;
  uint32_t internal_begin;
  uint32_t internal_end;
  uint32_t pair14_begin;
  uint32_t pair14_end;
  const uint8_t* heavy_mask;
  const float* heavy_coords_init;
  const float* lig_heavy_vdw;
  const uint16_t* lig_type_of_heavy;
  const uint32_t* node_parent;
  const uint32_t* node_axis_a;
  const uint32_t* node_axis_b;
  const uint32_t* node_atom_offsets;
  const uint32_t* node_atom_indices;
  const uint32_t* internal_pair_i;
  const uint32_t* internal_pair_j;
  const uint32_t* internal_pair_table_base;
  const float* table_e;
  const float* table_de;
  const uint32_t* pair14_i;
  const uint32_t* pair14_j;
  const float* pair14_r_core;
  uint32_t n_bins;
  uint32_t max_bin;
  float inv_dr;
  float r_cut_sq;
  double box_center[3];
  double box_half[3];
};

__device__ inline LigandView make_ligand_view(const IlsKernelArgs &a, const bg_hip_ils_batch_params_v1 &p, const bg_hip_ils_ligand_soa_v1 &lg, uint32_t l) {
  LigandView lv;
  lv.index = l;
  lv.atom_base = lg.ligand_offsets[l];
  lv.node_base = lg.node_offsets[l];
  lv.heavy_base = lg.heavy_offsets[l];
  lv.n_atoms = lg.ligand_offsets[l + 1] - lv.atom_base;
  lv.n_heavy = lg.heavy_offsets[l + 1] - lv.heavy_base;
  lv.n_nodes = lg.node_offsets[l + 1] - lv.node_base;
  lv.n_rot = lg.num_rotatable_bonds[l];
  lv.internal_begin = lg.internal_pair_offsets[l];
  lv.internal_end = lg.internal_pair_offsets[l + 1];
  lv.pair14_begin = lg.pair_14_offsets[l];
  lv.pair14_end = lg.pair_14_offsets[l + 1];
  lv.heavy_mask = lg.heavy_mask;
  lv.heavy_coords_init = lg.heavy_coords_init;
  lv.lig_heavy_vdw = lg.lig_heavy_vdw;
  lv.lig_type_of_heavy = lg.lig_type_of_heavy;
  lv.node_parent = lg.node_parent;
  lv.node_axis_a = lg.node_axis_atom_a;
  lv.node_axis_b = lg.node_axis_atom_b;
  lv.node_atom_offsets = lg.node_atom_offsets;
  lv.node_atom_indices = lg.node_atom_indices;
  lv.internal_pair_i = lg.internal_pair_i;
  lv.internal_pair_j = lg.internal_pair_j;
  lv.internal_pair_table_base = lg.internal_pair_table_base;
  lv.table_e = lg.internal_table_e;
  lv.table_de = lg.internal_table_de_dr;
  lv.pair14_i = lg.pair_14_i;
  lv.pair14_j = lg.pair_14_j;
  lv.pair14_r_core = lg.pair_14_r_core;
  lv.n_bins = lg.internal_table_n_bins;
  lv.max_bin = lv.n_bins >= 2 ? lv.n_bins - 2 : 0;
  lv.inv_dr = lg.internal_table_inv_dr;
  lv.r_cut_sq = lg.internal_table_r_cut_sq;
  for (int k = 0; k < 3; ++k) {
    lv.box_center[k] = (double)p.box_center[l * 3 + k];
    lv.box_half[k] = (double)p.box_half[l * 3 + k];
  }
  (void)a;
  return lv;
}

__device__ inline WalkerWorkspace make_workspace(const IlsKernelArgs &a, uint32_t wg) {
  WalkerWorkspace w;
  const size_t atoms3 = (size_t)a.max_atoms * 3u;
  const size_t nodes3 = (size_t)a.max_nodes * 3u;
  const size_t d2 = (size_t)a.max_d * a.max_d;
  const size_t cap = a.local_archive_cap;
  const size_t sst = a.sst;
  const size_t state_slots = 3;
  w.coords = a.ws_coords + (size_t)wg * atoms3;
  w.ref_local = a.ws_ref_local + (size_t)wg * atoms3;
  w.cart_grad = a.ws_cart_grad + (size_t)wg * atoms3;
  w.r_nodes = a.ws_rnodes + (size_t)wg * (size_t)a.max_nodes * 9u;
  w.o_nodes = a.ws_onodes + (size_t)wg * nodes3;
  w.u_axes = a.ws_uaxes + (size_t)wg * nodes3;
  w.forces = a.ws_forces + (size_t)wg * nodes3;
  w.torques = a.ws_torques + (size_t)wg * nodes3;
  w.h_inv = a.ws_h + (size_t)wg * d2;
  w.vec = a.ws_vec + (size_t)wg * 6u * (size_t)a.max_d;
  w.states = a.ws_states + (size_t)wg * state_slots * sst;
  w.heavy_idx = a.ws_heavy_idx + (size_t)wg * a.max_heavy;
  w.arch_states = a.ws_arch_states + (size_t)wg * cap * sst;
  w.arch_coords = a.ws_arch_coords + (size_t)wg * cap * atoms3;
  w.arch_energy = a.ws_arch_energy + (size_t)wg * cap;
  w.arch_worker = a.ws_arch_worker + (size_t)wg * cap;
  w.arch_step = a.ws_arch_step + (size_t)wg * cap;
  w.arch_count = a.ws_arch_count + wg;
  w.eval_count = a.ws_eval_count + wg;
  w.pair_coeff = a.ws_pair_coeff + (size_t)wg * ((size_t)a.max_internal_pairs + (size_t)a.max_pair14);
  w.incidence_offsets = a.ws_incidence_offsets + (size_t)wg * ((size_t)a.max_heavy + 1u);
  w.incidence_entries = a.ws_incidence_entries + (size_t)wg * (2u * ((size_t)a.max_internal_pairs + (size_t)a.max_pair14));
  w.atom_to_heavy = a.ws_atom_to_heavy + (size_t)wg * (size_t)a.max_atoms;
  w.level_offsets = a.ws_level_offsets + (size_t)wg * ((size_t)a.max_nodes + 1u);
  w.level_nodes = a.ws_level_nodes + (size_t)wg * (size_t)a.max_nodes;
  w.max_depth = a.ws_max_depth + wg;
  return w;
}

// ---------------------------------------------------------------------------
// Geometry initialization for a ligand in a workspace
// ---------------------------------------------------------------------------
__device__ inline void init_ligand_geometry(
    const IlsKernelArgs &a,
    const LigandView &lv,
    WalkerWorkspace &ws,
    double &gyration_radius,
    double root_origin[3]) {
  (void)a;
  double sum[3] = {0.0, 0.0, 0.0};
  uint32_t heavy_count = 0;
  for (uint32_t i = 0; i < lv.n_atoms; ++i) {
    const uint32_t gi = lv.atom_base + i;
    if (lv.heavy_mask[gi]) {
      sum[0] += (double)lv.heavy_coords_init[gi * 3 + 0];
      sum[1] += (double)lv.heavy_coords_init[gi * 3 + 1];
      sum[2] += (double)lv.heavy_coords_init[gi * 3 + 2];
      ++heavy_count;
    }
  }
  if (heavy_count == 0) {
    for (uint32_t i = 0; i < lv.n_atoms; ++i) {
      const uint32_t gi = lv.atom_base + i;
      sum[0] += (double)lv.heavy_coords_init[gi * 3 + 0];
      sum[1] += (double)lv.heavy_coords_init[gi * 3 + 1];
      sum[2] += (double)lv.heavy_coords_init[gi * 3 + 2];
    }
    heavy_count = lv.n_atoms;
  }
  const double inv_h = 1.0 / (double)(heavy_count == 0 ? 1 : heavy_count);
  root_origin[0] = sum[0] * inv_h;
  root_origin[1] = sum[1] * inv_h;
  root_origin[2] = sum[2] * inv_h;
  for (uint32_t i = 0; i < lv.n_atoms; ++i) {
    const uint32_t gi = lv.atom_base + i;
    ws.ref_local[i * 3 + 0] = (double)lv.heavy_coords_init[gi * 3 + 0] - root_origin[0];
    ws.ref_local[i * 3 + 1] = (double)lv.heavy_coords_init[gi * 3 + 1] - root_origin[1];
    ws.ref_local[i * 3 + 2] = (double)lv.heavy_coords_init[gi * 3 + 2] - root_origin[2];
  }
  double r2_sum = 0.0;
  uint32_t hi = 0;
  for (uint32_t i = 0; i < lv.n_atoms; ++i) {
    const uint32_t gi = lv.atom_base + i;
    if (lv.heavy_mask[gi]) {
      if (hi < a.max_heavy) {
        ws.heavy_idx[hi] = i;
      }
      ++hi;
      const double x = ws.ref_local[i * 3 + 0];
      const double y = ws.ref_local[i * 3 + 1];
      const double z = ws.ref_local[i * 3 + 2];
      r2_sum += x * x + y * y + z * z;
    }
  }
  double gyr = sqrt(r2_sum * inv_h);
  gyration_radius = gyr > 1.0 ? gyr : 1.0;
}

// ---------------------------------------------------------------------------
// Forward kinematics / projection (heavy-only fast path + full output path)
// ---------------------------------------------------------------------------
__device__ inline void fk_heavy(
    const LigandView &lv,
    const double *state,
    const WalkerWorkspace &ws,
    double *coords,
    double *r_nodes,
    double *o_nodes,
    double *u_axes) {
  const uint32_t n_rot = lv.n_rot;
  (void)n_rot;
  double r0[9];
  quat_to_mat3(state + 3, r0);
  const double o0[3] = {state[0], state[1], state[2]};
  for (int i = 0; i < 9; ++i) r_nodes[i] = r0[i];
  for (int i = 0; i < 3; ++i) o_nodes[i] = o0[i];

  // node 0 own atoms (heavy only)
  {
    const uint32_t gnode = lv.node_base;
    const uint32_t begin = lv.node_atom_offsets[gnode];
    const uint32_t end = lv.node_atom_offsets[gnode + 1];
    for (uint32_t p = begin; p < end; ++p) {
      const uint32_t ga = lv.node_atom_indices[p];
      if (!lv.heavy_mask[ga]) continue;
      const uint32_t li = ga - lv.atom_base;
      const double v[3] = {ws.ref_local[li * 3 + 0], ws.ref_local[li * 3 + 1], ws.ref_local[li * 3 + 2]};
      double rv[3];
      mat3_mul_vec(r0, v, rv);
      coords[li * 3 + 0] = rv[0] + o0[0];
      coords[li * 3 + 1] = rv[1] + o0[1];
      coords[li * 3 + 2] = rv[2] + o0[2];
    }
  }
  for (uint32_t u = 1; u < lv.n_nodes; ++u) {
    const uint32_t gnode = lv.node_base + u;
    const uint32_t gp = lv.node_parent[gnode];
    const uint32_t p = gp - lv.node_base;
    const double *rp = r_nodes + (size_t)p * 9u;
    const double *op = o_nodes + (size_t)p * 3u;
    const uint32_t aa = lv.node_axis_a[gnode] - lv.atom_base;
    const uint32_t ab = lv.node_axis_b[gnode] - lv.atom_base;
    const double va[3] = {ws.ref_local[aa * 3 + 0], ws.ref_local[aa * 3 + 1], ws.ref_local[aa * 3 + 2]};
    const double vb[3] = {ws.ref_local[ab * 3 + 0], ws.ref_local[ab * 3 + 1], ws.ref_local[ab * 3 + 2]};
    double rva[3], rvb[3], pa[3], pb[3], dv[3];
    mat3_mul_vec(rp, va, rva);
    mat3_mul_vec(rp, vb, rvb);
    for (int k = 0; k < 3; ++k) {
      pa[k] = rva[k] + op[k];
      pb[k] = rvb[k] + op[k];
      dv[k] = pb[k] - pa[k];
    }
    const double d2 = dv[0] * dv[0] + dv[1] * dv[1] + dv[2] * dv[2];
    const double inv_len = 1.0 / sqrt(d2);
    const double u_hat[3] = {dv[0] * inv_len, dv[1] * inv_len, dv[2] * inv_len};
    double *ua = u_axes + (size_t)u * 3u;
    ua[0] = u_hat[0]; ua[1] = u_hat[1]; ua[2] = u_hat[2];
    double r_rel[9];
    rodrigues_mat3(u_hat, state[7 + (u - 1)], r_rel);
    double ru[9];
    mat3_mul_mat(r_rel, rp, ru);
    const double op_minus_pa[3] = {op[0] - pa[0], op[1] - pa[1], op[2] - pa[2]};
    double rot_delta[3];
    mat3_mul_vec(r_rel, op_minus_pa, rot_delta);
    double ou[3] = {pa[0] + rot_delta[0], pa[1] + rot_delta[1], pa[2] + rot_delta[2]};
    double *ru_dst = r_nodes + (size_t)u * 9u;
    double *ou_dst = o_nodes + (size_t)u * 3u;
    for (int i = 0; i < 9; ++i) ru_dst[i] = ru[i];
    ou_dst[0] = ou[0]; ou_dst[1] = ou[1]; ou_dst[2] = ou[2];

    const uint32_t begin = lv.node_atom_offsets[gnode];
    const uint32_t end = lv.node_atom_offsets[gnode + 1];
    for (uint32_t idx = begin; idx < end; ++idx) {
      const uint32_t ga = lv.node_atom_indices[idx];
      if (!lv.heavy_mask[ga]) continue;
      const uint32_t li = ga - lv.atom_base;
      const double v[3] = {ws.ref_local[li * 3 + 0], ws.ref_local[li * 3 + 1], ws.ref_local[li * 3 + 2]};
      double rv[3];
      mat3_mul_vec(ru, v, rv);
      coords[li * 3 + 0] = rv[0] + ou[0];
      coords[li * 3 + 1] = rv[1] + ou[1];
      coords[li * 3 + 2] = rv[2] + ou[2];
    }
  }
}

__device__ inline void fk_full(
    const LigandView &lv,
    const double *state,
    const WalkerWorkspace &ws,
    double *coords,
    double *r_nodes,
    double *o_nodes,
    double *u_axes) {
  double r0[9];
  quat_to_mat3(state + 3, r0);
  const double o0[3] = {state[0], state[1], state[2]};
  for (int i = 0; i < 9; ++i) r_nodes[i] = r0[i];
  for (int i = 0; i < 3; ++i) o_nodes[i] = o0[i];
  {
    const uint32_t gnode = lv.node_base;
    const uint32_t begin = lv.node_atom_offsets[gnode];
    const uint32_t end = lv.node_atom_offsets[gnode + 1];
    for (uint32_t p = begin; p < end; ++p) {
      const uint32_t li = lv.node_atom_indices[p] - lv.atom_base;
      const double v[3] = {ws.ref_local[li * 3 + 0], ws.ref_local[li * 3 + 1], ws.ref_local[li * 3 + 2]};
      double rv[3];
      mat3_mul_vec(r0, v, rv);
      coords[li * 3 + 0] = rv[0] + o0[0];
      coords[li * 3 + 1] = rv[1] + o0[1];
      coords[li * 3 + 2] = rv[2] + o0[2];
    }
  }
  for (uint32_t u = 1; u < lv.n_nodes; ++u) {
    const uint32_t gnode = lv.node_base + u;
    const uint32_t p = lv.node_parent[gnode] - lv.node_base;
    const double *rp = r_nodes + (size_t)p * 9u;
    const double *op = o_nodes + (size_t)p * 3u;
    const uint32_t aa = lv.node_axis_a[gnode] - lv.atom_base;
    const uint32_t ab = lv.node_axis_b[gnode] - lv.atom_base;
    const double va[3] = {ws.ref_local[aa * 3 + 0], ws.ref_local[aa * 3 + 1], ws.ref_local[aa * 3 + 2]};
    const double vb[3] = {ws.ref_local[ab * 3 + 0], ws.ref_local[ab * 3 + 1], ws.ref_local[ab * 3 + 2]};
    double rva[3], rvb[3], pa[3], pb[3], dv[3];
    mat3_mul_vec(rp, va, rva);
    mat3_mul_vec(rp, vb, rvb);
    for (int k = 0; k < 3; ++k) {
      pa[k] = rva[k] + op[k];
      pb[k] = rvb[k] + op[k];
      dv[k] = pb[k] - pa[k];
    }
    const double d2 = dv[0] * dv[0] + dv[1] * dv[1] + dv[2] * dv[2];
    const double inv_len = 1.0 / sqrt(d2);
    const double u_hat[3] = {dv[0] * inv_len, dv[1] * inv_len, dv[2] * inv_len};
    double *ua = u_axes + (size_t)u * 3u;
    ua[0] = u_hat[0]; ua[1] = u_hat[1]; ua[2] = u_hat[2];
    double r_rel[9];
    rodrigues_mat3(u_hat, state[7 + (u - 1)], r_rel);
    double ru[9];
    mat3_mul_mat(r_rel, rp, ru);
    const double op_minus_pa[3] = {op[0] - pa[0], op[1] - pa[1], op[2] - pa[2]};
    double rot_delta[3];
    mat3_mul_vec(r_rel, op_minus_pa, rot_delta);
    double ou[3] = {pa[0] + rot_delta[0], pa[1] + rot_delta[1], pa[2] + rot_delta[2]};
    double *ru_dst = r_nodes + (size_t)u * 9u;
    double *ou_dst = o_nodes + (size_t)u * 3u;
    for (int i = 0; i < 9; ++i) ru_dst[i] = ru[i];
    ou_dst[0] = ou[0]; ou_dst[1] = ou[1]; ou_dst[2] = ou[2];

    const uint32_t begin = lv.node_atom_offsets[gnode];
    const uint32_t end = lv.node_atom_offsets[gnode + 1];
    for (uint32_t idx = begin; idx < end; ++idx) {
      const uint32_t li = lv.node_atom_indices[idx] - lv.atom_base;
      const double v[3] = {ws.ref_local[li * 3 + 0], ws.ref_local[li * 3 + 1], ws.ref_local[li * 3 + 2]};
      double rv[3];
      mat3_mul_vec(ru, v, rv);
      coords[li * 3 + 0] = rv[0] + ou[0];
      coords[li * 3 + 1] = rv[1] + ou[1];
      coords[li * 3 + 2] = rv[2] + ou[2];
    }
  }
}

__device__ inline void project_gradient_heavy(
    const LigandView &lv,
    const double *state,
    const WalkerWorkspace &ws,
    double *qgrad) {
  const uint32_t n_nodes = lv.n_nodes;
  double *forces = ws.forces;
  double *torques = ws.torques;
  for (uint32_t u = 0; u < n_nodes; ++u) {
    forces[u * 3 + 0] = forces[u * 3 + 1] = forces[u * 3 + 2] = 0.0;
    torques[u * 3 + 0] = torques[u * 3 + 1] = torques[u * 3 + 2] = 0.0;
  }
  for (uint32_t u = 0; u < n_nodes; ++u) {
    const uint32_t gnode = lv.node_base + u;
    const uint32_t begin = lv.node_atom_offsets[gnode];
    const uint32_t end = lv.node_atom_offsets[gnode + 1];
    double f[3] = {0.0, 0.0, 0.0};
    double m[3] = {0.0, 0.0, 0.0};
    for (uint32_t idx = begin; idx < end; ++idx) {
      const uint32_t ga = lv.node_atom_indices[idx];
      if (!lv.heavy_mask[ga]) continue;
      const uint32_t li = ga - lv.atom_base;
      const double gx = ws.cart_grad[li * 3 + 0];
      const double gy = ws.cart_grad[li * 3 + 1];
      const double gz = ws.cart_grad[li * 3 + 2];
      const double x = ws.coords[li * 3 + 0];
      const double y = ws.coords[li * 3 + 1];
      const double z = ws.coords[li * 3 + 2];
      double c[3];
      cross3d(x, y, z, gx, gy, gz, c);
      f[0] += gx; f[1] += gy; f[2] += gz;
      m[0] += c[0]; m[1] += c[1]; m[2] += c[2];
    }
    forces[u * 3 + 0] = f[0]; forces[u * 3 + 1] = f[1]; forces[u * 3 + 2] = f[2];
    torques[u * 3 + 0] = m[0]; torques[u * 3 + 1] = m[1]; torques[u * 3 + 2] = m[2];
  }
  for (int u = (int)n_nodes - 1; u >= 1; --u) {
    const uint32_t gnode = lv.node_base + (uint32_t)u;
    const double fu[3] = {forces[u * 3 + 0], forces[u * 3 + 1], forces[u * 3 + 2]};
    const double mu[3] = {torques[u * 3 + 0], torques[u * 3 + 1], torques[u * 3 + 2]};
    const uint32_t a_local = lv.node_axis_a[gnode] - lv.atom_base;
    const double pa[3] = {ws.coords[a_local * 3 + 0], ws.coords[a_local * 3 + 1], ws.coords[a_local * 3 + 2]};
    double c[3];
    cross3d(pa[0], pa[1], pa[2], fu[0], fu[1], fu[2], c);
    const double tp[3] = {mu[0] - c[0], mu[1] - c[1], mu[2] - c[2]};
    const double *ua = ws.u_axes + (size_t)u * 3u;
    qgrad[6 + (u - 1)] = dot3d(ua[0], ua[1], ua[2], tp[0], tp[1], tp[2]);
    const uint32_t p = lv.node_parent[gnode] - lv.node_base;
    forces[p * 3 + 0] += fu[0];
    forces[p * 3 + 1] += fu[1];
    forces[p * 3 + 2] += fu[2];
    torques[p * 3 + 0] += mu[0];
    torques[p * 3 + 1] += mu[1];
    torques[p * 3 + 2] += mu[2];
  }
  const double f0[3] = {forces[0], forces[1], forces[2]};
  const double m0[3] = {torques[0], torques[1], torques[2]};
  double c0[3];
  cross3d(state[0], state[1], state[2], f0[0], f0[1], f0[2], c0);
  qgrad[0] = f0[0]; qgrad[1] = f0[1]; qgrad[2] = f0[2];
  qgrad[3] = m0[0] - c0[0];
  qgrad[4] = m0[1] - c0[1];
  qgrad[5] = m0[2] - c0[2];
}

// ---------------------------------------------------------------------------
// Energy + generalized gradient evaluation at precomputed coords
// ---------------------------------------------------------------------------
__device__ inline double eval_from_coords(
    const IlsKernelArgs &a,
    const LigandView &lv,
    const WalkerWorkspace &ws,
    const double *state,
    double *qgrad) {
  double *coords = ws.coords;
  double *cart_grad = ws.cart_grad;
  for (uint32_t i = 0; i < lv.n_atoms * 3u; ++i) cart_grad[i] = 0.0;

  const uint32_t nx = (uint32_t)a.gx, ny = (uint32_t)a.gy, nz = (uint32_t)a.gz;
  const uint32_t nvox = nx * ny * nz;
  const double max_x = a.g_max_x, max_y = a.g_max_y, max_z = a.g_max_z;
  const double inv_h = a.g_inv_h;
  const float inv_h_f = (float)inv_h;
  double smooth_total = 0.0;
  double pauli_total = 0.0;

  for (uint32_t hi = 0; hi < lv.n_heavy; ++hi) {
    const uint32_t li = ws.heavy_idx[hi];
    const double px = coords[li * 3 + 0];
    const double py = coords[li * 3 + 1];
    const double pz = coords[li * 3 + 2];
    const uint32_t lt = (uint32_t)lv.lig_type_of_heavy[lv.heavy_base + hi];
    const float *vals = a.grid_channels + (size_t)lt * nvox;

    double gsx = 0.0, gsy = 0.0, gsz = 0.0;
    const double gx_raw = (px - a.g_ox) * inv_h;
    const double gy_raw = (py - a.g_oy) * inv_h;
    const double gz_raw = (pz - a.g_oz) * inv_h;
    if (gx_raw >= 0.0 && gx_raw < max_x && gy_raw >= 0.0 && gy_raw < max_y && gz_raw >= 0.0 && gz_raw < max_z) {
      int ix = (int)gx_raw; if (ix > a.gx - 2) ix = a.gx - 2;
      int iy = (int)gy_raw; if (iy > a.gy - 2) iy = a.gy - 2;
      int iz = (int)gz_raw; if (iz > a.gz - 2) iz = a.gz - 2;
      const float fx = (float)(gx_raw - (double)ix);
      const float fy = (float)(gy_raw - (double)iy);
      const float fz = (float)(gz_raw - (double)iz);
      const size_t stride_y = (size_t)nx;
      const size_t stride_z = (size_t)ny * (size_t)nx;
      const size_t i000 = (size_t)iz * stride_z + (size_t)iy * stride_y + (size_t)ix;
      const size_t i010 = i000 + stride_y;
      const size_t i001 = i000 + stride_z;
      const size_t i011 = i001 + stride_y;
      const float a0 = vals[i000], a1 = vals[i010], a2 = vals[i001], a3 = vals[i011];
      const float b0 = vals[i000 + 1], b1 = vals[i010 + 1], b2 = vals[i001 + 1], b3 = vals[i011 + 1];
      const float dx0 = b0 - a0, dx1 = b1 - a1, dx2 = b2 - a2, dx3 = b3 - a3;
      const float cx0 = fmaf(fx, dx0, a0);
      const float cx1 = fmaf(fx, dx1, a1);
      const float cx2 = fmaf(fx, dx2, a2);
      const float cx3 = fmaf(fx, dx3, a3);
      const float dy0 = cx1 - cx0;
      const float dy1 = cx3 - cx2;
      const float c0 = fmaf(fy, dy0, cx0);
      const float c1 = fmaf(fy, dy1, cx2);
      const float dz = c1 - c0;
      const float v = fmaf(fz, dz, c0);
      smooth_total += (double)v;
      const float gx0 = fmaf(fy, dx1 - dx0, dx0);
      const float gx1 = fmaf(fy, dx3 - dx2, dx2);
      gsx = (double)(fmaf(fz, gx1 - gx0, gx0) * inv_h_f);
      gsy = (double)(fmaf(fz, dy1 - dy0, dy0) * inv_h_f);
      gsz = (double)(dz * inv_h_f);
    } else {
      double out_e = 0.0;
      double out_g[3] = {0.0, 0.0, 0.0};
      bool clamp_x = false, clamp_y = false, clamp_z = false;
      double gx = gx_raw, gy = gy_raw, gz = gz_raw;
      if (gx_raw < 0.0) {
        const double d = px - a.g_ox;
        out_e += kOutOfGridWallK * d * d;
        out_g[0] = 2.0 * kOutOfGridWallK * d;
        clamp_x = true; gx = 0.0;
      } else if (gx_raw >= max_x) {
        const double d = px - (a.g_ox + max_x * a.g_spacing);
        out_e += kOutOfGridWallK * d * d;
        out_g[0] = 2.0 * kOutOfGridWallK * d;
        clamp_x = true; gx = max_x - 1.0e-9;
      }
      if (gy_raw < 0.0) {
        const double d = py - a.g_oy;
        out_e += kOutOfGridWallK * d * d;
        out_g[1] = 2.0 * kOutOfGridWallK * d;
        clamp_y = true; gy = 0.0;
      } else if (gy_raw >= max_y) {
        const double d = py - (a.g_oy + max_y * a.g_spacing);
        out_e += kOutOfGridWallK * d * d;
        out_g[1] = 2.0 * kOutOfGridWallK * d;
        clamp_y = true; gy = max_y - 1.0e-9;
      }
      if (gz_raw < 0.0) {
        const double d = pz - a.g_oz;
        out_e += kOutOfGridWallK * d * d;
        out_g[2] = 2.0 * kOutOfGridWallK * d;
        clamp_z = true; gz = 0.0;
      } else if (gz_raw >= max_z) {
        const double d = pz - (a.g_oz + max_z * a.g_spacing);
        out_e += kOutOfGridWallK * d * d;
        out_g[2] = 2.0 * kOutOfGridWallK * d;
        clamp_z = true; gz = max_z - 1.0e-9;
      }
      int ix = (int)floor(gx); if (ix > a.gx - 2) ix = a.gx - 2; if (ix < 0) ix = 0;
      int iy = (int)floor(gy); if (iy > a.gy - 2) iy = a.gy - 2; if (iy < 0) iy = 0;
      int iz = (int)floor(gz); if (iz > a.gz - 2) iz = a.gz - 2; if (iz < 0) iz = 0;
      const float fx = (float)(gx - (double)ix);
      const float fy = (float)(gy - (double)iy);
      const float fz = (float)(gz - (double)iz);
      const size_t stride_y = (size_t)nx;
      const size_t stride_z = (size_t)ny * (size_t)nx;
      const size_t i000 = (size_t)iz * stride_z + (size_t)iy * stride_y + (size_t)ix;
      const size_t i010 = i000 + stride_y;
      const size_t i001 = i000 + stride_z;
      const size_t i011 = i001 + stride_y;
      const float a0 = vals[i000], a1 = vals[i010], a2 = vals[i001], a3 = vals[i011];
      const float b0 = vals[i000 + 1], b1 = vals[i010 + 1], b2 = vals[i001 + 1], b3 = vals[i011 + 1];
      const float dx0 = b0 - a0, dx1 = b1 - a1, dx2 = b2 - a2, dx3 = b3 - a3;
      const float cx0 = fmaf(fx, dx0, a0);
      const float cx1 = fmaf(fx, dx1, a1);
      const float cx2 = fmaf(fx, dx2, a2);
      const float cx3 = fmaf(fx, dx3, a3);
      const float dy0 = cx1 - cx0;
      const float dy1 = cx3 - cx2;
      const float c0 = fmaf(fy, dy0, cx0);
      const float c1 = fmaf(fy, dy1, cx2);
      const float dz = c1 - c0;
      const float v = fmaf(fz, dz, c0);
      smooth_total += (double)v + out_e;
      if (clamp_x) {
        gsx = out_g[0];
      } else {
        const float gx0 = fmaf(fy, dx1 - dx0, dx0);
        const float gx1 = fmaf(fy, dx3 - dx2, dx2);
        gsx = (double)(fmaf(fz, gx1 - gx0, gx0) * inv_h_f);
      }
      if (clamp_y) {
        gsy = out_g[1];
      } else {
        gsy = (double)(fmaf(fz, dy1 - dy0, dy0) * inv_h_f);
      }
      if (clamp_z) {
        gsz = out_g[2];
      } else {
        gsz = (double)(dz * inv_h_f);
      }
    }
    double gpx = 0.0, gpy = 0.0, gpz = 0.0;
    // Pauli core exact f64 grid lookup
    if (a.p_w_core > 0.0 && a.p_natoms > 0) {
      const int cx = (int)floor((px - a.pox) * a.pinv_cell);
      const int cy = (int)floor((py - a.poy) * a.pinv_cell);
      const int cz = (int)floor((pz - a.poz) * a.pinv_cell);
      int z0 = cz - 1; if (z0 < 0) z0 = 0;
      int z1 = cz + 1; if (z1 > a.pnz - 1) z1 = a.pnz - 1;
      int y0 = cy - 1; if (y0 < 0) y0 = 0;
      int y1 = cy + 1; if (y1 > a.pny - 1) y1 = a.pny - 1;
      int x0 = cx - 1; if (x0 < 0) x0 = 0;
      int x1 = cx + 1; if (x1 > a.pnx - 1) x1 = a.pnx - 1;
      if (z0 <= z1 && y0 <= y1 && x0 <= x1) {
        const double l_vdw = (double)lv.lig_heavy_vdw[lv.heavy_base + hi];
        const int stride_y = a.pnx;
        for (int zz = z0; zz <= z1; ++zz) {
          for (int yy = y0; yy <= y1; ++yy) {
            const size_t zy_off = (size_t)zz * (size_t)a.pny * (size_t)a.pnx + (size_t)yy * (size_t)stride_y;
            const uint32_t start = a.pauli_offsets[zy_off + (size_t)x0];
            const uint32_t end = a.pauli_offsets[zy_off + (size_t)x1 + 1];
            for (uint32_t idx = start; idx < end; ++idx) {
              const double rx = a.pauli_atoms[(size_t)idx * 4u + 0];
              const double ry = a.pauli_atoms[(size_t)idx * 4u + 1];
              const double rz = a.pauli_atoms[(size_t)idx * 4u + 2];
              const double rv = a.pauli_atoms[(size_t)idx * 4u + 3];
              const double ux = px - rx, uy = py - ry, uz = pz - rz;
              const double r_core = a.p_core_ratio * (l_vdw + rv);
              const double r2 = ux * ux + uy * uy + uz * uz;
              if (r2 >= r_core * r_core) continue;
              const double r = sqrt(r2);
              const double pen = r_core - r;
              pauli_total += a.p_w_core * pen * pen;
              if (r > kRSafeEps) {
                const double coeff = (-2.0 * a.p_w_core * pen) / r;
                gpx += coeff * ux; gpy += coeff * uy; gpz += coeff * uz;
              }
            }
          }
        }
      }
    }
    cart_grad[li * 3 + 0] = gsx + gpx;
    cart_grad[li * 3 + 1] = gsy + gpy;
    cart_grad[li * 3 + 2] = gsz + gpz;
  }

  // CPU-precomputed FastInternalTable f32 evaluation (1:1 with Rust F32 branch)
  double e_internal = 0.0;
  for (uint32_t p = lv.internal_begin; p < lv.internal_end; ++p) {
    const uint32_t gi = lv.internal_pair_i[p];
    const uint32_t gk = lv.internal_pair_j[p];
    const uint32_t li = gi - lv.atom_base;
    const uint32_t lk = gk - lv.atom_base;
    const float ux = (float)(coords[li * 3 + 0] - coords[lk * 3 + 0]);
    const float uy = (float)(coords[li * 3 + 1] - coords[lk * 3 + 1]);
    const float uz = (float)(coords[li * 3 + 2] - coords[lk * 3 + 2]);
    const float r2 = fmaf(ux, ux, fmaf(uy, uy, uz * uz));
    if (r2 >= lv.r_cut_sq) continue;
    const float r = sqrtf(r2);
    const float pos = r * lv.inv_dr;
    uint32_t bin = (uint32_t)pos;
    if (bin > lv.max_bin) bin = lv.max_bin;
    const float frac = pos - (float)bin;
    const uint32_t idx = lv.internal_pair_table_base[p] + bin;
    const double e0 = (double)lv.table_e[idx], e1 = (double)lv.table_e[idx + 1];
    const double g0 = (double)lv.table_de[idx], g1 = (double)lv.table_de[idx + 1];
    // C1 cubic Hermite reconstruction from the CPU-precomputed f32 (E, dE/dr)
    // table values; avoids the O(dr^2) energy error of linear E interpolation at
    // high-curvature Pauli-core contacts and keeps energy/gradient consistent.
    const double t = (double)frac;
    const double dr = 1.0 / (double)lv.inv_dr;
    const double t2 = t * t;
    const double t3 = t2 * t;
    const double h00 = 2.0 * t3 - 3.0 * t2 + 1.0;
    const double h10 = t3 - 2.0 * t2 + t;
    const double h01 = -2.0 * t3 + 3.0 * t2;
    const double h11 = t3 - t2;
    const double e_val = h00 * e0 + h10 * dr * g0 + h01 * e1 + h11 * dr * g1;
    const double dh00 = 6.0 * t2 - 6.0 * t;
    const double dh10 = 3.0 * t2 - 4.0 * t + 1.0;
    const double dh01 = -6.0 * t2 + 6.0 * t;
    const double dh11 = 3.0 * t2 - 2.0 * t;
    const double de_val = (dh00 * e0 + dh01 * e1) / dr + dh10 * g0 + dh11 * g1;
    e_internal += e_val;
    if (r > 1.0e-6f) {
      const double coeff = de_val / (double)r;
      const double gx = coeff * (double)ux;
      const double gy = coeff * (double)uy;
      const double gz = coeff * (double)uz;
      cart_grad[li * 3 + 0] += gx; cart_grad[li * 3 + 1] += gy; cart_grad[li * 3 + 2] += gz;
      cart_grad[lk * 3 + 0] -= gx; cart_grad[lk * 3 + 1] -= gy; cart_grad[lk * 3 + 2] -= gz;
    }
  }
  for (uint32_t p = lv.pair14_begin; p < lv.pair14_end; ++p) {
    const uint32_t li = lv.pair14_i[p] - lv.atom_base;
    const uint32_t lk = lv.pair14_j[p] - lv.atom_base;
    const double ux = coords[li * 3 + 0] - coords[lk * 3 + 0];
    const double uy = coords[li * 3 + 1] - coords[lk * 3 + 1];
    const double uz = coords[li * 3 + 2] - coords[lk * 3 + 2];
    const double r2 = ux * ux + uy * uy + uz * uz;
    const double r_core = (double)lv.pair14_r_core[p];
    if (r2 >= r_core * r_core) continue;
    const double r = sqrt(r2);
    const double pen = r_core - r;
    e_internal += a.p_w_core * pen * pen;
    if (r > kRSafeEps) {
      const double coeff = (-2.0 * a.p_w_core * pen) / r;
      const double gx = coeff * ux, gy = coeff * uy, gz = coeff * uz;
      cart_grad[li * 3 + 0] += gx; cart_grad[li * 3 + 1] += gy; cart_grad[li * 3 + 2] += gz;
      cart_grad[lk * 3 + 0] -= gx; cart_grad[lk * 3 + 1] -= gy; cart_grad[lk * 3 + 2] -= gz;
    }
  }
  double e_box = 0.0;
  for (uint32_t hi = 0; hi < lv.n_heavy; ++hi) {
    const uint32_t li = ws.heavy_idx[hi];
    for (int axis = 0; axis < 3; ++axis) {
      const double p = coords[li * 3 + axis];
      const double delta = p - lv.box_center[axis];
      const double excess = fabs(delta) - lv.box_half[axis];
      if (excess > 0.0) {
        e_box += kBoxWallWeight * excess * excess;
        const double sign = delta >= 0.0 ? 1.0 : -1.0;
        cart_grad[li * 3 + axis] += 2.0 * kBoxWallWeight * excess * sign;
      }
    }
  }
  project_gradient_heavy(lv, state, ws, qgrad);
  return smooth_total + pauli_total + e_internal + e_box;
}

__device__ inline double eval_state_heavy(
    const IlsKernelArgs &a,
    const LigandView &lv,
    const WalkerWorkspace &ws,
    const double *state,
    double *qgrad) {
  fk_heavy(lv, state, ws, ws.coords, ws.r_nodes, ws.o_nodes, ws.u_axes);
  return eval_from_coords(a, lv, ws, state, qgrad);
}

// ---------------------------------------------------------------------------
// State tangent step, BFGS, mutation, archive helpers (single lane 0 path)
// ---------------------------------------------------------------------------
__device__ inline void copy_state_slot(double *dst, const double *src, uint32_t sst) {
  for (uint32_t i = 0; i < sst; ++i) dst[i] = src[i];
}

__device__ inline void apply_tangent_step_device(
    const double *state_in,
    const double *delta,
    double alpha,
    double *state_out,
    uint32_t n_rot,
    uint32_t sst) {
  (void)sst;
  state_out[0] = state_in[0] + alpha * delta[0];
  state_out[1] = state_in[1] + alpha * delta[1];
  state_out[2] = state_in[2] + alpha * delta[2];
  const double domega[3] = {alpha * delta[3], alpha * delta[4], alpha * delta[5]};
  double qexp[4], qm[4], qn[4];
  quat_exp(domega, qexp);
  quat_mul(qexp, state_in + 3, qm);
  quat_normalize(qm, qn);
  state_out[3] = qn[0]; state_out[4] = qn[1]; state_out[5] = qn[2]; state_out[6] = qn[3];
  for (uint32_t k = 0; k < n_rot; ++k) {
    state_out[7 + k] = state_in[7 + k] + alpha * delta[6 + k];
  }
}

[[maybe_unused]] __device__ inline double bfgs_minimize_device(
    const IlsKernelArgs &a,
    const LigandView &lv,
    const WalkerWorkspace &ws,
    double *state_io, // slot 1; cand slot = state_io + sst
    uint32_t max_iters,
    double grad_tol,
    uint32_t max_ls_steps,
    uint32_t &evals) {
  const uint32_t d = 6u + lv.n_rot;
  const uint32_t sst = a.sst;
  double *cand = state_io + sst;
  double *h = ws.h_inv;
  double *g = ws.vec;
  double *g_new = ws.vec + a.max_d;
  double *p = ws.vec + 2u * a.max_d;
  double *s = ws.vec + 3u * a.max_d;
  double *y = ws.vec + 4u * a.max_d;
  double *hy = ws.vec + 5u * a.max_d;

  for (uint32_t i = 0; i < d * d; ++i) h[i] = 0.0;
  for (uint32_t i = 0; i < d; ++i) h[i * d + i] = 1.0;
  for (uint32_t i = 0; i < 6u + a.max_rot; ++i) g[i] = 0.0;

  double f = eval_state_heavy(a, lv, ws, state_io, g);
  evals = 1u;
  if (!isfinite(f)) return f;

  for (uint32_t iter = 0; iter < max_iters; ++iter) {
    double g_inf = 0.0;
    for (uint32_t i = 0; i < d; ++i) {
      const double ag = fabs(g[i]);
      if (ag > g_inf) g_inf = ag;
    }
    if (g_inf < grad_tol) break;

    double dg = 0.0;
    for (uint32_t i = 0; i < d; ++i) {
      double sum = 0.0;
      const uint32_t row = i * d;
      for (uint32_t j = 0; j < d; ++j) sum += h[row + j] * g[j];
      p[i] = -sum;
      dg += g[i] * p[i];
    }
    if (!isfinite(dg) || dg >= 0.0) {
      for (uint32_t i = 0; i < d * d; ++i) h[i] = 0.0;
      for (uint32_t i = 0; i < d; ++i) h[i * d + i] = 1.0;
      dg = 0.0;
      for (uint32_t i = 0; i < d; ++i) {
        p[i] = -g[i];
        dg += g[i] * p[i];
      }
      if (dg >= 0.0) break;
    }
    const double trans_norm = sqrt(p[0] * p[0] + p[1] * p[1] + p[2] * p[2]);
    const double rot_norm = sqrt(p[3] * p[3] + p[4] * p[4] + p[5] * p[5]);
    double tors_max = 0.0;
    for (uint32_t k = 6; k < d; ++k) {
      const double av = fabs(p[k]);
      if (av > tors_max) tors_max = av;
    }
    double max_ratio = trans_norm / 2.0;
    if (rot_norm / 1.0 > max_ratio) max_ratio = rot_norm / 1.0;
    if (tors_max / 1.0 > max_ratio) max_ratio = tors_max / 1.0;
    double alpha = max_ratio > 1.0 ? 1.0 / max_ratio : 1.0;

    bool accepted = false;
    double f_new = f;
    for (uint32_t ls = 0; ls < max_ls_steps; ++ls) {
      apply_tangent_step_device(state_io, p, alpha, cand, lv.n_rot, sst);
      const double fc = eval_state_heavy(a, lv, ws, cand, g_new);
      ++evals;
      if (isfinite(fc) && fc <= f + 1.0e-4 * alpha * dg) {
        copy_state_slot(state_io, cand, sst);
        f_new = fc;
        accepted = true;
        break;
      }
      alpha *= 0.5;
    }
    if (!accepted) {
      for (uint32_t i = 0; i < d * d; ++i) h[i] = 0.0;
      for (uint32_t i = 0; i < d; ++i) h[i * d + i] = 1.0;
      for (uint32_t i = 0; i < d; ++i) p[i] = -g[i];
      const double tn = sqrt(p[0] * p[0] + p[1] * p[1] + p[2] * p[2]);
      const double rn = sqrt(p[3] * p[3] + p[4] * p[4] + p[5] * p[5]);
      double tm = 0.0;
      for (uint32_t k = 6; k < d; ++k) {
        const double av = fabs(p[k]);
        if (av > tm) tm = av;
      }
      double mr = tn / 1.0;
      if (rn / 0.5 > mr) mr = rn / 0.5;
      if (tm / 0.5 > mr) mr = tm / 0.5;
      double a_sd = mr > 1.0 ? 1.0 / mr : 1.0;
      for (uint32_t ls = 0; ls < 5; ++ls) {
        apply_tangent_step_device(state_io, p, a_sd, cand, lv.n_rot, sst);
        const double fc = eval_state_heavy(a, lv, ws, cand, g_new);
        ++evals;
        if (isfinite(fc) && fc < f) {
          copy_state_slot(state_io, cand, sst);
          f_new = fc;
          accepted = true;
          alpha = a_sd;
          break;
        }
        a_sd *= 0.5;
      }
      if (!accepted) break;
    }
    double sy = 0.0;
    for (uint32_t i = 0; i < d; ++i) {
      s[i] = alpha * p[i];
      y[i] = g_new[i] - g[i];
      sy += s[i] * y[i];
    }
    if (sy > 1.0e-12) {
      const double rho = 1.0 / sy;
      double y_h_y = 0.0;
      for (uint32_t i = 0; i < d; ++i) {
        const uint32_t row = i * d;
        double sum = 0.0;
        for (uint32_t j = 0; j < d; ++j) sum += h[row + j] * y[j];
        hy[i] = sum;
        y_h_y += y[i] * sum;
      }
      const double c1 = (sy + y_h_y) * rho * rho;
      for (uint32_t i = 0; i < d; ++i) {
        const uint32_t row = i * d;
        const double si = s[i];
        const double hyi = hy[i];
        for (uint32_t j = 0; j < d; ++j) {
          h[row + j] += c1 * si * s[j] - rho * (hyi * s[j] + si * hy[j]);
        }
      }
    }
    const double df = fabs(f - f_new);
    f = f_new;
    for (uint32_t i = 0; i < d; ++i) g[i] = g_new[i];
    if (df < 1.0e-9) break;
  }
  for (uint32_t k = 0; k < lv.n_rot; ++k) {
    double phi = state_io[7 + k];
    phi = fmod(phi + kPi, 2.0 * kPi);
    if (phi < 0.0) phi += 2.0 * kPi;
    state_io[7 + k] = phi - kPi;
  }
  return f;
}

__device__ inline void random_initial_state_device(
    SplitMix64 &rng,
    const LigandView &lv,
    double *state,
    uint32_t sst) {
  for (uint32_t i = 0; i < sst; ++i) state[i] = 0.0;
  state[0] = rng.uniform(lv.box_center[0] - lv.box_half[0], lv.box_center[0] + lv.box_half[0]);
  state[1] = rng.uniform(lv.box_center[1] - lv.box_half[1], lv.box_center[1] + lv.box_half[1]);
  state[2] = rng.uniform(lv.box_center[2] - lv.box_half[2], lv.box_center[2] + lv.box_half[2]);
  double q[4];
  rng.random_quaternion(q);
  state[3] = q[0]; state[4] = q[1]; state[5] = q[2]; state[6] = q[3];
  for (uint32_t k = 0; k < lv.n_rot; ++k) state[7 + k] = rng.uniform(-kPi, kPi);
}

__device__ inline void mutate_state_device(
    const LigandView &lv,
    const double *state_in,
    SplitMix64 &rng,
    double gyration_radius,
    double *cand) {
  copy_state_slot(cand, state_in, 7u + lv.n_rot);
  const uint32_t n_rot = lv.n_rot;
  if (n_rot >= 6 && rng.next_f64() < 0.15) {
    for (int ax = 0; ax < 3; ++ax) {
      double v = cand[ax] + rng.uniform(-1.5, 1.5);
      const double lo = lv.box_center[ax] - lv.box_half[ax];
      const double hi = lv.box_center[ax] + lv.box_half[ax];
      if (v < lo) v = lo;
      if (v > hi) v = hi;
      cand[ax] = v;
    }
    double max_ang = 1.5 / (gyration_radius > 1.0 ? gyration_radius : 1.0);
    if (max_ang > 0.8) max_ang = 0.8;
    double axis[3];
    rng.random_unit_vec3(axis);
    const double angle = rng.uniform(-max_ang, max_ang);
    const double domega[3] = {axis[0] * angle, axis[1] * angle, axis[2] * angle};
    double qexp[4], qm[4], qn[4];
    quat_exp(domega, qexp);
    quat_mul(qexp, cand + 3, qm);
    quat_normalize(qm, qn);
    cand[3] = qn[0]; cand[4] = qn[1]; cand[5] = qn[2]; cand[6] = qn[3];
    const uint32_t k = rng.uniform_usize(n_rot);
    cand[7 + k] = rng.uniform(-kPi, kPi);
    return;
  }
  if (n_rot < 6) {
    const double low_rotor_draw = rng.next_f64();
    if (low_rotor_draw < kLowRotorConcertedProb) {
      for (int ax = 0; ax < 3; ++ax) {
        double v = cand[ax] + rng.uniform(
            -kLowRotorConcertedTranslation, kLowRotorConcertedTranslation);
        const double lo = lv.box_center[ax] - lv.box_half[ax];
        const double hi = lv.box_center[ax] + lv.box_half[ax];
        if (v < lo) v = lo;
        if (v > hi) v = hi;
        cand[ax] = v;
      }
      double max_ang = kLowRotorConcertedTranslation /
          (gyration_radius > 1.0 ? gyration_radius : 1.0);
      if (max_ang > kLowRotorConcertedMaxAngle) {
        max_ang = kLowRotorConcertedMaxAngle;
      }
      double axis[3];
      rng.random_unit_vec3(axis);
      const double angle = rng.uniform(-max_ang, max_ang);
      const double domega[3] = {axis[0] * angle, axis[1] * angle, axis[2] * angle};
      double qexp[4], qm[4], qn[4];
      quat_exp(domega, qexp);
      quat_mul(qexp, cand + 3, qm);
      quat_normalize(qm, qn);
      cand[3] = qn[0]; cand[4] = qn[1]; cand[5] = qn[2]; cand[6] = qn[3];
      return;
    } else if (low_rotor_draw <
               kLowRotorConcertedProb + kLowRotorFineLocalProb) {
      for (int ax = 0; ax < 3; ++ax) {
        double v = cand[ax] + rng.uniform(
            -kLowRotorFineLocalTranslation, kLowRotorFineLocalTranslation);
        const double lo = lv.box_center[ax] - lv.box_half[ax];
        const double hi = lv.box_center[ax] + lv.box_half[ax];
        if (v < lo) v = lo;
        if (v > hi) v = hi;
        cand[ax] = v;
      }
      double max_ang = kLowRotorFineLocalTranslation /
          (gyration_radius > 1.0 ? gyration_radius : 1.0);
      if (max_ang > kLowRotorFineLocalMaxAngle) {
        max_ang = kLowRotorFineLocalMaxAngle;
      }
      double axis[3];
      rng.random_unit_vec3(axis);
      const double angle = rng.uniform(-max_ang, max_ang);
      const double domega[3] = {axis[0] * angle, axis[1] * angle, axis[2] * angle};
      double qexp[4], qm[4], qn[4];
      quat_exp(domega, qexp);
      quat_mul(qexp, cand + 3, qm);
      quat_normalize(qm, qn);
      cand[3] = qn[0]; cand[4] = qn[1]; cand[5] = qn[2]; cand[6] = qn[3];
      return;
    }
  }
  const uint32_t n_groups = 2u + n_rot;
  const uint32_t choice = rng.uniform_usize(n_groups);
  if (choice == 0u) {
    for (int ax = 0; ax < 3; ++ax) {
      double v = cand[ax] + rng.uniform(-2.0, 2.0);
      const double lo = lv.box_center[ax] - lv.box_half[ax];
      const double hi = lv.box_center[ax] + lv.box_half[ax];
      if (v < lo) v = lo;
      if (v > hi) v = hi;
      cand[ax] = v;
    }
  } else if (choice == 1u) {
    double max_ang = 2.0 / (gyration_radius > 1.0 ? gyration_radius : 1.0);
    if (max_ang > kPi) max_ang = kPi;
    double axis[3];
    rng.random_unit_vec3(axis);
    const double angle = rng.uniform(-max_ang, max_ang);
    const double domega[3] = {axis[0] * angle, axis[1] * angle, axis[2] * angle};
    double qexp[4], qm[4], qn[4];
    quat_exp(domega, qexp);
    quat_mul(qexp, cand + 3, qm);
    quat_normalize(qm, qn);
    cand[3] = qn[0]; cand[4] = qn[1]; cand[5] = qn[2]; cand[6] = qn[3];
  } else {
    const uint32_t k = choice - 2u;
    if (k < n_rot) cand[7 + k] = rng.uniform(-kPi, kPi);
  }
}

__device__ inline double heavy_rmsd_local(
    const double *coords_a,
    const double *coords_b,
    const uint32_t *heavy_idx,
    uint32_t n_heavy) {
  double sum2 = 0.0;
  const uint32_t denom = n_heavy > 0 ? n_heavy : 1u;
  for (uint32_t hi = 0; hi < n_heavy; ++hi) {
    const uint32_t li = heavy_idx[hi];
    const double dx = coords_a[li * 3 + 0] - coords_b[li * 3 + 0];
    const double dy = coords_a[li * 3 + 1] - coords_b[li * 3 + 1];
    const double dz = coords_a[li * 3 + 2] - coords_b[li * 3 + 2];
    sum2 += dx * dx + dy * dy + dz * dz;
  }
  return sqrt(sum2 / (double)denom);
}

[[maybe_unused]] __device__ inline void insert_archive_device(
    const IlsKernelArgs &a,
    const LigandView &lv,
    const WalkerWorkspace &ws,
    const double *state,
    const double *coords,
    double energy,
    uint32_t worker_id,
    uint32_t step_id,
    double rmsd_cutoff) {
  const uint32_t cap = a.local_archive_cap;
  uint32_t count = *ws.arch_count;
  const uint32_t sst = a.sst;
  const size_t coords_len = (size_t)a.max_atoms * 3u;
  int nearest = -1;
  double nearest_r = 1.0e300;
  for (uint32_t e = 0; e < count; ++e) {
    const double r = heavy_rmsd_local(
        coords,
        ws.arch_coords + (size_t)e * coords_len,
        ws.heavy_idx,
        lv.n_heavy);
    if (r < rmsd_cutoff && r < nearest_r) {
      nearest_r = r;
      nearest = (int)e;
    }
  }
  if (nearest >= 0) {
    if (energy < ws.arch_energy[nearest]) {
      copy_state_slot(ws.arch_states + (size_t)nearest * sst, state, sst);
      for (size_t i = 0; i < coords_len; ++i) ws.arch_coords[(size_t)nearest * coords_len + i] = coords[i];
      ws.arch_energy[nearest] = energy;
      ws.arch_worker[nearest] = worker_id;
      ws.arch_step[nearest] = step_id;
    }
    return;
  }
  if (count < cap) {
    copy_state_slot(ws.arch_states + (size_t)count * sst, state, sst);
    for (size_t i = 0; i < coords_len; ++i) ws.arch_coords[(size_t)count * coords_len + i] = coords[i];
    ws.arch_energy[count] = energy;
    ws.arch_worker[count] = worker_id;
    ws.arch_step[count] = step_id;
    *ws.arch_count = count + 1u;
    return;
  }
  uint32_t worst = 0;
  for (uint32_t e = 1; e < count; ++e) {
    if (ws.arch_energy[e] > ws.arch_energy[worst]) worst = e;
  }
  if (energy < ws.arch_energy[worst]) {
    copy_state_slot(ws.arch_states + (size_t)worst * sst, state, sst);
    for (size_t i = 0; i < coords_len; ++i) ws.arch_coords[(size_t)worst * coords_len + i] = coords[i];
    ws.arch_energy[worst] = energy;
    ws.arch_worker[worst] = worker_id;
    ws.arch_step[worst] = step_id;
  }
}

// ---------------------------------------------------------------------------
// Kernels
// ---------------------------------------------------------------------------
__global__ void grid_radial_kernel(
    const float *rec_radius_f32,
    const uint8_t *rec_flags,
    uint32_t n_rt,
    const float *lig_radius_f32,
    const uint8_t *lig_flags,
    uint32_t n_lt,
    uint32_t n_bins,
    double r_on,
    double r_cut,
    double w_g1,
    double w_g2,
    double w_rep,
    double w_hyd,
    double w_hb,
    double soft_rep_scale,
    float *out_radial) {
  const uint64_t total = (uint64_t)n_rt * (uint64_t)n_lt * (uint64_t)n_bins;
  for (uint64_t idx = (uint64_t)blockIdx.x * blockDim.x + threadIdx.x; idx < total;
       idx += (uint64_t)gridDim.x * blockDim.x) {
    const uint32_t bin = (uint32_t)(idx % (uint64_t)n_bins);
    uint64_t tmp = idx / (uint64_t)n_bins;
    const uint32_t lt = (uint32_t)(tmp % (uint64_t)n_lt);
    const uint32_t rt = (uint32_t)(tmp / (uint64_t)n_lt);
    const double r = (double)bin * kRadialTableDr;
    float value = 0.0f;
    if (r < r_cut) {
      double ds_dummy = 0.0;
      const double s = switch_and_deriv_f64(r, r_on, r_cut, ds_dummy);
      const double r_rec = (double)rec_radius_f32[rt];
      const double r_lig = (double)lig_radius_f32[lt];
      const uint8_t rk = rec_flags[rt];
      const uint8_t lk = lig_flags[lt];
      const bool lk_hyd = (lk & 0x01u) != 0;
      const bool lk_don = (lk & 0x02u) != 0;
      const bool lk_acc = (lk & 0x04u) != 0;
      const bool rk_hyd = (rk & 0x01u) != 0;
      const bool rk_don = (rk & 0x02u) != 0;
      const bool rk_acc = (rk & 0x04u) != 0;
      const bool rk_metal = (rk & 0x08u) != 0;
      const bool is_hyd = lk_hyd && rk_hyd;
      const bool is_metal_hb = lk_acc && rk_metal;
      const bool is_l_don_r_acc = lk_don && rk_acc;
      const bool is_r_don_l_acc = lk_acc && rk_don && !rk_metal;
      const bool is_hb = is_metal_hb || is_l_don_r_acc || is_r_don_l_acc;
      const double d = r - (r_lig + r_rec);
      PairWeights w;
      w.w_g1 = w_g1; w.w_g2 = w_g2; w.w_rep = w_rep; w.w_hyd = w_hyd; w.w_hb = w_hb;
      w.soft_rep_scale = soft_rep_scale;
      double f_tot = 0.0, df_dd = 0.0;
      pair_base_terms_f64(d, is_hyd, is_hb, w, f_tot, df_dd);
      value = (float)(s * f_tot);
    }
    out_radial[idx] = value;
  }
}

// Coalesced register-accumulating tiled grid fill (Wave C).
// Grid: blockIdx.x = iz * ny_tiles + y_tile, blockIdx.y = lt * nx_tiles + x_tile.
// Each thread owns one fixed x column and TILE_Y contiguous y rows, accumulating
// contributions in f32 registers in ascending active-receptor-atom order (identical
// to the Rust f32 grid build), then applies the saturation cap and writes coalesced
// channel-major voxels once to VRAM.  No global read-modify-write traffic in the
// atom loop and no FP64 math on the hot path.
constexpr uint32_t kGridFillTileY = 8;

__global__ void grid_fill_kernel(
    const double *rec_x,
    const double *rec_y,
    const double *rec_z,
    const uint32_t *rec_type,
    uint32_t n_active,
    uint32_t n_rt,
    uint32_t n_lt,
    const float *radial,
    uint32_t n_bins,
    uint32_t nx,
    uint32_t ny,
    uint32_t nz,
    double origin_x_d,
    double origin_y_d,
    double origin_z_d,
    double spacing_d,
    double r_cut_d,
    uint32_t ny_tiles,
    uint32_t nx_tiles,
    float *channels) {
  (void)n_rt;
  (void)nx_tiles;
  const uint32_t bx = blockIdx.x;
  const uint32_t iz = bx / ny_tiles;
  const uint32_t y_tile = bx - iz * ny_tiles;
  const uint32_t x_tile = blockIdx.y;
  const uint32_t x = x_tile * 64u + threadIdx.x;
  if (x >= nx) return;
  const uint32_t y0 = y_tile * kGridFillTileY;
  if (y0 >= ny) return;
  const uint32_t n_rows = (y0 + kGridFillTileY < ny) ? kGridFillTileY : (ny - y0);
  const float inv_h_f = (float)(1.0 / spacing_d);
  const float inv_dr_f = (float)(1.0 / kRadialTableDr);
  const float r_cut_sq_f = (float)(r_cut_d * r_cut_d);
  const double r_cut_sq_d = r_cut_d * r_cut_d;
  const int max_bin = (int)n_bins - 2;
  const double zg = origin_z_d + (double)iz * spacing_d;
  const float spacing_f = (float)spacing_d;
  const float ox_f = (float)origin_x_d;
  const float xg_f = ox_f + (float)x * spacing_f;
  const double yg_base = origin_y_d + (double)y0 * spacing_d;
  const size_t channel_stride = (size_t)nx * (size_t)ny * (size_t)nz;
  for (uint32_t lt_base = 0; lt_base < n_lt; lt_base += 8u) {
    const uint32_t chunk = (n_lt - lt_base < 8u) ? (n_lt - lt_base) : 8u;
    float acc[8][8];
    #pragma unroll
    for (int r = 0; r < 8; ++r) {
      #pragma unroll
      for (int c = 0; c < 8; ++c) acc[r][c] = 0.0f;
    }
    for (uint32_t ai = 0; ai < n_active; ++ai) {
      const double dz = zg - rec_z[ai];
      const double dz2 = dz * dz;
      if (dz2 >= r_cut_sq_d) continue;
      const float rem_y = sqrtf((float)(r_cut_sq_d - dz2));
      const float ry = (float)rec_y[ai];
      const float oy = (float)origin_y_d;
      int iy_min = (int)ceilf((ry - rem_y - oy) * inv_h_f);
      if (iy_min < 0) iy_min = 0;
      if (iy_min > (int)ny - 1) iy_min = (int)ny - 1;
      int iy_max = (int)floorf((ry + rem_y - oy) * inv_h_f);
      if (iy_max > (int)ny - 1) iy_max = (int)ny - 1;
      if (iy_max < -1) iy_max = -1;
      if (iy_max < iy_min) continue;
      int lo = iy_min > (int)y0 ? iy_min : (int)y0;
      int hi = iy_max < (int)y0 + (int)n_rows - 1 ? iy_max : (int)y0 + (int)n_rows - 1;
      if (hi < lo) continue;
      const float dx = xg_f - (float)rec_x[ai];
      if (dx * dx >= r_cut_sq_f) continue;
      const uint32_t rt = rec_type[ai];
      const float *tbl_base = radial + ((size_t)rt * (size_t)n_lt + (size_t)lt_base) * (size_t)n_bins;
      const double *ry_p = rec_y + ai;
      for (int r = 0; r < 8; ++r) {
        if (r >= (int)n_rows) break;
        const int iy = (int)y0 + r;
        if (iy < lo || iy > hi) continue;
        const double dy = yg_base + (double)r * spacing_d - *ry_p;
        const double dzy2_d = dz2 + dy * dy;
        if (dzy2_d >= r_cut_sq_d) continue;
        const float dzy2 = (float)dzy2_d;
        const float r2 = fmaf(dx, dx, dzy2);
        if (r2 >= r_cut_sq_f) continue;
        const float rr = sqrtf(r2);
        const float pos = rr * inv_dr_f;
        int bin = (int)pos;
        if (bin > max_bin) bin = max_bin;
        if (bin < 0) bin = 0;
        const float frac = pos - (float)bin;
        for (int c = 0; c < 8; ++c) {
          if (c >= (int)chunk) break;
          const float *tbl = tbl_base + (size_t)c * (size_t)n_bins;
          const float v0 = tbl[bin];
          const float v1 = tbl[bin + 1];
          acc[r][c] += fmaf(frac, v1 - v0, v0);
        }
      }
    }
    for (int c = 0; c < 8; ++c) {
      if (c >= (int)chunk) break;
      float *channel = channels + (size_t)(lt_base + (uint32_t)c) * channel_stride +
                       (size_t)iz * (size_t)ny * (size_t)nx;
      for (int r = 0; r < 8; ++r) {
        if (r >= (int)n_rows) break;
        float v = acc[r][c];
        if ((double)v > kCapStart) {
          const double excess = ((double)v - kCapStart) / kCapSpan;
          v = (float)(kCapStart + kCapSpan * tanh(excess));
        }
        channel[(size_t)(y0 + (uint32_t)r) * (size_t)nx + (size_t)x] = v;
      }
    }
  }
}

struct CoopControl {
  double lane_energy[64];
  double energy;
  double bfgs_f;
  double f_new;
  double alpha;
  double dg;
  uint32_t stop;
  uint32_t ls_acc;
  uint32_t steep_acc;
  uint32_t fail;
  uint32_t df_stop;
  uint32_t bfgs_evals;
};

__device__ inline void quat_to_mat3_f32(const float q_in[4], float m[9]) {
  float n2 = q_in[0] * q_in[0] + q_in[1] * q_in[1] + q_in[2] * q_in[2] + q_in[3] * q_in[3];
  float inv = (n2 > 1.0e-30f) ? rsqrtf(n2) : 0.0f;
  float w = q_in[0] * inv, x = q_in[1] * inv, y = q_in[2] * inv, z = q_in[3] * inv;
  if (n2 <= 1.0e-30f) { w = 1.0f; x = y = z = 0.0f; }
  const float xx = x * x, yy = y * y, zz = z * z;
  const float xy = x * y, xz = x * z, yz = y * z;
  const float wx = w * x, wy = w * y, wz = w * z;
  m[0] = 1.0f - 2.0f * (yy + zz); m[1] = 2.0f * (xy - wz); m[2] = 2.0f * (xz + wy);
  m[3] = 2.0f * (xy + wz); m[4] = 1.0f - 2.0f * (xx + zz); m[5] = 2.0f * (yz - wx);
  m[6] = 2.0f * (xz - wy); m[7] = 2.0f * (yz + wx); m[8] = 1.0f - 2.0f * (xx + yy);
}

__device__ inline void mat3_mul_vec_f32(const float m[9], const float v[3], float out[3]) {
  out[0] = m[0] * v[0] + m[1] * v[1] + m[2] * v[2];
  out[1] = m[3] * v[0] + m[4] * v[1] + m[5] * v[2];
  out[2] = m[6] * v[0] + m[7] * v[1] + m[8] * v[2];
}

__device__ inline void mat3_mul_mat_f32(const float a[9], const float b[9], float out[9]) {
  for (int r = 0; r < 3; ++r) {
    for (int c = 0; c < 3; ++c) {
      out[r * 3 + c] = a[r * 3 + 0] * b[0 * 3 + c] +
                       a[r * 3 + 1] * b[1 * 3 + c] +
                       a[r * 3 + 2] * b[2 * 3 + c];
    }
  }
}

__device__ inline void rodrigues_mat3_f32(const float axis[3], float angle, float m[9]) {
  const float s = sinf(angle);
  const float c = cosf(angle);
  const float omc = 1.0f - c;
  const float ux = axis[0], uy = axis[1], uz = axis[2];
  m[0] = c + ux * ux * omc;
  m[1] = ux * uy * omc - uz * s;
  m[2] = ux * uz * omc + uy * s;
  m[3] = uy * ux * omc + uz * s;
  m[4] = c + uy * uy * omc;
  m[5] = uy * uz * omc - ux * s;
  m[6] = uz * ux * omc - uy * s;
  m[7] = uz * uy * omc + ux * s;
  m[8] = c + uz * uz * omc;
}

__device__ inline void cross3f(float ax, float ay, float az, float bx, float by, float bz, float out[3]) {
  out[0] = ay * bz - az * by;
  out[1] = az * bx - ax * bz;
  out[2] = ax * by - ay * bx;
}

struct CoopWS {
  float *coords, *ref_local, *cart_grad;
  float *r_nodes, *o_nodes, *u_axes, *forces, *torques;
  uint32_t *heavy_idx;
  float *h_inv, *vec;
  double *states;
  double *arch_states, *arch_coords, *arch_energy;
  uint32_t *arch_worker, *arch_step, *arch_count, *eval_count;
  float *pair_coeff_f;
  uint32_t *incidence_offsets, *incidence_entries, *atom_to_heavy;
  uint32_t *level_offsets, *level_nodes, *max_depth;
  uint32_t *m_level_offsets, *m_level_nodes, *m_node_parent, *m_node_axis_a, *m_node_axis_b;
  uint32_t *m_heavy_node, *m_node_heavy_offsets, *m_node_heavy_atoms, *m_max_depth;
  float *m_heavy_torque;
};

__device__ inline CoopWS make_coopws(
    const IlsKernelArgs &a, uint32_t wg,
    float *s_coords, float *s_ref, float *s_grad,
    float *s_rnodes, float *s_onodes, float *s_uaxes,
    float *s_forces, float *s_torques, uint32_t *s_heavy_idx) {
  WalkerWorkspace w = make_workspace(a, wg);
  CoopWS ws;
  ws.coords = s_coords;
  ws.ref_local = s_ref;
  ws.cart_grad = s_grad;
  ws.r_nodes = s_rnodes;
  ws.o_nodes = s_onodes;
  ws.u_axes = s_uaxes;
  ws.forces = s_forces;
  ws.torques = s_torques;
  ws.heavy_idx = s_heavy_idx;
  ws.h_inv = nullptr;
  ws.vec = nullptr;
  ws.states = nullptr;
  ws.arch_states = w.arch_states;
  ws.arch_coords = w.arch_coords;
  ws.arch_energy = w.arch_energy;
  ws.arch_worker = w.arch_worker;
  ws.arch_step = w.arch_step;
  ws.arch_count = w.arch_count;
  ws.eval_count = w.eval_count;
  ws.pair_coeff_f = reinterpret_cast<float *>(w.pair_coeff);
  ws.incidence_offsets = w.incidence_offsets;
  ws.incidence_entries = w.incidence_entries;
  ws.atom_to_heavy = w.atom_to_heavy;
  ws.level_offsets = w.level_offsets;
  ws.level_nodes = w.level_nodes;
  ws.max_depth = w.max_depth;
  return ws;
}

__device__ inline void fk_heavy_coop_f32(
    const LigandView &lv, const double *state, const CoopWS &ws) {
  const uint32_t tid = threadIdx.x;
  if (tid == 0) {
    float q[4] = {(float)state[3], (float)state[4], (float)state[5], (float)state[6]};
    float r0[9];
    quat_to_mat3_f32(q, r0);
    for (int i = 0; i < 9; ++i) ws.r_nodes[i] = r0[i];
    ws.o_nodes[0] = (float)state[0];
    ws.o_nodes[1] = (float)state[1];
    ws.o_nodes[2] = (float)state[2];
  }
  __syncthreads();
  const uint32_t maxd = *ws.m_max_depth;
  for (uint32_t d = 1u; d <= maxd; ++d) {
    const uint32_t begin = ws.m_level_offsets[d];
    const uint32_t end = ws.m_level_offsets[d + 1u];
    for (uint32_t j = begin + tid; j < end; j += blockDim.x) {
      const uint32_t u = ws.m_level_nodes[j];
      const uint32_t p = ws.m_node_parent[u];
      const float *rp = ws.r_nodes + (size_t)p * 9u;
      const float *op = ws.o_nodes + (size_t)p * 3u;
      const uint32_t aa = ws.m_node_axis_a[u];
      const uint32_t ab = ws.m_node_axis_b[u];
      const float va[3] = {ws.ref_local[aa * 3 + 0], ws.ref_local[aa * 3 + 1], ws.ref_local[aa * 3 + 2]};
      const float vb[3] = {ws.ref_local[ab * 3 + 0], ws.ref_local[ab * 3 + 1], ws.ref_local[ab * 3 + 2]};
      float rva[3], rvb[3], pa[3], pb[3], dv[3];
      mat3_mul_vec_f32(rp, va, rva);
      mat3_mul_vec_f32(rp, vb, rvb);
      for (int k = 0; k < 3; ++k) {
        pa[k] = rva[k] + op[k];
        pb[k] = rvb[k] + op[k];
        dv[k] = pb[k] - pa[k];
      }
      const float d2 = dv[0] * dv[0] + dv[1] * dv[1] + dv[2] * dv[2];
      const float inv_len = 1.0f / sqrtf(d2);
      const float u_hat[3] = {dv[0] * inv_len, dv[1] * inv_len, dv[2] * inv_len};
      float *ua = ws.u_axes + (size_t)u * 3u;
      ua[0] = u_hat[0]; ua[1] = u_hat[1]; ua[2] = u_hat[2];
      float r_rel[9];
      rodrigues_mat3_f32(u_hat, (float)state[7 + (u - 1)], r_rel);
      float ru[9];
      mat3_mul_mat_f32(r_rel, rp, ru);
      const float op_minus_pa[3] = {op[0] - pa[0], op[1] - pa[1], op[2] - pa[2]};
      float rot_delta[3];
      mat3_mul_vec_f32(r_rel, op_minus_pa, rot_delta);
      const float ou[3] = {pa[0] + rot_delta[0], pa[1] + rot_delta[1], pa[2] + rot_delta[2]};
      float *ru_dst = ws.r_nodes + (size_t)u * 9u;
      float *ou_dst = ws.o_nodes + (size_t)u * 3u;
      for (int i = 0; i < 9; ++i) ru_dst[i] = ru[i];
      ou_dst[0] = ou[0]; ou_dst[1] = ou[1]; ou_dst[2] = ou[2];
    }
    __syncthreads();
  }
  for (uint32_t hi = tid; hi < lv.n_heavy; hi += blockDim.x) {
    const uint32_t li = ws.heavy_idx[hi];
    const uint32_t u = ws.m_heavy_node[hi];
    const float *ru = ws.r_nodes + (size_t)u * 9u;
    const float *ou = ws.o_nodes + (size_t)u * 3u;
    const float v[3] = {ws.ref_local[li * 3 + 0], ws.ref_local[li * 3 + 1], ws.ref_local[li * 3 + 2]};
    float rv[3];
    mat3_mul_vec_f32(ru, v, rv);
    ws.coords[li * 3 + 0] = rv[0] + ou[0];
    ws.coords[li * 3 + 1] = rv[1] + ou[1];
    ws.coords[li * 3 + 2] = rv[2] + ou[2];
  }
  __syncthreads();
}

__device__ inline void fk_full_f32_lane0(
    const LigandView &lv, const double *state, const CoopWS &ws) {
  float q[4] = {(float)state[3], (float)state[4], (float)state[5], (float)state[6]};
  float r0[9];
  quat_to_mat3_f32(q, r0);
  for (int i = 0; i < 9; ++i) ws.r_nodes[i] = r0[i];
  ws.o_nodes[0] = (float)state[0]; ws.o_nodes[1] = (float)state[1]; ws.o_nodes[2] = (float)state[2];
  for (uint32_t u = 0; u < lv.n_nodes; ++u) {
    if (u > 0) {
      const uint32_t gnode = lv.node_base + u;
      const uint32_t p = lv.node_parent[gnode] - lv.node_base;
      const float *rp = ws.r_nodes + (size_t)p * 9u;
      const float *op = ws.o_nodes + (size_t)p * 3u;
      const uint32_t aa = lv.node_axis_a[gnode] - lv.atom_base;
      const uint32_t ab = lv.node_axis_b[gnode] - lv.atom_base;
      const float va[3] = {ws.ref_local[aa * 3 + 0], ws.ref_local[aa * 3 + 1], ws.ref_local[aa * 3 + 2]};
      const float vb[3] = {ws.ref_local[ab * 3 + 0], ws.ref_local[ab * 3 + 1], ws.ref_local[ab * 3 + 2]};
      float rva[3], rvb[3], pa[3], pb[3], dv[3];
      mat3_mul_vec_f32(rp, va, rva);
      mat3_mul_vec_f32(rp, vb, rvb);
      for (int k = 0; k < 3; ++k) { pa[k] = rva[k] + op[k]; pb[k] = rvb[k] + op[k]; dv[k] = pb[k] - pa[k]; }
      const float d2 = dv[0] * dv[0] + dv[1] * dv[1] + dv[2] * dv[2];
      const float inv_len = 1.0f / sqrtf(d2);
      const float u_hat[3] = {dv[0] * inv_len, dv[1] * inv_len, dv[2] * inv_len};
      ws.u_axes[u * 3 + 0] = u_hat[0]; ws.u_axes[u * 3 + 1] = u_hat[1]; ws.u_axes[u * 3 + 2] = u_hat[2];
      float r_rel[9];
      rodrigues_mat3_f32(u_hat, (float)state[7 + (u - 1)], r_rel);
      float ru[9];
      mat3_mul_mat_f32(r_rel, rp, ru);
      const float op_minus_pa[3] = {op[0] - pa[0], op[1] - pa[1], op[2] - pa[2]};
      float rot_delta[3];
      mat3_mul_vec_f32(r_rel, op_minus_pa, rot_delta);
      for (int i = 0; i < 9; ++i) ws.r_nodes[(size_t)u * 9u + i] = ru[i];
      ws.o_nodes[u * 3 + 0] = pa[0] + rot_delta[0];
      ws.o_nodes[u * 3 + 1] = pa[1] + rot_delta[1];
      ws.o_nodes[u * 3 + 2] = pa[2] + rot_delta[2];
    }
    const uint32_t gnode = lv.node_base + u;
    const float *ru = ws.r_nodes + (size_t)u * 9u;
    const float *ou = ws.o_nodes + (size_t)u * 3u;
    const uint32_t begin = lv.node_atom_offsets[gnode];
    const uint32_t end = lv.node_atom_offsets[gnode + 1u];
    for (uint32_t idx = begin; idx < end; ++idx) {
      const uint32_t li = lv.node_atom_indices[idx] - lv.atom_base;
      const float v[3] = {ws.ref_local[li * 3 + 0], ws.ref_local[li * 3 + 1], ws.ref_local[li * 3 + 2]};
      float rv[3];
      mat3_mul_vec_f32(ru, v, rv);
      ws.coords[li * 3 + 0] = rv[0] + ou[0];
      ws.coords[li * 3 + 1] = rv[1] + ou[1];
      ws.coords[li * 3 + 2] = rv[2] + ou[2];
    }
  }
}

__device__ inline double eval_heavy_atom_coop_f32(
    const IlsKernelArgs &a, const LigandView &lv, const CoopWS &ws, uint32_t hi) {
  const uint32_t li = ws.heavy_idx[hi];
  const float px = ws.coords[li * 3 + 0];
  const float py = ws.coords[li * 3 + 1];
  const float pz = ws.coords[li * 3 + 2];
  const uint32_t lt = (uint32_t)lv.lig_type_of_heavy[lv.heavy_base + hi];
  const uint32_t nx = (uint32_t)a.gx, ny = (uint32_t)a.gy, nz = (uint32_t)a.gz;
  const uint32_t nvox = nx * ny * nz;
  const float *vals = a.grid_channels + (size_t)lt * nvox;
  const float inv_h = (float)a.g_inv_h;
  const float spacing = (float)a.g_spacing;
  const float ox = (float)a.g_ox, oy = (float)a.g_oy, oz = (float)a.g_oz;
  const float max_x = (float)a.g_max_x, max_y = (float)a.g_max_y, max_z = (float)a.g_max_z;
  float gsx = 0.0f, gsy = 0.0f, gsz = 0.0f;
  double energy = 0.0;
  const float gx_raw = (px - ox) * inv_h;
  const float gy_raw = (py - oy) * inv_h;
  const float gz_raw = (pz - oz) * inv_h;
  if (gx_raw >= 0.0f && gx_raw < max_x && gy_raw >= 0.0f && gy_raw < max_y && gz_raw >= 0.0f && gz_raw < max_z) {
    int ix = (int)gx_raw; if (ix > a.gx - 2) ix = a.gx - 2;
    int iy = (int)gy_raw; if (iy > a.gy - 2) iy = a.gy - 2;
    int iz = (int)gz_raw; if (iz > a.gz - 2) iz = a.gz - 2;
    const float fx = gx_raw - (float)ix;
    const float fy = gy_raw - (float)iy;
    const float fz = gz_raw - (float)iz;
    const size_t stride_y = (size_t)nx;
    const size_t stride_z = (size_t)ny * (size_t)nx;
    const size_t i000 = (size_t)iz * stride_z + (size_t)iy * stride_y + (size_t)ix;
    const size_t i010 = i000 + stride_y;
    const size_t i001 = i000 + stride_z;
    const size_t i011 = i001 + stride_y;
    const float a0 = vals[i000], a1 = vals[i010], a2 = vals[i001], a3 = vals[i011];
    const float b0 = vals[i000 + 1], b1 = vals[i010 + 1], b2 = vals[i001 + 1], b3 = vals[i011 + 1];
    const float dx0 = b0 - a0, dx1 = b1 - a1, dx2 = b2 - a2, dx3 = b3 - a3;
    const float cx0 = fmaf(fx, dx0, a0), cx1 = fmaf(fx, dx1, a1);
    const float cx2 = fmaf(fx, dx2, a2), cx3 = fmaf(fx, dx3, a3);
    const float dy0 = cx1 - cx0, dy1 = cx3 - cx2;
    const float c0 = fmaf(fy, dy0, cx0), c1 = fmaf(fy, dy1, cx2);
    const float dz = c1 - c0;
    const float v = fmaf(fz, dz, c0);
    energy += (double)v;
    const float gx0 = fmaf(fy, dx1 - dx0, dx0), gx1 = fmaf(fy, dx3 - dx2, dx2);
    gsx = fmaf(fz, gx1 - gx0, gx0) * inv_h;
    gsy = fmaf(fz, dy1 - dy0, dy0) * inv_h;
    gsz = dz * inv_h;
  } else {
    float out_e = 0.0f;
    float out_g[3] = {0.0f, 0.0f, 0.0f};
    bool clamp_x = false, clamp_y = false, clamp_z = false;
    float gx = gx_raw, gy = gy_raw, gz = gz_raw;
    if (gx_raw < 0.0f) {
      const float dd = px - ox; out_e += 50.0f * dd * dd; out_g[0] = 100.0f * dd; clamp_x = true; gx = 0.0f;
    } else if (gx_raw >= max_x) {
      const float dd = px - (ox + max_x * spacing); out_e += 50.0f * dd * dd; out_g[0] = 100.0f * dd; clamp_x = true; gx = max_x - 1.0e-6f;
    }
    if (gy_raw < 0.0f) {
      const float dd = py - oy; out_e += 50.0f * dd * dd; out_g[1] = 100.0f * dd; clamp_y = true; gy = 0.0f;
    } else if (gy_raw >= max_y) {
      const float dd = py - (oy + max_y * spacing); out_e += 50.0f * dd * dd; out_g[1] = 100.0f * dd; clamp_y = true; gy = max_y - 1.0e-6f;
    }
    if (gz_raw < 0.0f) {
      const float dd = pz - oz; out_e += 50.0f * dd * dd; out_g[2] = 100.0f * dd; clamp_z = true; gz = 0.0f;
    } else if (gz_raw >= max_z) {
      const float dd = pz - (oz + max_z * spacing); out_e += 50.0f * dd * dd; out_g[2] = 100.0f * dd; clamp_z = true; gz = max_z - 1.0e-6f;
    }
    int ix = (int)floorf(gx); if (ix > a.gx - 2) ix = a.gx - 2; if (ix < 0) ix = 0;
    int iy = (int)floorf(gy); if (iy > a.gy - 2) iy = a.gy - 2; if (iy < 0) iy = 0;
    int iz = (int)floorf(gz); if (iz > a.gz - 2) iz = a.gz - 2; if (iz < 0) iz = 0;
    const float fx = gx - (float)ix, fy = gy - (float)iy, fz = gz - (float)iz;
    const size_t stride_y = (size_t)nx;
    const size_t stride_z = (size_t)ny * (size_t)nx;
    const size_t i000 = (size_t)iz * stride_z + (size_t)iy * stride_y + (size_t)ix;
    const size_t i010 = i000 + stride_y, i001 = i000 + stride_z, i011 = i001 + stride_y;
    const float a0 = vals[i000], a1 = vals[i010], a2 = vals[i001], a3 = vals[i011];
    const float b0 = vals[i000 + 1], b1 = vals[i010 + 1], b2 = vals[i001 + 1], b3 = vals[i011 + 1];
    const float dx0 = b0 - a0, dx1 = b1 - a1, dx2 = b2 - a2, dx3 = b3 - a3;
    const float cx0 = fmaf(fx, dx0, a0), cx1 = fmaf(fx, dx1, a1);
    const float cx2 = fmaf(fx, dx2, a2), cx3 = fmaf(fx, dx3, a3);
    const float dy0 = cx1 - cx0, dy1 = cx3 - cx2;
    const float c0 = fmaf(fy, dy0, cx0), c1 = fmaf(fy, dy1, cx2);
    const float dz = c1 - c0;
    const float v = fmaf(fz, dz, c0);
    energy += (double)(v + out_e);
    if (clamp_x) gsx = out_g[0];
    else {
      const float gx0 = fmaf(fy, dx1 - dx0, dx0), gx1 = fmaf(fy, dx3 - dx2, dx2);
      gsx = fmaf(fz, gx1 - gx0, gx0) * inv_h;
    }
    if (clamp_y) gsy = out_g[1];
    else gsy = fmaf(fz, dy1 - dy0, dy0) * inv_h;
    if (clamp_z) gsz = out_g[2];
    else gsz = dz * inv_h;
  }
  float gpx = 0.0f, gpy = 0.0f, gpz = 0.0f;
  if (a.p_w_core > 0.0 && a.p_natoms > 0) {
    const int cx = (int)floorf((px - (float)a.pox) * (float)a.pinv_cell);
    const int cy = (int)floorf((py - (float)a.poy) * (float)a.pinv_cell);
    const int cz = (int)floorf((pz - (float)a.poz) * (float)a.pinv_cell);
    const float l_vdw = lv.lig_heavy_vdw[lv.heavy_base + hi];
    const float core_ratio = (float)a.p_core_ratio;
    const float w_core = (float)a.p_w_core;
    if (a.pauli_nbr_offsets != nullptr && a.pauli_nbr_atoms != nullptr &&
        cx >= 0 && cx < a.pnx && cy >= 0 && cy < a.pny && cz >= 0 && cz < a.pnz) {
      const uint32_t cid = (uint32_t)(((uint64_t)cz * (uint64_t)a.pny + (uint64_t)cy) * (uint64_t)a.pnx + (uint64_t)cx);
      const uint32_t nbegin = a.pauli_nbr_offsets[cid];
      const uint32_t nend = a.pauli_nbr_offsets[cid + 1u];
      const float4 *nbr = reinterpret_cast<const float4 *>(a.pauli_nbr_atoms);
      uint32_t idx = nbegin;
      for (; idx + 3u < nend; idx += 4u) {
        const float4 r0 = nbr[idx + 0u];
        const float4 r1 = nbr[idx + 1u];
        const float4 r2v = nbr[idx + 2u];
        const float4 r3 = nbr[idx + 3u];
        const float4 batch[4] = {r0, r1, r2v, r3};
        #pragma unroll
        for (int bi = 0; bi < 4; ++bi) {
          const float4 ra = batch[bi];
          const float ux = px - ra.x, uy = py - ra.y, uz = pz - ra.z;
          const float r_core = core_ratio * (l_vdw + ra.w);
          const float r2 = ux * ux + uy * uy + uz * uz;
          if (r2 >= r_core * r_core) continue;
          const float r = sqrtf(r2);
          const float pen = r_core - r;
          energy += (double)(w_core * pen * pen);
          if (r > 1.0e-6f) {
            const float coeff = (-2.0f * w_core * pen) / r;
            gpx += coeff * ux; gpy += coeff * uy; gpz += coeff * uz;
          }
        }
      }
      for (; idx < nend; ++idx) {
        const float4 ra = nbr[idx];
        const float ux = px - ra.x, uy = py - ra.y, uz = pz - ra.z;
        const float r_core = core_ratio * (l_vdw + ra.w);
        const float r2 = ux * ux + uy * uy + uz * uz;
        if (r2 >= r_core * r_core) continue;
        const float r = sqrtf(r2);
        const float pen = r_core - r;
        energy += (double)(w_core * pen * pen);
        if (r > 1.0e-6f) {
          const float coeff = (-2.0f * w_core * pen) / r;
          gpx += coeff * ux; gpy += coeff * uy; gpz += coeff * uz;
        }
      }
    } else {
      int z0 = cz - 1; if (z0 < 0) z0 = 0;
      int z1 = cz + 1; if (z1 > a.pnz - 1) z1 = a.pnz - 1;
      int y0 = cy - 1; if (y0 < 0) y0 = 0;
      int y1 = cy + 1; if (y1 > a.pny - 1) y1 = a.pny - 1;
      int x0 = cx - 1; if (x0 < 0) x0 = 0;
      int x1 = cx + 1; if (x1 > a.pnx - 1) x1 = a.pnx - 1;
      if (z0 <= z1 && y0 <= y1 && x0 <= x1) {
        const int stride_y = a.pnx;
        for (int zz = z0; zz <= z1; ++zz) {
          for (int yy = y0; yy <= y1; ++yy) {
            const size_t zy_off = (size_t)zz * (size_t)a.pny * (size_t)a.pnx + (size_t)yy * (size_t)stride_y;
            const uint32_t start = a.pauli_offsets[zy_off + (size_t)x0];
            const uint32_t end = a.pauli_offsets[zy_off + (size_t)x1 + 1];
            for (uint32_t idx = start; idx < end; ++idx) {
              const float rx = (float)a.pauli_atoms[(size_t)idx * 4u + 0];
              const float ry = (float)a.pauli_atoms[(size_t)idx * 4u + 1];
              const float rz = (float)a.pauli_atoms[(size_t)idx * 4u + 2];
              const float rv = (float)a.pauli_atoms[(size_t)idx * 4u + 3];
              const float ux = px - rx, uy = py - ry, uz = pz - rz;
              const float r_core = core_ratio * (l_vdw + rv);
              const float r2 = ux * ux + uy * uy + uz * uz;
              if (r2 >= r_core * r_core) continue;
              const float r = sqrtf(r2);
              const float pen = r_core - r;
              energy += (double)(w_core * pen * pen);
              if (r > 1.0e-6f) {
                const float coeff = (-2.0f * w_core * pen) / r;
                gpx += coeff * ux; gpy += coeff * uy; gpz += coeff * uz;
              }
            }
          }
        }
      }
    }
  }
  float gx_tot = gsx + gpx, gy_tot = gsy + gpy, gz_tot = gsz + gpz;
  const float bcf = (float)lv.box_center[0], bcy = (float)lv.box_center[1], bcz = (float)lv.box_center[2];
  const float bhf = (float)lv.box_half[0], bhy = (float)lv.box_half[1], bhz = (float)lv.box_half[2];
  const float bc[3] = {bcf, bcy, bcz};
  const float bh[3] = {bhf, bhy, bhz};
  const float pp[3] = {px, py, pz};
  for (int axis = 0; axis < 3; ++axis) {
    const float delta = pp[axis] - bc[axis];
    const float excess = fabsf(delta) - bh[axis];
    if (excess > 0.0f) {
      energy += (double)(excess * excess);
      const float add = 2.0f * excess * (delta >= 0.0f ? 1.0f : -1.0f);
      if (axis == 0) gx_tot += add; else if (axis == 1) gy_tot += add; else gz_tot += add;
    }
  }
  ws.cart_grad[li * 3 + 0] = gx_tot;
  ws.cart_grad[li * 3 + 1] = gy_tot;
  ws.cart_grad[li * 3 + 2] = gz_tot;
  return energy;
}

__device__ inline void eval_from_coords_coop_f32(
    const IlsKernelArgs &a, const LigandView &lv, const CoopWS &ws,
    const double *state, float *qgrad, CoopControl *ctrl) {
  const uint32_t tid = threadIdx.x;
  fk_heavy_coop_f32(lv, state, ws);
  double e_lane = 0.0;
  for (uint32_t hi = tid; hi < lv.n_heavy; hi += blockDim.x) {
    e_lane += eval_heavy_atom_coop_f32(a, lv, ws, hi);
  }
  for (uint32_t p = lv.internal_begin + tid; p < lv.internal_end; p += blockDim.x) {
    const uint32_t li = lv.internal_pair_i[p] - lv.atom_base;
    const uint32_t lk = lv.internal_pair_j[p] - lv.atom_base;
    const float ux = ws.coords[li * 3 + 0] - ws.coords[lk * 3 + 0];
    const float uy = ws.coords[li * 3 + 1] - ws.coords[lk * 3 + 1];
    const float uz = ws.coords[li * 3 + 2] - ws.coords[lk * 3 + 2];
    const float r2 = fmaf(ux, ux, fmaf(uy, uy, uz * uz));
    float coeff = 0.0f;
    if (r2 < lv.r_cut_sq) {
      const float r = sqrtf(r2);
      const float pos = r * lv.inv_dr;
      uint32_t bin = (uint32_t)pos;
      if (bin > lv.max_bin) bin = lv.max_bin;
      const float frac = pos - (float)bin;
      const uint32_t idx = lv.internal_pair_table_base[p] + bin;
      const float e0 = lv.table_e[idx], e1 = lv.table_e[idx + 1];
      const float g0 = lv.table_de[idx], g1 = lv.table_de[idx + 1];
      // Exact Rust ils_search.rs FastInternalTable F32 branch linear formula
      const float e_val = fmaf(frac, e1 - e0, e0);
      const float de_val = fmaf(frac, g1 - g0, g0);
      e_lane += (double)e_val;
      if (r > 1.0e-6f) coeff = de_val / r;
    }
    ws.pair_coeff_f[p - lv.internal_begin] = coeff;
  }
  for (uint32_t p = lv.pair14_begin + tid; p < lv.pair14_end; p += blockDim.x) {
    const uint32_t li = lv.pair14_i[p] - lv.atom_base;
    const uint32_t lk = lv.pair14_j[p] - lv.atom_base;
    const float ux = ws.coords[li * 3 + 0] - ws.coords[lk * 3 + 0];
    const float uy = ws.coords[li * 3 + 1] - ws.coords[lk * 3 + 1];
    const float uz = ws.coords[li * 3 + 2] - ws.coords[lk * 3 + 2];
    const float r2 = ux * ux + uy * uy + uz * uz;
    const float r_core = lv.pair14_r_core[p];
    const float w_core = (float)a.p_w_core;
    float coeff = 0.0f;
    if (r2 < r_core * r_core) {
      const float r = sqrtf(r2);
      const float pen = r_core - r;
      e_lane += (double)(w_core * pen * pen);
      if (r > 1.0e-6f) coeff = (-2.0f * w_core * pen) / r;
    }
    ws.pair_coeff_f[(size_t)a.max_internal_pairs + (p - lv.pair14_begin)] = coeff;
  }
  if (tid < 64u) ctrl->lane_energy[tid] = e_lane;
  __syncthreads();
  for (uint32_t hi = tid; hi < lv.n_heavy; hi += blockDim.x) {
    const uint32_t li = ws.heavy_idx[hi];
    float gx = ws.cart_grad[li * 3 + 0];
    float gy = ws.cart_grad[li * 3 + 1];
    float gz = ws.cart_grad[li * 3 + 2];
    const uint32_t ebegin = ws.incidence_offsets[hi];
    const uint32_t eend = ws.incidence_offsets[hi + 1u];
    uint32_t ei = ebegin;
    for (; ei + 3u < eend; ei += 4u) {
      const uint32_t encs[4] = {
          ws.incidence_entries[ei + 0u], ws.incidence_entries[ei + 1u],
          ws.incidence_entries[ei + 2u], ws.incidence_entries[ei + 3u]};
      #pragma unroll
      for (int bi = 0; bi < 4; ++bi) {
        const uint32_t enc = encs[bi];
        const uint32_t partner = enc & 0xFFu;
        const uint32_t coeff_idx = (enc >> 8u) & 0xFFFFFu;
        const float coeff = ws.pair_coeff_f[coeff_idx];
        if (coeff == 0.0f) continue;
        const float ux = ws.coords[li * 3 + 0] - ws.coords[partner * 3 + 0];
        const float uy = ws.coords[li * 3 + 1] - ws.coords[partner * 3 + 1];
        const float uz = ws.coords[li * 3 + 2] - ws.coords[partner * 3 + 2];
        gx += coeff * ux; gy += coeff * uy; gz += coeff * uz;
      }
    }
    for (; ei < eend; ++ei) {
      const uint32_t enc = ws.incidence_entries[ei];
      const uint32_t partner = enc & 0xFFu;
      const uint32_t coeff_idx = (enc >> 8u) & 0xFFFFFu;
      const float coeff = ws.pair_coeff_f[coeff_idx];
      if (coeff == 0.0f) continue;
      const float ux = ws.coords[li * 3 + 0] - ws.coords[partner * 3 + 0];
      const float uy = ws.coords[li * 3 + 1] - ws.coords[partner * 3 + 1];
      const float uz = ws.coords[li * 3 + 2] - ws.coords[partner * 3 + 2];
      gx += coeff * ux; gy += coeff * uy; gz += coeff * uz;
    }
    ws.cart_grad[li * 3 + 0] = gx;
    ws.cart_grad[li * 3 + 1] = gy;
    ws.cart_grad[li * 3 + 2] = gz;
    float tc[3];
    cross3f(ws.coords[li * 3 + 0], ws.coords[li * 3 + 1], ws.coords[li * 3 + 2], gx, gy, gz, tc);
    ws.m_heavy_torque[hi * 3 + 0] = tc[0];
    ws.m_heavy_torque[hi * 3 + 1] = tc[1];
    ws.m_heavy_torque[hi * 3 + 2] = tc[2];
  }
  __syncthreads();
  if (tid == 0) {
    double total = 0.0;
    #pragma unroll
    for (uint32_t lane = 0; lane < 64u; ++lane) total += ctrl->lane_energy[lane];
    ctrl->energy = total;
  }
  // Projection: per-node deterministic sums in original atom order (torques fused in incidence loop).
  float *forces = ws.forces;
  float *torques = ws.torques;
  for (uint32_t u = tid; u < lv.n_nodes; u += blockDim.x) {
    const uint32_t begin = ws.m_node_heavy_offsets[u];
    const uint32_t end = ws.m_node_heavy_offsets[u + 1u];
    float f0 = 0.0f, f1 = 0.0f, f2 = 0.0f;
    float m0 = 0.0f, m1 = 0.0f, m2 = 0.0f;
    for (uint32_t idx = begin; idx < end; ++idx) {
      const uint32_t hi = ws.m_node_heavy_atoms[idx];
      const uint32_t li = ws.heavy_idx[hi];
      f0 += ws.cart_grad[li * 3 + 0];
      f1 += ws.cart_grad[li * 3 + 1];
      f2 += ws.cart_grad[li * 3 + 2];
      m0 += ws.m_heavy_torque[hi * 3 + 0];
      m1 += ws.m_heavy_torque[hi * 3 + 1];
      m2 += ws.m_heavy_torque[hi * 3 + 2];
    }
    forces[u * 3 + 0] = f0; forces[u * 3 + 1] = f1; forces[u * 3 + 2] = f2;
    torques[u * 3 + 0] = m0; torques[u * 3 + 1] = m1; torques[u * 3 + 2] = m2;
  }
  __syncthreads();
  if (tid == 0) {
    for (int u = (int)lv.n_nodes - 1; u >= 1; --u) {
      const float fu[3] = {forces[u * 3 + 0], forces[u * 3 + 1], forces[u * 3 + 2]};
      const float mu[3] = {torques[u * 3 + 0], torques[u * 3 + 1], torques[u * 3 + 2]};
      const uint32_t a_local = ws.m_node_axis_a[u];
      const float pa[3] = {ws.coords[a_local * 3 + 0], ws.coords[a_local * 3 + 1], ws.coords[a_local * 3 + 2]};
      float c[3];
      cross3f(pa[0], pa[1], pa[2], fu[0], fu[1], fu[2], c);
      const float tp[3] = {mu[0] - c[0], mu[1] - c[1], mu[2] - c[2]};
      const float *ua = ws.u_axes + (size_t)u * 3u;
      qgrad[6 + (u - 1)] = ua[0] * tp[0] + ua[1] * tp[1] + ua[2] * tp[2];
      const uint32_t p = ws.m_node_parent[u];
      forces[p * 3 + 0] += fu[0]; forces[p * 3 + 1] += fu[1]; forces[p * 3 + 2] += fu[2];
      torques[p * 3 + 0] += mu[0]; torques[p * 3 + 1] += mu[1]; torques[p * 3 + 2] += mu[2];
    }
    const float f0[3] = {forces[0], forces[1], forces[2]};
    const float m0[3] = {torques[0], torques[1], torques[2]};
    float c0[3];
    cross3f((float)state[0], (float)state[1], (float)state[2], f0[0], f0[1], f0[2], c0);
    qgrad[0] = f0[0]; qgrad[1] = f0[1]; qgrad[2] = f0[2];
    qgrad[3] = m0[0] - c0[0];
    qgrad[4] = m0[1] - c0[1];
    qgrad[5] = m0[2] - c0[2];
  }
  __syncthreads();
}

__device__ inline void bfgs_minimize_coop_f32(
    const IlsKernelArgs &a, const LigandView &lv, const CoopWS &ws,
    double *state_io, uint32_t max_iters, double grad_tol,
    uint32_t max_ls_steps, CoopControl *ctrl) {
  const uint32_t tid = threadIdx.x;
  const uint32_t d = 6u + lv.n_rot;
  const uint32_t sst = a.sst;
  double *cand = state_io + sst;
  float *h = ws.h_inv;
  float *g = ws.vec;
  float *g_new = ws.vec + a.max_d;
  float *p = ws.vec + 2u * a.max_d;
  float *s_v = ws.vec + 3u * a.max_d;
  float *y_v = ws.vec + 4u * a.max_d;
  float *hy = ws.vec + 5u * a.max_d;
  double f = 0.0;
  uint32_t evals = 0u;
  if (tid == 0) {
    for (uint32_t i = 0; i < d * d; ++i) h[i] = 0.0f;
    for (uint32_t i = 0; i < d; ++i) h[i * d + i] = 1.0f;
    for (uint32_t i = 0; i < 6u + a.max_rot; ++i) g[i] = 0.0f;
    ctrl->stop = 0u; ctrl->fail = 0u; ctrl->df_stop = 0u; ctrl->bfgs_evals = 0u;
  }
  __syncthreads();
  eval_from_coords_coop_f32(a, lv, ws, state_io, g, ctrl);
  f = ctrl->energy;
  if (tid == 0) {
    evals = 1u;
    ctrl->bfgs_f = f;
    if (!isfinite(f)) ctrl->fail = 1u;
  }
  __syncthreads();
  if (!ctrl->fail) {
    for (uint32_t iter = 0; iter < max_iters; ++iter) {
      float g_inf = 0.0f;
      for (uint32_t i = 0; i < d; ++i) {
        const float ag = fabsf(g[i]);
        if (ag > g_inf) g_inf = ag;
      }
      if ((double)g_inf < grad_tol) {
        if (tid == 0) ctrl->stop = 1u;
        break;
      }
      if (tid < d) {
        const uint32_t row = tid * d;
        float sum = 0.0f;
        for (uint32_t j = 0; j < d; ++j) sum += h[row + j] * g[j];
        p[tid] = -sum;
        s_v[tid] = g[tid] * p[tid];
      }
      __syncthreads();
      if (tid == 0) {
        float dg = 0.0f;
        for (uint32_t i = 0; i < d; ++i) dg += s_v[i];
        if (!isfinite(dg) || dg >= 0.0f) {
          for (uint32_t i = 0; i < d * d; ++i) h[i] = 0.0f;
          for (uint32_t i = 0; i < d; ++i) h[i * d + i] = 1.0f;
          dg = 0.0f;
          for (uint32_t i = 0; i < d; ++i) { p[i] = -g[i]; dg += g[i] * p[i]; }
          if (dg >= 0.0f) ctrl->stop = 1u;
        }
        if (!ctrl->stop) {
          const float trans_norm = sqrtf(p[0] * p[0] + p[1] * p[1] + p[2] * p[2]);
          const float rot_norm = sqrtf(p[3] * p[3] + p[4] * p[4] + p[5] * p[5]);
          float tors_max = 0.0f;
          for (uint32_t k = 6; k < d; ++k) {
            const float av = fabsf(p[k]);
            if (av > tors_max) tors_max = av;
          }
          float max_ratio = trans_norm / 2.0f;
          if (rot_norm / 1.0f > max_ratio) max_ratio = rot_norm / 1.0f;
          if (tors_max / 1.0f > max_ratio) max_ratio = tors_max / 1.0f;
          ctrl->alpha = (double)(max_ratio > 1.0f ? 1.0f / max_ratio : 1.0f);
          ctrl->dg = (double)dg;
          ctrl->ls_acc = 0u;
          ctrl->fail = 0u;
        }
      }
      __syncthreads();
      if (ctrl->stop) break;
      for (uint32_t ls = 0; ls < max_ls_steps; ++ls) {
        if (tid == 0) {
          const double alpha = ctrl->alpha;
          const double dvec[3] = {alpha * (double)p[0], alpha * (double)p[1], alpha * (double)p[2]};
          const double domega[3] = {alpha * (double)p[3], alpha * (double)p[4], alpha * (double)p[5]};
          cand[0] = state_io[0] + dvec[0];
          cand[1] = state_io[1] + dvec[1];
          cand[2] = state_io[2] + dvec[2];
          double qexp[4], qm[4], qn[4];
          quat_exp(domega, qexp);
          quat_mul(qexp, state_io + 3, qm);
          quat_normalize(qm, qn);
          cand[3] = qn[0]; cand[4] = qn[1]; cand[5] = qn[2]; cand[6] = qn[3];
          for (uint32_t k = 0; k < lv.n_rot; ++k) cand[7 + k] = state_io[7 + k] + alpha * (double)p[6 + k];
        }
        eval_from_coords_coop_f32(a, lv, ws, cand, g_new, ctrl);
        if (tid == 0) {
          ++evals;
          const double fc = ctrl->energy;
          if (isfinite(fc) && fc <= f + 1.0e-4 * ctrl->alpha * ctrl->dg) {
            ctrl->ls_acc = 1u;
            ctrl->f_new = fc;
            copy_state_slot(state_io, cand, sst);
          } else {
            ctrl->alpha *= 0.5;
          }
        }
        __syncthreads();
        if (ctrl->ls_acc) break;
      }
      if (!ctrl->ls_acc) {
        if (tid == 0) {
          for (uint32_t i = 0; i < d * d; ++i) h[i] = 0.0f;
          for (uint32_t i = 0; i < d; ++i) h[i * d + i] = 1.0f;
          for (uint32_t i = 0; i < d; ++i) p[i] = -g[i];
          const float tn = sqrtf(p[0] * p[0] + p[1] * p[1] + p[2] * p[2]);
          const float rn = sqrtf(p[3] * p[3] + p[4] * p[4] + p[5] * p[5]);
          float tm = 0.0f;
          for (uint32_t k = 6; k < d; ++k) { const float av = fabsf(p[k]); if (av > tm) tm = av; }
          float mr = tn / 1.0f;
          if (rn / 0.5f > mr) mr = rn / 0.5f;
          if (tm / 0.5f > mr) mr = tm / 0.5f;
          ctrl->alpha = (double)(mr > 1.0f ? 1.0f / mr : 1.0f);
          ctrl->steep_acc = 0u;
        }
        __syncthreads();
        for (uint32_t ls = 0; ls < 5u; ++ls) {
          if (tid == 0) {
            const double alpha = ctrl->alpha;
            cand[0] = state_io[0] + alpha * (double)p[0];
            cand[1] = state_io[1] + alpha * (double)p[1];
            cand[2] = state_io[2] + alpha * (double)p[2];
            const double domega[3] = {alpha * (double)p[3], alpha * (double)p[4], alpha * (double)p[5]};
            double qexp[4], qm[4], qn[4];
            quat_exp(domega, qexp);
            quat_mul(qexp, state_io + 3, qm);
            quat_normalize(qm, qn);
            cand[3] = qn[0]; cand[4] = qn[1]; cand[5] = qn[2]; cand[6] = qn[3];
            for (uint32_t k = 0; k < lv.n_rot; ++k) cand[7 + k] = state_io[7 + k] + alpha * (double)p[6 + k];
          }
          eval_from_coords_coop_f32(a, lv, ws, cand, g_new, ctrl);
          if (tid == 0) {
            ++evals;
            const double fc = ctrl->energy;
            if (isfinite(fc) && fc < f) {
              ctrl->steep_acc = 1u; ctrl->f_new = fc;
              copy_state_slot(state_io, cand, sst);
            } else {
              ctrl->alpha *= 0.5;
            }
          }
          __syncthreads();
          if (ctrl->steep_acc) break;
        }
        if (!ctrl->steep_acc) break;
      }
      // H update with parallel row operations and minimal barriers; arithmetic order preserved.
      if (tid < d) {
        const float alpha = (float)ctrl->alpha;
        s_v[tid] = alpha * p[tid];
        y_v[tid] = g_new[tid] - g[tid];
      }
      __syncthreads();
      float sy = 0.0f;
      for (uint32_t i = 0; i < d; ++i) sy += s_v[i] * y_v[i];
      if (sy > 1.0e-12f) {
        if (tid < d) {
          const uint32_t row = tid * d;
          float sum = 0.0f;
          for (uint32_t j = 0; j < d; ++j) sum += h[row + j] * y_v[j];
          hy[tid] = sum;
        }
        __syncthreads();
        float y_h_y = 0.0f;
        for (uint32_t i = 0; i < d; ++i) y_h_y += y_v[i] * hy[i];
        const float rho = 1.0f / sy;
        const float c1 = (sy + y_h_y) * rho * rho;
        if (tid < d) {
          const uint32_t row = tid * d;
          const float si = s_v[tid], hyi = hy[tid];
          for (uint32_t j = 0; j < d; ++j) {
            h[row + j] += c1 * si * s_v[j] - rho * (hyi * s_v[j] + si * hy[j]);
          }
        }
      }
      if (tid == 0) {
        const double df = fabs(f - ctrl->f_new);
        f = ctrl->f_new;
        for (uint32_t i = 0; i < d; ++i) g[i] = g_new[i];
        ctrl->df_stop = (df < 1.0e-7) ? 1u : 0u;
      }
      __syncthreads();
      if (ctrl->df_stop) break;
    }
  }
  if (tid == 0) {
    for (uint32_t k = 0; k < lv.n_rot; ++k) {
      double phi = state_io[7 + k];
      phi = fmod(phi + kPi, 2.0 * kPi);
      if (phi < 0.0) phi += 2.0 * kPi;
      state_io[7 + k] = phi - kPi;
    }
    ctrl->bfgs_f = f;
    ctrl->bfgs_evals = evals;
  }
  __syncthreads();
}

__device__ inline void insert_archive_f32(
    const IlsKernelArgs &a, const LigandView &lv, const CoopWS &ws,
    const double *state, const float *coords, double energy,
    uint32_t worker_id, uint32_t step_id, double rmsd_cutoff) {
  const uint32_t cap = a.local_archive_cap;
  uint32_t count = *ws.arch_count;
  const uint32_t sst = a.sst;
  const size_t coords_len = (size_t)a.max_atoms * 3u;
  auto rmsd = [&](const double *arch_coords) -> double {
    double sum2 = 0.0;
    const uint32_t denom = lv.n_heavy > 0 ? lv.n_heavy : 1u;
    for (uint32_t hi = 0; hi < lv.n_heavy; ++hi) {
      const uint32_t li = ws.heavy_idx[hi];
      const double dx = (double)coords[li * 3 + 0] - arch_coords[li * 3 + 0];
      const double dy = (double)coords[li * 3 + 1] - arch_coords[li * 3 + 1];
      const double dz = (double)coords[li * 3 + 2] - arch_coords[li * 3 + 2];
      sum2 += dx * dx + dy * dy + dz * dz;
    }
    return sqrt(sum2 / (double)denom);
  };
  int nearest = -1;
  double nearest_r = 1.0e300;
  for (uint32_t e = 0; e < count; ++e) {
    const double r = rmsd(ws.arch_coords + (size_t)e * coords_len);
    if (r < rmsd_cutoff && r < nearest_r) { nearest_r = r; nearest = (int)e; }
  }
  auto write_entry = [&](uint32_t slot) {
    copy_state_slot(ws.arch_states + (size_t)slot * sst, state, sst);
    double *dst = ws.arch_coords + (size_t)slot * coords_len;
    for (size_t i = 0; i < coords_len; ++i) dst[i] = (double)coords[i];
    ws.arch_energy[slot] = energy;
    ws.arch_worker[slot] = worker_id;
    ws.arch_step[slot] = step_id;
  };
  if (nearest >= 0) {
    if (energy < ws.arch_energy[nearest]) write_entry((uint32_t)nearest);
    return;
  }
  if (count < cap) { write_entry(count); *ws.arch_count = count + 1u; return; }
  uint32_t worst = 0;
  for (uint32_t e = 1; e < count; ++e) if (ws.arch_energy[e] > ws.arch_energy[worst]) worst = e;
  if (energy < ws.arch_energy[worst]) write_entry(worst);
}

__global__ void __launch_bounds__(64) ils_search_kernel(IlsKernelArgs a) {
  extern __shared__ char smem[];
  const uint32_t tid = threadIdx.x;
  const uint32_t wg = a.wave_offset + blockIdx.x;
  if (wg >= a.total_workgroups) return;
  const bg_hip_ils_batch_params_v1 &p = *a.params;
  const bg_hip_ils_ligand_soa_v1 &lg = *a.lig;
  const uint32_t l = p.walker_ligand_id[wg];
  const uint32_t walker_local = p.walker_local_id[wg];
  const uint32_t mc_steps_l = p.per_ligand_mc_steps[l];
  const uint32_t local_cap = a.local_archive_cap;
  const uint32_t sst = a.sst;
  LigandView lv = make_ligand_view(a, p, lg, l);
  size_t off = 0;
  const size_t atoms3 = (size_t)a.max_atoms * 3u;
  const size_t nodes3 = (size_t)a.max_nodes * 3u;
  auto take_f = [&](size_t count) -> float * {
    off = (off + 3u) & ~(size_t)3u;
    float *ptr = reinterpret_cast<float *>(smem + off);
    off += count * sizeof(float);
    return ptr;
  };
  float *s_coords = take_f(atoms3);
  float *s_ref = take_f(atoms3);
  float *s_grad = take_f(atoms3);
  float *s_rnodes = take_f((size_t)a.max_nodes * 9u);
  float *s_onodes = take_f(nodes3);
  float *s_uaxes = take_f(nodes3);
  float *s_forces = take_f(nodes3);
  float *s_torques = take_f(nodes3);
  off = (off + 3u) & ~(size_t)3u;
  uint32_t *s_heavy_idx = reinterpret_cast<uint32_t *>(smem + off);
  off += (size_t)a.max_heavy * sizeof(uint32_t);
  off = (off + 7u) & ~(size_t)7u;
  CoopControl *ctrl = reinterpret_cast<CoopControl *>(smem + off);
  off += sizeof(CoopControl);
  off = (off + 3u) & ~(size_t)3u;
  float *shared_h = reinterpret_cast<float *>(smem + off);
  off += (size_t)a.max_d * a.max_d * sizeof(float);
  off = (off + 3u) & ~(size_t)3u;
  float *shared_vec = reinterpret_cast<float *>(smem + off);
  off += 6u * (size_t)a.max_d * sizeof(float);
  off = (off + 7u) & ~(size_t)7u;
  double *shared_states = reinterpret_cast<double *>(smem + off);
  off += 3u * (size_t)a.sst * sizeof(double);
  off = (off + 3u) & ~(size_t)3u;
  float *shared_pair_coeff = reinterpret_cast<float *>(smem + off);
  off += ((size_t)a.max_internal_pairs + (size_t)a.max_pair14) * sizeof(float);
  off = (off + 3u) & ~(size_t)3u;
  uint32_t *shared_inc_offsets = reinterpret_cast<uint32_t *>(smem + off);
  off += ((size_t)a.max_heavy + 1u) * sizeof(uint32_t);
  off = (off + 3u) & ~(size_t)3u;
  uint32_t *s_level_offsets = reinterpret_cast<uint32_t *>(smem + off);
  off += ((size_t)a.max_nodes + 2u) * sizeof(uint32_t);
  off = (off + 3u) & ~(size_t)3u;
  uint32_t *s_level_nodes = reinterpret_cast<uint32_t *>(smem + off);
  off += (size_t)a.max_nodes * sizeof(uint32_t);
  off = (off + 3u) & ~(size_t)3u;
  uint32_t *s_node_parent = reinterpret_cast<uint32_t *>(smem + off);
  off += (size_t)a.max_nodes * sizeof(uint32_t);
  off = (off + 3u) & ~(size_t)3u;
  uint32_t *s_node_axis_a = reinterpret_cast<uint32_t *>(smem + off);
  off += (size_t)a.max_nodes * sizeof(uint32_t);
  off = (off + 3u) & ~(size_t)3u;
  uint32_t *s_node_axis_b = reinterpret_cast<uint32_t *>(smem + off);
  off += (size_t)a.max_nodes * sizeof(uint32_t);
  off = (off + 3u) & ~(size_t)3u;
  uint32_t *s_heavy_node = reinterpret_cast<uint32_t *>(smem + off);
  off += (size_t)a.max_heavy * sizeof(uint32_t);
  off = (off + 3u) & ~(size_t)3u;
  uint32_t *s_node_heavy_offsets = reinterpret_cast<uint32_t *>(smem + off);
  off += ((size_t)a.max_nodes + 1u) * sizeof(uint32_t);
  off = (off + 3u) & ~(size_t)3u;
  uint32_t *s_node_heavy_atoms = reinterpret_cast<uint32_t *>(smem + off);
  off += (size_t)a.max_heavy * sizeof(uint32_t);
  off = (off + 3u) & ~(size_t)3u;
  float *s_heavy_torque = reinterpret_cast<float *>(smem + off);
  off += 3u * (size_t)a.max_heavy * sizeof(float);
  off = (off + 3u) & ~(size_t)3u;
  uint32_t *s_max_depth = reinterpret_cast<uint32_t *>(smem + off);
  off += sizeof(uint32_t);
  CoopWS ws = make_coopws(a, wg, s_coords, s_ref, s_grad, s_rnodes, s_onodes, s_uaxes, s_forces, s_torques, s_heavy_idx);
  ws.m_level_offsets = s_level_offsets;
  ws.m_level_nodes = s_level_nodes;
  ws.m_node_parent = s_node_parent;
  ws.m_node_axis_a = s_node_axis_a;
  ws.m_node_axis_b = s_node_axis_b;
  ws.m_heavy_node = s_heavy_node;
  ws.m_node_heavy_offsets = s_node_heavy_offsets;
  ws.m_node_heavy_atoms = s_node_heavy_atoms;
  ws.m_heavy_torque = s_heavy_torque;
  ws.m_max_depth = s_max_depth;
  ws.h_inv = shared_h;
  ws.vec = shared_vec;
  ws.states = shared_states;
  ws.pair_coeff_f = shared_pair_coeff;
  ws.incidence_offsets = shared_inc_offsets;
  double gyration_radius = 1.0;
  if (tid == 0) {
    double sum[3] = {0.0, 0.0, 0.0};
    for (uint32_t i = 0; i < lv.n_atoms; ++i) {
      const uint32_t gi = lv.atom_base + i;
      if (lv.heavy_mask[gi]) {
        sum[0] += (double)lv.heavy_coords_init[gi * 3 + 0];
        sum[1] += (double)lv.heavy_coords_init[gi * 3 + 1];
        sum[2] += (double)lv.heavy_coords_init[gi * 3 + 2];
      }
    }
    const double inv_h = 1.0 / (double)(lv.n_heavy == 0 ? 1 : lv.n_heavy);
    const double ro[3] = {sum[0] * inv_h, sum[1] * inv_h, sum[2] * inv_h};
    double r2_sum = 0.0;
    uint32_t hi = 0;
    for (uint32_t i = 0; i < lv.n_atoms; ++i) {
      const uint32_t gi = lv.atom_base + i;
      const float lx = (float)((double)lv.heavy_coords_init[gi * 3 + 0] - ro[0]);
      const float ly = (float)((double)lv.heavy_coords_init[gi * 3 + 1] - ro[1]);
      const float lz = (float)((double)lv.heavy_coords_init[gi * 3 + 2] - ro[2]);
      s_ref[i * 3 + 0] = lx; s_ref[i * 3 + 1] = ly; s_ref[i * 3 + 2] = lz;
      if (lv.heavy_mask[gi]) {
        s_heavy_idx[hi++] = i;
        const double dx = (double)lv.heavy_coords_init[gi * 3 + 0] - ro[0];
        const double dy = (double)lv.heavy_coords_init[gi * 3 + 1] - ro[1];
        const double dz = (double)lv.heavy_coords_init[gi * 3 + 2] - ro[2];
        r2_sum += dx * dx + dy * dy + dz * dz;
      }
    }
    const double gyr = sqrt(r2_sum * inv_h);
    gyration_radius = gyr > 1.0 ? gyr : 1.0;
    for (size_t i = 0; i < atoms3; ++i) { s_coords[i] = 0.0f; s_grad[i] = 0.0f; }
    for (size_t i = 0; i < (size_t)3u * sst; ++i) ws.states[i] = 0.0;
    // incidence and levels
    for (uint32_t i = 0; i < lv.n_atoms; ++i) ws.atom_to_heavy[i] = 0xFFFFFFFFu;
    for (uint32_t h = 0; h < lv.n_heavy; ++h) ws.atom_to_heavy[s_heavy_idx[h]] = h;
    for (uint32_t h = 0; h <= lv.n_heavy; ++h) ws.incidence_offsets[h] = 0u;
    for (uint32_t pp = lv.internal_begin; pp < lv.internal_end; ++pp) {
      const uint32_t hi2 = ws.atom_to_heavy[lv.internal_pair_i[pp] - lv.atom_base];
      const uint32_t hk2 = ws.atom_to_heavy[lv.internal_pair_j[pp] - lv.atom_base];
      ws.incidence_offsets[hi2] += 1u; ws.incidence_offsets[hk2] += 1u;
    }
    for (uint32_t pp = lv.pair14_begin; pp < lv.pair14_end; ++pp) {
      const uint32_t hi2 = ws.atom_to_heavy[lv.pair14_i[pp] - lv.atom_base];
      const uint32_t hk2 = ws.atom_to_heavy[lv.pair14_j[pp] - lv.atom_base];
      ws.incidence_offsets[hi2] += 1u; ws.incidence_offsets[hk2] += 1u;
    }
    uint32_t total_inc = 0u;
    for (uint32_t h = 0; h <= lv.n_heavy; ++h) {
      const uint32_t c = ws.incidence_offsets[h];
      ws.incidence_offsets[h] = total_inc;
      total_inc += c;
    }
    for (uint32_t h = 0; h < lv.n_heavy; ++h) {
      const uint32_t local_atom = s_heavy_idx[h];
      uint32_t pos = ws.incidence_offsets[h];
      for (uint32_t pp = lv.internal_begin; pp < lv.internal_end; ++pp) {
        const uint32_t ai = lv.internal_pair_i[pp] - lv.atom_base;
        const uint32_t ak = lv.internal_pair_j[pp] - lv.atom_base;
        const uint32_t cidx = pp - lv.internal_begin;
        if (ai == local_atom) ws.incidence_entries[pos++] = (ak & 0xFFu) | (cidx << 8u);
        else if (ak == local_atom) ws.incidence_entries[pos++] = (ai & 0xFFu) | (cidx << 8u);
      }
      for (uint32_t pp = lv.pair14_begin; pp < lv.pair14_end; ++pp) {
        const uint32_t ai = lv.pair14_i[pp] - lv.atom_base;
        const uint32_t ak = lv.pair14_j[pp] - lv.atom_base;
        const uint32_t cidx = a.max_internal_pairs + (pp - lv.pair14_begin);
        if (ai == local_atom) ws.incidence_entries[pos++] = (ak & 0xFFu) | (cidx << 8u);
        else if (ak == local_atom) ws.incidence_entries[pos++] = (ai & 0xFFu) | (cidx << 8u);
      }
    }
    for (uint32_t u = 0; u < lv.n_nodes; ++u) {
      const uint32_t gnode = lv.node_base + u;
      ws.m_node_parent[u] = lv.node_parent[gnode] - lv.node_base;
      ws.m_node_axis_a[u] = lv.node_axis_a[gnode] - lv.atom_base;
      ws.m_node_axis_b[u] = lv.node_axis_b[gnode] - lv.atom_base;
    }
    for (uint32_t hi = 0; hi < lv.n_heavy; ++hi) ws.m_heavy_node[hi] = 0u;
    uint32_t hcount = 0u;
    for (uint32_t u = 0; u < lv.n_nodes; ++u) {
      ws.m_node_heavy_offsets[u] = hcount;
      const uint32_t gnode = lv.node_base + u;
      const uint32_t abegin = lv.node_atom_offsets[gnode];
      const uint32_t aend = lv.node_atom_offsets[gnode + 1u];
      for (uint32_t idx = abegin; idx < aend; ++idx) {
        const uint32_t ga = lv.node_atom_indices[idx];
        if (!lv.heavy_mask[ga]) continue;
        const uint32_t local_atom = ga - lv.atom_base;
        const uint32_t hi = ws.atom_to_heavy[local_atom];
        ws.m_heavy_node[hi] = u;
        ws.m_node_heavy_atoms[hcount++] = hi;
      }
    }
    ws.m_node_heavy_offsets[lv.n_nodes] = hcount;
    {
      uint32_t depth[BG_HIP_ILS_MAX_NODES];
      depth[0] = 0u;
      uint32_t maxd = 0u;
      for (uint32_t u = 1u; u < lv.n_nodes; ++u) {
        const uint32_t pp = ws.m_node_parent[u];
        depth[u] = depth[pp] + 1u;
        if (depth[u] > maxd) maxd = depth[u];
      }
      for (uint32_t d = 0; d <= maxd + 1u && d <= a.max_nodes; ++d) ws.m_level_offsets[d] = 0u;
      for (uint32_t u = 0; u < lv.n_nodes; ++u) ws.m_level_offsets[depth[u] + 1u] += 1u;
      for (uint32_t d = 0; d < maxd + 1u; ++d) ws.m_level_offsets[d + 1u] += ws.m_level_offsets[d];
      uint32_t lcursor[BG_HIP_ILS_MAX_NODES];
      for (uint32_t d = 0; d <= maxd; ++d) lcursor[d] = ws.m_level_offsets[d];
      for (uint32_t u = 0; u < lv.n_nodes; ++u) ws.m_level_nodes[lcursor[depth[u]]++] = u;
      *ws.m_max_depth = maxd;
    }
    *ws.arch_count = 0u;
    *ws.eval_count = 0u;
  }
  __syncthreads();
  double *state0 = ws.states;
  double *state1 = ws.states + sst;
  SplitMix64 rng;
  if (tid == 0) {
    rng.state = worker_seed_device(p.master_seed, walker_local);
    bool guided = false;
    if (p.guided_seed_offsets != nullptr && p.guided_seeds != nullptr) {
      const uint32_t gbegin = p.guided_seed_offsets[l];
      const uint32_t gend = p.guided_seed_offsets[l + 1u];
      if (walker_local < gend - gbegin) {
        const float *gs = p.guided_seeds + (size_t)(gbegin + walker_local) * 7u;
        state1[0] = (double)gs[0]; state1[1] = (double)gs[1]; state1[2] = (double)gs[2];
        double qraw[4] = {(double)gs[3], (double)gs[4], (double)gs[5], (double)gs[6]};
        double qn[4];
        quat_normalize(qraw, qn);
        state1[3] = qn[0]; state1[4] = qn[1]; state1[5] = qn[2]; state1[6] = qn[3];
        for (uint32_t k = 0; k < lv.n_rot; ++k) state1[7 + k] = 0.0;
        guided = true;
      }
    }
    if (!guided) random_initial_state_device(rng, lv, state1, sst);
  }
  __syncthreads();
  bfgs_minimize_coop_f32(a, lv, ws, state1, p.mc_bfgs_iters, 1.0e-4, 8u, ctrl);
  double curr_e = 0.0;
  uint32_t eval_total = 0u;
  const double cluster_cutoff = (double)p.cluster_rmsd_milli / 1000.0;
  if (tid == 0) {
    curr_e = ctrl->bfgs_f;
    eval_total = ctrl->bfgs_evals;
    copy_state_slot(state0, state1, sst);
    fk_full_f32_lane0(lv, state0, ws);
    insert_archive_f32(a, lv, ws, state0, ws.coords, curr_e, walker_local, 0u, cluster_cutoff);
  }
  __syncthreads();
  for (uint32_t step = 1u; step <= mc_steps_l; ++step) {
    if (tid == 0) mutate_state_device(lv, state0, rng, gyration_radius, state1);
    __syncthreads();
    bfgs_minimize_coop_f32(a, lv, ws, state1, p.mc_bfgs_iters, 1.0e-4, 8u, ctrl);
    if (tid == 0) {
      const double opt_e = ctrl->bfgs_f;
      eval_total += ctrl->bfgs_evals;
      bool accept = false;
      if (opt_e <= curr_e) accept = true;
      else {
        const double prob = exp(-(opt_e - curr_e) / kKBtKcal);
        accept = rng.next_f64() < prob;
      }
      if (accept) { curr_e = opt_e; copy_state_slot(state0, state1, sst); }
      const uint32_t count = *ws.arch_count;
      bool should_try = count < local_cap;
      if (!should_try && count > 0u) {
        double max_e = -1.0e300;
        for (uint32_t e = 0; e < count; ++e) if (ws.arch_energy[e] > max_e) max_e = ws.arch_energy[e];
        should_try = opt_e < max_e;
      }
      if (should_try) {
        fk_full_f32_lane0(lv, state1, ws);
        insert_archive_f32(a, lv, ws, state1, ws.coords, opt_e, walker_local, step, cluster_cutoff);
      }
    }
    __syncthreads();
  }
  if (tid == 0) *ws.eval_count = eval_total;
  __syncthreads();
}


// ---------------------------------------------------------------------------
// Wave C sub-warp multi-walker packing: 1 WG(64T) = 4 Walkers x 16 lanes
// ---------------------------------------------------------------------------
struct SubCtrl {
  double lane_energy[16];
  double energy;
  double bfgs_f;
  double f_new;
  double alpha;
  double dg;
  uint32_t stop;
  uint32_t ls_acc;
  uint32_t steep_acc;
  uint32_t fail;
  uint32_t df_stop;
  uint32_t bfgs_evals;
};

__device__ inline void sub_mem_fence() {
  __threadfence_block();
}

__device__ inline double sub_shfl_sum_double(double v) {
  v += __shfl_down(v, 8u, 16);
  v += __shfl_down(v, 4u, 16);
  v += __shfl_down(v, 2u, 16);
  v += __shfl_down(v, 1u, 16);
  return v;
}

__device__ inline size_t sub_shared_bytes_one(
    uint32_t max_atoms, uint32_t max_heavy, uint32_t max_nodes,
    uint32_t max_rot, uint32_t max_d, uint32_t sst) {
  (void)max_rot;
  size_t off = 0;
  auto add_f = [&](size_t count) {
    off = (off + 3u) & ~(size_t)3u;
    off += count * sizeof(float);
  };
  auto add_u = [&](size_t count) {
    off = (off + 3u) & ~(size_t)3u;
    off += count * sizeof(uint32_t);
  };
  auto add_d = [&](size_t count) {
    off = (off + 7u) & ~(size_t)7u;
    off += count * sizeof(double);
  };
  const size_t atoms3 = (size_t)max_atoms * 3u;
  const size_t nodes3 = (size_t)max_nodes * 3u;
  add_f(atoms3); // coords
  add_f(atoms3); // ref_local
  add_f(atoms3); // cart_grad
  add_f((size_t)max_nodes * 9u);
  add_f(nodes3);
  add_f(nodes3);
  add_f(nodes3);
  add_f(nodes3);
  add_f((size_t)max_d * max_d);
  add_f(6u * (size_t)max_d);
  add_u((size_t)max_heavy);
  add_d(3u * (size_t)sst);
  off = (off + 7u) & ~(size_t)7u;
  off += sizeof(SubCtrl);
  off = (off + 7u) & ~(size_t)7u;
  return off;
}

__device__ inline void fk_heavy_sub_f32(
    const LigandView &lv, const double *state, const CoopWS &ws) {
  float q[4] = {(float)state[3], (float)state[4], (float)state[5], (float)state[6]};
  float r0[9];
  quat_to_mat3_f32(q, r0);
  const float o0[3] = {(float)state[0], (float)state[1], (float)state[2]};
  for (int i = 0; i < 9; ++i) ws.r_nodes[i] = r0[i];
  ws.o_nodes[0] = o0[0]; ws.o_nodes[1] = o0[1]; ws.o_nodes[2] = o0[2];
  {
    const uint32_t gnode = lv.node_base;
    const uint32_t begin = lv.node_atom_offsets[gnode];
    const uint32_t end = lv.node_atom_offsets[gnode + 1u];
    for (uint32_t idx = begin; idx < end; ++idx) {
      const uint32_t ga = lv.node_atom_indices[idx];
      if (!lv.heavy_mask[ga]) continue;
      const uint32_t li = ga - lv.atom_base;
      const float v[3] = {ws.ref_local[li * 3 + 0], ws.ref_local[li * 3 + 1], ws.ref_local[li * 3 + 2]};
      float rv[3];
      mat3_mul_vec_f32(r0, v, rv);
      ws.coords[li * 3 + 0] = rv[0] + o0[0];
      ws.coords[li * 3 + 1] = rv[1] + o0[1];
      ws.coords[li * 3 + 2] = rv[2] + o0[2];
    }
  }
  for (uint32_t u = 1u; u < lv.n_nodes; ++u) {
    const uint32_t gnode = lv.node_base + u;
    const uint32_t p = lv.node_parent[gnode] - lv.node_base;
    const float *rp = ws.r_nodes + (size_t)p * 9u;
    const float *op = ws.o_nodes + (size_t)p * 3u;
    const uint32_t aa = lv.node_axis_a[gnode] - lv.atom_base;
    const uint32_t ab = lv.node_axis_b[gnode] - lv.atom_base;
    const float va[3] = {ws.ref_local[aa * 3 + 0], ws.ref_local[aa * 3 + 1], ws.ref_local[aa * 3 + 2]};
    const float vb[3] = {ws.ref_local[ab * 3 + 0], ws.ref_local[ab * 3 + 1], ws.ref_local[ab * 3 + 2]};
    float rva[3], rvb[3], pa[3], pb[3], dv[3];
    mat3_mul_vec_f32(rp, va, rva);
    mat3_mul_vec_f32(rp, vb, rvb);
    for (int k = 0; k < 3; ++k) { pa[k] = rva[k] + op[k]; pb[k] = rvb[k] + op[k]; dv[k] = pb[k] - pa[k]; }
    const float d2 = dv[0] * dv[0] + dv[1] * dv[1] + dv[2] * dv[2];
    const float inv_len = 1.0f / sqrtf(d2);
    const float u_hat[3] = {dv[0] * inv_len, dv[1] * inv_len, dv[2] * inv_len};
    float *ua = ws.u_axes + (size_t)u * 3u;
    ua[0] = u_hat[0]; ua[1] = u_hat[1]; ua[2] = u_hat[2];
    float r_rel[9];
    rodrigues_mat3_f32(u_hat, (float)state[7 + (u - 1u)], r_rel);
    float ru[9];
    mat3_mul_mat_f32(r_rel, rp, ru);
    const float op_minus_pa[3] = {op[0] - pa[0], op[1] - pa[1], op[2] - pa[2]};
    float rot_delta[3];
    mat3_mul_vec_f32(r_rel, op_minus_pa, rot_delta);
    const float ou[3] = {pa[0] + rot_delta[0], pa[1] + rot_delta[1], pa[2] + rot_delta[2]};
    float *ru_dst = ws.r_nodes + (size_t)u * 9u;
    float *ou_dst = ws.o_nodes + (size_t)u * 3u;
    for (int i = 0; i < 9; ++i) ru_dst[i] = ru[i];
    ou_dst[0] = ou[0]; ou_dst[1] = ou[1]; ou_dst[2] = ou[2];
    const uint32_t begin = lv.node_atom_offsets[gnode];
    const uint32_t end = lv.node_atom_offsets[gnode + 1u];
    for (uint32_t idx = begin; idx < end; ++idx) {
      const uint32_t ga = lv.node_atom_indices[idx];
      if (!lv.heavy_mask[ga]) continue;
      const uint32_t li = ga - lv.atom_base;
      const float v[3] = {ws.ref_local[li * 3 + 0], ws.ref_local[li * 3 + 1], ws.ref_local[li * 3 + 2]};
      float rv[3];
      mat3_mul_vec_f32(ru, v, rv);
      ws.coords[li * 3 + 0] = rv[0] + ou[0];
      ws.coords[li * 3 + 1] = rv[1] + ou[1];
      ws.coords[li * 3 + 2] = rv[2] + ou[2];
    }
  }
}

__device__ inline void project_gradient_sub_f32(
    const LigandView &lv, const double *state, const CoopWS &ws, float *qgrad) {
  float *forces = ws.forces;
  float *torques = ws.torques;
  for (uint32_t u = 0; u < lv.n_nodes; ++u) {
    const uint32_t gnode = lv.node_base + u;
    const uint32_t begin = lv.node_atom_offsets[gnode];
    const uint32_t end = lv.node_atom_offsets[gnode + 1u];
    float f[3] = {0.0f, 0.0f, 0.0f};
    float m[3] = {0.0f, 0.0f, 0.0f};
    for (uint32_t idx = begin; idx < end; ++idx) {
      const uint32_t ga = lv.node_atom_indices[idx];
      if (!lv.heavy_mask[ga]) continue;
      const uint32_t li = ga - lv.atom_base;
      const float gx = ws.cart_grad[li * 3 + 0];
      const float gy = ws.cart_grad[li * 3 + 1];
      const float gz = ws.cart_grad[li * 3 + 2];
      const float x = ws.coords[li * 3 + 0];
      const float y = ws.coords[li * 3 + 1];
      const float z = ws.coords[li * 3 + 2];
      float cc[3];
      cross3f(x, y, z, gx, gy, gz, cc);
      f[0] += gx; f[1] += gy; f[2] += gz;
      m[0] += cc[0]; m[1] += cc[1]; m[2] += cc[2];
    }
    forces[u * 3 + 0] = f[0]; forces[u * 3 + 1] = f[1]; forces[u * 3 + 2] = f[2];
    torques[u * 3 + 0] = m[0]; torques[u * 3 + 1] = m[1]; torques[u * 3 + 2] = m[2];
  }
  for (int u = (int)lv.n_nodes - 1; u >= 1; --u) {
    const uint32_t gnode = lv.node_base + (uint32_t)u;
    const float fu[3] = {forces[u * 3 + 0], forces[u * 3 + 1], forces[u * 3 + 2]};
    const float mu[3] = {torques[u * 3 + 0], torques[u * 3 + 1], torques[u * 3 + 2]};
    const uint32_t a_local = lv.node_axis_a[gnode] - lv.atom_base;
    const float pa[3] = {ws.coords[a_local * 3 + 0], ws.coords[a_local * 3 + 1], ws.coords[a_local * 3 + 2]};
    float cc[3];
    cross3f(pa[0], pa[1], pa[2], fu[0], fu[1], fu[2], cc);
    const float tp[3] = {mu[0] - cc[0], mu[1] - cc[1], mu[2] - cc[2]};
    const float *ua = ws.u_axes + (size_t)u * 3u;
    qgrad[6 + (u - 1)] = ua[0] * tp[0] + ua[1] * tp[1] + ua[2] * tp[2];
    const uint32_t p = lv.node_parent[gnode] - lv.node_base;
    forces[p * 3 + 0] += fu[0]; forces[p * 3 + 1] += fu[1]; forces[p * 3 + 2] += fu[2];
    torques[p * 3 + 0] += mu[0]; torques[p * 3 + 1] += mu[1]; torques[p * 3 + 2] += mu[2];
  }
  const float f0[3] = {forces[0], forces[1], forces[2]};
  const float m0[3] = {torques[0], torques[1], torques[2]};
  float c0[3];
  cross3f((float)state[0], (float)state[1], (float)state[2], f0[0], f0[1], f0[2], c0);
  qgrad[0] = f0[0]; qgrad[1] = f0[1]; qgrad[2] = f0[2];
  qgrad[3] = m0[0] - c0[0]; qgrad[4] = m0[1] - c0[1]; qgrad[5] = m0[2] - c0[2];
}

__device__ inline void eval_from_coords_sub_f32(
    const IlsKernelArgs &a, const LigandView &lv, const CoopWS &ws,
    const double *state, float *qgrad, SubCtrl *ctrl, uint32_t lane) {
  if (lane == 0u) fk_heavy_sub_f32(lv, state, ws);
  sub_mem_fence();
  double e_lane = 0.0;
  for (uint32_t hi = lane; hi < lv.n_heavy; hi += 16u) {
    e_lane += eval_heavy_atom_coop_f32(a, lv, ws, hi);
    const uint32_t li = ws.heavy_idx[hi];
    float gx = ws.cart_grad[li * 3 + 0];
    float gy = ws.cart_grad[li * 3 + 1];
    float gz = ws.cart_grad[li * 3 + 2];
    const uint32_t ebegin = ws.incidence_offsets[hi];
    const uint32_t eend = ws.incidence_offsets[hi + 1u];
    for (uint32_t ei = ebegin; ei < eend; ++ei) {
      const uint32_t enc = ws.incidence_entries[ei];
      const uint32_t kind = (enc >> 31u) & 1u;
      const float sign = ((enc >> 30u) & 1u) ? -1.0f : 1.0f;
      const bool is_i = ((enc >> 29u) & 1u) != 0u;
      const uint32_t idx = enc & 0x1fffffffu;
      if (kind == 0u) {
        const uint32_t p = lv.internal_begin + idx;
        const uint32_t ai = lv.internal_pair_i[p] - lv.atom_base;
        const uint32_t ak = lv.internal_pair_j[p] - lv.atom_base;
        const float ux = ws.coords[ai * 3 + 0] - ws.coords[ak * 3 + 0];
        const float uy = ws.coords[ai * 3 + 1] - ws.coords[ak * 3 + 1];
        const float uz = ws.coords[ai * 3 + 2] - ws.coords[ak * 3 + 2];
        const float r2 = fmaf(ux, ux, fmaf(uy, uy, uz * uz));
        if (r2 >= lv.r_cut_sq) continue;
        const float r = sqrtf(r2);
        const float pos = r * lv.inv_dr;
        uint32_t bin = (uint32_t)pos;
        if (bin > lv.max_bin) bin = lv.max_bin;
        const float frac = pos - (float)bin;
        const uint32_t tidx = lv.internal_pair_table_base[p] + bin;
        const float e0 = lv.table_e[tidx], e1 = lv.table_e[tidx + 1];
        const float g0 = lv.table_de[tidx], g1 = lv.table_de[tidx + 1];
        const float e_val = fmaf(frac, e1 - e0, e0);
        if (is_i) e_lane += (double)e_val;
        if (r > 1.0e-6f) {
          const float de_val = fmaf(frac, g1 - g0, g0);
          const float coeff = de_val / r;
          gx += sign * coeff * ux;
          gy += sign * coeff * uy;
          gz += sign * coeff * uz;
        }
      } else {
        const uint32_t p = lv.pair14_begin + idx;
        const uint32_t ai = lv.pair14_i[p] - lv.atom_base;
        const uint32_t ak = lv.pair14_j[p] - lv.atom_base;
        const float ux = ws.coords[ai * 3 + 0] - ws.coords[ak * 3 + 0];
        const float uy = ws.coords[ai * 3 + 1] - ws.coords[ak * 3 + 1];
        const float uz = ws.coords[ai * 3 + 2] - ws.coords[ak * 3 + 2];
        const float r2 = ux * ux + uy * uy + uz * uz;
        const float r_core = lv.pair14_r_core[p];
        if (r2 >= r_core * r_core) continue;
        const float r = sqrtf(r2);
        const float pen = r_core - r;
        const float w_core = (float)a.p_w_core;
        if (is_i) e_lane += (double)(w_core * pen * pen);
        if (r > 1.0e-6f) {
          const float coeff = (-2.0f * w_core * pen) / r;
          gx += sign * coeff * ux;
          gy += sign * coeff * uy;
          gz += sign * coeff * uz;
        }
      }
    }
    ws.cart_grad[li * 3 + 0] = gx;
    ws.cart_grad[li * 3 + 1] = gy;
    ws.cart_grad[li * 3 + 2] = gz;
  }
  sub_mem_fence();
  const double e_sum = sub_shfl_sum_double(e_lane);
  if (lane == 0u) {
    ctrl->energy = e_sum;
    project_gradient_sub_f32(lv, state, ws, qgrad);
  }
}

__device__ inline void bfgs_minimize_sub_f32(
    const IlsKernelArgs &a, const LigandView &lv, const CoopWS &ws,
    double *state_io, uint32_t max_iters, double grad_tol,
    uint32_t max_ls_steps, SubCtrl *ctrl, uint32_t lane) {
  const uint32_t d = 6u + lv.n_rot;
  const uint32_t sst = a.sst;
  double *cand = state_io + sst;
  float *h = ws.h_inv;
  float *g = ws.vec;
  float *g_new = ws.vec + a.max_d;
  float *p = ws.vec + 2u * a.max_d;
  float *s_v = ws.vec + 3u * a.max_d;
  float *y_v = ws.vec + 4u * a.max_d;
  float *hy = ws.vec + 5u * a.max_d;
  double f = 0.0;
  uint32_t evals = 0u;
  if (lane == 0u) {
    for (uint32_t i = 0; i < d * d; ++i) h[i] = 0.0f;
    for (uint32_t i = 0; i < d; ++i) h[i * d + i] = 1.0f;
    for (uint32_t i = 0; i < 6u + a.max_rot; ++i) g[i] = 0.0f;
    ctrl->stop = 0u; ctrl->fail = 0u; ctrl->df_stop = 0u; ctrl->bfgs_evals = 0u;
  }
  sub_mem_fence();
  eval_from_coords_sub_f32(a, lv, ws, state_io, g, ctrl, lane);
  sub_mem_fence();
  f = ctrl->energy;
  if (lane == 0u) {
    evals = 1u;
    ctrl->bfgs_f = f;
    if (!isfinite(f)) ctrl->fail = 1u;
  }
  sub_mem_fence();
  if (!ctrl->fail) {
    for (uint32_t iter = 0; iter < max_iters; ++iter) {
      if (lane == 0u) {
        float g_inf = 0.0f;
        for (uint32_t i = 0; i < d; ++i) {
          const float ag = fabsf(g[i]);
          if (ag > g_inf) g_inf = ag;
        }
        ctrl->stop = ((double)g_inf < grad_tol) ? 1u : 0u;
        if (!ctrl->stop) {
          float dg = 0.0f;
          for (uint32_t i = 0; i < d; ++i) {
            float sum = 0.0f;
            const uint32_t row = i * d;
            for (uint32_t j = 0; j < d; ++j) sum += h[row + j] * g[j];
            p[i] = -sum;
            dg += g[i] * p[i];
          }
          if (!isfinite(dg) || dg >= 0.0f) {
            for (uint32_t i = 0; i < d * d; ++i) h[i] = 0.0f;
            for (uint32_t i = 0; i < d; ++i) h[i * d + i] = 1.0f;
            dg = 0.0f;
            for (uint32_t i = 0; i < d; ++i) { p[i] = -g[i]; dg += g[i] * p[i]; }
            if (dg >= 0.0f) ctrl->stop = 1u;
          }
          if (!ctrl->stop) {
            const float trans_norm = sqrtf(p[0] * p[0] + p[1] * p[1] + p[2] * p[2]);
            const float rot_norm = sqrtf(p[3] * p[3] + p[4] * p[4] + p[5] * p[5]);
            float tors_max = 0.0f;
            for (uint32_t k = 6; k < d; ++k) {
              const float av = fabsf(p[k]);
              if (av > tors_max) tors_max = av;
            }
            float max_ratio = trans_norm / 2.0f;
            if (rot_norm > max_ratio) max_ratio = rot_norm;
            if (tors_max > max_ratio) max_ratio = tors_max;
            ctrl->alpha = (double)(max_ratio > 1.0f ? 1.0f / max_ratio : 1.0f);
            ctrl->dg = (double)dg;
          }
        }
      }
      sub_mem_fence();
      if (ctrl->stop) break;
      if (lane == 0u) { ctrl->ls_acc = 0u; ctrl->fail = 0u; }
      sub_mem_fence();
      for (uint32_t ls = 0; ls < max_ls_steps; ++ls) {
        if (lane == 0u) {
          const double alpha = ctrl->alpha;
          cand[0] = state_io[0] + alpha * (double)p[0];
          cand[1] = state_io[1] + alpha * (double)p[1];
          cand[2] = state_io[2] + alpha * (double)p[2];
          const double domega[3] = {alpha * (double)p[3], alpha * (double)p[4], alpha * (double)p[5]};
          double qexp[4], qm[4], qn[4];
          quat_exp(domega, qexp);
          quat_mul(qexp, state_io + 3, qm);
          quat_normalize(qm, qn);
          cand[3] = qn[0]; cand[4] = qn[1]; cand[5] = qn[2]; cand[6] = qn[3];
          for (uint32_t k = 0; k < lv.n_rot; ++k) cand[7 + k] = state_io[7 + k] + alpha * (double)p[6 + k];
        }
        eval_from_coords_sub_f32(a, lv, ws, cand, g_new, ctrl, lane);
        sub_mem_fence();
        if (lane == 0u) {
          ++evals;
          const double fc = ctrl->energy;
          if (isfinite(fc) && fc <= f + 1.0e-4 * ctrl->alpha * ctrl->dg) {
            ctrl->ls_acc = 1u;
            ctrl->f_new = fc;
            copy_state_slot(state_io, cand, sst);
          } else {
            ctrl->alpha *= 0.5;
          }
        }
        sub_mem_fence();
        if (ctrl->ls_acc) break;
      }
      if (!ctrl->ls_acc) {
        if (lane == 0u) {
          for (uint32_t i = 0; i < d * d; ++i) h[i] = 0.0f;
          for (uint32_t i = 0; i < d; ++i) h[i * d + i] = 1.0f;
          for (uint32_t i = 0; i < d; ++i) p[i] = -g[i];
          const float tn = sqrtf(p[0] * p[0] + p[1] * p[1] + p[2] * p[2]);
          const float rn = sqrtf(p[3] * p[3] + p[4] * p[4] + p[5] * p[5]);
          float tm = 0.0f;
          for (uint32_t k = 6; k < d; ++k) { const float av = fabsf(p[k]); if (av > tm) tm = av; }
          float mr = tn;
          if (rn / 0.5f > mr) mr = rn / 0.5f;
          if (tm / 0.5f > mr) mr = tm / 0.5f;
          ctrl->alpha = (double)(mr > 1.0f ? 1.0f / mr : 1.0f);
          ctrl->steep_acc = 0u;
        }
        sub_mem_fence();
        for (uint32_t ls = 0; ls < 5u; ++ls) {
          if (lane == 0u) {
            const double alpha = ctrl->alpha;
            cand[0] = state_io[0] + alpha * (double)p[0];
            cand[1] = state_io[1] + alpha * (double)p[1];
            cand[2] = state_io[2] + alpha * (double)p[2];
            const double domega[3] = {alpha * (double)p[3], alpha * (double)p[4], alpha * (double)p[5]};
            double qexp[4], qm[4], qn[4];
            quat_exp(domega, qexp);
            quat_mul(qexp, state_io + 3, qm);
            quat_normalize(qm, qn);
            cand[3] = qn[0]; cand[4] = qn[1]; cand[5] = qn[2]; cand[6] = qn[3];
            for (uint32_t k = 0; k < lv.n_rot; ++k) cand[7 + k] = state_io[7 + k] + alpha * (double)p[6 + k];
          }
          eval_from_coords_sub_f32(a, lv, ws, cand, g_new, ctrl, lane);
          sub_mem_fence();
          if (lane == 0u) {
            ++evals;
            const double fc = ctrl->energy;
            if (isfinite(fc) && fc < f) {
              ctrl->steep_acc = 1u; ctrl->f_new = fc;
              copy_state_slot(state_io, cand, sst);
            } else {
              ctrl->alpha *= 0.5;
            }
          }
          sub_mem_fence();
          if (ctrl->steep_acc) break;
        }
        if (!ctrl->steep_acc) break;
      }
      if (lane == 0u) {
        const float alpha = (float)ctrl->alpha;
        float sy = 0.0f;
        for (uint32_t i = 0; i < d; ++i) {
          s_v[i] = alpha * p[i];
          y_v[i] = g_new[i] - g[i];
          sy += s_v[i] * y_v[i];
        }
        if (sy > 1.0e-12f) {
          const float rho = 1.0f / sy;
          float y_h_y = 0.0f;
          for (uint32_t i = 0; i < d; ++i) {
            const uint32_t row = i * d;
            float sum = 0.0f;
            for (uint32_t j = 0; j < d; ++j) sum += h[row + j] * y_v[j];
            hy[i] = sum;
            y_h_y += y_v[i] * sum;
          }
          const float c1 = (sy + y_h_y) * rho * rho;
          for (uint32_t i = 0; i < d; ++i) {
            const uint32_t row = i * d;
            const float si = s_v[i], hyi = hy[i];
            for (uint32_t j = 0; j < d; ++j) {
              h[row + j] += c1 * si * s_v[j] - rho * (hyi * s_v[j] + si * hy[j]);
            }
          }
        }
        const double df = fabs(f - ctrl->f_new);
        f = ctrl->f_new;
        for (uint32_t i = 0; i < d; ++i) g[i] = g_new[i];
        ctrl->df_stop = (df < 1.0e-7) ? 1u : 0u;
      }
      sub_mem_fence();
      if (ctrl->df_stop) break;
    }
  }
  if (lane == 0u) {
    for (uint32_t k = 0; k < lv.n_rot; ++k) {
      double phi = state_io[7 + k];
      phi = fmod(phi + kPi, 2.0 * kPi);
      if (phi < 0.0) phi += 2.0 * kPi;
      state_io[7 + k] = phi - kPi;
    }
    ctrl->bfgs_f = f;
    ctrl->bfgs_evals = evals;
  }
  sub_mem_fence();
}

__global__ void __launch_bounds__(64) ils_search_subwarp_kernel(IlsKernelArgs a) {
  extern __shared__ char smem[];
  const uint32_t tid = threadIdx.x;
  const uint32_t group = tid >> 4u;
  const uint32_t lane = tid & 15u;
  const uint32_t wg = a.wave_offset + blockIdx.x * 4u + group;
  if (wg >= a.total_workgroups) return;
  const bg_hip_ils_batch_params_v1 &p = *a.params;
  const bg_hip_ils_ligand_soa_v1 &lg = *a.lig;
  const uint32_t l = p.walker_ligand_id[wg];
  const uint32_t walker_local = p.walker_local_id[wg];
  const uint32_t mc_steps_l = p.per_ligand_mc_steps[l];
  const uint32_t local_cap = a.local_archive_cap;
  const uint32_t sst = a.sst;
  LigandView lv = make_ligand_view(a, p, lg, l);

  const size_t per_walker = sub_shared_bytes_one(
      a.max_atoms, a.max_heavy, a.max_nodes, a.max_rot, a.max_d, sst);
  char *base = smem + (size_t)group * per_walker;
  size_t off = 0;
  auto take_f = [&](size_t count) -> float * {
    off = (off + 3u) & ~(size_t)3u;
    float *ptr = reinterpret_cast<float *>(base + off);
    off += count * sizeof(float);
    return ptr;
  };
  auto take_u = [&](size_t count) -> uint32_t * {
    off = (off + 3u) & ~(size_t)3u;
    uint32_t *ptr = reinterpret_cast<uint32_t *>(base + off);
    off += count * sizeof(uint32_t);
    return ptr;
  };
  auto take_d = [&](size_t count) -> double * {
    off = (off + 7u) & ~(size_t)7u;
    double *ptr = reinterpret_cast<double *>(base + off);
    off += count * sizeof(double);
    return ptr;
  };
  const size_t atoms3 = (size_t)a.max_atoms * 3u;
  const size_t nodes3 = (size_t)a.max_nodes * 3u;
  float *s_coords = take_f(atoms3);
  float *s_ref = take_f(atoms3);
  float *s_grad = take_f(atoms3);
  float *s_rnodes = take_f((size_t)a.max_nodes * 9u);
  float *s_onodes = take_f(nodes3);
  float *s_uaxes = take_f(nodes3);
  float *s_forces = take_f(nodes3);
  float *s_torques = take_f(nodes3);
  float *s_h = take_f((size_t)a.max_d * a.max_d);
  float *s_vec = take_f(6u * (size_t)a.max_d);
  uint32_t *s_heavy_idx = take_u((size_t)a.max_heavy);
  double *s_states = take_d(3u * (size_t)sst);
  off = (off + 7u) & ~(size_t)7u;
  SubCtrl *ctrl = reinterpret_cast<SubCtrl *>(base + off);

  CoopWS ws = make_coopws(a, wg, s_coords, s_ref, s_grad, s_rnodes, s_onodes,
                          s_uaxes, s_forces, s_torques, s_heavy_idx);
  ws.h_inv = s_h;
  ws.vec = s_vec;
  ws.states = s_states;

  double gyration_radius = 1.0;
  if (lane == 0u) {
    double sum[3] = {0.0, 0.0, 0.0};
    for (uint32_t i = 0; i < lv.n_atoms; ++i) {
      const uint32_t gi = lv.atom_base + i;
      if (lv.heavy_mask[gi]) {
        sum[0] += (double)lv.heavy_coords_init[gi * 3 + 0];
        sum[1] += (double)lv.heavy_coords_init[gi * 3 + 1];
        sum[2] += (double)lv.heavy_coords_init[gi * 3 + 2];
      }
    }
    const double inv_h = 1.0 / (double)(lv.n_heavy == 0 ? 1 : lv.n_heavy);
    const double ro[3] = {sum[0] * inv_h, sum[1] * inv_h, sum[2] * inv_h};
    double r2_sum = 0.0;
    uint32_t hi = 0;
    for (uint32_t i = 0; i < lv.n_atoms; ++i) {
      const uint32_t gi = lv.atom_base + i;
      const double dx = (double)lv.heavy_coords_init[gi * 3 + 0] - ro[0];
      const double dy = (double)lv.heavy_coords_init[gi * 3 + 1] - ro[1];
      const double dz = (double)lv.heavy_coords_init[gi * 3 + 2] - ro[2];
      s_ref[i * 3 + 0] = (float)dx;
      s_ref[i * 3 + 1] = (float)dy;
      s_ref[i * 3 + 2] = (float)dz;
      if (lv.heavy_mask[gi]) {
        s_heavy_idx[hi++] = i;
        r2_sum += dx * dx + dy * dy + dz * dz;
      }
    }
    const double gyr = sqrt(r2_sum * inv_h);
    gyration_radius = gyr > 1.0 ? gyr : 1.0;
    for (size_t i = 0; i < atoms3; ++i) { s_coords[i] = 0.0f; s_grad[i] = 0.0f; }
    for (size_t i = 0; i < 3u * sst; ++i) s_states[i] = 0.0;
    for (uint32_t i = 0; i < lv.n_atoms; ++i) ws.atom_to_heavy[i] = 0xFFFFFFFFu;
    for (uint32_t h = 0; h < lv.n_heavy; ++h) ws.atom_to_heavy[s_heavy_idx[h]] = h;
    for (uint32_t h = 0; h <= lv.n_heavy; ++h) ws.incidence_offsets[h] = 0u;
    for (uint32_t pp = lv.internal_begin; pp < lv.internal_end; ++pp) {
      const uint32_t hi2 = ws.atom_to_heavy[lv.internal_pair_i[pp] - lv.atom_base];
      const uint32_t hk2 = ws.atom_to_heavy[lv.internal_pair_j[pp] - lv.atom_base];
      ws.incidence_offsets[hi2] += 1u;
      ws.incidence_offsets[hk2] += 1u;
    }
    for (uint32_t pp = lv.pair14_begin; pp < lv.pair14_end; ++pp) {
      const uint32_t hi2 = ws.atom_to_heavy[lv.pair14_i[pp] - lv.atom_base];
      const uint32_t hk2 = ws.atom_to_heavy[lv.pair14_j[pp] - lv.atom_base];
      ws.incidence_offsets[hi2] += 1u;
      ws.incidence_offsets[hk2] += 1u;
    }
    uint32_t total_inc = 0u;
    for (uint32_t h = 0; h <= lv.n_heavy; ++h) {
      const uint32_t c = ws.incidence_offsets[h];
      ws.incidence_offsets[h] = total_inc;
      total_inc += c;
    }
    for (uint32_t h = 0; h < lv.n_heavy; ++h) {
      const uint32_t local_atom = s_heavy_idx[h];
      uint32_t pos = ws.incidence_offsets[h];
      for (uint32_t pp = lv.internal_begin; pp < lv.internal_end; ++pp) {
        const uint32_t ai = lv.internal_pair_i[pp] - lv.atom_base;
        const uint32_t ak = lv.internal_pair_j[pp] - lv.atom_base;
        if (ai == local_atom) ws.incidence_entries[pos++] = (pp - lv.internal_begin) | (1u << 29u);
        else if (ak == local_atom) ws.incidence_entries[pos++] = (pp - lv.internal_begin) | (1u << 30u);
      }
      for (uint32_t pp = lv.pair14_begin; pp < lv.pair14_end; ++pp) {
        const uint32_t ai = lv.pair14_i[pp] - lv.atom_base;
        const uint32_t ak = lv.pair14_j[pp] - lv.atom_base;
        if (ai == local_atom) ws.incidence_entries[pos++] = (pp - lv.pair14_begin) | (1u << 31u) | (1u << 29u);
        else if (ak == local_atom) ws.incidence_entries[pos++] = (pp - lv.pair14_begin) | (1u << 31u) | (1u << 30u);
      }
    }
    *ws.arch_count = 0u;
    *ws.eval_count = 0u;
  }
  sub_mem_fence();
  double *state0 = s_states;
  double *state1 = s_states + sst;

  SplitMix64 rng;
  if (lane == 0u) {
    rng.state = worker_seed_device(p.master_seed, walker_local);
    bool guided = false;
    if (p.guided_seed_offsets != nullptr && p.guided_seeds != nullptr) {
      const uint32_t gbegin = p.guided_seed_offsets[l];
      const uint32_t gend = p.guided_seed_offsets[l + 1u];
      if (walker_local < gend - gbegin) {
        const float *gs = p.guided_seeds + (size_t)(gbegin + walker_local) * 7u;
        state1[0] = (double)gs[0]; state1[1] = (double)gs[1]; state1[2] = (double)gs[2];
        double qraw[4] = {(double)gs[3], (double)gs[4], (double)gs[5], (double)gs[6]};
        double qn[4];
        quat_normalize(qraw, qn);
        state1[3] = qn[0]; state1[4] = qn[1]; state1[5] = qn[2]; state1[6] = qn[3];
        for (uint32_t k = 0; k < lv.n_rot; ++k) state1[7 + k] = 0.0;
        guided = true;
      }
    }
    if (!guided) random_initial_state_device(rng, lv, state1, sst);
  }
  sub_mem_fence();

  bfgs_minimize_sub_f32(a, lv, ws, state1, p.mc_bfgs_iters, 1.0e-4, 8u, ctrl, lane);
  double curr_e = 0.0;
  uint32_t eval_total = 0u;
  const double cluster_cutoff = (double)p.cluster_rmsd_milli / 1000.0;
  if (lane == 0u) {
    curr_e = ctrl->bfgs_f;
    eval_total = ctrl->bfgs_evals;
    copy_state_slot(state0, state1, sst);
    fk_full_f32_lane0(lv, state0, ws);
    insert_archive_f32(a, lv, ws, state0, ws.coords, curr_e, walker_local, 0u, cluster_cutoff);
  }
  sub_mem_fence();
  for (uint32_t step = 1u; step <= mc_steps_l; ++step) {
    if (lane == 0u) mutate_state_device(lv, state0, rng, gyration_radius, state1);
    sub_mem_fence();
    bfgs_minimize_sub_f32(a, lv, ws, state1, p.mc_bfgs_iters, 1.0e-4, 8u, ctrl, lane);
    if (lane == 0u) {
      const double opt_e = ctrl->bfgs_f;
      eval_total += ctrl->bfgs_evals;
      bool accept = false;
      if (opt_e <= curr_e) accept = true;
      else {
        const double prob = exp(-(opt_e - curr_e) / kKBtKcal);
        accept = rng.next_f64() < prob;
      }
      if (accept) { curr_e = opt_e; copy_state_slot(state0, state1, sst); }
      const uint32_t count = *ws.arch_count;
      bool should_try = count < local_cap;
      if (!should_try && count > 0u) {
        double max_e = -1.0e300;
        for (uint32_t e = 0; e < count; ++e) if (ws.arch_energy[e] > max_e) max_e = ws.arch_energy[e];
        should_try = opt_e < max_e;
      }
      if (should_try) {
        fk_full_f32_lane0(lv, state1, ws);
        insert_archive_f32(a, lv, ws, state1, ws.coords, opt_e, walker_local, step, cluster_cutoff);
      }
    }
    sub_mem_fence();
  }
  if (lane == 0u) *ws.eval_count = eval_total;
}

__device__ inline bool tuple_gt(double e, uint32_t w, uint32_t s, double le, uint32_t lw, uint32_t ls) {
  if (e != le) return e > le;
  if (w != lw) return w > lw;
  return s > ls;
}

__device__ inline bool tuple_lt(double e, uint32_t w, uint32_t s, double be, uint32_t bw, uint32_t bs) {
  if (e != be) return e < be;
  if (w != bw) return w < bw;
  return s < bs;
}

__global__ void __launch_bounds__(64) ils_merge_kernel(IlsKernelArgs a) {
  if (threadIdx.x != 0) return;
  const uint32_t l = blockIdx.x;
  const bg_hip_ils_batch_params_v1 &p = *a.params;
  const bg_hip_ils_ligand_soa_v1 &lg = *a.lig;
  if (l >= lg.num_ligands) return;
  LigandView lv = make_ligand_view(a, p, lg, l);
  const uint32_t sst = a.sst;
  const uint32_t cap = a.local_archive_cap;
  const size_t coords_len = (size_t)a.max_atoms * 3u;
  const size_t sst_bytes = (size_t)sst * sizeof(double);
  const size_t rec_doubles = (size_t)sst + coords_len + 1u;
  (void)rec_doubles;

  uint32_t heavy_local[BG_HIP_ILS_MAX_ATOMS];
  uint32_t n_heavy = 0;
  for (uint32_t i = 0; i < lv.n_atoms && n_heavy < BG_HIP_ILS_MAX_ATOMS; ++i) {
    const uint32_t gi = lv.atom_base + i;
    if (lv.heavy_mask[gi]) heavy_local[n_heavy++] = i;
  }
  if (n_heavy == 0) {
    for (uint32_t i = 0; i < lv.n_atoms && n_heavy < BG_HIP_ILS_MAX_ATOMS; ++i) heavy_local[n_heavy++] = i;
  }

  const uint32_t total_wg = a.total_workgroups;
  uint32_t total_entries = 0u;
  uint32_t total_evals = 0u;
  for (uint32_t wg = 0; wg < total_wg; ++wg) {
    if (p.walker_ligand_id[wg] != l) continue;
    total_entries += a.ws_arch_count[wg];
    total_evals += a.ws_eval_count[wg];
  }

  uint32_t *out_counts = (uint32_t *)a.out_base;
  uint32_t *out_evals = out_counts + a.params->ligand->num_ligands;
  char *records = a.out_base + a.out_header_bytes;
  char *lig_records = records + (size_t)l * (size_t)a.n_polish * (size_t)a.out_rec_bytes;

  auto record_at = [&](uint32_t slot) -> char * {
    return lig_records + (size_t)slot * (size_t)a.out_rec_bytes;
  };

  auto copy_entry_to_record = [&](uint32_t wg, uint32_t eslot, uint32_t dst_slot) {
    char *rec = record_at(dst_slot);
    double *dst_state = (double *)rec;
    double *dst_coords = (double *)(rec + sst_bytes);
    double *dst_energy = (double *)(rec + sst_bytes + coords_len * sizeof(double));
    uint32_t *dst_ids = (uint32_t *)(rec + rec_doubles * sizeof(double));
    const double *src_state = a.ws_arch_states + ((size_t)wg * cap + eslot) * sst;
    const double *src_coords = a.ws_arch_coords + ((size_t)wg * cap + eslot) * coords_len;
    for (uint32_t i = 0; i < sst; ++i) dst_state[i] = src_state[i];
    for (size_t i = 0; i < coords_len; ++i) dst_coords[i] = src_coords[i];
    dst_energy[0] = a.ws_arch_energy[(size_t)wg * cap + eslot];
    dst_ids[0] = a.ws_arch_worker[(size_t)wg * cap + eslot];
    dst_ids[1] = a.ws_arch_step[(size_t)wg * cap + eslot];
  };

  const double cutoff = (double)p.cluster_rmsd_milli / 1000.0;
  uint32_t selected = 0u;
  bool have_last = false;
  double last_e = 0.0;
  uint32_t last_w = 0u, last_s = 0u;
  while (selected < a.n_polish) {
    bool found = false;
    double best_e = 0.0;
    uint32_t best_w = 0u, best_s = 0u;
    uint32_t best_wg = 0u, best_slot = 0u;
    for (uint32_t wg = 0; wg < total_wg; ++wg) {
      if (p.walker_ligand_id[wg] != l) continue;
      const uint32_t cnt = a.ws_arch_count[wg];
      for (uint32_t eslot = 0; eslot < cnt; ++eslot) {
        const size_t idx = (size_t)wg * cap + eslot;
        const double e = a.ws_arch_energy[idx];
        const uint32_t w = a.ws_arch_worker[idx];
        const uint32_t s = a.ws_arch_step[idx];
        if (have_last && !tuple_gt(e, w, s, last_e, last_w, last_s)) continue;
        if (!found || tuple_lt(e, w, s, best_e, best_w, best_s)) {
          found = true; best_e = e; best_w = w; best_s = s; best_wg = wg; best_slot = eslot;
        }
      }
    }
    if (!found) break;
    have_last = true; last_e = best_e; last_w = best_w; last_s = best_s;
    const double *cand_coords = a.ws_arch_coords + ((size_t)best_wg * cap + best_slot) * coords_len;
    bool distinct = true;
    for (uint32_t s = 0; s < selected; ++s) {
      const double *sel_coords = (const double *)(record_at(s) + sst_bytes);
      const double r = heavy_rmsd_local(cand_coords, sel_coords, heavy_local, n_heavy);
      if (r < cutoff) { distinct = false; break; }
    }
    if (distinct) {
      copy_entry_to_record(best_wg, best_slot, selected);
      ++selected;
    }
  }
  const uint32_t cap6 = a.n_polish < 6u ? a.n_polish : 6u;
  const uint32_t backfill_target = cap6 < total_entries ? cap6 : total_entries;
  if (selected < backfill_target) {
    bool last_valid = false;
    double ble = 0.0;
    uint32_t blw = 0u, bls = 0u;
    while (selected < cap6) {
      bool found = false;
      double best_e = 0.0;
      uint32_t best_w = 0u, best_s = 0u, best_wg = 0u, best_slot = 0u;
      for (uint32_t wg = 0; wg < total_wg; ++wg) {
        if (p.walker_ligand_id[wg] != l) continue;
        const uint32_t cnt = a.ws_arch_count[wg];
        for (uint32_t eslot = 0; eslot < cnt; ++eslot) {
          const size_t idx = (size_t)wg * cap + eslot;
          const double e = a.ws_arch_energy[idx];
          const uint32_t w = a.ws_arch_worker[idx];
          const uint32_t s = a.ws_arch_step[idx];
          if (last_valid && !tuple_gt(e, w, s, ble, blw, bls)) continue;
          if (!found || tuple_lt(e, w, s, best_e, best_w, best_s)) {
            found = true; best_e = e; best_w = w; best_s = s; best_wg = wg; best_slot = eslot;
          }
        }
      }
      if (!found) break;
      last_valid = true; ble = best_e; blw = best_w; bls = best_s;
      bool already = false;
      for (uint32_t s = 0; s < selected; ++s) {
        const uint32_t *ids = (const uint32_t *)(record_at(s) + rec_doubles * sizeof(double));
        if (ids[0] == best_w && ids[1] == best_s) { already = true; break; }
      }
      if (!already) {
        copy_entry_to_record(best_wg, best_slot, selected);
        ++selected;
      }
    }
  }
  out_counts[l] = selected;
  out_evals[l] = total_evals;
}

__global__ void __launch_bounds__(64) ils_eval_pose_kernel(IlsKernelArgs a) {
  if (threadIdx.x != 0) return;
  const bg_hip_ils_batch_params_v1 &p = *a.params;
  const bg_hip_ils_ligand_soa_v1 &lg = *a.lig;
  const uint32_t l = a.fixed_ligand_index;
  if (l >= lg.num_ligands) return;
  LigandView lv = make_ligand_view(a, p, lg, l);
  WalkerWorkspace ws = make_workspace(a, 0u);
  for (size_t i = 0; i < (size_t)a.max_atoms * 3u; ++i) {
    ws.coords[i] = 0.0;
    ws.ref_local[i] = 0.0;
    ws.cart_grad[i] = 0.0;
  }
  double gyration_radius = 1.0;
  double root_origin[3] = {0.0, 0.0, 0.0};
  init_ligand_geometry(a, lv, ws, gyration_radius, root_origin);
  const uint32_t sst = a.sst;
  double *state = ws.states;
  for (uint32_t i = 0; i < sst; ++i) state[i] = a.fixed_state[i];
  fk_full(lv, state, ws, ws.coords, ws.r_nodes, ws.o_nodes, ws.u_axes);
  double *qgrad = ws.vec;
  const double energy = eval_from_coords(a, lv, ws, state, qgrad);
  *a.fixed_out_energy = energy;
  for (uint32_t i = 0; i < 6u + lv.n_rot; ++i) a.fixed_out_grad[i] = qgrad[i];
  for (uint32_t i = 0; i < lv.n_atoms * 3u; ++i) a.fixed_out_coords[i] = ws.coords[i];
  *a.fixed_out_n_atoms = lv.n_atoms;
}

// ---------------------------------------------------------------------------
// Host helpers: validation, device buffer cache, staging, grid/search APIs
// ---------------------------------------------------------------------------
bool host_device_qualified(char *name_out, size_t name_cap, char *arch_out, size_t arch_cap, char *err, size_t err_cap) {
  int count = 0;
  hipError_t e = hipGetDeviceCount(&count);
  if (e != hipSuccess) {
    fail_status(BG_HIP_ERR_UNAVAILABLE, err, err_cap, "HIP runtime unavailable (no ROCm device/runtime)");
    return false;
  }
  if (count <= 0) {
    fail_status(BG_HIP_ERR_UNAVAILABLE, err, err_cap, "no visible HIP device");
    return false;
  }
  int dev = 0;
  e = hipGetDevice(&dev);
  if (e != hipSuccess) {
    fail_status(BG_HIP_ERR_UNAVAILABLE, err, err_cap, hipGetErrorString(e));
    return false;
  }
  hipDeviceProp_t prop;
  e = hipGetDeviceProperties(&prop, dev);
  if (e != hipSuccess) {
    fail_status(BG_HIP_ERR_UNAVAILABLE, err, err_cap, hipGetErrorString(e));
    return false;
  }
  const char *arch = prop.gcnArchName;
  if (name_out != nullptr && name_cap > 0) {
    std::snprintf(name_out, name_cap, "%s", prop.name);
    name_out[name_cap - 1] = '\0';
  }
  if (arch_out != nullptr && arch_cap > 0) {
    std::snprintf(arch_out, arch_cap, "%s", arch == nullptr ? "" : arch);
    arch_out[arch_cap - 1] = '\0';
  }
  if (arch == nullptr || std::strstr(arch, "gfx1030") == nullptr) {
    fail_status(BG_HIP_ERR_UNAVAILABLE, err, err_cap, "HIP device is not qualified gfx1030");
    return false;
  }
  return true;
}

void *hip_cache_ensure(void **cache_ptr, size_t *cache_bytes, size_t need, hipError_t &err) {
  err = hipSuccess;
  if (need == 0) need = 8;
  if (*cache_ptr != nullptr && *cache_bytes >= need) return *cache_ptr;
  if (*cache_ptr != nullptr) {
    err = hipFree(*cache_ptr);
    *cache_ptr = nullptr;
    *cache_bytes = 0;
    if (err != hipSuccess) return nullptr;
  }
  void *ptr = nullptr;
  err = hipMalloc(&ptr, need);
  if (err != hipSuccess) return nullptr;
  *cache_ptr = ptr;
  *cache_bytes = need;
  return ptr;
}

struct DeviceCache {
  void *ptr = nullptr;
  size_t bytes = 0;
};

DeviceCache g_input_cache;
DeviceCache g_workspace_cache;
DeviceCache g_output_cache;
double g_last_h2d_ms = 0.0;
double g_last_search_ms = 0.0;
double g_last_merge_ms = 0.0;
double g_last_d2h_ms = 0.0;
double g_last_host_ms = 0.0;
uint32_t g_last_launch_count = 0;
uint32_t g_last_total_wg = 0;
uint64_t g_last_total_evals = 0;
uint32_t g_last_pack_factor = 1;
uint32_t g_last_packed_blocks = 0;
uint32_t g_last_single_blocks = 0;
uint32_t g_last_launch_blocks = 0;

inline double now_ms() {
  using namespace std::chrono;
  return duration<double, std::milli>(steady_clock::now().time_since_epoch()).count();
}

struct Piece {
  const void *src;
  size_t bytes;
  size_t offset;
  size_t align;
};

struct Stager {
  std::vector<Piece> pieces;
  size_t cursor = 0;
  size_t add(const void *src, size_t bytes, size_t align = 8) {
    if (align < 1) align = 1;
    cursor = (cursor + align - 1) & ~(align - 1);
    const size_t off = cursor;
    cursor += bytes;
    pieces.push_back(Piece{src, bytes, off, align});
    return off;
  }
  size_t add_empty(size_t align = 8) {
    cursor = (cursor + align - 1) & ~(align - 1);
    return cursor;
  }
  size_t total_aligned() const { return (cursor + 7) & ~(size_t)7; }
};

bool ptr_nonnull_for(const void *p, size_t count) { return count == 0 || p != nullptr; }

bool all_finite_f64(const double *p, size_t n) {
  for (size_t i = 0; i < n; ++i) {
    if (!(p[i] == p[i]) || p[i] > 1.0e300 || p[i] < -1.0e300) return false;
  }
  return true;
}

bool all_finite_f32(const float *p, size_t n) {
  for (size_t i = 0; i < n; ++i) {
    if (!(p[i] == p[i]) || p[i] > 1.0e30f || p[i] < -1.0e30f) return false;
  }
  return true;
}

bool validate_grid_params(const bg_hip_grid_params *p, char *err, size_t cap) {
  if (p == nullptr) return fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "grid params is null"), false;
  if (p->struct_size != sizeof(bg_hip_grid_params) || p->abi_version != BG_HIP_ABI_VERSION) {
    return fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "grid params header/size mismatch"), false;
  }
  if (p->dims[0] == 0 || p->dims[1] == 0 || p->dims[2] == 0 ||
      p->dims[0] > BG_HIP_GRID_MAX_DIMS || p->dims[1] > BG_HIP_GRID_MAX_DIMS || p->dims[2] > BG_HIP_GRID_MAX_DIMS) {
    return fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "grid dims out of bounds"), false;
  }
  if (!(p->spacing > 0.05 && p->spacing <= 2.0) || !std::isfinite(p->spacing)) {
    return fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "invalid grid spacing"), false;
  }
  if (!(p->r_on > 0.0 && p->r_cut > p->r_on) || !std::isfinite(p->r_cut)) {
    return fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "invalid r_on/r_cut"), false;
  }
  if (!(p->n_lt >= 1 && p->n_lt <= BG_HIP_ILS_MAX_LIG_TYPES)) {
    return fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "invalid n_lt"), false;
  }
  if (!ptr_nonnull_for(p->rec_coords, (size_t)p->n_rec * 3) ||
      !ptr_nonnull_for(p->rec_radii, p->n_rec) ||
      !ptr_nonnull_for(p->rec_vdw, p->n_rec) ||
      !ptr_nonnull_for(p->rec_flags, p->n_rec) ||
      p->lig_type_radii == nullptr || p->lig_type_flags == nullptr) {
    return fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "null grid input array"), false;
  }
  if (!all_finite_f32(p->rec_coords, (size_t)p->n_rec * 3) ||
      !all_finite_f32(p->rec_radii, p->n_rec) ||
      !all_finite_f32(p->rec_vdw, p->n_rec) ||
      !all_finite_f32(p->lig_type_radii, p->n_lt)) {
    return fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "non-finite grid input"), false;
  }
  for (uint32_t i = 0; i < p->n_rec; ++i) {
    if (p->rec_flags[i] & 0xE0u) {
      return fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "rec_flags reserved bits 5..7 must be zero"), false;
    }
  }
  for (uint32_t i = 0; i < p->n_lt; ++i) {
    if (p->lig_type_flags[i] & 0xF8u) {
      return fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "lig_type_flags reserved bits must be zero"), false;
    }
  }
  return true;
}

} // namespace

extern "C" {

bg_hip_status bg_hip_grid_build(
    const bg_hip_grid_params *params,
    bg_hip_receptor_grid **out_grid,
    uint64_t *out_grid_bytes,
    float *out_build_ms,
    char *err_buf, size_t err_buf_len) {
  clear_error(err_buf, err_buf_len);
  if (out_grid == nullptr) {
    return fail_status(BG_HIP_ERR_INVALID_ARG, err_buf, err_buf_len, "out_grid is null");
  }
  *out_grid = nullptr;
  if (!validate_grid_params(params, err_buf, err_buf_len)) return BG_HIP_ERR_INVALID_ARG;
  char device_name[256];
  char gpu_arch[128];
  if (!host_device_qualified(device_name, sizeof(device_name), gpu_arch, sizeof(gpu_arch), err_buf, err_buf_len)) {
    return BG_HIP_ERR_UNAVAILABLE;
  }
  const double t_start = now_ms();
  const uint32_t nx = params->dims[0], ny = params->dims[1], nz = params->dims[2];
  const size_t voxels = (size_t)nx * ny * nz;
  if (voxels > (size_t)4000u * 4000u * 4000u) {
    return fail_status(BG_HIP_ERR_INVALID_ARG, err_buf, err_buf_len, "grid too large");
  }
  const double hi_bound[3] = {
      params->origin[0] + (double)(nx - 1) * params->spacing,
      params->origin[1] + (double)(ny - 1) * params->spacing,
      params->origin[2] + (double)(nz - 1) * params->spacing};

  struct ActiveRec { double x, y, z; uint32_t rtype; };
  std::vector<ActiveRec> active;
  struct RecType { float radius; uint8_t flags; uint32_t radius_bits; };
  std::vector<RecType> rec_types;
  std::unordered_map<uint64_t, uint32_t> rec_type_map;
  const double r_cut = params->r_cut;
  for (uint32_t i = 0; i < params->n_rec; ++i) {
    const double px = (double)params->rec_coords[i * 3 + 0];
    const double py = (double)params->rec_coords[i * 3 + 1];
    const double pz = (double)params->rec_coords[i * 3 + 2];
    if (px < params->origin[0] - r_cut || px > hi_bound[0] + r_cut ||
        py < params->origin[1] - r_cut || py > hi_bound[1] + r_cut ||
        pz < params->origin[2] - r_cut || pz > hi_bound[2] + r_cut) {
      continue;
    }
    const uint8_t flags = params->rec_flags[i] & 0x0Fu; // bits 0..3 define physical rec type; bit4 preserved in metadata
    uint32_t bits = 0;
    std::memcpy(&bits, &params->rec_radii[i], sizeof(bits));
    const uint64_t key = ((uint64_t)bits << 8) | (uint64_t)flags;
    auto it = rec_type_map.find(key);
    uint32_t rt = 0;
    if (it == rec_type_map.end()) {
      rt = (uint32_t)rec_types.size();
      rec_types.push_back(RecType{params->rec_radii[i], flags, bits});
      rec_type_map.emplace(key, rt);
    } else {
      rt = it->second;
    }
    active.push_back(ActiveRec{px, py, pz, rt});
  }
  const uint32_t n_rt = (uint32_t)rec_types.size();
  const uint32_t n_active = (uint32_t)active.size();
  const uint32_t n_lt = params->n_lt;
  const uint32_t n_bins = (uint32_t)std::ceil(r_cut / kRadialTableDr) + 2u;

  // Pauli CSR grid built host-side and uploaded once to VRAM (matches Rust FlatPauliCellGrid)
  const double pad = kPauliCellSize;
  double p_origin[3] = {params->origin[0] - pad, params->origin[1] - pad, params->origin[2] - pad};
  const double p_inv_cell = 1.0 / kPauliCellSize;
  uint32_t p_dims[3];
  for (int ax = 0; ax < 3; ++ax) {
    const double span = hi_bound[ax] + pad - p_origin[ax];
    uint32_t d = (uint32_t)std::ceil(span * p_inv_cell);
    if (d < 1) d = 1;
    p_dims[ax] = d;
  }
  const size_t p_cells = (size_t)p_dims[0] * p_dims[1] * p_dims[2];
  struct PauliRaw { uint64_t cell; double x, y, z, vdw; };
  std::vector<PauliRaw> p_raw;
  for (uint32_t i = 0; i < params->n_rec; ++i) {
    if (params->rec_flags[i] & BG_HIP_REC_FLAG_METAL) continue;
    const double px = (double)params->rec_coords[i * 3 + 0];
    const double py = (double)params->rec_coords[i * 3 + 1];
    const double pz = (double)params->rec_coords[i * 3 + 2];
    const int cx = (int)std::floor((px - p_origin[0]) * p_inv_cell);
    const int cy = (int)std::floor((py - p_origin[1]) * p_inv_cell);
    const int cz = (int)std::floor((pz - p_origin[2]) * p_inv_cell);
    if (cx < 0 || cy < 0 || cz < 0 || cx >= (int)p_dims[0] || cy >= (int)p_dims[1] || cz >= (int)p_dims[2]) continue;
    const uint64_t cid = ((uint64_t)cz * p_dims[1] + (uint64_t)cy) * p_dims[0] + (uint64_t)cx;
    p_raw.push_back(PauliRaw{cid, px, py, pz, (double)params->rec_vdw[i]});
  }
  std::vector<uint32_t> p_offsets(p_cells + 1, 0u);
  for (const auto &a : p_raw) p_offsets[(size_t)a.cell + 1] += 1u;
  for (size_t i = 0; i < p_cells; ++i) p_offsets[i + 1] += p_offsets[i];
  std::vector<double> p_atoms(p_raw.size() * 4u);
  std::vector<uint32_t> cursor(p_offsets.begin(), p_offsets.begin() + p_cells);
  for (const auto &a : p_raw) {
    const uint32_t pos = cursor[(size_t)a.cell]++;
    p_atoms[(size_t)pos * 4u + 0] = a.x;
    p_atoms[(size_t)pos * 4u + 1] = a.y;
    p_atoms[(size_t)pos * 4u + 2] = a.z;
    p_atoms[(size_t)pos * 4u + 3] = a.vdw;
  }

  // Coarse-cell conservative neighbor CSR (3x3x3 cells of kPauliCellSize) preserving
  // the exact Wave B cell/atom iteration order, with float4 contiguous atoms.
  struct CellOffset { int dz, dy, dx; };
  std::vector<uint32_t> p_nbr_offsets(p_cells + 1u, 0u);
  std::vector<float> p_nbr_atoms;
  {
    struct OccCell { int cz, cy, cx; uint32_t start, count; };
    std::vector<OccCell> occ;
    const uint32_t pnx = p_dims[0], pny = p_dims[1], pnz = p_dims[2];
    for (uint32_t cz = 0; cz < pnz; ++cz) {
      for (uint32_t cy = 0; cy < pny; ++cy) {
        for (uint32_t cx = 0; cx < pnx; ++cx) {
          const size_t cid = ((size_t)cz * pny + cy) * pnx + cx;
          const uint32_t st = p_offsets[cid];
          const uint32_t en = p_offsets[cid + 1u];
          if (en > st) occ.push_back(OccCell{(int)cz, (int)cy, (int)cx, st, en - st});
        }
      }
    }
    std::vector<CellOffset> coarse_offsets;
    for (int dz = -1; dz <= 1; ++dz) {
      for (int dy = -1; dy <= 1; ++dy) {
        for (int dx = -1; dx <= 1; ++dx) coarse_offsets.push_back(CellOffset{dz, dy, dx});
      }
    }
    std::vector<uint32_t> counts(p_cells, 0u);
    for (const auto &off : coarse_offsets) {
      for (const auto &src : occ) {
        const int tz = src.cz - off.dz, ty = src.cy - off.dy, tx = src.cx - off.dx;
        if (tz < 0 || ty < 0 || tx < 0 || tz >= (int)pnz || ty >= (int)pny || tx >= (int)pnx) continue;
        const size_t tcell = ((size_t)tz * pny + (size_t)ty) * pnx + (size_t)tx;
        counts[tcell] += src.count;
      }
    }
    uint32_t running = 0u;
    for (size_t i = 0; i < p_cells; ++i) {
      p_nbr_offsets[i] = running;
      running += counts[i];
    }
    p_nbr_offsets[p_cells] = running;
    p_nbr_atoms.assign((size_t)running * 4u, 0.0f);
    std::vector<uint32_t> cursor(p_nbr_offsets.begin(), p_nbr_offsets.begin() + p_cells);
    for (const auto &off : coarse_offsets) {
      for (const auto &src : occ) {
        const int tz = src.cz - off.dz, ty = src.cy - off.dy, tx = src.cx - off.dx;
        if (tz < 0 || ty < 0 || tx < 0 || tz >= (int)pnz || ty >= (int)pny || tx >= (int)pnx) continue;
        const size_t tcell = ((size_t)tz * pny + (size_t)ty) * pnx + (size_t)tx;
        uint32_t pos = cursor[tcell];
        for (uint32_t k = 0; k < src.count; ++k) {
          const uint32_t idx = src.start + k;
          p_nbr_atoms[(size_t)pos * 4u + 0u] = (float)p_atoms[(size_t)idx * 4u + 0u];
          p_nbr_atoms[(size_t)pos * 4u + 1u] = (float)p_atoms[(size_t)idx * 4u + 1u];
          p_nbr_atoms[(size_t)pos * 4u + 2u] = (float)p_atoms[(size_t)idx * 4u + 2u];
          p_nbr_atoms[(size_t)pos * 4u + 3u] = (float)p_atoms[(size_t)idx * 4u + 3u];
          ++pos;
        }
        cursor[tcell] = pos;
      }
    }
  }

  // Upload staging for grid build inputs
  Stager st;
  std::vector<uint32_t> rec_type_u32(active.size());
  std::vector<double> rec_x_f64(active.size()), rec_y_f64(active.size()), rec_z_f64(active.size());
  for (size_t i = 0; i < active.size(); ++i) {
    rec_x_f64[i] = active[i].x;
    rec_y_f64[i] = active[i].y;
    rec_z_f64[i] = active[i].z;
    rec_type_u32[i] = active[i].rtype;
  }
  std::vector<float> rt_radius(n_rt);
  std::vector<uint8_t> rt_flags(n_rt);
  for (uint32_t i = 0; i < n_rt; ++i) {
    rt_radius[i] = rec_types[i].radius;
    rt_flags[i] = rec_types[i].flags;
  }
  std::vector<uint8_t> lt_flags(n_lt);
  std::vector<float> lt_radius(n_lt);
  for (uint32_t i = 0; i < n_lt; ++i) {
    lt_radius[i] = params->lig_type_radii[i];
    lt_flags[i] = params->lig_type_flags[i];
  }
  const size_t off_rec_x = st.add(rec_x_f64.empty() ? nullptr : rec_x_f64.data(), active.size() * sizeof(double));
  const size_t off_rec_y = st.add(rec_y_f64.empty() ? nullptr : rec_y_f64.data(), active.size() * sizeof(double));
  const size_t off_rec_z = st.add(rec_z_f64.empty() ? nullptr : rec_z_f64.data(), active.size() * sizeof(double));
  const size_t off_rec_t = st.add(rec_type_u32.empty() ? nullptr : rec_type_u32.data(), active.size() * sizeof(uint32_t));
  const size_t off_rt_r = st.add(rt_radius.empty() ? nullptr : rt_radius.data(), n_rt * sizeof(float));
  const size_t off_rt_f = st.add(rt_flags.empty() ? nullptr : rt_flags.data(), n_rt * sizeof(uint8_t));
  const size_t off_lt_r = st.add(lt_radius.data(), n_lt * sizeof(float));
  const size_t off_lt_f = st.add(lt_flags.data(), n_lt * sizeof(uint8_t));
  const size_t in_total = st.total_aligned();
  hipError_t herr = hipSuccess;
  char *d_in = (char *)hip_cache_ensure(&g_input_cache.ptr, &g_input_cache.bytes, in_total, herr);
  if (d_in == nullptr) {
    return fail_hip(herr, err_buf, err_buf_len, "grid input hipMalloc");
  }
  std::vector<unsigned char> staging(in_total, 0);
  for (const auto &pc : st.pieces) {
    if (pc.bytes > 0 && pc.src != nullptr) std::memcpy(staging.data() + pc.offset, pc.src, pc.bytes);
  }
  herr = hipMemcpy(d_in, staging.data(), in_total, hipMemcpyHostToDevice);
  if (herr != hipSuccess) return fail_hip(herr, err_buf, err_buf_len, "grid input hipMemcpy");

  const uint64_t channels_bytes64 = (uint64_t)n_lt * (uint64_t)voxels * sizeof(float);
  const uint64_t radial_bytes64 = (uint64_t)n_rt * (uint64_t)n_lt * (uint64_t)n_bins * sizeof(float);
  float *d_radial = nullptr;
  float *d_channels = nullptr;
  uint32_t *d_p_offsets = nullptr;
  double *d_p_atoms = nullptr;
  uint32_t *d_p_nbr_offsets = nullptr;
  float *d_p_nbr_atoms = nullptr;
  auto cleanup_partial = [&]() {
    if (d_radial) { (void)hipFree(d_radial); d_radial = nullptr; }
    if (d_channels) { (void)hipFree(d_channels); d_channels = nullptr; }
    if (d_p_offsets) { (void)hipFree(d_p_offsets); d_p_offsets = nullptr; }
    if (d_p_atoms) { (void)hipFree(d_p_atoms); d_p_atoms = nullptr; }
    if (d_p_nbr_offsets) { (void)hipFree(d_p_nbr_offsets); d_p_nbr_offsets = nullptr; }
    if (d_p_nbr_atoms) { (void)hipFree(d_p_nbr_atoms); d_p_nbr_atoms = nullptr; }
  };
  if (channels_bytes64 > (uint64_t)12 * 1024 * 1024 * 1024) {
    return fail_status(BG_HIP_ERR_OOM, err_buf, err_buf_len, "grid channels exceed VRAM budget");
  }
  herr = hipMalloc(reinterpret_cast<void **>(&d_radial), (size_t)radial_bytes64);
  if (herr != hipSuccess) { cleanup_partial(); return fail_hip(herr, err_buf, err_buf_len, "radial hipMalloc"); }
  herr = hipMalloc(reinterpret_cast<void **>(&d_channels), (size_t)channels_bytes64);
  if (herr != hipSuccess) { cleanup_partial(); return fail_hip(herr, err_buf, err_buf_len, "channels hipMalloc"); }
  herr = hipMalloc(reinterpret_cast<void **>(&d_p_offsets), p_offsets.size() * sizeof(uint32_t));
  if (herr != hipSuccess) { cleanup_partial(); return fail_hip(herr, err_buf, err_buf_len, "pauli offsets hipMalloc"); }
  herr = hipMalloc(reinterpret_cast<void **>(&d_p_atoms), (p_atoms.empty() ? 4 : p_atoms.size()) * sizeof(double));
  if (herr != hipSuccess) { cleanup_partial(); return fail_hip(herr, err_buf, err_buf_len, "pauli atoms hipMalloc"); }
  herr = hipMemcpy(d_p_offsets, p_offsets.data(), p_offsets.size() * sizeof(uint32_t), hipMemcpyHostToDevice);
  if (herr != hipSuccess) { cleanup_partial(); return fail_hip(herr, err_buf, err_buf_len, "pauli offsets hipMemcpy"); }
  if (!p_atoms.empty()) {
    herr = hipMemcpy(d_p_atoms, p_atoms.data(), p_atoms.size() * sizeof(double), hipMemcpyHostToDevice);
    if (herr != hipSuccess) { cleanup_partial(); return fail_hip(herr, err_buf, err_buf_len, "pauli atoms hipMemcpy"); }
  }
  herr = hipMalloc(reinterpret_cast<void **>(&d_p_nbr_offsets), p_nbr_offsets.size() * sizeof(uint32_t));
  if (herr != hipSuccess) { cleanup_partial(); return fail_hip(herr, err_buf, err_buf_len, "pauli nbr offsets hipMalloc"); }
  herr = hipMalloc(reinterpret_cast<void **>(&d_p_nbr_atoms), (p_nbr_atoms.empty() ? 4u : p_nbr_atoms.size()) * sizeof(float));
  if (herr != hipSuccess) { cleanup_partial(); return fail_hip(herr, err_buf, err_buf_len, "pauli nbr atoms hipMalloc"); }
  herr = hipMemcpy(d_p_nbr_offsets, p_nbr_offsets.data(), p_nbr_offsets.size() * sizeof(uint32_t), hipMemcpyHostToDevice);
  if (herr != hipSuccess) { cleanup_partial(); return fail_hip(herr, err_buf, err_buf_len, "pauli nbr offsets hipMemcpy"); }
  if (!p_nbr_atoms.empty()) {
    herr = hipMemcpy(d_p_nbr_atoms, p_nbr_atoms.data(), p_nbr_atoms.size() * sizeof(float), hipMemcpyHostToDevice);
    if (herr != hipSuccess) { cleanup_partial(); return fail_hip(herr, err_buf, err_buf_len, "pauli nbr atoms hipMemcpy"); }
  }

  const double *d_rec_x = reinterpret_cast<const double *>(d_in + off_rec_x);
  const double *d_rec_y = reinterpret_cast<const double *>(d_in + off_rec_y);
  const double *d_rec_z = reinterpret_cast<const double *>(d_in + off_rec_z);
  const uint32_t *d_rec_t = reinterpret_cast<const uint32_t *>(d_in + off_rec_t);
  const float *d_rt_r = reinterpret_cast<const float *>(d_in + off_rt_r);
  const uint8_t *d_rt_f = reinterpret_cast<const uint8_t *>(d_in + off_rt_f);
  const float *d_lt_r = reinterpret_cast<const float *>(d_in + off_lt_r);
  const uint8_t *d_lt_f = reinterpret_cast<const uint8_t *>(d_in + off_lt_f);

  const uint64_t radial_total = (uint64_t)n_rt * n_lt * n_bins;
  if (radial_total > 0) {
    const uint32_t threads = 256;
    uint32_t blocks = (uint32_t)((radial_total + threads - 1) / threads);
    if (blocks > 65535) blocks = 65535;
    hipLaunchKernelGGL(grid_radial_kernel, dim3(blocks), dim3(threads), 0, 0,
        d_rt_r, d_rt_f, n_rt, d_lt_r, d_lt_f, n_lt, n_bins,
        params->r_on, r_cut, params->w_g1, params->w_g2, params->w_rep,
        params->w_hyd, params->w_hb, params->soft_rep_scale, d_radial);
  }
  {
    const uint32_t ny_tiles = (ny + kGridFillTileY - 1u) / kGridFillTileY;
    const uint32_t nx_tiles = (nx + 63u) / 64u;
    const dim3 grid(nz * ny_tiles, nx_tiles, 1);
    hipLaunchKernelGGL(grid_fill_kernel, grid, dim3(64), 0, 0,
        d_rec_x, d_rec_y, d_rec_z, d_rec_t, n_active, n_rt, n_lt, d_radial, n_bins,
        nx, ny, nz, params->origin[0], params->origin[1], params->origin[2],
        params->spacing, r_cut, ny_tiles, nx_tiles, d_channels);
  }
  herr = hipDeviceSynchronize();
  if (herr != hipSuccess) { cleanup_partial(); return fail_hip(herr, err_buf, err_buf_len, "grid build kernel"); }
  (void)hipFree(d_radial);
  d_radial = nullptr;

  auto *grid = new (std::nothrow) bg_hip_receptor_grid();
  if (grid == nullptr) { cleanup_partial(); return fail_status(BG_HIP_ERR_OOM, err_buf, err_buf_len, "grid handle allocation failed"); }
  grid->dims[0] = nx; grid->dims[1] = ny; grid->dims[2] = nz;
  grid->origin[0] = params->origin[0]; grid->origin[1] = params->origin[1]; grid->origin[2] = params->origin[2];
  grid->spacing = params->spacing;
  grid->inv_spacing = 1.0 / params->spacing;
  grid->r_on = params->r_on;
  grid->r_cut = params->r_cut;
  grid->w_g1 = params->w_g1; grid->w_g2 = params->w_g2; grid->w_rep = params->w_rep;
  grid->w_hyd = params->w_hyd; grid->w_hb = params->w_hb;
  grid->soft_rep_scale = params->soft_rep_scale;
  grid->core_vdw_ratio = params->core_vdw_ratio;
  grid->w_core = params->w_core;
  grid->n_lt = n_lt;
  grid->n_rec = params->n_rec;
  grid->d_channels = d_channels;
  grid->d_pauli_offsets = d_p_offsets;
  grid->d_pauli_atoms = d_p_atoms;
  grid->d_pauli_nbr_offsets = d_p_nbr_offsets;
  grid->d_pauli_nbr_atoms = d_p_nbr_atoms;
  grid->pauli_dims[0] = p_dims[0]; grid->pauli_dims[1] = p_dims[1]; grid->pauli_dims[2] = p_dims[2];
  grid->pauli_origin[0] = p_origin[0]; grid->pauli_origin[1] = p_origin[1]; grid->pauli_origin[2] = p_origin[2];
  grid->pauli_nbr_origin[0] = p_origin[0]; grid->pauli_nbr_origin[1] = p_origin[1]; grid->pauli_nbr_origin[2] = p_origin[2];
  grid->pauli_nbr_inv_cell = p_inv_cell;
  grid->pauli_nbr_dims[0] = p_dims[0]; grid->pauli_nbr_dims[1] = p_dims[1]; grid->pauli_nbr_dims[2] = p_dims[2];
  grid->pauli_max_rec_vdw = 0.0;
  grid->pauli_inv_cell = p_inv_cell;
  grid->pauli_core_ratio = params->core_vdw_ratio;
  grid->pauli_w_core = params->w_core;
  grid->n_pauli_atoms = (uint32_t)p_raw.size();
  grid->host_rec_flags.assign(params->rec_flags, params->rec_flags + params->n_rec);
  grid->grid_bytes = channels_bytes64 +
      (uint64_t)(p_offsets.size() * sizeof(uint32_t)) +
      (uint64_t)(p_atoms.size() * sizeof(double)) +
      (uint64_t)(p_nbr_offsets.size() * sizeof(uint32_t)) +
      (uint64_t)(p_nbr_atoms.size() * sizeof(float));
  *out_grid = grid;
  if (out_grid_bytes != nullptr) *out_grid_bytes = grid->grid_bytes;
  if (out_build_ms != nullptr) *out_build_ms = (float)(now_ms() - t_start);
  return BG_HIP_OK;
}

void bg_hip_grid_destroy(bg_hip_receptor_grid *grid) {
  if (grid == nullptr) return;
  if (grid->d_channels != nullptr) (void)hipFree(grid->d_channels);
  if (grid->d_pauli_offsets != nullptr) (void)hipFree(grid->d_pauli_offsets);
  if (grid->d_pauli_atoms != nullptr) (void)hipFree(grid->d_pauli_atoms);
  if (grid->d_pauli_nbr_offsets != nullptr) (void)hipFree(grid->d_pauli_nbr_offsets);
  if (grid->d_pauli_nbr_atoms != nullptr) (void)hipFree(grid->d_pauli_nbr_atoms);
  delete grid;
}

} // extern "C" (temporarily closed for host C++ helpers)

namespace {

struct BatchMeta {
  uint32_t L = 0;
  uint32_t total_wg = 0;
  uint32_t max_atoms = 0;
  uint32_t max_heavy = 0;
  uint32_t max_nodes = 0;
  uint32_t max_rot = 0;
  uint32_t max_d = 0;
  uint32_t sst = 0;
  uint32_t cap = 0;
  uint32_t n_polish = 0;
  uint32_t total_node_atom_entries = 0;
  uint32_t max_internal_pairs = 0;
  uint32_t max_pair14 = 0;
  uint64_t total_basins_capacity = 0;
};

bool validate_batch_params(
    const bg_hip_ils_batch_params_v1 *p,
    BatchMeta &m,
    char *err, size_t cap,
    uint32_t *total_mc_evals_out = nullptr) {
  (void)total_mc_evals_out;
  if (p == nullptr) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "batch params is null");
    return false;
  }
  if (p->struct_size != sizeof(bg_hip_ils_batch_params_v1) || p->abi_version != BG_HIP_ABI_VERSION) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "batch params header/size mismatch");
    return false;
  }
  const bg_hip_ils_ligand_soa_v1 *lg = p->ligand;
  if (p->grid == nullptr || lg == nullptr) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "batch params grid/ligand is null");
    return false;
  }
  if (lg->struct_size != sizeof(bg_hip_ils_ligand_soa_v1) || lg->abi_version != BG_HIP_ABI_VERSION) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "ligand soa header/size mismatch");
    return false;
  }
  const bg_hip_receptor_grid *g = p->grid;
  const uint32_t L = lg->num_ligands;
  if (L == 0 || L > BG_HIP_ILS_MAX_BATCH_LIGANDS) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "num_ligands out of bounds");
    return false;
  }
  if (p->n_polish == 0 || p->n_polish > BG_HIP_ILS_MAX_N_POLISH) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "n_polish out of bounds");
    return false;
  }
  if (p->local_archive_cap == 0 || p->local_archive_cap > kMaxLocalArchive) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "local_archive_cap out of bounds");
    return false;
  }
  if (p->mc_bfgs_iters == 0 || p->mc_bfgs_iters > 4096) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "mc_bfgs_iters out of bounds");
    return false;
  }
  if (!ptr_nonnull_for(lg->ligand_offsets, L + 1) || !ptr_nonnull_for(lg->heavy_offsets, L + 1) ||
      !ptr_nonnull_for(lg->node_offsets, L + 1) || !ptr_nonnull_for(lg->internal_pair_offsets, L + 1) ||
      !ptr_nonnull_for(lg->pair_14_offsets, L + 1) || lg->heavy_mask == nullptr ||
      lg->heavy_coords_init == nullptr || lg->lig_heavy_vdw == nullptr ||
      lg->lig_type_of_heavy == nullptr || lg->node_parent == nullptr ||
      lg->node_axis_atom_a == nullptr || lg->node_axis_atom_b == nullptr ||
      lg->node_atom_offsets == nullptr || lg->node_atom_indices == nullptr ||
      lg->node_dfs_order == nullptr || lg->atom_to_node == nullptr ||
      lg->num_rotatable_bonds == nullptr || lg->internal_pair_i == nullptr ||
      lg->internal_pair_j == nullptr || lg->internal_pair_table_base == nullptr ||
      lg->internal_table_e == nullptr || lg->internal_table_de_dr == nullptr ||
      lg->pair_14_i == nullptr || lg->pair_14_j == nullptr || lg->pair_14_r_core == nullptr) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "null ligand SoA array");
    return false;
  }
  if (p->box_center == nullptr || p->box_half == nullptr) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "box arrays null");
    return false;
  }
  if (!ptr_nonnull_for(p->per_ligand_exhaustiveness, L) || !ptr_nonnull_for(p->per_ligand_mc_steps, L) ||
      !ptr_nonnull_for(p->walker_ligand_id, p->total_workgroups) ||
      !ptr_nonnull_for(p->walker_local_id, p->total_workgroups)) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "null batch scheduling array");
    return false;
  }
  const uint64_t max_total_wg = (uint64_t)BG_HIP_ILS_MAX_BATCH_WORKGROUPS * 16u;
  if (p->total_workgroups == 0 || (uint64_t)p->total_workgroups > max_total_wg) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "total_workgroups out of bounds");
    return false;
  }
  const uint32_t expected_bins = (uint32_t)std::ceil(g->r_cut / kRadialTableDr) + 2u;
  if (lg->internal_table_n_bins != expected_bins || lg->internal_table_n_bins < 3) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "internal_table_n_bins mismatch with grid r_cut");
    return false;
  }
  if (!(lg->internal_table_inv_dr > 199.0f && lg->internal_table_inv_dr < 201.0f) ||
      !std::isfinite(lg->internal_table_r_cut_sq)) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "internal table inverse dr / r_cut_sq invalid");
    return false;
  }
  // offsets monotonic & terminal values
  auto check_offsets = [&](const uint32_t *arr, uint32_t expected_total, uint32_t max_per) -> bool {
    if (arr[0] != 0) return false;
    for (uint32_t i = 0; i < L; ++i) {
      if (arr[i + 1] < arr[i]) return false;
      const uint32_t len = arr[i + 1] - arr[i];
      if (max_per > 0 && len > max_per) return false;
    }
    return arr[L] == expected_total;
  };
  if (!check_offsets(lg->ligand_offsets, lg->total_atoms, BG_HIP_ILS_MAX_ATOMS) ||
      !check_offsets(lg->heavy_offsets, lg->total_heavy_atoms, BG_HIP_ILS_MAX_ATOMS) ||
      !check_offsets(lg->node_offsets, lg->total_nodes, BG_HIP_ILS_MAX_NODES) ||
      !check_offsets(lg->internal_pair_offsets, lg->total_internal_pairs, BG_HIP_ILS_MAX_INTERNAL_PAIRS) ||
      !check_offsets(lg->pair_14_offsets, lg->total_pair_14, BG_HIP_ILS_MAX_PAIR_14)) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "offset array invalid or terminal mismatch");
    return false;
  }
  if (lg->total_atoms == 0 || lg->total_nodes == 0 || lg->total_heavy_atoms == 0) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "empty ligand totals not supported");
    return false;
  }
  if (lg->node_atom_offsets[0] != 0) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "node_atom_offsets[0] must be zero");
    return false;
  }
  for (uint32_t n = 0; n < lg->total_nodes; ++n) {
    if (lg->node_atom_offsets[n + 1] < lg->node_atom_offsets[n]) {
      fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "node_atom_offsets not monotonic");
      return false;
    }
  }
  const uint32_t node_atom_entries = lg->node_atom_offsets[lg->total_nodes];
  if (node_atom_entries > (uint64_t)lg->total_nodes * 4096u) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "node_atom_indices too large");
    return false;
  }
  m.total_node_atom_entries = node_atom_entries;
  if (lg->total_internal_table_entries > (uint64_t)lg->total_internal_pairs * (uint64_t)expected_bins) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "internal table entries exceed pair capacity product");
    return false;
  }
  if (!all_finite_f32(lg->heavy_coords_init, (size_t)lg->total_atoms * 3) ||
      !all_finite_f32(lg->lig_heavy_vdw, lg->total_heavy_atoms) ||
      !all_finite_f32(lg->internal_table_e, lg->total_internal_table_entries) ||
      !all_finite_f32(lg->internal_table_de_dr, lg->total_internal_table_entries) ||
      !all_finite_f32(lg->pair_14_r_core, lg->total_pair_14) ||
      !all_finite_f32(p->box_center, (size_t)L * 3) ||
      !all_finite_f32(p->box_half, (size_t)L * 3)) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "non-finite ligand/batch array");
    return false;
  }
  for (uint32_t l = 0; l < L; ++l) {
    const uint32_t a0 = lg->ligand_offsets[l], a1 = lg->ligand_offsets[l + 1];
    const uint32_t h0 = lg->heavy_offsets[l], h1 = lg->heavy_offsets[l + 1];
    const uint32_t n0 = lg->node_offsets[l], n1 = lg->node_offsets[l + 1];
    const uint32_t n_atoms = a1 - a0;
    const uint32_t n_heavy = h1 - h0;
    const uint32_t n_nodes = n1 - n0;
    const uint32_t n_rot = lg->num_rotatable_bonds[l];
    if (n_atoms == 0 || n_atoms > BG_HIP_ILS_MAX_ATOMS || n_heavy == 0 ||
        n_nodes != n_rot + 1u || n_rot > BG_HIP_ILS_MAX_ROTORS || n_nodes > BG_HIP_ILS_MAX_NODES) {
      fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "per-ligand atom/node/rotor bounds invalid");
      return false;
    }
    uint32_t mask_heavy = 0;
    for (uint32_t i = a0; i < a1; ++i) {
      if (lg->heavy_mask[i] > 1u) {
        fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "heavy_mask values must be 0 or 1");
        return false;
      }
      mask_heavy += lg->heavy_mask[i];
    }
    if (mask_heavy != n_heavy) {
      fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "heavy_mask count mismatch with heavy_offsets");
      return false;
    }
    for (uint32_t hi = h0; hi < h1; ++hi) {
      if (lg->lig_heavy_vdw[hi] <= 0.0f) {
        fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "non-positive lig_heavy_vdw");
        return false;
      }
      if ((uint32_t)lg->lig_type_of_heavy[hi] >= g->n_lt) {
        fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "lig_type_of_heavy out of grid channel range");
        return false;
      }
    }
    for (uint32_t u = 0; u < n_nodes; ++u) {
      const uint32_t gn = n0 + u;
      const uint32_t parent = lg->node_parent[gn];
      if (u == 0) {
        if (parent != UINT32_MAX) {
          fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "root node_parent must be UINT32_MAX");
          return false;
        }
      } else {
        if (parent < n0 || parent >= gn) {
          fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "node_parent invalid (must precede child in preorder)");
          return false;
        }
      }
      const uint32_t aa = lg->node_axis_atom_a[gn];
      const uint32_t ab = lg->node_axis_atom_b[gn];
      if (u > 0 && (aa < a0 || aa >= a1 || ab < a0 || ab >= a1)) {
        fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "node axis atom out of ligand atom range");
        return false;
      }
      for (uint32_t pidx = lg->node_atom_offsets[gn]; pidx < lg->node_atom_offsets[gn + 1]; ++pidx) {
        const uint32_t ga = lg->node_atom_indices[pidx];
        if (ga < a0 || ga >= a1) {
          fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "node_atom_indices out of ligand atom range");
          return false;
        }
      }
    }
    for (uint32_t i = a0; i < a1; ++i) {
      const uint32_t gn = lg->atom_to_node[i];
      if (gn < n0 || gn >= n1) {
        fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "atom_to_node out of ligand node range");
        return false;
      }
    }
    for (uint32_t pidx = lg->internal_pair_offsets[l]; pidx < lg->internal_pair_offsets[l + 1]; ++pidx) {
      const uint32_t gi = lg->internal_pair_i[pidx];
      const uint32_t gk = lg->internal_pair_j[pidx];
      if (gi < a0 || gi >= a1 || gk < a0 || gk >= a1) {
        fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "internal pair atom out of ligand range");
        return false;
      }
      const uint64_t tb = (uint64_t)lg->internal_pair_table_base[pidx];
      if (tb + (uint64_t)lg->internal_table_n_bins > (uint64_t)lg->total_internal_table_entries) {
        fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "internal_pair_table_base out of table range");
        return false;
      }
    }
    for (uint32_t pidx = lg->pair_14_offsets[l]; pidx < lg->pair_14_offsets[l + 1]; ++pidx) {
      const uint32_t gi = lg->pair_14_i[pidx];
      const uint32_t gk = lg->pair_14_j[pidx];
      if (gi < a0 || gi >= a1 || gk < a0 || gk >= a1 || !(lg->pair_14_r_core[pidx] > 0.0f)) {
        fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "pair14 atom/range invalid");
        return false;
      }
    }
    for (int axis = 0; axis < 3; ++axis) {
      if (p->box_half[l * 3 + axis] < 0.0f) {
        fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "box_half must be non-negative");
        return false;
      }
    }
    const uint32_t n_ip = lg->internal_pair_offsets[l + 1] - lg->internal_pair_offsets[l];
    const uint32_t n_p14 = lg->pair_14_offsets[l + 1] - lg->pair_14_offsets[l];
    if (n_ip > m.max_internal_pairs) m.max_internal_pairs = n_ip;
    if (n_p14 > m.max_pair14) m.max_pair14 = n_p14;
    if (n_atoms > m.max_atoms) m.max_atoms = n_atoms;
    if (n_heavy > m.max_heavy) m.max_heavy = n_heavy;
    if (n_nodes > m.max_nodes) m.max_nodes = n_nodes;
    if (n_rot > m.max_rot) m.max_rot = n_rot;
  }
  m.L = L;
  m.cap = p->local_archive_cap;
  m.n_polish = p->n_polish;
  m.max_d = 6u + m.max_rot;
  m.sst = 7u + m.max_rot;

  // Scheduling validation
  uint64_t sum_e = 0;
  std::vector<uint8_t> seen((size_t)L * BG_HIP_ILS_MAX_WALKERS_PER_LIGAND, 0u);
  std::vector<uint32_t> counts(L, 0u);
  for (uint32_t l = 0; l < L; ++l) {
    const uint32_t e = p->per_ligand_exhaustiveness[l];
    if (e == 0 || e > BG_HIP_ILS_MAX_WALKERS_PER_LIGAND || p->per_ligand_mc_steps[l] == 0 ||
        p->per_ligand_mc_steps[l] > 1000000u) {
      fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "per_ligand exhaustiveness/mc_steps invalid");
      return false;
    }
    sum_e += e;
  }
  if (sum_e != p->total_workgroups) {
    fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "total_workgroups does not equal sum of per-ligand exhaustiveness");
    return false;
  }
  for (uint32_t wg = 0; wg < p->total_workgroups; ++wg) {
    const uint32_t l = p->walker_ligand_id[wg];
    const uint32_t w = p->walker_local_id[wg];
    if (l >= L || w >= p->per_ligand_exhaustiveness[l]) {
      fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "walker ligand/local id out of range");
      return false;
    }
    const size_t key = (size_t)l * BG_HIP_ILS_MAX_WALKERS_PER_LIGAND + w;
    if (seen[key]) {
      fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "walker mapping is not a bijection (duplicate)");
      return false;
    }
    seen[key] = 1u;
    counts[l] += 1u;
  }
  for (uint32_t l = 0; l < L; ++l) {
    if (counts[l] != p->per_ligand_exhaustiveness[l]) {
      fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "walker mapping does not cover all (ligand, walker) pairs");
      return false;
    }
  }
  // Guided seed validation
  if (p->num_guided_seeds > 0) {
    if (p->guided_seeds == nullptr || p->guided_seed_offsets == nullptr) {
      fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "guided seeds pointer null");
      return false;
    }
    const uint32_t *go = p->guided_seed_offsets;
    if (go[0] != 0) {
      fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "guided_seed_offsets[0] must be zero");
      return false;
    }
    for (uint32_t l = 0; l < L; ++l) {
      if (go[l + 1] < go[l]) {
        fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "guided_seed_offsets not monotonic");
        return false;
      }
    }
    if (go[L] != p->num_guided_seeds) {
      fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "guided_seed_offsets terminal mismatch");
      return false;
    }
    for (uint32_t s = 0; s < p->num_guided_seeds; ++s) {
      const float *seed = p->guided_seeds + (size_t)s * 7u;
      if (!all_finite_f32(seed, 7)) {
        fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "non-finite guided seed");
        return false;
      }
      if (fabs((double)seed[0]) > 100000.0 || fabs((double)seed[1]) > 100000.0 || fabs((double)seed[2]) > 100000.0) {
        fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "guided seed translation out of bounds");
        return false;
      }
      const double qn = sqrt((double)seed[3] * seed[3] + (double)seed[4] * seed[4] +
                             (double)seed[5] * seed[5] + (double)seed[6] * seed[6]);
      if (!(qn > 1.0e-12)) {
        fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "guided seed quaternion norm too small");
        return false;
      }
    }
  } else if (p->guided_seed_offsets != nullptr || p->guided_seeds != nullptr) {
    // tolerate null/ignored; if offsets given must be consistent? reject inconsistent arrays
    if (p->guided_seed_offsets != nullptr && p->guided_seed_offsets[L] != 0) {
      fail_status(BG_HIP_ERR_INVALID_ARG, err, cap, "guided_seed_offsets nonzero with num_guided_seeds=0");
      return false;
    }
  }
  m.total_wg = p->total_workgroups;
  return true;
}

struct WorkspacePointers {
  double *coords, *ref_local, *cart_grad;
  double *rnodes, *onodes, *uaxes, *forces, *torques;
  double *h, *vec, *states;
  uint32_t *heavy_idx;
  double *arch_states, *arch_coords, *arch_energy;
  uint32_t *arch_worker, *arch_step, *arch_count, *eval_count;
  double *pair_coeff;
  uint32_t *incidence_offsets, *incidence_entries, *atom_to_heavy;
  uint32_t *level_offsets, *level_nodes, *max_depth;
};

size_t align_up(size_t x, size_t a) { return (x + a - 1) & ~(a - 1); }

size_t workspace_layout(const BatchMeta &m, uint32_t total_wg, WorkspacePointers *out, char *base) {
  size_t off = 0;
  auto take_d = [&](size_t count) -> double * {
    off = align_up(off, 8);
    double *p = base == nullptr ? nullptr : reinterpret_cast<double *>(base + off);
    off += count * sizeof(double);
    return p;
  };
  auto take_u = [&](size_t count) -> uint32_t * {
    off = align_up(off, 4);
    uint32_t *p = base == nullptr ? nullptr : reinterpret_cast<uint32_t *>(base + off);
    off += count * sizeof(uint32_t);
    return p;
  };
  const size_t atoms3 = (size_t)m.max_atoms * 3u;
  const size_t nodes3 = (size_t)m.max_nodes * 3u;
  const size_t twg = total_wg;
  WorkspacePointers w{};
  w.coords = take_d(twg * atoms3);
  w.ref_local = take_d(twg * atoms3);
  w.cart_grad = take_d(twg * atoms3);
  w.rnodes = take_d(twg * (size_t)m.max_nodes * 9u);
  w.onodes = take_d(twg * nodes3);
  w.uaxes = take_d(twg * nodes3);
  w.forces = take_d(twg * nodes3);
  w.torques = take_d(twg * nodes3);
  w.h = take_d(twg * (size_t)m.max_d * m.max_d);
  w.vec = take_d(twg * 6u * (size_t)m.max_d);
  w.states = take_d(twg * 3u * (size_t)m.sst);
  w.heavy_idx = take_u(twg * m.max_heavy);
  w.arch_states = take_d(twg * m.cap * (size_t)m.sst);
  w.arch_coords = take_d(twg * m.cap * atoms3);
  w.arch_energy = take_d(twg * m.cap);
  w.arch_worker = take_u(twg * m.cap);
  w.arch_step = take_u(twg * m.cap);
  w.arch_count = take_u(twg);
  w.eval_count = take_u(twg);
  w.pair_coeff = take_d(twg * ((size_t)m.max_internal_pairs + (size_t)m.max_pair14));
  w.incidence_offsets = take_u(twg * ((size_t)m.max_heavy + 1u));
  w.incidence_entries = take_u(twg * (2u * ((size_t)m.max_internal_pairs + (size_t)m.max_pair14)));
  w.atom_to_heavy = take_u(twg * (size_t)m.max_atoms);
  w.level_offsets = take_u(twg * ((size_t)m.max_nodes + 1u));
  w.level_nodes = take_u(twg * (size_t)m.max_nodes);
  w.max_depth = take_u(twg);
  off = align_up(off, 8);
  if (out != nullptr) *out = w;
  return off;
}

struct UploadedInputs {
  void *device_base = nullptr;
  const bg_hip_ils_batch_params_v1 *d_params = nullptr;
  const bg_hip_ils_ligand_soa_v1 *d_lig = nullptr;
  size_t bytes = 0;
  double copy_ms = 0.0;
};

bool upload_search_inputs(
    const bg_hip_ils_batch_params_v1 *p,
    const BatchMeta &m,
    UploadedInputs &out,
    char *err, size_t err_cap) {
  const bg_hip_ils_ligand_soa_v1 *lg = p->ligand;
  const uint32_t L = m.L;
  Stager st;
  size_t off = 0;
  auto add_arr = [&](const void *src, size_t bytes, size_t align = 8) -> size_t {
    off = st.add(src, bytes, align);
    return off;
  };
  const size_t off_lig_off = add_arr(lg->ligand_offsets, (size_t)(L + 1) * 4, 4);
  const size_t off_h_off = add_arr(lg->heavy_offsets, (size_t)(L + 1) * 4, 4);
  const size_t off_n_off = add_arr(lg->node_offsets, (size_t)(L + 1) * 4, 4);
  const size_t off_ip_off = add_arr(lg->internal_pair_offsets, (size_t)(L + 1) * 4, 4);
  const size_t off_p14_off = add_arr(lg->pair_14_offsets, (size_t)(L + 1) * 4, 4);
  const size_t off_coords = add_arr(lg->heavy_coords_init, (size_t)lg->total_atoms * 3 * 4, 4);
  const size_t off_hmask = add_arr(lg->heavy_mask, (size_t)lg->total_atoms, 1);
  const size_t off_hvdw = add_arr(lg->lig_heavy_vdw, (size_t)lg->total_heavy_atoms * 4, 4);
  const size_t off_htype = add_arr(lg->lig_type_of_heavy, (size_t)lg->total_heavy_atoms * 2, 2);
  const size_t off_npar = add_arr(lg->node_parent, (size_t)lg->total_nodes * 4, 4);
  const size_t off_naxa = add_arr(lg->node_axis_atom_a, (size_t)lg->total_nodes * 4, 4);
  const size_t off_naxb = add_arr(lg->node_axis_atom_b, (size_t)lg->total_nodes * 4, 4);
  const size_t off_naoff = add_arr(lg->node_atom_offsets, (size_t)(lg->total_nodes + 1) * 4, 4);
  const size_t off_naind = add_arr(lg->node_atom_indices, (size_t)m.total_node_atom_entries * 4, 4);
  const size_t off_ndfs = add_arr(lg->node_dfs_order, (size_t)lg->total_nodes * 4, 4);
  const size_t off_aton = add_arr(lg->atom_to_node, (size_t)lg->total_atoms * 4, 4);
  const size_t off_nrot = add_arr(lg->num_rotatable_bonds, (size_t)L * 4, 4);
  const size_t off_ip_i = add_arr(lg->internal_pair_i, (size_t)lg->total_internal_pairs * 4, 4);
  const size_t off_ip_j = add_arr(lg->internal_pair_j, (size_t)lg->total_internal_pairs * 4, 4);
  const size_t off_ip_tb = add_arr(lg->internal_pair_table_base, (size_t)lg->total_internal_pairs * 4, 4);
  const size_t off_it_e = add_arr(lg->internal_table_e, (size_t)lg->total_internal_table_entries * 4, 4);
  const size_t off_it_de = add_arr(lg->internal_table_de_dr, (size_t)lg->total_internal_table_entries * 4, 4);
  const size_t off_p14_i = add_arr(lg->pair_14_i, (size_t)lg->total_pair_14 * 4, 4);
  const size_t off_p14_j = add_arr(lg->pair_14_j, (size_t)lg->total_pair_14 * 4, 4);
  const size_t off_p14_rc = add_arr(lg->pair_14_r_core, (size_t)lg->total_pair_14 * 4, 4);

  const size_t off_e = add_arr(p->per_ligand_exhaustiveness, (size_t)L * 4, 4);
  const size_t off_mc = add_arr(p->per_ligand_mc_steps, (size_t)L * 4, 4);
  const size_t off_wl = add_arr(p->walker_ligand_id, (size_t)p->total_workgroups * 4, 4);
  const size_t off_wloc = add_arr(p->walker_local_id, (size_t)p->total_workgroups * 4, 4);
  const size_t off_boxc = add_arr(p->box_center, (size_t)L * 3 * 4, 4);
  const size_t off_boxh = add_arr(p->box_half, (size_t)L * 3 * 4, 4);
  size_t off_gs = 0, off_gso = 0;
  const bool has_guided = p->num_guided_seeds > 0;
  if (has_guided) {
    off_gs = add_arr(p->guided_seeds, (size_t)p->num_guided_seeds * 7 * 4, 4);
    off_gso = add_arr(p->guided_seed_offsets, (size_t)(L + 1) * 4, 4);
  }
  const size_t off_dev_lig = st.add(nullptr, sizeof(bg_hip_ils_ligand_soa_v1), 8);
  const size_t off_dev_params = st.add(nullptr, sizeof(bg_hip_ils_batch_params_v1), 8);
  const size_t total = st.total_aligned();
  hipError_t herr = hipSuccess;
  const double t0 = now_ms();
  void *d_base = hip_cache_ensure(&g_input_cache.ptr, &g_input_cache.bytes, total, herr);
  if (d_base == nullptr) {
    fail_hip(herr, err, err_cap, "input hipMalloc");
    return false;
  }
  char *dc = reinterpret_cast<char *>(d_base);
  bg_hip_ils_ligand_soa_v1 dev_lig = *lg;
  dev_lig.ligand_offsets = reinterpret_cast<const uint32_t *>(dc + off_lig_off);
  dev_lig.heavy_offsets = reinterpret_cast<const uint32_t *>(dc + off_h_off);
  dev_lig.node_offsets = reinterpret_cast<const uint32_t *>(dc + off_n_off);
  dev_lig.internal_pair_offsets = reinterpret_cast<const uint32_t *>(dc + off_ip_off);
  dev_lig.pair_14_offsets = reinterpret_cast<const uint32_t *>(dc + off_p14_off);
  dev_lig.heavy_coords_init = reinterpret_cast<const float *>(dc + off_coords);
  dev_lig.heavy_mask = reinterpret_cast<const uint8_t *>(dc + off_hmask);
  dev_lig.lig_heavy_vdw = reinterpret_cast<const float *>(dc + off_hvdw);
  dev_lig.lig_type_of_heavy = reinterpret_cast<const uint16_t *>(dc + off_htype);
  dev_lig.node_parent = reinterpret_cast<const uint32_t *>(dc + off_npar);
  dev_lig.node_axis_atom_a = reinterpret_cast<const uint32_t *>(dc + off_naxa);
  dev_lig.node_axis_atom_b = reinterpret_cast<const uint32_t *>(dc + off_naxb);
  dev_lig.node_atom_offsets = reinterpret_cast<const uint32_t *>(dc + off_naoff);
  dev_lig.node_atom_indices = reinterpret_cast<const uint32_t *>(dc + off_naind);
  dev_lig.node_dfs_order = reinterpret_cast<const uint32_t *>(dc + off_ndfs);
  dev_lig.atom_to_node = reinterpret_cast<const uint32_t *>(dc + off_aton);
  dev_lig.num_rotatable_bonds = reinterpret_cast<const uint32_t *>(dc + off_nrot);
  dev_lig.internal_pair_i = reinterpret_cast<const uint32_t *>(dc + off_ip_i);
  dev_lig.internal_pair_j = reinterpret_cast<const uint32_t *>(dc + off_ip_j);
  dev_lig.internal_pair_table_base = reinterpret_cast<const uint32_t *>(dc + off_ip_tb);
  dev_lig.internal_table_e = reinterpret_cast<const float *>(dc + off_it_e);
  dev_lig.internal_table_de_dr = reinterpret_cast<const float *>(dc + off_it_de);
  dev_lig.pair_14_i = reinterpret_cast<const uint32_t *>(dc + off_p14_i);
  dev_lig.pair_14_j = reinterpret_cast<const uint32_t *>(dc + off_p14_j);
  dev_lig.pair_14_r_core = reinterpret_cast<const float *>(dc + off_p14_rc);

  bg_hip_ils_batch_params_v1 dev_params = *p;
  dev_params.grid = nullptr;
  dev_params.ligand = reinterpret_cast<const bg_hip_ils_ligand_soa_v1 *>(dc + off_dev_lig);
  dev_params.box_center = reinterpret_cast<const float *>(dc + off_boxc);
  dev_params.box_half = reinterpret_cast<const float *>(dc + off_boxh);
  dev_params.per_ligand_exhaustiveness = reinterpret_cast<const uint32_t *>(dc + off_e);
  dev_params.per_ligand_mc_steps = reinterpret_cast<const uint32_t *>(dc + off_mc);
  dev_params.walker_ligand_id = reinterpret_cast<const uint32_t *>(dc + off_wl);
  dev_params.walker_local_id = reinterpret_cast<const uint32_t *>(dc + off_wloc);
  if (has_guided) {
    dev_params.guided_seeds = reinterpret_cast<const float *>(dc + off_gs);
    dev_params.guided_seed_offsets = reinterpret_cast<const uint32_t *>(dc + off_gso);
  } else {
    dev_params.guided_seeds = nullptr;
    dev_params.guided_seed_offsets = nullptr;
    dev_params.num_guided_seeds = 0;
  }
  std::vector<unsigned char> staging(total, 0);
  for (const auto &pc : st.pieces) {
    if (pc.bytes > 0 && pc.src != nullptr) std::memcpy(staging.data() + pc.offset, pc.src, pc.bytes);
  }
  std::memcpy(staging.data() + off_dev_lig, &dev_lig, sizeof(dev_lig));
  std::memcpy(staging.data() + off_dev_params, &dev_params, sizeof(dev_params));
  herr = hipMemcpy(d_base, staging.data(), total, hipMemcpyHostToDevice);
  if (herr != hipSuccess) {
    fail_hip(herr, err, err_cap, "input hipMemcpy");
    return false;
  }
  out.device_base = d_base;
  out.d_params = reinterpret_cast<const bg_hip_ils_batch_params_v1 *>(dc + off_dev_params);
  out.d_lig = reinterpret_cast<const bg_hip_ils_ligand_soa_v1 *>(dc + off_dev_lig);
  out.bytes = total;
  out.copy_ms = now_ms() - t0;
  return true;
}

bool fill_kernel_args(
    const bg_hip_ils_batch_params_v1 *p_host,
    const BatchMeta &m,
    const bg_hip_receptor_grid *grid,
    const UploadedInputs &in,
    const WorkspacePointers &w,
    char *out_base,
    uint32_t header_bytes,
    uint32_t rec_bytes,
    IlsKernelArgs &a) {
  std::memset(&a, 0, sizeof(a));
  a.params = in.d_params;
  a.lig = in.d_lig;
  a.grid_channels = grid->d_channels;
  a.gx = (int)grid->dims[0]; a.gy = (int)grid->dims[1]; a.gz = (int)grid->dims[2];
  a.n_lt = (int)grid->n_lt;
  a.g_ox = grid->origin[0]; a.g_oy = grid->origin[1]; a.g_oz = grid->origin[2];
  a.g_spacing = grid->spacing;
  a.g_inv_h = grid->inv_spacing;
  a.g_max_x = (double)(grid->dims[0] - 1);
  a.g_max_y = (double)(grid->dims[1] - 1);
  a.g_max_z = (double)(grid->dims[2] - 1);
  a.pauli_offsets = grid->d_pauli_offsets;
  a.pauli_atoms = grid->d_pauli_atoms;
  a.pauli_nbr_offsets = grid->d_pauli_nbr_offsets;
  a.pauli_nbr_atoms = grid->d_pauli_nbr_atoms;
  a.pn_ox = grid->pauli_nbr_origin[0]; a.pn_oy = grid->pauli_nbr_origin[1]; a.pn_oz = grid->pauli_nbr_origin[2];
  a.pn_inv = grid->pauli_nbr_inv_cell;
  a.pnx_n = (int)grid->pauli_nbr_dims[0]; a.pny_n = (int)grid->pauli_nbr_dims[1]; a.pnz_n = (int)grid->pauli_nbr_dims[2];
  a.p_max_rec_vdw = grid->pauli_max_rec_vdw;
  a.pnx = (int)grid->pauli_dims[0]; a.pny = (int)grid->pauli_dims[1]; a.pnz = (int)grid->pauli_dims[2];
  a.pox = grid->pauli_origin[0]; a.poy = grid->pauli_origin[1]; a.poz = grid->pauli_origin[2];
  a.pinv_cell = grid->pauli_inv_cell;
  a.p_core_ratio = grid->pauli_core_ratio;
  a.p_w_core = grid->pauli_w_core;
  a.p_natoms = grid->n_pauli_atoms;
  a.max_atoms = m.max_atoms; a.max_heavy = m.max_heavy; a.max_nodes = m.max_nodes;
  a.max_rot = m.max_rot; a.max_d = m.max_d; a.sst = m.sst;
  a.total_workgroups = p_host->total_workgroups;
  a.n_polish = p_host->n_polish;
  a.local_archive_cap = m.cap;
  a.bfgs_shared = 0u;
  a.max_internal_pairs = m.max_internal_pairs;
  a.max_pair14 = m.max_pair14;
  a.r_on = grid->r_on; a.r_cut = grid->r_cut;
  a.w_g1 = grid->w_g1; a.w_g2 = grid->w_g2; a.w_rep = grid->w_rep;
  a.w_hyd = grid->w_hyd; a.w_hb = grid->w_hb;
  a.ws_coords = w.coords; a.ws_ref_local = w.ref_local; a.ws_cart_grad = w.cart_grad;
  a.ws_rnodes = w.rnodes; a.ws_onodes = w.onodes; a.ws_uaxes = w.uaxes;
  a.ws_forces = w.forces; a.ws_torques = w.torques; a.ws_h = w.h; a.ws_vec = w.vec;
  a.ws_states = w.states; a.ws_heavy_idx = w.heavy_idx;
  a.ws_arch_states = w.arch_states; a.ws_arch_coords = w.arch_coords;
  a.ws_pair_coeff = w.pair_coeff;
  a.ws_pair_coeff_f = reinterpret_cast<float *>(w.pair_coeff);
  a.ws_incidence_offsets = w.incidence_offsets;
  a.ws_incidence_entries = w.incidence_entries;
  a.ws_atom_to_heavy = w.atom_to_heavy;
  a.ws_level_offsets = w.level_offsets;
  a.ws_level_nodes = w.level_nodes;
  a.ws_max_depth = w.max_depth;
  a.ws_arch_energy = w.arch_energy; a.ws_arch_worker = w.arch_worker;
  a.ws_arch_step = w.arch_step; a.ws_arch_count = w.arch_count;
  a.ws_eval_count = w.eval_count;
  a.out_base = out_base;
  a.out_header_bytes = header_bytes;
  a.out_rec_bytes = rec_bytes;
  return true;
}

bg_hip_ils_batch_result_v1 *compact_result_from_staging(
    const bg_hip_ils_batch_params_v1 *p,
    const BatchMeta &m,
    const unsigned char *staging,
    uint32_t header_bytes,
    uint32_t rec_bytes,
    double &host_ms_out) {
  const double t0 = now_ms();
  const bg_hip_ils_ligand_soa_v1 *lg = p->ligand;
  const uint32_t L = m.L;
  const uint32_t *out_counts = reinterpret_cast<const uint32_t *>(staging);
  const uint32_t *out_evals = out_counts + L;
  uint32_t num_basins = 0;
  uint64_t total_evals = 0;
  for (uint32_t l = 0; l < L; ++l) {
    if (out_counts[l] > p->n_polish) return nullptr;
    num_basins += out_counts[l];
    total_evals += out_evals[l];
  }
  g_last_total_evals = total_evals;
  auto *res = new (std::nothrow) bg_hip_ils_batch_result_v1();
  if (res == nullptr) return nullptr;
  std::memset(res, 0, sizeof(*res));
  res->struct_size = sizeof(*res);
  res->abi_version = BG_HIP_ABI_VERSION;
  res->num_ligands = L;
  res->num_basins_total = num_basins;

  auto alloc_u32 = [](size_t n) -> uint32_t * { return static_cast<uint32_t *>(std::malloc((n == 0 ? 1 : n) * sizeof(uint32_t))); };
  auto alloc_f32 = [](size_t n) -> float * { return static_cast<float *>(std::malloc((n == 0 ? 1 : n) * sizeof(float))); };
  uint32_t *lig_off = alloc_u32(L + 1);
  uint32_t *atom_off = alloc_u32(num_basins + 1);
  uint32_t *tors_off = alloc_u32(num_basins + 1);
  uint32_t *worker = alloc_u32(num_basins);
  uint32_t *step = alloc_u32(num_basins);
  float *grid_e = alloc_f32(num_basins);
  float *trans = alloc_f32((size_t)num_basins * 3);
  float *quat = alloc_f32((size_t)num_basins * 4);
  uint64_t total_atoms = 0;
  uint64_t total_tors = 0;
  for (uint32_t l = 0; l < L; ++l) {
    const uint32_t count = out_counts[l];
    const uint32_t na = lg->ligand_offsets[l + 1] - lg->ligand_offsets[l];
    const uint32_t nr = lg->num_rotatable_bonds[l];
    total_atoms += (uint64_t)count * na;
    total_tors += (uint64_t)count * nr;
  }
  float *coords = alloc_f32((size_t)total_atoms * 3);
  float *tors = alloc_f32((size_t)total_tors);
  if (!lig_off || !atom_off || !tors_off || !worker || !step || !grid_e || !trans || !quat || !coords || !tors) {
    std::free(lig_off); std::free(atom_off); std::free(tors_off); std::free(worker); std::free(step);
    std::free(grid_e); std::free(trans); std::free(quat); std::free(coords); std::free(tors);
    delete res;
    return nullptr;
  }
  const size_t coords_len = (size_t)m.max_atoms * 3u;
  const size_t sst_bytes = (size_t)m.sst * sizeof(double);
  const size_t rec_doubles = (size_t)m.sst + coords_len + 1u;
  uint32_t basin_idx = 0;
  uint32_t atom_cursor = 0;
  uint32_t tors_cursor = 0;
  lig_off[0] = 0;
  atom_off[0] = 0;
  tors_off[0] = 0;
  for (uint32_t l = 0; l < L; ++l) {
    const uint32_t count = out_counts[l];
    const uint32_t a0 = lg->ligand_offsets[l];
    const uint32_t na = lg->ligand_offsets[l + 1] - a0;
    const uint32_t nr = lg->num_rotatable_bonds[l];
    for (uint32_t k = 0; k < count; ++k) {
      const unsigned char *rec = staging + header_bytes + ((size_t)l * p->n_polish + k) * rec_bytes;
      const double *st = reinterpret_cast<const double *>(rec);
      const double *cd = reinterpret_cast<const double *>(rec + sst_bytes);
      const double en = *reinterpret_cast<const double *>(rec + sst_bytes + coords_len * sizeof(double));
      const uint32_t *ids = reinterpret_cast<const uint32_t *>(rec + rec_doubles * sizeof(double));
      trans[basin_idx * 3 + 0] = (float)st[0];
      trans[basin_idx * 3 + 1] = (float)st[1];
      trans[basin_idx * 3 + 2] = (float)st[2];
      quat[basin_idx * 4 + 0] = (float)st[3];
      quat[basin_idx * 4 + 1] = (float)st[4];
      quat[basin_idx * 4 + 2] = (float)st[5];
      quat[basin_idx * 4 + 3] = (float)st[6];
      for (uint32_t t = 0; t < nr; ++t) tors[tors_cursor + t] = (float)st[7 + t];
      grid_e[basin_idx] = (float)en;
      worker[basin_idx] = ids[0];
      step[basin_idx] = ids[1];
      for (uint32_t ai = 0; ai < na; ++ai) {
        coords[(size_t)(atom_cursor + ai) * 3 + 0] = (float)cd[ai * 3 + 0];
        coords[(size_t)(atom_cursor + ai) * 3 + 1] = (float)cd[ai * 3 + 1];
        coords[(size_t)(atom_cursor + ai) * 3 + 2] = (float)cd[ai * 3 + 2];
      }
      atom_cursor += na;
      tors_cursor += nr;
      ++basin_idx;
      atom_off[basin_idx] = atom_cursor;
      tors_off[basin_idx] = tors_cursor;
    }
    lig_off[l + 1] = basin_idx;
  }
  res->ligand_basin_offsets = lig_off;
  res->basin_atom_offsets = atom_off;
  res->basin_coords = coords;
  res->basin_translation = trans;
  res->basin_quaternion = quat;
  res->basin_torsion_offsets = tors_off;
  res->basin_torsions = tors;
  res->basin_grid_energy = grid_e;
  res->basin_worker_id = worker;
  res->basin_step_id = step;
  host_ms_out = now_ms() - t0;
  return res;
}

} // namespace

extern "C" {

size_t sub_shared_bytes_one_host(const BatchMeta &m) {
  size_t off = 0;
  auto add_f = [&](size_t count) {
    off = (off + 3u) & ~(size_t)3u;
    off += count * sizeof(float);
  };
  auto add_u = [&](size_t count) {
    off = (off + 3u) & ~(size_t)3u;
    off += count * sizeof(uint32_t);
  };
  auto add_d = [&](size_t count) {
    off = (off + 7u) & ~(size_t)7u;
    off += count * sizeof(double);
  };
  const size_t atoms3 = (size_t)m.max_atoms * 3u;
  const size_t nodes3 = (size_t)m.max_nodes * 3u;
  add_f(atoms3);
  add_f(atoms3);
  add_f(atoms3);
  add_f((size_t)m.max_nodes * 9u);
  add_f(nodes3);
  add_f(nodes3);
  add_f(nodes3);
  add_f(nodes3);
  add_f((size_t)m.max_d * m.max_d);
  add_f(6u * (size_t)m.max_d);
  add_u((size_t)m.max_heavy);
  add_d(3u * (size_t)m.sst);
  off = (off + 7u) & ~(size_t)7u;
  off += sizeof(SubCtrl);
  off = (off + 7u) & ~(size_t)7u;
  return off;
}

size_t coop_shared_bytes(const BatchMeta &m, bool *bfgs_shared_out) {
  size_t off = 0;
  auto add_f = [&](size_t count) {
    off = (off + 3u) & ~(size_t)3u;
    off += count * sizeof(float);
  };
  const size_t atoms3 = (size_t)m.max_atoms * 3u;
  const size_t nodes3 = (size_t)m.max_nodes * 3u;
  add_f(atoms3);
  add_f(atoms3);
  add_f(atoms3);
  add_f((size_t)m.max_nodes * 9u);
  add_f(nodes3);
  add_f(nodes3);
  add_f(nodes3);
  add_f(nodes3);
  off = (off + 3u) & ~(size_t)3u;
  off += (size_t)m.max_heavy * sizeof(uint32_t);
  off = (off + 7u) & ~(size_t)7u;
  off += sizeof(CoopControl);
  off = (off + 3u) & ~(size_t)3u;
  off += (size_t)m.max_d * m.max_d * sizeof(float);
  off = (off + 3u) & ~(size_t)3u;
  off += 6u * (size_t)m.max_d * sizeof(float);
  off = (off + 7u) & ~(size_t)7u;
  off += 3u * (size_t)m.sst * sizeof(double);
  off = (off + 3u) & ~(size_t)3u;
  off += ((size_t)m.max_internal_pairs + (size_t)m.max_pair14) * sizeof(float);
  off = (off + 3u) & ~(size_t)3u;
  off += ((size_t)m.max_heavy + 1u) * sizeof(uint32_t);
  off = (off + 3u) & ~(size_t)3u;
  off += ((size_t)m.max_nodes + 2u) * sizeof(uint32_t);
  off = (off + 3u) & ~(size_t)3u;
  off += (size_t)m.max_nodes * sizeof(uint32_t);
  off = (off + 3u) & ~(size_t)3u;
  off += (size_t)m.max_nodes * sizeof(uint32_t);
  off = (off + 3u) & ~(size_t)3u;
  off += (size_t)m.max_nodes * sizeof(uint32_t);
  off = (off + 3u) & ~(size_t)3u;
  off += (size_t)m.max_nodes * sizeof(uint32_t);
  off = (off + 3u) & ~(size_t)3u;
  off += (size_t)m.max_heavy * sizeof(uint32_t);
  off = (off + 3u) & ~(size_t)3u;
  off += ((size_t)m.max_nodes + 1u) * sizeof(uint32_t);
  off = (off + 3u) & ~(size_t)3u;
  off += (size_t)m.max_heavy * sizeof(uint32_t);
  off = (off + 3u) & ~(size_t)3u;
  off += 3u * (size_t)m.max_heavy * sizeof(float);
  off = (off + 3u) & ~(size_t)3u;
  off += sizeof(uint32_t);
  if (bfgs_shared_out != nullptr) *bfgs_shared_out = true;
  return off;
}

bg_hip_status bg_hip_ils_search_batch(
    const bg_hip_ils_batch_params_v1 *params,
    bg_hip_ils_batch_result_v1 **out_result,
    char *err_buf, size_t err_buf_len) {
  clear_error(err_buf, err_buf_len);
  if (out_result == nullptr) return fail_status(BG_HIP_ERR_INVALID_ARG, err_buf, err_buf_len, "out_result is null");
  *out_result = nullptr;
  BatchMeta m;
  if (!validate_batch_params(params, m, err_buf, err_buf_len)) return BG_HIP_ERR_INVALID_ARG;
  char device_name[256], gpu_arch[128];
  if (!host_device_qualified(device_name, sizeof(device_name), gpu_arch, sizeof(gpu_arch), err_buf, err_buf_len)) {
    return BG_HIP_ERR_UNAVAILABLE;
  }
  UploadedInputs in;
  if (!upload_search_inputs(params, m, in, err_buf, err_buf_len)) return BG_HIP_ERR_INVALID_ARG;
  hipError_t herr = hipSuccess;
  const uint32_t twg = m.total_wg;
  const size_t ws_bytes = workspace_layout(m, twg, nullptr, nullptr);
  const double t_ws0 = now_ms();
  void *d_ws = hip_cache_ensure(&g_workspace_cache.ptr, &g_workspace_cache.bytes, ws_bytes, herr);
  if (d_ws == nullptr) return fail_hip(herr, err_buf, err_buf_len, "workspace hipMalloc");
  WorkspacePointers w{};
  workspace_layout(m, twg, &w, reinterpret_cast<char *>(d_ws));
  const double t_ws1 = now_ms();

  bool bfgs_shared = false;
  const size_t coop_shmem = coop_shared_bytes(m, &bfgs_shared);
  if (coop_shmem > 65536u) {
    return fail_status(BG_HIP_ERR_INVALID_ARG, err_buf, err_buf_len, "cooperative shared-memory layout exceeds 64 KiB");
  }
  if (coop_shmem > 48u * 1024u) {
    herr = hipFuncSetAttribute(reinterpret_cast<const void *>(ils_search_kernel),
                               hipFuncAttributeMaxDynamicSharedMemorySize, 65536);
    if (herr != hipSuccess) {
      return fail_hip(herr, err_buf, err_buf_len, "hipFuncSetAttribute search kernel");
    }
  }
  const uint32_t header_bytes = (uint32_t)align_up((size_t)m.L * 2u * sizeof(uint32_t), 8);
  const size_t rec_doubles = (size_t)m.sst + (size_t)m.max_atoms * 3u + 1u;
  const size_t rec_bytes = rec_doubles * sizeof(double) + 2u * sizeof(uint32_t);
  const uint64_t out_bytes64 = (uint64_t)header_bytes + (uint64_t)m.L * params->n_polish * (uint64_t)rec_bytes;
  if (out_bytes64 > (uint64_t)12 * 1024 * 1024 * 1024) {
    return fail_status(BG_HIP_ERR_OOM, err_buf, err_buf_len, "output staging exceeds VRAM budget");
  }
  char *d_out = static_cast<char *>(hip_cache_ensure(&g_output_cache.ptr, &g_output_cache.bytes, (size_t)out_bytes64, herr));
  if (d_out == nullptr) return fail_hip(herr, err_buf, err_buf_len, "output hipMalloc");
  IlsKernelArgs args{};
  fill_kernel_args(params, m, params->grid, in, w, d_out, header_bytes, (uint32_t)rec_bytes, args);
  args.bfgs_shared = bfgs_shared ? 1u : 0u;

  static hipEvent_t ev0 = nullptr, ev1 = nullptr, ev2 = nullptr;
  if (ev0 == nullptr) {
    if (hipEventCreate(&ev0) != hipSuccess) ev0 = nullptr;
    if (hipEventCreate(&ev1) != hipSuccess) ev1 = nullptr;
    if (hipEventCreate(&ev2) != hipSuccess) ev2 = nullptr;
  }
  const bool use_events = ev0 != nullptr && ev1 != nullptr && ev2 != nullptr;
  const size_t sub_one_shmem = sub_shared_bytes_one_host(m);
  const size_t sub_block_shmem = 4u * sub_one_shmem;
  const bool subwarp_fits = false; // follow-up: packed 4x16 kernel measured slower; always use 1-walker/WG fallback
  if (subwarp_fits && sub_block_shmem > 48u * 1024u) {
    herr = hipFuncSetAttribute(reinterpret_cast<const void *>(ils_search_subwarp_kernel),
                               hipFuncAttributeMaxDynamicSharedMemorySize, 65536);
    if (herr != hipSuccess) {
      return fail_hip(herr, err_buf, err_buf_len, "hipFuncSetAttribute subwarp search kernel");
    }
  }
  if (use_events) (void)hipEventRecord(ev0, nullptr);
  uint32_t launches = 0;
  uint32_t packed_blocks_total = 0;
  uint32_t single_blocks_total = 0;
  uint32_t launch_blocks_total = 0;
  uint32_t pack_factor_used = subwarp_fits ? 4u : 1u;
  for (uint32_t offset = 0; offset < twg; offset += BG_HIP_ILS_MAX_BATCH_WORKGROUPS) {
    uint32_t wave_n = twg - offset;
    if (wave_n > BG_HIP_ILS_MAX_BATCH_WORKGROUPS) wave_n = BG_HIP_ILS_MAX_BATCH_WORKGROUPS;
    args.wave_offset = offset;
    if (subwarp_fits && wave_n >= 256u) {
      const uint32_t n_blocks = (wave_n + 3u) / 4u;
      hipLaunchKernelGGL(ils_search_subwarp_kernel, dim3(n_blocks), dim3(64), sub_block_shmem, 0, args);
      packed_blocks_total += n_blocks;
      launch_blocks_total += n_blocks;
    } else {
      hipLaunchKernelGGL(ils_search_kernel, dim3(wave_n), dim3(64), coop_shmem, 0, args);
      single_blocks_total += wave_n;
      launch_blocks_total += wave_n;
      pack_factor_used = 1u;
    }
    ++launches;
  }
  if (use_events) (void)hipEventRecord(ev1, nullptr);
  args.wave_offset = 0;
  hipLaunchKernelGGL(ils_merge_kernel, dim3(m.L), dim3(64), 0, 0, args);
  if (use_events) (void)hipEventRecord(ev2, nullptr);
  herr = hipDeviceSynchronize();
  if (herr != hipSuccess) return fail_hip(herr, err_buf, err_buf_len, "ils search kernel sync");
  float search_ms_f = 0.0f, merge_ms_f = 0.0f;
  if (use_events) {
    (void)hipEventElapsedTime(&search_ms_f, ev0, ev1);
    (void)hipEventElapsedTime(&merge_ms_f, ev1, ev2);
  } else if (launches > 0) {
    search_ms_f = (float)(now_ms() - t_ws1);
  }
  const double search_ms = (double)search_ms_f;
  const double merge_ms = (double)merge_ms_f;
  const double t_d2h0 = now_ms();
  std::vector<unsigned char> host_out((size_t)out_bytes64, 0);
  herr = hipMemcpy(host_out.data(), d_out, (size_t)out_bytes64, hipMemcpyDeviceToHost);
  if (herr != hipSuccess) return fail_hip(herr, err_buf, err_buf_len, "result D2H hipMemcpy");
  const double d2h_ms = now_ms() - t_d2h0;
  double host_ms = 0.0;
  bg_hip_ils_batch_result_v1 *res = compact_result_from_staging(
      params, m, host_out.data(), header_bytes, (uint32_t)rec_bytes, host_ms);
  if (res == nullptr) return fail_status(BG_HIP_ERR_OOM, err_buf, err_buf_len, "result compaction failed");
  res->kernel_ms = (float)(search_ms + merge_ms);
  g_last_h2d_ms = in.copy_ms + (t_ws1 - t_ws0);
  g_last_search_ms = search_ms;
  g_last_merge_ms = merge_ms;
  g_last_d2h_ms = d2h_ms;
  g_last_host_ms = host_ms;
  g_last_launch_count = launches;
  g_last_total_wg = twg;
  g_last_pack_factor = pack_factor_used;
  g_last_packed_blocks = packed_blocks_total;
  g_last_single_blocks = single_blocks_total;
  g_last_launch_blocks = launch_blocks_total;
  *out_result = res;
  return BG_HIP_OK;
}

bg_hip_status bg_hip_ils_search(
    const bg_hip_ils_batch_params_v1 *single_params,
    bg_hip_ils_batch_result_v1 **out_result,
    char *err_buf, size_t err_buf_len) {
  if (single_params == nullptr || single_params->ligand == nullptr ||
      single_params->ligand->num_ligands != 1) {
    return fail_status(BG_HIP_ERR_INVALID_ARG, err_buf, err_buf_len, "bg_hip_ils_search wrapper requires num_ligands == 1");
  }
  return bg_hip_ils_search_batch(single_params, out_result, err_buf, err_buf_len);
}

void bg_hip_ils_batch_result_destroy(bg_hip_ils_batch_result_v1 *result) {
  if (result == nullptr) return;
  std::free(const_cast<uint32_t *>(result->ligand_basin_offsets));
  std::free(const_cast<uint32_t *>(result->basin_atom_offsets));
  std::free(const_cast<float *>(result->basin_coords));
  std::free(const_cast<float *>(result->basin_translation));
  std::free(const_cast<float *>(result->basin_quaternion));
  std::free(const_cast<uint32_t *>(result->basin_torsion_offsets));
  std::free(const_cast<float *>(result->basin_torsions));
  std::free(const_cast<float *>(result->basin_grid_energy));
  std::free(const_cast<uint32_t *>(result->basin_worker_id));
  std::free(const_cast<uint32_t *>(result->basin_step_id));
  delete result;
}

int32_t bg_hip_ils_provider_is_available_v1(
    int32_t device_ordinal,
    uint8_t *out_available,
    char *device_name, size_t device_name_cap,
    char *gpu_arch, size_t gpu_arch_cap,
    char *error_message, size_t error_capacity) {
  clear_error(error_message, error_capacity);
  if (out_available == nullptr || device_ordinal < 0) {
    fail_status(BG_HIP_ERR_INVALID_ARG, error_message, error_capacity, "invalid probe argument");
    return BG_HIP_ERR_INVALID_ARG;
  }
  *out_available = 0;
  int count = 0;
  hipError_t e = hipGetDeviceCount(&count);
  if (e != hipSuccess) {
    fail_status(BG_HIP_ERR_UNAVAILABLE, error_message, error_capacity,
                "HIP runtime unavailable (no ROCm device/runtime)");
    return BG_HIP_ERR_UNAVAILABLE;
  }
  if (count <= 0 || device_ordinal >= count) {
    fail_status(BG_HIP_ERR_UNAVAILABLE, error_message, error_capacity, "requested HIP device not visible");
    return BG_HIP_ERR_UNAVAILABLE;
  }
  hipDeviceProp_t prop;
  e = hipGetDeviceProperties(&prop, device_ordinal);
  if (e != hipSuccess) {
    fail_status(BG_HIP_ERR_UNAVAILABLE, error_message, error_capacity, hipGetErrorString(e));
    return BG_HIP_ERR_UNAVAILABLE;
  }
  if (device_name != nullptr && device_name_cap > 0) {
    std::snprintf(device_name, device_name_cap, "%s", prop.name);
    device_name[device_name_cap - 1] = '\0';
  }
  if (gpu_arch != nullptr && gpu_arch_cap > 0) {
    std::snprintf(gpu_arch, gpu_arch_cap, "%s", prop.gcnArchName);
    gpu_arch[gpu_arch_cap - 1] = '\0';
  }
  if (std::strstr(prop.gcnArchName, "gfx1030") == nullptr) {
    fail_status(BG_HIP_ERR_UNAVAILABLE, error_message, error_capacity, "HIP device is not qualified gfx1030");
    return BG_HIP_ERR_UNAVAILABLE;
  }
  *out_available = 1;
  return BG_HIP_OK;
}

bg_hip_status bg_hip_grid_get_metadata(
    const bg_hip_receptor_grid *grid,
    uint32_t dims[3],
    double origin[3],
    double *spacing,
    uint32_t *n_lig_types,
    uint32_t *n_rec,
    uint32_t *n_pauli_atoms,
    uint64_t *grid_bytes) {
  if (grid == nullptr) return BG_HIP_ERR_INVALID_ARG;
  if (dims != nullptr) { dims[0] = grid->dims[0]; dims[1] = grid->dims[1]; dims[2] = grid->dims[2]; }
  if (origin != nullptr) { origin[0] = grid->origin[0]; origin[1] = grid->origin[1]; origin[2] = grid->origin[2]; }
  if (spacing != nullptr) *spacing = grid->spacing;
  if (n_lig_types != nullptr) *n_lig_types = grid->n_lt;
  if (n_rec != nullptr) *n_rec = grid->n_rec;
  if (n_pauli_atoms != nullptr) *n_pauli_atoms = grid->n_pauli_atoms;
  if (grid_bytes != nullptr) *grid_bytes = grid->grid_bytes;
  return BG_HIP_OK;
}

bg_hip_status bg_hip_grid_copy_channel_f32(
    const bg_hip_receptor_grid *grid,
    uint32_t lig_type,
    float *out_values,
    size_t out_count) {
  if (grid == nullptr || out_values == nullptr || lig_type >= grid->n_lt) return BG_HIP_ERR_INVALID_ARG;
  const size_t voxels = (size_t)grid->dims[0] * grid->dims[1] * grid->dims[2];
  if (out_count != voxels) return BG_HIP_ERR_INVALID_ARG;
  hipError_t e = hipMemcpy(out_values, grid->d_channels + (size_t)lig_type * voxels,
                           voxels * sizeof(float), hipMemcpyDeviceToHost);
  if (e != hipSuccess) return BG_HIP_ERR_HIP;
  return BG_HIP_OK;
}

bg_hip_status bg_hip_grid_copy_rec_flags(
    const bg_hip_receptor_grid *grid,
    uint8_t *out_flags,
    size_t out_count) {
  if (grid == nullptr || out_flags == nullptr || out_count < grid->host_rec_flags.size()) {
    return BG_HIP_ERR_INVALID_ARG;
  }
  if (!grid->host_rec_flags.empty()) {
    std::memcpy(out_flags, grid->host_rec_flags.data(), grid->host_rec_flags.size());
  }
  return BG_HIP_OK;
}

bg_hip_status bg_hip_ils_eval_fixed_pose(
    const bg_hip_ils_batch_params_v1 *params,
    uint32_t ligand_index,
    const double translation[3],
    const double quaternion[4],
    const double *torsions,
    double *out_energy,
    double *out_grad_q,
    double *out_coords,
    uint32_t *out_n_atoms,
    char *err_buf, size_t err_buf_len) {
  clear_error(err_buf, err_buf_len);
  if (translation == nullptr || quaternion == nullptr || out_energy == nullptr ||
      out_grad_q == nullptr || out_coords == nullptr || out_n_atoms == nullptr) {
    return fail_status(BG_HIP_ERR_INVALID_ARG, err_buf, err_buf_len, "null fixed-pose pointer");
  }
  BatchMeta m;
  if (!validate_batch_params(params, m, err_buf, err_buf_len)) return BG_HIP_ERR_INVALID_ARG;
  if (ligand_index >= m.L) {
    return fail_status(BG_HIP_ERR_INVALID_ARG, err_buf, err_buf_len, "fixed ligand_index out of bounds");
  }
  char device_name[256], gpu_arch[128];
  if (!host_device_qualified(device_name, sizeof(device_name), gpu_arch, sizeof(gpu_arch), err_buf, err_buf_len)) {
    return BG_HIP_ERR_UNAVAILABLE;
  }
  const uint32_t n_rot = params->ligand->num_rotatable_bonds[ligand_index];
  if (n_rot > 0 && torsions == nullptr) {
    return fail_status(BG_HIP_ERR_INVALID_ARG, err_buf, err_buf_len, "torsions pointer null");
  }
  if (!all_finite_f64(translation, 3) || !all_finite_f64(quaternion, 4) ||
      (n_rot > 0 && !all_finite_f64(torsions, n_rot))) {
    return fail_status(BG_HIP_ERR_INVALID_ARG, err_buf, err_buf_len, "non-finite fixed-pose state");
  }
  UploadedInputs in;
  if (!upload_search_inputs(params, m, in, err_buf, err_buf_len)) {
    return fail_status(BG_HIP_ERR_OOM, err_buf, err_buf_len, "fixed-pose input upload failed");
  }
  const uint32_t sst = m.sst;
  std::vector<double> state_host(sst, 0.0);
  state_host[0] = translation[0]; state_host[1] = translation[1]; state_host[2] = translation[2];
  double qn[4];
  double n = sqrt(quaternion[0] * quaternion[0] + quaternion[1] * quaternion[1] +
                  quaternion[2] * quaternion[2] + quaternion[3] * quaternion[3]);
  if (n <= 1.0e-15) { qn[0] = 1.0; qn[1] = qn[2] = qn[3] = 0.0; }
  else { qn[0] = quaternion[0] / n; qn[1] = quaternion[1] / n; qn[2] = quaternion[2] / n; qn[3] = quaternion[3] / n; }
  state_host[3] = qn[0]; state_host[4] = qn[1]; state_host[5] = qn[2]; state_host[6] = qn[3];
  for (uint32_t k = 0; k < n_rot; ++k) state_host[7 + k] = torsions[k];
  hipError_t herr = hipSuccess;
  const size_t ws_bytes = workspace_layout(m, 1u, nullptr, nullptr);
  void *d_ws = hip_cache_ensure(&g_workspace_cache.ptr, &g_workspace_cache.bytes, ws_bytes, herr);
  if (d_ws == nullptr) return fail_hip(herr, err_buf, err_buf_len, "fixed eval workspace hipMalloc");
  WorkspacePointers w{};
  workspace_layout(m, 1u, &w, reinterpret_cast<char *>(d_ws));
  void *d_state = nullptr;
  double *d_energy = nullptr;
  double *d_grad = nullptr;
  double *d_coords = nullptr;
  uint32_t *d_natoms = nullptr;
  auto tmp_free = [&]() {
    if (d_state) { (void)hipFree(d_state); d_state = nullptr; }
    if (d_energy) { (void)hipFree(d_energy); d_energy = nullptr; }
    if (d_grad) { (void)hipFree(d_grad); d_grad = nullptr; }
    if (d_coords) { (void)hipFree(d_coords); d_coords = nullptr; }
    if (d_natoms) { (void)hipFree(d_natoms); d_natoms = nullptr; }
  };
  const uint32_t n_atoms_l = params->ligand->ligand_offsets[ligand_index + 1] - params->ligand->ligand_offsets[ligand_index];
  herr = hipMalloc(&d_state, sst * sizeof(double));
  if (herr == hipSuccess) herr = hipMalloc(reinterpret_cast<void **>(&d_energy), sizeof(double));
  if (herr == hipSuccess) herr = hipMalloc(reinterpret_cast<void **>(&d_grad), (6u + n_rot) * sizeof(double));
  if (herr == hipSuccess) herr = hipMalloc(reinterpret_cast<void **>(&d_coords), (size_t)n_atoms_l * 3u * sizeof(double));
  if (herr == hipSuccess) herr = hipMalloc(&d_natoms, sizeof(uint32_t));
  if (herr != hipSuccess) { tmp_free(); return fail_hip(herr, err_buf, err_buf_len, "fixed eval temp hipMalloc"); }
  herr = hipMemcpy(d_state, state_host.data(), sst * sizeof(double), hipMemcpyHostToDevice);
  if (herr != hipSuccess) { tmp_free(); return fail_hip(herr, err_buf, err_buf_len, "fixed state hipMemcpy"); }
  IlsKernelArgs args{};
  fill_kernel_args(params, m, params->grid, in, w, nullptr, 0, 0, args);
  args.fixed_ligand_index = ligand_index;
  args.fixed_state = reinterpret_cast<const double *>(d_state);
  args.fixed_out_energy = d_energy;
  args.fixed_out_grad = d_grad;
  args.fixed_out_coords = d_coords;
  args.fixed_out_n_atoms = d_natoms;
  hipLaunchKernelGGL(ils_eval_pose_kernel, dim3(1), dim3(64), 0, 0, args);
  herr = hipDeviceSynchronize();
  if (herr != hipSuccess) { tmp_free(); return fail_hip(herr, err_buf, err_buf_len, "fixed eval kernel"); }
  double energy = 0.0;
  uint32_t nat = 0;
  herr = hipMemcpy(&energy, d_energy, sizeof(double), hipMemcpyDeviceToHost);
  if (herr == hipSuccess) herr = hipMemcpy(out_grad_q, d_grad, (6u + n_rot) * sizeof(double), hipMemcpyDeviceToHost);
  if (herr == hipSuccess) herr = hipMemcpy(out_coords, d_coords, (size_t)n_atoms_l * 3u * sizeof(double), hipMemcpyDeviceToHost);
  if (herr == hipSuccess) herr = hipMemcpy(&nat, d_natoms, sizeof(uint32_t), hipMemcpyDeviceToHost);
  tmp_free();
  if (herr != hipSuccess) return fail_hip(herr, err_buf, err_buf_len, "fixed eval D2H");
  *out_energy = energy;
  *out_n_atoms = nat;
  return BG_HIP_OK;
}

int32_t bg_hip_ils_query_kernel_occupancy(
    uint32_t single_shared,
    uint32_t *single_blocks, uint32_t *single_regs, uint32_t *single_local,
    uint32_t packed_shared,
    uint32_t *packed_blocks, uint32_t *packed_regs, uint32_t *packed_local) {
  hipFuncAttributes attr_single, attr_packed;
  if (hipFuncGetAttributes(&attr_single, reinterpret_cast<const void *>(ils_search_kernel)) != hipSuccess) {
    return BG_HIP_ERR_HIP;
  }
  if (hipFuncGetAttributes(&attr_packed, reinterpret_cast<const void *>(ils_search_subwarp_kernel)) != hipSuccess) {
    return BG_HIP_ERR_HIP;
  }
  int nb_single = 0, nb_packed = 0;
  (void)hipOccupancyMaxActiveBlocksPerMultiprocessor(&nb_single, ils_search_kernel, 64, single_shared);
  (void)hipOccupancyMaxActiveBlocksPerMultiprocessor(&nb_packed, ils_search_subwarp_kernel, 64, packed_shared);
  if (single_blocks) *single_blocks = (uint32_t)nb_single;
  if (single_regs) *single_regs = (uint32_t)attr_single.numRegs;
  if (single_local) *single_local = (uint32_t)attr_single.localSizeBytes;
  if (packed_blocks) *packed_blocks = (uint32_t)nb_packed;
  if (packed_regs) *packed_regs = (uint32_t)attr_packed.numRegs;
  if (packed_local) *packed_local = (uint32_t)attr_packed.localSizeBytes;
  return BG_HIP_OK;
}

void bg_hip_ils_get_last_schedule_stats(
    uint32_t *pack_factor,
    uint32_t *packed_blocks,
    uint32_t *single_blocks,
    uint32_t *launch_blocks) {
  if (pack_factor != nullptr) *pack_factor = g_last_pack_factor;
  if (packed_blocks != nullptr) *packed_blocks = g_last_packed_blocks;
  if (single_blocks != nullptr) *single_blocks = g_last_single_blocks;
  if (launch_blocks != nullptr) *launch_blocks = g_last_launch_blocks;
}

void bg_hip_ils_get_last_stats(
    uint64_t *total_mc_evals,
    double *h2d_ms,
    double *search_kernel_ms,
    double *merge_ms,
    double *d2h_ms,
    double *host_ms,
    uint32_t *launch_count,
    uint32_t *total_workgroups) {
  if (total_mc_evals != nullptr) *total_mc_evals = g_last_total_evals;
  if (h2d_ms != nullptr) *h2d_ms = g_last_h2d_ms;
  if (search_kernel_ms != nullptr) *search_kernel_ms = g_last_search_ms;
  if (merge_ms != nullptr) *merge_ms = g_last_merge_ms;
  if (d2h_ms != nullptr) *d2h_ms = g_last_d2h_ms;
  if (host_ms != nullptr) *host_ms = g_last_host_ms;
  if (launch_count != nullptr) *launch_count = g_last_launch_count;
  if (total_workgroups != nullptr) *total_workgroups = g_last_total_wg;
}

} // extern "C"
