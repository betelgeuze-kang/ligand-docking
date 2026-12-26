"""Step 11 Stage 1 G6 Sealed-R5 candidate builder / audit helper (Zero-Torch).

This module encodes the frozen Stage-1 G6 contract:
- RCSB X-ray release >= 2025-01-01, resolution <= 2.5 A, R_free <= 0.28
- drug-like non-covalent nonpolymer ligand: heavy 10-60, MW 150-750,
  rotatable bonds 0-15, RDKit-valid, fully specified stereochemistry
- occupancy 1.0, no altloc, single binding site, no covalent struct_conn
- external PoseBusters 0.3.1 crystal self-check (dock+redock, crystal
  protein+ligand ONLY; no docking / inference / RMSD)
- zero leakage vs all prior cohorts + G4 pool using MMseqs2 15-6f452,
  ECFP4 Tanimoto < 0.85, exact InChIKey/SMILES and PDB ID exclusion
- Ge=6 Sealed-R5 Lock-1 vault 0400/0500 and single-shot Lock-2 rule

Stage 1 local execution found fewer than 100 clean candidates (hard minimum)
after strict filters, so Lock-1 was NOT sealed; status is BLOCKED and no
docking/model inference/RMSD evaluation is ever performed here.

The shared alignment/component semantics come directly from
``step11_sequence_alignment_core`` at module level (P1-01/P1-03); no coverage
or clustering logic is reimplemented here.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Mapping

_MODULE_DIR = Path(__file__).resolve().parent


def _load_shared_core():
    """Return the single shared alignment core module object.

    Supports both package imports (``benchmarks.docking_search_v2.*``) and
    standalone/top-level imports used by tests and scripts, always preferring
    an already-imported core module so re-exported functions are identical
    objects.
    """

    package_core = ""
    if __package__:
        package_core = f"{__package__}.step11_sequence_alignment_core"
    for name in (package_core, "step11_sequence_alignment_core"):
        if not name:
            continue
        module = sys.modules.get(name)
        if module is not None and hasattr(module, "parse_mmseqs_file"):
            return module
    try:
        if __package__:
            from . import step11_sequence_alignment_core as core_module

            return core_module
    except ImportError:
        pass
    if str(_MODULE_DIR) not in sys.path:
        sys.path.insert(0, str(_MODULE_DIR))
    import step11_sequence_alignment_core as core_module

    return core_module


_core = _load_shared_core()

# Required direct module-level core re-exports (same function objects).
parse_mmseqs_file = _core.parse_mmseqs_file
parse_mmseqs_rows = _core.parse_mmseqs_rows
parse_mmseqs_m8 = _core.parse_mmseqs_m8
detect_columns = _core.detect_columns
aligned_span = _core.aligned_span
span_coverage = _core.span_coverage
is_full_chain_hit = _core.is_full_chain_hit
is_local_hit = _core.is_local_hit
is_legacy_alnlen_full_chain_hit = _core.is_legacy_alnlen_full_chain_hit
build_connected_components = _core.build_connected_components
connected_components = _core.connected_components
build_multimodal_components = _core.build_multimodal_components
SequenceAlignmentError = _core.SequenceAlignmentError
MmseqsFormatError = _core.MmseqsFormatError
AlignmentSpanError = _core.AlignmentSpanError

FULL_CHAIN_MIN_FIDENT = _core.FULL_CHAIN_MIN_FIDENT
FULL_CHAIN_MIN_COVERAGE = _core.FULL_CHAIN_MIN_COVERAGE
LOCAL_MIN_FIDENT = _core.LOCAL_MIN_FIDENT
BINDING_SITE_MIN_IDENTITY = _core.BINDING_SITE_MIN_IDENTITY
MORGAN_TANIMOTO_MIN = _core.MORGAN_TANIMOTO_MIN
SPLIT_NAMES = _core.SPLIT_NAMES
TYPED_EDGE_TYPES = _core.TYPED_EDGE_TYPES
REQUIRED_CLAIM_FLAGS = _core.REQUIRED_CLAIM_FLAGS
G6_REQUIRED_RUN_KEYS = _core.G6_REQUIRED_RUN_KEYS
BINDING_SITE_STATUS_VERIFIED = _core.BINDING_SITE_STATUS_VERIFIED
BINDING_SITE_STATUS_PARTIAL = _core.BINDING_SITE_STATUS_PARTIAL
BINDING_SITE_STATUS_UNKNOWN = _core.BINDING_SITE_STATUS_UNKNOWN
ALL_CLAIM_FLAGS_FALSE = {
    key: False for key in _core.REQUIRED_CLAIM_FLAGS
}

SCHEMA_ID = "betelgeuze.step11_stage1_w3_g6_sealed_r5_lock1/1.0.0"
CONTRACT_SCHEMA_ID = "betelgeuze.step11_stage1_g4_g6_contract/1.0.0"
BASE_COMMIT = "275e69427abb6fb401c1e25d3d39376db6dab5ec"
TEMPORAL_CUTOFF = "2025-01-01T00:00:00Z"
RESOLUTION_MAX_A = 2.5
R_FREE_MAX = 0.28
LIGAND_HEAVY_MIN = 10
LIGAND_HEAVY_MAX = 60
LIGAND_MW_MIN = 150.0
LIGAND_MW_MAX = 750.0
LIGAND_ROTORS_MAX = 15
PB_VERSION = "0.3.1"
MMSEQS_RELEASE = "15-6f452"
MMSEQS_BINARY_SHA256 = (
    "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7"
)
MMSEQS_FULL_CHAIN_IDENTITY_MAX_EXCLUSIVE = 0.30
MMSEQS_BINDING_SITE_IDENTITY_MAX_EXCLUSIVE = 0.40
MORGAN_RADIUS = 2
MORGAN_NBITS = 2048
MORGAN_TANIMOTO_MAX_EXCLUSIVE = 0.85
BINDING_SITE_CUTOFF_A = 5.0
TARGET_N = 150
HARD_MIN_N = 100
PERSISTENT_VAULT = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault")
LOCKED_VAULT = PERSISTENT_VAULT / "locked_v1"
CANDIDATE_DIR = PERSISTENT_VAULT / "candidates"
# Derived from core constants (kept for backwards compatibility).
ZERO_RUN_COUNTS = {key: 0 for key in _core.G6_REQUIRED_RUN_KEYS}
PRIOR_COHORTS = (
    "R3.5-train-4269",
    "Cluster-Val-534",
    "CASF-2016-285",
    "CASF-85",
    "PoseBusters-120",
    "PB-Unseen-100",
    "Sealed-R3-180",
    "Sealed-R4-Drug-120",
    "LIT-PCBA-10",
)

REQUIRED_TOP_LEVEL_FIELDS = ("status", "vault", "runs", "claim_flags")
REQUIRED_CLAIM_FLAG_KEYS = tuple(_core.REQUIRED_CLAIM_FLAGS)
REQUIRED_RUN_KEYS = tuple(_core.G6_REQUIRED_RUN_KEYS)


def rcsb_search_request() -> dict[str, Any]:
    """Frozen RCSB Search API v2 request parameters for Stage 1 G6."""
    return {
        "query": {
            "type": "group",
            "logical_operator": "and",
            "nodes": [
                {
                    "type": "terminal",
                    "service": "text",
                    "parameters": {
                        "attribute": "rcsb_accession_info.initial_release_date",
                        "operator": "greater_or_equal",
                        "value": TEMPORAL_CUTOFF,
                    },
                },
                {
                    "type": "terminal",
                    "service": "text",
                    "parameters": {
                        "attribute": "exptl.method",
                        "operator": "exact_match",
                        "value": "X-RAY DIFFRACTION",
                    },
                },
                {
                    "type": "terminal",
                    "service": "text",
                    "parameters": {
                        "attribute": "rcsb_entry_info.resolution_combined",
                        "operator": "less_or_equal",
                        "value": RESOLUTION_MAX_A,
                    },
                },
                {
                    "type": "terminal",
                    "service": "text",
                    "parameters": {
                        "attribute": "rcsb_entry_info.nonpolymer_entity_count",
                        "operator": "greater_or_equal",
                        "value": 1,
                    },
                },
            ],
        },
        "return_type": "entry",
        "request_options": {
            "paginate": {"start": 0, "rows": 10000},
            "results_content_type": ["experimental"],
        },
    }


def ligand_passes_filters(
    comp: Mapping[str, Any], desc: Mapping[str, Any]
) -> tuple[bool, str]:
    """Apply chemical/drug-like/stereo prefilter to one nonpolymer CCD."""
    from rdkit import Chem
    from rdkit.Chem import Descriptors, rdMolDescriptors

    cid = str(comp.get("id") or "")
    name = str(comp.get("name") or "").lower()
    if not cid:
        return False, "missing_ccd_id"
    if any(
        tok in name
        for tok in (
            "polyethylene glycol",
            "bis-tris",
            "sucrose",
            "cholesterol",
            "phosphatidyl",
            "detergent",
            "triton",
            "tween",
        )
    ):
        return False, "common_solvent_buffer_lipid_sugar"
    smi = desc.get("SMILES") if isinstance(desc, Mapping) else None
    if not isinstance(smi, str) or not smi:
        return False, "missing_smiles"
    mol = Chem.MolFromSmiles(smi)
    if mol is None:
        return False, "rdkit_invalid"
    heavy = mol.GetNumHeavyAtoms()
    if heavy < LIGAND_HEAVY_MIN or heavy > LIGAND_HEAVY_MAX:
        return False, "heavy_atoms"
    mw = float(Descriptors.MolWt(mol))
    if mw < LIGAND_MW_MIN or mw > LIGAND_MW_MAX:
        return False, "mw"
    if (
        int(rdMolDescriptors.CalcNumRotatableBonds(mol, strict=True))
        > LIGAND_ROTORS_MAX
    ):
        return False, "rotors"
    allowed = {1, 5, 6, 7, 8, 9, 15, 16, 17, 35, 53}
    if any(a.GetAtomicNum() not in allowed for a in mol.GetAtoms()):
        return False, "element"
    chiral = Chem.FindMolChiralCenters(
        mol, includeUnassigned=True, useLegacyImplementation=False
    )
    if any(c[1] == "?" for c in chiral):
        return False, "tetrahedral_stereo_unspecified"
    for info in Chem.FindPotentialStereo(mol, cleanIt=True, flagPossible=True):
        if (
            str(getattr(info, "type", "")) == "Bond_Double"
            and "unspecified" in str(getattr(info, "specified", "")).lower()
        ):
            return False, "double_bond_stereo_unspecified"
    if len(Chem.GetMolFrags(mol)) > 1:
        return False, "multi_fragment"
    return True, "pass"


def sequence_identity(a: str, b: str) -> float:
    """Global alignment identity = identities / min(len(a), len(b))."""
    from Bio import Align

    aligner = Align.PairwiseAligner()
    aligner.mode = "global"
    aligner.match_score = 2.0
    aligner.mismatch_score = -1.0
    aligner.open_gap_score = -10.0
    aligner.extend_gap_score = -0.5
    aln = aligner.align(a, b)[0]
    return float(aln.counts().identities) / max(1, min(len(a), len(b)))


def eligibility_verdict(clean_n: int) -> str:
    """Frozen G6 eligibility verdict from clean candidate count."""
    if clean_n >= TARGET_N:
        return "SEALED_R5_LOCK1_ELIGIBLE_TARGET_MET"
    if clean_n >= HARD_MIN_N:
        return "SEALED_R5_LOCK1_ELIGIBLE_BELOW_TARGET_WITHIN_HARD_MIN"
    return "BLOCKED_HARD_MIN_NOT_MET"


def vault_permission_contract_ok(path: Path) -> bool:
    """True iff locked_v1 files are 0400 and dir 0500 (read-only audit)."""
    if not path.is_dir():
        return False
    if (path.stat().st_mode & 0o777) != 0o500:
        return False
    for entry in path.iterdir():
        if entry.is_file() and (entry.stat().st_mode & 0o777) != 0o400:
            return False
        if entry.is_dir() and (entry.stat().st_mode & 0o777) != 0o500:
            return False
    return True


def summarize_blocked_status(
    evidence: Any,
    *,
    vault_verification: Any = None,
) -> dict[str, Any]:
    """Fail-closed G6 evidence summary delegated to single canonical governance.

    Directly calls ``step11_data_governance.evaluate_g6_evidence_integrity`` so
    builder and governance never diverge on ``UNKNOWN`` / ``FAIL`` / empty
    status, conflicting ``vault.locked_v1_exists`` flags, ``status`` vs
    ``lock_state`` mismatches, or missing physical vault verification.
    """

    from benchmarks.docking_search_v2 import step11_data_governance as _gov

    return _gov.evaluate_g6_evidence_integrity(
        evidence, vault_verification=vault_verification
    )


__all__ = [
    "SCHEMA_ID",
    "CONTRACT_SCHEMA_ID",
    "BASE_COMMIT",
    "TEMPORAL_CUTOFF",
    "RESOLUTION_MAX_A",
    "R_FREE_MAX",
    "LIGAND_HEAVY_MIN",
    "LIGAND_HEAVY_MAX",
    "LIGAND_MW_MIN",
    "LIGAND_MW_MAX",
    "LIGAND_ROTORS_MAX",
    "PB_VERSION",
    "MMSEQS_RELEASE",
    "MMSEQS_BINARY_SHA256",
    "MMSEQS_FULL_CHAIN_IDENTITY_MAX_EXCLUSIVE",
    "MMSEQS_BINDING_SITE_IDENTITY_MAX_EXCLUSIVE",
    "MORGAN_RADIUS",
    "MORGAN_NBITS",
    "MORGAN_TANIMOTO_MAX_EXCLUSIVE",
    "BINDING_SITE_CUTOFF_A",
    "TARGET_N",
    "HARD_MIN_N",
    "PERSISTENT_VAULT",
    "LOCKED_VAULT",
    "CANDIDATE_DIR",
    "ALL_CLAIM_FLAGS_FALSE",
    "ZERO_RUN_COUNTS",
    "PRIOR_COHORTS",
    "REQUIRED_TOP_LEVEL_FIELDS",
    "REQUIRED_CLAIM_FLAG_KEYS",
    "REQUIRED_RUN_KEYS",
    "parse_mmseqs_file",
    "parse_mmseqs_rows",
    "parse_mmseqs_m8",
    "detect_columns",
    "aligned_span",
    "span_coverage",
    "is_full_chain_hit",
    "is_local_hit",
    "is_legacy_alnlen_full_chain_hit",
    "build_connected_components",
    "connected_components",
    "build_multimodal_components",
    "SequenceAlignmentError",
    "MmseqsFormatError",
    "AlignmentSpanError",
    "FULL_CHAIN_MIN_FIDENT",
    "FULL_CHAIN_MIN_COVERAGE",
    "LOCAL_MIN_FIDENT",
    "BINDING_SITE_MIN_IDENTITY",
    "MORGAN_TANIMOTO_MIN",
    "SPLIT_NAMES",
    "TYPED_EDGE_TYPES",
    "REQUIRED_CLAIM_FLAGS",
    "G6_REQUIRED_RUN_KEYS",
    "BINDING_SITE_STATUS_VERIFIED",
    "BINDING_SITE_STATUS_PARTIAL",
    "BINDING_SITE_STATUS_UNKNOWN",
    "rcsb_search_request",
    "ligand_passes_filters",
    "sequence_identity",
    "eligibility_verdict",
    "vault_permission_contract_ok",
    "summarize_blocked_status",
]
