"""Step 12 Track 1 unit tests for ligand bond inference, MMFF segfault guard, and ring strain filter."""

from __future__ import annotations

import math
import subprocess
import sys
from pathlib import Path

import pytest

from betelgeuze_app import docking_conformers as dc
from betelgeuze_app.docking_prep import infer_ligand_bonds, prepare_ligand_chemistry
from betelgeuze_engine_v2.io.sdf_policy import parse_sdf_v2000


def _make_v2000_sdf(
    atoms: list[tuple[float, float, float, str]],
    bonds: list[tuple[int, int, int]],
    name: str = "synthetic",
) -> str:
    lines = [
        name,
        "  step12_t1",
        "",
        f"{len(atoms):3d}{len(bonds):3d}  0  0  0  0            999 V2000",
    ]
    for x, y, z, elem in atoms:
        lines.append(
            f"{x:10.4f}{y:10.4f}{z:10.4f} {elem:<3s} 0  0  0  0  0  0  0  0  0  0  0  0"
        )
    for i, j, order in bonds:
        lines.append(f"{i + 1:3d}{j + 1:3d}{order:3d}  0")
    lines.extend(["M  END", "$$$$", ""])
    return "\n".join(lines)


def test_connected_sdf_with_close_hydrogens_preserves_bonds_without_spurious_h_h() -> None:
    """Explicit connected SDF bonds must be preserved without fabricating H-H bonds."""
    # Two hydrogens 0.72 A apart (within H-H covalent threshold) on an already-connected ethane-like fragment.
    sdf = _make_v2000_sdf(
        atoms=[
            (0.0, 0.0, 0.0, "C"),
            (1.5, 0.0, 0.0, "C"),
            (0.4, 0.9, 0.0, "H"),
            (1.12, 0.9, 0.0, "H"),
        ],
        bonds=[(0, 1, 1), (0, 2, 1), (1, 3, 1)],
        name="close_h_connected",
    )
    ligand = parse_sdf_v2000(sdf, source_id="close_h_connected", backend="numpy")
    repaired, info = infer_ligand_bonds(ligand)
    assert info["bond_source"] == "existing"
    assert info["inferred_bond_count"] == 0
    assert info["bond_count"] == 3
    assert info["disconnected_components_before"] == 1
    assert info["disconnected_components_after"] == 1
    pairs = {tuple(sorted((int(b.atom_i), int(b.atom_j)))) for b in repaired.bonds}
    assert pairs == {(0, 1), (0, 2), (1, 3)}
    assert (2, 3) not in pairs

    # Hydrogen degree stays 1 through prepare_ligand_chemistry
    prepped, _ = prepare_ligand_chemistry(repaired, bond_info=info)
    h_deg = {idx: 0 for idx, atom in enumerate(prepped.atoms) if atom.element.upper() == "H"}
    for bond in prepped.bonds:
        if bond.atom_i in h_deg:
            h_deg[bond.atom_i] += 1
        if bond.atom_j in h_deg:
            h_deg[bond.atom_j] += 1
    assert h_deg == {2: 1, 3: 1}


def test_disconnected_h_bridging_never_infers_h_h_or_hypervalent_h() -> None:
    """Disconnected H atoms must bridge to nearest non-H heavy atom and never form H-H or degree>1 H."""
    # C0-C1 bonded; H2 near C1 (1.05 A); H3 isolated at 1.75 A from C1 and 0.70 A from H2.
    sdf = _make_v2000_sdf(
        atoms=[
            (-0.70, 0.0, 0.0, "C"),
            (0.80, 0.0, 0.0, "C"),
            (1.85, 0.0, 0.0, "H"),
            (2.55, 0.0, 0.0, "H"),
        ],
        bonds=[(0, 1, 1)],
        name="isolated_h_bridge",
    )
    ligand = parse_sdf_v2000(sdf, source_id="isolated_h_bridge", backend="numpy")
    repaired, info = infer_ligand_bonds(ligand)
    assert info["bond_source"] == "existing_plus_inferred"
    assert info["disconnected_components_after"] == 1
    pairs = {tuple(sorted((int(b.atom_i), int(b.atom_j)))) for b in repaired.bonds}
    assert (2, 3) not in pairs
    assert pairs == {(0, 1), (1, 2), (1, 3)}

    # Already-bonded H must not receive a second bond when bridging a disconnected heavy atom.
    sdf_heavy_bridge = _make_v2000_sdf(
        atoms=[
            (-1.5, 0.0, 0.0, "C"),
            (0.0, 0.0, 0.0, "C"),
            (1.0, 0.0, 0.0, "H"),
            (2.0, 0.0, 0.0, "C"),
        ],
        bonds=[(0, 1, 1), (1, 2, 1)],
        name="bonded_h_no_second_bond",
    )
    lig2 = parse_sdf_v2000(sdf_heavy_bridge, source_id="bonded_h_no_second_bond", backend="numpy")
    repaired2, info2 = infer_ligand_bonds(lig2)
    assert info2["disconnected_components_after"] == 1
    pairs2 = {tuple(sorted((int(b.atom_i), int(b.atom_j)))) for b in repaired2.bonds}
    assert (2, 3) not in pairs2
    assert (1, 3) in pairs2


def test_hypervalent_h_subprocess_no_segfault() -> None:
    """Deliberately malformed valence-2 H must never crash RDKit MMFF/UFF with SIGSEGV."""
    repo_root = Path(__file__).resolve().parents[2]
    script = r"""
import sys
import numpy as np
from rdkit import Chem
from rdkit.Chem import AllChem
from betelgeuze_app import docking_conformers as dc
from betelgeuze_engine_v2.io.sdf_policy import parse_sdf_v2000
from betelgeuze_engine_v2.io.pdb import parse_pdb
from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Session, ScorerV2Config
from betelgeuze_engine_v2.docking.rescorer_r2 import R2ComplexContext, _mmff_single_point

# Build deliberately malformed ligand where atom #2 (H) has degree 2 (bonded to both C0 and C1)
sdf = "\n".join([
    "bad_h", "  test", "",
    "  3  2  0  0  0  0            999 V2000",
    "    0.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0",
    "    2.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0",
    "    1.0000    0.0000    0.0000 H   0  0  0  0  0  0  0  0  0  0  0  0",
    "  1  3  1  0",
    "  2  3  1  0",
    "M  END", "$$$$", "",
])
lig = parse_sdf_v2000(sdf, source_id="bad_h", backend="numpy")
coords = np.asarray(lig.coordinates_np[0], dtype=np.float64)
raw = dc._build_rdkit_molecule(Chem, lig, coords)
san = dc._sanitize_rdkit_molecule(Chem, raw)
assert dc._rdkit_molecule_is_forcefield_safe(Chem, san) is False
energies, method = dc._optimize_rdkit_conformers(Chem, AllChem, san)
assert method == "none"
assert len(energies) == 1 and np.isnan(energies[0])

# Also exercise R2ComplexContext.from_prepared and _mmff_single_point
rec_pdb = "\n".join([
    "ATOM      1  CA  ALA A   1       6.000   0.000   0.000  1.00 20.00           C  ",
    "ATOM      2  N   ALA A   1       7.450   0.000   0.000  1.00 20.00           N  ",
    "ATOM      3  C   ALA A   1       5.300   1.300   0.000  1.00 20.00           C  ",
    "ATOM      4  O   ALA A   1       5.300   2.500   0.000  1.00 20.00           O  ",
    "END", "",
])
rec = parse_pdb(rec_pdb, source_id="mini_rec", backend="numpy")
sess = ScorerV2Session(rec, lig, [1.0, 0.0, 0.0], [18.0, 18.0, 18.0], rotors=(), config=ScorerV2Config())
ctx = R2ComplexContext.from_prepared(rec, lig, sess, ligand_reference_coordinates=coords)
assert ctx.mmff_available is False
assert ctx.rdkit_ff is None
sp = _mmff_single_point(ctx, coords)
assert np.isnan(sp)
print("NO_SEGFAULT_OK")
"""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"rc={proc.returncode} stderr={proc.stderr}"
    assert "NO_SEGFAULT_OK" in proc.stdout


def test_ring_conformer_strain_filter_rejects_high_strain_conformers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Generated ring conformers >15 kcal/mol above base must be rejected while keeping input #0."""
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles("C1CCCCC1"))
    assert AllChem.EmbedMolecule(mol, randomSeed=7) == 0
    AllChem.UFFOptimizeMolecule(mol)
    sdf_block = Chem.MolToMolBlock(mol) + "$$$$\n"
    ligand = parse_sdf_v2000(sdf_block, source_id="cyclohexane", backend="numpy")
    base_coords = ligand.coordinates_np[0].copy()

    monkeypatch.setattr(
        dc,
        "_rdkit_single_point_energy",
        lambda Chem_mod, AllChem_mod, molecule, *, preferred=None: (0.0, "mmff"),
    )

    def _fake_high_strain_opt(Chem_mod, AllChem_mod, molecule):
        count = int(molecule.GetNumConformers())
        return [55.35] * count, "mmff"

    monkeypatch.setattr(dc, "_optimize_rdkit_conformers", _fake_high_strain_opt)
    monkeypatch.setattr(dc, "_kabsch_aligned_rmsd", lambda *args, **kwargs: 2.0)

    confs, summary = dc.generate_lightweight_ring_conformers(
        ligand,
        base_coords,
        max_conformers=3,
        seed=7,
        max_attempts=2,
    )
    assert len(confs) == 1
    assert summary["strain_filter_threshold_kcal_mol"] == 15.0
    assert summary["strain_rejected_count"] >= 1
    assert all(math.isfinite(e) and e <= 15.0 for e in summary["energies"])

    # Verify low-strain conformers (<= 15.0 kcal/mol) are still accepted
    def _fake_low_strain_opt(Chem_mod, AllChem_mod, molecule):
        count = int(molecule.GetNumConformers())
        return [4.5] * count, "mmff"

    monkeypatch.setattr(dc, "_optimize_rdkit_conformers", _fake_low_strain_opt)
    confs_ok, summary_ok = dc.generate_lightweight_ring_conformers(
        ligand,
        base_coords,
        max_conformers=3,
        seed=7,
        max_attempts=2,
    )
    assert summary_ok["strain_rejected_count"] == 0
    assert len(confs_ok) >= 2


def test_ring_conformer_strain_filter_exact_boundary_and_fail_closed_edge_cases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S12-T1-02/06: exact 15.0 accepted, 15.01 rejected, non-finite or mismatched FF rejected."""
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles("C1CCCCC1"))
    assert AllChem.EmbedMolecule(mol, randomSeed=7) == 0
    AllChem.UFFOptimizeMolecule(mol)
    sdf_block = Chem.MolToMolBlock(mol) + "$$$$\n"
    ligand = parse_sdf_v2000(sdf_block, source_id="cyclohexane_edge", backend="numpy")
    base_coords = ligand.coordinates_np[0].copy()

    monkeypatch.setattr(dc, "_kabsch_aligned_rmsd", lambda *args, **kwargs: 2.0)

    # 1. Exact boundary 15.0 kcal/mol above base_energy=10.0 -> accepted
    monkeypatch.setattr(
        dc,
        "_rdkit_single_point_energy",
        lambda Chem_mod, AllChem_mod, molecule, *, preferred=None: (10.0, "mmff"),
    )
    monkeypatch.setattr(
        dc,
        "_optimize_rdkit_conformers",
        lambda Chem_mod, AllChem_mod, molecule: ([25.0] * int(molecule.GetNumConformers()), "mmff"),
    )
    confs_eq, sum_eq = dc.generate_lightweight_ring_conformers(
        ligand, base_coords, max_conformers=2, seed=7, max_attempts=1
    )
    assert sum_eq["strain_rejected_count"] == 0
    assert len(confs_eq) == 2

    # 2. Just above boundary (25.01 > 10.0 + 15.0) -> rejected
    monkeypatch.setattr(
        dc,
        "_optimize_rdkit_conformers",
        lambda Chem_mod, AllChem_mod, molecule: ([25.01] * int(molecule.GetNumConformers()), "mmff"),
    )
    confs_gt, sum_gt = dc.generate_lightweight_ring_conformers(
        ligand, base_coords, max_conformers=2, seed=7, max_attempts=1
    )
    assert sum_gt["strain_rejected_count"] >= 1
    assert len(confs_gt) == 1

    # 3. Non-finite base_energy -> MUST reject all generated candidates (never bypass filter)
    monkeypatch.setattr(
        dc,
        "_rdkit_single_point_energy",
        lambda Chem_mod, AllChem_mod, molecule, *, preferred=None: (float("nan"), "none"),
    )
    monkeypatch.setattr(
        dc,
        "_optimize_rdkit_conformers",
        lambda Chem_mod, AllChem_mod, molecule: ([1.0] * int(molecule.GetNumConformers()), "mmff"),
    )
    confs_nan_base, sum_nan_base = dc.generate_lightweight_ring_conformers(
        ligand, base_coords, max_conformers=2, seed=7, max_attempts=1
    )
    assert sum_nan_base["strain_rejected_count"] >= 1
    assert len(confs_nan_base) == 1

    # 4. Force-field mismatch (base stays mmff, candidate optimized with uff and base uff fails) -> rejected
    def _mmff_only_base(Chem_mod, AllChem_mod, molecule, *, preferred=None):
        if preferred == "uff":
            return float("nan"), "none"
        return 5.0, "mmff"

    monkeypatch.setattr(dc, "_rdkit_single_point_energy", _mmff_only_base)
    monkeypatch.setattr(
        dc,
        "_optimize_rdkit_conformers",
        lambda Chem_mod, AllChem_mod, molecule: ([5.0] * int(molecule.GetNumConformers()), "uff"),
    )
    confs_mismatch, sum_mismatch = dc.generate_lightweight_ring_conformers(
        ligand, base_coords, max_conformers=2, seed=7, max_attempts=1
    )
    assert sum_mismatch["strain_rejected_count"] >= 1
    assert len(confs_mismatch) == 1

    # 5. Non-finite candidate energy -> rejected (never stored as 0.0)
    monkeypatch.setattr(
        dc,
        "_rdkit_single_point_energy",
        lambda Chem_mod, AllChem_mod, molecule, *, preferred=None: (5.0, "mmff"),
    )
    monkeypatch.setattr(
        dc,
        "_optimize_rdkit_conformers",
        lambda Chem_mod, AllChem_mod, molecule: ([float("nan")] * int(molecule.GetNumConformers()), "mmff"),
    )
    confs_nan_cand, sum_nan_cand = dc.generate_lightweight_ring_conformers(
        ligand, base_coords, max_conformers=2, seed=7, max_attempts=1
    )
    assert sum_nan_cand["strain_rejected_count"] >= 1
    assert len(confs_nan_cand) == 1


def test_infer_ligand_bonds_single_atom_and_disconnected_salt_fail_closed() -> None:
    """S12-T1-06: single-atom ligand passes cleanly; far disconnected salt fails closed."""
    single_sdf = _make_v2000_sdf([(0.0, 0.0, 0.0, "C")], [], name="single_atom")
    single_lig = parse_sdf_v2000(single_sdf, source_id="single_atom", backend="numpy")
    repaired, info = infer_ligand_bonds(single_lig)
    assert info["bond_count"] == 0
    assert info["disconnected_components_after"] == 1
    assert len(repaired.bonds) == 0

    # Disconnected salt > 3.5 A apart must fail closed
    salt_sdf = _make_v2000_sdf(
        [(0.0, 0.0, 0.0, "C"), (1.5, 0.0, 0.0, "C"), (10.0, 0.0, 0.0, "NA")],
        [(0, 1, 1)],
        name="disconnected_salt",
    )
    salt_lig = parse_sdf_v2000(salt_sdf, source_id="disconnected_salt", backend="numpy")
    with pytest.raises(ValueError, match="connected"):
        infer_ligand_bonds(salt_lig)
