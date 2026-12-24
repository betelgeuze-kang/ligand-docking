"""Step 6 Wave 2 tests: strict mmCIF receptor ingest and opt-in RCSB cleaning."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import numpy as np
import pytest

import betelgeuze_app.docking_pipeline as docking_pipeline
from betelgeuze_engine_v2.io import (
    MMCIFParseError,
    PDBParseError,
    parse_mmcif_receptor,
    parse_pdb,
)
from betelgeuze_engine_v2._numpy_molecular import canonical_system_sha256

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
RECEPTOR_PDB = FIXTURES / "prepared_peptide_v1" / "asg_heavy.pdb"
LIGAND_SDF = FIXTURES / "prepared_peptide_v1" / "ethanol_explicit.sdf"
MINI_CIF = FIXTURES / "tier_beta" / "mini_protein.cif"

FAST_FLAGSHIP_KWARGS = {
    "top_k": 1,
    "refine": False,
    "scorer_version": "v2",
    "search_engine": "ils",
    "ils_exhaustiveness": 2,
    "ils_mc_steps": 0,
    "ils_n_polish": 4,
    "ils_thread_count": 2,
    "ils_grid_spacing": 0.40,
}
PROBE_ENV = {
    **os.environ,
    "OMP_NUM_THREADS": "2",
    "OPENBLAS_NUM_THREADS": "2",
    "MKL_NUM_THREADS": "2",
    "RAYON_NUM_THREADS": "2",
    "PYTHONDONTWRITEBYTECODE": "1",
}


def _cif_loop(headers: list[str], rows: list[list[str]]) -> str:
    return "\n".join(
        [
            "data_test",
            "#",
            "loop_",
            *headers,
            *(" ".join(row) for row in rows),
            "#",
            "",
        ]
    )


MMCIF_HEADERS = [
    "_atom_site.group_PDB",
    "_atom_site.id",
    "_atom_site.type_symbol",
    "_atom_site.label_atom_id",
    "_atom_site.label_alt_id",
    "_atom_site.label_comp_id",
    "_atom_site.label_asym_id",
    "_atom_site.label_seq_id",
    "_atom_site.Cartn_x",
    "_atom_site.Cartn_y",
    "_atom_site.Cartn_z",
    "_atom_site.occupancy",
    "_atom_site.B_iso_or_equiv",
    "_atom_site.pdbx_formal_charge",
    "_atom_site.auth_atom_id",
    "_atom_site.auth_comp_id",
    "_atom_site.auth_asym_id",
    "_atom_site.auth_seq_id",
    "_atom_site.pdbx_PDB_ins_code",
    "_atom_site.pdbx_PDB_model_num",
]


def _mmcif_row(
    *,
    record: str = "ATOM",
    serial: int = 1,
    element: str = "C",
    atom: str = "CA",
    altloc: str = ".",
    comp: str = "ALA",
    chain: str = "A",
    seq: str = "1",
    xyz: tuple[float, float, float] = (0.0, 0.0, 0.0),
    occupancy: str = "1.00",
    b_factor: str = "10.0",
    charge: str = "0",
    auth_atom: str | None = None,
    auth_comp: str | None = None,
    auth_chain: str | None = None,
    auth_seq: str | None = None,
    insertion: str = "?",
    model: str = "1",
) -> list[str]:
    return [
        record,
        str(serial),
        element,
        atom,
        altloc,
        comp,
        chain,
        seq,
        f"{xyz[0]:.3f}",
        f"{xyz[1]:.3f}",
        f"{xyz[2]:.3f}",
        occupancy,
        b_factor,
        charge,
        auth_atom if auth_atom is not None else atom,
        auth_comp if auth_comp is not None else comp,
        auth_chain if auth_chain is not None else chain,
        auth_seq if auth_seq is not None else seq,
        insertion,
        model,
    ]


def _write_receptor_cif_from_pdb(target: Path) -> str:
    headers = [
        "_atom_site.group_PDB",
        "_atom_site.id",
        "_atom_site.type_symbol",
        "_atom_site.label_atom_id",
        "_atom_site.label_comp_id",
        "_atom_site.label_asym_id",
        "_atom_site.label_seq_id",
        "_atom_site.Cartn_x",
        "_atom_site.Cartn_y",
        "_atom_site.Cartn_z",
        "_atom_site.occupancy",
        "_atom_site.B_iso_or_equiv",
        "_atom_site.pdbx_formal_charge",
        "_atom_site.auth_atom_id",
        "_atom_site.auth_comp_id",
        "_atom_site.auth_asym_id",
        "_atom_site.auth_seq_id",
        "_atom_site.pdbx_PDB_ins_code",
        "_atom_site.pdbx_PDB_model_num",
    ]
    rows = []
    for line in RECEPTOR_PDB.read_text(encoding="utf-8").splitlines():
        if not line.startswith(("ATOM  ", "HETATM")):
            continue
        record = line[0:6].strip()
        serial = int(line[6:11])
        atom = line[12:16].strip()
        comp = line[17:20].strip()
        chain = line[21:22].strip()
        seq = line[22:26].strip()
        insertion = line[26:27].strip() or "?"
        x = float(line[30:38])
        y = float(line[38:46])
        z = float(line[46:54])
        occupancy = float(line[54:60])
        b_factor = float(line[60:66])
        element = line[76:78].strip()
        rows.append(
            [
                record,
                str(serial),
                element,
                atom,
                comp,
                chain,
                seq,
                f"{x:.3f}",
                f"{y:.3f}",
                f"{z:.3f}",
                f"{occupancy:.2f}",
                f"{b_factor:.2f}",
                "0",
                atom,
                comp,
                chain,
                seq,
                insertion,
                "1",
            ]
        )
    text = _cif_loop(headers, rows)
    target.write_text(text, encoding="utf-8")
    return text


_AA3_TO_1 = {
    "ALA": "A",
    "GLY": "G",
    "SER": "S",
    "LEU": "L",
    "VAL": "V",
    "PHE": "F",
    "GLN": "Q",
    "TRP": "W",
    "HIS": "H",
    "THR": "T",
}


def test_mini_protein_fixture_parses_canonical_receptor() -> None:
    text = MINI_CIF.read_text(encoding="utf-8")
    system = parse_mmcif_receptor(text, source_id="mini_protein.cif")
    assert system.atom_count == 10
    assert system.model_count == 1
    assert len(system.residues) == 10
    assert len(system.chains) == 1
    assert [chain.chain_id for chain in system.chains] == ["A"]
    assert [atom.name for atom in system.atoms] == ["CA"] * 10
    assert [atom.element for atom in system.atoms] == ["C"] * 10
    assert [residue.name for residue in system.residues] == [
        "ALA", "GLY", "SER", "LEU", "VAL",
        "PHE", "GLN", "TRP", "HIS", "THR",
    ]
    assert "".join(_AA3_TO_1[row.name] for row in system.residues) == "AGSLVFQWHT"
    assert [residue.sequence_number for residue in system.residues] == list(range(1, 11))
    assert [atom.serial for atom in system.atoms] == list(range(1, 11))
    assert [atom.residue_index for atom in system.atoms] == list(range(10))
    coords = system.coordinates_np[0]
    assert coords.shape == (10, 3)
    np.testing.assert_allclose(coords[0], [1.458, 0.0, 0.0])
    np.testing.assert_allclose(coords[1], [3.988, 2.847, 0.0])
    assert not system.bonds
    assert system.provenance.source_format == "mmcif"
    assert system.provenance.source_digest_verified is True
    assert system.provenance.chemistry_validated is False
    assert system.provenance.claim_safe is False
    assert system.metadata["claim_safe"] is False
    assert system.metadata["altloc_policy"] == "reject"
    assert system.metadata["altloc_audit"]["skipped_atom_count"] == 0
    assert system.metadata["altloc_audit"]["resolved_group_count"] == 0


def test_mmcif_synthetic_altloc_occupancy_charge_insertion_and_auth_fallback() -> None:
    rows = [
        _mmcif_row(serial=1, element="N", atom="N", xyz=(0.0, 0.0, 0.0)),
        _mmcif_row(
            serial=2, element="C", atom="CA", altloc="A", xyz=(1.0, 0.0, 0.0),
            occupancy="0.40", b_factor="11.0", charge="1",
        ),
        _mmcif_row(
            serial=3, element="C", atom="CA", altloc="B", xyz=(1.5, 0.0, 0.0),
            occupancy="0.60", b_factor="12.0", charge="1",
        ),
        _mmcif_row(
            serial=4, element="C", atom="CB", xyz=(2.0, 0.0, 0.0),
            b_factor="13.0", charge="-1", insertion="?",
        ),
        _mmcif_row(
            serial=5, element="N", atom="N", comp="GLY", seq="2",
            xyz=(3.0, 0.0, 0.0), auth_seq="102", insertion="A",
        ),
        _mmcif_row(
            serial=6, element="C", atom="CA", comp="GLY", seq="2",
            xyz=(4.0, 0.0, 0.0), auth_seq="102", insertion="A",
        ),
        _mmcif_row(
            record="HETATM", serial=7, element="O", atom=".",
            altloc=".", comp="HOH", chain=".", seq=".",
            xyz=(5.0, 0.0, 0.0), occupancy="1.00", b_factor="14.0",
            auth_atom="O", auth_chain="W", auth_seq="501", insertion="?",
        ),
    ]
    text = _cif_loop(MMCIF_HEADERS, rows)

    with pytest.raises(MMCIFParseError, match="altloc"):
        parse_mmcif_receptor(text)

    first = parse_mmcif_receptor(text, altloc_policy="first")
    assert [atom.serial for atom in first.atoms] == [1, 2, 4, 5, 6, 7]
    selected_ca = first.atoms[1]
    assert selected_ca.altloc == "A"
    assert selected_ca.occupancy == pytest.approx(0.40)
    assert selected_ca.b_factor == pytest.approx(11.0)
    assert selected_ca.formal_charge == 1
    assert first.atoms[2].formal_charge == -1
    assert first.metadata["altloc_audit"]["skipped_atom_count"] == 1
    assert first.metadata["altloc_audit"]["skipped_serials"] == [3]
    assert first.metadata["altloc_audit"]["resolved_group_count"] == 1
    # Insertion code separates a residue; auth fallbacks fill missing labels.
    assert [
        (residue.name, residue.sequence_number, residue.insertion_code)
        for residue in first.residues
    ] == [
        ("ALA", 1, ""),
        ("GLY", 2, "A"),
        ("HOH", 501, ""),
    ]
    assert first.residues[2].entity_type == "non_polymer"
    assert first.residues[2].hetero is True
    assert first.atoms[-1].name == "O"
    assert [chain.chain_id for chain in first.chains] == ["A", "W"]

    highest = parse_mmcif_receptor(
        text, altloc_policy="highest_occupancy"
    )
    assert [atom.serial for atom in highest.atoms] == [1, 3, 4, 5, 6, 7]
    selected_b = highest.atoms[1]
    assert selected_b.altloc == "B"
    assert selected_b.occupancy == pytest.approx(0.60)
    assert selected_b.b_factor == pytest.approx(12.0)
    assert highest.coordinates_np[0][1].tolist() == pytest.approx([1.5, 0.0, 0.0])
    assert highest.metadata["altloc_audit"]["skipped_serials"] == [2]
    assert highest.provenance.metadata["altloc_policy"] == "highest_occupancy"
    assert highest.provenance.metadata["altloc_audit"]["skipped_atom_count"] == 1

    # Explicit model selection is supported while >1 model remains rejected by default.
    model1_row = _mmcif_row(serial=8, element="C", atom="CA", comp="GLY", seq="2")
    model2_row = _mmcif_row(
        serial=9, element="C", atom="CA", comp="GLY", seq="2", model="2"
    )
    multi_text = _cif_loop(
        MMCIF_HEADERS,
        [
            _mmcif_row(serial=1, element="N", atom="N"),
            model1_row,
            model2_row,
        ],
    )
    with pytest.raises(MMCIFParseError, match="multiple mmCIF models"):
        parse_mmcif_receptor(multi_text)
    model2 = parse_mmcif_receptor(multi_text, model_number=2)
    assert [atom.serial for atom in model2.atoms] == [9]
    assert model2.metadata["model_number"] == 2


def test_mmcif_prefers_blank_altloc_and_records_struct_conn() -> None:
    blank_rows = [
        _mmcif_row(serial=1, element="C", atom="CA", altloc=".", occupancy="0.20"),
        _mmcif_row(
            serial=2, element="C", atom="CA", altloc="A", occupancy="0.90",
            xyz=(9.0, 0.0, 0.0),
        ),
    ]
    blank_text = _cif_loop(MMCIF_HEADERS, blank_rows)
    for policy in ("first", "highest_occupancy"):
        system = parse_mmcif_receptor(blank_text, altloc_policy=policy)
        assert [atom.serial for atom in system.atoms] == [1]
        assert system.atoms[0].altloc == ""
        assert system.metadata["altloc_audit"]["preferred_blank_altloc_count"] == 1
        assert system.metadata["altloc_audit"]["skipped_serials"] == [2]

    struct_conn = (
        "loop_\n"
        "_struct_conn.id\n"
        "_struct_conn.conn_type_id\n"
        "cov1 covale\n"
        "cov2 covale\n"
    )
    text = _cif_loop(
        MMCIF_HEADERS,
        [
            _mmcif_row(serial=1, element="N", atom="N"),
            _mmcif_row(serial=2, element="C", atom="CA"),
        ],
    )
    text_with_conn = text + struct_conn
    with pytest.raises(MMCIFParseError, match="struct_conn"):
        parse_mmcif_receptor(text_with_conn)
    with pytest.raises(MMCIFParseError, match="cannot be represented"):
        parse_mmcif_receptor(text_with_conn, connectivity_policy="reject_unrepresented")

    recorded = parse_mmcif_receptor(
        text_with_conn, connectivity_policy="record_unrepresented"
    )
    assert not recorded.bonds
    assert recorded.metadata["connectivity_audit"]["struct_conn_record_count"] == 2
    assert recorded.metadata["connectivity_audit"]["struct_conn_record_counts"] == {
        "struct_conn": 2
    }
    assert recorded.metadata["connectivity_audit"]["bonds_fabricated_from_struct_conn"] is False
    assert recorded.metadata["connectivity_claim_blocker"] == "mmcif_struct_conn_not_materialized"
    assert recorded.provenance.metadata["unrepresented_connectivity_policy"] == "record_unrepresented"
    assert recorded.provenance.metadata["unrepresented_connectivity_record_counts"] == {
        "struct_conn": 2
    }
    assert recorded.provenance.chemistry_validated is False
    assert recorded.provenance.claim_safe is False


def _mmcif_row_with_bad_serial(serial: object) -> list[str]:
    row = _mmcif_row(serial=1)
    row[1] = str(serial)
    return row


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("", "invalid mmCIF syntax"),
        ("data_x\n_entry.id x\n", "no _atom_site loop"),
        (
            "data_x\nloop_\n_atom_site.id\n",
            "empty_loop",
        ),
        (
            _cif_loop(
                MMCIF_HEADERS,
                [_mmcif_row(serial=1, xyz=(float("nan"), 0.0, 0.0))],
            ),
            "non-finite",
        ),
        (
            _cif_loop(
                MMCIF_HEADERS,
                [_mmcif_row(serial=1, element="XX")],
            ),
            "unsupported or missing element",
        ),
        (
            _cif_loop(
                MMCIF_HEADERS,
                [_mmcif_row_with_bad_serial("bad")],
            ),
            "invalid integer",
        ),
    ],
)
def test_mmcif_malformed_inputs_fail_closed(text: str, match: str) -> None:
    with pytest.raises(MMCIFParseError, match=match):
        parse_mmcif_receptor(text)


def _pdb_atom(
    serial: int,
    name: str,
    element: str,
    x: float,
    *,
    altloc: str = "",
    occupancy: float = 1.0,
    residue: str = "ALA",
    chain: str = "A",
    resseq: int = 1,
    insertion: str = "",
) -> str:
    return (
        f"{'ATOM':<6}{serial:5d} {name:<4}{altloc:1}{residue:>3} {chain:1}"
        f"{resseq:4d}{insertion:1}   "
        f"{x:8.3f}{0.0:8.3f}{0.0:8.3f}{occupancy:6.2f}{10.0:6.2f}"
        f"          {element:>2}  "
    )


def test_pdb_altloc_opt_in_resolution_conect_cleanup_and_default_reject() -> None:
    rows = [
        _pdb_atom(1, "N", "N", 0.0),
        _pdb_atom(2, "CA", "C", 1.0, altloc="A", occupancy=0.40),
        _pdb_atom(3, "CA", "C", 1.5, altloc="B", occupancy=0.60),
        _pdb_atom(4, "CB", "C", 2.0, occupancy=0.20),
        _pdb_atom(5, "CB", "C", 2.5, altloc="A", occupancy=0.90),
        "CONECT    1    2    3",
        "CONECT    2    4",
        "CONECT    4    1    5",
        "END",
    ]
    text = "\n".join(rows) + "\n"
    with pytest.raises(PDBParseError, match="alternate locations"):
        parse_pdb(text)

    first = parse_pdb(text, altloc_policy="first")
    assert [atom.serial for atom in first.atoms] == [1, 2, 4]
    assert [atom.altloc for atom in first.atoms] == ["", "A", ""]
    assert [(bond.atom_i, bond.atom_j) for bond in first.bonds] == [
        (0, 1),
        (0, 2),
        (1, 2),
    ]
    assert first.metadata["altloc_audit"]["skipped_serials"] == [3, 5]
    assert first.metadata["altloc_audit"]["skipped_atom_count"] == 2
    assert first.metadata["altloc_audit"]["preferred_blank_altloc_count"] == 1

    highest = parse_pdb(text, altloc_policy="highest_occupancy")
    assert [atom.serial for atom in highest.atoms] == [1, 3, 4]
    assert [atom.altloc for atom in highest.atoms] == ["", "B", ""]
    assert highest.coordinates_np[0][1].tolist() == pytest.approx([1.5, 0.0, 0.0])
    assert [(bond.atom_i, bond.atom_j) for bond in highest.bonds] == [(0, 1), (0, 2)]
    assert highest.metadata["altloc_audit"]["skipped_serials"] == [2, 5]
    assert highest.metadata["altloc_audit"]["preferred_blank_altloc_count"] == 1
    assert highest.provenance.metadata["altloc_policy"] == "highest_occupancy"
    assert highest.provenance.metadata["altloc_audit"]["skipped_atom_count"] == 2
    assert highest.metadata["altloc_policy"] == "highest_occupancy"

    # Default strict parsing remains metadata-identical and rejects invalid policies.
    default_system = parse_pdb(RECEPTOR_PDB.read_text(encoding="utf-8"))
    explicit_system = parse_pdb(
        RECEPTOR_PDB.read_text(encoding="utf-8"),
        altloc_policy="reject",
        connectivity_policy="reject_unrepresented",
    )
    assert canonical_system_sha256(default_system) == canonical_system_sha256(
        explicit_system
    )
    assert "altloc_policy" not in default_system.metadata
    assert "altloc_audit" not in default_system.metadata
    assert "altloc_policy" not in default_system.provenance.metadata
    with pytest.raises(ValueError, match="altloc_policy"):
        parse_pdb(text, altloc_policy="bad")


def _rcsb_style_pdb_text(*, include_link: bool = True) -> str:
    lines = RECEPTOR_PDB.read_text(encoding="utf-8").splitlines()
    output: list[str] = []
    inserted = False
    for line in lines:
        if line.startswith("ATOM  ") and not inserted:
            line = line.ljust(80)
            alt_a = (
                line[:16]
                + "A"
                + line[17:54]
                + f"{0.40:6.2f}"
                + line[60:]
            )
            alt_b = (
                alt_a[:6]
                + f"{17:5d}"
                + alt_a[11:16]
                + "B"
                + alt_a[17:54]
                + f"{0.60:6.2f}"
                + alt_a[60:]
            )
            output.extend([alt_a, alt_b])
            inserted = True
            continue
        output.append(line)
    if include_link:
        end_index = next(
            (i for i, line in enumerate(output) if line.startswith("END")),
            len(output),
        )
        output.insert(
            end_index,
            "LINK         CA  ALA A   1                 CB  ALA A   2     1555   1555  1.25",
        )
    return "\n".join(output) + "\n"


def test_pdb_rcsb_style_requires_both_opt_in_policies() -> None:
    text = _rcsb_style_pdb_text()
    default_text = _rcsb_style_pdb_text(include_link=False)
    with pytest.raises(PDBParseError, match="connectivity records"):
        parse_pdb(text)
    with pytest.raises(PDBParseError, match="connectivity records"):
        parse_pdb(text, altloc_policy="highest_occupancy")
    with pytest.raises(PDBParseError, match="alternate locations"):
        parse_pdb(text, connectivity_policy="record_unrepresented")
    with pytest.raises(PDBParseError, match="alternate locations"):
        parse_pdb(default_text, connectivity_policy="record_unrepresented")

    parsed = parse_pdb(
        text,
        altloc_policy="highest_occupancy",
        connectivity_policy="record_unrepresented",
    )
    assert parsed.atom_count == 16
    assert not parsed.bonds
    assert parsed.metadata["altloc_audit"]["skipped_atom_count"] == 1
    assert parsed.metadata["altloc_audit"]["skipped_serials"] == [1]
    assert parsed.provenance.metadata["unrepresented_connectivity_record_counts"] == {
        "LINK": 1
    }
    assert parsed.metadata["connectivity_claim_blocker"] == "pdb_link_or_ssbond_not_materialized"
    assert parsed.provenance.claim_safe is False


def test_pipeline_pdb_cleaning_strict_vs_opt_in_and_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rcsb_path = tmp_path / "rcsb_style.pdb"
    rcsb_text = _rcsb_style_pdb_text()
    rcsb_path.write_text(rcsb_text, encoding="utf-8")

    strict_result = docking_pipeline.run_docking_pipeline(
        rcsb_path, LIGAND_SDF, tmp_path / "strict_fail",
        **FAST_FLAGSHIP_KWARGS,
    )
    assert strict_result["status"] == "failed"
    assert "connectivity records" in strict_result["error"]

    cleaned_result = docking_pipeline.run_docking_pipeline(
        rcsb_path,
        LIGAND_SDF,
        tmp_path / "cleaned",
        **FAST_FLAGSHIP_KWARGS,
        receptor_cleaning=True,
    )
    assert cleaned_result["status"] == "ok", cleaned_result.get("error")
    assert cleaned_result["claim_safe"] is False
    assert cleaned_result["ranking"]
    assert cleaned_result["receptor_cleaning"] == "rcsb_opt_in"
    assert cleaned_result["receptor_altloc_policy"] == "highest_occupancy"
    assert cleaned_result["receptor_connectivity_policy"] == "record_unrepresented"
    cleaned_summary = json.loads(
        (tmp_path / "cleaned" / "summary.json").read_text(encoding="utf-8")
    )
    assert cleaned_summary["receptor_cleaning"] == "rcsb_opt_in"
    assert (tmp_path / "cleaned" / "top_poses.sdf").is_file()

    # Explicit opt-in policy combination also succeeds.
    explicit_result = docking_pipeline.run_docking_pipeline(
        rcsb_path,
        LIGAND_SDF,
        tmp_path / "explicit_clean",
        **FAST_FLAGSHIP_KWARGS,
        receptor_altloc_policy="first",
        receptor_connectivity_policy="record_unrepresented",
    )
    assert explicit_result["status"] == "ok", explicit_result.get("error")
    assert explicit_result["receptor_altloc_policy"] == "first"

    # CLI --clean-rcsb-receptor succeeds; strict CLI fails for the same input.
    from betelgeuze_app import cli as app_cli

    cli_base = [
        "dock",
        "--receptor", str(rcsb_path),
        "--ligand", str(LIGAND_SDF),
        "--preset", "beta-r35",
        "--top-k", "1",
        "--no-refine",
        "--ils-exhaustiveness", "2",
        "--ils-n-polish", "4",
        "--ils-thread-count", "2",
        "--ils-grid-spacing", "0.40",
    ]
    assert app_cli.main([*cli_base, "--out-dir", str(tmp_path / "cli_strict")]) == 1
    strict_cli_payload = json.loads(capsys.readouterr().out)
    assert strict_cli_payload["status"] == "failed"
    assert app_cli.main(
        [
            *cli_base,
            "--out-dir", str(tmp_path / "cli_clean"),
            "--clean-rcsb-receptor",
        ]
    ) == 0
    clean_cli_payload = json.loads(capsys.readouterr().out)
    assert clean_cli_payload["status"] == "ok"
    assert clean_cli_payload["claim_safe"] is False
    assert clean_cli_payload["ranking"]
    assert clean_cli_payload["receptor_cleaning"] == "rcsb_opt_in"
    assert Path(clean_cli_payload["top_poses_sdf_path"]).is_file()


def test_pipeline_default_pdb_strict_results_are_unchanged(tmp_path: Path) -> None:
    default_out = tmp_path / "default"
    explicit_out = tmp_path / "explicit"
    default_result = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB, LIGAND_SDF, default_out, **FAST_FLAGSHIP_KWARGS
    )
    explicit_result = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB,
        LIGAND_SDF,
        explicit_out,
        **FAST_FLAGSHIP_KWARGS,
        receptor_cleaning="strict",
    )
    assert default_result["status"] == "ok", default_result.get("error")
    assert explicit_result["status"] == "ok", explicit_result.get("error")
    assert "receptor_cleaning" not in default_result
    assert "receptor_cleaning" not in explicit_result
    assert default_result["ranking"] == explicit_result["ranking"]
    default_poses = json.loads(
        (default_out / "top_poses.json").read_text(encoding="utf-8")
    )
    explicit_poses = json.loads(
        (explicit_out / "top_poses.json").read_text(encoding="utf-8")
    )
    default_poses.pop("run_id")
    explicit_poses.pop("run_id")
    assert default_poses == explicit_poses
    assert (default_out / "top_poses.pdb").read_bytes() == (
        explicit_out / "top_poses.pdb"
    ).read_bytes()
    default_summary = json.loads(
        (default_out / "summary.json").read_text(encoding="utf-8")
    )
    explicit_summary = json.loads(
        (explicit_out / "summary.json").read_text(encoding="utf-8")
    )
    for key in ("ranking", "counts", "pocket", "backend"):
        assert default_summary[key] == explicit_summary[key]


def test_pipeline_cif_receptor_zero_torch_pipeline_and_cli(tmp_path: Path) -> None:
    cif_path = tmp_path / "receptor.cif"
    _write_receptor_cif_from_pdb(cif_path)
    probe = textwrap.dedent(
        """
        import contextlib, io, json, sys
        from pathlib import Path

        sys.modules["torch"] = None
        receptor, ligand, out_pipeline, out_cli = map(Path, sys.argv[1:5])

        import betelgeuze_app.docking_pipeline as pipeline
        result = pipeline.run_docking_pipeline(
            receptor, ligand, out_pipeline,
            top_k=1, refine=False, scorer_version="v2",
            search_engine="ils", ils_exhaustiveness=2, ils_mc_steps=0,
            ils_n_polish=4, ils_thread_count=2, ils_grid_spacing=0.40,
        )
        assert sys.modules.get("torch") is None, "torch imported on cif pipeline"
        assert result["status"] == "ok", result.get("error")
        assert result["claim_safe"] is False
        assert result["ranking"]
        assert Path(result["top_poses_sdf_path"]).is_file()
        assert "receptor_cleaning" not in result

        from betelgeuze_app.cli import main
        cli_buffer = io.StringIO()
        with contextlib.redirect_stdout(cli_buffer):
            return_code = main([
                "dock",
                "--receptor", str(receptor),
                "--ligand", str(ligand),
                "--out-dir", str(out_cli),
                "--preset", "beta-r35",
                "--top-k", "1",
                "--no-refine",
                "--ils-exhaustiveness", "2",
                "--ils-n-polish", "4",
                "--ils-thread-count", "2",
                "--ils-grid-spacing", "0.40",
            ])
        assert return_code == 0, return_code
        assert sys.modules.get("torch") is None, "torch imported on cif cli"
        cli_result = json.loads(cli_buffer.getvalue())
        assert cli_result["status"] == "ok", cli_result.get("error")
        assert cli_result["claim_safe"] is False
        assert Path(cli_result["top_poses_sdf_path"]).is_file()
        assert (out_cli / "summary.json").is_file()
        print(json.dumps({
            "status": cli_result["status"],
            "pipeline_ranking": len(result["ranking"]),
            "cli_ranking": len(cli_result["ranking"]),
            "torch_entry_is_none": sys.modules.get("torch") is None,
        }))
        """
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            probe,
            str(cif_path),
            str(LIGAND_SDF),
            str(tmp_path / "cif_pipeline_out"),
            str(tmp_path / "cif_cli_out"),
        ],
        cwd=str(ROOT),
        env=PROBE_ENV,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode == 0, proc.stderr
    info = json.loads(proc.stdout.strip().splitlines()[-1])
    assert info["status"] == "ok"
    assert info["torch_entry_is_none"] is True
    assert info["pipeline_ranking"] >= 1
    assert info["cli_ranking"] >= 1
    summary = json.loads(
        (tmp_path / "cif_pipeline_out" / "summary.json").read_text(encoding="utf-8")
    )
    assert summary["counts"]["receptor_atoms"] == 16
    assert summary["claim_safe"] is False

    # Ligand .cif input fails cleanly while preserving a receipt.
    failed = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB, cif_path, tmp_path / "ligand_cif_fail", **FAST_FLAGSHIP_KWARGS
    )
    assert failed["status"] == "failed"
    assert "ligand" in failed["error"] and ".cif" in failed["error"]
    receipt = json.loads(
        (tmp_path / "ligand_cif_fail" / "receipt.json").read_text(encoding="utf-8")
    )
    assert receipt["status"] == "failed"
    assert receipt["outputs"] == {"summary": "summary.json"}
