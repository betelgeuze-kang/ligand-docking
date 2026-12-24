"""Step 6 Wave 3 tests: deterministic guided anchors and native guided seeds."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import subprocess
import sys
import textwrap
import types

import numpy as np
import pytest

import betelgeuze_app.docking_pipeline as docking_pipeline
from betelgeuze_engine_v2._numpy_molecular import (
    AllAtomSystem,
    Atom,
    Bond,
    Chain,
    Residue,
    StructureProvenance,
    atomic_number_for_element,
)
from betelgeuze_engine_v2.docking.guided_anchors import (
    GUIDED_ANCHOR_MODES,
    GUIDED_ANCHORS_SCHEMA_ID,
    GuidedAnchor,
    MULTI_ANCHOR_MODE,
    POCKET_CENTER_FALLBACK_MODE,
    build_guided_seed_payload,
    extract_guided_anchors,
    guided_seed_tuples,
)
from betelgeuze_engine_v2.io import parse_pdb, parse_sdf_v2000

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
RECEPTOR_PDB = FIXTURES / "prepared_peptide_v1" / "asg_heavy.pdb"
ETHANOL_SDF = FIXTURES / "prepared_peptide_v1" / "ethanol_explicit.sdf"

FAST_FLAGSHIP_KWARGS = {
    "top_k": 2,
    "refine": True,
    "scorer_version": "v2",
    "search_engine": "ils",
    "ils_exhaustiveness": 4,
    "ils_mc_steps": 0,
    "ils_n_polish": 8,
    "ils_thread_count": 4,
    "ils_grid_spacing": 0.40,
}
PROBE_ENV = {
    **os.environ,
    "OMP_NUM_THREADS": "4",
    "OPENBLAS_NUM_THREADS": "4",
    "MKL_NUM_THREADS": "4",
    "RAYON_NUM_THREADS": "4",
    "PYTHONDONTWRITEBYTECODE": "1",
}

REQUIRED_ANCHOR_KEYS = {
    "ligand_atom_indices",
    "receptor_atom_indices",
    "kind",
    "score",
    "distance",
}


def _benzene_sdf() -> str:
    lines = [
        "benzene",
        "EngineV2",
        "strict aromatic fragment",
        f"{6:3d}{6:3d}  0  0  0  0            999 V2000",
    ]
    for index in range(6):
        angle = math.radians(60.0 * index)
        x = 1.4 * math.cos(angle)
        y = 1.4 * math.sin(angle)
        lines.append(
            f"{x:10.4f}{y:10.4f}{0.0:10.4f} C   0  0  0  0  0  0  0  0  0  0  0  0"
        )
    for index in range(6):
        other = (index + 1) % 6
        first, second = sorted((index + 1, other + 1))
        lines.append(f"{first:3d}{second:3d}{4:3d}{0:3d}  0  0  0")
    lines.extend(["M  END", "$$$$"])
    return "\n".join(lines) + "\n"


def _make_system(
    atoms: list[tuple[str, str, int]],
    coordinates: list[list[float]],
    bonds: list[tuple[int, int, float, bool]] | None = None,
) -> AllAtomSystem:
    atom_records = tuple(
        Atom(
            index=index,
            name=name,
            element=element,
            atomic_number=atomic_number_for_element(element),
            residue_index=0,
            formal_charge=int(charge),
        )
        for index, (name, element, charge) in enumerate(atoms)
    )
    bond_records = tuple(
        Bond(
            index=index,
            atom_i=int(first),
            atom_j=int(second),
            order=float(order),
            aromatic=bool(aromatic),
        )
        for index, (first, second, order, aromatic) in enumerate(bonds or ())
    )
    return AllAtomSystem(
        system_id="guided-anchor-synthetic",
        atoms=atom_records,
        bonds=bond_records,
        residues=(
            Residue(
                index=0,
                name="LIG",
                chain_index=0,
                sequence_number=1,
                atom_indices=tuple(range(len(atom_records))),
                entity_type="non_polymer",
                hetero=True,
            ),
        ),
        chains=(Chain(index=0, chain_id="L", residue_indices=(0,)),),
        coordinates=np.asarray([coordinates], dtype=np.float64),
        provenance=StructureProvenance(source_format="synthetic"),
    )


def _rotation_from_quaternion(seed: list[float]) -> np.ndarray:
    w, x, y, z = (float(value) for value in seed[3:])
    return np.array(
        [
            [1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - z * w), 2.0 * (x * z + y * w)],
            [2.0 * (x * y + z * w), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - x * w)],
            [2.0 * (x * z - y * w), 2.0 * (y * z + x * w), 1.0 - 2.0 * (x * x + y * y)],
        ],
        dtype=np.float64,
    )


def _assert_valid_payload(
    payload: dict,
    *,
    ligand: AllAtomSystem,
    receptor: AllAtomSystem,
    max_seeds: int = 4,
    max_anchors: int = 3,
) -> None:
    assert payload["schema_id"] == GUIDED_ANCHORS_SCHEMA_ID
    assert isinstance(payload["mode"], str) and payload["mode"]
    assert payload["claim_safe"] is False
    assert payload["calibrated"] is False
    assert payload["scientifically_validated"] is False
    assert payload["ligand_atom_count"] == ligand.atom_count
    assert payload["receptor_atom_count"] == receptor.atom_count
    assert payload["seed_count"] == len(payload["seeds"])
    assert 1 <= payload["seed_count"] <= max_seeds
    assert payload["anchor_count"] == len(payload["anchors"])
    assert 1 <= payload["anchor_count"] <= max_anchors
    for key in (
        "fingerprint_sha256",
        "anchor_fingerprint_sha256",
        "seed_fingerprint_sha256",
        "ligand_system_sha256",
        "receptor_system_sha256",
    ):
        value = payload[key]
        assert isinstance(value, str) and len(value) == 64
        assert all(character in "0123456789abcdef" for character in value)
    for seed in payload["seeds"]:
        assert isinstance(seed, list) and len(seed) == 7
        assert all(isinstance(value, float) for value in seed)
        assert all(math.isfinite(value) for value in seed)
        quaternion_norm = math.sqrt(sum(value * value for value in seed[3:]))
        assert quaternion_norm == pytest.approx(1.0, abs=1.0e-9)
        rotation = _rotation_from_quaternion(seed)
        assert float(np.linalg.det(rotation)) == pytest.approx(1.0, abs=1.0e-9)
        assert rotation.T @ rotation == pytest.approx(np.eye(3), abs=1.0e-9)
    for anchor in payload["anchors"]:
        assert REQUIRED_ANCHOR_KEYS.issubset(anchor)
        assert isinstance(anchor["kind"], str) and anchor["kind"]
        assert anchor["kind"] in GUIDED_ANCHOR_MODES
        assert isinstance(anchor["ligand_atom_indices"], list)
        assert isinstance(anchor["receptor_atom_indices"], list)
        assert anchor["ligand_atom_indices"]
        assert anchor["receptor_atom_indices"]
        assert all(
            0 <= int(index) < ligand.atom_count
            for index in anchor["ligand_atom_indices"]
        )
        assert all(
            0 <= int(index) < receptor.atom_count
            for index in anchor["receptor_atom_indices"]
        )
        assert math.isfinite(float(anchor["score"]))
        assert math.isfinite(float(anchor["distance"]))
        assert float(anchor["distance"]) >= 0.0
    json.dumps(payload, allow_nan=False, sort_keys=True)
    tuples = guided_seed_tuples(payload)
    assert len(tuples) == payload["seed_count"]
    assert all(len(item) == 7 for item in tuples)


def test_guided_anchors_import_and_run_with_blocked_torch() -> None:
    probe = textwrap.dedent(
        """
        import json, sys
        from pathlib import Path

        sys.modules["torch"] = None
        from betelgeuze_engine_v2.docking.guided_anchors import (
            extract_guided_anchors,
            guided_seed_tuples,
        )
        from betelgeuze_engine_v2.io import parse_pdb, parse_sdf_v2000

        receptor = parse_pdb(
            Path(sys.argv[1]).read_text(encoding="utf-8"), backend="numpy"
        )
        ligand = parse_sdf_v2000(
            Path(sys.argv[2]).read_text(encoding="utf-8"), backend="numpy"
        )
        payload = extract_guided_anchors(
            ligand,
            receptor,
            pocket_center=[0.0, 3.0, 0.0],
            pocket_size=[12.0, 12.0, 12.0],
        )
        assert sys.modules.get("torch") is None
        assert payload["claim_safe"] is False
        assert payload["calibrated"] is False
        assert payload["scientifically_validated"] is False
        assert payload["seed_count"] == len(payload["seeds"])
        assert payload["anchor_count"] == len(payload["anchors"])
        assert len(guided_seed_tuples(payload)) == payload["seed_count"]
        print(json.dumps({
            "mode": payload["mode"],
            "seed_count": payload["seed_count"],
            "anchor_count": payload["anchor_count"],
            "torch_entry": sys.modules.get("torch"),
        }))
        """
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            probe,
            str(RECEPTOR_PDB),
            str(ETHANOL_SDF),
        ],
        cwd=str(ROOT),
        env=PROBE_ENV,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    info = json.loads(proc.stdout.strip().splitlines()[-1])
    assert info["torch_entry"] is None
    assert info["seed_count"] >= 1
    assert info["anchor_count"] >= 1


def test_guided_anchors_fixture_determinism_schema_and_seed_transform() -> None:
    receptor = parse_pdb(RECEPTOR_PDB.read_text(encoding="utf-8"), backend="numpy")
    ligand = parse_sdf_v2000(
        ETHANOL_SDF.read_text(encoding="utf-8"), backend="numpy"
    )
    pocket_center = [0.0, 3.0, 0.0]
    pocket_size = [12.0, 12.0, 12.0]
    first = extract_guided_anchors(
        ligand,
        receptor,
        pocket_center=pocket_center,
        pocket_size=pocket_size,
    )
    second = extract_guided_anchors(
        ligand,
        receptor,
        pocket_center=pocket_center,
        pocket_size=pocket_size,
    )
    assert first == second
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert build_guided_seed_payload(
        ligand,
        receptor,
        pocket_center=pocket_center,
        pocket_size=pocket_size,
    ) == first
    _assert_valid_payload(first, ligand=ligand, receptor=receptor)
    assert first["mode"] == MULTI_ANCHOR_MODE
    assert first["fallback_used"] is False
    assert first["anchor_count"] >= 1
    assert first["pocket_center"] == pocket_center
    assert first["pocket_size"] == pocket_size
    # First seed is the single-anchor transform for the top anchor and maps the
    # ligand anchor centroid exactly onto the receptor anchor centroid.
    anchor = first["anchors"][0]
    ligand_coords = ligand.coordinates_np[0].astype(np.float64)
    receptor_coords = receptor.coordinates_np[0].astype(np.float64)
    heavy = [
        atom.index
        for atom in ligand.atoms
        if str(atom.element).upper() != "H"
    ]
    heavy_centroid = ligand_coords[heavy].mean(axis=0)
    ligand_anchor = ligand_coords[anchor["ligand_atom_indices"]].mean(axis=0)
    receptor_anchor = receptor_coords[anchor["receptor_atom_indices"]].mean(axis=0)
    seed = first["seeds"][0]
    rotation = _rotation_from_quaternion(seed)
    translation = np.asarray(seed[:3], dtype=np.float64)
    world_anchor = rotation @ (ligand_anchor - heavy_centroid) + translation
    np.testing.assert_allclose(world_anchor, receptor_anchor, atol=1.0e-6)

    explicit_coordinates = extract_guided_anchors(
        ligand,
        receptor,
        ligand_coordinates=ligand.coordinates_np[0],
        receptor_coordinates=receptor.coordinates_np[0],
        pocket_center=pocket_center,
        pocket_size=pocket_size,
    )
    assert explicit_coordinates == first

    limited = extract_guided_anchors(
        ligand,
        receptor,
        pocket_center=pocket_center,
        max_seeds=1,
        max_anchors=1,
    )
    _assert_valid_payload(
        limited,
        ligand=ligand,
        receptor=receptor,
        max_seeds=1,
        max_anchors=1,
    )
    assert limited["seed_count"] == 1
    assert limited["anchor_count"] == 1


def test_guided_anchors_benzene_charge_aromatic_and_fallback_paths() -> None:
    benzene = parse_sdf_v2000(_benzene_sdf(), source_id="benzene", backend="numpy")
    receptor = parse_pdb(RECEPTOR_PDB.read_text(encoding="utf-8"), backend="numpy")
    payload = extract_guided_anchors(
        benzene, receptor, pocket_center=[0.0, 3.0, 0.0], pocket_size=[12.0, 12.0, 12.0]
    )
    _assert_valid_payload(payload, ligand=benzene, receptor=receptor)
    assert payload["seed_count"] >= 1
    assert payload["anchor_count"] >= 1

    aromatic_receptor = parse_sdf_v2000(
        _benzene_sdf(), source_id="benzene-receptor", backend="numpy"
    )
    aromatic_payload = extract_guided_anchors(
        benzene,
        aromatic_receptor,
        pocket_center=[0.0, 0.0, 0.0],
        pocket_size=[8.0, 8.0, 8.0],
    )
    _assert_valid_payload(aromatic_payload, ligand=benzene, receptor=aromatic_receptor)
    kinds = {anchor["kind"] for anchor in aromatic_payload["anchors"]}
    assert "aromatic_plane" in kinds or "aromatic_plane" in aromatic_payload["available_modes"]
    assert "hydrophobic_patch" in aromatic_payload["available_modes"]

    charge_ligand = _make_system(
        [("N1", "N", 1)], [[0.0, 0.0, 0.0]]
    )
    charge_receptor = _make_system(
        [("O1", "O", -1)], [[4.0, 0.0, 0.0]]
    )
    charge_payload = extract_guided_anchors(
        charge_ligand,
        charge_receptor,
        pocket_center=[2.0, 0.0, 0.0],
        pocket_size=[8.0, 8.0, 8.0],
    )
    _assert_valid_payload(
        charge_payload,
        ligand=charge_ligand,
        receptor=charge_receptor,
        max_seeds=4,
        max_anchors=3,
    )
    assert charge_payload["anchors"][0]["kind"] == "charge_anchor"
    assert charge_payload["seeds"][0][:3] == pytest.approx([4.0, 0.0, 0.0])
    assert charge_payload["seeds"][0][3:] == pytest.approx([1.0, 0.0, 0.0, 0.0])

    inert_ligand = _make_system([("HE1", "He", 0)], [[0.0, 0.0, 0.0]])
    inert_receptor = _make_system(
        [("HE1", "He", 0), ("HE2", "He", 0)],
        [[3.0, 0.0, 0.0], [3.0, 1.0, 0.0]],
    )
    fallback = extract_guided_anchors(
        inert_ligand,
        inert_receptor,
        pocket_center=[1.5, 0.5, 0.0],
        pocket_size=[6.0, 6.0, 6.0],
    )
    _assert_valid_payload(
        fallback, ligand=inert_ligand, receptor=inert_receptor
    )
    assert fallback["mode"] == POCKET_CENTER_FALLBACK_MODE
    assert fallback["fallback_used"] is True
    assert fallback["anchors"][0]["kind"] == "shape_complementarity"
    assert fallback["seeds"][0] == pytest.approx(
        [1.5, 0.5, 0.0, 1.0, 0.0, 0.0, 0.0]
    )

    with pytest.raises(ValueError):
        extract_guided_anchors(
            inert_ligand, inert_receptor, pocket_center=[1.0, 2.0]
        )
    with pytest.raises(ValueError):
        extract_guided_anchors(
            inert_ligand, inert_receptor, max_seeds=0
        )
    with pytest.raises(ValueError):
        guided_seed_tuples([[0.0, 0.0, 0.0, 2.0, 0.0, 0.0, 0.0]])
    with pytest.raises(ValueError):
        guided_seed_tuples([[0.0, 0.0, 0.0, 1.0, 0.0, 0.0]])


def test_pipeline_guided_seeds_off_is_wave2_baseline_bit_identical(
    tmp_path: Path,
) -> None:
    first_out = tmp_path / "off_default"
    second_out = tmp_path / "off_explicit"
    first = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB, ETHANOL_SDF, first_out, **FAST_FLAGSHIP_KWARGS
    )
    second = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB,
        ETHANOL_SDF,
        second_out,
        **FAST_FLAGSHIP_KWARGS,
        guided_seeds=False,
    )
    assert first["status"] == "ok", first.get("error")
    assert second["status"] == "ok", second.get("error")
    for result in (first, second):
        assert result["claim_safe"] is False
        assert "guided_seeds" not in result
        assert "guided_seeds" not in result["search"]
        assert "guided_seeds" not in result["timings_sec"]
        assert "guided_seed_count" not in result["search"]
        assert not any("guided" in str(key) for key in result)
    assert first["ranking"] == second["ranking"]
    assert first["counts"] == second["counts"]
    first_poses = json.loads(
        (first_out / "top_poses.json").read_text(encoding="utf-8")
    )
    second_poses = json.loads(
        (second_out / "top_poses.json").read_text(encoding="utf-8")
    )
    first_poses.pop("run_id")
    second_poses.pop("run_id")
    assert first_poses == second_poses
    for name in ("top_poses.pdb", "top_poses.sdf"):
        assert (first_out / name).read_bytes() == (second_out / name).read_bytes()
    assert first["outputs"] == second["outputs"]
    assert "top_poses_sdf" in first["outputs"]
    first_receipt = json.loads(
        (first_out / "receipt.json").read_text(encoding="utf-8")
    )
    second_receipt = json.loads(
        (second_out / "receipt.json").read_text(encoding="utf-8")
    )
    assert first_receipt["outputs"] == second_receipt["outputs"]
    assert "guided_seeds" not in first_receipt["outputs"]
    first_summary = json.loads(
        (first_out / "summary.json").read_text(encoding="utf-8")
    )
    second_summary = json.loads(
        (second_out / "summary.json").read_text(encoding="utf-8")
    )
    for summary in (first_summary, second_summary):
        assert "guided_seeds" not in summary
        assert "guided_seeds" not in summary["search"]
    assert first_summary["ranking"] == second_summary["ranking"]
    assert first_summary["outputs"] == second_summary["outputs"]


def test_cli_guided_seeds_flag_default_off_and_product_inheritance(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from betelgeuze_app import cli as app_cli
    from betelgeuze_product import docking_cli

    seen: list[dict] = []
    fake_module = types.ModuleType("betelgeuze_app.docking_pipeline")

    def fake_pipeline(
        receptor_path,
        ligand_path,
        out_dir,
        pocket=None,
        top_k=5,
        refine=True,
        max_conformers=8,
        **kwargs,
    ):
        seen.append(dict(kwargs))
        return {"status": "ok"}

    fake_module.run_docking_pipeline = fake_pipeline
    monkeypatch.setitem(sys.modules, "betelgeuze_app.docking_pipeline", fake_module)
    base = ["dock", "--receptor", "r.pdb", "--ligand", "l.sdf", "--out-dir", "out"]
    assert app_cli.main(base) == 0
    capsys.readouterr()
    assert seen[-1]["guided_seeds"] is False
    assert app_cli.main([*base, "--guided-seeds"]) == 0
    capsys.readouterr()
    assert seen[-1]["guided_seeds"] is True
    help_text = app_cli._dock_parser().format_help()
    assert "--guided-seeds" in help_text
    assert "default: off" in help_text.lower()
    assert "guided anchor seeds" in help_text.lower()

    assert docking_cli.main([*base, "--guided-seeds"]) == 0
    capsys.readouterr()
    assert seen[-1]["guided_seeds"] is True
    assert docking_cli.main(base) == 0
    capsys.readouterr()
    assert seen[-1]["guided_seeds"] is False


def test_pipeline_guided_seeds_on_wiring_fake_native_and_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import betelgeuze_engine_v2_native as native_module

    real_native = native_module.run_rust_ils_docking
    captured: list[dict] = []

    def fake_native(*args, **kwargs):
        has_guided = "guided_seeds" in kwargs
        guided = kwargs.get("guided_seeds")
        captured.append(
            {
                "has_guided_seeds": has_guided,
                "guided_seeds": guided,
                "kwarg_names": sorted(kwargs),
            }
        )
        forwarded = dict(kwargs)
        forwarded.pop("guided_seeds", None)
        result = dict(real_native(*args, **forwarded))
        if has_guided:
            result["guided_seed_count"] = len(guided or [])
            result["guided_seed_worker_ids"] = list(range(len(guided or [])))
        return result

    monkeypatch.setattr(native_module, "run_rust_ils_docking", fake_native)
    off_out = tmp_path / "off"
    on_out = tmp_path / "on"
    off_result = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB, ETHANOL_SDF, off_out, **FAST_FLAGSHIP_KWARGS
    )
    assert off_result["status"] == "ok", off_result.get("error")
    assert captured[-1]["has_guided_seeds"] is False
    assert "guided_seeds" not in captured[-1]["kwarg_names"]
    assert "guided_seeds" not in off_result

    on_result = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB,
        ETHANOL_SDF,
        on_out,
        **FAST_FLAGSHIP_KWARGS,
        guided_seeds=True,
    )
    assert on_result["status"] == "ok", on_result.get("error")
    assert on_result["claim_safe"] is False
    on_call = captured[-1]
    assert on_call["has_guided_seeds"] is True
    assert "guided_seeds" in on_call["kwarg_names"]
    seeds = guided_seed_tuples(on_call["guided_seeds"])
    assert len(seeds) == on_result["guided_seeds"]["seed_count"]
    assert on_result["guided_seeds"]["enabled"] is True
    assert on_result["guided_seeds"]["native_guided_seed_count"] == len(seeds)
    assert on_result["guided_seeds"]["seed_count"] == len(seeds)
    assert on_result["guided_seeds"]["claim_safe"] is False
    assert on_result["guided_seeds"]["calibrated"] is False
    assert on_result["guided_seeds"]["scientifically_validated"] is False
    assert on_result["guided_seeds"]["timings_sec"] >= 0.0
    assert len(on_result["guided_seeds"]["anchors"]) == on_result["guided_seeds"]["anchor_count"]
    assert len(on_result["guided_seeds"]["fingerprint_sha256"]) == 64
    assert on_result["guided_seeds"]["seeds"] == on_call["guided_seeds"]
    search_guided = on_result["search"]["guided_seeds"]
    assert search_guided["enabled"] is True
    assert search_guided["seed_count"] == len(seeds)
    assert search_guided["native_guided_seed_count"] == len(seeds)
    assert search_guided["fingerprint_sha256"] == on_result["guided_seeds"]["fingerprint_sha256"]
    assert on_result["search"]["guided_seed_count"] == len(seeds)
    assert on_result["search"]["guided_seed_requested_count"] == len(seeds)
    summary = json.loads((on_out / "summary.json").read_text(encoding="utf-8"))
    assert summary["guided_seeds"] == on_result["guided_seeds"]
    assert summary["search"]["guided_seeds"] == search_guided
    for name in ("summary.json", "top_poses.json", "top_poses.pdb", "top_poses.sdf", "receipt.json"):
        assert (on_out / name).is_file()
    receipt = json.loads((on_out / "receipt.json").read_text(encoding="utf-8"))
    assert "guided_seeds" not in receipt["outputs"]
    assert set(receipt) == {
        "run_id", "status", "inputs_sha256", "outputs", "elapsed_sec", "error",
    }

    # A bound native function without guided_seeds must fail closed, not run OFF.
    def unsupported_native(
        scorer_ctx,
        ref_coords,
        heavy_mask,
        bonds,
        rotatable_bonds,
        *,
        master_seed=7,
        exhaustiveness=16,
        mc_steps=0,
        grid_spacing=0.3,
        grid_margin=3.0,
        n_polish=24,
        cluster_rmsd=1.0,
        thread_count=4,
        mc_bfgs_iters=30,
        polish_bfgs_iters=120,
    ):
        raise AssertionError("unsupported native must not be called")

    monkeypatch.setattr(
        native_module, "run_rust_ils_docking", unsupported_native
    )
    failed = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB,
        ETHANOL_SDF,
        tmp_path / "unsupported",
        **FAST_FLAGSHIP_KWARGS,
        guided_seeds=True,
    )
    assert failed["status"] == "failed"
    assert "guided_seeds" in failed["error"]
    assert "does not support guided_seeds" in failed["error"]
    assert (tmp_path / "unsupported" / "receipt.json").is_file()
    failed_summary = json.loads(
        (tmp_path / "unsupported" / "summary.json").read_text(encoding="utf-8")
    )
    assert failed_summary["status"] == "failed"
    assert "guided_seeds" not in failed_summary

    # Legacy v1/Halton path cannot consume native guided seeds: fail closed.
    legacy_failed = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB,
        ETHANOL_SDF,
        tmp_path / "legacy_guided",
        top_k=1,
        refine=False,
        scorer_version="v1",
        guided_seeds=True,
    )
    assert legacy_failed["status"] == "failed"
    assert "guided_seeds" in legacy_failed["error"]
    assert "Rust ILS" in legacy_failed["error"]


@pytest.mark.parametrize("ligand_fixture", ["ethanol", "benzene"])
def test_pipeline_guided_seeds_real_on_ab_and_determinism(
    tmp_path: Path, ligand_fixture: str
) -> None:
    import betelgeuze_engine_v2_native as native_module

    if not docking_pipeline._native_binding_supports_guided_seeds(
        native_module.run_rust_ils_docking
    ):
        pytest.skip("pre-Wave3 native binding lacks guided_seeds support")
    if ligand_fixture == "ethanol":
        ligand_path = ETHANOL_SDF
    else:
        ligand_path = tmp_path / "benzene.sdf"
        ligand_path.write_text(_benzene_sdf(), encoding="utf-8")
    off_out = tmp_path / "off"
    on_first_out = tmp_path / "on_first"
    on_second_out = tmp_path / "on_second"
    off = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB, ligand_path, off_out, **FAST_FLAGSHIP_KWARGS
    )
    on_first = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB,
        ligand_path,
        on_first_out,
        **FAST_FLAGSHIP_KWARGS,
        guided_seeds=True,
    )
    on_second = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB,
        ligand_path,
        on_second_out,
        **FAST_FLAGSHIP_KWARGS,
        guided_seeds=True,
    )
    assert off["status"] == "ok", off.get("error")
    assert on_first["status"] == "ok", on_first.get("error")
    assert on_second["status"] == "ok", on_second.get("error")
    assert "guided_seeds" not in off

    guided = on_first["guided_seeds"]
    assert guided["enabled"] is True
    assert guided["seed_count"] == len(guided["seeds"])
    assert 1 <= guided["seed_count"] <= 4
    assert guided["anchor_count"] == len(guided["anchors"])
    assert 1 <= guided["anchor_count"] <= 3
    assert isinstance(guided["native_guided_seed_count"], int)
    assert guided["native_guided_seed_count"] > 0
    assert guided["native_guided_seed_count"] <= guided["seed_count"]
    assert guided["claim_safe"] is False
    assert guided["calibrated"] is False
    assert guided["scientifically_validated"] is False
    assert on_first["claim_safe"] is False
    assert off["claim_safe"] is False

    def without_timing(payload: dict) -> dict:
        return {
            key: value
            for key, value in payload.items()
            if key != "timings_sec"
        }

    assert without_timing(on_first["guided_seeds"]) == without_timing(
        on_second["guided_seeds"]
    )
    assert on_first["ranking"] == on_second["ranking"]
    first_poses = json.loads(
        (on_first_out / "top_poses.json").read_text(encoding="utf-8")
    )
    second_poses = json.loads(
        (on_second_out / "top_poses.json").read_text(encoding="utf-8")
    )
    first_poses.pop("run_id")
    second_poses.pop("run_id")
    assert first_poses == second_poses
    assert first_poses["claim_safe"] is False
    for name in ("top_poses.pdb", "top_poses.sdf"):
        assert (on_first_out / name).read_bytes() == (
            on_second_out / name
        ).read_bytes()
    sdf_text = (on_first_out / "top_poses.sdf").read_text(encoding="utf-8")
    assert ">  <BETELGEUZE_CLAIM_SAFE>\nfalse" in sdf_text
    on_summary = json.loads(
        (on_first_out / "summary.json").read_text(encoding="utf-8")
    )
    assert on_summary["guided_seeds"] == on_first["guided_seeds"]
    assert on_summary["claim_safe"] is False
    assert on_first["search"]["guided_seeds"]["enabled"] is True
    assert on_first["search"]["guided_seed_count"] == guided["native_guided_seed_count"]

    off_poses = json.loads(
        (off_out / "top_poses.json").read_text(encoding="utf-8")
    )
    off_coords = np.asarray(off_poses["poses"][0]["coordinates"], dtype=np.float64)
    on_coords = np.asarray(first_poses["poses"][0]["coordinates"], dtype=np.float64)
    top_pose_rmsd = float(
        np.sqrt(np.mean(np.sum((off_coords - on_coords) ** 2, axis=1)))
    )
    score_delta = float(
        on_first["ranking"][0]["score"] - off["ranking"][0]["score"]
    )
    assert math.isfinite(top_pose_rmsd) and top_pose_rmsd >= 0.0
    assert math.isfinite(score_delta)
    metrics = {
        "ligand_fixture": ligand_fixture,
        "mode": guided["mode"],
        "seed_count": guided["seed_count"],
        "native_guided_seed_count": guided["native_guided_seed_count"],
        "anchor_count": guided["anchor_count"],
        "fingerprint_sha256": guided["fingerprint_sha256"],
        "off_top_score": float(off["ranking"][0]["score"]),
        "on_top_score": float(on_first["ranking"][0]["score"]),
        "score_delta_on_minus_off": score_delta,
        "top_pose_rmsd_off_vs_on_angstrom": top_pose_rmsd,
        "guided_timings_sec": float(guided["timings_sec"]),
        "off_search_sec": float(off["timings_sec"]["search"]),
        "on_search_sec": float(on_first["timings_sec"]["search"]),
        "off_elapsed_sec": float(off["elapsed_sec"]),
        "on_elapsed_sec": float(on_first["elapsed_sec"]),
        "deterministic_repeat": True,
        "claim_safe": False,
    }
    print("GUIDED_SEEDS_AB " + json.dumps(metrics, sort_keys=True))
