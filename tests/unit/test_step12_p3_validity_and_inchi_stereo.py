"""Step 12 Phase 3 W3: H-H p0 validity exemption and 3D InChI stereo gate tests."""
from __future__ import annotations

import math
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


def _diagnose_hh(
    *,
    algorithm: str,
    ligand_h_element: str = "H",
    receptor_element: str = "H",
    distance: float = 0.95,
    ligand_heavy_element: str | None = "O",
    ligand_heavy_coord: tuple[float, float, float] = (0.0, 0.0, 0.0),
    ligand_h_coord: tuple[float, float, float] = (1.0, 0.0, 0.0),
    bonds: tuple[tuple[int, int], ...] = ((0, 1),),
    config: diagnostics.ValidityDiagnosticConfig | None = None,
):
    if ligand_heavy_element is None:
        coords = np.asarray([ligand_h_coord], dtype=np.float64)
        elements = [ligand_h_element]
        bonds = ()
    else:
        coords = np.asarray(
            [
                ligand_heavy_coord,
                ligand_h_coord,
                (-1.4, 0.0, 0.0),
            ],
            dtype=np.float64,
        )
        elements = [ligand_heavy_element, ligand_h_element, "C"]
        if len(bonds) == 0:
            bonds = ((0, 1), (0, 2))
        elif len(bonds) == 1:
            bonds = (tuple(bonds[0]), (0, 2))
    anchor = np.asarray(ligand_h_coord, dtype=np.float64)
    receptor_h = anchor + np.asarray([distance, 0.0, 0.0], dtype=np.float64)
    receptor_coords = np.asarray(
        [receptor_h, [8.0, 0.0, 0.0]], dtype=np.float64
    )
    if config is None:
        config = diagnostics.ValidityDiagnosticConfig()
    return diagnostics.diagnose_pose(
        coords,
        elements,
        receptor_coords,
        [receptor_element, "C"],
        bond_pairs=bonds,
        config=config,
        algorithm=algorithm,
    )


@pytest.mark.parametrize("algorithm", ["sparse", "brute_force"])
@pytest.mark.parametrize("distance", [0.95, 1.05])
def test_receptor_ligand_hydrogen_hydrogen_clash_is_exempt(algorithm, distance):
    diagnostic = _diagnose_hh(algorithm=algorithm, distance=distance)
    assert diagnostic.valid is True
    assert diagnostic.receptor_ligand_clash_pair_count == 0
    assert diagnostic.clash_pair_count == 0
    assert diagnostic.max_clash_severity == 0.0
    assert diagnostic.receptor_ligand_min_distance_angstrom == pytest.approx(
        distance
    )
    assert diagnostic.min_vdw_distance_ratio == pytest.approx(
        distance / 2.4, abs=1.0e-9
    )
    assert diagnostic.receptor_ligand_evaluated_candidate_pair_count > 0
    assert diagnostic.receptor_ligand_contact_count >= 1

    other = _diagnose_hh(
        algorithm="brute_force" if algorithm == "sparse" else "sparse",
        distance=distance,
    )
    assert diagnostic.receptor_ligand_clash_pair_count == other.receptor_ligand_clash_pair_count
    assert diagnostic.receptor_ligand_contact_count == other.receptor_ligand_contact_count
    assert diagnostic.receptor_ligand_min_distance_angstrom == pytest.approx(
        other.receptor_ligand_min_distance_angstrom
    )
    assert diagnostic.min_vdw_distance_ratio == pytest.approx(
        other.min_vdw_distance_ratio
    )


@pytest.mark.parametrize("algorithm", ["sparse", "brute_force"])
@pytest.mark.parametrize(
    "ligand_h_element, receptor_element",
    [("D", "H"), ("H", "D")],
)
def test_deuterium_hydrogen_exemption_is_preserved(
    algorithm, ligand_h_element, receptor_element
):
    diagnostic = _diagnose_hh(
        algorithm=algorithm,
        ligand_h_element=ligand_h_element,
        receptor_element=receptor_element,
        distance=0.95,
    )
    assert diagnostic.valid is True
    assert diagnostic.receptor_ligand_clash_pair_count == 0
    assert diagnostic.receptor_ligand_min_distance_angstrom == pytest.approx(
        0.95
    )


@pytest.mark.parametrize("algorithm", ["sparse", "brute_force"])
@pytest.mark.parametrize("receptor_element", ["C", "N", "O", "Cl", "Br"])
def test_ligand_hydrogen_receptor_heavy_clash_stays_strict(
    algorithm, receptor_element
):
    diagnostic = _diagnose_hh(
        algorithm=algorithm,
        receptor_element=receptor_element,
        distance=0.95,
    )
    assert diagnostic.valid is False
    assert diagnostic.receptor_ligand_clash_pair_count >= 1
    assert "receptor_ligand_clash" in diagnostic.blockers


@pytest.mark.parametrize("algorithm", ["sparse", "brute_force"])
def test_ligand_heavy_receptor_hydrogen_clash_stays_strict(algorithm):
    coords = np.asarray(
        [[0.0, 0.0, 0.0], [0.0, 1.0, 0.0], [-1.4, 0.0, 0.0]],
        dtype=np.float64,
    )
    receptor = np.asarray([[0.95, 0.0, 0.0], [8.0, 0.0, 0.0]], dtype=np.float64)
    diagnostic = diagnostics.diagnose_pose(
        coords,
        ["C", "H", "C"],
        receptor,
        ["H", "C"],
        bond_pairs=((0, 1), (0, 2)),
        algorithm=algorithm,
    )
    assert diagnostic.valid is False
    assert diagnostic.receptor_ligand_clash_pair_count >= 1
    assert "receptor_ligand_clash" in diagnostic.blockers


@pytest.mark.parametrize("algorithm", ["sparse", "brute_force"])
def test_ligand_internal_hydrogen_hydrogen_clash_is_never_exempt(algorithm):
    coords = np.asarray(
        [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [1.6, 0.0, 0.0]],
        dtype=np.float64,
    )
    receptor = np.asarray([[8.0, 0.0, 0.0]], dtype=np.float64)
    diagnostic = diagnostics.diagnose_pose(
        coords,
        ["C", "H", "H"],
        receptor,
        ["C"],
        bond_pairs=((0, 1), (0, 2)),
        algorithm=algorithm,
    )
    assert diagnostic.valid is False
    assert diagnostic.internal_clash_pair_count >= 1
    assert "internal_steric_clash" in diagnostic.blockers
    assert diagnostic.ligand_ligand_min_distance_angstrom == pytest.approx(0.6)


def test_hh_policy_documents_bind_fields_and_fingerprint(monkeypatch):
    assert diagnostics.RECEPTOR_HYDROGEN_HYDROGEN_CLASH_EXEMPT is True
    assert (
        diagnostics.RECEPTOR_HYDROGEN_HYDROGEN_CLASH_EXEMPT_DIRECTION
        == "ligand_h_to_receptor_h_only"
    )
    policy = diagnostics.RadiusPolicy()
    config = diagnostics.ValidityDiagnosticConfig()
    assert policy.radii_table_id == (
        "p0.radii.bondi_alvarez_common_bioelements_subset/1.1.0"
    )
    for document in (policy.to_dict(), policy._body(), config.to_dict(), config._body()):
        assert document["ligand_hydrogen_receptor_hydrogen_clash_exempt"] is True
        assert (
            document[
                "ligand_hydrogen_receptor_hydrogen_clash_exempt_direction"
            ]
            == "ligand_h_to_receptor_h_only"
        )
    original_policy_fp = policy.fingerprint_sha256
    original_config_fp = config.fingerprint_sha256
    monkeypatch.setattr(
        diagnostics, "RECEPTOR_HYDROGEN_HYDROGEN_CLASH_EXEMPT", False
    )
    changed_policy = diagnostics.RadiusPolicy()
    changed_config = diagnostics.ValidityDiagnosticConfig()
    assert changed_policy.fingerprint_sha256 != original_policy_fp
    assert changed_config.fingerprint_sha256 != original_config_fp
    changed_config_fp = changed_config.fingerprint_sha256
    assert (
        changed_policy.to_dict()[
            "ligand_hydrogen_receptor_hydrogen_clash_exempt"
        ]
        is False
    )
    assert (
        changed_config.to_dict()[
            "ligand_hydrogen_receptor_hydrogen_clash_exempt"
        ]
        is False
        and changed_config._body()[
            "ligand_hydrogen_receptor_hydrogen_clash_exempt"
        ]
        is False
    )
    monkeypatch.setattr(
        diagnostics,
        "RECEPTOR_HYDROGEN_HYDROGEN_CLASH_EXEMPT_DIRECTION",
        "test_direction",
    )
    direction_policy = diagnostics.RadiusPolicy()
    direction_config = diagnostics.ValidityDiagnosticConfig()
    assert direction_policy.to_dict()[
        "ligand_hydrogen_receptor_hydrogen_clash_exempt_direction"
    ] == "test_direction"
    assert direction_config.fingerprint_sha256 not in {
        original_config_fp,
        changed_config_fp,
    }


@pytest.mark.parametrize("algorithm", ["sparse", "brute_force"])
def test_hh_exemption_constant_disabled_restores_clash(monkeypatch, algorithm):
    monkeypatch.setattr(
        diagnostics, "RECEPTOR_HYDROGEN_HYDROGEN_CLASH_EXEMPT", False
    )
    diagnostic = _diagnose_hh(algorithm=algorithm, distance=0.95)
    assert diagnostic.valid is False
    assert diagnostic.receptor_ligand_clash_pair_count >= 1
    assert "receptor_ligand_clash" in diagnostic.blockers


def _flattened_chiral_ligand(smiles: str):
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
    assert AllChem.EmbedMolecule(mol, randomSeed=7) == 0
    if "1" in smiles:
        AllChem.UFFOptimizeMolecule(mol, maxIters=50)
    conf = mol.GetConformer()
    base = np.asarray(
        [list(conf.GetAtomPosition(i)) for i in range(mol.GetNumAtoms())],
        dtype=np.float64,
    )
    center = None
    for atom in mol.GetAtoms():
        if atom.GetChiralTag() == Chem.ChiralType.CHI_UNSPECIFIED:
            continue
        heavy = [
            neighbour.GetIdx()
            for neighbour in atom.GetNeighbors()
            if neighbour.GetAtomicNum() > 1
        ]
        hydrogens = [
            neighbour.GetIdx()
            for neighbour in atom.GetNeighbors()
            if neighbour.GetAtomicNum() == 1
        ]
        if len(heavy) == 3 and len(hydrogens) == 1:
            center = (atom.GetIdx(), heavy, hydrogens[0])
            break
    assert center is not None
    center_idx, heavy, hydrogen = center
    normal = np.cross(
        base[heavy[0]] - base[center_idx],
        base[heavy[1]] - base[center_idx],
    )
    normal = normal / np.linalg.norm(normal)
    base[heavy[2]] -= (
        float(np.dot(base[heavy[2]] - base[center_idx], normal)) * normal
    )
    flat_mol = Chem.Mol(mol)
    flat_conf = flat_mol.GetConformer()
    for index, xyz in enumerate(base):
        flat_conf.SetAtomPosition(index, tuple(float(v) for v in xyz))
    system = parse_sdf_v2000(
        Chem.MolToMolBlock(flat_mol) + "$$$$\n",
        source_id=f"near_planar_{smiles}",
    )
    coords = np.asarray(system.coordinates[0], dtype=np.float64)
    return system, coords, center_idx, heavy, hydrogen


def test_3d_inchi_stereo_catches_near_planar_center_flip():
    system, coords, center_idx, heavy, hydrogen = _flattened_chiral_ligand(
        "C[C@H](F)Cl"
    )
    profile = stereochemistry.derive_stereochemistry_reference(system, coords)
    assert profile["defined_chiral_atoms"] == ()
    assert profile["inchi_available"] is True
    assert profile["reference_inchi_stereo"] is not None
    assert profile["reference_inchi_stereo"]["t"] is not None
    assert profile["reference_inchi_stereo"]["m"] is not None
    assert profile["reference_inchi_stereo"]["s"] is not None

    same = stereochemistry.validate_pose_against_reference(profile, coords)
    assert same["checked"] is True
    assert same["matches"] is True
    assert same["smiles_matches"] is True
    assert same["inchi_stereo_checked"] is True
    assert same["inchi_stereo_matches"] is True
    assert same["pose_inchi_stereo"] == same["reference_inchi_stereo"]

    # Invert only the near-planar center by reflecting its H across the
    # three-heavy-neighbor plane; RDKit SMILES alone misses this inversion.
    normal = np.cross(
        coords[heavy[0]] - coords[center_idx],
        coords[heavy[1]] - coords[center_idx],
    )
    normal = normal / np.linalg.norm(normal)
    flipped = coords.copy()
    signed = float(np.dot(flipped[hydrogen] - coords[center_idx], normal))
    flipped[hydrogen] -= 2.0 * signed * normal
    flipped_result = stereochemistry.validate_pose_against_reference(
        profile, flipped
    )
    assert flipped_result["smiles_matches"] is True
    assert flipped_result["inchi_stereo_checked"] is True
    assert flipped_result["inchi_stereo_matches"] is False
    assert flipped_result["matches"] is False
    assert (
        flipped_result["pose_inchi_stereo"]
        != flipped_result["reference_inchi_stereo"]
    )

    mirrored = coords.copy()
    mirrored[:, 0] *= -1.0
    mirrored_result = stereochemistry.validate_pose_against_reference(
        profile, mirrored
    )
    assert mirrored_result["matches"] is False
    assert mirrored_result["inchi_stereo_matches"] is False


def test_inchi_stereo_layer_helper_parsing_and_graceful_fallback(monkeypatch):
    Chem = stereochemistry._load_rdkit()
    system, coords, _, _, _ = _flattened_chiral_ligand("C[C@H](F)Cl")
    template = stereochemistry.build_rdkit_molecule_from_system(
        system, coords, chem=Chem, include_stereo_dirs=False
    )
    probe = stereochemistry._reperceived_probe(
        template, coords, chem=Chem
    )
    info = stereochemistry._inchi_stereo_layers(Chem, probe)
    assert info["checked"] is True
    assert isinstance(info["layers"], dict)
    assert set(info["layers"]) == {"b", "t", "m", "s"}
    assert info["layers"]["t"] is not None
    parsed = stereochemistry._parse_inchi_stereo_layers(
        "InChI=1S/C2H4/c1-2/h1-2H2/b4-3+/t1-,2+/m0/s1"
    )
    assert parsed == {"b": "4-3+", "t": "1-,2+", "m": "0", "s": "1"}

    monkeypatch.setattr(Chem, "MolToInchi", None, raising=False)
    missing = stereochemistry._inchi_stereo_layers(Chem, probe)
    assert missing == {"checked": False, "layers": None, "inchi": None}
    profile = stereochemistry.derive_stereochemistry_reference(
        system, coords, chem=Chem
    )
    assert profile["inchi_available"] is False
    assert profile["reference_inchi_stereo"] is None
    fallback = stereochemistry.validate_pose_against_reference(
        profile, coords, chem=Chem
    )
    assert fallback["inchi_stereo_checked"] is False
    assert fallback["inchi_stereo_matches"] is True
    assert fallback["matches"] is True
    assert fallback["pose_inchi_stereo"] is None


def test_lightweight_ring_conformers_enforce_3d_inchi_stereo_and_fail_closed():
    system, coords, _, _, _ = _flattened_chiral_ligand("C[C@H]1CCCO1")
    profile = stereochemistry.derive_stereochemistry_reference(system, coords)
    assert profile["defined_chiral_atoms"] == ()
    assert profile["reference_inchi_stereo"]["t"] is not None

    conformers, metadata = dc.generate_lightweight_ring_conformers(
        system,
        coords,
        max_conformers=3,
        seed=7,
        max_attempts=2,
    )
    assert 1 <= len(conformers) <= 3
    assert np.array_equal(np.asarray(conformers[0]), coords)
    assert metadata["inchi_stereo_checked"] is True
    assert metadata["inchi_stereo_checked_count"] == metadata[
        "stereochemistry_checked_count"
    ]
    assert metadata["inchi_stereo_rejected_count"] >= 1
    assert metadata["stereochemistry_rejected_count"] >= metadata[
        "inchi_stereo_rejected_count"
    ]
    for conformer in conformers:
        result = stereochemistry.validate_pose_against_reference(
            profile, np.asarray(conformer)
        )
        assert result["matches"] is True
        assert result["pose_inchi_stereo"] == profile["reference_inchi_stereo"]

    def reject_all(profile_arg, coordinates, *, chem=None):
        return {
            "checked": True,
            "matches": False,
            "reference_isomeric_smiles": profile_arg[
                "reference_isomeric_smiles"
            ],
            "pose_isomeric_smiles": "INVERTED",
            "smiles_matches": True,
            "inchi_stereo_checked": True,
            "inchi_stereo_matches": False,
            "reference_inchi_stereo": profile_arg["reference_inchi_stereo"],
            "pose_inchi_stereo": {"b": None, "t": "X", "m": "1", "s": "1"},
            "method": "test_stub",
        }

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(dc, "validate_pose_against_reference", reject_all)
        failed, failed_meta = dc.generate_lightweight_ring_conformers(
            system,
            coords,
            max_conformers=3,
            seed=7,
            max_attempts=2,
        )
    assert len(failed) == 1
    assert np.array_equal(np.asarray(failed[0]), coords)
    assert failed_meta["inchi_stereo_checked"] is True
    assert failed_meta["inchi_stereo_rejected_count"] >= 1
    assert (
        failed_meta["stereochemistry_rejected_count"]
        == failed_meta["inchi_stereo_rejected_count"]
    )


def test_general_conformers_enforce_3d_inchi_stereo_and_preserve_c0():
    system, coords, _, _, _ = _flattened_chiral_ligand("C[C@H](F)Cl")
    profile = stereochemistry.derive_stereochemistry_reference(system, coords)
    assert profile["reference_inchi_stereo"]["t"] is not None

    conformers, metadata = dc.generate_ligand_conformers(
        system, max_conformers=4, seed=7, rmsd_threshold=0.5
    )
    assert len(conformers) >= 1
    assert np.array_equal(np.asarray(conformers[0]), coords)
    assert metadata["inchi_stereo_checked"] is True
    assert metadata["inchi_stereo_checked_count"] == metadata[
        "stereochemistry_checked_count"
    ]
    assert metadata["inchi_stereo_rejected_count"] >= 1
    assert metadata["stereochemistry_rejected_count"] >= metadata[
        "inchi_stereo_rejected_count"
    ]
    assert metadata["stereochemistry_validation"]["inchi_stereo_checked"] is True
    assert (
        metadata["stereochemistry_validation"]["inchi_stereo_checked_count"]
        == metadata["inchi_stereo_checked_count"]
    )
    for conformer in conformers:
        result = stereochemistry.validate_pose_against_reference(
            profile, np.asarray(conformer)
        )
        assert result["matches"] is True
        assert result["pose_inchi_stereo"] == profile["reference_inchi_stereo"]


def test_parse_inchi_stereo_layers_preserves_repeated_isotopic_layers():
    inchi = (
        "InChI=1S/C4H8O/c1-3-4-2/t3-,4+/m0/s1/i1+1/t3+,4-/m1/s1"
    )
    layers = stereochemistry._parse_inchi_stereo_layers(inchi)
    assert layers["b"] is None
    assert layers["t"] == "3-,4+/3+,4-"
    assert layers["m"] == "0/1"
    assert layers["s"] == "1/1"


def test_inchi_stereo_layers_compatible_handles_unspecified_and_m_parity():
    ref = {"b": None, "t": "7?,8?,10-,12-,13+", "m": "0", "s": "1"}
    # Filling '?' centers while keeping defined 10-,12-,13+ matches:
    pose_ok = {"b": None, "t": "7+,8-,10-,12-,13+", "m": "0", "s": "1"}
    assert stereochemistry._inchi_stereo_layers_compatible(ref, pose_ok) is True
    # Enantiomerically inverted m=1 with inverted signs on 10,12,13 has identical effective signs:
    pose_same_m1 = {"b": None, "t": "7+,8-,10+,12+,13-", "m": "1", "s": "1"}
    assert stereochemistry._inchi_stereo_layers_compatible(ref, pose_same_m1) is True
    # Flipping a defined center (10- -> 10+ with m=0) is rejected:
    pose_flip = {"b": None, "t": "7+,8-,10+,12-,13+", "m": "0", "s": "1"}
    assert stereochemistry._inchi_stereo_layers_compatible(ref, pose_flip) is False
    # Flipping m=0 -> m=1 without flipping signs (mirror enantiomer) is rejected:
    pose_mirror = {"b": None, "t": "7+,8-,10-,12-,13+", "m": "1", "s": "1"}
    assert stereochemistry._inchi_stereo_layers_compatible(ref, pose_mirror) is False

    # Disconnected salt components (PR #667 Codex P2): m='0.' vs m='1.' must be rejected.
    salt_ref = {"b": None, "t": "2-;", "m": "0.", "s": "1"}
    salt_inv = {"b": None, "t": "2-;", "m": "1.", "s": "1"}
    salt_equiv = {"b": None, "t": "2+;", "m": "1.", "s": "1"}
    assert stereochemistry._inchi_stereo_layers_compatible(salt_ref, salt_inv) is False
    assert stereochemistry._inchi_stereo_layers_compatible(salt_ref, salt_equiv) is True

    # Two chiral disconnected components: inverting only component 2 is caught.
    two_ref = {"b": None, "t": "2-;3+", "m": "00", "s": "1"}
    two_comp2_inv = {"b": None, "t": "2-;3+", "m": "01", "s": "1"}
    two_comp2_equiv = {"b": None, "t": "2-;3-", "m": "01", "s": "1"}
    assert stereochemistry._inchi_stereo_layers_compatible(two_ref, two_comp2_inv) is False
    assert stereochemistry._inchi_stereo_layers_compatible(two_ref, two_comp2_equiv) is True

    # Unparseable /m multiplicity syntax fails closed to exact block equality.
    unparsed_ref = {"b": None, "t": "2*2-;", "m": "2*0.", "s": "1"}
    unparsed_diff = {"b": None, "t": "2*2-;", "m": "2*1.", "s": "1"}
    assert stereochemistry._inchi_stereo_layers_compatible(unparsed_ref, unparsed_diff) is False


def test_pose_inchi_exception_fails_closed_and_restores_block_logs():
    from rdkit import Chem

    ligand, coords, _center_idx, _heavy, _h = _flattened_chiral_ligand("C[C@H](F)Cl")
    profile = stereochemistry.derive_stereochemistry_reference(ligand, coords)
    assert profile["inchi_available"] is True

    class _FailingChemProxy:
        def __getattr__(self, name):
            if name == "MolToInchi":
                def _boom(_mol):
                    raise RuntimeError("simulated InChI extraction failure")

                return _boom
            return getattr(Chem, name)

    fake_profile = dict(profile)
    fake_profile["Chem"] = _FailingChemProxy()
    result = stereochemistry.validate_pose_against_reference(fake_profile, coords)
    assert result["smiles_matches"] is True
    assert result["inchi_stereo_checked"] is True
    assert result["inchi_stereo_matches"] is False
    assert result["matches"] is False


def test_fallback_conformers_enforces_stereo_gate_on_embedding_exception(monkeypatch):
    from rdkit.Chem import AllChem

    ligand, coords, _center_idx, _heavy, _h = _flattened_chiral_ligand("CCC[C@H](F)Cl")

    def _boom(*_args, **_kwargs):
        raise RuntimeError("simulated EmbedMultipleConfs failure")

    monkeypatch.setattr(AllChem, "EmbedMultipleConfs", _boom)

    # First: normal stereo gate validates fallback candidates when RDKit is available.
    confs, meta = dc.generate_ligand_conformers(
        ligand, max_conformers=4, seed=7, rmsd_threshold=0.5
    )
    assert meta["method"] == "torsion_sweep_python_fallback"
    assert meta["stereochemistry_checked"] is True
    assert meta["stereochemistry_fallback_unverified"] is False
    assert meta["stereochemistry_checked_count"] >= 1
    assert np.array_equal(np.asarray(confs[0], dtype=np.float64), coords)

    # Second: when stereo gate rejects every non-input candidate, fallback fails closed to [c0].
    def _reject_all(profile, pose_coords, *, chem=None):
        return {
            "checked": True,
            "matches": False,
            "smiles_matches": True,
            "inchi_stereo_checked": True,
            "inchi_stereo_matches": False,
            "reference_isomeric_smiles": profile["reference_isomeric_smiles"],
            "pose_isomeric_smiles": profile["reference_isomeric_smiles"],
            "reference_inchi_stereo": profile["reference_inchi_stereo"],
            "pose_inchi_stereo": {"b": None, "t": "INVERTED", "m": None, "s": None},
            "method": "test_stub",
        }

    monkeypatch.setattr(dc, "validate_pose_against_reference", _reject_all)
    confs_fc, meta_fc = dc.generate_ligand_conformers(
        ligand, max_conformers=4, seed=7, rmsd_threshold=0.5
    )
    assert len(confs_fc) == 1
    assert np.array_equal(np.asarray(confs_fc[0], dtype=np.float64), coords)
    assert meta_fc["stereochemistry_checked"] is True
    assert meta_fc["stereochemistry_checked_count"] >= 1
    assert meta_fc["stereochemistry_rejected_count"] == meta_fc["stereochemistry_checked_count"]

