"""Explicit CPU research 1.2: corrected extended physics, selection and work.

Legacy engine/1.1 imports and historical evidence remain unchanged. No default
product admission, affinity, MD, GPU or scientific-validation promotion.
"""

# Preserve legacy eager stack compatibility (torch is already part of this
# research-1.2 lane); zero-torch inference paths never import this package.
import betelgeuze_engine_v2 as _betelgeuze_engine_v2_pkg

_betelgeuze_engine_v2_pkg._ensure_legacy_installers()
