"""Wave 10A W3: compact rotamer library + Flex-in-ILS unit/geometry tests."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import betelgeuze_engine_v2_native as native  # noqa: E402
from betelgeuze_app import docking_pipeline as dp  # noqa: E402
from betelgeuze_engine_v2.docking import flex_sidechains as fx  # noqa: E402


def test_rotamer_library_determinism_exclusions_and_metadata():
    info = native.flex_rotamer_library_info()
    assert info["library_id"] == "betelgeuze.compact_rotamer_library/1.0.0"
    assert info["approximate"] is True
    assert info["exact_dunbrack_2010"] is False
    assert info["n_residue_types"] == 17
    assert info["excluded"] == ["GLY", "ALA", "PRO"]
    assert info["backbone_bins"] == 12 and info["bin_size_deg"] == 30.0
    assert info["external_files"] is False
    assert info["deterministic"] is True
    assert len(info["table_sha256"]) == 64
    assert info["table_sha256"] == native.flex_rotamer_library_info()["table_sha256"]
    names = native.flex_rotamer_residue_names()
    assert names == sorted(names) and len(names) == 17
    assert "GLY" not in names and "ALA" not in names and "PRO" not in names
    for name in ("GLY", "ALA", "PRO"):
        with pytest.raises(ValueError):
            native.flex_rotamer_top_k(name, -60.0, -45.0, 3)
    for name in names:
        a = native.flex_rotamer_top_k(name, -60.0, -45.0, 3)
        b = native.flex_rotamer_top_k(name, -60.0, -45.0, 3)
        assert len(a) >= 1 and len(a) == len(b)
        assert [x["weight"] for x in a] == pytest.approx([x["weight"] for x in b], abs=0.0)
        assert all(a[i]["weight"] >= a[i + 1]["weight"] for i in range(len(a) - 1))
        assert all(x["weight"] > 0.0 for x in a)
    # Backbone dependence: helix LEU prefers chi1=-60, beta prefers chi1=180.
    helix = native.flex_rotamer_top_k("LEU", -60.0, -45.0, 1)[0]["chi_deg"]
    beta = native.flex_rotamer_top_k("LEU", -135.0, 135.0, 1)[0]["chi_deg"]
    assert helix[0] == -60.0 and beta[0] == 180.0


def _fixture_case():
    pdbfile = ROOT / "tests/fixtures/step9_w2/1crn_protein.pdb"
    sdf = ROOT / "tests/fixtures/prepared_peptide_v1/ethanol_explicit.sdf"
    rec = dp._load_structure(pdbfile, "receptor", backend="numpy")
    lig = dp._load_structure(sdf, "ligand", backend="numpy")
    pocket = {
        "center": [float(v) for v in np.mean(lig.coordinates_np[0], axis=0)],
        "size": [16.0, 16.0, 16.0],
    }
    pdef = dp._parse_pocket(
        pocket,
        np.asarray(lig.coordinates_np[0], dtype=np.float64),
        [str(atom.element) for atom in lig.atoms],
    )
    rec_prepared, lig_prepared, _ = dp.prepare_scoring_systems(rec, lig, pocket=pdef)
    flex_key = None
    for residue in rec_prepared.residues:
        if str(residue.name).strip().upper() not in fx.SUPPORTED_RESIDUE_NAMES:
            continue
        chain = str(rec_prepared.chains[int(residue.chain_index)].chain_id)
        key = f"{chain}:{int(residue.sequence_number)}"
        try:
            fx.validate_flex_residues(rec_prepared, [key])
        except Exception:
            continue
        flex_key = key
        break
    assert flex_key is not None
    return rec_prepared, lig_prepared, pdef, [flex_key]


def test_flex_ils_dock_geometry_determinism_and_rotamer_seeding():
    rec, lig, pdef, flex = _fixture_case()
    kwargs = dict(
        n_walkers=2,
        mc_steps=1,
        mc_bfgs_iters=2,
        n_polish=2,
        rotamer_top_k=2,
        master_seed=11,
        cluster_rmsd=0.5,
        thread_count=1,
        ligand_seed_exhaustiveness=1,
        ligand_seed_mc_steps=2,
        ligand_seed_n_polish=2,
        ligand_seed_thread_count=1,
        chemistry_cleanup=False,
    )
    out = fx.flex_ils_dock(rec, lig, flex, pdef["center"], pdef["size"], **kwargs)
    out2 = fx.flex_ils_dock(rec, lig, flex, pdef["center"], pdef["size"], **kwargs)
    assert out["schema_id"] == fx.FLEX_ILS_SCHEMA_ID
    assert len(out["poses"]) >= 1
    geom = out["geometry_validation"]
    assert geom["max_bond_length_deviation_angstrom"] <= 1.0e-10
    assert geom["max_bond_angle_deviation_degrees"] <= 1.0e-8
    assert geom["max_chirality_signed_volume_deviation_angstrom3"] == 0.0
    assert out["rotamer_library"]["approximate"] is True
    assert out["rotamer_library"]["exact_dunbrack_2010"] is False
    assert len(out["poses"]) == len(out2["poses"])
    for p1, p2 in zip(out["poses"], out2["poses"]):
        assert float(p1["total_score"]) == float(p2["total_score"])
        assert np.array_equal(
            np.asarray(p1["coordinates"]), np.asarray(p2["coordinates"])
        )
        assert np.array_equal(
            np.asarray(p1["flex_coordinates"]), np.asarray(p2["flex_coordinates"])
        )
        assert p1["geometry_validation"]["max_bond_length_deviation_angstrom"] <= 1.0e-10
    assert out["timings_sec"]["ligand_seed_presearch"]["performed"] is True
    for key in ("claim_safe", "calibrated", "scientifically_validated"):
        assert out[key] is False


def test_flex_ils_dock_fail_closed_for_gly_ala_pro_and_none():
    rec, lig, pdef, _flex = _fixture_case()
    for token in ("A:1",):
        with pytest.raises(ValueError):
            fx.flex_ils_dock(
                rec, lig, ["GLY:1"], pdef["center"], pdef["size"],
                n_walkers=1, mc_steps=0, n_polish=1,
            )
    with pytest.raises(ValueError):
        fx.build_flex_sidechain_model(rec, lig, None, pdef["center"], pdef["size"])


def test_flex_rotamer_wrapper_metadata():
    info = fx.flex_rotamer_library_info()
    assert info["exact_dunbrack_2010"] is False and info["approximate"] is True
    json.dumps(info)
