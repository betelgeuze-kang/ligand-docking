"""Hotfix 3.0c: PoseBusters stereochemistry pre-validation gate for benchmark init_sdf generation.

Ensures that zero-leakage SMILES -> ETKDGv3 -> MMFF/UFF 3D initialization never admits
a stereo-inverted or double-bond-flipped ``init_sdf`` into a benchmark manifest (such as
``1y6r`` in Holdout-50). On failure, retries up to ``max_attempts`` (default 10) with
deterministic seed offsets; if all attempts fail, returns an explicit failure reason so
the caller logs and excludes the case cleanly.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from rdkit import Chem
from rdkit.Chem import AllChem


ALLOWED_BENCHMARK_ELEMENTS = frozenset({"H", "C", "N", "O", "F", "P", "S", "Cl", "Br", "I"})


def _write_v2000_sdf(mol: Chem.Mol, path: Path) -> None:
    writer = Chem.SDWriter(str(path))
    writer.SetForceV3000(False)
    writer.write(mol)
    writer.close()


def check_init_sdf_posebusters_stereo(
    init_sdf: Path | str,
    crystal_sdf: Path | str,
    receptor_pdb: Path | str,
) -> tuple[bool, dict[str, Any]]:
    """Verify ``init_sdf`` passes PoseBusters tetrahedral_chirality & double_bond_stereochemistry."""
    from posebusters import PoseBusters

    buster = PoseBusters(config="redock")
    df = buster.bust([str(init_sdf)], str(crystal_sdf), str(receptor_pdb))
    if df is None or len(df) == 0:
        return False, {"error": "posebusters_empty_result"}
    row = df.iloc[0]
    tet_ok = bool(row.get("tetrahedral_chirality", False))
    db_ok = bool(row.get("double_bond_stereochemistry", False))
    san_ok = bool(row.get("sanitization", False))
    conn_ok = bool(row.get("all_atoms_connected", False))
    passed = tet_ok and db_ok and san_ok and conn_ok
    return passed, {
        "tetrahedral_chirality": tet_ok,
        "double_bond_stereochemistry": db_ok,
        "sanitization": san_ok,
        "all_atoms_connected": conn_ok,
    }


def _embed_single_attempt(
    rebuilt_template: Chem.Mol,
    pocket_center: np.ndarray,
    seed: int,
    *,
    optimize_ff: bool = True,
) -> Chem.Mol | None:
    mol_h = Chem.AddHs(Chem.Mol(rebuilt_template))
    params = AllChem.ETKDGv3()
    params.randomSeed = int(seed)
    params.useRandomCoords = True
    params.enforceChirality = True
    rc = AllChem.EmbedMolecule(mol_h, params)
    if rc != 0:
        return None
    if optimize_ff:
        try:
            if AllChem.MMFFHasAllMoleculeParams(mol_h):
                AllChem.MMFFOptimizeMolecule(mol_h, maxIters=300)
            else:
                AllChem.UFFOptimizeMolecule(mol_h, maxIters=300)
        except Exception:
            pass
    conf = mol_h.GetConformer(0)
    coords = np.array(
        [list(conf.GetAtomPosition(i)) for i in range(mol_h.GetNumAtoms())],
        dtype=np.float64,
    )
    heavy_idx = [i for i, a in enumerate(mol_h.GetAtoms()) if a.GetAtomicNum() > 1]
    centroid = coords[heavy_idx].mean(axis=0)
    coords = coords - centroid + np.asarray(pocket_center, dtype=np.float64)
    for i in range(mol_h.GetNumAtoms()):
        conf.SetAtomPosition(i, (float(coords[i, 0]), float(coords[i, 1]), float(coords[i, 2])))
    return mol_h


def build_validated_smiles_init_ligand(
    crystal_mol: Chem.Mol,
    crystal_sdf_path: Path | str,
    receptor_pdb_path: Path | str,
    pocket_center: np.ndarray,
    *,
    base_seed: int = 2026,
    max_attempts: int = 10,
) -> tuple[Chem.Mol | None, str, str, dict[str, Any]]:
    """Build zero-leakage SMILES-init 3D ligand and validate stereo with PoseBusters.

    Retries up to ``max_attempts`` times (default 10). On later retries (>= 7),
    skips MMFF/UFF optimization in case force-field minimization flips a strained
    stereocenter. Never emits a PoseBusters-failing ``init_sdf``.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be >= 1")
    try:
        mol_no_h = Chem.RemoveHs(Chem.Mol(crystal_mol))
        Chem.SanitizeMol(mol_no_h)
    except Exception as exc:
        return None, "", f"crystal_sanitize_failed:{exc}", {"attempts": 0}

    elements = {atom.GetSymbol() for atom in mol_no_h.GetAtoms()}
    if not elements.issubset(ALLOWED_BENCHMARK_ELEMENTS):
        return (
            None,
            "",
            f"unsupported_elements:{sorted(elements - ALLOWED_BENCHMARK_ELEMENTS)}",
            {"attempts": 0},
        )
    n_heavy = mol_no_h.GetNumHeavyAtoms()
    if n_heavy < 6 or n_heavy > 60:
        return None, "", f"heavy_atom_count_out_of_range:{n_heavy}", {"attempts": 0}

    smiles = Chem.MolToSmiles(mol_no_h, isomericSmiles=True, canonical=True)
    rebuilt = Chem.MolFromSmiles(smiles)
    if rebuilt is None:
        return None, smiles, "mol_from_smiles_failed", {"attempts": 0}
    if not rebuilt.HasSubstructMatch(mol_no_h) or not mol_no_h.HasSubstructMatch(rebuilt):
        return None, smiles, "isomorphism_mismatch", {"attempts": 0}

    last_diag: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="pb_init_gate_") as td:
        tmp_sdf = Path(td) / "candidate_init.sdf"
        for attempt in range(1, int(max_attempts) + 1):
            seed = int(base_seed) + (attempt - 1) * 1009
            optimize_ff = attempt <= max(1, int(max_attempts) - 3)
            mol_h = _embed_single_attempt(
                rebuilt, pocket_center, seed=seed, optimize_ff=optimize_ff
            )
            if mol_h is None:
                last_diag = {"attempt": attempt, "error": "etkdg_embed_failed"}
                continue
            _write_v2000_sdf(mol_h, tmp_sdf)
            ok, diag = check_init_sdf_posebusters_stereo(
                tmp_sdf, crystal_sdf_path, receptor_pdb_path
            )
            last_diag = {"attempt": attempt, "seed": seed, "optimize_ff": optimize_ff, **diag}
            if ok:
                return mol_h, smiles, "ok", last_diag

    return (
        None,
        smiles,
        f"posebusters_init_stereo_failed_after_{max_attempts}_attempts",
        last_diag,
    )
