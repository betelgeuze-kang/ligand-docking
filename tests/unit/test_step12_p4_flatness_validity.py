"""Step 12 Phase 4 W3: PoseBusters-aligned flat-system SVD planarity tests."""
from __future__ import annotations

from pathlib import Path
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_app import docking_conformers as dc  # noqa: E402
from betelgeuze_engine_v2.docking.p0_validity import diagnostics  # noqa: E402
from betelgeuze_engine_v2.docking.p0_validity import stereochemistry  # noqa: E402
from betelgeuze_engine_v2.io import parse_sdf_v2000  # noqa: E402


def _planar_ligand(smiles: str):
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
    assert AllChem.EmbedMolecule(mol, randomSeed=7) == 0
    AllChem.UFFOptimizeMolecule(mol, maxIters=200)
    conf = mol.GetConformer()
    all_coords = np.asarray(
        [
            [
                float(conf.GetAtomPosition(index).x),
                float(conf.GetAtomPosition(index).y),
                float(conf.GetAtomPosition(index).z),
            ]
            for index in range(mol.GetNumAtoms())
        ],
        dtype=np.float64,
    )
    heavy = [
        index
        for index in range(mol.GetNumAtoms())
        if int(mol.GetAtomWithIdx(index).GetAtomicNum()) > 1
    ]
    heavy_coords = all_coords[heavy]
    centroid = heavy_coords.mean(axis=0)
    _, _, vh = np.linalg.svd(
        heavy_coords - centroid, full_matrices=False
    )
    normal = vh[-1]
    helper = (
        np.asarray([1.0, 0.0, 0.0])
        if abs(float(normal[0])) < 0.9
        else np.asarray([0.0, 1.0, 0.0])
    )
    x_axis = np.cross(helper, normal)
    x_axis = x_axis / np.linalg.norm(x_axis)
    y_axis = np.cross(normal, x_axis)
    rotation = np.vstack([x_axis, y_axis, normal])
    aligned = (all_coords - centroid) @ rotation.T
    for index, row in enumerate(aligned.tolist()):
        conf.SetAtomPosition(index, (row[0], row[1], row[2]))
    sdf = Chem.MolToMolBlock(mol) + "$$$$\n"
    ligand = parse_sdf_v2000(sdf, source_id=f"flat_{smiles}")
    coords = np.asarray(ligand.coordinates[0], dtype=np.float64)
    return ligand, coords, mol


def _twist_flat_system(ligand, coords: np.ndarray, delta: float) -> np.ndarray:
    moved = {0}
    for bond in ligand.bonds:
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        if first == 0 and str(ligand.atoms[second].element).upper() in {"H", "D"}:
            moved.add(second)
        elif second == 0 and str(ligand.atoms[first].element).upper() in {"H", "D"}:
            moved.add(first)
    twisted = coords.copy()
    for index in moved:
        twisted[index, 2] += float(delta)
    return twisted


def _diagnose_with_reference(
    ligand,
    reference_coords: np.ndarray,
    pose_coords: np.ndarray,
    *,
    algorithm: str,
):
    profile = stereochemistry.derive_stereochemistry_reference(
        ligand, reference_coords
    )
    receptor = np.asarray(
        [[20.0, 0.0, 0.0], [20.0, 3.0, 0.0]], dtype=np.float64
    )
    return diagnostics.diagnose_pose(
        pose_coords,
        [str(atom.element) for atom in ligand.atoms],
        receptor,
        ["C", "C"],
        bond_pairs=tuple(
            (int(bond.atom_i), int(bond.atom_j)) for bond in ligand.bonds
        ),
        algorithm=algorithm,
        reference_ligand_system=ligand,
        reference_ligand_coordinates=reference_coords,
        reference_stereochemistry_profile=profile,
    )


@pytest.mark.parametrize(
    "smiles",
    ["c1ccccc1", "c1cc[nH]c1", "c1ccoc1", "CC(C)=C(C)C"],
)
def test_flat_aromatic_rings_and_tetrasubstituted_alkene_pass(smiles):
    ligand, coords, _ = _planar_ligand(smiles)
    diagnostic = _diagnose_with_reference(
        ligand, coords, coords, algorithm="sparse"
    )
    assert diagnostic.flatness_checked is True
    assert diagnostic.flatness_passed is True
    assert diagnostic.flatness_systems_checked >= 1
    assert diagnostic.flatness_systems_passed == diagnostic.flatness_systems_checked
    assert diagnostic.flatness_max_distance_angstrom is not None
    assert diagnostic.flatness_max_distance_angstrom < 0.05
    assert diagnostic.checks["flat_systems_planar"] is True
    assert diagnostic.evaluated_checks["flat_systems_planar"] is True
    assert "nonplanar_flat_system" not in diagnostic.blockers
    assert diagnostic.valid is True


@pytest.mark.parametrize("algorithm", ["sparse", "brute_force"])
@pytest.mark.parametrize("smiles", ["CC(C)=C(C)C", "c1ccccc1"])
def test_twisted_alkene_and_puckered_benzene_fail_flatness(
    algorithm, smiles
):
    ligand, coords, _ = _planar_ligand(smiles)
    twisted = _twist_flat_system(ligand, coords, 1.20)
    diagnostic = _diagnose_with_reference(
        ligand, coords, twisted, algorithm=algorithm
    )
    assert diagnostic.flatness_checked is True
    assert diagnostic.flatness_passed is False
    assert diagnostic.flatness_max_distance_angstrom is not None
    assert diagnostic.flatness_max_distance_angstrom > 0.25
    assert diagnostic.flatness_systems_passed < diagnostic.flatness_systems_checked
    assert diagnostic.checks["flat_systems_planar"] is False
    assert diagnostic.evaluated_checks["flat_systems_planar"] is True
    assert "nonplanar_flat_system" in diagnostic.blockers
    assert diagnostic.valid is False


def test_flatness_helper_se3_reflection_and_sign_invariance():
    ligand, coords, _ = _planar_ligand("CC(C)=C(C)C")
    profile = stereochemistry.derive_stereochemistry_reference(ligand, coords)
    template = profile["template"]
    twisted = _twist_flat_system(ligand, coords, 1.20)
    original = diagnostics.evaluate_flat_systems_planarity(template, twisted)
    assert original["checked"] is True
    assert original["passed"] is False
    assert original["max_distance_angstrom"] > 0.25

    rng = np.random.default_rng(42)
    random_matrix = rng.normal(size=(3, 3))
    q, r = np.linalg.qr(random_matrix)
    q = q @ np.diag(np.sign(np.diag(r)))
    if np.linalg.det(q) < 0.0:
        q[:, 0] *= -1.0
    translation = np.asarray([7.0, -3.5, 2.25], dtype=np.float64)
    rotated = twisted @ q.T + translation
    reflected = -twisted
    for transformed in (rotated, reflected):
        result = diagnostics.evaluate_flat_systems_planarity(
            template, transformed
        )
        assert result["checked"] is True
        assert result["passed"] is False
        assert abs(
            result["max_distance_angstrom"]
            - original["max_distance_angstrom"]
        ) < 1.0e-12


def test_flatness_policy_binding_and_fingerprint(monkeypatch):
    assert diagnostics.FLAT_SYSTEM_SMARTS == {
        "aromatic_5_membered_rings_sp2": (
            "[ar5^2]1[ar5^2][ar5^2][ar5^2][ar5^2]1"
        ),
        "aromatic_6_membered_rings_sp2": (
            "[ar6^2]1[ar6^2][ar6^2][ar6^2][ar6^2][ar6^2]1"
        ),
        "trigonal_planar_double_bonds": (
            "[C;X3;^2](*)(*)=[C;X3;^2](*)(*)"
        ),
    }
    assert diagnostics.FLAT_SYSTEM_THRESHOLD_ANGSTROM == 0.25
    assert diagnostics.FLAT_SYSTEM_RULE == (
        "posebusters_flat_systems_svd_max_abs_distance_le_0.25A"
    )
    config = diagnostics.ValidityDiagnosticConfig()
    original_fingerprint = config.fingerprint_sha256
    for document in (config._body(), config.to_dict()):
        assert document["flatness_threshold_angstrom"] == 0.25
        assert document["flatness_rule"] == diagnostics.FLAT_SYSTEM_RULE
    monkeypatch.setattr(
        diagnostics, "FLAT_SYSTEM_THRESHOLD_ANGSTROM", 0.10
    )
    changed_threshold = diagnostics.ValidityDiagnosticConfig()
    assert changed_threshold.fingerprint_sha256 != original_fingerprint
    assert changed_threshold.to_dict()["flatness_threshold_angstrom"] == 0.10
    threshold_fingerprint = changed_threshold.fingerprint_sha256
    monkeypatch.setattr(
        diagnostics, "FLAT_SYSTEM_RULE", "test_flatness_rule"
    )
    changed_rule = diagnostics.ValidityDiagnosticConfig()
    assert changed_rule.fingerprint_sha256 not in {
        original_fingerprint,
        threshold_fingerprint,
    }
    assert changed_rule.to_dict()["flatness_rule"] == "test_flatness_rule"


def test_backward_compatibility_without_reference_system():
    ligand, coords, _ = _planar_ligand("CC(C)=C(C)C")
    twisted = _twist_flat_system(ligand, coords, 1.20)
    receptor = np.asarray(
        [[20.0, 0.0, 0.0], [20.0, 3.0, 0.0]], dtype=np.float64
    )
    diagnostic = diagnostics.diagnose_pose(
        twisted,
        [str(atom.element) for atom in ligand.atoms],
        receptor,
        ["C", "C"],
        bond_pairs=tuple(
            (int(bond.atom_i), int(bond.atom_j)) for bond in ligand.bonds
        ),
        algorithm="sparse",
    )
    assert diagnostic.flatness_checked is False
    assert diagnostic.flatness_passed is None
    assert diagnostic.flatness_systems_checked == 0
    assert diagnostic.flatness_max_distance_angstrom is None
    assert "flat_systems_planar" not in diagnostic.checks
    assert "flat_systems_planar" not in diagnostic.evaluated_checks
    assert "nonplanar_flat_system" not in diagnostic.blockers
    payload = diagnostic.to_dict()
    assert payload["flatness_checked"] is False
    assert payload["flatness_passed"] is None
    assert payload["flatness_rule"] == diagnostics.FLAT_SYSTEM_RULE


def _embedded_system(smiles: str):
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
    assert AllChem.EmbedMolecule(mol, randomSeed=7) == 0
    AllChem.UFFOptimizeMolecule(mol, maxIters=50)
    sdf = Chem.MolToMolBlock(mol) + "$$$$\n"
    ligand = parse_sdf_v2000(sdf, source_id=f"embed_{smiles}")
    return ligand, np.asarray(ligand.coordinates[0], dtype=np.float64)


def test_conformer_generators_reject_stubbed_nonplanar_and_preserve_c0():
    ring_ligand, ring_coords = _embedded_system("C1CCCCC1")
    calls = []

    def reject_flatness(template_mol, coordinates, **kwargs):
        calls.append(tuple(np.asarray(coordinates, dtype=np.float64).shape))
        return {
            "checked": True,
            "passed": False,
            "systems_checked": 1,
            "systems_passed": 0,
            "max_distance_angstrom": 0.5,
            "threshold_angstrom": 0.25,
            "rule": diagnostics.FLAT_SYSTEM_RULE,
            "error": None,
        }

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(dc, "evaluate_flat_systems_planarity", reject_flatness)
        light, light_meta = dc.generate_lightweight_ring_conformers(
            ring_ligand,
            ring_coords,
            max_conformers=3,
            seed=7,
            max_attempts=2,
        )
    assert len(light) == 1
    assert np.array_equal(np.asarray(light[0]), ring_coords)
    assert light_meta["flatness_rejected_count"] >= 1
    assert calls

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(dc, "evaluate_flat_systems_planarity", reject_flatness)
        general, general_meta = dc.generate_ligand_conformers(
            ring_ligand,
            max_conformers=4,
            seed=7,
            rmsd_threshold=0.5,
        )
    assert len(general) == 1
    assert np.array_equal(np.asarray(general[0]), ring_coords)
    assert general_meta["flatness_rejected_count"] >= 1
    assert (
        general_meta["stereochemistry_validation"]["flatness_rejected_count"]
        == general_meta["flatness_rejected_count"]
    )


def test_fallback_conformers_reject_nonplanar_and_preserve_c0():
    from rdkit.Chem import AllChem

    ligand, coords = _embedded_system("CCCC")

    def reject_flatness(template_mol, coordinates, **kwargs):
        return {"checked": True, "passed": False}

    def fail_embedding(*args, **kwargs):
        raise RuntimeError("embedding failed for fallback test")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(AllChem, "EmbedMultipleConfs", fail_embedding)
        patch.setattr(dc, "evaluate_flat_systems_planarity", reject_flatness)
        fallback_conformers, fallback_meta = dc.generate_ligand_conformers(
            ligand,
            max_conformers=4,
            seed=7,
            rmsd_threshold=0.5,
        )
    assert len(fallback_conformers) == 1
    assert np.array_equal(np.asarray(fallback_conformers[0]), coords)
    assert fallback_meta["method"] == dc._METHOD_FALLBACK
    assert fallback_meta["flatness_rejected_count"] >= 1
    assert "rdkit_unavailable_or_failed" in fallback_meta["fallback_reason"]


def test_flat_system_match_cache_is_reused():
    ligand, coords, _ = _planar_ligand("c1ccccc1")
    profile = stereochemistry.derive_stereochemistry_reference(ligand, coords)
    with diagnostics._DIAGNOSTIC_CACHE_LOCK:
        diagnostics._FLAT_SYSTEM_MATCHES_CACHE.clear()
    first = diagnostics.evaluate_flat_systems_planarity(
        profile["template"], coords
    )
    with diagnostics._DIAGNOSTIC_CACHE_LOCK:
        cached_after_first = len(diagnostics._FLAT_SYSTEM_MATCHES_CACHE)
    second = diagnostics.evaluate_flat_systems_planarity(
        profile["template"], coords.copy()
    )
    with diagnostics._DIAGNOSTIC_CACHE_LOCK:
        cached_after_second = len(diagnostics._FLAT_SYSTEM_MATCHES_CACHE)
    assert cached_after_first == 1
    assert cached_after_second == 1
    assert first == second


def test_flat_system_cache_distinguishes_permuted_atom_order():
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles("c1ccccc1C"))
    params = AllChem.ETKDGv3()
    params.randomSeed = 7
    assert AllChem.EmbedMolecule(mol, params) == 0
    AllChem.MMFFOptimizeMolecule(mol)

    # Reverse atom order: identical canonical SMILES, completely different ring indices.
    perm = list(reversed(range(mol.GetNumAtoms())))
    mol_perm = Chem.RenumberAtoms(mol, perm)

    coords_a = np.asarray(mol.GetConformer().GetPositions(), dtype=np.float64)
    coords_b = np.asarray(mol_perm.GetConformer().GetPositions(), dtype=np.float64)

    # Pucker ONLY the aromatic ring atoms of mol_perm; if cache collided with mol's indices,
    # the puckered ring in mol_perm would not be evaluated accurately.
    ring_b = list(mol_perm.GetRingInfo().AtomRings()[0])
    coords_b_puckered = coords_b.copy()
    coords_b_puckered[ring_b[0], 2] += 1.0

    with diagnostics._DIAGNOSTIC_CACHE_LOCK:
        diagnostics._FLAT_SYSTEM_MATCHES_CACHE.clear()
    res_a = diagnostics.evaluate_flat_systems_planarity(mol, coords_a)
    res_b_flat = diagnostics.evaluate_flat_systems_planarity(mol_perm, coords_b)
    res_b_bad = diagnostics.evaluate_flat_systems_planarity(mol_perm, coords_b_puckered)
    with diagnostics._DIAGNOSTIC_CACHE_LOCK:
        cache_size = len(diagnostics._FLAT_SYSTEM_MATCHES_CACHE)

    assert cache_size == 2
    assert res_a["passed"] is True
    assert res_b_flat["passed"] is True
    assert res_b_bad["passed"] is False
    assert float(res_b_bad["max_distance_angstrom"]) > 0.25


@pytest.mark.parametrize("mode", ["raises", "unchecked_error"])
def test_diagnose_pose_fails_closed_when_flatness_check_errors(
    monkeypatch, mode
):
    ligand, coords, _ = _planar_ligand("c1ccccc1")

    def broken_flatness(template_mol, coordinates, **kwargs):
        if mode == "raises":
            raise RuntimeError("simulated flatness evaluation crash")
        return {
            "checked": False,
            "passed": None,
            "systems_checked": 0,
            "systems_passed": 0,
            "max_distance_angstrom": None,
            "threshold_angstrom": 0.25,
            "rule": diagnostics.FLAT_SYSTEM_RULE,
            "error": "simulated_flatness_unavailable",
        }

    monkeypatch.setattr(
        diagnostics, "evaluate_flat_systems_planarity", broken_flatness
    )
    diagnostic = _diagnose_with_reference(
        ligand, coords, coords, algorithm="sparse"
    )
    assert diagnostic.flatness_checked is False
    assert diagnostic.flatness_error is not None
    assert diagnostic.checks["flat_systems_planar"] is False
    assert diagnostic.evaluated_checks["flat_systems_planar"] is False
    assert (
        diagnostic.not_evaluated_reasons["flat_systems_planar"]
        == "flatness_check_failed"
    )
    assert "flatness_check_failed" in diagnostic.blockers
    assert diagnostic.complete is False
    assert diagnostic.valid is False


@pytest.mark.parametrize("mode", ["raises", "unchecked_error"])
def test_conformer_generators_fail_closed_when_flatness_errors(
    monkeypatch, mode
):
    from rdkit.Chem import AllChem

    ring_ligand, ring_coords = _embedded_system("C1CCCCC1")
    chain_ligand, chain_coords = _embedded_system("CCCC")

    def broken_flatness(template_mol, coordinates, **kwargs):
        if mode == "raises":
            raise RuntimeError("simulated flatness error")
        return {
            "checked": False,
            "passed": None,
            "error": "simulated_flatness_unavailable",
        }

    monkeypatch.setattr(dc, "evaluate_flat_systems_planarity", broken_flatness)

    light, light_meta = dc.generate_lightweight_ring_conformers(
        ring_ligand,
        ring_coords,
        max_conformers=3,
        seed=7,
        max_attempts=2,
    )
    assert len(light) == 1
    assert np.array_equal(np.asarray(light[0]), ring_coords)
    assert light_meta["flatness_error_count"] >= 1
    assert light_meta["flatness_rejected_count"] >= 1
    assert light_meta["flatness_checked_count"] == 0

    general, general_meta = dc.generate_ligand_conformers(
        ring_ligand,
        max_conformers=4,
        seed=7,
        rmsd_threshold=0.5,
    )
    assert len(general) == 1
    assert np.array_equal(np.asarray(general[0]), ring_coords)
    assert general_meta["flatness_error_count"] >= 1
    assert general_meta["flatness_rejected_count"] >= 1
    assert general_meta["flatness_checked_count"] == 0
    assert (
        general_meta["stereochemistry_validation"]["flatness_error_count"]
        == general_meta["flatness_error_count"]
    )

    def fail_embedding(*args, **kwargs):
        raise RuntimeError("embedding failed for fallback test")

    monkeypatch.setattr(AllChem, "EmbedMultipleConfs", fail_embedding)
    fallback, fallback_meta = dc.generate_ligand_conformers(
        chain_ligand,
        max_conformers=4,
        seed=7,
        rmsd_threshold=0.5,
    )
    assert len(fallback) == 1
    assert np.array_equal(np.asarray(fallback[0]), chain_coords)
    assert fallback_meta["method"] == dc._METHOD_FALLBACK
    assert fallback_meta["flatness_error_count"] >= 1
    assert fallback_meta["flatness_rejected_count"] >= 1
    assert fallback_meta["flatness_checked_count"] == 0


def test_dynamic_flatness_threshold_monkeypatch_propagates(monkeypatch):
    ligand, coords, _ = _planar_ligand("c1ccccc1")
    profile = stereochemistry.derive_stereochemistry_reference(ligand, coords)
    slightly_bent = _twist_flat_system(ligand, coords, 0.05)

    default_res = diagnostics.evaluate_flat_systems_planarity(
        profile["template"], slightly_bent
    )
    assert default_res["checked"] is True
    assert default_res["passed"] is True
    assert default_res["threshold_angstrom"] == 0.25

    monkeypatch.setattr(diagnostics, "FLAT_SYSTEM_THRESHOLD_ANGSTROM", 0.001)
    strict_res = diagnostics.evaluate_flat_systems_planarity(
        profile["template"], slightly_bent
    )
    assert strict_res["checked"] is True
    assert strict_res["threshold_angstrom"] == 0.001
    assert strict_res["passed"] is False

    diag = _diagnose_with_reference(
        ligand, coords, slightly_bent, algorithm="sparse"
    )
    assert diag.flatness_threshold_angstrom == 0.001
    assert diag.flatness_passed is False
    assert "nonplanar_flat_system" in diag.blockers
    assert diag.valid is False


