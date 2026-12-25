#ifndef BETELGEUZE_HIP_ILS_PROVIDER_H
#define BETELGEUZE_HIP_ILS_PROVIDER_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define BG_HIP_ABI_VERSION 3u
#define BG_HIP_GRID_MAX_DIMS 512u
#define BG_HIP_ILS_MAX_WALKERS 256u
#define BG_HIP_ILS_MAX_WALKERS_PER_LIGAND 256u
#define BG_HIP_ILS_MAX_BATCH_WORKGROUPS 4096u
#define BG_HIP_ILS_MAX_BATCH_LIGANDS 256u
#define BG_HIP_ILS_MAX_ROTORS 64u
#define BG_HIP_ILS_MAX_ATOMS 256u
#define BG_HIP_ILS_MAX_NODES 256u
#define BG_HIP_ILS_MAX_INTERNAL_PAIRS 4096u
#define BG_HIP_ILS_MAX_PAIR_14 4096u
#define BG_HIP_ILS_MAX_LIG_TYPES 256u
#define BG_HIP_ILS_MAX_LOCAL_ARCHIVE 20u
#define BG_HIP_ILS_MAX_N_POLISH 256u

/* Wave B #5A receptor flag bitmap (bits 0..2 preserved; bits 3..4 added) */
#define BG_HIP_REC_FLAG_HYDROPHOBIC 0x01u
#define BG_HIP_REC_FLAG_DONOR 0x02u
#define BG_HIP_REC_FLAG_ACCEPTOR 0x04u
#define BG_HIP_REC_FLAG_METAL 0x08u
#define BG_HIP_REC_FLAG_BINDING_WATER 0x10u

typedef enum {
  BG_HIP_OK = 0,
  BG_HIP_ERR_UNAVAILABLE = 1,
  BG_HIP_ERR_INVALID_ARG = 2,
  BG_HIP_ERR_OOM = 3,
  BG_HIP_ERR_HIP = 4,
  BG_HIP_ERR_NOT_SUPPORTED = 5
} bg_hip_status;

typedef struct {
  uint32_t struct_size;
  uint32_t abi_version;
  const float* rec_coords;
  const float* rec_radii;
  const float* rec_vdw;
  const uint8_t* rec_flags;
  uint32_t n_rec;
  double origin[3];
  uint32_t dims[3];
  double spacing;
  double r_on, r_cut;
  double w_g1, w_g2, w_rep, w_hyd, w_hb;
  double soft_rep_scale, core_vdw_ratio, w_core;
  const float* lig_type_radii;
  const uint8_t* lig_type_flags;
  uint32_t n_lt;
} bg_hip_grid_params;

typedef struct bg_hip_receptor_grid bg_hip_receptor_grid;

bg_hip_status bg_hip_grid_build(
    const bg_hip_grid_params* params,
    bg_hip_receptor_grid** out_grid,
    uint64_t* out_grid_bytes,
    float* out_build_ms,
    char* err_buf, size_t err_buf_len);

void bg_hip_grid_destroy(bg_hip_receptor_grid* grid);

typedef struct {
  uint32_t struct_size;
  uint32_t abi_version;
  uint32_t num_ligands;
  uint32_t total_atoms;
  uint32_t total_heavy_atoms;
  uint32_t total_nodes;
  uint32_t total_internal_pairs;
  uint32_t total_internal_table_entries;
  uint32_t internal_table_n_bins;
  float internal_table_inv_dr;
  float internal_table_r_cut_sq;
  uint32_t total_pair_14;

  const uint32_t* ligand_offsets;
  const uint32_t* heavy_offsets;
  const uint32_t* node_offsets;
  const uint32_t* internal_pair_offsets;
  const uint32_t* pair_14_offsets;

  const float* heavy_coords_init;
  const uint8_t* heavy_mask;

  const float* lig_heavy_vdw;
  const uint16_t* lig_type_of_heavy;

  const uint32_t* node_parent;
  const uint32_t* node_axis_atom_a;
  const uint32_t* node_axis_atom_b;
  const uint32_t* node_atom_offsets;
  const uint32_t* node_atom_indices;
  const uint32_t* node_dfs_order;
  const uint32_t* atom_to_node;
  const uint32_t* num_rotatable_bonds;

  const uint32_t* internal_pair_i;
  const uint32_t* internal_pair_j;
  const uint32_t* internal_pair_table_base;
  const float* internal_table_e;
  const float* internal_table_de_dr;

  const uint32_t* pair_14_i;
  const uint32_t* pair_14_j;
  const float* pair_14_r_core;
} bg_hip_ils_ligand_soa_v1;

typedef struct {
  uint32_t struct_size;
  uint32_t abi_version;
  bg_hip_receptor_grid* grid;
  const bg_hip_ils_ligand_soa_v1* ligand;
  const float* box_center;
  const float* box_half;
  uint64_t master_seed;
  uint32_t total_workgroups;
  const uint32_t* per_ligand_exhaustiveness;
  const uint32_t* per_ligand_mc_steps;
  const uint32_t* walker_ligand_id;
  const uint32_t* walker_local_id;
  uint32_t mc_bfgs_iters;
  uint32_t n_polish;
  uint32_t cluster_rmsd_milli;
  uint32_t local_archive_cap;
  const float* guided_seeds;
  const uint32_t* guided_seed_offsets;
  uint32_t num_guided_seeds;
} bg_hip_ils_batch_params_v1;

typedef struct {
  uint32_t struct_size;
  uint32_t abi_version;
  uint32_t num_ligands;
  uint32_t num_basins_total;
  const uint32_t* ligand_basin_offsets;
  const uint32_t* basin_atom_offsets;
  const float* basin_coords;
  const float* basin_translation;
  const float* basin_quaternion;
  const uint32_t* basin_torsion_offsets;
  const float* basin_torsions;
  const float* basin_grid_energy;
  const uint32_t* basin_worker_id;
  const uint32_t* basin_step_id;
  float kernel_ms;
} bg_hip_ils_batch_result_v1;

bg_hip_status bg_hip_ils_search_batch(
    const bg_hip_ils_batch_params_v1* params,
    bg_hip_ils_batch_result_v1** out_result,
    char* err_buf, size_t err_buf_len);

bg_hip_status bg_hip_ils_search(
    const bg_hip_ils_batch_params_v1* single_params,
    bg_hip_ils_batch_result_v1** out_result,
    char* err_buf, size_t err_buf_len);

void bg_hip_ils_batch_result_destroy(bg_hip_ils_batch_result_v1* result);

/* Diagnostic/self-test helpers (not part of the search performance path). */
int32_t bg_hip_ils_provider_is_available_v1(
    int32_t device_ordinal,
    uint8_t* out_available,
    char* device_name, size_t device_name_cap,
    char* gpu_arch, size_t gpu_arch_cap,
    char* error_message, size_t error_capacity);

bg_hip_status bg_hip_grid_get_metadata(
    const bg_hip_receptor_grid* grid,
    uint32_t dims[3],
    double origin[3],
    double* spacing,
    uint32_t* n_lig_types,
    uint32_t* n_rec,
    uint32_t* n_pauli_atoms,
    uint64_t* grid_bytes);

bg_hip_status bg_hip_grid_copy_channel_f32(
    const bg_hip_receptor_grid* grid,
    uint32_t lig_type,
    float* out_values,
    size_t out_count);

bg_hip_status bg_hip_grid_copy_rec_flags(
    const bg_hip_receptor_grid* grid,
    uint8_t* out_flags,
    size_t out_count);

bg_hip_status bg_hip_ils_eval_fixed_pose(
    const bg_hip_ils_batch_params_v1* params,
    uint32_t ligand_index,
    const double translation[3],
    const double quaternion[4],
    const double* torsions,
    double* out_energy,
    double* out_grad_q,
    double* out_coords,
    uint32_t* out_n_atoms,
    char* err_buf, size_t err_buf_len);

int32_t bg_hip_ils_query_kernel_occupancy(
    uint32_t single_shared,
    uint32_t* single_blocks, uint32_t* single_regs, uint32_t* single_local,
    uint32_t packed_shared,
    uint32_t* packed_blocks, uint32_t* packed_regs, uint32_t* packed_local);

void bg_hip_ils_get_last_schedule_stats(
    uint32_t* pack_factor,
    uint32_t* packed_blocks,
    uint32_t* single_blocks,
    uint32_t* launch_blocks);

void bg_hip_ils_get_last_stats(
    uint64_t* total_mc_evals,
    double* h2d_ms,
    double* search_kernel_ms,
    double* merge_ms,
    double* d2h_ms,
    double* host_ms,
    uint32_t* launch_count,
    uint32_t* total_workgroups);

#ifdef __cplusplus
}
#endif

#endif
