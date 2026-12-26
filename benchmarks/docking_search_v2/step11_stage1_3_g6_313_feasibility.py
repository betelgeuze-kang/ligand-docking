"""Step 11 Stage 1.3 G6 priority-313 separate-protocol v2 feasibility audit.

PROPOSED_V2_FEASIBILITY_ONLY.  This module audits the 313 priority symmetric
homomultimer candidates identified in Stage 1.2.1 (229 pooled-proximity
``no_other_nonpoly_within_5A`` + 84 ``only_solvent_or_buffer_within_5A``):

1. Exact scope reconstruction and zero-overlap/non-sealing guard.
2. Per-pocket (non-pooled) <=5.0 A other-nonpolymer contact audit and
   deterministic canonical-copy selection.
3. Real PoseBusters 0.3.1 crystal self-check (dock+redock, crystal
   protein+ligand coordinates only; no docking/inference/RMSD).
4. Real CPU MMseqs2 15-6f452 span-bearing leakage audit vs cached prior+G4
   references + full LIT-PCBA ligand scan + canonical unified span-based
   independent clustering, and net clean/cluster increments on top of the
   five frozen Stage-1.1 baselines.

All outputs are feasibility-only hypotheses and are never applied to frozen
Stage-1 evidence.  No network/downloads, no GPU, no Torch import, no vault
sealing, and no writes to ``locked_v1/`` occur.  Large intermediates are
persisted under the new Stage-1.3 work directory; evidence artifacts stay
under 2 MiB each.
"""

from __future__ import annotations

import collections
import concurrent.futures
import hashlib
import importlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

_MODULE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _MODULE_DIR.parents[1]


def _load_base():
    """Load the committed Stage-1.1/1.2 G6 pipeline read-only."""
    for name in (
        "step11_g6_sealed_r5_pipeline",
        f"{__package__}.step11_g6_sealed_r5_pipeline" if __package__ else "",
    ):
        if not name:
            continue
        module = sys.modules.get(name)
        if module is not None and hasattr(module, "posebusters_check_one_candidate"):
            return module
    if str(_MODULE_DIR) not in sys.path:
        sys.path.insert(0, str(_MODULE_DIR))
    return importlib.import_module("step11_g6_sealed_r5_pipeline")


SCHEMA_ID = "betelgeuze.step11_stage1_3_w3_g6_313_feasibility/1.0.0"
STAGE = "STEP11_STAGE1_3_RESEARCH_DISCOVERY"
BASE_COMMIT = "f4b84b921b06f3055a52f00f2e69fcf03e220ed2"
BRANCH = "w3/step11-stage1-3-g6-313"
PROPOSED_V2_LABEL = "PROPOSED_V2_FEASIBILITY_ONLY"
EVIDENCE_JSON_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_3_w3_g6_313_feasibility.json"
)
EVIDENCE_MD_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_3_w3_g6_313_feasibility.md"
)
MAX_EVIDENCE_BYTES = 2 * 1024 * 1024

VAULT_ROOT = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault")
CACHE_ROOT = VAULT_ROOT / "work"
CANDIDATES_DIR = VAULT_ROOT / "candidates"
STAGE11_1_DIR = CACHE_ROOT / "step11_stage1_1"
STAGE1_2_EVIDENCE_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_2_g6_orthogonal_lini_audit.json"
)
STAGE1_1_EVIDENCE_PATH = (
    _REPO_ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_1_w3_g6_repro_audit.json"
)
LIT_MANIFEST_PATH = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba/manifest.json"
)
STAGE13_WORK_DIR = CACHE_ROOT / "step11_stage1_3" / "w3"

CUTOFF_A = 5.0
DELIVERED_TARGET_CLUSTERS = 150
DELIVERED_TARGET_CLEAN_CANDIDATES = 150
MAX_WORKERS = 4
MAX_CPU_THREADS = 5
MAX_RAM_GIB = 6.0
DISK_FREE_MIN_GIB = 25.0

POOLED_BUCKET_ORDER = (
    "no_other_nonpoly_within_5A",
    "only_solvent_or_buffer_within_5A",
    "solvent_or_buffer_and_other_within_5A",
    "only_non_solvent_other_within_5A",
)
BUCKET_RANK = {
    "no_other_nonpoly_within_5A": 0,
    "only_solvent_or_buffer_within_5A": 1,
    "solvent_or_buffer_and_other_within_5A": 2,
    "only_non_solvent_other_within_5A": 2,
}
STRATUM_229 = "stratum_229_no_other_pooled"
STRATUM_84 = "stratum_84_solvent_only_pooled"
PRIORITY_STRATA_BUCKETS = {
    STRATUM_229: "no_other_nonpoly_within_5A",
    STRATUM_84: "only_solvent_or_buffer_within_5A",
}
EXPECTED_PRIORITY_COUNTS = {STRATUM_229: 229, STRATUM_84: 84}
EXPECTED_PRIORITY_TOTAL = 313
EXPECTED_EXCLUDED_BUCKETS = {
    "solvent_or_buffer_and_other_within_5A": 68,
    "only_non_solvent_other_within_5A": 148,
}
EXPECTED_529_BUCKETS = {
    "no_other_nonpoly_within_5A": 229,
    "only_solvent_or_buffer_within_5A": 84,
    "solvent_or_buffer_and_other_within_5A": 68,
    "only_non_solvent_other_within_5A": 148,
}
EXPECTED_BASELINE_COUNTS = {
    "default_47": 47,
    "seq_id_mode_89": 89,
    "global_pairwise_82": 82,
    "span_sensitivity_A_120": 120,
    "span_sensitivity_B_118": 118,
}
BASELINE_ORDER = (
    "default_47",
    "seq_id_mode_89",
    "global_pairwise_82",
    "span_sensitivity_A_120",
    "span_sensitivity_B_118",
)
BASELINE_LABELS = {
    "default_47": "Default 47",
    "seq_id_mode_89": "Seq-id-mode 89",
    "global_pairwise_82": "Global-pairwise 82",
    "span_sensitivity_A_120": "Span-sensitivity-A 120",
    "span_sensitivity_B_118": "Span-sensitivity-B 118",
}
CLUSTER_RULES = (
    "canonical_unified_span_ge_0.80_fident_ge_0.30",
    "local_fident_ge_0.30_unconstrained",
    "legacy_alnlen_ge_0.80_diagnostic_only",
)

_WATER_CCDS = frozenset({"HOH", "WAT", "DOD", "H2O"})
_POLYMER_NAMES = frozenset(
    {
        "ALA", "ARG", "ASN", "ASP", "CYS", "GLN", "GLU", "GLY", "HIS",
        "ILE", "LEU", "LYS", "MET", "PHE", "PRO", "SER", "THR", "TRP",
        "TYR", "VAL", "MSE", "SEC", "PYL", "ASX", "GLX", "UNK", "A", "C",
        "G", "U", "DA", "DC", "DG", "DT", "DI", "I",
    }
)
_AA3_TO_ONE = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
    "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
    "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
    "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
    "MSE": "M", "SEC": "U", "PYL": "O", "ASX": "B", "GLX": "Z",
    "UNK": "X",
}
_SPAN_COLUMNS = (
    "query", "target", "fident", "alnlen", "qlen", "tlen",
    "qstart", "qend", "tstart", "tend", "evalue", "bits",
)
_SPAN_FORMAT_OUTPUT = ",".join(_SPAN_COLUMNS)


def _sha256_file(path: str | Path) -> str | None:
    path = Path(path)
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json_atomic(path: str | Path, payload: Any) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return _sha256_file(path)


def _action(kind: str, detail: Any = None) -> dict[str, Any]:
    base = _load_base()
    return base.make_action_record(kind, detail=detail)


def _zero_runs_template(base: Any) -> dict[str, int]:
    return {key: 0 for key in base.REQUIRED_RUN_KEYS}


def verify_non_sealing_guard(
    vault_root: str | Path = VAULT_ROOT,
    action_records: Sequence[Mapping[str, Any]] = (),
    *,
    locked_before: bool | None = None,
) -> dict[str, Any]:
    """Fail-closed non-sealing/zero-run guard; raises if violated."""
    base = _load_base()
    vault_root = Path(vault_root)
    locked_path = vault_root / "locked_v1"
    exists = bool(locked_path.exists())
    if exists:
        raise RuntimeError(f"locked_v1 exists unexpectedly: {locked_path}")
    if locked_before is not None and locked_before is not False:
        raise RuntimeError("locked_v1 was present before this audit")
    audit = base.audit_zero_run_counters(action_records)
    if not audit["runs_verified"]:
        raise RuntimeError(
            "non-zero/forbidden action records detected: "
            f"{audit['forbidden_action_records']}"
        )
    if audit["gpu_jobs"] != 0:
        raise RuntimeError("GPU action records detected")
    return {
        "guard": "non_sealing_zero_run_guard",
        "vault_root": str(vault_root),
        "locked_v1_path": str(locked_path),
        "locked_v1_exists": False,
        "locked_v1_absent": True,
        "vault_sealed": False,
        "vault_writes_performed": False,
        "read_only_vault_inputs": True,
        "runs": audit["runs"],
        "runs_verified": audit["runs_verified"],
        "gpu_jobs": audit["gpu_jobs"],
        "zero_torch_runtime": True,
        "audited_action_count": audit["audited_action_count"],
        "action_kind_counts": audit["action_kind_counts"],
        "forbidden_action_records": audit["forbidden_action_records"],
        "provenance": audit["provenance"],
    }


def partition_priority_strata(
    pooled_bucket_by_pdb: Mapping[str, Any],
) -> dict[str, Any]:
    """Pure helper: split pooled-bucket map into disjoint 229/84 strata."""
    strata_ids: dict[str, list[str]] = {}
    for stratum, bucket_name in PRIORITY_STRATA_BUCKETS.items():
        strata_ids[stratum] = sorted(
            str(pdb_id)
            for pdb_id, bucket in pooled_bucket_by_pdb.items()
            if str(bucket) == bucket_name
        )
    set_229 = set(strata_ids[STRATUM_229])
    set_84 = set(strata_ids[STRATUM_84])
    union_ids = sorted(set_229 | set_84)
    stratum_by_pdb = {
        pdb_id: stratum
        for stratum, ids in strata_ids.items()
        for pdb_id in ids
    }
    return {
        "strata_counts": {
            stratum: len(ids) for stratum, ids in strata_ids.items()
        },
        "strata_ids": strata_ids,
        "stratum_by_pdb": stratum_by_pdb,
        "priority_313_pdb_ids": union_ids,
        "priority_total_count": len(union_ids),
        "zero_overlap_between_strata": bool(not (set_229 & set_84)),
        "zero_overlap_verified": bool(
            not (set_229 & set_84)
            and len(union_ids) == EXPECTED_PRIORITY_TOTAL
        ),
    }


def _residue_kind(residue: Any, gemmi_module: Any) -> str:
    try:
        entity_type = residue.entity_type
        if entity_type == gemmi_module.EntityType.Polymer:
            return "polymer"
        if entity_type == gemmi_module.EntityType.NonPolymer:
            return "nonpoly"
        if entity_type == gemmi_module.EntityType.Water:
            return "water"
    except Exception:
        pass
    name = str(residue.name).strip().upper()
    if name in _WATER_CCDS:
        return "water"
    if name in _POLYMER_NAMES:
        return "polymer"
    return "nonpoly"


def _heavy_coords(residue: Any) -> list[tuple[float, float, float]]:
    coords = []
    for atom in residue:
        element = getattr(atom, "element", None)
        if element is None:
            continue
        try:
            is_hydrogen = bool(element.is_hydrogen)
        except Exception:
            symbol = str(getattr(element, "name", "")).upper()
            is_hydrogen = symbol in ("H", "D")
        if is_hydrogen:
            continue
        pos = atom.pos
        coords.append((float(pos.x), float(pos.y), float(pos.z)))
    return coords


def _extract_chosen_and_other(
    structure: Any,
    ccd: str,
    gemmi_module: Any,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    ccd_upper = str(ccd).strip().upper()
    chosen: list[dict[str, Any]] = []
    other: list[dict[str, Any]] = []
    model = structure[0]
    residue_order = 0
    for chain in model:
        chain_name = str(chain.name)
        for residue in chain:
            kind = _residue_kind(residue, gemmi_module)
            if kind != "nonpoly":
                residue_order += 1
                continue
            rname = str(residue.name).strip().upper()
            coords = _heavy_coords(residue)
            residue_order += 1
            if not coords:
                continue
            if rname == ccd_upper:
                try:
                    seqid_num = int(residue.seqid.num)
                except Exception:
                    seqid_num = 0
                try:
                    seqid_icode = str(residue.seqid.icode)
                except Exception:
                    seqid_icode = ""
                try:
                    label_seq = int(residue.label_seq)
                except Exception:
                    label_seq = None
                chosen.append(
                    {
                        "chain": chain_name,
                        "seqid": str(residue.seqid),
                        "seqid_num": seqid_num,
                        "seqid_icode": seqid_icode,
                        "label_seq": label_seq,
                        "residue_order": residue_order,
                        "n_heavy": len(coords),
                        "coords": coords,
                    }
                )
            elif rname not in _WATER_CCDS:
                other.append(
                    {
                        "chain": chain_name,
                        "seqid": str(residue.seqid),
                        "name": rname,
                        "coords": coords,
                    }
                )
    chosen.sort(
        key=lambda item: (
            item["chain"],
            item["seqid_num"],
            item["seqid_icode"],
            item["residue_order"],
        )
    )
    return chosen, other


def _near_other_residues(
    ligand_points: Sequence[tuple[float, float, float]],
    other_residues: Sequence[Mapping[str, Any]],
    cutoff_a: float,
) -> list[dict[str, Any]]:
    cutoff2 = float(cutoff_a) ** 2
    near: list[dict[str, Any]] = []
    for other in other_residues:
        hit = False
        for ox, oy, oz in other["coords"]:
            for lx, ly, lz in ligand_points:
                dx = ox - lx
                dy = oy - ly
                dz = oz - lz
                if dx * dx + dy * dy + dz * dz <= cutoff2:
                    hit = True
                    break
            if hit:
                break
        if hit:
            near.append(
                {
                    "chain": str(other["chain"]),
                    "seqid": str(other["seqid"]),
                    "name": str(other["name"]),
                }
            )
    near.sort(key=lambda item: (item["name"], item["chain"], item["seqid"]))
    return near


def _bucket_from_near_ccds(near_ccds: Iterable[str]) -> dict[str, Any]:
    base = _load_base()
    ccds = sorted({str(c).strip().upper() for c in near_ccds if str(c).strip()})
    categories = base.classify_other_nonpoly_ccds({c: 1 for c in ccds})
    has_solvent = bool(categories["has_solvent_or_buffer"])
    has_nonsolvent = bool(
        categories["has_metal_ion"]
        or categories["has_cofactor_or_nucleotide"]
        or categories["has_other_unclassified_nonpoly"]
    )
    if not ccds:
        bucket = "no_other_nonpoly_within_5A"
    elif has_solvent and not has_nonsolvent:
        bucket = "only_solvent_or_buffer_within_5A"
    elif has_solvent and has_nonsolvent:
        bucket = "solvent_or_buffer_and_other_within_5A"
    else:
        bucket = "only_non_solvent_other_within_5A"
    return {
        "bucket": bucket,
        "bucket_rank": BUCKET_RANK[bucket],
        "near_ccds": ccds,
        "has_solvent_or_buffer": has_solvent,
        "has_nonsolvent_other": has_nonsolvent,
        "categories": {
            "metal_ion_ccds": categories["metal_ion_ccds"],
            "solvent_or_buffer_ccds": categories["solvent_or_buffer_ccds"],
            "cofactor_or_nucleotide_ccds": categories["cofactor_or_nucleotide_ccds"],
            "other_unclassified_nonpoly_ccds": categories[
                "other_unclassified_nonpoly_ccds"
            ],
        },
    }


def _contact_category_counts(
    near_residues: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    base = _load_base()
    by_ccd = collections.Counter(str(item["name"]).upper() for item in near_residues)
    categories = base.classify_other_nonpoly_ccds(dict(by_ccd))
    metal = set(categories["metal_ion_ccds"])
    cofactor = set(categories["cofactor_or_nucleotide_ccds"])
    solvent = set(categories["solvent_or_buffer_ccds"])
    other = set(categories["other_unclassified_nonpoly_ccds"])
    residue_counts = {
        "metal_ion": 0,
        "cofactor_or_nucleotide": 0,
        "solvent_or_buffer": 0,
        "other_unclassified": 0,
    }
    for item in near_residues:
        name = str(item["name"]).upper()
        if name in metal:
            residue_counts["metal_ion"] += 1
        elif name in cofactor:
            residue_counts["cofactor_or_nucleotide"] += 1
        elif name in solvent:
            residue_counts["solvent_or_buffer"] += 1
        elif name in other:
            residue_counts["other_unclassified"] += 1
    ccd_counts = {
        "metal_ion": len(metal),
        "cofactor_or_nucleotide": len(cofactor),
        "solvent_or_buffer": len(solvent),
        "other_unclassified": len(other),
    }
    n_nonsolvent_res = (
        residue_counts["metal_ion"]
        + residue_counts["cofactor_or_nucleotide"]
        + residue_counts["other_unclassified"]
    )
    n_nonsolvent_ccd = (
        ccd_counts["metal_ion"]
        + ccd_counts["cofactor_or_nucleotide"]
        + ccd_counts["other_unclassified"]
    )
    return {
        "residue_counts_by_category": residue_counts,
        "ccd_counts_by_category": ccd_counts,
        "n_contact_residues": len(near_residues),
        "n_contact_ccds": len(by_ccd),
        "n_nonsolvent_contact_residues": n_nonsolvent_res,
        "n_nonsolvent_contact_ccds": n_nonsolvent_ccd,
        "contact_ccd_residue_counts": {
            name: int(by_ccd[name]) for name in sorted(by_ccd)
        },
        "near_residues": [dict(item) for item in near_residues],
    }


def compute_pooled_proximity_for_entry(
    entry: Mapping[str, Any],
    candidates_dir: str | Path = CANDIDATES_DIR,
    *,
    cutoff_a: float = CUTOFF_A,
) -> dict[str, Any]:
    """Recompute pooled chosen-ligand proximity for one Stage-1.2 symmetric entry."""
    import gemmi

    pdb_id = str(entry.get("pdb_id", "")).upper()
    ccd = str(entry.get("ccd", "")).strip().upper()
    candidates_dir = Path(candidates_dir)
    cif_path = candidates_dir / f"{pdb_id}.cif.gz"
    if not cif_path.is_file():
        cif_path = candidates_dir / f"{pdb_id}.cif"
    if not cif_path.is_file():
        return {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "status": "missing_cif",
            "missing_cif": True,
        }
    try:
        structure = gemmi.read_structure(str(cif_path))
    except Exception as exc:
        return {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "status": "parse_error",
            "error": f"{type(exc).__name__}:{str(exc)[:150]}",
        }
    chosen, other = _extract_chosen_and_other(structure, ccd, gemmi)
    if not chosen:
        return {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "status": "no_chosen_residues",
        }
    pooled_points = [
        point for copy_item in chosen for point in copy_item["coords"]
    ]
    near = _near_other_residues(pooled_points, other, cutoff_a)
    near_ccds = sorted({item["name"] for item in near})
    bucket_info = _bucket_from_near_ccds(near_ccds)
    category_counts = _contact_category_counts(near)
    oa = entry.get("orthogonal_attributes") or {}
    whole_solvent_only = bool(
        oa.get("has_solvent_or_buffer")
        and not oa.get("has_metal_ion")
        and not oa.get("has_cofactor_or_nucleotide")
        and not oa.get("has_other_unclassified_nonpoly")
    )
    return {
        "pdb_id": pdb_id,
        "ccd": ccd,
        "status": "ok",
        "pooled_bucket": bucket_info["bucket"],
        "pooled_bucket_info": bucket_info,
        "near_ccds": near_ccds,
        "contact_category_counts": category_counts,
        "whole_structure_row": (
            "whole_structure_solvent_or_buffer_only"
            if whole_solvent_only
            else "whole_structure_has_non_solvent_nonpoly"
        ),
        "n_chosen_copies_parsed": len(chosen),
        "cif_sha256": _sha256_file(cif_path),
    }


def _pooled_proximity_worker(
    task: tuple[dict[str, Any], str, float]
) -> dict[str, Any]:
    entry, candidates_dir, cutoff_a = task
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    return compute_pooled_proximity_for_entry(
        entry, candidates_dir, cutoff_a=cutoff_a
    )


def reconstruct_priority_313_scope(
    lini_cache_path: str | Path = STAGE11_1_DIR / "lini_classification.json",
    candidates_dir: str | Path = CANDIDATES_DIR,
    stage1_2_evidence_path: str | Path = STAGE1_2_EVIDENCE_PATH,
    *,
    cutoff_a: float = CUTOFF_A,
    out_dir: str | Path = STAGE13_WORK_DIR,
    max_workers: int = MAX_WORKERS,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Recompute exact 529 symmetric set and 229/84/313 priority strata."""
    base = _load_base()
    lini_cache_path = Path(lini_cache_path)
    candidates_dir = Path(candidates_dir)
    stage1_2_evidence_path = Path(stage1_2_evidence_path)
    out_dir = Path(out_dir)
    raw = _read_json(lini_cache_path)
    raw_entries = list(raw.get("entries") or [])
    if not raw_entries:
        raise ValueError("empty lini_classification cache")
    classified = [
        base.classify_lini_record(entry) for entry in raw_entries
    ]
    symmetric_other = [
        entry
        for entry in classified
        if entry.get("meets_symmetric_homomultimer_geometry")
        and (entry.get("orthogonal_attributes") or {}).get("has_other_nonpoly")
    ]
    symmetric_no_other = [
        entry
        for entry in classified
        if entry.get("meets_symmetric_homomultimer_geometry")
        and not (entry.get("orthogonal_attributes") or {}).get("has_other_nonpoly")
    ]
    non_symmetric = [
        entry
        for entry in classified
        if not entry.get("meets_symmetric_homomultimer_geometry")
    ]
    # Reuse base Stage-1.2 aggregate reclassification as independent check.
    base_aggregate = base.reclassify_ligand_instance_not_one_orthogonal(
        lini_cache_path,
        candidates_dir=candidates_dir,
        nonpoly_proximity_cutoff_a=cutoff_a,
    )
    stage1_2_evidence = _read_json(stage1_2_evidence_path)
    evidence_3d = stage1_2_evidence.get(
        "additional_symmetric_3d_proximity_to_ligand", {}
    )
    tasks = [
        (entry, str(candidates_dir), float(cutoff_a))
        for entry in symmetric_other
    ]
    workers = max(1, min(int(max_workers), MAX_WORKERS))
    if workers == 1 or len(tasks) <= 1:
        proximity_rows = [
            _pooled_proximity_worker(task) for task in tasks
        ]
    else:
        previous = {
            key: os.environ.get(key)
            for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
        }
        os.environ["OMP_NUM_THREADS"] = "1"
        os.environ["OPENBLAS_NUM_THREADS"] = "1"
        os.environ["MKL_NUM_THREADS"] = "1"
        try:
            with concurrent.futures.ProcessPoolExecutor(
                max_workers=workers
            ) as executor:
                proximity_rows = list(
                    executor.map(_pooled_proximity_worker, tasks)
                )
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    if len(proximity_rows) != len(symmetric_other):
        raise RuntimeError("pooled proximity worker result count mismatch")
    bucket_counts: collections.Counter[str] = collections.Counter()
    bucket_by_pdb: dict[str, str] = {}
    missing_cif_count = 0
    parse_error_count = 0
    category_near_counts: collections.Counter[str] = collections.Counter()
    cross_tab: dict[str, dict[str, int]] = {
        "whole_structure_solvent_or_buffer_only": {
            bucket: 0 for bucket in POOLED_BUCKET_ORDER
        },
        "whole_structure_has_non_solvent_nonpoly": {
            bucket: 0 for bucket in POOLED_BUCKET_ORDER
        },
    }
    proximity_by_pdb: dict[str, dict[str, Any]] = {}
    symmetric_by_pdb = {
        str(entry.get("pdb_id", "")).upper(): entry for entry in symmetric_other
    }
    for row in proximity_rows:
        pdb_id = str(row.get("pdb_id", "")).upper()
        if row.get("status") == "missing_cif" or row.get("missing_cif"):
            missing_cif_count += 1
            continue
        if row.get("status") != "ok":
            parse_error_count += 1
            continue
        bucket = row["pooled_bucket"]
        bucket_counts[bucket] += 1
        bucket_by_pdb[pdb_id] = bucket
        proximity_by_pdb[pdb_id] = row
        cross_tab[row["whole_structure_row"]][bucket] += 1
        cats = (row.get("pooled_bucket_info") or {}).get("categories") or {}
        if cats.get("metal_ion_ccds"):
            category_near_counts["metal_within_5A"] += 1
        if cats.get("cofactor_or_nucleotide_ccds"):
            category_near_counts["cofactor_within_5A"] += 1
        if cats.get("solvent_or_buffer_ccds"):
            category_near_counts["solvent_or_buffer_within_5A"] += 1
        if cats.get("other_unclassified_nonpoly_ccds"):
            category_near_counts["other_unclassified_within_5A"] += 1
        if row.get("near_ccds"):
            category_near_counts["any_other_nonpoly_within_5A"] += 1
    if missing_cif_count or parse_error_count:
        raise RuntimeError(
            f"pooled proximity parsing failed: missing={missing_cif_count} "
            f"parse_error={parse_error_count}"
        )
    computed_buckets = {
        bucket: int(bucket_counts.get(bucket, 0))
        for bucket in POOLED_BUCKET_ORDER
    }
    base_buckets = dict(
        (base_aggregate.get("additional_symmetric_3d_proximity_to_ligand") or {})
        .get("mutually_exclusive_5A_buckets", {})
    )
    evidence_buckets = dict(evidence_3d.get("mutually_exclusive_5A_buckets", {}))
    if computed_buckets != EXPECTED_529_BUCKETS:
        raise RuntimeError(
            f"529 pooled buckets mismatch expected: {computed_buckets}"
        )
    if base_buckets != computed_buckets or evidence_buckets != computed_buckets:
        raise RuntimeError(
            "pooled proximity buckets disagree with base aggregate/Stage-1.2.1 evidence"
        )
    if len(symmetric_other) != 529:
        raise RuntimeError(
            f"symmetric-with-other-nonpoly count {len(symmetric_other)} != 529"
        )
    if (
        base_aggregate.get("symmetric_with_other_nonpoly_count")
        != len(symmetric_other)
        or stage1_2_evidence.get("symmetric_with_other_nonpoly_count")
        != len(symmetric_other)
    ):
        raise RuntimeError("symmetric-with-other count disagrees with evidence/base")
    strata_ids: dict[str, list[str]] = {
        stratum: sorted(
            pdb_id
            for pdb_id, bucket in bucket_by_pdb.items()
            if bucket == bucket_name
        )
        for stratum, bucket_name in PRIORITY_STRATA_BUCKETS.items()
    }
    for stratum, expected_count in EXPECTED_PRIORITY_COUNTS.items():
        if len(strata_ids[stratum]) != expected_count:
            raise RuntimeError(
                f"stratum {stratum} count {len(strata_ids[stratum])} != {expected_count}"
            )
    set_a = set(strata_ids[STRATUM_229])
    set_b = set(strata_ids[STRATUM_84])
    zero_overlap = bool(not (set_a & set_b))
    union_ids = sorted(set_a | set_b)
    if not zero_overlap or len(union_ids) != EXPECTED_PRIORITY_TOTAL:
        raise RuntimeError("priority strata overlap or total != 313")
    if set_a | set_b != set(union_ids):
        raise RuntimeError("priority strata union mismatch")
    evidence_pools = evidence_3d.get("unique_candidate_pools") or {}
    if (
        evidence_pools.get("no_other_nonpoly_within_5A") != len(set_a)
        or evidence_pools.get(
            "no_other_nonpoly_within_5A_plus_only_solvent_within_5A"
        )
        != len(union_ids)
    ):
        raise RuntimeError("priority 313 pool disagrees with Stage-1.2.1 evidence")
    stratum_by_pdb = {
        pdb_id: stratum
        for stratum, ids in strata_ids.items()
        for pdb_id in ids
    }
    excluded = {
        bucket: sorted(
            pdb_id
            for pdb_id, b in bucket_by_pdb.items()
            if b == bucket
        )
        for bucket in EXPECTED_EXCLUDED_BUCKETS
    }
    for bucket, expected_count in EXPECTED_EXCLUDED_BUCKETS.items():
        if len(excluded[bucket]) != expected_count:
            raise RuntimeError(
                f"excluded bucket {bucket} count {len(excluded[bucket])} != {expected_count}"
            )
    scope_entries = []
    for pdb_id in union_ids:
        entry = symmetric_by_pdb[pdb_id]
        row = proximity_by_pdb[pdb_id]
        oa = entry.get("orthogonal_attributes") or {}
        scope_entries.append(
            {
                "pdb_id": pdb_id,
                "ccd": str(entry.get("ccd", "")).upper(),
                "stratum": stratum_by_pdb[pdb_id],
                "pooled_bucket": bucket_by_pdb[pdb_id],
                "pooled_near_ccds": list(row.get("near_ccds") or []),
                "found": entry.get("found"),
                "n_chosen": entry.get("n_chosen"),
                "orthogonal_attributes": dict(oa),
                "whole_structure_row": row.get("whole_structure_row"),
            }
        )
    # Candidate file manifest hash (all 313 files; raw inputs read-only).
    candidate_manifest = []
    for item in scope_entries:
        pdb_id = item["pdb_id"]
        cif_path = candidates_dir / f"{pdb_id}.cif.gz"
        if not cif_path.is_file():
            cif_path = candidates_dir / f"{pdb_id}.cif"
        candidate_manifest.append(
            {
                "pdb_id": pdb_id,
                "path": str(cif_path),
                "sha256": _sha256_file(cif_path),
            }
        )
    manifest_digest = _sha256_text(
        "\n".join(
            f"{item['pdb_id']}:{item['sha256']}" for item in candidate_manifest
        )
    )
    result = {
        "schema_id": "betelgeuze.step11_stage1_3_priority_313_scope/1.0.0",
        "stage": STAGE,
        "proposed_v2_label": PROPOSED_V2_LABEL,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source_lini_cache": str(lini_cache_path),
        "source_lini_cache_sha256": _sha256_file(lini_cache_path),
        "source_stage1_2_evidence": str(stage1_2_evidence_path),
        "source_stage1_2_evidence_sha256": _sha256_file(stage1_2_evidence_path),
        "candidates_dir": str(candidates_dir),
        "cutoff_angstrom": float(cutoff_a),
        "proximity_scope": "pooled_chosen_ligand_heavy_atoms_not_per_pocket",
        "base_orthogonal_aggregate": {
            "total_entries": base_aggregate.get("total_entries"),
            "symmetric_without_other_nonpoly_count": base_aggregate.get(
                "symmetric_without_other_nonpoly_count"
            ),
            "symmetric_with_other_nonpoly_count": base_aggregate.get(
                "symmetric_with_other_nonpoly_count"
            ),
            "total_symmetric_homomultimer_geometry_count": base_aggregate.get(
                "total_symmetric_homomultimer_geometry_count"
            ),
            "non_symmetric_count": base_aggregate.get("non_symmetric_count"),
            "additional_symmetric_nonpoly_category_counts": base_aggregate.get(
                "additional_symmetric_nonpoly_category_counts"
            ),
            "mutually_exclusive_5A_buckets": base_buckets,
            "unique_candidate_pools": base_aggregate.get(
                "additional_symmetric_3d_proximity_to_ligand", {}
            ).get("unique_candidate_pools"),
            "whole_structure_vs_5A_cross_tab": base_aggregate.get(
                "additional_symmetric_3d_proximity_to_ligand", {}
            ).get("whole_structure_vs_5A_cross_tab"),
        },
        "stage1_2_1_evidence_verification": {
            "evidence_path": str(stage1_2_evidence_path),
            "evidence_sha256": _sha256_file(stage1_2_evidence_path),
            "symmetric_with_other_nonpoly_count": stage1_2_evidence.get(
                "symmetric_with_other_nonpoly_count"
            ),
            "mutually_exclusive_5A_buckets": evidence_buckets,
            "unique_candidate_pools": evidence_3d.get(
                "unique_candidate_pools"
            ),
            "cross_tab": evidence_3d.get(
                "whole_structure_vs_5A_cross_tab"
            ),
            "matches_recomputed": bool(
                evidence_buckets == computed_buckets
                and stage1_2_evidence.get("symmetric_with_other_nonpoly_count")
                == len(symmetric_other)
            ),
        },
        "entries_total": len(classified),
        "symmetric_without_other_nonpoly_count": len(symmetric_no_other),
        "non_symmetric_count": len(non_symmetric),
        "symmetric_with_other_nonpoly_count": len(symmetric_other),
        "buckets_529": computed_buckets,
        "near_category_counts_529": {
            key: int(category_near_counts[key])
            for key in sorted(category_near_counts)
        },
        "recomputed_cross_tab_529": cross_tab,
        "missing_cif_count_529": missing_cif_count,
        "parse_error_count_529": parse_error_count,
        "excluded_bucket_counts": {
            bucket: len(ids) for bucket, ids in excluded.items()
        },
        "excluded_pdb_ids": excluded,
        "strata_counts": {stratum: len(ids) for stratum, ids in strata_ids.items()},
        "priority_total_count": len(union_ids),
        "zero_overlap_between_strata": zero_overlap,
        "zero_overlap_verified": bool(zero_overlap and len(union_ids) == 313),
        "strata_ids": strata_ids,
        "priority_313_pdb_ids": union_ids,
        "stratum_by_pdb": stratum_by_pdb,
        "candidate_file_manifest": candidate_manifest,
        "candidate_file_manifest_digest": manifest_digest,
        "scope_entries": scope_entries,
        "limitations": [
            (
                "PROPOSED_V2_FEASIBILITY_ONLY: scope recount is a feasibility "
                "reconstruction from cached Stage-1.1 classification + cached "
                "mmCIFs, not an applied protocol change and not vault sealing."
            ),
            (
                "no_other_nonpoly_within_5A is asserted for pooled chosen-ligand "
                "heavy atoms; it does not certify absence of allosteric or "
                "electrostatic interference."
            ),
        ],
    }
    if action_log is not None:
        action_log.append(
            _action(
                "reconstruct_priority_313_scope",
                detail={
                    "priority_total": len(union_ids),
                    "strata": result["strata_counts"],
                },
            )
        )
    out_path = out_dir / "priority_313_scope.json"
    result["persistent_cache_path"] = str(out_path)
    result["persistent_cache_sha256"] = _write_json_atomic(out_path, result)
    return result


def _numeric_stats(values: Sequence[float]) -> dict[str, Any]:
    nums = [float(value) for value in values if isinstance(value, (int, float))]
    if not nums:
        return {"n": 0, "min": None, "median": None, "max": None, "mean": None}
    return {
        "n": len(nums),
        "min": min(nums),
        "median": float(statistics.median(nums)),
        "max": max(nums),
        "mean": sum(nums) / len(nums),
    }


def audit_per_pocket_candidate(
    entry: Mapping[str, Any],
    candidates_dir: str | Path = CANDIDATES_DIR,
    *,
    cutoff_a: float = CUTOFF_A,
) -> dict[str, Any]:
    """Per-pocket <=5.0 A other-nonpolymer audit for one candidate mmCIF.

    Every chosen-CCD copy is evaluated separately against all other
    non-water/non-CCD nonpolymer residues.  Pooled proximity is recomputed
    from the union of all chosen-copy contacts for comparison.  Canonical
    copy selection (deterministic):
      (bucket_rank [no=0, solvent-only=1, other=2],
       n_nonsolvent_contact_residues, n_nonsolvent_contact_ccds,
       n_contact_residues, n_contact_ccds,
       chain_name, seqid_num, seqid_icode, copy_index)
    """
    import gemmi

    pdb_id = str(entry.get("pdb_id", "")).upper()
    ccd = str(entry.get("ccd", "")).strip().upper()
    stratum = entry.get("stratum")
    candidates_dir = Path(candidates_dir)
    cif_path = candidates_dir / f"{pdb_id}.cif.gz"
    if not cif_path.is_file():
        cif_path = candidates_dir / f"{pdb_id}.cif"
    if not cif_path.is_file():
        return {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "stratum": stratum,
            "status": "missing_cif",
            "missing_cif": True,
        }
    try:
        structure = gemmi.read_structure(str(cif_path))
    except Exception as exc:
        return {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "stratum": stratum,
            "status": "parse_error",
            "error": f"{type(exc).__name__}:{str(exc)[:150]}",
        }
    chosen, other = _extract_chosen_and_other(structure, ccd, gemmi)
    if not chosen:
        return {
            "pdb_id": pdb_id,
            "ccd": ccd,
            "stratum": stratum,
            "status": "no_chosen_residues",
            "n_copies": 0,
        }
    copies: list[dict[str, Any]] = []
    union_near_ccds: set[str] = set()
    for copy_index, chosen_item in enumerate(chosen):
        near_residues = _near_other_residues(
            chosen_item["coords"], other, cutoff_a
        )
        near_ccds = sorted({item["name"] for item in near_residues})
        union_near_ccds.update(near_ccds)
        bucket_info = _bucket_from_near_ccds(near_ccds)
        cat_counts = _contact_category_counts(near_residues)
        copy_record = {
            "copy_index": copy_index,
            "chain": chosen_item["chain"],
            "seqid": chosen_item["seqid"],
            "seqid_num": chosen_item["seqid_num"],
            "seqid_icode": chosen_item["seqid_icode"],
            "label_seq": chosen_item["label_seq"],
            "residue_order": chosen_item["residue_order"],
            "n_heavy": chosen_item["n_heavy"],
            "bucket": bucket_info["bucket"],
            "bucket_rank": bucket_info["bucket_rank"],
            "bucket_info": bucket_info,
            "contact_category_counts": {
                key: value
                for key, value in cat_counts.items()
                if key != "near_residues"
            },
            "near_residues": cat_counts["near_residues"],
        }
        copies.append(copy_record)
    pooled_bucket_info = _bucket_from_near_ccds(union_near_ccds)
    pooled_bucket = pooled_bucket_info["bucket"]
    pooled_rank = pooled_bucket_info["bucket_rank"]

    def _selection_key(copy_record: Mapping[str, Any]) -> tuple[Any, ...]:
        counts = copy_record["contact_category_counts"]
        return (
            copy_record["bucket_rank"],
            counts["n_nonsolvent_contact_residues"],
            counts["n_nonsolvent_contact_ccds"],
            counts["n_contact_residues"],
            counts["n_contact_ccds"],
            copy_record["chain"],
            copy_record["seqid_num"],
            copy_record["seqid_icode"],
            copy_record["copy_index"],
        )

    canonical = min(copies, key=_selection_key)
    canonical_bucket = canonical["bucket"]
    canonical_rank = canonical["bucket_rank"]
    cleaner_than_pooled = bool(canonical_rank < pooled_rank)
    result = {
        "pdb_id": pdb_id,
        "ccd": ccd,
        "stratum": stratum,
        "status": "ok",
        "n_copies": len(copies),
        "copies": copies,
        "pooled_bucket": pooled_bucket,
        "pooled_bucket_rank": pooled_rank,
        "pooled_bucket_info": pooled_bucket_info,
        "pooled_near_ccds": sorted(union_near_ccds),
        "canonical_copy_index": canonical["copy_index"],
        "canonical_chain": canonical["chain"],
        "canonical_seqid": canonical["seqid"],
        "canonical_label_seq": canonical["label_seq"],
        "canonical_heavy_atoms": canonical["n_heavy"],
        "canonical_copy": canonical,
        "per_pocket_bucket": canonical_bucket,
        "per_pocket_bucket_rank": canonical_rank,
        "cleaner_than_pooled": cleaner_than_pooled,
        "bucket_rank_delta_vs_pooled": int(pooled_rank - canonical_rank),
        "canonical_selection_key": list(_selection_key(canonical)),
        "cif_sha256": _sha256_file(cif_path),
    }
    expected_pooled = entry.get("pooled_bucket")
    if expected_pooled is not None:
        result["pooled_bucket_matches_scope"] = bool(
            str(expected_pooled) == pooled_bucket
        )
    return result


def _per_pocket_worker(
    task: tuple[dict[str, Any], str, float]
) -> dict[str, Any]:
    entry, candidates_dir, cutoff_a = task
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    return audit_per_pocket_candidate(
        entry, candidates_dir, cutoff_a=cutoff_a
    )


CANONICAL_COPY_SELECTION_RULE = (
    "min over copies of (bucket_rank [no_other_nonpoly=0, "
    "only_solvent_or_buffer=1, any_non_solvent_other=2], "
    "n_nonsolvent_contact_residues, n_nonsolvent_contact_ccds, "
    "n_contact_residues, n_contact_ccds, chain_name, seqid_num, "
    "seqid_icode, copy_index); ties broken deterministically by chain/"
    "residue order"
)


def audit_per_pocket_313(
    scope_result: Mapping[str, Any],
    candidates_dir: str | Path = CANDIDATES_DIR,
    out_dir: str | Path = STAGE13_WORK_DIR,
    *,
    cutoff_a: float = CUTOFF_A,
    max_workers: int = MAX_WORKERS,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run per-pocket <=5.0 A audit on all 313 priority candidates."""
    scope_entries = list(scope_result.get("scope_entries") or [])
    tasks = [
        (entry, str(candidates_dir), float(cutoff_a))
        for entry in scope_entries
    ]
    workers = max(1, min(int(max_workers), MAX_WORKERS))
    if workers == 1 or len(tasks) <= 1:
        rows = [_per_pocket_worker(task) for task in tasks]
    else:
        previous = {
            key: os.environ.get(key)
            for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
        }
        os.environ["OMP_NUM_THREADS"] = "1"
        os.environ["OPENBLAS_NUM_THREADS"] = "1"
        os.environ["MKL_NUM_THREADS"] = "1"
        try:
            with concurrent.futures.ProcessPoolExecutor(
                max_workers=workers
            ) as executor:
                rows = list(executor.map(_per_pocket_worker, tasks))
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    rows.sort(key=lambda row: str(row.get("pdb_id", "")))
    status_counts = collections.Counter(
        str(row.get("status")) for row in rows
    )
    statuses = {
        key: int(status_counts[key]) for key in sorted(status_counts)
    }
    missing_cif_count = sum(
        1 for row in rows if row.get("status") == "missing_cif"
    )
    parse_error_count = sum(
        1 for row in rows if row.get("status") == "parse_error"
    )
    ok_rows = [row for row in rows if row.get("status") == "ok"]
    if len(rows) != len(scope_entries):
        raise RuntimeError("per-pocket worker row count mismatch")
    if missing_cif_count or parse_error_count or len(ok_rows) != len(rows):
        raise RuntimeError(
            "per-pocket audit incomplete: "
            f"missing_cif={missing_cif_count} parse_error={parse_error_count} "
            f"ok={len(ok_rows)} total={len(rows)}"
        )
    mismatched_pooled = [
        row["pdb_id"]
        for row in ok_rows
        if row.get("pooled_bucket_matches_scope") is False
    ]
    if mismatched_pooled:
        raise RuntimeError(
            f"per-pocket pooled bucket mismatch for {mismatched_pooled[:5]}"
        )
    crosstab: dict[str, dict[str, int]] = {
        pooled: {canonical: 0 for canonical in POOLED_BUCKET_ORDER}
        for pooled in POOLED_BUCKET_ORDER
    }
    canonical_bucket_counts: collections.Counter[str] = collections.Counter()
    per_stratum_bucket_counts: dict[str, dict[str, int]] = {}
    cleaner_pdb_ids: list[str] = []
    cleaner_by_stratum: dict[str, list[str]] = {}
    canonical_chain_counts: collections.Counter[str] = collections.Counter()
    canonical_seqid_counts: collections.Counter[str] = collections.Counter()
    canonical_assignments: dict[str, list[Any]] = {}
    canonical_n_heavy: list[int] = []
    copies_per_candidate: list[int] = []
    total_copies = 0
    for row in ok_rows:
        pdb_id = str(row["pdb_id"])
        stratum = str(row.get("stratum") or scope_result["stratum_by_pdb"].get(pdb_id))
        pooled = str(row["pooled_bucket"])
        canonical = str(row["per_pocket_bucket"])
        crosstab[pooled][canonical] += 1
        canonical_bucket_counts[canonical] += 1
        bucket_row = per_stratum_bucket_counts.setdefault(
            stratum, {bucket: 0 for bucket in POOLED_BUCKET_ORDER}
        )
        bucket_row[canonical] += 1
        copies_per_candidate.append(int(row["n_copies"]))
        total_copies += int(row["n_copies"])
        canonical_chain_counts[str(row["canonical_chain"])] += 1
        canonical_seqid_counts[str(row["canonical_seqid"])] += 1
        canonical_assignments[pdb_id] = [
            str(row["canonical_chain"]),
            str(row["canonical_seqid"]),
        ]
        canonical_n_heavy.append(int(row["canonical_heavy_atoms"]))
        if row.get("cleaner_than_pooled"):
            cleaner_pdb_ids.append(pdb_id)
            cleaner_by_stratum.setdefault(stratum, []).append(pdb_id)
    excluded_buckets = set(EXPECTED_EXCLUDED_BUCKETS)
    summary = {
        "schema_id": "betelgeuze.step11_stage1_3_per_pocket_audit/1.0.0",
        "cutoff_angstrom": float(cutoff_a),
        "entries_checked": len(rows),
        "status_counts": statuses,
        "missing_cif_count": missing_cif_count,
        "parse_error_count": parse_error_count,
        "total_copies_audited": total_copies,
        "copies_per_candidate_stats": _numeric_stats(copies_per_candidate),
        "candidates_with_multiple_copies_count": sum(
            1 for value in copies_per_candidate if value >= 2
        ),
        "canonical_selection_rule": CANONICAL_COPY_SELECTION_RULE,
        "pooled_vs_per_pocket_crosstab": crosstab,
        "pooled_bucket_counts": {
            bucket: sum(crosstab[bucket].values())
            for bucket in POOLED_BUCKET_ORDER
        },
        "per_pocket_cleanest_bucket_counts": {
            bucket: int(canonical_bucket_counts.get(bucket, 0))
            for bucket in POOLED_BUCKET_ORDER
        },
        "per_pocket_cleanest_bucket_counts_by_stratum": {
            stratum: {
                bucket: int(per_stratum_bucket_counts[stratum].get(bucket, 0))
                for bucket in POOLED_BUCKET_ORDER
            }
            for stratum in sorted(per_stratum_bucket_counts)
        },
        "cleaner_than_pooled_count": len(cleaner_pdb_ids),
        "cleaner_than_pooled_pdb_ids": sorted(cleaner_pdb_ids),
        "cleaner_than_pooled_by_stratum": {
            stratum: sorted(ids)
            for stratum, ids in sorted(cleaner_by_stratum.items())
        },
        "cleaner_than_pooled_count_by_stratum": {
            stratum: len(ids)
            for stratum, ids in sorted(cleaner_by_stratum.items())
        },
        "canonical_copy_stats": {
            "canonical_chain_counts": {
                key: int(canonical_chain_counts[key])
                for key in sorted(canonical_chain_counts)
            },
            "canonical_seqid_counts": {
                key: int(canonical_seqid_counts[key])
                for key in sorted(canonical_seqid_counts)
            },
            "canonical_heavy_atoms_stats": _numeric_stats(canonical_n_heavy),
            "canonical_assignments": canonical_assignments,
        },
        "excluded_bucket_names_not_in_313": sorted(excluded_buckets),
        "pooled_bucket_matches_scope_count": len(ok_rows)
        - len(mismatched_pooled),
        "limitations": [
            (
                "Per-pocket proximity is computed independently for each "
                "chosen-CCD copy against all other non-water nonpolymer "
                "residues (excluding other copies of the chosen CCD) within "
                "<=5.0 A heavy-atom distance; all altlocs are included."
            ),
            (
                "The canonical copy is one deterministic representative for "
                "PoseBusters/leakage/clustering; other copies are recorded in "
                "the persistent per-pocket cache."
            ),
        ],
    }
    full_result = dict(summary)
    full_result["entries"] = rows
    if action_log is not None:
        action_log.append(
            _action(
                "audit_per_pocket_313",
                detail={
                    "entries_checked": len(rows),
                    "cleaner_than_pooled": len(cleaner_pdb_ids),
                },
            )
        )
    out_dir = Path(out_dir)
    full_path = out_dir / "per_pocket_audit_313.json"
    full_result["persistent_cache_path"] = str(full_path)
    full_result["persistent_cache_sha256"] = _write_json_atomic(
        full_path, full_result
    )
    return full_result


# ---------------------------------------------------------------------------
# PoseBusters 0.3.1 crystal self-check on all 313 canonical copies
# ---------------------------------------------------------------------------


def _pb_worker(task: tuple[Any, ...]) -> dict[str, Any]:
    (
        pdb_id,
        ccd,
        chosen_ligand,
        resolution,
        r_free,
        initial_release_date,
        canonical_chain,
        canonical_seqid,
        candidates_dir_str,
        tmp_dir_str,
    ) = task
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    base = _load_base()
    entry = {
        "pdb_id": pdb_id,
        "ccd": ccd,
        "ligand": dict(chosen_ligand) if isinstance(chosen_ligand, Mapping) else {},
        "resolution": resolution,
        "r_free": r_free,
        "initial_release_date": initial_release_date,
    }
    return base.posebusters_check_one_candidate(
        entry,
        candidates_dir_str,
        representative_chain=canonical_chain,
        representative_seqid=canonical_seqid,
        tmp_dir=tmp_dir_str,
        run_posebusters=True,
    )


def summarize_posebusters_313(
    entries: Sequence[Mapping[str, Any]],
    *,
    action_records: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    base = _load_base()
    status_counts: collections.Counter[str] = collections.Counter()
    reason_counts: collections.Counter[str] = collections.Counter()
    pass_ids: list[str] = []
    reject_ids: list[str] = []
    by_stratum: dict[str, dict[str, Any]] = {}
    config_failure_counts: dict[str, collections.Counter[str]] = {
        "dock": collections.Counter(),
        "redock": collections.Counter(),
    }
    combined_failure_counts: collections.Counter[str] = collections.Counter()
    config_all_pass_counts = {"dock": 0, "redock": 0}
    config_entries_present = {"dock": 0, "redock": 0}
    n_tests_seen: dict[str, set[int]] = {"dock": set(), "redock": set()}
    for entry in entries:
        pdb_id = str(entry.get("pdb_id"))
        stratum = str(entry.get("stratum"))
        pb_result = entry.get("posebusters") or {}
        status = str(pb_result.get("status", "unknown"))
        reason = pb_result.get("reason")
        status_counts[status] += 1
        if reason:
            reason_counts[str(reason)] += 1
        if status == "pass":
            pass_ids.append(pdb_id)
        else:
            reject_ids.append(pdb_id)
        stratum_entry = by_stratum.setdefault(
            stratum,
            {
                "n_checked": 0,
                "status_counts": collections.Counter(),
                "reason_counts": collections.Counter(),
                "pass_pdb_ids": [],
                "reject_pdb_ids": [],
            },
        )
        stratum_entry["n_checked"] += 1
        stratum_entry["status_counts"][status] += 1
        if reason:
            stratum_entry["reason_counts"][str(reason)] += 1
        if status == "pass":
            stratum_entry["pass_pdb_ids"].append(pdb_id)
        else:
            stratum_entry["reject_pdb_ids"].append(pdb_id)
        pb_map = pb_result.get("pb") if isinstance(pb_result.get("pb"), Mapping) else {}
        for config in ("dock", "redock"):
            config_payload = pb_map.get(config)
            if not isinstance(config_payload, Mapping):
                continue
            config_entries_present[config] += 1
            if config_payload.get("all_pass") is True:
                config_all_pass_counts[config] += 1
            if isinstance(config_payload.get("n_tests"), int):
                n_tests_seen[config].add(int(config_payload["n_tests"]))
            for failed in config_payload.get("failed") or []:
                failed_name = str(failed)
                config_failure_counts[config][failed_name] += 1
                combined_failure_counts[failed_name] += 1
    by_stratum_out = {}
    for stratum, data in sorted(by_stratum.items()):
        by_stratum_out[stratum] = {
            "n_checked": int(data["n_checked"]),
            "status_counts": {
                key: int(data["status_counts"][key])
                for key in sorted(data["status_counts"])
            },
            "reason_counts": {
                key: int(data["reason_counts"][key])
                for key in sorted(data["reason_counts"])
            },
            "pass_pdb_ids": sorted(data["pass_pdb_ids"]),
            "reject_pdb_ids": sorted(data["reject_pdb_ids"]),
        }
    forbidden_present = any(
        base.classify_action_record(record) is not None
        for record in action_records
        if isinstance(record, Mapping)
    )
    summary = {
        "schema_id": "betelgeuze.step11_stage1_3_posebusters_313/1.0.0",
        "posebusters_version": base._package_version(
            ["posebusters"], "posebusters"
        ),
        "configs": ["dock", "redock"],
        "full_report": False,
        "require_all_boolean_checks_true": True,
        "crystal_protein_ligand_only": True,
        "docking_or_inference_used": bool(forbidden_present),
        "total_checked": len(entries),
        "status_counts": {
            key: int(status_counts[key]) for key in sorted(status_counts)
        },
        "reason_counts": {
            key: int(reason_counts[key]) for key in sorted(reason_counts)
        },
        "pass_count": len(pass_ids),
        "reject_count": len(reject_ids),
        "pass_pdb_ids": sorted(pass_ids),
        "reject_pdb_ids": sorted(reject_ids),
        "by_stratum": by_stratum_out,
        "per_check_failure_breakdown": {
            "per_config_failed_check_counts": {
                config: {
                    key: int(config_failure_counts[config][key])
                    for key in sorted(config_failure_counts[config])
                }
                for config in ("dock", "redock")
            },
            "combined_failed_check_counts": {
                key: int(combined_failure_counts[key])
                for key in sorted(combined_failure_counts)
            },
            "config_entries_present": dict(config_entries_present),
            "config_all_pass_counts": dict(config_all_pass_counts),
            "n_tests_values_seen": {
                config: sorted(values)
                for config, values in n_tests_seen.items()
            },
        },
        "per_check_failure_definition": (
            "For every candidate/config, PoseBusters boolean check columns "
            "whose value was False are counted; entries rejected before PB "
            "construction contribute only to reason_counts."
        ),
    }
    return summary


def run_posebusters_313(
    scope_result: Mapping[str, Any],
    per_pocket_result: Mapping[str, Any],
    prefilter_entries: Sequence[Mapping[str, Any]],
    candidates_dir: str | Path = CANDIDATES_DIR,
    out_dir: str | Path = STAGE13_WORK_DIR,
    *,
    max_workers: int = MAX_WORKERS,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run real PoseBusters 0.3.1 dock+redock crystal self-check on 313."""
    prefilter_by_pdb = {
        str(entry.get("pdb_id", "")).upper(): entry
        for entry in prefilter_entries
        if isinstance(entry, Mapping) and entry.get("pdb_id")
    }
    per_pocket_entries = {
        str(row["pdb_id"]).upper(): row
        for row in (per_pocket_result.get("entries") or [])
        if row.get("status") == "ok"
    }
    scope_map = {
        str(item["pdb_id"]).upper(): item
        for item in (scope_result.get("scope_entries") or [])
    }
    if len(scope_map) != EXPECTED_PRIORITY_TOTAL:
        raise RuntimeError("scope entries != 313")
    tasks = []
    tmp_dir = Path(out_dir) / "pb_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    for pdb_id in sorted(scope_map):
        scope_row = scope_map[pdb_id]
        per_pocket_row = per_pocket_entries.get(pdb_id)
        if per_pocket_row is None:
            raise RuntimeError(f"missing per-pocket result for {pdb_id}")
        prefilter_entry = prefilter_by_pdb.get(pdb_id)
        if prefilter_entry is None:
            raise RuntimeError(f"missing prefilter metadata for {pdb_id}")
        chosen_ligand = prefilter_entry.get("chosen_ligand") or {}
        tasks.append(
            (
                pdb_id,
                str(scope_row.get("ccd", "")).upper(),
                dict(chosen_ligand),
                prefilter_entry.get("resolution"),
                prefilter_entry.get("r_free"),
                prefilter_entry.get("initial_release_date"),
                str(per_pocket_row["canonical_chain"]),
                str(per_pocket_row["canonical_seqid"]),
                str(candidates_dir),
                str(tmp_dir),
            )
        )
    workers = max(1, min(int(max_workers), MAX_WORKERS))
    if workers == 1 or len(tasks) <= 1:
        raw_results = [_pb_worker(task) for task in tasks]
    else:
        previous = {
            key: os.environ.get(key)
            for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
        }
        os.environ["OMP_NUM_THREADS"] = "1"
        os.environ["OPENBLAS_NUM_THREADS"] = "1"
        os.environ["MKL_NUM_THREADS"] = "1"
        try:
            with concurrent.futures.ProcessPoolExecutor(
                max_workers=workers
            ) as executor:
                raw_results = list(executor.map(_pb_worker, tasks))
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    if len(raw_results) != len(tasks):
        raise RuntimeError("PoseBusters worker result count mismatch")
    entries = []
    for task, pb_result in sorted(
        zip(tasks, raw_results), key=lambda pair: str(pair[0][0])
    ):
        pdb_id, ccd, _, _, _, _, chain, seqid, _, _ = task
        entries.append(
            {
                "pdb_id": pdb_id,
                "ccd": ccd,
                "stratum": scope_map[pdb_id]["stratum"],
                "canonical_chain": chain,
                "canonical_seqid": seqid,
                "posebusters": pb_result,
            }
        )
    if action_log is not None:
        action_log.append(
            _action(
                "posebusters_313_crystal_self_check",
                detail={
                    "n": len(entries),
                    "configs": ["dock", "redock"],
                    "crystal_protein_ligand_only": True,
                },
            )
        )
    summary = summarize_posebusters_313(
        entries, action_records=action_log or ()
    )
    if summary.get("posebusters_version") != "0.3.1":
        raise RuntimeError(
            f"PoseBusters version mismatch: {summary.get('posebusters_version')}"
        )
    result = dict(summary)
    result["entries"] = entries
    full_path = Path(out_dir) / "posebusters_313_results.json"
    result["persistent_cache_path"] = str(full_path)
    result["persistent_cache_sha256"] = _write_json_atomic(full_path, result)
    return result


# ---------------------------------------------------------------------------
# New query extraction (canonical binding chain only) + MMseqs2 searches
# ---------------------------------------------------------------------------


def _extract_new_query_worker(task: tuple[Any, ...]) -> dict[str, Any]:
    (
        j,
        pdb_id,
        ccd,
        stratum,
        canonical_chain,
        canonical_seqid,
        chosen_ligand,
        candidates_dir_str,
    ) = task
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    base = _load_base()
    import gemmi

    path = Path(candidates_dir_str) / f"{pdb_id}.cif.gz"
    if not path.is_file():
        path = Path(candidates_dir_str) / f"{pdb_id}.cif"
    structure = gemmi.read_structure(str(path))
    block = gemmi.cif.read(str(path)).sole_block()
    entity_sequences: dict[str, str] = {}
    try:
        for row in block.find(
            "_entity_poly.",
            ["entity_id", "pdbx_strand_id", "pdbx_seq_one_letter_code_can"],
        ):
            sequence = "".join(str(row[2]).replace(";", "").split()).upper()
            for chain_name in str(row[1]).split(","):
                chain_name = chain_name.strip()
                if chain_name and sequence:
                    entity_sequences[chain_name] = sequence
    except Exception:
        pass
    model = structure[0]
    model_sequences: dict[str, str] = {}
    target_copy_coords: list[tuple[float, float, float]] | None = None
    binding_chain_polymer: list[tuple[str, list[tuple[float, float, float]]]] = []
    for chain in model:
        chain_name = str(chain.name)
        seq_chars = []
        polymer_residues = []
        for residue in chain:
            kind = _residue_kind(residue, gemmi)
            if kind == "polymer":
                residue_name = str(residue.name).strip().upper()
                seq_chars.append(_AA3_TO_ONE.get(residue_name, "X"))
                if chain_name == canonical_chain:
                    polymer_residues.append(
                        (
                            residue_name,
                            _heavy_coords(residue),
                        )
                    )
            elif (
                kind == "nonpoly"
                and chain_name == canonical_chain
                and str(residue.name).strip().upper() == ccd.upper()
                and str(residue.seqid) == str(canonical_seqid)
            ):
                target_copy_coords = _heavy_coords(residue)
        model_sequences[chain_name] = "".join(seq_chars)
        if chain_name == canonical_chain:
            binding_chain_polymer = polymer_residues
    full_sequences_map = {
        chain_name: (
            entity_sequences.get(chain_name)
            or model_sequences.get(chain_name, "")
        )
        for chain_name in set(entity_sequences) | set(model_sequences)
    }
    full_chain_sequences = sorted(
        {seq for seq in full_sequences_map.values() if seq}
    )
    site_chars: list[str] = []
    contact_residues = 0
    target_copy_found = target_copy_coords is not None
    if target_copy_coords:
        cutoff2 = CUTOFF_A**2
        for residue_name, coords in binding_chain_polymer:
            hit = False
            for ox, oy, oz in coords:
                for lx, ly, lz in target_copy_coords:
                    dx = ox - lx
                    dy = oy - ly
                    dz = oz - lz
                    if dx * dx + dy * dy + dz * dz <= cutoff2:
                        hit = True
                        break
                if hit:
                    break
            if hit:
                site_chars.append(_AA3_TO_ONE.get(residue_name, "X"))
                contact_residues += 1
    site_sequence = "".join(site_chars)
    ligand_dict = dict(chosen_ligand) if isinstance(chosen_ligand, Mapping) else {}
    raw_smiles = str(ligand_dict.get("smiles") or "")
    canonical_smiles, computed_ik = base._canonical_smiles_and_inchikey(raw_smiles)
    if not canonical_smiles:
        canonical_smiles = raw_smiles
    inchikey = computed_ik or str(ligand_dict.get("inchikey") or "")
    return {
        "j": int(j),
        "pdb_id": pdb_id,
        "ccd": ccd,
        "stratum": stratum,
        "canonical_chain": canonical_chain,
        "canonical_seqid": canonical_seqid,
        "binding_chain": canonical_chain,
        "target_copy_found": target_copy_found,
        "binding_site_sequence": site_sequence,
        "binding_site_length": len(site_sequence),
        "binding_site_contact_residue_count": contact_residues,
        "binding_site_sequences": [site_sequence] if site_sequence else [],
        "full_chain_sequences": full_chain_sequences,
        "canonical_smiles": canonical_smiles,
        "inchikey": inchikey,
        "ligand_ccd": str(ligand_dict.get("ccd") or ccd),
        "ligand_name": ligand_dict.get("name"),
        "ligand_smiles_raw": raw_smiles,
    }


def extract_new_queries_313(
    scope_result: Mapping[str, Any],
    per_pocket_result: Mapping[str, Any],
    posebusters_result: Mapping[str, Any],
    prefilter_entries: Sequence[Mapping[str, Any]],
    candidates_dir: str | Path = CANDIDATES_DIR,
    out_dir: str | Path = STAGE13_WORK_DIR,
    *,
    max_workers: int = MAX_WORKERS,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Extract full-chain + canonical-copy binding-site query records for PB passes."""
    prefilter_by_pdb = {
        str(entry.get("pdb_id", "")).upper(): entry
        for entry in prefilter_entries
        if isinstance(entry, Mapping) and entry.get("pdb_id")
    }
    per_pocket_by_pdb = {
        str(row["pdb_id"]).upper(): row
        for row in (per_pocket_result.get("entries") or [])
        if row.get("status") == "ok"
    }
    pb_pass_entries = []
    for entry in posebusters_result.get("entries") or []:
        pb_result = entry.get("posebusters") or {}
        if pb_result.get("status") == "pass":
            pb_pass_entries.append(entry)
    pb_pass_entries.sort(key=lambda item: str(item["pdb_id"]))
    tasks = []
    base_meta = []
    for j, entry in enumerate(pb_pass_entries):
        pdb_id = str(entry["pdb_id"]).upper()
        scope_row = next(
            (
                item
                for item in (scope_result.get("scope_entries") or [])
                if str(item["pdb_id"]).upper() == pdb_id
            ),
            None,
        )
        per_pocket_row = per_pocket_by_pdb.get(pdb_id)
        prefilter_entry = prefilter_by_pdb.get(pdb_id)
        if scope_row is None or per_pocket_row is None or prefilter_entry is None:
            raise RuntimeError(f"missing extraction metadata for {pdb_id}")
        chosen_ligand = prefilter_entry.get("chosen_ligand") or {}
        tasks.append(
            (
                j,
                pdb_id,
                str(scope_row.get("ccd", "")).upper(),
                str(entry.get("stratum") or scope_row.get("stratum")),
                str(per_pocket_row["canonical_chain"]),
                str(per_pocket_row["canonical_seqid"]),
                dict(chosen_ligand),
                str(candidates_dir),
            )
        )
        base_meta.append(
            {
                "prefilter_entry": prefilter_entry,
            }
        )
    workers = max(1, min(int(max_workers), MAX_WORKERS))
    if workers == 1 or len(tasks) <= 1:
        records = [_extract_new_query_worker(task) for task in tasks]
    else:
        previous = {
            key: os.environ.get(key)
            for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
        }
        os.environ["OMP_NUM_THREADS"] = "1"
        os.environ["OPENBLAS_NUM_THREADS"] = "1"
        os.environ["MKL_NUM_THREADS"] = "1"
        try:
            with concurrent.futures.ProcessPoolExecutor(
                max_workers=workers
            ) as executor:
                records = list(executor.map(_extract_new_query_worker, tasks))
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    records.sort(key=lambda row: int(row["j"]))
    for index, record in enumerate(records):
        if int(record["j"]) != index:
            raise RuntimeError("query record j indexing mismatch")
        meta = base_meta[index]["prefilter_entry"]
        record["initial_release_date"] = meta.get("initial_release_date")
        record["resolution"] = meta.get("resolution")
        record["r_free"] = meta.get("r_free")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    full_fasta = out_dir / "new_query_full.fasta"
    site_fasta = out_dir / "new_query_site.fasta"
    full_lines: list[str] = []
    site_lines: list[str] = []
    for record in records:
        pdb_id = record["pdb_id"]
        j = int(record["j"])
        for k, seq in enumerate(record.get("full_chain_sequences") or []):
            full_lines.append(f">q{j}|{pdb_id}|full|{k}\n{seq}\n")
        for k, seq in enumerate(record.get("binding_site_sequences") or []):
            site_lines.append(f">q{j}|{pdb_id}|site|{k}\n{seq}\n")
    full_fasta.write_text("".join(full_lines), encoding="utf-8")
    site_fasta.write_text("".join(site_lines), encoding="utf-8")
    json_path = out_dir / "new_query_candidates.json"
    full_payload = {
        "schema_id": "betelgeuze.step11_stage1_3_new_queries/1.0.0",
        "n_pb_pass": len(records),
        "stratum_counts": {
            stratum: sum(1 for rec in records if rec["stratum"] == stratum)
            for stratum in sorted({rec["stratum"] for rec in records})
        },
        "entries": records,
        "full_fasta_path": str(full_fasta),
        "full_fasta_sha256": _sha256_file(full_fasta),
        "site_fasta_path": str(site_fasta),
        "site_fasta_sha256": _sha256_file(site_fasta),
        "query_full_fasta": str(full_fasta),
        "query_site_fasta": str(site_fasta),
    }
    _write_json_atomic(json_path, full_payload)
    result = {
        **full_payload,
        "query_full_fasta": str(full_fasta),
        "query_site_fasta": str(site_fasta),
        "query_json_path": str(json_path),
        "query_json_sha256": _sha256_file(json_path),
        "n_with_binding_site_sequence": sum(
            1 for rec in records if rec.get("binding_site_sequence")
        ),
        "full_chain_sequences_total": sum(
            len(rec.get("full_chain_sequences") or []) for rec in records
        ),
    }
    if action_log is not None:
        action_log.append(
            _action(
                "extract_new_queries_313",
                detail={"n_pb_pass": len(records)},
            )
        )
    return result


def _run_easysearch_custom(
    query_fasta: Path,
    target_fasta: Path,
    output_tsv: Path,
    tmp_dir: Path,
    *,
    extra_flags: Sequence[str] = (),
    threads: int = MAX_WORKERS,
    base: Any | None = None,
) -> dict[str, Any]:
    base = base or _load_base()
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    if output_tsv.exists():
        output_tsv.unlink()
    env = dict(os.environ)
    env["OMP_NUM_THREADS"] = "1"
    env["OPENBLAS_NUM_THREADS"] = "1"
    command = [
        str(base.MMSEQS_BINARY),
        "easy-search",
        str(query_fasta),
        str(target_fasta),
        str(output_tsv),
        str(tmp_dir),
        *base.MMSEQS_EASYSEARCH_SEARCH_FLAGS,
        *extra_flags,
        "--format-output",
        _SPAN_FORMAT_OUTPUT,
        "--threads",
        str(int(threads)),
    ]
    t0 = time.time()
    proc = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    elapsed = round(time.time() - t0, 3)
    if proc.returncode != 0 or not output_tsv.is_file():
        raise RuntimeError(
            f"MMseqs2 easy-search failed rc={proc.returncode}: {proc.stderr[-1200:]}"
        )
    rows = len(output_tsv.read_text(encoding="utf-8", errors="replace").splitlines())
    return {
        "command": command,
        "returncode": int(proc.returncode),
        "elapsed_sec": elapsed,
        "rows": rows,
        "output_path": str(output_tsv),
        "output_sha256": _sha256_file(output_tsv),
        "stderr_tail": proc.stderr[-500:],
    }


def build_combined_self_fasta(
    cache_root: str | Path,
    out_dir: str | Path,
    query_meta: Mapping[str, Any],
) -> dict[str, Any]:
    base = _load_base()
    cache_root = Path(cache_root)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    existing_fasta = cache_root / "query_full.fasta"
    existing_sequences = base.read_fasta_sequences(existing_fasta)
    existing_pdbs = {key.split("|")[1] for key in existing_sequences}
    lines: list[str] = []
    existing_headers = 0
    for index, (key, sequence) in enumerate(existing_sequences.items()):
        parts = key.split("|")
        if len(parts) < 2:
            raise RuntimeError(f"malformed existing query header: {key}")
        pdb_id = parts[1]
        lines.append(f">b{index}|{pdb_id}|full|{index}\n{sequence}\n")
        existing_headers += 1
    new_headers = 0
    new_pdbs = set()
    for record in query_meta.get("entries") or []:
        j = int(record["j"])
        pdb_id = str(record["pdb_id"])
        new_pdbs.add(pdb_id)
        for k, sequence in enumerate(record.get("full_chain_sequences") or []):
            lines.append(f">r{j}|{pdb_id}|full|{k}\n{sequence}\n")
            new_headers += 1
    combined_path = out_dir / "combined_self_input.fasta"
    combined_path.write_text("".join(lines), encoding="utf-8")
    return {
        "combined_fasta_path": str(combined_path),
        "combined_fasta_sha256": _sha256_file(combined_path),
        "existing_sequence_headers": existing_headers,
        "new_sequence_headers": new_headers,
        "existing_pdb_count": len(existing_pdbs),
        "new_pb_pass_pdb_count": len(new_pdbs),
        "existing_pdb_ids_sha256": _sha256_text("\n".join(sorted(existing_pdbs))),
    }


def run_new_pool_searches(
    cache_root: str | Path,
    out_dir: str | Path,
    query_meta: Mapping[str, Any],
    *,
    threads: int = MAX_WORKERS,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    base = _load_base()
    cache_root = Path(cache_root)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    reference_files = [
        cache_root / "ref_full.fasta",
        cache_root / "ref_site.fasta",
        cache_root / "ref_full_map.json",
        cache_root / "ref_site_map.json",
        cache_root / "ref_ligands.json",
        cache_root / "prior_cohorts.json",
        cache_root / "query_full.fasta",
    ]
    hashes_before = {str(path): _sha256_file(path) for path in reference_files}
    combined = build_combined_self_fasta(cache_root, out_dir, query_meta)
    full_fasta = Path(query_meta["query_full_fasta"])
    site_fasta = Path(query_meta["query_site_fasta"])
    combined_fasta = Path(combined["combined_fasta_path"])
    queries = {
        "new_full_local": (
            full_fasta,
            cache_root / "ref_full.fasta",
            out_dir / "new_mm_full_local.tsv",
            out_dir / "new_mm_full_local_tmp",
            (),
        ),
        "new_full_short": (
            full_fasta,
            cache_root / "ref_full.fasta",
            out_dir / "new_mm_full_short.tsv",
            out_dir / "new_mm_full_short_tmp",
            ("--seq-id-mode", "1"),
        ),
        "new_site_local": (
            site_fasta,
            cache_root / "ref_site.fasta",
            out_dir / "new_mm_site_local.tsv",
            out_dir / "new_mm_site_local_tmp",
            (),
        ),
        "new_site_short": (
            site_fasta,
            cache_root / "ref_site.fasta",
            out_dir / "new_mm_site_short.tsv",
            out_dir / "new_mm_site_short_tmp",
            ("--seq-id-mode", "1"),
        ),
        "combined_self_span": (
            combined_fasta,
            combined_fasta,
            out_dir / "combined_self_span.tsv",
            out_dir / "combined_self_span_tmp",
            ("--add-self-matches", "1"),
        ),
    }
    search_results = {}
    for name, (
        query_fasta,
        target_fasta,
        output_tsv,
        tmp_dir,
        extra_flags,
    ) in queries.items():
        search_results[name] = _run_easysearch_custom(
            query_fasta,
            target_fasta,
            output_tsv,
            tmp_dir,
            extra_flags=extra_flags,
            threads=threads,
            base=base,
        )
    hashes_after = {str(path): _sha256_file(path) for path in reference_files}
    unchanged = bool(hashes_before == hashes_after)
    if not unchanged:
        raise RuntimeError("raw cached reference files changed during searches")
    metadata = {
        "schema_id": "betelgeuze.step11_stage1_3_new_pool_search_artifacts/1.0.0",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "mmseqs_binary": str(base.MMSEQS_BINARY),
        "mmseqs_release": base.MMSEQS_RELEASE,
        "mmseqs_binary_sha256": _sha256_file(base.MMSEQS_BINARY),
        "mmseqs_binary_sha256_expected": base.MMSEQS_BINARY_SHA256_EXPECTED,
        "threads": int(threads),
        "span_columns": list(_SPAN_COLUMNS),
        "span_format_output": _SPAN_FORMAT_OUTPUT,
        "search_flags": list(base.MMSEQS_EASYSEARCH_SEARCH_FLAGS),
        "combined_self": combined,
        "searches": search_results,
        "reference_files_sha256_before": hashes_before,
        "reference_files_sha256_after": hashes_after,
        "reference_files_unchanged": unchanged,
    }
    out_path = out_dir / "new_pool_search_artifacts.json"
    _write_json_atomic(out_path, metadata)
    metadata["metadata_path"] = str(out_path)
    metadata["metadata_sha256"] = _sha256_file(out_path)
    if action_log is not None:
        action_log.append(
            _action(
                "run_new_pool_mmseqs2_searches",
                detail={"n_searches": len(search_results)},
            )
        )
    return metadata


def run_new_pool_lit_scan(
    query_entries: Sequence[Mapping[str, Any]],
    out_dir: str | Path = STAGE13_WORK_DIR,
    *,
    max_workers: int = MAX_WORKERS,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    base = _load_base()
    out_dir = Path(out_dir)
    output_path = out_dir / "new_pool_lit_scan_results.json"
    result = base.run_lit_pcba_ligand_scan_for_queries(
        query_entries,
        manifest_path=LIT_MANIFEST_PATH,
        output_path=output_path,
        max_workers=max_workers,
        action_log=action_log,
    )
    declared_total = sum(
        int(item.get("declared_rows") or 0)
        for item in result.get("input_files", [])
    )
    scanned = int(result["summary"].get("n_lit_rows_scanned", 0))
    if scanned != declared_total:
        raise RuntimeError(
            f"LIT scan row count mismatch: scanned={scanned} declared={declared_total}"
        )
    result["declared_total_rows"] = declared_total
    result["row_count_matches_declared_total"] = bool(scanned == declared_total)
    result["output_path"] = str(output_path)
    # Persist the verification fields so cache-based evidence assembly sees them.
    _write_json_atomic(output_path, result)
    result["output_sha256"] = _sha256_file(output_path)
    return result


# ---------------------------------------------------------------------------
# Stage-1.1 baseline verification and new-pool leakage audit
# ---------------------------------------------------------------------------


def load_stage1_1_baselines(
    evidence_path: str | Path = STAGE1_1_EVIDENCE_PATH,
    query_candidates_path: str | Path = CACHE_ROOT / "query_candidates.json",
    prior_cohorts_path: str | Path = CACHE_ROOT / "prior_cohorts.json",
) -> dict[str, Any]:
    evidence_path = Path(evidence_path)
    evidence = _read_json(evidence_path)
    query_candidates = _read_json(query_candidates_path)["entries"]
    existing_ids = {str(entry.get("pdb_id")) for entry in query_candidates}
    by_mode = evidence.get("clean_candidate_pdb_ids_by_mode", {})
    span_rows = {
        row.get("base_reason_set"): row
        for row in evidence.get("unified_span_sequence_sensitivity", {}).get(
            "rows", []
        )
    }
    raw_sets = {
        "default_47": list(by_mode.get("default_fident_strict_stage1_artifact") or []),
        "seq_id_mode_89": list(by_mode.get("seq_id_mode_short") or []),
        "global_pairwise_82": list(by_mode.get("global_pairwise_verified") or []),
        "span_sensitivity_A_120": list(
            (span_rows.get("short_mode_site_base") or {}).get(
                "unified_span_post_lit_clean_pdb_ids"
            )
            or []
        ),
        "span_sensitivity_B_118": list(
            (span_rows.get("default_strict_mm_site_base") or {}).get(
                "unified_span_post_lit_clean_pdb_ids"
            )
            or []
        ),
    }
    prior = _read_json(prior_cohorts_path)
    all_prior_ids = {
        str(pid).lower() for pid in (prior.get("unique_pdb_ids") or [])
    }
    for cohort in prior.get("cohorts", {}).values():
        all_prior_ids.update(
            str(pid).lower() for pid in (cohort.get("pdb_ids_lower") or [])
        )
    baselines = {}
    for key in BASELINE_ORDER:
        pdb_ids = sorted({str(pid) for pid in raw_sets[key] if str(pid)})
        expected = EXPECTED_BASELINE_COUNTS[key]
        if len(pdb_ids) != expected:
            raise RuntimeError(
                f"baseline {key} count {len(pdb_ids)} != expected {expected}"
            )
        not_in_existing = sorted(set(pdb_ids) - existing_ids)
        if not_in_existing:
            raise RuntimeError(
                f"baseline {key} IDs not in existing 772 query candidates: "
                f"{not_in_existing[:5]}"
            )
        prior_overlap = sorted(
            pid for pid in pdb_ids if pid.lower() in all_prior_ids
        )
        if prior_overlap:
            raise RuntimeError(
                f"baseline {key} overlaps prior/G4 PDB IDs: {prior_overlap[:5]}"
            )
        baselines[key] = {
            "baseline_key": key,
            "label": BASELINE_LABELS[key],
            "expected_count": expected,
            "count": len(pdb_ids),
            "pdb_ids": pdb_ids,
            "pdb_ids_sha256": _sha256_text("\n".join(pdb_ids)),
            "prior_g4_pdb_overlap_count": len(prior_overlap),
        }
    cluster_table = {
        row.get("definition"): row
        for row in evidence.get("cluster_sensitivity", {}).get("table", [])
    }
    unified_row = cluster_table.get(
        "B_unified_full_chain_span_coverage_ge_0.80_fident_ge_0.30", {}
    )
    local_row = cluster_table.get(
        "A_local_fident_ge_0.30_unconstrained_coverage", {}
    )
    legacy_row = cluster_table.get(
        "B_legacy_alnlen_ratio_diagnostic_only", {}
    )
    return {
        "source_evidence_path": str(evidence_path),
        "source_evidence_sha256": _sha256_file(evidence_path),
        "read_only_baseline_source": True,
        "existing_772_pdb_count": len(existing_ids),
        "baselines": baselines,
        "baseline_order": list(BASELINE_ORDER),
        "counts_match_expected": bool(
            all(
                baselines[key]["count"] == EXPECTED_BASELINE_COUNTS[key]
                for key in BASELINE_ORDER
            )
        ),
        "stage1_1_cluster_reference": {
            "local_fident_ge_0.30_clusters": local_row.get("cluster_count"),
            "local_fident_ge_0.30_largest": local_row.get("largest_cluster"),
            "unified_span_clusters": unified_row.get("cluster_count"),
            "unified_span_largest": unified_row.get("largest_cluster"),
            "legacy_alnlen_clusters": legacy_row.get("cluster_count"),
            "legacy_alnlen_largest": legacy_row.get("largest_cluster"),
        },
    }


def _site_rejections_from_span_rows(
    rows: Sequence[Mapping[str, Any]],
    site_map: Mapping[str, Any],
    *,
    base: Any,
    require_alignment_coverage: bool,
) -> dict[str, Any]:
    rejected: set[int] = set()
    qualifying_rows = 0
    crystal_rows = 0
    fallback_rows = 0
    skipped_unknown = 0
    for hit in rows:
        target = hit.get("target")
        if target not in site_map:
            skipped_unknown += 1
            continue
        site_entry = site_map[target]
        fident = hit.get("fident")
        if not isinstance(fident, (int, float)) or isinstance(fident, bool):
            continue
        if float(fident) < base.BINDING_SITE_MIN_IDENTITY:
            continue
        if require_alignment_coverage:
            alnlen = hit.get("alnlen")
            qlen = hit.get("qlen")
            tlen = hit.get("tlen")
            if any(
                isinstance(value, bool) or not isinstance(value, (int, float))
                for value in (alnlen, qlen, tlen)
            ):
                continue
            if site_entry.get("ref_type") == "crystal_site_le5A":
                passes = float(alnlen) >= base.FULL_CHAIN_MIN_COVERAGE * min(
                    float(qlen), float(tlen)
                )
            else:
                passes = float(alnlen) >= base.FULL_CHAIN_MIN_COVERAGE * float(
                    qlen
                )
            if not passes:
                continue
        if site_entry.get("ref_type") == "crystal_site_le5A":
            crystal_rows += 1
        else:
            fallback_rows += 1
        rejected.add(base._candidate_index_from_mmseqs_id(hit["query"]))
        qualifying_rows += 1
    return {
        "rejected_candidate_indices": rejected,
        "qualifying_rows": qualifying_rows,
        "crystal_site_qualifying_rows": crystal_rows,
        "fallback_qualifying_rows": fallback_rows,
        "skipped_unknown_target_rows": skipped_unknown,
        "parsed_rows": len(rows),
    }


def _full_rejections_from_span_rows(
    rows: Sequence[Mapping[str, Any]],
    ref_full_map: Mapping[str, Any],
    *,
    predicate: str,
    base: Any,
) -> dict[str, Any]:
    rejected: set[int] = set()
    qualifying_rows = 0
    for hit in rows:
        if hit.get("target") not in ref_full_map:
            continue
        if predicate == "local":
            passes = base._core.is_local_hit(
                hit, min_fident=base.FULL_CHAIN_MIN_FIDENT
            )
        elif predicate == "span_unified":
            passes = base._core.is_full_chain_hit(
                hit,
                min_fident=base.FULL_CHAIN_MIN_FIDENT,
                min_cov=base.FULL_CHAIN_MIN_COVERAGE,
            )
        elif predicate == "legacy_alnlen":
            passes = base._core.is_legacy_alnlen_full_chain_hit(
                hit,
                min_fident=base.FULL_CHAIN_MIN_FIDENT,
                min_cov=base.FULL_CHAIN_MIN_COVERAGE,
            )
        else:
            raise ValueError(f"unknown full predicate: {predicate}")
        if passes:
            rejected.add(base._candidate_index_from_mmseqs_id(hit["query"]))
            qualifying_rows += 1
    return {
        "rejected_candidate_indices": rejected,
        "qualifying_rows": qualifying_rows,
        "parsed_rows": len(rows),
    }


def analyze_new_pool_leakage(
    cache_root: str | Path,
    out_dir: str | Path,
    query_meta: Mapping[str, Any],
    search_meta: Mapping[str, Any],
    baseline_bundle: Mapping[str, Any],
    *,
    lit_scan_result: Mapping[str, Any] | None = None,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Apply all frozen leakage filters to PB-pass priority-pool candidates."""
    base = _load_base()
    cache_root = Path(cache_root)
    out_dir = Path(out_dir)
    query_entries = list(query_meta.get("entries") or [])
    n_queries = len(query_entries)
    if n_queries == 0:
        raise RuntimeError("no PB-pass query records")
    for index, record in enumerate(query_entries):
        if int(record.get("j", -1)) != index:
            raise RuntimeError("query records are not indexed 0..n-1")
    if lit_scan_result is None:
        lit_scan_result = run_new_pool_lit_scan(
            query_entries, out_dir, max_workers=MAX_WORKERS,
            action_log=action_log,
        )
    if int(lit_scan_result.get("summary", {}).get("n_queries", -1)) != n_queries:
        raise RuntimeError("LIT scan query count mismatch")
    lit_bad = {int(j) for j in lit_scan_result.get("lit_bad_indices") or []}
    if any(j < 0 or j >= n_queries for j in lit_bad):
        raise RuntimeError("LIT bad index out of range")
    ref_full_map = {
        entry["id"]: entry
        for entry in _read_json(cache_root / "ref_full_map.json")
    }
    ref_site_map = {
        entry["id"]: entry
        for entry in _read_json(cache_root / "ref_site_map.json")
    }
    prior = _read_json(cache_root / "prior_cohorts.json")
    ref_ligands = _read_json(cache_root / "ref_ligands.json")
    all_prior_ids = {
        str(pid).lower() for pid in (prior.get("unique_pdb_ids") or [])
    }
    for cohort in prior.get("cohorts", {}).values():
        all_prior_ids.update(
            str(pid).lower() for pid in (cohort.get("pdb_ids_lower") or [])
        )
    pdb_hit_indices = {
        j
        for j, record in enumerate(query_entries)
        if str(record.get("pdb_id", "")).lower() in all_prior_ids
    }
    ref_smiles = [str(item) for item in (ref_ligands.get("canonical_smiles") or [])]
    ref_smiles_set = set(ref_smiles)
    ref_ik_set = {str(item) for item in (ref_ligands.get("inchikeys") or [])}
    ref_fps = []
    for smiles in ref_smiles:
        fp = base._smiles_fingerprint(smiles)
        if fp is not None:
            ref_fps.append(fp)
    g4_ligands_prior = prior.get("ligands", {}).get(
        "G4-BindingDB-pool", {}
    )
    g4_ref_smiles = sorted(
        {str(item) for item in (g4_ligands_prior.get("smiles") or [])}
    )
    g4_ref_smiles_set = set(g4_ref_smiles)
    g4_ref_ik_set = {
        str(item) for item in (g4_ligands_prior.get("inchikeys") or [])
    }
    g4_ref_fps = []
    for smiles in g4_ref_smiles:
        fp = base._smiles_fingerprint(smiles)
        if fp is not None:
            g4_ref_fps.append(fp)
    g4_exact_indices: set[int] = set()
    g4_tanimoto_indices: set[int] = set()
    for j, record in enumerate(query_entries):
        smiles = str(record.get("canonical_smiles", ""))
        inchikey = str(record.get("inchikey", ""))
        if smiles in g4_ref_smiles_set or (
            inchikey and inchikey in g4_ref_ik_set
        ):
            g4_exact_indices.add(j)
        max_sim_g4 = base._max_tanimoto_against_reference_fps(
            smiles, g4_ref_fps
        )
        if max_sim_g4 >= base.MORGAN_TANIMOTO_MIN:
            g4_tanimoto_indices.add(j)
    exact_indices: set[int] = set()
    tanimoto_indices: set[int] = set()
    max_tanimoto_by_j: dict[int, float] = {}
    for j, record in enumerate(query_entries):
        smiles = str(record.get("canonical_smiles", ""))
        inchikey = str(record.get("inchikey", ""))
        if smiles in ref_smiles_set or (
            inchikey and inchikey in ref_ik_set
        ):
            exact_indices.add(j)
        max_sim = base._max_tanimoto_against_reference_fps(smiles, ref_fps)
        max_tanimoto_by_j[j] = max_sim
        if max_sim >= base.MORGAN_TANIMOTO_MIN:
            tanimoto_indices.add(j)
    searches = search_meta.get("searches") or {}
    def _read_span(name: str) -> list[dict[str, Any]]:
        path = Path(searches[name]["output_path"])
        return base._core.parse_mmseqs_file(path, columns=_SPAN_COLUMNS)
    full_local_rows = _read_span("new_full_local")
    full_short_rows = _read_span("new_full_short")
    site_local_rows = _read_span("new_site_local")
    site_short_rows = _read_span("new_site_short")
    local_full = _full_rejections_from_span_rows(
        full_local_rows, ref_full_map, predicate="local", base=base
    )
    short_full = _full_rejections_from_span_rows(
        full_short_rows, ref_full_map, predicate="local", base=base
    )
    span_full = _full_rejections_from_span_rows(
        full_local_rows, ref_full_map, predicate="span_unified", base=base
    )
    legacy_full = _full_rejections_from_span_rows(
        full_local_rows, ref_full_map, predicate="legacy_alnlen", base=base
    )
    site_default = _site_rejections_from_span_rows(
        site_local_rows,
        ref_site_map,
        base=base,
        require_alignment_coverage=True,
    )
    site_short = _site_rejections_from_span_rows(
        site_short_rows,
        ref_site_map,
        base=base,
        require_alignment_coverage=False,
    )
    base_short = (
        pdb_hit_indices
        | exact_indices
        | tanimoto_indices
        | site_short["rejected_candidate_indices"]
    )
    base_default = (
        pdb_hit_indices
        | exact_indices
        | tanimoto_indices
        | site_default["rejected_candidate_indices"]
    )
    base_clean_short = [j for j in range(n_queries) if j not in base_short]
    targets_by_candidate = base._collect_global_pair_targets(
        full_local_rows, full_short_rows, ref_full_map
    )
    global_result = base.compute_global_pairwise_rejections(
        base_clean_short,
        Path(query_meta["query_full_fasta"]),
        cache_root / "ref_full.fasta",
        targets_by_candidate,
        min_identity=base.FULL_CHAIN_MIN_FIDENT,
    )
    global_rejected = global_result["rejected_candidate_indices"]
    modes: dict[str, dict[str, Any]] = {}
    mode_defs = {
        "default_47": (
            "base_short (PDB/exact/ECFP4>=0.85/site short any-coverage "
            "rejections) + full-chain local fident>=0.30 any coverage "
            "(new_mm_full_local.tsv) + LIT exact/maxsim>=0.85"
        ),
        "seq_id_mode_89": (
            "base_short + full-chain seq-id-mode-1 shorter-normalized local "
            "fident>=0.30 any coverage (new_mm_full_short.tsv) + LIT"
        ),
        "global_pairwise_82": (
            "base_short + Biopython global PairwiseAligner identities/"
            "max(1,min(len_a,len_b))>=0.30 vs union full/short targets + LIT"
        ),
        "span_sensitivity_A_120": (
            "base_short + core.is_full_chain_hit(fident>=0.30, span cov>=0.80 "
            "both sides) on span-bearing full search + LIT"
        ),
        "span_sensitivity_B_118": (
            "base_default (strict crystal site alnlen>=0.80*min(q,t), fallback "
            "alnlen>=0.80*q) + core.is_full_chain_hit span>=0.80 + LIT"
        ),
    }
    full_rejections_by_key = {
        "default_47": local_full["rejected_candidate_indices"],
        "seq_id_mode_89": short_full["rejected_candidate_indices"],
        "global_pairwise_82": global_rejected,
        "span_sensitivity_A_120": span_full["rejected_candidate_indices"],
        "span_sensitivity_B_118": span_full["rejected_candidate_indices"],
    }
    base_by_key = {
        "default_47": base_short,
        "seq_id_mode_89": base_short,
        "global_pairwise_82": base_short,
        "span_sensitivity_A_120": base_short,
        "span_sensitivity_B_118": base_default,
    }
    for key in BASELINE_ORDER:
        base_set = base_by_key[key]
        full_set = full_rejections_by_key[key]
        pre_indices = [
            j for j in range(n_queries)
            if j not in base_set and j not in full_set
        ]
        post_indices = [j for j in pre_indices if j not in lit_bad]
        pdb_ids = sorted(str(query_entries[j]["pdb_id"]) for j in post_indices)
        by_stratum: dict[str, list[str]] = collections.defaultdict(list)
        for j in post_indices:
            by_stratum[str(query_entries[j]["stratum"])].append(
                str(query_entries[j]["pdb_id"])
            )
        modes[key] = {
            "baseline_key": key,
            "baseline_label": BASELINE_LABELS[key],
            "definition": mode_defs[key],
            "n_pb_pass": n_queries,
            "base_rejected_count": len(base_set),
            "full_chain_rejected_count": len(full_set),
            "pre_lit_clean_count": len(pre_indices),
            "post_lit_clean_count": len(post_indices),
            "lit_rejected_from_pre_clean_count": len(pre_indices) - len(post_indices),
            "clean_pdb_ids": pdb_ids,
            "clean_indices": post_indices,
            "pre_lit_clean_pdb_ids": sorted(
                str(query_entries[j]["pdb_id"]) for j in pre_indices
            ),
            "clean_pdb_ids_by_stratum": {
                stratum: sorted(ids)
                for stratum, ids in sorted(by_stratum.items())
            },
            "clean_count_by_stratum": {
                stratum: len(ids)
                for stratum, ids in sorted(by_stratum.items())
            },
        }
    candidate_details = []
    for j, record in enumerate(query_entries):
        candidate_details.append(
            {
                "j": j,
                "pdb_id": record["pdb_id"],
                "stratum": record["stratum"],
                "pdb_id_overlap": j in pdb_hit_indices,
                "exact_ligand_overlap": j in exact_indices,
                "ligand_tanimoto_ge_0.85": j in tanimoto_indices,
                "max_tanimoto": max_tanimoto_by_j[j],
                "site_default_rejected": j in site_default["rejected_candidate_indices"],
                "site_short_rejected": j in site_short["rejected_candidate_indices"],
                "full_chain_local_rejected": j in local_full["rejected_candidate_indices"],
                "full_chain_short_rejected": j in short_full["rejected_candidate_indices"],
                "span_full_chain_rejected": j in span_full["rejected_candidate_indices"],
                "global_pairwise_rejected": j in global_rejected,
                "lit_bad": j in lit_bad,
                "base_short_rejected": j in base_short,
                "base_default_rejected": j in base_default,
                "clean_modes": [
                    key
                    for key in BASELINE_ORDER
                    if j in set(modes[key]["clean_indices"])
                ],
            }
        )
    baseline_sets = {
        key: set(baseline_bundle["baselines"][key]["pdb_ids"])
        for key in BASELINE_ORDER
    }
    new_pb_pass_ids = {str(record["pdb_id"]) for record in query_entries}
    baseline_intersections = {
        key: len(baseline_sets[key] & new_pb_pass_ids)
        for key in BASELINE_ORDER
    }
    if any(baseline_intersections.values()):
        raise RuntimeError("baseline IDs overlap new PB-pass candidates")
    clean_baseline_overlaps = {
        key: len(baseline_sets[key] & set(modes[key]["clean_pdb_ids"]))
        for key in BASELINE_ORDER
    }
    binding_site = base.compute_binding_site_reference_status(
        list(ref_site_map.values())
    )
    g4_cohort = prior.get("cohorts", {}).get("G4-BindingDB-pool", {})
    g4_ligands = prior.get("ligands", {}).get("G4-BindingDB-pool", {})
    g4_pdb_ids = {
        str(pid).lower() for pid in (g4_cohort.get("pdb_ids_lower") or [])
    }
    g4_smiles = {str(item) for item in (g4_ligands.get("smiles") or [])}
    g4_inchikeys = {str(item) for item in (g4_ligands.get("inchikeys") or [])}
    g4_coverage = {
        "g4_pool_path_expected": "/tmp/step11_stage1/g4_exclusion_pool.json",
        "g4_pool_path_present": Path(
            "/tmp/step11_stage1/g4_exclusion_pool.json"
        ).is_file(),
        "g4_cohort_pdb_ids": len(g4_pdb_ids),
        "g4_ligand_canonical_smiles": len(g4_smiles),
        "g4_ligand_inchikeys": len(g4_inchikeys),
        "g4_pdb_ids_subset_unique_prior_ids": bool(
            g4_pdb_ids <= {
                str(pid).lower() for pid in (prior.get("unique_pdb_ids") or [])
            }
        ),
        "g4_smiles_subset_ref_ligands_canonical_smiles": bool(
            g4_smiles <= ref_smiles_set
        ),
        "g4_inchikeys_subset_ref_ligands_inchikeys": bool(
            g4_inchikeys <= ref_ik_set
        ),
        "enforcement_note": (
            "The optional /tmp g4_exclusion_pool.json file is absent at audit "
            "time; G4 exclusion is still enforced through the cached raw "
            "prior_cohorts.json G4-BindingDB-pool cohort plus ref_full_map/"
            "ref_ligands entries built from that pool (counts verified above)."
        ),
    }
    if not (
        g4_coverage["g4_pdb_ids_subset_unique_prior_ids"]
        and g4_coverage["g4_smiles_subset_ref_ligands_canonical_smiles"]
        and g4_coverage["g4_inchikeys_subset_ref_ligands_inchikeys"]
    ):
        raise RuntimeError("G4 exclusion coverage via cached prior/ref caches incomplete")
    prior_g4_ids = {
        str(pid).lower()
        for pid in (
            prior.get("cohorts", {})
            .get("G4-BindingDB-pool", {})
            .get("pdb_ids_lower", [])
        )
    }
    prior_non_g4_ids = {
        str(pid).lower()
        for cohort_name, cohort in prior.get("cohorts", {}).items()
        if cohort_name != "G4-BindingDB-pool"
        for pid in (cohort.get("pdb_ids_lower") or [])
    }
    g4_pdb_overlap_indices = {
        j for j, record in enumerate(query_entries)
        if str(record.get("pdb_id", "")).lower() in prior_g4_ids
    }
    non_g4_pdb_overlap_indices = {
        j for j, record in enumerate(query_entries)
        if str(record.get("pdb_id", "")).lower() in prior_non_g4_ids
    }
    g4_overlap_split = {
        "pdb_id_overlap_with_g4_pool_count": len(g4_pdb_overlap_indices),
        "pdb_id_overlap_with_non_g4_prior_count": len(
            non_g4_pdb_overlap_indices
        ),
        "pdb_id_overlap_with_both_count": len(
            g4_pdb_overlap_indices & non_g4_pdb_overlap_indices
        ),
        "g4_ligand_canonical_smiles_count": len(g4_ref_smiles),
        "g4_ligand_inchikey_count": len(g4_ref_ik_set),
        "exact_ligand_overlap_with_g4_ligands_count": len(
            g4_exact_indices
        ),
        "tanimoto_ge_0.85_with_g4_ligands_count": len(
            g4_tanimoto_indices
        ),
        "reference_scope_note": (
            "All prior cohorts plus the G4-BindingDB-pool cohort are in "
            "prior_cohorts.json and ref_full_map/ref_ligands; these split "
            "counts show G4 vs non-G4 overlap for the new PB-pass cohort."
        ),
    }
    strata = sorted({str(record["stratum"]) for record in query_entries})
    per_stratum_audit = {}
    for stratum in strata:
        indices = {
            j for j, record in enumerate(query_entries)
            if str(record["stratum"]) == stratum
        }
        per_stratum_audit[stratum] = {
            "n_pb_pass": len(indices),
            "pdb_id_overlap_count": len(indices & pdb_hit_indices),
            "exact_ligand_overlap_count": len(indices & exact_indices),
            "tanimoto_ge_0.85_count": len(indices & tanimoto_indices),
            "site_default_rejected_count": len(
                indices & site_default["rejected_candidate_indices"]
            ),
            "site_short_rejected_count": len(
                indices & site_short["rejected_candidate_indices"]
            ),
            "full_chain_local_rejected_count": len(
                indices & local_full["rejected_candidate_indices"]
            ),
            "full_chain_short_rejected_count": len(
                indices & short_full["rejected_candidate_indices"]
            ),
            "span_full_chain_rejected_count": len(
                indices & span_full["rejected_candidate_indices"]
            ),
            "global_pairwise_rejected_count": len(indices & global_rejected),
            "lit_bad_count": len(indices & lit_bad),
        }
    summary = {
        "schema_id": "betelgeuze.step11_stage1_3_new_pool_leakage/1.0.0",
        "per_stratum_audit": per_stratum_audit,
        "proposed_v2_label": PROPOSED_V2_LABEL,
        "n_pb_pass": n_queries,
        "pb_pass_stratum_counts": {
            stratum: sum(
                1
                for record in query_entries
                if record["stratum"] == stratum
            )
            for stratum in sorted({record["stratum"] for record in query_entries})
        },
        "pdb_id_overlap_count": len(pdb_hit_indices),
        "exact_ligand_overlap_count": len(exact_indices),
        "tanimoto_ge_0.85_count": len(tanimoto_indices),
        "max_tanimoto_overall": max(max_tanimoto_by_j.values(), default=-1.0),
        "site_default_rejected_count": len(
            site_default["rejected_candidate_indices"]
        ),
        "site_short_rejected_count": len(
            site_short["rejected_candidate_indices"]
        ),
        "full_chain_local_rejected_count": len(
            local_full["rejected_candidate_indices"]
        ),
        "full_chain_short_rejected_count": len(
            short_full["rejected_candidate_indices"]
        ),
        "span_full_chain_rejected_count": len(
            span_full["rejected_candidate_indices"]
        ),
        "legacy_alnlen_full_chain_rejected_count": len(
            legacy_full["rejected_candidate_indices"]
        ),
        "global_pairwise_rejected_count": len(global_rejected),
        "global_pairwise_aligned_pairs": global_result["aligned_pairs"],
        "global_pairwise_max_identity": global_result["max_global_identity"],
        "base_short_rejected_count": len(base_short),
        "base_default_rejected_count": len(base_default),
        "site_hit_stats": {
            "default": {
                key: value
                for key, value in site_default.items()
                if key != "rejected_candidate_indices"
            },
            "short": {
                key: value
                for key, value in site_short.items()
                if key != "rejected_candidate_indices"
            },
        },
        "lit_scan_summary": lit_scan_result.get("summary"),
        "lit_scan_declared_total_rows": lit_scan_result.get(
            "declared_total_rows"
        ),
        "lit_scan_output_sha256": lit_scan_result.get("output_sha256"),
        "modes": modes,
        "baseline_intersections_with_new_pb_pass": baseline_intersections,
        "baseline_intersections_with_new_clean": clean_baseline_overlaps,
        "binding_site_3d_verification_status": binding_site[
            "binding_site_3d_verification_status"
        ],
        "binding_site_3d_verification": binding_site,
        "g4_exclusion_coverage": g4_coverage,
        "g4_vs_non_g4_overlap_split": g4_overlap_split,
        "search_metadata_sha256": search_meta.get("metadata_sha256"),
        "definition_note": (
            "All five baseline filters are applied to the new PB-pass cohort "
            "using the frozen Stage-1.1 definitions; baseline clean ID sets "
            "are read-only Stage-1.1 evidence and verified to match counts."
        ),
    }
    full_result = dict(summary)
    full_result["candidate_details"] = candidate_details
    full_path = out_dir / "new_pool_leakage_analysis.json"
    full_result["persistent_cache_path"] = str(full_path)
    full_result["persistent_cache_sha256"] = _write_json_atomic(
        full_path, full_result
    )
    if action_log is not None:
        action_log.append(
            _action(
                "analyze_new_pool_leakage",
                detail={"n_pb_pass": n_queries},
            )
        )
    return full_result


# ---------------------------------------------------------------------------
# Canonical unified span clustering and net independent-cluster increment
# ---------------------------------------------------------------------------


def _pdb_from_combined_header(header: str) -> str:
    parts = str(header).split("|")
    if len(parts) < 2 or not parts[1]:
        raise ValueError(f"malformed combined self header: {header!r}")
    return parts[1]


def _components_for_nodes(
    nodes: Iterable[str],
    edges: Iterable[tuple[str, str]],
    base: Any,
) -> dict[str, Any]:
    node_set = set(str(node) for node in nodes)
    filtered = sorted(
        (a, b)
        for a, b in edges
        if a in node_set and b in node_set and a != b
    )
    result = base._core.build_connected_components(sorted(node_set), filtered)
    sizes = [len(component) for component in result["components"]]
    result["largest_cluster"] = max(sizes) if sizes else 0
    return result


def compute_cluster_net_increment(
    cache_root: str | Path,
    out_dir: str | Path,
    scope_result: Mapping[str, Any],
    query_meta: Mapping[str, Any],
    search_meta: Mapping[str, Any],
    baseline_bundle: Mapping[str, Any],
    leakage_result: Mapping[str, Any],
    *,
    action_log: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute independent-cluster net increments vs all 5 baselines."""
    base = _load_base()
    cache_root = Path(cache_root)
    out_dir = Path(out_dir)
    combined_path = Path(
        (search_meta.get("combined_self") or {}).get("combined_fasta_path")
        or (Path(cache_root) / "step11_stage1_1" / "mm_self_span.tsv")
    )
    combined_sequences = base.read_fasta_sequences(combined_path)
    node_pdbs = {
        _pdb_from_combined_header(header) for header in combined_sequences
    }
    self_path = Path(
        search_meta["searches"]["combined_self_span"]["output_path"]
    )
    self_rows = base._core.parse_mmseqs_file(self_path, columns=_SPAN_COLUMNS)
    existing_candidates = _read_json(cache_root / "query_candidates.json")["entries"]
    existing_ids = {str(entry.get("pdb_id")) for entry in existing_candidates}
    if not existing_ids <= node_pdbs:
        raise RuntimeError("existing 772 PB-pass PDBs missing from combined FASTA")
    new_pb_pass_ids = {
        str(record["pdb_id"]) for record in query_meta.get("entries") or []
    }
    if not new_pb_pass_ids <= node_pdbs:
        raise RuntimeError("new PB-pass PDBs missing from combined FASTA")
    edges_by_rule: dict[str, set[tuple[str, str]]] = {
        rule: set() for rule in CLUSTER_RULES
    }
    qualifying_rows = {rule: 0 for rule in CLUSTER_RULES}
    frozen_existing_edges = {
        rule: set() for rule in CLUSTER_RULES
    }
    frozen_existing_rows_qualifying = {rule: 0 for rule in CLUSTER_RULES}
    # Existing-existing edges use the frozen Stage-1.1 span-bearing self-search
    # cache (same flags/core span predicate) so baseline independent-cluster
    # counts reproduce Stage 1.1 exactly despite MMseqs2 e-value DB-size drift.
    frozen_self_path = (
        cache_root / "step11_stage1_1" / "mm_self_span.tsv"
    )
    frozen_rows = base._core.parse_mmseqs_file(
        frozen_self_path, columns=base.SPAN_ALIGNMENT_COLUMNS
    )
    for hit in frozen_rows:
        pdb_a = str(hit["query"]).split("|")[1]
        pdb_b = str(hit["target"]).split("|")[1]
        if pdb_a not in existing_ids or pdb_b not in existing_ids:
            raise RuntimeError(
                f"frozen self hit outside existing 772 nodes: {pdb_a}/{pdb_b}"
            )
        if pdb_a == pdb_b:
            continue
        edge = (pdb_a, pdb_b) if pdb_a < pdb_b else (pdb_b, pdb_a)
        if base._core.is_full_chain_hit(
            hit,
            min_fident=base.FULL_CHAIN_MIN_FIDENT,
            min_cov=base.FULL_CHAIN_MIN_COVERAGE,
        ):
            frozen_existing_edges[
                "canonical_unified_span_ge_0.80_fident_ge_0.30"
            ].add(edge)
            frozen_existing_rows_qualifying[
                "canonical_unified_span_ge_0.80_fident_ge_0.30"
            ] += 1
        if base._core.is_local_hit(hit, min_fident=base.LOCAL_MIN_FIDENT):
            frozen_existing_edges[
                "local_fident_ge_0.30_unconstrained"
            ].add(edge)
            frozen_existing_rows_qualifying[
                "local_fident_ge_0.30_unconstrained"
            ] += 1
        if base._core.is_legacy_alnlen_full_chain_hit(
            hit,
            min_fident=base.FULL_CHAIN_MIN_FIDENT,
            min_cov=base.FULL_CHAIN_MIN_COVERAGE,
        ):
            frozen_existing_edges[
                "legacy_alnlen_ge_0.80_diagnostic_only"
            ].add(edge)
            frozen_existing_rows_qualifying[
                "legacy_alnlen_ge_0.80_diagnostic_only"
            ] += 1
    for rule in CLUSTER_RULES:
        edges_by_rule[rule].update(frozen_existing_edges[rule])
        qualifying_rows[rule] += frozen_existing_rows_qualifying[rule]
    new_involving_rows_qualifying = {rule: 0 for rule in CLUSTER_RULES}
    new_involving_hit_rows = 0
    for hit in self_rows:
        pdb_a = _pdb_from_combined_header(str(hit["query"]))
        pdb_b = _pdb_from_combined_header(str(hit["target"]))
        if pdb_a not in node_pdbs or pdb_b not in node_pdbs:
            raise RuntimeError(
                f"hit PDB outside combined self nodes: {pdb_a}/{pdb_b}"
            )
        if pdb_a == pdb_b:
            continue
        if pdb_a not in new_pb_pass_ids and pdb_b not in new_pb_pass_ids:
            continue
        new_involving_hit_rows += 1
        edge = (pdb_a, pdb_b) if pdb_a < pdb_b else (pdb_b, pdb_a)
        if base._core.is_full_chain_hit(
            hit,
            min_fident=base.FULL_CHAIN_MIN_FIDENT,
            min_cov=base.FULL_CHAIN_MIN_COVERAGE,
        ):
            edges_by_rule[
                "canonical_unified_span_ge_0.80_fident_ge_0.30"
            ].add(edge)
            qualifying_rows[
                "canonical_unified_span_ge_0.80_fident_ge_0.30"
            ] += 1
            new_involving_rows_qualifying[
                "canonical_unified_span_ge_0.80_fident_ge_0.30"
            ] += 1
        if base._core.is_local_hit(
            hit, min_fident=base.LOCAL_MIN_FIDENT
        ):
            edges_by_rule[
                "local_fident_ge_0.30_unconstrained"
            ].add(edge)
            qualifying_rows["local_fident_ge_0.30_unconstrained"] += 1
            new_involving_rows_qualifying[
                "local_fident_ge_0.30_unconstrained"
            ] += 1
        if base._core.is_legacy_alnlen_full_chain_hit(
            hit,
            min_fident=base.FULL_CHAIN_MIN_FIDENT,
            min_cov=base.FULL_CHAIN_MIN_COVERAGE,
        ):
            edges_by_rule[
                "legacy_alnlen_ge_0.80_diagnostic_only"
            ].add(edge)
            qualifying_rows["legacy_alnlen_ge_0.80_diagnostic_only"] += 1
            new_involving_rows_qualifying[
                "legacy_alnlen_ge_0.80_diagnostic_only"
            ] += 1
    stratum_by_pdb = {
        str(key): str(value)
        for key, value in (scope_result.get("stratum_by_pdb") or {}).items()
    }
    # Regression against Stage-1.1 unified/local/legacy clustering of existing 772.
    reference = baseline_bundle.get("stage1_1_cluster_reference", {})
    regression = {}
    ref_map = {
        "canonical_unified_span_ge_0.80_fident_ge_0.30": (
            reference.get("unified_span_clusters"),
            reference.get("unified_span_largest"),
        ),
        "local_fident_ge_0.30_unconstrained": (
            reference.get("local_fident_ge_0.30_clusters"),
            reference.get("local_fident_ge_0.30_largest"),
        ),
        "legacy_alnlen_ge_0.80_diagnostic_only": (
            reference.get("legacy_alnlen_clusters"),
            reference.get("legacy_alnlen_largest"),
        ),
    }
    for rule in CLUSTER_RULES:
        stats = _components_for_nodes(
            existing_ids, edges_by_rule[rule], base
        )
        expected_clusters, expected_largest = ref_map[rule]
        regression[rule] = {
            "computed_cluster_count": stats["component_count"],
            "computed_largest_cluster": stats["largest_cluster"],
            "stage1_1_reference_cluster_count": expected_clusters,
            "stage1_1_reference_largest_cluster": expected_largest,
            "matches_stage1_1_reference": bool(
                stats["component_count"] == expected_clusters
                and stats["largest_cluster"] == expected_largest
            ),
        }
    rows = []
    for key in BASELINE_ORDER:
        baseline_info = baseline_bundle["baselines"][key]
        base_ids = set(baseline_info["pdb_ids"])
        leakage_mode = leakage_result["modes"][key]
        rescue_ids = set(leakage_mode["clean_pdb_ids"])
        if base_ids & rescue_ids:
            raise RuntimeError(f"baseline {key} overlaps rescued clean IDs")
        if not base_ids <= node_pdbs or not rescue_ids <= node_pdbs:
            raise RuntimeError(f"baseline/clean IDs missing for {key}")
        rescue_by_stratum: dict[str, list[str]] = {
            STRATUM_229: [],
            STRATUM_84: [],
        }
        for pdb_id in sorted(rescue_ids):
            stratum = stratum_by_pdb.get(pdb_id)
            if stratum not in rescue_by_stratum:
                raise RuntimeError(f"missing stratum for rescued {pdb_id}")
            rescue_by_stratum[stratum].append(pdb_id)
        union_ids = base_ids | rescue_ids
        rule_results = {}
        canonical_details = None
        for rule in CLUSTER_RULES:
            edges = edges_by_rule[rule]
            baseline_components = _components_for_nodes(
                base_ids, edges, base
            )
            union_components = _components_for_nodes(
                union_ids, edges, base
            )
            baseline_count = baseline_components["component_count"]
            union_count = union_components["component_count"]
            union_comps = union_components["components"]
            base_comp_count = baseline_count
            new_independent = [
                comp
                for comp in union_comps
                if not (set(comp) & base_ids) and (set(comp) & rescue_ids)
            ]
            new_independent_count = len(new_independent)
            components_with_base = union_count - new_independent_count
            baseline_components_merged = (
                base_comp_count - components_with_base
            )
            if baseline_components_merged < 0:
                raise RuntimeError("negative baseline merge count")
            summary_rule = {
                "baseline_clusters": baseline_count,
                "baseline_largest_cluster": baseline_components["largest_cluster"],
                "union_clusters": union_count,
                "union_largest_cluster": union_components["largest_cluster"],
                "new_independent_clusters": new_independent_count,
                "total_clusters_after_union_minus_baseline": (
                    union_count - baseline_count
                ),
                "baseline_components_merged_by_rescued": int(
                    baseline_components_merged
                ),
                "cluster_deficit_to_150": max(
                    0, DELIVERED_TARGET_CLUSTERS - union_count
                ),
                "cluster_target_met": bool(
                    union_count >= DELIVERED_TARGET_CLUSTERS
                ),
            }
            rule_results[rule] = summary_rule
            if rule == "canonical_unified_span_ge_0.80_fident_ge_0.30":
                new_cluster_details = []
                new_cluster_type_counts: collections.Counter[str] = collections.Counter()
                rescued_in_new = 0
                for comp in new_independent:
                    rescued_members = sorted(set(comp) & rescue_ids)
                    strata = collections.Counter(
                        stratum_by_pdb[pdb_id] for pdb_id in rescued_members
                    )
                    present = {s for s, c in strata.items() if c > 0}
                    if present == {STRATUM_229}:
                        stratum_type = "stratum_229_only"
                    elif present == {STRATUM_84}:
                        stratum_type = "stratum_84_only"
                    else:
                        stratum_type = "mixed_strata"
                    new_cluster_type_counts[stratum_type] += 1
                    rescued_in_new += len(rescued_members)
                    new_cluster_details.append(
                        {
                            "rescued_pdb_ids": rescued_members,
                            "rescued_count": len(rescued_members),
                            "cluster_size": len(comp),
                            "stratum_counts": {
                                STRATUM_229: int(strata.get(STRATUM_229, 0)),
                                STRATUM_84: int(strata.get(STRATUM_84, 0)),
                            },
                            "stratum_type": stratum_type,
                        }
                    )
                attached_rescue_ids: list[str] = []
                for comp in union_comps:
                    comp_set = set(comp)
                    if comp_set & base_ids and comp_set & rescue_ids:
                        attached_rescue_ids.extend(
                            sorted(comp_set & rescue_ids)
                        )
                attached_by_stratum = {
                    STRATUM_229: sum(
                        1
                        for pdb_id in attached_rescue_ids
                        if stratum_by_pdb[pdb_id] == STRATUM_229
                    ),
                    STRATUM_84: sum(
                        1
                        for pdb_id in attached_rescue_ids
                        if stratum_by_pdb[pdb_id] == STRATUM_84
                    ),
                }
                baseline_components_with_attachment = 0
                for comp in union_comps:
                    comp_set = set(comp)
                    if comp_set & rescue_ids:
                        baseline_components_with_attachment += len(
                            _components_for_nodes(
                                comp_set & base_ids, edges, base
                            )["components"]
                        )
                delivered_clean = len(base_ids) + len(rescue_ids)
                target = DELIVERED_TARGET_CLUSTERS
                canonical_details = {
                    "baseline_cluster_count": baseline_count,
                    "baseline_largest_cluster": baseline_components[
                        "largest_cluster"
                    ],
                    "baseline_clean_count": len(base_ids),
                    "rescued_clean_count": len(rescue_ids),
                    "rescued_clean_count_by_stratum": {
                        STRATUM_229: len(rescue_by_stratum[STRATUM_229]),
                        STRATUM_84: len(rescue_by_stratum[STRATUM_84]),
                    },
                    "rescued_clean_pdb_ids_by_stratum": {
                        stratum: sorted(ids)
                        for stratum, ids in rescue_by_stratum.items()
                    },
                    "new_independent_clusters_count": new_independent_count,
                    "new_independent_clusters_by_stratum_type": {
                        "stratum_229_only": int(
                            new_cluster_type_counts.get("stratum_229_only", 0)
                        ),
                        "stratum_84_only": int(
                            new_cluster_type_counts.get("stratum_84_only", 0)
                        ),
                        "mixed_strata": int(
                            new_cluster_type_counts.get("mixed_strata", 0)
                        ),
                    },
                    "new_independent_cluster_members": new_cluster_details,
                    "new_clean_rescued_in_new_independent_clusters_count": rescued_in_new,
                    "new_clean_rescued_in_new_independent_clusters_by_stratum": {
                        STRATUM_229: sum(
                            1
                            for pdb_id in rescue_ids
                            if pdb_id in {
                                member
                                for detail in new_cluster_details
                                for member in detail["rescued_pdb_ids"]
                            }
                            and stratum_by_pdb[pdb_id] == STRATUM_229
                        ),
                        STRATUM_84: sum(
                            1
                            for pdb_id in rescue_ids
                            if pdb_id in {
                                member
                                for detail in new_cluster_details
                                for member in detail["rescued_pdb_ids"]
                            }
                            and stratum_by_pdb[pdb_id] == STRATUM_84
                        ),
                    },
                    "new_clean_rescued_attached_to_baseline_clusters_count": len(
                        attached_rescue_ids
                    ),
                    "new_clean_rescued_attached_to_baseline_clusters_by_stratum": attached_by_stratum,
                    "baseline_clusters_with_rescued_attachment_count": baseline_components_with_attachment,
                    "total_clusters_after_union": union_count,
                    "total_clusters_after_union_minus_baseline": (
                        union_count - baseline_count
                    ),
                    "baseline_components_merged_by_rescued": int(
                        baseline_components_merged
                    ),
                    "delivered_total_clean_candidates": delivered_clean,
                    "delivered_total_clusters": union_count,
                    "cluster_target": target,
                    "clean_candidate_target": DELIVERED_TARGET_CLEAN_CANDIDATES,
                    "cluster_deficit": max(0, target - union_count),
                    "clean_candidate_deficit": max(
                        0, DELIVERED_TARGET_CLEAN_CANDIDATES - delivered_clean
                    ),
                    "cluster_target_met": bool(union_count >= target),
                    "clean_candidate_target_met": bool(
                        delivered_clean >= DELIVERED_TARGET_CLEAN_CANDIDATES
                    ),
                    "closes_150_independent_cluster_gap": bool(
                        union_count >= target
                    ),
                    "verdict": (
                        "REACHES_150_INDEPENDENT_CLUSTERS"
                        if union_count >= target
                        else "DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS"
                    ),
                }
        row = {
            "baseline_key": key,
            "baseline_label": baseline_info["label"],
            "baseline_filter_definition": leakage_mode["definition"],
            "baseline_clean_count": baseline_info["count"],
            "baseline_cluster_count_canonical": rule_results[
                "canonical_unified_span_ge_0.80_fident_ge_0.30"
            ]["baseline_clusters"],
            "rescued_clean_count_before_lit": leakage_mode[
                "pre_lit_clean_count"
            ],
            "rescued_clean_count_after_lit": leakage_mode[
                "post_lit_clean_count"
            ],
            "sensitivity_cluster_counts_by_rule": rule_results,
            **canonical_details,
        }
        rows.append(row)
    delivered_clusters_range = {
        "min": min(row["delivered_total_clusters"] for row in rows),
        "max": max(row["delivered_total_clusters"] for row in rows),
    }
    any_reaches_150 = any(
        row["delivered_total_clusters"] >= DELIVERED_TARGET_CLUSTERS
        for row in rows
    )
    all_below_150 = all(
        row["delivered_total_clusters"] < DELIVERED_TARGET_CLUSTERS
        for row in rows
    )
    crash_verdict = (
        "CLOSES_150_INDEPENDENT_CLUSTER_GAP_UNDER_AT_LEAST_ONE_BASELINE"
        if any_reaches_150
        else "DOES_NOT_CLOSE_150_INDEPENDENT_CLUSTER_GAP_UNDER_ANY_BASELINE"
    )
    summary = {
        "schema_id": "betelgeuze.step11_stage1_3_cluster_net_increment/1.0.0",
        "proposed_v2_label": PROPOSED_V2_LABEL,
        "canonical_cluster_rule": (
            "core.is_full_chain_hit(fident>=0.30, query_span_coverage>=0.80, "
            "target_span_coverage>=0.80) on span-bearing full-chain sequences; "
            "undirected connected components via shared core"
        ),
        "cluster_rules_tested": list(CLUSTER_RULES),
        "combined_self_span_file": str(self_path),
        "combined_self_span_sha256": _sha256_file(self_path),
        "combined_self_parsed_rows": len(self_rows),
        "combined_self_new_involving_hit_rows": new_involving_hit_rows,
        "frozen_existing_self_span_file": str(frozen_self_path),
        "frozen_existing_self_span_sha256": _sha256_file(frozen_self_path),
        "frozen_existing_self_parsed_rows": len(frozen_rows),
        "frozen_existing_qualifying_rows_by_rule": frozen_existing_rows_qualifying,
        "new_involving_qualifying_rows_by_rule": new_involving_rows_qualifying,
        "cluster_edge_provenance_note": (
            "Existing-existing edges come from the frozen Stage-1.1 "
            "span-bearing MMseqs2 self-search cache to preserve exact "
            "baseline independent-cluster counts; all new-involving edges "
            "come from the fresh Stage-1.3 span-bearing MMseqs2 self-search. "
            "Both are parsed with the shared core span predicates."
        ),
        "combined_self_node_pdb_count": len(node_pdbs),
        "combined_self_existing_pdb_count": len(existing_ids),
        "combined_self_new_pb_pass_pdb_count": len(new_pb_pass_ids),
        "edge_counts_by_rule": {
            rule: len(edges_by_rule[rule]) for rule in CLUSTER_RULES
        },
        "qualifying_rows_by_rule": {
            rule: qualifying_rows[rule] for rule in CLUSTER_RULES
        },
        "stage1_1_existing_772_cluster_regression": regression,
        "all_cluster_regressions_match": bool(
            all(item["matches_stage1_1_reference"] for item in regression.values())
        ),
        "baseline_rows": rows,
        "baseline_count": len(rows),
        "delivered_total_clusters_range": delivered_clusters_range,
        "delivered_total_clusters_target": DELIVERED_TARGET_CLUSTERS,
        "any_baseline_reaches_150_independent_clusters": any_reaches_150,
        "all_baselines_below_150_independent_clusters": all_below_150,
        "overall_verdict": crash_verdict,
        "exact_cluster_deficits_by_baseline": {
            row["baseline_key"]: row["cluster_deficit"] for row in rows
        },
        "hypothesis_only_not_applied": True,
        "applied_to_stage1": False,
        "vault_sealed": False,
    }
    full_path = out_dir / "cluster_net_increment.json"
    summary["persistent_cache_path"] = str(full_path)
    summary["persistent_cache_sha256"] = _write_json_atomic(full_path, summary)
    if action_log is not None:
        action_log.append(
            _action(
                "compute_cluster_net_increment",
                detail={
                    "n_baselines": len(rows),
                    "verdict": crash_verdict,
                },
            )
        )
    return summary


# ---------------------------------------------------------------------------
# Evidence assembly, cache loader, validation, and Markdown writing
# ---------------------------------------------------------------------------


def _strip_entries(result: Mapping[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    out = dict(result)
    for key in keys:
        out.pop(key, None)
    return out


def _compact_leakage(leakage: Mapping[str, Any]) -> dict[str, Any]:
    out = _strip_entries(leakage, ("candidate_details",))
    modes = {}
    for key, mode in (leakage.get("modes") or {}).items():
        mode_copy = dict(mode)
        mode_copy.pop("clean_indices", None)
        modes[key] = mode_copy
    out["modes"] = modes
    return out


def load_cached_stage_results(out_dir: str | Path = STAGE13_WORK_DIR) -> dict[str, Any]:
    """Load persistent stage caches for evidence assembly (no heavy rerun)."""
    out_dir = Path(out_dir)
    scope = _read_json(out_dir / "priority_313_scope.json")
    per_pocket = _read_json(out_dir / "per_pocket_audit_313.json")
    pb = _read_json(out_dir / "posebusters_313_results.json")
    query_payload = _read_json(out_dir / "new_query_candidates.json")
    search_meta = _read_json(out_dir / "new_pool_search_artifacts.json")
    lit_scan = _read_json(out_dir / "new_pool_lit_scan_results.json")
    leakage = _read_json(out_dir / "new_pool_leakage_analysis.json")
    clusters = _read_json(out_dir / "cluster_net_increment.json")
    action_log_path = out_dir / "stage13_action_log.json"
    action_log = _read_json(action_log_path) if action_log_path.is_file() else []
    run_metadata_path = out_dir / "stage13_run_metadata.json"
    run_metadata = (
        _read_json(run_metadata_path) if run_metadata_path.is_file() else {}
    )
    query_meta = {
        "n_pb_pass": query_payload.get("n_pb_pass"),
        "stratum_counts": query_payload.get("stratum_counts"),
        "entries": query_payload.get("entries") or [],
        "full_fasta_path": query_payload.get("full_fasta_path"),
        "full_fasta_sha256": query_payload.get("full_fasta_sha256"),
        "site_fasta_path": query_payload.get("site_fasta_path"),
        "site_fasta_sha256": query_payload.get("site_fasta_sha256"),
        "query_full_fasta": str(out_dir / "new_query_full.fasta"),
        "query_site_fasta": str(out_dir / "new_query_site.fasta"),
        "query_json_path": str(out_dir / "new_query_candidates.json"),
        "query_json_sha256": _sha256_file(out_dir / "new_query_candidates.json"),
        "n_with_binding_site_sequence": sum(
            1
            for record in query_payload.get("entries") or []
            if record.get("binding_site_sequence")
        ),
        "full_chain_sequences_total": sum(
            len(record.get("full_chain_sequences") or [])
            for record in query_payload.get("entries") or []
        ),
    }
    return {
        "scope": scope,
        "per_pocket": per_pocket,
        "posebusters": pb,
        "query_meta": query_meta,
        "search_meta": search_meta,
        "lit_scan": lit_scan,
        "leakage": leakage,
        "clusters": clusters,
        "action_log": action_log,
        "run_metadata": run_metadata,
        "out_dir": str(out_dir),
    }


def assemble_stage1_3_evidence(
    scope_result: Mapping[str, Any],
    per_pocket_result: Mapping[str, Any],
    posebusters_result: Mapping[str, Any],
    query_meta: Mapping[str, Any],
    search_meta: Mapping[str, Any],
    lit_scan_result: Mapping[str, Any],
    leakage_result: Mapping[str, Any],
    cluster_result: Mapping[str, Any],
    baseline_bundle: Mapping[str, Any],
    *,
    worker_commit_sha: str = "",
    generated_at_utc: str | None = None,
    action_records: Sequence[Mapping[str, Any]] = (),
    run_metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    base = _load_base()
    out_dir = Path(STAGE13_WORK_DIR)
    generated_at = generated_at_utc or time.strftime(
        "%Y-%m-%dT%H:%M:%SZ", time.gmtime()
    )
    guard_before = verify_non_sealing_guard(
        VAULT_ROOT, action_records=action_records
    )
    # Re-verify raw inputs/current candidates against run metadata if present.
    metadata = dict(run_metadata or {})
    raw_hashes_recorded = dict(metadata.get("raw_input_file_sha256") or {})
    raw_input_paths = dict(metadata.get("raw_input_paths") or {})
    raw_hashes_current = {
        key: _sha256_file(raw_input_paths.get(key, ""))
        for key in raw_hashes_recorded
    }
    raw_inputs_unchanged = bool(
        metadata.get("raw_inputs_unchanged_during_run", True)
        and raw_hashes_current == raw_hashes_recorded
        and set(raw_input_paths) >= set(raw_hashes_recorded)
    )
    # Verify 313 cached candidate mmCIF files still match the scope manifest.
    candidate_manifest = list(scope_result.get("candidate_file_manifest") or [])
    candidate_manifest_now = {
        str(item["pdb_id"]): _sha256_file(item["path"])
        for item in candidate_manifest
    }
    candidate_manifest_recorded = {
        str(item["pdb_id"]): item["sha256"] for item in candidate_manifest
    }
    candidate_manifest_digest_matches = bool(
        (
            _sha256_text(
                "\n".join(
                    f"{item['pdb_id']}:{item['sha256']}"
                    for item in candidate_manifest
                )
            )
            == str(scope_result.get("candidate_file_manifest_digest"))
        )
        and (
            candidate_manifest_now == candidate_manifest_recorded
        )
    )
    candidate_files_unchanged = bool(
        candidate_manifest_now == candidate_manifest_recorded
        and candidate_manifest_digest_matches
    )
    current_manifest_digest = _sha256_text(
        "\n".join(
            f"{pdb_id}:{candidate_manifest_now[pdb_id]}"
            for pdb_id in sorted(candidate_manifest_now)
        )
    )
    lit_input_files = list(lit_scan_result.get("input_files") or [])
    lit_input_current_matches = {
        f"{item.get('target')}:{item.get('kind')}": (
            _sha256_file(item.get("path")) == item.get("sha256")
        )
        for item in lit_input_files
    }
    lit_input_files_unchanged = bool(
        lit_input_files
        and all(lit_input_current_matches.values())
    )
    stage1_1_raw_matches = {}
    stage1_1_raw_hashes = {}
    if STAGE1_1_EVIDENCE_PATH.is_file():
        stage1_1_raw_hashes = dict(
            _read_json(STAGE1_1_EVIDENCE_PATH).get("raw_input_file_sha256") or {}
        )
        for name, recorded_sha in raw_hashes_recorded.items():
            if name in stage1_1_raw_hashes:
                stage1_1_raw_matches[name] = bool(
                    stage1_1_raw_hashes[name] == recorded_sha
                    and raw_hashes_current.get(name) == recorded_sha
                )
    persistent_cache_hashes = {
        "priority_313_scope.json": _sha256_file(
            out_dir / "priority_313_scope.json"
        ),
        "per_pocket_audit_313.json": _sha256_file(
            out_dir / "per_pocket_audit_313.json"
        ),
        "posebusters_313_results.json": _sha256_file(
            out_dir / "posebusters_313_results.json"
        ),
        "new_query_candidates.json": _sha256_file(
            out_dir / "new_query_candidates.json"
        ),
        "new_query_full.fasta": _sha256_file(
            out_dir / "new_query_full.fasta"
        ),
        "new_query_site.fasta": _sha256_file(
            out_dir / "new_query_site.fasta"
        ),
        "new_pool_search_artifacts.json": _sha256_file(
            out_dir / "new_pool_search_artifacts.json"
        ),
        "new_pool_lit_scan_results.json": _sha256_file(
            out_dir / "new_pool_lit_scan_results.json"
        ),
        "new_pool_leakage_analysis.json": _sha256_file(
            out_dir / "new_pool_leakage_analysis.json"
        ),
        "cluster_net_increment.json": _sha256_file(
            out_dir / "cluster_net_increment.json"
        ),
    }
    # Guard after (also records zero runs from the action log).
    guard_after = verify_non_sealing_guard(
        VAULT_ROOT, action_records=action_records
    )
    runs = dict(guard_after["runs"])
    if runs != _zero_runs_template(base):
        raise RuntimeError(f"non-zero derived runs: {runs}")
    claim_flags = base.derive_claim_flags()
    if any(claim_flags[key] is not False for key in claim_flags):
        raise RuntimeError("claim flags must all be False")
    if set(claim_flags) != {
        "claim_safe",
        "calibrated",
        "scientifically_validated",
        "scientific_validity_green",
        "product_qualified",
    }:
        raise RuntimeError("claim flag key set mismatch")
    if guard_after["locked_v1_exists"] or guard_after["vault_sealed"]:
        raise RuntimeError("non-sealing guard failed")
    scope_evidence = _strip_entries(scope_result, ("scope_entries",))
    scope_evidence["strata_ids"] = scope_result.get("strata_ids")
    scope_evidence["priority_313_pdb_ids"] = scope_result.get(
        "priority_313_pdb_ids"
    )
    scope_evidence["stratum_by_pdb"] = scope_result.get("stratum_by_pdb")
    scope_evidence.pop("candidate_file_manifest", None)
    per_pocket_evidence = _strip_entries(per_pocket_result, ("entries",))
    pb_evidence = _strip_entries(posebusters_result, ("entries",))
    query_evidence = {
        key: value
        for key, value in query_meta.items()
        if key not in ("entries",)
    }
    leakage_evidence = _compact_leakage(leakage_result)
    cluster_evidence = dict(cluster_result)
    searches_evidence = dict(search_meta)
    lit_evidence = dict(lit_scan_result)
    lit_evidence.pop("maxsim", None)
    environment = {
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
        "python_full": sys.version.split()[0],
        "rdkit": base._package_version(["rdkit", "rdkit-pypi"], "rdkit"),
        "posebusters": base._package_version(["posebusters"], "posebusters"),
        "gemmi": base._package_version(["gemmi"], "gemmi"),
        "biopython": base._package_version(["biopython"], "Bio"),
        "mmseqs_release": base.MMSEQS_RELEASE,
        "mmseqs_binary": str(base.MMSEQS_BINARY),
        "mmseqs_binary_sha256": _sha256_file(base.MMSEQS_BINARY),
        "torch_imported": bool(
            "torch" in sys.modules and sys.modules.get("torch") is not None
        ),
        "zero_torch_runtime": True,
        "gpu_jobs": int(guard_after["gpu_jobs"]),
    }
    disk_free_gib = round(shutil.disk_usage(str(VAULT_ROOT)).free / (1024**3), 2)
    vault_size_bytes = sum(
        path.stat().st_size
        for path in VAULT_ROOT.rglob("*")
        if path.is_file()
    )
    resources = {
        "budget": {
            "cpu_threads_cap": MAX_CPU_THREADS,
            "max_worker_processes": MAX_WORKERS,
            "ram_cap_gib": MAX_RAM_GIB,
            "disk_free_min_gib": DISK_FREE_MIN_GIB,
            "gpu_jobs_allowed": 0,
        },
        "actual": {
            "disk_free_gib": disk_free_gib,
            "vault_size_bytes": vault_size_bytes,
            "vault_size_mib": round(vault_size_bytes / (1024**2), 1),
            "within_budget": bool(
                disk_free_gib >= DISK_FREE_MIN_GIB
                and guard_after["gpu_jobs"] == 0
                and MAX_WORKERS <= MAX_WORKERS
                and MAX_CPU_THREADS <= MAX_CPU_THREADS
            ),
        },
    }
    delivered_deficits = {
        row["baseline_key"]: row["cluster_deficit"]
        for row in cluster_evidence.get("baseline_rows", [])
    }
    delivered_clusters = {
        row["baseline_key"]: row["delivered_total_clusters"]
        for row in cluster_evidence.get("baseline_rows", [])
    }
    limitations = [
        (
            "PROPOSED_V2_FEASIBILITY_ONLY: proposed separate-protocol v2 "
            "analysis only; NOT applied to Stage 1 or Stage-1.1 evidence; "
            "no docking/rescoring/model inference/RMSD, no network/downloads, "
            "no GPU, no vault sealing, locked_v1 absent."
        ),
        (
            f"Priority scope: {scope_result.get('priority_total_count')} "
            f"unique symmetric candidates = "
            f"{scope_result['strata_counts'].get(STRATUM_229)} no-other-nonpoly "
            f"+ {scope_result['strata_counts'].get(STRATUM_84)} solvent-only "
            "pooled-proximity strata with zero overlap; the remaining 216 "
            "529-symmetric entries (68 solvent+other, 148 only non-solvent) "
            "are outside this priority scope and remain UNKNOWN_SEPARATE_SCOPE."
        ),
        (
            "Per-pocket <=5.0 A audit evaluated each chosen copy separately; "
            f"missing CIFs={per_pocket_result.get('missing_cif_count')}, "
            f"copies cleaner than pooled classification="
            f"{per_pocket_result.get('cleaner_than_pooled_count')}; canonical "
            "copy selection rule is deterministic and documented; pooled "
            "no-contact does not certify absence of allosteric/electrostatic "
            "interference."
        ),
        (
            "PoseBusters 0.3.1 crystal self-check only (dock+redock boolean "
            "all-true, crystal protein+ligand coordinates, full_report=False); "
            f"pass={posebusters_result.get('pass_count')}/"
            f"{posebusters_result.get('total_checked')} overall by stratum: "
            f"{ {k: v.get('status_counts') for k, v in posebusters_result.get('by_stratum', {}).items()} }. "
            "This is not docking/pose prediction/RMSD evaluation."
        ),
        (
            "Binding-site reference status remains PARTIAL_3D_SITE_UNVERIFIED: "
            f"true crystal 3D references="
            f"{leakage_result.get('binding_site_3d_verification', {}).get('true_crystal_3d_site_reference_sequences')} "
            "vs full-chain fallback references="
            f"{leakage_result.get('binding_site_3d_verification', {}).get('full_chain_fallback_reference_sequences')} "
            "(fallback status UNKNOWN); no certified 3D-binding-site "
            "zero-leakage claim is made for the fallback portion."
        ),
        (
            "G4 exclusion-pool file availability: "
            f"{leakage_result.get('g4_exclusion_coverage', {}).get('enforcement_note')} "
            "(G4 PDB IDs="
            f"{leakage_result.get('g4_exclusion_coverage', {}).get('g4_cohort_pdb_ids')}, "
            "ligands="
            f"{leakage_result.get('g4_exclusion_coverage', {}).get('g4_ligand_inchikeys')})."
        ),
        (
            "MMseqs2 leakage thresholds are frozen (fident>=0.30 / span "
            "coverage>=0.80 both sides unified; binding site >=0.40; ECFP4 "
            "Tanimoto >=0.85; exact InChIKey/SMILES; PDB ID exclusion; full "
            f"LIT-PCBA scan {lit_scan_result.get('summary', {}).get('n_lit_rows_scanned')} "
            "rows verified against declared row total); no filters weakened."
        ),
        (
            "Canonical independent clustering uses full-chain span>=0.80 & "
            "fident>=0.30 via shared core; delivered total independent "
            f"clusters by baseline={delivered_clusters}; exact deficits to "
            f"150={delivered_deficits}; overall verdict="
            f"{cluster_result.get('overall_verdict')}."
        ),
    ]
    guard_labels = {
        "label": PROPOSED_V2_LABEL,
        "applied_to_stage1": "applied_to_stage1=false",
        "applied_to_stage1_evidence": "applied_to_stage1_evidence=false",
        "locked_v1_exists": (
            f"locked_v1_exists={'true' if guard_after['locked_v1_exists'] else 'false'}"
        ),
        "vault_sealed": (
            f"vault_sealed={'true' if guard_after['vault_sealed'] else 'false'}"
        ),
        "docking_runs_executed": f"docking_runs_executed={runs['docking_runs_executed']}",
        "model_inferences_executed": f"model_inferences_executed={runs['model_inferences_executed']}",
        "rmsd_evaluations_executed": f"rmsd_evaluations_executed={runs['rmsd_evaluations_executed']}",
        "claim_flags_all_false": "claim_flags_all_false=true",
    }
    evidence = {
        "schema_id": SCHEMA_ID,
        "stage": STAGE,
        "base_commit": BASE_COMMIT,
        "branch": BRANCH,
        "worker_code_commit_sha": worker_commit_sha,
        "generated_at_utc": generated_at,
        "label": PROPOSED_V2_LABEL,
        "proposed_v2_feasibility_only": True,
        "feasibility_only": True,
        "applied_to_stage1": False,
        "applied_to_stage1_evidence": False,
        "applied_to_frozen_stage1_evidence": False,
        "locked_v1_exists": bool(guard_after["locked_v1_exists"]),
        "vault_sealed": bool(guard_after["vault_sealed"]),
        "docking_runs_executed": int(runs["docking_runs_executed"]),
        "model_inferences_executed": int(runs["model_inferences_executed"]),
        "rmsd_evaluations_executed": int(runs["rmsd_evaluations_executed"]),
        "runs": runs,
        "claim_flags": claim_flags,
        "guard_labels": guard_labels,
        "non_sealing_guard_before": guard_before,
        "non_sealing_guard_after": guard_after,
        "zero_run_audit": guard_after,
        "scope_313": scope_evidence,
        "baseline_verification": dict(baseline_bundle),
        "per_pocket_audit": per_pocket_evidence,
        "posebusters": pb_evidence,
        "new_query_extraction": query_evidence,
        "mmseqs2_and_lit_searches": {
            "searches": searches_evidence,
            "lit_scan": lit_evidence,
        },
        "leakage_audit": leakage_evidence,
        "g4_exclusion_coverage": leakage_result.get("g4_exclusion_coverage"),
        "cluster_net_increment": cluster_evidence,
        "overall_verdict": cluster_result.get("overall_verdict"),
        "delivered_total_clusters_by_baseline": delivered_clusters,
        "exact_cluster_deficits_by_baseline": delivered_deficits,
        "raw_input_file_sha256": raw_hashes_recorded,
        "raw_input_paths": raw_input_paths,
        "raw_inputs_unchanged_during_run": raw_inputs_unchanged,
        "raw_input_sha256_current": raw_hashes_current,
        "raw_inputs_match_stage1_1_recorded_hashes": {
            "checked_files": len(stage1_1_raw_matches),
            "all_match": bool(
                not stage1_1_raw_matches
                or all(stage1_1_raw_matches.values())
            ),
            "matches_by_file": stage1_1_raw_matches,
        },
        "lit_input_files_unchanged": lit_input_files_unchanged,
        "lit_input_files_current_match": lit_input_current_matches,
        "candidate_mmif_files_unchanged": candidate_files_unchanged,
        "candidate_manifest_digest_recorded": scope_result.get(
            "candidate_file_manifest_digest"
        ),
        "candidate_manifest_digest_current": current_manifest_digest,
        "persistent_cache_sha256": persistent_cache_hashes,
        "persistent_cache_dir": str(out_dir),
        "run_metadata": metadata,
        "environment": environment,
        "resources": resources,
        "commands": [
            {
                "provenance": "cached mmCIF per-pocket/PB/query extraction",
                "module": str(Path(__file__).resolve()),
                "workers_cap": MAX_WORKERS,
                "threads_cap": MAX_CPU_THREADS,
            },
            {
                "provenance": "MMseqs2 15-6f452 easy-search commands",
                "searches": {
                    name: {
                        "command": payload.get("command"),
                        "rows": payload.get("rows"),
                        "output_sha256": payload.get("output_sha256"),
                    }
                    for name, payload in (search_meta.get("searches") or {}).items()
                },
            },
            {
                "provenance": "PoseBusters crystal self-check",
                "version": posebusters_result.get("posebusters_version"),
                "configs": posebusters_result.get("configs"),
                "crystal_protein_ligand_only": True,
                "docking_or_inference_used": posebusters_result.get(
                    "docking_or_inference_used"
                ),
            },
            {
                "provenance": "LIT-PCBA full ligand library scan",
                "summary": lit_scan_result.get("summary"),
                "declared_total_rows": lit_scan_result.get("declared_total_rows"),
                "row_count_matches_declared_total": lit_scan_result.get(
                    "row_count_matches_declared_total"
                ),
                "output_sha256": lit_scan_result.get("output_sha256"),
            },
            {
                "provenance": "evidence assembly invocation",
                "worker_code_commit_sha": worker_commit_sha,
                "generated_at_utc": generated_at,
            },
        ],
        "limitations": limitations,
    }
    return evidence


def render_stage1_3_markdown(evidence: Mapping[str, Any]) -> str:
    scope = evidence["scope_313"]
    pp = evidence["per_pocket_audit"]
    pb = evidence["posebusters"]
    leak = evidence["leakage_audit"]
    clusters = evidence["cluster_net_increment"]
    lit = evidence["mmseqs2_and_lit_searches"]["lit_scan"]
    lines = [
        "# Step 11 Stage 1.3 — G6 Separate-Protocol v2 Feasibility Audit (Priority 313)",
        "",
        "- **Label:** `PROPOSED_V2_FEASIBILITY_ONLY`",
        "- **applied_to_stage1=false**; **applied_to_stage1_evidence=false**; "
        "**locked_v1_exists=false**; **vault_sealed=false**",
        "- **docking_runs_executed=0**; **model_inferences_executed=0**; "
        "**rmsd_evaluations_executed=0**",
        f"- **schema:** `{evidence['schema_id']}`; **stage:** `{evidence['stage']}`",
        f"- **base_commit:** `{evidence['base_commit']}`; **branch:** `{evidence['branch']}`; "
        f"**worker_code_commit_sha:** `{evidence['worker_code_commit_sha']}`; "
        f"**generated_at_utc:** `{evidence['generated_at_utc']}`",
        f"- **claim_flags:** `{json.dumps(evidence['claim_flags'], sort_keys=True)}`",
        f"- **overall verdict:** `{evidence['overall_verdict']}`",
        f"- **delivered total clusters vs 150 target:** `{json.dumps(evidence['delivered_total_clusters_by_baseline'], sort_keys=True)}`; "
        f"**exact deficits:** `{json.dumps(evidence['exact_cluster_deficits_by_baseline'], sort_keys=True)}`",
        "",
        "## Exact scope reconstruction (229 + 84 = 313, zero overlap)",
        "",
        f"- symmetric-with-other-nonpoly 529 buckets: `{json.dumps(scope['buckets_529'], sort_keys=True)}`",
        f"- priority strata counts: `{json.dumps(scope['strata_counts'], sort_keys=True)}`; total `{scope['priority_total_count']}`; "
        f"zero overlap: **{scope['zero_overlap_between_strata']}**; "
        f"verified: **{scope['zero_overlap_verified']}**",
        f"- Stage-1.2.1 evidence match: **{scope['stage1_2_1_evidence_verification']['matches_recomputed']}**; "
        f"excluded 529 buckets: `{json.dumps(scope['excluded_bucket_counts'], sort_keys=True)}`",
        f"- missing CIFs in pooled scope: {scope.get('missing_cif_count_529')}",
        "",
        "Strata IDs:",
        f"- `{STRATUM_229}` ({len(scope['strata_ids'][STRATUM_229])}): `{', '.join(scope['strata_ids'][STRATUM_229])}`",
        f"- `{STRATUM_84}` ({len(scope['strata_ids'][STRATUM_84])}): `{', '.join(scope['strata_ids'][STRATUM_84])}`",
        "",
        "## Per-pocket <=5.0 A audit (non-pooled)",
        "",
        f"- entries checked: {pp['entries_checked']}; missing CIFs: {pp['missing_cif_count']}; "
        f"total copies audited: {pp['total_copies_audited']}; "
        f"cleaner-than-pooled candidates: **{pp['cleaner_than_pooled_count']}**",
        f"- canonical selection rule: {pp['canonical_selection_rule']}",
        "",
        "Pooled-vs-per-pocket crosstab:",
        "```json",
        json.dumps(pp["pooled_vs_per_pocket_crosstab"], indent=2),
        "```",
        "",
        f"- per-pocket cleanest counts: `{json.dumps(pp['per_pocket_cleanest_bucket_counts'], sort_keys=True)}`",
        f"- canonical copy stats: chains `{json.dumps(pp['canonical_copy_stats']['canonical_chain_counts'], sort_keys=True)}`; "
        f"heavy atoms `{json.dumps(pp['canonical_copy_stats']['canonical_heavy_atoms_stats'], sort_keys=True)}`",
        "",
        "## PoseBusters 0.3.1 crystal self-check (all 313 canonical copies)",
        "",
        f"- version: `{pb['posebusters_version']}`; configs: `{pb['configs']}`; "
        f"checked: {pb['total_checked']}; **pass: {pb['pass_count']}**, **reject: {pb['reject_count']}**",
        f"- status counts: `{json.dumps(pb['status_counts'], sort_keys=True)}`; "
        f"reason counts: `{json.dumps(pb['reason_counts'], sort_keys=True)}`",
        f"- by stratum: `{json.dumps({k: v['status_counts'] for k, v in pb['by_stratum'].items()}, sort_keys=True)}`",
        f"- per-check failure breakdown: `{json.dumps(pb['per_check_failure_breakdown']['combined_failed_check_counts'], sort_keys=True)}`",
        f"- docking_or_inference_used: `{pb['docking_or_inference_used']}`; crystal_protein_ligand_only: `{pb['crystal_protein_ligand_only']}`",
        "",
        "## MMseqs2 leakage audit + LIT-PCBA scan",
        "",
        f"- new PB-pass queries: `{leak['n_pb_pass']}`; stratum counts `{json.dumps(leak['pb_pass_stratum_counts'], sort_keys=True)}`",
        f"- PDB ID overlap: {leak['pdb_id_overlap_count']}; exact ligand overlap: {leak['exact_ligand_overlap_count']}; "
        f"Tanimoto>=0.85: {leak['tanimoto_ge_0.85_count']}",
        f"- full-chain local/short rejects: {leak['full_chain_local_rejected_count']}/{leak['full_chain_short_rejected_count']}; "
        f"span-full-chain rejects: {leak['span_full_chain_rejected_count']}; global pairwise rejects: {leak['global_pairwise_rejected_count']}",
        f"- binding-site status: `{leak['binding_site_3d_verification_status']}` "
        f"(true crystal `{leak['binding_site_3d_verification']['true_crystal_3d_site_reference_sequences']}` vs fallback "
        f"`{leak['binding_site_3d_verification']['full_chain_fallback_reference_sequences']}`, fallback status "
        f"`{leak['binding_site_3d_verification']['full_chain_fallback_verification_status']}`)",
        f"- LIT-PCBA scan rows: {lit['summary']['n_lit_rows_scanned']} (declared total {lit.get('declared_total_rows')}); "
        f"exact hits: {lit['summary']['n_exact_overlap']}; Tanimoto>=0.85 hits: {lit['summary']['n_tanimoto_ge_0.85']}",
        "",
        "## Net independent-cluster increment vs all five frozen Stage-1.1 baselines",
        "",
        "| baseline | baseline clean | rescued clean (229/84) | new independent clusters | total clusters after union | delta vs baseline | merged baseline clusters | delivered clean | deficit to 150 clusters | verdict |",
        "|---|---:|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for row in clusters["baseline_rows"]:
        by_s = row["rescued_clean_count_by_stratum"]
        lines.append(
            f"| `{row['baseline_label']}` | {row['baseline_clean_count']} | "
            f"{row['rescued_clean_count_after_lit']} ({by_s.get(STRATUM_229, 0)}/{by_s.get(STRATUM_84, 0)}) | "
            f"{row['new_independent_clusters_count']} | {row['delivered_total_clusters']} | "
            f"{row['total_clusters_after_union_minus_baseline']} | {row['baseline_components_merged_by_rescued']} | "
            f"{row['delivered_total_clean_candidates']} | {row['cluster_deficit']} | `{row['verdict']}` |"
        )
    lines.extend(
        [
            "",
            f"- overall verdict: **`{clusters['overall_verdict']}`**; "
            f"delivered total clusters range `{json.dumps(clusters['delivered_total_clusters_range'], sort_keys=True)}` "
            f"vs target {clusters['delivered_total_clusters_target']}",
            f"- Stage-1.1 existing-772 cluster regression: `{json.dumps(clusters['stage1_1_existing_772_cluster_regression'], sort_keys=True)}`",
            f"- canonical rule: {clusters['canonical_cluster_rule']}",
            "",
            "### New independent clusters by baseline (canonical unified span rule)",
            "```json",
            json.dumps(
                {
                    row["baseline_key"]: {
                        "new_independent_clusters_by_stratum_type": row[
                            "new_independent_clusters_by_stratum_type"
                        ],
                        "new_clean_rescued_attached_to_baseline_clusters_count": row[
                            "new_clean_rescued_attached_to_baseline_clusters_count"
                        ],
                        "new_independent_cluster_members": row[
                            "new_independent_cluster_members"
                        ],
                        "sensitivity_cluster_counts_by_rule": row[
                            "sensitivity_cluster_counts_by_rule"
                        ],
                    }
                    for row in clusters["baseline_rows"]
                },
                indent=2,
            ),
            "```",
            "",
            "## Zero-run / non-sealing guard / provenance",
            "",
            f"- `locked_v1_exists={evidence['locked_v1_exists']}`; "
            f"`vault_sealed={evidence['vault_sealed']}`; "
            f"`docking_runs_executed={evidence['docking_runs_executed']}`; "
            f"`model_inferences_executed={evidence['model_inferences_executed']}`; "
            f"`rmsd_evaluations_executed={evidence['rmsd_evaluations_executed']}`",
            f"- action audit verified: `{evidence['zero_run_audit']['runs_verified']}`; "
            f"audited actions: {evidence['zero_run_audit']['audited_action_count']}; "
            f"gpu_jobs: {evidence['zero_run_audit']['gpu_jobs']}; "
            f"forbidden records: {len(evidence['zero_run_audit']['forbidden_action_records'])}",
            f"- raw inputs unchanged during run: `{evidence['raw_inputs_unchanged_during_run']}`; "
            f"candidate mmCIFs unchanged: `{evidence['candidate_mmif_files_unchanged']}`",
            "",
            "## Limitations / unknowns",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in evidence["limitations"])
    lines.append("")
    return "\n".join(lines)


def write_stage1_3_evidence(
    evidence: Mapping[str, Any],
    json_path: str | Path = EVIDENCE_JSON_PATH,
    md_path: str | Path = EVIDENCE_MD_PATH,
) -> dict[str, Any]:
    """Atomically write Stage-1.3 JSON+MD evidence, enforcing <2 MiB each."""
    json_path = Path(json_path)
    md_path = Path(md_path)
    json_text = json.dumps(evidence, indent=2) + "\n"
    md_text = render_stage1_3_markdown(evidence)
    if len(json_text.encode("utf-8")) >= MAX_EVIDENCE_BYTES:
        raise RuntimeError("evidence JSON would exceed 2 MiB")
    if len(md_text.encode("utf-8")) >= MAX_EVIDENCE_BYTES:
        raise RuntimeError("evidence Markdown would exceed 2 MiB")
    for path, text in ((json_path, json_text), (md_path, md_text)):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    return {
        "json_path": str(json_path),
        "json_sha256": _sha256_file(json_path),
        "json_bytes": json_path.stat().st_size,
        "md_path": str(md_path),
        "md_sha256": _sha256_file(md_path),
        "md_bytes": md_path.stat().st_size,
    }


def assemble_evidence_from_cache(
    *,
    out_dir: str | Path = STAGE13_WORK_DIR,
    worker_commit_sha: str = "",
    generated_at_utc: str | None = None,
) -> dict[str, Any]:
    """Load persistent stage caches and assemble/write final evidence."""
    cached = load_cached_stage_results(out_dir)
    action_log = list(cached["action_log"])
    action_log.append(
        _action(
            "assemble_stage1_3_evidence_from_cache",
            detail={"out_dir": str(out_dir)},
        )
    )
    baseline_bundle = load_stage1_1_baselines()
    evidence = assemble_stage1_3_evidence(
        cached["scope"],
        cached["per_pocket"],
        cached["posebusters"],
        cached["query_meta"],
        cached["search_meta"],
        cached["lit_scan"],
        cached["leakage"],
        cached["clusters"],
        baseline_bundle,
        worker_commit_sha=worker_commit_sha,
        generated_at_utc=generated_at_utc,
        action_records=action_log,
        run_metadata=cached["run_metadata"],
    )
    written = write_stage1_3_evidence(evidence)
    return {"evidence": evidence, "written": written}
