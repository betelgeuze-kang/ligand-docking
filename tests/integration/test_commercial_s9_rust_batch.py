"""Stage 9: native Rust batch scoring, fallback metadata, and conformers."""
from __future__ import annotations
import json
import math
from pathlib import Path
import sys
import time
import types
import pytest
import torch
from betelgeuze_app.docking_pipeline import run_docking_pipeline
from betelgeuze_app.docking_scoring import (
    DEFAULT_DIRECTIONAL_HBOND_WEIGHT,
    DEFAULT_ELECTROSTATICS_WEIGHT,
    build_pocket_definition,
    build_scoring_session,
    prepare_scoring_systems,
    score_pose_batch,
    score_pose_coordinates,
)
from betelgeuze_engine_v2.docking.scorer_v1 import ChemistryPoseScorerV1
from betelgeuze_engine_v2.io import parse_pdb, parse_sdf_v2000
ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "prepared_peptide_v1"
RECEPTOR = FIXTURES / "asg_heavy.pdb"
LIGAND = FIXTURES / "ethanol_explicit.sdf"
POCKET = {"center": [-4.0, 2.0, 0.0], "size": [10.0, 8.0, 8.0]}
CORE_TERMS = (
    "typed_vdw", "electrostatics", "directional_hbond",
    "hydrophobic_contact", "desolvation_proxy", "torsion_energy",
    "ligand_strain", "weak_pocket_prior",
)
COUNT_TERMS = (
    "hbond_count", "hydrophobic_contact_count", "buried_polar_count",
    "receptor_candidate_pair_count", "ligand_pair_count",
)
@pytest.fixture(scope="module")
def prepared():
    receptor = parse_pdb(RECEPTOR.read_text(encoding="utf-8"), source_id="receptor")
    ligand = parse_sdf_v2000(LIGAND.read_text(encoding="utf-8"), source_id="ligand")
    charged_receptor, charged_ligand, meta = prepare_scoring_systems(
        receptor, ligand, pocket=POCKET
    )
    pdef = build_pocket_definition(POCKET, source="fixture_explicit")
    session = build_scoring_session(
        charged_receptor, charged_ligand, pdef, charge_metadata=meta
    )
    return {
        "charged_receptor": charged_receptor,
        "charged_ligand": charged_ligand,
        "charge_metadata": meta,
        "pocket_definition": pdef,
        "session": session,
    }
def _ligand_coordinates(prepared) -> torch.Tensor:
    return prepared["charged_ligand"].coordinates[0].detach().to(dtype=torch.float64)
def _candidate_payloads(ligand_coordinates: torch.Tensor, count: int):
    center = ligand_coordinates.mean(dim=0)
    centered = ligand_coordinates - center
    rows = []
    for index in range(count):
        angle = 0.07 * index
        cosine, sine = math.cos(angle), math.sin(angle)
        rotation = torch.tensor(
            [[cosine, -sine, 0.0], [sine, cosine, 0.0], [0.0, 0.0, 1.0]],
            dtype=torch.float64,
        )
        translation = torch.tensor(
            [0.03 * index, -0.02 * index, 0.015 * index], dtype=torch.float64
        )
        rows.append(
            {
                "candidate_id": f"cand-{index}",
                "proposal_index": 10 + index,
                "coordinates": centered @ rotation.T + center + translation,
                "rotation": rotation,
                "translation": translation,
            }
        )
    return rows
def _build_with_failure(prepared) -> dict:
    session = build_scoring_session(
        prepared["charged_receptor"],
        prepared["charged_ligand"],
        prepared["pocket_definition"],
        charge_metadata=prepared["charge_metadata"],
    )
    assert session.scorer.backend.value == "python_reference"
    metadata = session.charge_metadata
    assert metadata["scorer_backend_active"] == "python_reference"
    assert metadata["scorer_backend_fallback_used"] is True
    return metadata
def test_native_backend_activation_metadata(prepared) -> None:
    pytest.importorskip("betelgeuze_engine_v2_native")
    session = prepared["session"]
    metadata = session.charge_metadata
    assert session.scorer.backend.value == "rust_cpu_required"
    assert metadata["scorer_backend_active"] == "rust_cpu_required"
    assert metadata["scorer_backend_fallback_reason"] == ""
    assert metadata["scorer_backend_fallback_used"] is False
    options = metadata["scorer_backend_options"]
    assert 1 <= options["thread_count"] <= 8 and options["max_batch_size"] == 64
    assert session.scorer.backend_options.thread_count == options["thread_count"]
    assert session.scorer.backend_options.max_batch_size == 64
    attempts = metadata["scorer_backend_attempts"]
    assert attempts and attempts[-1]["status"] == "succeeded"
    config = metadata["scorer_config"]
    assert config["electrostatics_weight"] == pytest.approx(DEFAULT_ELECTROSTATICS_WEIGHT)
    assert config["directional_hbond_weight"] == pytest.approx(
        DEFAULT_DIRECTIONAL_HBOND_WEIGHT
    )
    assert config["claim_safe"] is False
def test_native_constructor_and_import_failures_fall_back_explicitly(
    prepared, monkeypatch
) -> None:
    native_module = pytest.importorskip("betelgeuze_engine_v2_native")
    class FailingNativeContext:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("injected native scorer constructor failure")
    monkeypatch.setattr(native_module, "NativeScorerContext", FailingNativeContext)
    metadata = _build_with_failure(prepared)
    assert metadata["scorer_backend_fallback_reason"] == (
        "RuntimeError: injected native scorer constructor failure"
    )
    failed = [
        attempt for attempt in metadata["scorer_backend_attempts"]
        if attempt["status"] == "failed"
    ]
    assert failed and failed[0]["exception_type"] == "RuntimeError"
    assert "injected native scorer constructor failure" in failed[0]["exception_message"]
    monkeypatch.setitem(sys.modules, "betelgeuze_engine_v2_native", None)
    metadata = _build_with_failure(prepared)
    assert "ModuleNotFoundError" in metadata["scorer_backend_fallback_reason"]
    failed_names = {
        attempt["attempt"] for attempt in metadata["scorer_backend_attempts"]
        if attempt["status"] == "failed"
    }
    assert failed_names == {"native_import"}
def test_score_pose_batch_matches_single_and_uses_batch_api(
    prepared, monkeypatch
) -> None:
    session = prepared["session"]
    ligand_coordinates = _ligand_coordinates(prepared)
    candidates = _candidate_payloads(ligand_coordinates, 6)
    candidates[-1] = types.SimpleNamespace(
        candidate_id="cand-object",
        coordinates=candidates[-1]["coordinates"],
        rotation=candidates[-1]["rotation"],
        translation=candidates[-1]["translation"],
    )
    calls: list[int] = []
    original_batch = ChemistryPoseScorerV1.score_terms_batch
    def counting_batch(self, proposals):
        rows = tuple(proposals)
        calls.append(len(rows))
        return original_batch(self, rows)
    monkeypatch.setattr(ChemistryPoseScorerV1, "score_terms_batch", counting_batch)
    started = time.perf_counter()
    batch_results, failures = score_pose_batch(
        session, candidates, seed=7, start_proposal_index=50
    )
    batch_elapsed = time.perf_counter() - started
    assert calls == [6] and failures == []
    assert all(result is not None for result in batch_results)
    started = time.perf_counter()
    single_results = []
    for index, candidate in enumerate(candidates):
        is_mapping = isinstance(candidate, dict)
        coordinates = candidate["coordinates"] if is_mapping else candidate.coordinates
        rotation = candidate["rotation"] if is_mapping else candidate.rotation
        translation = candidate["translation"] if is_mapping else candidate.translation
        proposal_index = candidate["proposal_index"] if is_mapping else 50 + index
        single_results.append(
            score_pose_coordinates(
                session, coordinates, proposal_index=proposal_index, seed=7,
                rotation=rotation, translation=translation,
            )
        )
    single_elapsed = time.perf_counter() - started
    for batch_terms, single_terms in zip(batch_results, single_results, strict=True):
        assert batch_terms is not None
        for term in (*CORE_TERMS, "total_score"):
            assert abs(float(batch_terms[term]) - float(single_terms[term])) < 1.0e-6
        for count in COUNT_TERMS:
            assert batch_terms[count] == single_terms[count]
    assert batch_elapsed <= max(1.0, 3.0 * single_elapsed)
def test_score_pose_batch_chunks_and_isolates_failures(prepared, monkeypatch) -> None:
    session = prepared["session"]
    ligand_coordinates = _ligand_coordinates(prepared)
    calls: list[int] = []
    original_batch = ChemistryPoseScorerV1.score_terms_batch
    def counting_batch(self, proposals):
        rows = tuple(proposals)
        calls.append(len(rows))
        return original_batch(self, rows)
    monkeypatch.setattr(ChemistryPoseScorerV1, "score_terms_batch", counting_batch)
    results, failures = score_pose_batch(
        session, _candidate_payloads(ligand_coordinates, 66)
    )
    assert calls == [64, 2] and failures == []
    assert all(result is not None for result in results)
    bad_candidates = _candidate_payloads(ligand_coordinates, 3)
    bad_candidates[1] = dict(
        bad_candidates[1],
        coordinates=torch.full_like(ligand_coordinates, float("nan")),
    )
    results, failures = score_pose_batch(session, bad_candidates)
    assert [result is not None for result in results] == [True, False, True]
    assert len(failures) == 1 and failures[0]["index"] == 1
    assert failures[0]["stage"] == "proposal_build"
    assert "finite" in failures[0]["error"]
    def raising_batch(self, proposals):
        rows = tuple(proposals)
        if len(rows) > 1:
            raise RuntimeError("injected batch failure")
        return original_batch(self, rows)
    monkeypatch.setattr(ChemistryPoseScorerV1, "score_terms_batch", raising_batch)
    isolated_results, isolated_failures = score_pose_batch(
        session, _candidate_payloads(ligand_coordinates, 4)
    )
    assert all(result is not None for result in isolated_results)
    assert isolated_failures == []
def test_pipeline_reports_conformer_and_batch_summary(tmp_path) -> None:
    out_dir = tmp_path / "run"
    result = run_docking_pipeline(
        RECEPTOR, LIGAND, out_dir, top_k=1, refine=False, max_conformers=4
    )
    assert result["status"] == "ok", result.get("error")
    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["max_conformers"] == 4
    conformers = summary["conformers"]
    assert conformers["requested"] == 4 and conformers["selected"] >= 1
    assert "method" in conformers and isinstance(conformers["rdkit_used"], bool)
    if not conformers["available"]:
        assert conformers["fallback_reason"]
    scoring = summary["scoring"]
    assert scoring["scorer_backend_active"] in {
        "rust_cpu_required", "python_reference",
    }
    assert 1 <= scoring["batch_size"] <= 64 and scoring["batch_count"] >= 1
    assert scoring["batch_scoring_used"] is True
    assert scoring["batch_api"] == "score_terms_batch"
    assert scoring["batch_candidate_count"] == summary["counts"]["scored_candidates"]
    assert summary["search"]["successful_count"] == summary["counts"]["scored_candidates"]
    assert summary["timings_sec"]["conformers"] >= 0.0
    assert summary["timings_sec"]["batch_scoring"] >= 0.0
def test_pipeline_accepts_c1_conformer_contract_with_stub(
    monkeypatch, tmp_path
) -> None:
    def fake_generate(ligand, *, max_conformers=8, seed=7, rmsd_threshold=0.5):
        base = ligand.coordinates[0].detach().to(dtype=torch.float64).clone()
        shifted = base.clone()
        shifted[:, 0] += 0.25
        conformers = [base, shifted][: int(max_conformers)]
        metadata = {
            "method": "rdkit_etkdgv3_mmff_or_uff",
            "requested": int(max_conformers),
            "generated": len(conformers),
            "selected": len(conformers),
            "rdkit_used": True,
            "rdkit_version": "stub",
            "optimizer": "mmff",
            "rmsd_threshold": float(rmsd_threshold),
            "seed": int(seed),
            "energies": [0.0] * len(conformers),
            "fallback_reason": "",
            "atom_count": int(ligand.atom_count),
            "heavy_atom_count": int(ligand.atom_count),
            "scientifically_validated": False,
            "claim_safe": False,
            "source": "input_ligand_connectivity_only",
        }
        return conformers, metadata
    stub = types.ModuleType("betelgeuze_app.docking_conformers")
    stub.generate_ligand_conformers = fake_generate
    monkeypatch.setitem(sys.modules, "betelgeuze_app.docking_conformers", stub)
    out_dir = tmp_path / "stub_run"
    result = run_docking_pipeline(
        RECEPTOR, LIGAND, out_dir, top_k=1, refine=False, max_conformers=2
    )
    assert result["status"] == "ok", result.get("error")
    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    conformers = summary["conformers"]
    assert conformers["requested"] == 2 and conformers["selected"] == 2
    assert conformers["method"] == "rdkit_etkdgv3_mmff_or_uff"
    assert conformers["rdkit_used"] is True
    if summary["search"]["multi_conformer_search"]:
        assert summary["search"]["conformer_count"] == 2
        assert summary["search"]["budget"] == 96
        assert summary["search"]["fine_candidate_count"] >= 96
        assert summary["scoring"]["batch_count"] >= 2
        assert summary["counts"]["scored_candidates"] == summary["search"][
            "successful_count"
        ]
    else:
        assert "conformer_coordinates" in conformers["search_conformer_fallback_reason"]
        assert summary["search"]["budget"] == 64
        assert summary["scoring"]["batch_count"] == 1
