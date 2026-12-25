"""Shared deterministic helpers for Step 10 Wave 10A w1 scripts.

New helper module owned by w1-io-physics; no existing source files are
modified.  Zero-Torch; all claim flags False.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import statistics
import subprocess
import time
from typing import Any, Mapping, Sequence

import numpy as np

CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}
ROOT = Path(__file__).resolve().parents[2]
REPO_DATA = Path("/home/betelgeuze/분자동역학/data/public_benchmarks")
CASF_ROOT = REPO_DATA / "pdbbind_casf_pose_affinity"
LIT_PCBA_ARCHIVE = REPO_DATA / "lit_pcba" / "LIT_PCBA_AVE_docked_released.tar.xz"
LIT_PCBA_LABELS = REPO_DATA / "lit_pcba" / "lit_pcba_source_labels.csv"
SMINA_BIN = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/smina.static"
)
R3_DIR = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3"
)
R4_GATE_DIR = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate"
)
RCSB_CACHE = Path("/home/betelgeuze/분자동역학/.betelgeuze/cache/rcsb_public_docking_benchmark")
METAL_ELEMENTS = frozenset(
    {"ZN", "MG", "FE", "MN", "CA", "CU", "CO", "NI", "NA", "K", "CD", "HG"}
)
WATER_RESNAMES = frozenset({"HOH", "WAT", "DOD", "H2O"})
STANDARD_AMINO_ACIDS = frozenset(
    "ALA ARG ASN ASP CYS GLN GLU GLY HIS ILE LEU LYS MET PHE PRO SER THR TRP TYR VAL MSE".split()
)


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_json(payload: Any) -> str:
    return sha256_text(json.dumps(payload, sort_keys=True, separators=(",", ":")))


def mcnemar_exact_test(
    a_success: Sequence[bool],
    b_success: Sequence[bool],
) -> dict[str, Any]:
    n = min(len(a_success), len(b_success))
    a = [bool(x) for x in a_success[:n]]
    b = [bool(x) for x in b_success[:n]]
    first_only = sum(1 for x, y in zip(a, b) if x and not y)
    second_only = sum(1 for x, y in zip(a, b) if y and not x)
    discordant = first_only + second_only
    if discordant == 0:
        p_value = 1.0
    else:
        tail = sum(
            math.comb(discordant, k)
            for k in range(0, min(first_only, second_only) + 1)
        ) / (2.0 ** discordant)
        p_value = min(1.0, 2.0 * tail)
    return {
        "n_paired": n,
        "discordant_first_only": first_only,
        "discordant_second_only": second_only,
        "method": "exact two-sided McNemar binomial test",
        "p_value": float(p_value),
    }


def pearson_r(x: Sequence[float], y: Sequence[float]) -> float | None:
    xs = np.asarray(x, dtype=np.float64)
    ys = np.asarray(y, dtype=np.float64)
    if xs.size != ys.size or xs.size < 2:
        return None
    if float(np.std(xs)) == 0.0 or float(np.std(ys)) == 0.0:
        return None
    r = float(np.corrcoef(xs, ys)[0, 1])
    return None if not math.isfinite(r) else r


def rankdata(values: Sequence[float]) -> np.ndarray:
    arr = np.asarray(values, dtype=np.float64)
    order = np.argsort(arr, kind="mergesort")
    ranks = np.empty(arr.size, dtype=np.float64)
    i = 0
    while i < arr.size:
        j = i
        while j + 1 < arr.size and arr[order[j + 1]] == arr[order[i]]:
            j += 1
        avg_rank = 0.5 * (i + j) + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg_rank
        i = j + 1
    return ranks


def spearman_r(x: Sequence[float], y: Sequence[float]) -> float | None:
    if len(x) < 2 or len(x) != len(y):
        return None
    return pearson_r(rankdata(x), rankdata(y))


def kendall_tau_b(x: Sequence[float], y: Sequence[float]) -> float | None:
    n = min(len(x), len(y))
    if n < 2:
        return None
    xs = [float(v) for v in x[:n]]
    ys = [float(v) for v in y[:n]]
    concordant = 0
    discordant = 0
    only_x = 0
    only_y = 0
    for i in range(n):
        for j in range(i + 1, n):
            dx = xs[i] - xs[j]
            dy = ys[i] - ys[j]
            if dx == 0.0 and dy == 0.0:
                continue
            if dx == 0.0:
                only_x += 1
            elif dy == 0.0:
                only_y += 1
            elif (dx > 0.0) == (dy > 0.0):
                concordant += 1
            else:
                discordant += 1
    denom = math.sqrt(
        (concordant + discordant + only_x)
        * (concordant + discordant + only_y)
    )
    if denom == 0.0:
        return None
    return float((concordant - discordant) / denom)


def linear_calibration_metrics(
    predictions: Sequence[float],
    targets: Sequence[float],
) -> dict[str, Any]:
    xs = np.asarray([float(v) for v in predictions], dtype=np.float64)
    ys = np.asarray([float(v) for v in targets], dtype=np.float64)
    n = int(min(xs.size, ys.size))
    xs = xs[:n]
    ys = ys[:n]
    out = {
        "n": n,
        "pearson_r": pearson_r(xs, ys),
        "spearman_rho": spearman_r(xs, ys),
        "kendall_tau_b": kendall_tau_b(xs, ys),
        "rmse": None,
        "sd": None,
        "slope": None,
        "intercept": None,
        "target_sd": (
            float(np.std(ys, ddof=1)) if n > 1 else None
        ),
    }
    if n < 2:
        return out
    var_x = float(np.var(xs, ddof=0))
    if var_x > 0.0:
        slope = float(
            np.cov(xs, ys, ddof=0)[0, 1] / var_x
        )
    else:
        slope = 0.0
    intercept = float(np.mean(ys) - slope * np.mean(xs))
    fitted = slope * xs + intercept
    residual = ys - fitted
    out["slope"] = slope
    out["intercept"] = intercept
    out["rmse"] = float(np.sqrt(np.mean(residual * residual)))
    out["sd"] = float(np.std(residual, ddof=1)) if n > 1 else 0.0
    return out


def stats_block(values: Sequence[float]) -> dict[str, Any]:
    arr = [
        float(v)
        for v in values
        if isinstance(v, (int, float))
        and not isinstance(v, bool)
        and math.isfinite(float(v))
    ]
    if not arr:
        return {
            "n": 0,
            "mean": None,
            "median": None,
            "min": None,
            "max": None,
            "p95": None,
            "sum": 0.0,
        }
    s = sorted(arr)
    p95 = s[min(len(s) - 1, max(0, math.ceil(0.95 * len(s)) - 1))]
    return {
        "n": len(arr),
        "mean": float(statistics.mean(arr)),
        "median": float(statistics.median(arr)),
        "min": float(s[0]),
        "max": float(s[-1]),
        "p95": float(p95),
        "sum": float(sum(arr)),
    }


def rate_block(success: int, total: int) -> dict[str, Any]:
    return {
        "success": int(success),
        "n": int(total),
        "rate": (float(success) / float(total)) if total else None,
        "pct": (100.0 * float(success) / float(total)) if total else None,
    }


def load_rdkit():
    from rdkit import Chem, RDLogger
    from rdkit.Chem import rdMolAlign

    RDLogger.DisableLog("rdApp.*")
    return Chem, rdMolAlign, RDLogger


def read_pickle_mol(path: str | Path):
    import pickle

    from rdkit import Chem

    payload = pickle.loads(Path(path).read_bytes())
    if isinstance(payload, tuple) and payload:
        payload = payload[0]
    if not isinstance(payload, Chem.Mol):
        raise ValueError(f"pickle did not contain RDKit Mol: {path}")
    return payload


def mol_heavy_coords(mol: Any) -> np.ndarray:
    conf = mol.GetConformer()
    coords = []
    for atom in mol.GetAtoms():
        if atom.GetAtomicNum() > 1:
            pos = conf.GetAtomPosition(atom.GetIdx())
            coords.append([float(pos.x), float(pos.y), float(pos.z)])
    return np.asarray(coords, dtype=np.float64)


def write_sdf_mol(mol: Any, path: Path, name: str | None = None) -> None:
    from rdkit import Chem

    copy = Chem.Mol(mol)
    if name is not None:
        copy.SetProp("_Name", str(name))
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = Chem.SDWriter(str(path))
    writer.write(copy)
    writer.close()


def write_sdf_coords(
    template_mol: Any,
    coordinates: Sequence[Sequence[float]],
    path: Path,
    name: str | None = None,
) -> None:
    from rdkit import Chem

    mol = Chem.Mol(template_mol)
    if name is not None:
        mol.SetProp("_Name", str(name))
    conf = mol.GetConformer()
    for index, xyz in enumerate(coordinates):
        conf.SetAtomPosition(
            int(index), (float(xyz[0]), float(xyz[1]), float(xyz[2]))
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = Chem.SDWriter(str(path))
    writer.write(mol)
    writer.close()


def deterministic_rigid_transform(
    mol: Any,
    case_id: str,
    *,
    max_translation: float = 1.5,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Deterministic rigid perturbation around ligand centroid."""
    digest = hashlib.sha256(f"step10-wave10A:{case_id}".encode("utf-8")).digest()
    u1, u2, u3, u4 = [
        int.from_bytes(digest[i : i + 4], "big") / 4294967296.0
        for i in range(16, 32, 4)
    ]
    # uniform random quaternion (Shoemake)
    r1 = math.sqrt(max(0.0, 1.0 - u1))
    r2 = math.sqrt(max(0.0, u1))
    q = [
        r1 * math.sin(2.0 * math.pi * u2),
        r1 * math.cos(2.0 * math.pi * u2),
        r2 * math.sin(2.0 * math.pi * u3),
        r2 * math.cos(2.0 * math.pi * u3),
    ]
    qx, qy, qz, qw = q
    rotation = np.asarray(
        [
            [1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy - qw * qz), 2 * (qx * qz + qw * qy)],
            [2 * (qx * qy + qw * qz), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz - qw * qx)],
            [2 * (qx * qz - qw * qy), 2 * (qy * qz + qw * qx), 1 - 2 * (qx * qx + qy * qy)],
        ],
        dtype=np.float64,
    )
    delta = np.asarray(
        [
            (int.from_bytes(digest[0:2], "big") / 65535.0) * 2.0 - 1.0,
            (int.from_bytes(digest[2:4], "big") / 65535.0) * 2.0 - 1.0,
            (int.from_bytes(digest[4:6], "big") / 65535.0) * 2.0 - 1.0,
        ],
        dtype=np.float64,
    )
    translation = delta / max(float(np.linalg.norm(delta)), 1.0e-12) * float(
        max_translation
    )
    conf = mol.GetConformer()
    coords = np.asarray(conf.GetPositions(), dtype=np.float64)
    centroid = coords.mean(axis=0)
    moved = (coords - centroid[None, :]) @ rotation.T + centroid[None, :] + translation
    return moved, {
        "rotation_quaternion_xyzw": [float(v) for v in (qx, qy, qz, qw)],
        "translation_angstrom": [float(v) for v in translation],
        "centroid_before": [float(v) for v in centroid],
        "centroid_after": [float(v) for v in moved.mean(axis=0)],
    }


def pocket_from_heavy_coords(
    heavy_coords: np.ndarray,
    *,
    padding: float = 8.0,
    min_size: float = 18.0,
) -> dict[str, list[float]]:
    lo = heavy_coords.min(axis=0)
    hi = heavy_coords.max(axis=0)
    extent = hi - lo
    center = 0.5 * (lo + hi)
    size = np.maximum(extent + 2.0 * float(padding), float(min_size))
    return {
        "center": [float(v) for v in center],
        "size": [float(v) for v in size],
    }


def symmetry_rmsd(
    template_mol_no_h: Any,
    crystal_mol_no_h: Any,
    coords: Sequence[Sequence[float]],
    heavy_indices: Sequence[int],
) -> float | None:
    Chem, rdMolAlign, _ = load_rdkit()
    try:
        mol = Chem.Mol(template_mol_no_h)
        conf = mol.GetConformer()
        for target_index, source_index in enumerate(heavy_indices):
            xyz = coords[int(source_index)]
            conf.SetAtomPosition(
                int(target_index),
                (float(xyz[0]), float(xyz[1]), float(xyz[2])),
            )
        try:
            return float(
                rdMolAlign.CalcRMS(mol, crystal_mol_no_h, maxMatches=1000)
            )
        except Exception:
            return float(
                rdMolAlign.GetBestRMS(
                    Chem.Mol(mol), Chem.Mol(crystal_mol_no_h), maxMatches=1000
                )
            )
    except Exception:
        return None


def symmetry_rmsd_mols(pose_mol: Any, crystal_mol: Any) -> float | None:
    Chem, rdMolAlign, _ = load_rdkit()
    try:
        a = Chem.RemoveHs(Chem.Mol(pose_mol))
        b = Chem.RemoveHs(Chem.Mol(crystal_mol))
        try:
            return float(rdMolAlign.CalcRMS(a, b, maxMatches=1000))
        except Exception:
            return float(rdMolAlign.GetBestRMS(Chem.Mol(a), Chem.Mol(b), maxMatches=1000))
    except Exception:
        return None


def parse_pdb_receptor_clean(
    text: str,
    *,
    keep_metals: bool = True,
) -> tuple[Any, str]:
    """Parse receptor PDB text keeping protein ATOM + metal HETATM only.

    Returns (AllAtomSystem, cleaned_pdb_text).
    """
    from betelgeuze_engine_v2.io import parse_pdb

    kept_lines = []
    for line in text.splitlines():
        if line.startswith("ATOM  "):
            kept_lines.append(line)
            continue
        if line.startswith("HETATM") and keep_metals:
            elem = line[76:78].strip().upper()
            if not elem:
                name = line[12:16].strip()
                letters = "".join(c for c in name if c.isalpha()).upper()
                elem = letters[:2] if letters[:2] in METAL_ELEMENTS else letters[:1]
            if elem in METAL_ELEMENTS and elem != "HG":
                kept_lines.append(line)
    cleaned = "\n".join(kept_lines) + "\n"
    # write to a temporary-free parse using the public parser with explicit altloc policy
    parsed = parse_pdb(
        cleaned,
        source_id="step10-clean-receptor",
        backend="numpy",
        altloc_policy="highest_occupancy",
        connectivity_policy="record_unrepresented",
    )
    return parsed, cleaned


def write_all_atom_pdb(system: Any, out_path: Path) -> None:
    from betelgeuze_engine_v2._array_backend import to_numpy

    coords = np.asarray(to_numpy(system.coordinates[0], dtype=np.float64))
    lines = []
    for atom in system.atoms:
        residue = system.residues[int(atom.residue_index)]
        chain = system.chains[int(residue.chain_index)].chain_id
        name = str(atom.name).strip()
        name_field = f"{name:<4s}" if len(name) <= 4 else name[:4]
        record = (
            "ATOM  "
            if str(residue.entity_type).strip().lower() == "polymer"
            else "HETATM"
        )
        elem = str(atom.element).strip().upper()
        x, y, z = coords[int(atom.index)]
        line = (
            f"{record}{int(atom.index) + 1:5d} {name_field} "
            f"{str(residue.name):>3s} {str(chain)[:1]:1s}{int(residue.sequence_number):4d}    "
            f"{float(x):8.3f}{float(y):8.3f}{float(z):8.3f}  "
            f"1.00  0.00          {elem:>2s}  "
        )
        lines.append(line)
    lines.append("END")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def prepare_scoring_context(
    receptor_pdb: Path,
    ligand_sdf: Path,
    pocket: Mapping[str, Any],
    *,
    config: Any | None = None,
    metal_coordination: bool = False,
    keep_binding_waters: bool = False,
):
    from betelgeuze_app import docking_pipeline as dp
    from betelgeuze_engine_v2.docking.scorer_v2 import (
        ScorerV2Config,
        ScorerV2Session,
    )

    rec = dp._load_structure(receptor_pdb, "receptor", backend="numpy")
    lig = dp._load_structure(ligand_sdf, "ligand", backend="numpy")
    pdef = dp._parse_pocket(
        dict(pocket),
        np.asarray(lig.coordinates_np[0], dtype=np.float64),
        [str(a.element) for a in lig.atoms],
    )
    recf, ligp, _meta = dp.prepare_scoring_systems(rec, lig, pocket=pdef)
    rec_crop, _crop = dp.crop_receptor_to_pocket(
        recf,
        pdef,
        pair_cutoff_angstrom=float(
            getattr(dp, "MAX_SCORER_PAIR_CUTOFF_ANGSTROM", 8.0)
        ),
        margin_angstrom=4.0,
    )
    rotors = dp.detect_ligand_rotors(ligp)
    cfg = config or ScorerV2Config(
        metal_coordination=bool(metal_coordination),
        keep_binding_waters=bool(keep_binding_waters),
    )
    session = ScorerV2Session(
        rec_crop, ligp, pdef["center"], pdef["size"], rotors=rotors, config=cfg
    )
    return rec_crop, ligp, session, rotors, pdef


def scoring_b0_r35(
    receptor_pdb: Path,
    ligand_sdf: Path,
    pocket: Mapping[str, Any],
    coordinates: Sequence[Sequence[float]] | None = None,
) -> dict[str, Any]:
    """Compute B0 and R3.5-MC-B0 crystal-pose scores using pipeline modules."""
    from betelgeuze_engine_v2.docking.rescorer_r2 import (
        R2ComplexContext,
        compute_pose_raw_features,
        load_rescorer_r2_model,
        normalize_complex_features,
    )
    from betelgeuze_engine_v2.docking.rescorer_r3_pair_nn import (
        build_pair_context,
        extract_pair_geometry,
        load_rescorer_r3_model,
    )

    rec_crop, ligp, session, _rotors, _pdef = prepare_scoring_context(
        receptor_pdb, ligand_sdf, pocket
    )
    coords = (
        np.asarray(ligp.coordinates_np[0], dtype=np.float64)
        if coordinates is None
        else np.asarray(coordinates, dtype=np.float64)
    )
    terms = session.score_terms(coords)
    b0 = float(terms["total_score"])
    r2_ctx = R2ComplexContext.from_prepared(
        rec_crop,
        ligp,
        session,
        ligand_reference_coordinates=coords,
    )
    raw = compute_pose_raw_features(r2_ctx, coords, terms)
    feature_matrix = normalize_complex_features([raw], [True])
    r2_model = load_rescorer_r2_model("default")
    r2_delta = float(r2_model.predict(feature_matrix)[0]) if r2_model is not None else 0.0
    r3_pctx = build_pair_context(r2_ctx)
    geom = extract_pair_geometry(r2_ctx, r3_pctx, coords)
    r3_model = load_rescorer_r3_model("r35")
    r3_delta = (
        float(
            r3_model.predict_geometry(
                [geom], r2_features=feature_matrix
            )[0]
        )
        if r3_model is not None
        else 0.0
    )
    return {
        "B0": b0,
        "R2_delta": r2_delta,
        "R2_score": b0 + r2_delta,
        "R35_delta": r3_delta,
        "R3_5_MC_B0": b0 + r3_delta,
        "score_terms": {
            str(k): float(v)
            for k, v in terms.items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)
        },
    }


def smina_score_only(receptor_pdb: Path, ligand_sdf: Path) -> tuple[float | None, str]:
    command = [
        str(SMINA_BIN),
        "-r",
        str(receptor_pdb),
        "-l",
        str(ligand_sdf),
        "--score_only",
        "--scoring",
        "vina",
        "--cpu",
        "4",
    ]
    proc = subprocess.run(
        command, capture_output=True, text=True, timeout=180
    )
    if proc.returncode != 0:
        return None, proc.stderr[-1000:] or proc.stdout[-1000:]
    for line in proc.stdout.splitlines():
        if line.strip().startswith("Affinity:"):
            try:
                return float(line.split(":", 1)[1].split()[0]), ""
            except Exception:
                pass
    return None, proc.stdout[-1000:]


def parse_smina_output_sdf(path: Path) -> list[dict[str, Any]]:
    Chem, _, _ = load_rdkit()
    supplier = Chem.SDMolSupplier(str(path), removeHs=False, sanitize=True)
    poses = []
    for index, mol in enumerate(supplier):
        if mol is None:
            continue
        score = None
        for prop in ("minimizedAffinity", "Affinity", "energy"):
            if mol.HasProp(prop):
                try:
                    score = float(mol.GetProp(prop))
                    break
                except Exception:
                    pass
        poses.append(
            {
                "rank": index + 1,
                "score": score,
                "mol": mol,
            }
        )
    return poses


def get_posebusters():
    from posebusters import PoseBusters

    return PoseBusters(config="redock")


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"true", "1", "yes"}


def audit_poses_with_pb(
    sdf_path: Path,
    crystal_sdf: Path,
    receptor_pdb: Path,
) -> tuple[dict[int, tuple[bool, list[str]]], float]:
    started = time.perf_counter()
    try:
        frame = get_posebusters().bust(
            [str(sdf_path)], str(crystal_sdf), str(receptor_pdb)
        )
        audited = {}
        for index in range(len(frame.index)):
            row = frame.iloc[index]
            fails = [
                str(col)
                for col in frame.columns
                if not str(col).lower().startswith("rmsd_")
                and not _as_bool(row[col])
            ]
            audited[index] = (len(fails) == 0, fails)
        return audited, time.perf_counter() - started
    except Exception:
        return {}, time.perf_counter() - started


def parse_r35_rows(path: Path) -> list[dict[str, Any]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return list(data.get("rows", []))


def load_lit_pcba_smiles(target: str) -> dict[str, str]:
    """Load SMILES map from extracted Gold T/V std smi files if present."""
    base = Path("/tmp/step10_wave10A/w1/lit_pcba_smiles/LIT_PCBA_AVE_docked_released/Gold") / target
    mapping: dict[str, str] = {}
    for name in ("ligands_T_std.smi", "ligands_V_std.smi"):
        path = base / name
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) >= 2:
                mapping[str(parts[1]).strip()] = str(parts[0]).strip()
    return mapping


def write_json_md(
    report: Mapping[str, Any],
    markdown: str,
    json_path: Path,
    md_path: Path,
) -> None:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    md_path.write_text(markdown, encoding="utf-8")
