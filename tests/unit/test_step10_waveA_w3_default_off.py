"""Wave 10A W3: default-off bit-exact gate + HIP flex fail-closed tests."""
from __future__ import annotations

import json
from pathlib import Path
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_OFF_MANIFEST = Path("/tmp/step10_wave10A/w3/default_off/manifest.json")

BASELINE = {
    '1gpk': {
        "value": 135.46930199393537,
        "ils": {
            'f64': {
                "scores": [-8.789583991407557, -7.072381375236599, -5.633734636770907, -4.174359781496878],
                "coord_sums": [319623.9880441623, 318422.5205133679, 322191.86789164547, 320089.2332106983],
            },
            'f32': {
                "scores": [-8.789583991411291, -6.257990338035243, -5.6337346367683905, -4.174359781496771],
                "coord_sums": [319623.98817715223, 322085.68708070804, 322191.86415350245, 320089.233060639],
            },
        },
    },
    '1h23': {
        "value": 4360.825109463706,
        "ils": {
            'f64': {
                "scores": [-13.874839693061892, -13.17761400513404, -12.788259988564914, -12.622108282687165],
                "coord_sums": [751080.6765458712, 755226.7757899283, 753982.0235877386, 783444.9620377332],
            },
            'f32': {
                "scores": [-15.406036845778612, -15.29296294166679, -14.692887948057335, -12.102985115341209],
                "coord_sums": [745297.2509206792, 761217.0420874469, 754102.8592997513, 773636.4907356151],
            },
        },
    },
    '3ag9': {
        "value": 4587.888257370013,
        "ils": {
            'f64': {
                "scores": [-18.202278583859357, -15.074568593170177, -14.593912028101116, -12.228663196744483],
                "coord_sums": [46110.54398074455, 73498.530842833, 33057.13066945594, 62325.04362392894],
            },
            'f32': {
                "scores": [-15.900184083783774, -15.65770653868029, -15.608264409649815, -15.59600570530017],
                "coord_sums": [46923.75414558529, 69730.59091961442, 54022.760408287904, 83315.05221440576],
            },
        },
    },
}

# Portable (SSE2, no FMA) f32 ILS baseline. f32 trajectories are sensitive to
# fused multiply-add contraction; the f64 baseline above is identical across
# architectures (verified) while f32 differs between portable SSE2 and
# x86-64-v3 AVX2/FMA builds (documented since Wave A).
PORTABLE_BASELINE_F32 = {
    "1gpk": {
        "scores": [
            -7.072381375209927,
            -5.633734636770925,
            -4.174359781495538,
            -4.1743597814831075,
        ],
        "coord_sums": [
            318422.527776384,
            322191.8677803249,
            320089.23511589144,
            320089.2392931437,
        ],
    },
    "1h23": {
        "scores": [
            -16.97580135334198,
            -16.37816438017915,
            -13.983216515556846,
            -13.418600209499619,
        ],
        "coord_sums": [
            745638.521603215,
            744195.0662093719,
            791908.5114719289,
            773896.1597242437,
        ],
    },
    "3ag9": {
        "scores": [
            -17.470576630067157,
            -17.062003636096833,
            -15.473768124490427,
            -15.366709821544053,
        ],
        "coord_sums": [
            42553.187803178414,
            44791.20075105026,
            63401.10268076921,
            59332.41426304821,
        ],
    },
}


def _case_from_manifest(entry):
    from betelgeuze_app import docking_pipeline as dp
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session
    from betelgeuze_engine_v2.docking.torsion_tree import detect_nested_rotatable_bonds

    pocket = entry["pocket"]
    lig = dp._load_structure(Path(entry["init_sdf"]), "ligand", backend="numpy")
    rec = dp._load_structure(Path(entry["receptor_pdb"]), "receptor", backend="numpy")
    pdef = dp._parse_pocket(
        pocket,
        np.asarray(lig.coordinates_np[0], dtype=np.float64),
        [str(a.element) for a in lig.atoms],
    )
    recf, ligp, _ = dp.prepare_scoring_systems(rec, lig, pocket=pdef)
    topo = detect_nested_rotatable_bonds(ligp)
    sess = ScorerV2Session(
        recf, ligp, pdef["center"], pdef["size"],
        rotors=topo.as_p0_rotors_for_rigid_groups(), config=ScorerV2Config(),
    )
    return sess, ligp, topo, np.ascontiguousarray(ligp.coordinates_np[0], dtype=np.float64)


@pytest.mark.skipif(
    not DEFAULT_OFF_MANIFEST.is_file(),
    reason="local 1gpk/1h23/3ag9 reconstruction manifest unavailable",
)
def test_default_off_flex_none_bit_exact_three_cases():
    import betelgeuze_engine_v2_native as native

    build_info = native.build_info()
    is_avx2_fma = str(build_info.get("fma", "")).lower() == "true"
    manifest = json.loads(DEFAULT_OFF_MANIFEST.read_text())
    observed = {}
    for entry in manifest["cases"]:
        cid = entry["case_id"]
        sess, ligp, topo, ref = _case_from_manifest(entry)
        val, _grad = sess.score_and_grad(ref, soft_core=False)
        terms = sess.score_terms(ref, soft_core=False)
        rec = {
            "value": float(val),
            "terms": {k: float(v) for k, v in terms.items()},
            "ils": {},
        }
        for prec in ("f64", "f32"):
            res = native.run_rust_ils_docking(
                sess._native, ref, list(topo.heavy_mask), list(topo.bonds),
                list(topo.rotatable_bonds), master_seed=7, exhaustiveness=4,
                mc_steps=10, n_polish=4, thread_count=2, grid_precision=prec,
            )
            rec["ils"][prec] = {
                "scores": [float(p["total_score"]) for p in res["poses"]],
                "coord_sums": [
                    float(np.sum(np.asarray(p["coordinates"], dtype=np.float64) ** 2))
                    for p in res["poses"]
                ],
            }
        observed[cid] = rec
    for cid, base in BASELINE.items():
        obs = observed[cid]
        assert abs(obs["value"] - base["value"]) == 0.0
        assert obs["ils"]["f64"]["scores"] == base["ils"]["f64"]["scores"]
        assert obs["ils"]["f64"]["coord_sums"] == base["ils"]["f64"]["coord_sums"]
        expected_f32 = (
            base["ils"]["f32"]
            if is_avx2_fma
            else PORTABLE_BASELINE_F32[cid]
        )
        assert obs["ils"]["f32"]["scores"] == expected_f32["scores"]
        assert obs["ils"]["f32"]["coord_sums"] == expected_f32["coord_sums"]


def _fixture_cases():
    from betelgeuze_app import docking_pipeline as dp
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session
    from betelgeuze_engine_v2.docking.torsion_tree import detect_nested_rotatable_bonds

    rec = dp._load_structure(
        ROOT / "tests/fixtures/step9_w2/1crn_protein.pdb", "receptor", backend="numpy"
    )
    lig = dp._load_structure(
        ROOT / "tests/fixtures/prepared_peptide_v1/ethanol_explicit.sdf",
        "ligand",
        backend="numpy",
    )
    pocket = {
        "center": [float(v) for v in np.mean(lig.coordinates_np[0], axis=0)],
        "size": [16.0, 16.0, 16.0],
    }
    pdef = dp._parse_pocket(
        pocket, np.asarray(lig.coordinates_np[0], dtype=np.float64),
        [str(a.element) for a in lig.atoms],
    )
    rec_p, lig_p, _ = dp.prepare_scoring_systems(rec, lig, pocket=pdef)
    topo = detect_nested_rotatable_bonds(lig_p)
    sess = ScorerV2Session(
        rec_p, lig_p, pdef["center"], pdef["size"],
        rotors=topo.as_p0_rotors_for_rigid_groups(), config=ScorerV2Config(),
    )
    ref = np.ascontiguousarray(lig_p.coordinates_np[0], dtype=np.float64)
    return [{
        "case_id": "fx_0", "scorer_v2_session": sess, "ref_coords": ref,
        "heavy_mask": list(topo.heavy_mask), "bonds": list(topo.bonds),
        "rotatable_bonds": list(topo.rotatable_bonds),
    }]


def test_hip_ils_flex_remains_fail_closed():
    from betelgeuze_engine_v2.docking import hip_ils_provider as provider

    assert provider.probe()["flex_residues_supported"] is False
    cases = _fixture_cases()
    with pytest.raises(ValueError, match="hip_ils_unsupported_physics"):
        provider.prepare_hip_ils_batch(cases, flex_residues=["A:1"])
