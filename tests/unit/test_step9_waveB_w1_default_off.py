"""Step 9 Wave B W1 default-off bit-exact gate (1gpk, 1h23, 3ag9).

Compares the new Wave B isolated native wheel with ``ScorerV2Config()``
(``metal_coordination=False``, ``keep_binding_waters=False``) against the
installed Wave A portable native wheel on exact pairwise terms/gradients,
3D affinity grid f64/f32 evaluation, and small deterministic f64/f32 ILS
searches.  Requires a Wave A baseline native package directory; skips with a
clear reason when no baseline package is available in the environment.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config

ROOT = Path(__file__).resolve().parents[2]
PARITY = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/"
    "step5_parity_cases"
)
CASF_MANIFEST = Path("/tmp/betelgeuze_casf85/manifest.json")
BASELINE_SITE_CANDIDATES_PORTABLE = (
    Path("/tmp/step9_waveB_w1_site_waveA_baseline"),
    Path("/tmp/step9_waveB_w1_baseline_waveA_site"),
)
BASELINE_SITE_CANDIDATES_AVX2 = (
    Path("/tmp/step9_w3_turn2_site_avx2"),
    Path("/tmp/step9_waveB_w1_site_waveA_avx2_baseline"),
)


def _case_data() -> dict[str, dict[str, str]]:
    if not CASF_MANIFEST.is_file():
        pytest.skip("CASF-85 manifest unavailable")
    manifest = json.loads(CASF_MANIFEST.read_text(encoding="utf-8"))
    by_id = {
        str(case.get("case_id") or case.get("pdb_id")): case
        for case in manifest.get("cases", [])
    }
    if "3ag9" not in by_id:
        pytest.skip("3ag9 missing from CASF-85 manifest")
    cases = {
        "1gpk": {
            "receptor": str(PARITY / "1gpk" / "1gpk_receptor.pdb"),
            "ligand": str(PARITY / "1gpk" / "1gpk_smiles_init_ligand.sdf"),
            "pocket": str(PARITY / "1gpk" / "1gpk_pocket.json"),
        },
        "1h23": {
            "receptor": str(PARITY / "1h23" / "1h23_receptor.pdb"),
            "ligand": str(PARITY / "1h23" / "1h23_smiles_init_ligand.sdf"),
            "pocket": str(PARITY / "1h23" / "1h23_pocket.json"),
        },
        "3ag9": {
            "receptor": str(by_id["3ag9"]["receptor_pdb"]),
            "ligand": str(by_id["3ag9"]["init_sdf"]),
            "pocket": str(by_id["3ag9"]["pocket_json"]),
        },
    }
    for case in cases.values():
        for value in case.values():
            if not Path(value).is_file():
                pytest.skip(f"default-off verification input missing: {value}")
    return cases


def _baseline_site(arch_profile: str) -> Path | None:
    candidates = (
        BASELINE_SITE_CANDIDATES_AVX2
        if "avx2" in str(arch_profile).lower()
        or "v3" in str(arch_profile).lower()
        else BASELINE_SITE_CANDIDATES_PORTABLE
    )
    for candidate in candidates:
        if (
            (candidate / "betelgeuze_engine_v2_native" / "__init__.py").is_file()
        ):
            return candidate
    return None


def test_default_off_exact_zero_delta_on_1gpk_1h23_3ag9(tmp_path: Path) -> None:
    import betelgeuze_engine_v2_native as new_native

    try:
        arch_profile = str(new_native.build_info().get("arch_profile", "portable"))
    except Exception:
        arch_profile = "portable"
    baseline_site = _baseline_site(arch_profile)
    if baseline_site is None:
        pytest.skip(
            f"Wave A baseline native site copy not available for arch {arch_profile}"
        )
    new_site = Path(new_native.__file__).resolve().parents[1]
    if new_site.resolve() == baseline_site.resolve():
        pytest.skip("baseline and current native resolve to the same site")
    cases = _case_data()
    probe = tmp_path / "default_off_probe.py"
    probe.write_text(
        """
import json
import sys
import numpy as np
from pathlib import Path
import betelgeuze_engine_v2_native as native
from betelgeuze_app import docking_pipeline as dp
from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session
from betelgeuze_engine_v2.docking.torsion_tree import detect_nested_rotatable_bonds

cases = json.loads(Path(sys.argv[1]).read_text())
out = {"native_file": native.__file__, "cases": {}}
for name, spec in sorted(cases.items()):
    rec0 = dp._load_structure(Path(spec["receptor"]), "receptor", backend="numpy")
    lig0 = dp._load_structure(Path(spec["ligand"]), "ligand", backend="numpy")
    pdef = dp._parse_pocket(
        spec["pocket"],
        lig0.coordinates_np[0],
        [atom.element for atom in lig0.atoms],
    )
    recf, lig, _ = dp.prepare_scoring_systems(rec0, lig0, pocket=pdef)
    rec, _ = dp.crop_receptor_to_pocket(
        recf, pdef, pair_cutoff_angstrom=8.0, margin_angstrom=4.0
    )
    rotors = dp.detect_ligand_rotors(lig)
    cfg = ScorerV2Config()
    sess = ScorerV2Session(
        rec, lig, pdef["center"], pdef["size"], rotors=rotors, config=cfg
    )
    coords = lig.coordinates_np[0]
    terms = sess.score_terms(coords, soft_core=False)
    value, grad = sess.score_and_grad(coords, soft_core=False)
    entry = {
        "terms": {k: float(v) for k, v in terms.items()},
        "value": float(value),
        "grad": grad.tolist(),
        "grid": {},
        "ils": {},
    }
    topo = detect_nested_rotatable_bonds(lig)
    ref = np.ascontiguousarray(coords, dtype=np.float64)
    for precision in ("f64", "f32"):
        grid = native.NativeAffinityGrid(
            sess._native, spacing=0.30, margin=3.0, grid_precision=precision
        )
        energy, ggrid = grid.eval_total_and_grad(sess._native, coords)
        entry["grid"][precision] = {
            "energy": float(energy),
            "grad": ggrid.tolist(),
        }
        ils = native.run_rust_ils_docking(
            sess._native,
            ref,
            list(topo.heavy_mask),
            list(topo.bonds),
            list(topo.rotatable_bonds),
            master_seed=7,
            exhaustiveness=4,
            mc_steps=10,
            n_polish=4,
            thread_count=2,
            grid_precision=precision,
        )
        entry["ils"][precision] = {
            "scores": [float(p["total_score"]) for p in ils["poses"]],
            "coord_sums": [
                float(np.sum(np.asarray(p["coordinates"]) ** 2))
                for p in ils["poses"]
            ],
        }
    out["cases"][name] = entry
Path(sys.argv[2]).write_text(json.dumps(out, sort_keys=True))
""".strip()
        + "\n",
        encoding="utf-8",
    )
    cases_path = tmp_path / "cases.json"
    cases_path.write_text(json.dumps(cases), encoding="utf-8")
    outputs = {}
    for label, site in (("baseline", baseline_site), ("new", new_site)):
        out_path = tmp_path / f"{label}.json"
        env = {
            **os.environ,
            "PYTHONPATH": f"{site}:{ROOT}",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        proc = subprocess.run(
            [sys.executable, "-B", str(probe), str(cases_path), str(out_path)],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=600,
        )
        assert proc.returncode == 0, f"{label} probe failed:\n{proc.stderr}"
        outputs[label] = json.loads(out_path.read_text(encoding="utf-8"))
    assert outputs["new"]["native_file"] != outputs["baseline"]["native_file"]
    overall_max = 0.0
    for name in ("1gpk", "1h23", "3ag9"):
        new_case = outputs["new"]["cases"][name]
        base_case = outputs["baseline"]["cases"][name]
        assert set(new_case["terms"]) == set(base_case["terms"])
        for key, new_val in new_case["terms"].items():
            max_delta = abs(new_val - base_case["terms"][key])
            overall_max = max(overall_max, max_delta)
            assert max_delta == 0.0, f"{name} {key}: {max_delta}"
        assert new_case["value"] == base_case["value"]
        grad_delta = float(
            np.max(np.abs(np.asarray(new_case["grad"]) - np.asarray(base_case["grad"])))
        )
        overall_max = max(overall_max, grad_delta)
        assert grad_delta == 0.0
        for precision in ("f64", "f32"):
            grid_new = new_case["grid"][precision]
            grid_base = base_case["grid"][precision]
            grid_delta = abs(grid_new["energy"] - grid_base["energy"])
            grid_grad_delta = float(
                np.max(
                    np.abs(
                        np.asarray(grid_new["grad"]) - np.asarray(grid_base["grad"])
                    )
                )
            )
            overall_max = max(overall_max, grid_delta, grid_grad_delta)
            assert grid_delta == 0.0 and grid_grad_delta == 0.0
            ils_new = new_case["ils"][precision]
            ils_base = base_case["ils"][precision]
            assert len(ils_new["scores"]) == len(ils_base["scores"])
            score_delta = max(
                (
                    abs(a - b)
                    for a, b in zip(ils_new["scores"], ils_base["scores"])
                ),
                default=0.0,
            )
            coord_delta = max(
                (
                    abs(a - b)
                    for a, b in zip(ils_new["coord_sums"], ils_base["coord_sums"])
                ),
                default=0.0,
            )
            overall_max = max(overall_max, score_delta, coord_delta)
            assert score_delta == 0.0 and coord_delta == 0.0
    assert overall_max == 0.0
    assert ScorerV2Config().metal_coordination is False
    assert ScorerV2Config().keep_binding_waters is False
