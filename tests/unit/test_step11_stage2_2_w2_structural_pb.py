"""Offline checks for the Step 11 Stage 2.2 W2 full 1,801 audit."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_DIR = REPO_ROOT / "benchmarks/docking_search_v2"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import step11_stage2_2_structural_pb_audit as audit  # noqa: E402

EVIDENCE_JSON = (
    SCRIPT_DIR
    / "evidence/step11_stage2_2_w2_structural_pb_audit.json"
)
EVIDENCE_MD = (
    SCRIPT_DIR
    / "evidence/step11_stage2_2_w2_structural_pb_audit.md"
)
SCRIPT_PATH = SCRIPT_DIR / "step11_stage2_2_structural_pb_audit.py"
MANIFEST_PATH = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/"
    "frozen_population_1801_manifest.json"
)
DETAIL_PATH = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/"
    "w2_structural_pb_1801_detail.json"
)
VAULT_ROOT = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault")
EXPECTED_MANIFEST_SHA256 = (
    "a751eb77d771a46519249684dedb253e3cf51018b27d7e542b3a39bf8718267b"
)


def _load_evidence() -> dict:
    return json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))


def _synthetic_entry(
    pdb_id: str,
    cluster_id: str,
    *,
    download_ok: bool = True,
    crystallography: str | None = "pass",
    pb_pass: bool = False,
    year: int = 2020,
) -> dict:
    crystallography_record = None
    if download_ok:
        crystallography_record = {
            "status": crystallography,
            "reason": (
                None
                if crystallography == "pass"
                else "occupancy_not_one"
            ),
        }
    posebusters_record = None
    if download_ok and crystallography == "pass":
        posebusters_record = {
            "status": "pass" if pb_pass else "reject",
            "reason": None if pb_pass else "pb_failed",
        }
    return {
        "pdb_id": pdb_id,
        "year": year,
        "preliminary_cluster_id": cluster_id,
        "preliminary_cluster_size": 1,
        "chosen_ligand": {"ccd": "LIG", "smiles": "C"},
        "download": {"ok": download_ok},
        "crystallography": crystallography_record,
        "posebusters": posebusters_record,
        "pb_pass": bool(pb_pass),
        "contacts": None,
    }


def test_denominator_conservation_and_funnel_classification():
    with pytest.raises(ValueError):
        audit.verify_denominator_conservation(
            1, 1, 1, 1, n_entries=5
        )
    exact = audit.verify_denominator_conservation(
        1, 1, 1, 2, n_entries=5
    )
    assert exact["holds"] is True
    assert exact["rhs"] == 5
    with pytest.raises(ValueError):
        audit.verify_denominator_conservation(
            -1, 1, 1, 4, n_entries=5
        )

    entries = [
        _synthetic_entry("D1", "C0", download_ok=False),
        _synthetic_entry(
            "D2", "C0", download_ok=True, crystallography="reject"
        ),
        _synthetic_entry(
            "D3", "C0", download_ok=True, crystallography="pass", pb_pass=False
        ),
        _synthetic_entry(
            "D4", "C0", download_ok=True, crystallography="pass", pb_pass=True
        ),
    ]
    funnel = audit.compute_funnel(entries, expected_entries=4)
    assert funnel["n_entries"] == 4
    assert funnel["download_ok"] == 3
    assert funnel["download_failed"] == 1
    assert funnel["cryst_pass"] == 2
    assert funnel["cryst_failed"] == 1
    assert funnel["pb_pass"] == 1
    assert funnel["pb_failed"] == 1
    assert funnel["conservation_ok"] is True
    assert funnel["pb_passed"] == 1
    assert funnel["cryst_pass"] + funnel["cryst_failed"] == funnel["download_ok"]
    assert funnel["pb_pass"] + funnel["pb_failed"] == funnel["cryst_pass"]
    assert funnel["download_ok"] + funnel["download_failed"] == 4

    corrupted = [dict(entry) for entry in entries]
    corrupted[0]["pb_pass"] = True
    with pytest.raises(RuntimeError):
        audit.compute_funnel(corrupted, expected_entries=4)
    with pytest.raises(RuntimeError):
        audit.compute_funnel(entries, expected_entries=5)


def _synthetic_structure_with_ligand():
    import gemmi

    structure = gemmi.Structure()
    structure.add_model(gemmi.Model("1"))
    chain = structure[0].add_chain(gemmi.Chain("A"))

    def add_residue(
        name,
        seqid,
        atoms,
        entity_type,
        subchain,
        entity_id,
    ):
        residue = gemmi.Residue()
        residue.name = name
        residue.seqid = gemmi.SeqId(seqid, " ")
        residue.entity_type = entity_type
        residue.subchain = subchain
        residue.entity_id = entity_id
        for atom_name, element, position in atoms:
            atom = gemmi.Atom()
            atom.name = atom_name
            atom.element = gemmi.Element(element)
            atom.pos = gemmi.Position(*position)
            atom.occ = 1.0
            residue.add_atom(atom)
        chain.add_residue(residue)
        return residue

    add_residue(
        "GLY",
        1,
        [("CA", "C", (1.0, 0.0, 0.0)), ("N", "N", (2.0, 0.0, 0.0))],
        gemmi.EntityType.Polymer,
        "A",
        "1",
    )
    # CA is exactly 5.0 A from ligand C1: inclusive contact boundary.
    add_residue(
        "ALA",
        2,
        [("CA", "C", (0.0, 5.0, 0.0))],
        gemmi.EntityType.Polymer,
        "A",
        "1",
    )
    # 5.0001 A from ligand C1: must be excluded.
    add_residue(
        "VAL",
        3,
        [("CA", "C", (0.0, -5.0001, 0.0))],
        gemmi.EntityType.Polymer,
        "A",
        "1",
    )
    add_residue(
        "LIG",
        4,
        [("C1", "C", (0.0, 0.0, 0.0)), ("C2", "C", (0.0, 1.0, 0.0))],
        gemmi.EntityType.NonPolymer,
        "B",
        "2",
    )
    return structure


def test_contact_extraction_consistency_and_cutoff_boundary():
    pytest.importorskip("gemmi")
    import gemmi

    structure = _synthetic_structure_with_ligand()
    result = audit.extract_contacts_from_structure(
        structure, None, "LIG"
    )
    assert result["ligand_chain"] == "A"
    assert result["ligand_label_asym_id"] == "B"
    assert result["ligand_heavy_atom_count"] == 2
    assert result["contacting_chain_count"] == 1
    assert len(result["all_polymer_chains"]) == 1
    chain_entry = result["contacting_chains"][0]
    assert chain_entry["auth_asym_id"] == "A"
    assert chain_entry["label_asym_id"] == "A"
    assert chain_entry["contact_residue_count"] == 2
    assert chain_entry["contact_atom_count"] == 6
    assert (
        chain_entry["contact_atom_count"]
        >= chain_entry["contact_residue_count"]
    )
    assert (
        0.0
        < chain_entry["min_heavy_atom_distance_angstrom"]
        <= 5.0
    )
    assert chain_entry["min_heavy_atom_distance_angstrom"] == pytest.approx(1.0)
    assert chain_entry["binding_site_sequence"] == "GA"
    assert len(chain_entry["binding_site_sequence"]) == chain_entry[
        "contact_residue_count"
    ]
    assert chain_entry["polymer_sequence"] == "GAV"
    assert (
        chain_entry["seq_sha256"]
        == hashlib.sha256(b"GAV").hexdigest()
    )
    polymer_chain = result["all_polymer_chains"][0]
    assert polymer_chain["polymer_sequence"] == "GAV"
    assert polymer_chain["seq_sha256"] == chain_entry["seq_sha256"]

    # Entity canonical sequence takes precedence when an entity_poly block exists.
    block = gemmi.cif.read_string(
        "data_x\n"
        "loop_\n"
        "_entity_poly.entity_id\n"
        "_entity_poly.pdbx_strand_id\n"
        "_entity_poly.pdbx_seq_one_letter_code_can\n"
        "1 A GAV\n"
    ).sole_block()
    with_block = audit.extract_contacts_from_structure(
        structure, block, "LIG"
    )
    assert (
        with_block["contacting_chains"][0]["sequence_source"]
        == "entity_poly_pdbx_seq_one_letter_code_can"
    )
    assert with_block["contacting_chains"][0]["polymer_sequence"] == "GAV"
    with pytest.raises(ValueError):
        audit.extract_contacts_from_structure(
            structure, block, "LIG", cutoff=0.0
        )
    with pytest.raises(ValueError):
        audit.extract_contacts_from_structure(structure, block, "NOPE")


def test_cluster_multi_entry_survival_accounting():
    entries = [
        # Entry #1 fails crystallography, entry #2 passes PB -> cluster survives.
        _synthetic_entry(
            "E1", "C1", download_ok=True, crystallography="reject", pb_pass=False
        ),
        _synthetic_entry(
            "E2", "C1", download_ok=True, crystallography="pass", pb_pass=True
        ),
        _synthetic_entry(
            "E3", "C2", download_ok=True, crystallography="pass", pb_pass=False
        ),
        _synthetic_entry("E4", "C3", download_ok=False),
        _synthetic_entry(
            "E5", "C3", download_ok=True, crystallography="pass", pb_pass=True
        ),
    ]
    clusters = [
        {"cluster_id": "C1", "members": ["E1", "E2"], "size": 2},
        {"cluster_id": "C2", "members": ["E3"], "size": 1},
        {"cluster_id": "C3", "members": ["E4", "E5"], "size": 2},
    ]
    funnel = audit.compute_funnel(entries, expected_entries=5)
    assert (
        funnel["download_failed"]
        + funnel["cryst_failed"]
        + funnel["pb_failed"]
        + funnel["pb_passed"]
        == 5
    )
    survival = audit.compute_cluster_survival(entries, clusters)
    assert survival["n_preliminary_clusters"] == 3
    assert survival["clusters_with_ge1_pb_pass"] == 2
    assert survival["clusters_with_0_pb_pass"] == 1
    assert survival["conservation_ok"] is True
    assert (
        survival["clusters_with_ge1_pb_pass"]
        + survival["clusters_with_0_pb_pass"]
        == 3
    )
    assert survival["multi_entry_clusters"] == 2
    assert survival["multi_entry_clusters_with_ge1_pb_pass"] == 2
    assert survival["clusters_survived_via_non_first_sorted_entry"] == 2
    c1 = next(
        row for row in survival["clusters"] if row["cluster_id"] == "C1"
    )
    assert c1["survived"] is True
    assert c1["n_pb_pass"] == 1
    assert c1["survived_via_non_first_entry"] is True

    rho = audit.compute_pair_weighted_rho(entries, clusters)
    assert rho["entries"] == 5
    assert rho["passed"] == 2
    assert rho["groups"] == 3
    assert rho["unordered_pairs"] == 2
    assert rho["pair_weighted_rho"] == pytest.approx(-1.0)


def test_non_sealing_and_zero_torch_guards(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "torch", None)
    guard = audit.verify_non_sealing_guard(
        vault_root=tmp_path, action_records=[]
    )
    assert guard["locked_v1_exists"] is False
    assert guard["locked_v1_absent"] is True
    assert guard["vault_sealed"] is False
    assert guard["vault_writes_performed"] is False
    assert guard["claim_flags"] == audit.CLAIM_FLAGS
    assert not any(guard["claim_flags"].values())
    assert len(guard["claim_flags"]) == 5
    assert guard["G4_STATUS"] == "BLOCKED"
    assert guard["G6_STATUS"] == "BLOCKED"
    assert guard["stage2_training_authorized"] is False
    assert guard["zero_torch_runtime"] is True
    assert guard["runs_verified"] is True
    assert guard["runs"] == {
        "docking_runs_executed": 0,
        "model_inferences_executed": 0,
        "rmsd_evaluations_executed": 0,
    }
    with pytest.raises(RuntimeError):
        audit.verify_non_sealing_guard(
            vault_root=tmp_path,
            action_records=[{"kind": "docking_run"}],
        )
    locked = tmp_path / "locked_v1"
    locked.mkdir()
    with pytest.raises(RuntimeError):
        audit.verify_non_sealing_guard(
            vault_root=tmp_path, action_records=[]
        )
    assert locked.is_dir()


def test_zero_torch_source_and_subprocess_import():
    source = SCRIPT_PATH.read_text(encoding="utf-8")
    assert not re.search(
        r"(?m)^\s*(?:import\s+torch|from\s+torch\b)", source
    )
    code = (
        "import sys; sys.modules['torch'] = None; "
        f"sys.path.insert(0, {str(SCRIPT_DIR)!r}); "
        "import step11_stage2_2_structural_pb_audit as m; "
        "assert m._torch_import_status()['zero_torch_runtime'] is True; "
        "assert m.verify_non_sealing_guard('/tmp/w2_test_no_vault')"
        "['claim_flags'] == m.CLAIM_FLAGS; "
        "print('ZERO_TORCH_OK')"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "ZERO_TORCH_OK" in result.stdout


def test_real_vault_locked_v1_absent_when_present(tmp_path):
    """Pre-sealing absence & synthetic post-sealing fail-closed guard on isolated vault fixture."""
    from tests.unit._vault_test_fixtures import (
        make_isolated_pre_sealing_vault,
        synthetic_readonly_post_sealing_vault,
    )

    isolated_vault = make_isolated_pre_sealing_vault(tmp_path)
    assert not (isolated_vault / "locked_v1").exists()
    guard = audit.verify_non_sealing_guard(isolated_vault, action_records=[])
    assert guard["locked_v1_exists"] is False
    with synthetic_readonly_post_sealing_vault(tmp_path) as (post_vault, _):
        with pytest.raises(RuntimeError):
            audit.verify_non_sealing_guard(post_vault, action_records=[])


def test_committed_evidence_size_scope_and_guards():
    raw = EVIDENCE_JSON.read_bytes()
    assert len(raw) < 2 * 1024 * 1024
    data = json.loads(raw)
    assert EVIDENCE_MD.is_file() and EVIDENCE_MD.stat().st_size > 0
    assert data["schema_id"] == audit.SCHEMA_ID
    assert data["worker"] == "W2"
    assert data["manifest"]["n_entries"] == 1801
    assert data["manifest"]["n_preliminary_clusters"] == 479
    assert data["manifest"]["sha256"] == EXPECTED_MANIFEST_SHA256
    assert data["source_sha256"] == hashlib.sha256(
        SCRIPT_PATH.read_bytes()
    ).hexdigest()
    assert len(data["entries"]) == 1801
    claim_flags = {
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }
    assert data["claim_flags"] == claim_flags
    assert data["guard"]["claim_flags"] == claim_flags
    assert data["G4_STATUS"] == "BLOCKED"
    assert data["G6_STATUS"] == "BLOCKED"
    assert data["guard"]["G4_STATUS"] == "BLOCKED"
    assert data["guard"]["G6_STATUS"] == "BLOCKED"
    assert data["stage2_training_authorized"] is False
    assert data["STAGE2_TRAINING_AUTHORIZED"] is False
    assert data["guard"]["stage2_training_authorized"] is False
    assert data["locked_v1_exists"] is False
    assert data["locked_v1_absent"] is True
    assert data["vault_sealed"] is False
    assert data["vault_writes_performed"] is False
    assert data["zero_torch_runtime"] is True
    assert data["runs"] == {
        "docking_runs_executed": 0,
        "model_inferences_executed": 0,
        "rmsd_evaluations_executed": 0,
    }
    assert data["docking_runs_executed"] == 0
    assert data["model_inferences_executed"] == 0
    assert data["rmsd_evaluations_executed"] == 0
    assert data["gpu_jobs"] == 0
    assert data["guard"]["runs_verified"] is True
    assert data["guard"]["forbidden_action_records"] == []

    forbidden_keys = {
        "polymer_sequence",
        "binding_site_sequence",
        "all_polymer_chains",
        "contacting_chains",
        "pdbx_seq_one_letter_code_can",
        "coordinates",
    }

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                assert key not in forbidden_keys, f"raw field leaked: {key}"
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(data)
    assert len(data["persistent_detail"]["sha256"]) == 64
    assert data["persistent_detail"]["bytes"] > 0


def test_committed_evidence_funnel_per_year_clusters_and_rho():
    data = _load_evidence()
    funnel = data["funnel"]
    assert funnel["n_entries"] == 1801
    assert (
        funnel["download_failed"]
        + funnel["cryst_failed"]
        + funnel["pb_failed"]
        + funnel["pb_passed"]
        == 1801
    )
    assert funnel["conservation_ok"] is True
    assert funnel["download_ok"] == 1801 - funnel["download_failed"]
    assert (
        funnel["cryst_pass"] + funnel["cryst_failed"]
        == funnel["download_ok"]
    )
    assert funnel["pb_pass"] + funnel["pb_failed"] == funnel["cryst_pass"]
    assert funnel["posebusters_checked"] == funnel["cryst_pass"]
    assert funnel["pb_passed"] == funnel["pb_pass"]

    entries = data["entries"]
    assert len(entries) == 1801
    assert len({entry["pdb_id"] for entry in entries}) == 1801
    assert sum(1 for entry in entries if entry["download_ok"]) == funnel[
        "download_ok"
    ]
    assert (
        sum(
            1
            for entry in entries
            if entry["crystallography_status"] == "pass"
        )
        == funnel["cryst_pass"]
    )
    assert sum(1 for entry in entries if entry["pb_pass"]) == funnel["pb_pass"]
    assert sum(
        1 for entry in entries if entry["pb_status"] == "pass"
    ) == funnel["pb_pass"]

    assert set(data["per_year"]) == {str(year) for year in range(2015, 2027)}
    assert sum(
        row["n_entries"] for row in data["per_year"].values()
    ) == 1801
    assert sum(
        row["download_ok"] for row in data["per_year"].values()
    ) == funnel["download_ok"]
    assert sum(
        row["cryst_pass"] for row in data["per_year"].values()
    ) == funnel["cryst_pass"]
    assert sum(
        row["pb_pass"] for row in data["per_year"].values()
    ) == funnel["pb_pass"]
    for row in data["per_year"].values():
        assert row["download_ok"] + row["download_failed"] == row["n_entries"]
        assert row["cryst_pass"] + row["cryst_failed"] == row["download_ok"]
        assert row["pb_pass"] + row["pb_failed"] == row["cryst_pass"]
        assert row["overall_structural_pb_pass_rate"] == pytest.approx(
            row["pb_pass"] / row["n_entries"]
        )

    observations = data["assumptions_comparison"]
    assert observations["w1_assumed_p_struct"] == pytest.approx(0.298929)
    assert observations["w1_assumed_p_pb_given_struct"] == pytest.approx(
        0.922342
    )
    assert observations[
        "w1_assumed_structural_pb_product"
    ] == pytest.approx(0.298929 * 0.922342)
    assert observations[
        "observed_structural_pb_product_over_total"
    ] == pytest.approx(funnel["pb_pass"] / 1801)

    survival = data["cluster_survival"]
    assert survival["n_preliminary_clusters"] == 479
    assert survival["entries_covered"] == 1801
    assert (
        survival["clusters_with_ge1_pb_pass"]
        + survival["clusters_with_0_pb_pass"]
        == 479
    )
    assert survival["conservation_ok"] is True
    assert len(survival["clusters"]) == 479
    assert sum(
        cluster["size"] for cluster in survival["clusters"]
    ) == 1801
    assert (
        sum(
            1 for cluster in survival["clusters"] if cluster["survived"]
        )
        == survival["clusters_with_ge1_pb_pass"]
    )
    assert sum(
        cluster["n_pb_pass"] for cluster in survival["clusters"]
    ) == funnel["pb_pass"]
    assert (
        survival["clusters_with_ge1_pb_pass"]
        == data["pair_weighted_rho"]["groups_with_pass"]
    )

    rho = data["pair_weighted_rho"]
    counts = [
        (cluster["size"], cluster["n_pb_pass"])
        for cluster in survival["clusters"]
    ]
    ordered_pairs = sum(n * (n - 1) for n, _ in counts)
    p = sum(k * (n - 1) for n, k in counts) / ordered_pairs
    joint = sum(k * (k - 1) for _, k in counts) / ordered_pairs
    expected_rho = (joint - p * p) / (p * (1.0 - p))
    assert rho["entries"] == 1801
    assert rho["passed"] == funnel["pb_pass"]
    assert rho["groups"] == 479
    assert rho["unordered_pairs"] == ordered_pairs // 2
    assert rho["pair_endpoint_pass_rate"] == pytest.approx(p)
    assert rho["pair_joint_pass_rate"] == pytest.approx(joint)
    assert rho["pair_weighted_rho"] == pytest.approx(expected_rho)
    assert rho["stage2_1_historical_rho"] == pytest.approx(
        0.3352278514288797
    )
    assert rho["delta_vs_stage2_1_rho"] == pytest.approx(
        expected_rho - 0.3352278514288797
    )

    contacts = data["contacts"]
    assert contacts["pb_pass_structures"] == funnel["pb_pass"]
    assert contacts["invariants_ok"] is True
    assert contacts["contact_cutoff_angstrom"] == 5.0
    assert contacts["pb_pass_structures_with_contact_extraction"] == funnel[
        "pb_pass"
    ]
    posebusters = data["posebusters"]
    assert posebusters["posebusters_version"] == "0.3.1"
    assert posebusters["configs"] == ["dock", "redock"]
    assert posebusters["checked_count"] == funnel["cryst_pass"]
    assert posebusters["pass_count"] == funnel["pb_pass"]
    assert posebusters["require_all_boolean_checks_pass_both_configs"] is True
    assert posebusters["docking_or_inference_used"] is False

    cross_check = data["cross_check_historical"]
    assert cross_check["all_overlaps_agree"] is True
    assert cross_check["total_mismatches"] == 0
    assert (
        cross_check["existing772"]["pb_agreement_count"]
        == cross_check["existing772"][
            "manifest_entries_with_is_existing772_flag"
        ]
    )
    assert (
        cross_check["representative39"]["structural_agreement_count"]
        == cross_check["representative39"]["overlap_entries"]
    )


def test_manifest_provenance_when_present():
    if not MANIFEST_PATH.is_file():
        pytest.skip("frozen 1801 manifest absent on CI")
    raw = MANIFEST_PATH.read_bytes()
    data = _load_evidence()
    assert hashlib.sha256(raw).hexdigest() == data["manifest"]["sha256"]
    manifest = json.loads(raw)
    assert manifest["n_entries"] == 1801
    assert manifest["n_preliminary_clusters"] == 479
    assert len(manifest["entries"]) == 1801
    assert len(manifest["preliminary_clusters"]) == 479
    assert {entry["pdb_id"] for entry in manifest["entries"]} == {
        entry["pdb_id"] for entry in data["entries"]
    }


def test_persistent_detail_hash_and_contact_invariants_when_present():
    data = _load_evidence()
    if not DETAIL_PATH.is_file():
        pytest.skip("persistent Stage-2.2 W2 detail JSON absent on CI")
    raw = DETAIL_PATH.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == data["persistent_detail"][
        "sha256"
    ]
    assert len(raw) == data["persistent_detail"]["bytes"]
    detail = json.loads(raw)
    assert detail["schema_id"] == audit.DETAIL_SCHEMA_ID
    assert detail["manifest_sha256"] == data["manifest"]["sha256"]
    assert len(detail["entries"]) == 1801
    pb_pass_entries = [
        entry for entry in detail["entries"] if entry["pb_pass"] is True
    ]
    assert len(pb_pass_entries) == data["funnel"]["pb_pass"]
    for entry in detail["entries"]:
        if entry["pb_pass"] is False:
            assert entry.get("contacts") is None
            continue
        chosen = entry["chosen_ligand"]
        assert chosen["ccd"]
        assert chosen["canonical_smiles"]
        assert chosen["inchikey"]
        contacts = entry["contacts"]
        assert isinstance(contacts, dict)
        assert contacts["contact_cutoff_angstrom"] == 5.0
        all_poly = {
            chain["auth_asym_id"]: chain
            for chain in contacts["all_polymer_chains"]
        }
        assert all_poly
        for chain in contacts["all_polymer_chains"]:
            assert chain["seq_sha256"] == hashlib.sha256(
                chain["polymer_sequence"].encode("utf-8")
            ).hexdigest()
            assert chain["polymer_sequence"]
        for chain in contacts["contacting_chains"]:
            assert chain["contact_residue_count"] > 0
            assert (
                chain["contact_atom_count"]
                >= chain["contact_residue_count"]
            )
            assert (
                0.0
                < chain["min_heavy_atom_distance_angstrom"]
                <= 5.0
            )
            assert chain["seq_sha256"] == hashlib.sha256(
                chain["polymer_sequence"].encode("utf-8")
            ).hexdigest()
            assert len(chain["binding_site_sequence"]) == chain[
                "contact_residue_count"
            ]
            assert chain["auth_asym_id"] in all_poly
            assert (
                all_poly[chain["auth_asym_id"]]["seq_sha256"]
                == chain["seq_sha256"]
            )
