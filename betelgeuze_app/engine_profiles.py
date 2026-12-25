"""Product-facing engine profile labels for the v0.10.0-beta Public Beta."""

from __future__ import annotations

RELEASE_LABEL = "v0.10.0-beta"
DEFAULT_PROFILE_ID = "v2+ils+r35"
PRODUCT_STATUS = "public_beta"
CLAIM_SAFE = False
PRODUCT_DISPLAY_NAME = (
    "Betelgeuze v0.10.0-beta — Fast Native Rust + Physics/NN-Residual "
    "Docking Engine (Public Beta)"
)

FLAGSHIP_PROFILE_ID = "v2+ils+r35"
LEGACY_PROFILE_ID = "v1+halton"
FLAGSHIP_PROFILE_ALIASES = frozenset({"beta-r35", "beta-v0.5", "v2+ils+r35", "r35", "flagship-v2-ils-r35"})
LEGACY_PROFILE_ALIASES = frozenset({"legacy-v1", "v1+halton", "v1"})

FLAGSHIP_PIPELINE_KWARGS: dict[str, object] = {
    "scorer_version": "v2",
    "search_engine": "ils",
    "ils_exhaustiveness": 16,
    "ils_mc_steps": 0,
    "ils_n_polish": 32,
    "ils_grid_spacing": 0.30,
    "ils_thread_count": 4,
    "rescorer_r2_enabled": True,
    "rescorer_r2_model": "default",
    "rescorer_r3_model": "r35",
}



def resolve_engine_profile(profile_id: str | None = None) -> dict[str, object]:
    """Resolve a product engine profile name into honest, explicit metadata.

    ``None`` selects the v0.10.0-beta flagship profile (``v2+ils+r35``).
    Legacy aliases select the historical ``v1+halton`` path without any
    rescorer. Unknown names raise ``ValueError``.
    """
    requested = FLAGSHIP_PROFILE_ID if profile_id is None else str(profile_id).strip()
    if requested in FLAGSHIP_PROFILE_ALIASES:
        return {
            "profile_id": FLAGSHIP_PROFILE_ID,
            "requested": requested,
            "pipeline_kwargs": dict(FLAGSHIP_PIPELINE_KWARGS),
            "is_flagship": True,
            "release_label": RELEASE_LABEL,
            "product_status": PRODUCT_STATUS,
            "claim_safe": CLAIM_SAFE,
        }
    if requested in LEGACY_PROFILE_ALIASES:
        return {
            "profile_id": LEGACY_PROFILE_ID,
            "requested": requested,
            "pipeline_kwargs": {},
            "is_flagship": False,
            "release_label": RELEASE_LABEL,
            "product_status": PRODUCT_STATUS,
            "claim_safe": CLAIM_SAFE,
        }
    raise ValueError(f"unknown engine profile: {profile_id!r}")
