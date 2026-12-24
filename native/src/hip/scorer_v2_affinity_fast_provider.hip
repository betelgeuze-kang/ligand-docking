/* Standalone shared-library translation unit for the hip_fast ScorerV2 +
 * 3D affinity-grid batch provider ABI.  The main engine links its own HIP
 * backend.hip with the same macros; this wrapper lets the optional standalone
 * libbetelgeuze_hip_provider.so expose both lane symbols to host tooling
 * (including the fail-closed Python provider probe) without widening the
 * public engine version script.
 */
#include "provider.h"

#include <hip/hip_runtime.h>

#define BG_SCORER_V2_AFFINITY_CREATE \
    bg_hip_fast_scorer_v2_affinity_grid_create
#define BG_SCORER_V2_AFFINITY_DESTROY \
    bg_hip_fast_scorer_v2_affinity_grid_destroy
#define BG_SCORER_V2_AFFINITY_SCORE_BATCH \
    bg_hip_fast_scorer_v2_affinity_grid_score_batch
#define BG_SCORER_V2_AFFINITY_PROBE_AVAILABLE \
    bg_hip_fast_scorer_v2_affinity_grid_provider_is_available_v1
#define BG_SCORER_V2_AFFINITY_LANE "hip_fast"
#define BG_SCORER_V2_AFFINITY_FAST_BATCH 1
#include "docking_scorer_v2_affinity.hip"
