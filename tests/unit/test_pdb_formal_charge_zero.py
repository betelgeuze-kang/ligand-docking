"""Regression test for explicit zero formal charge ('0', '0+', '0-') in PDB columns 79-80."""

from __future__ import annotations

import pytest

from betelgeuze_engine_v2.io.pdb import PDBParseError, _formal_charge, parse_pdb


def test_formal_charge_accepts_explicit_zero_variants() -> None:
    for token in ("", "  ", "0", "0 ", " 0", "0+", "0-", "+0", "-0"):
        assert _formal_charge(token) == 0
    assert _formal_charge("1+") == 1
    assert _formal_charge("2-") == -2
    with pytest.raises(PDBParseError):
        _formal_charge("10")
    with pytest.raises(PDBParseError):
        _formal_charge("X+")


def test_parse_pdb_handles_explicit_zero_charge_column() -> None:
    pdb_text = (
        "ATOM      1  N   ALA A   1       1.000   2.000   3.000  1.00 10.00           N0 \n"
        "ATOM      2  CA  ALA A   1       2.458   2.000   3.000  1.00 10.00           C0 \n"
        "ATOM      3  O   ALA A   1       3.000   3.100   3.000  1.00 10.00           O1-\n"
        "END\n"
    )
    system = parse_pdb(pdb_text, source_id="zero-charge-regression")
    assert system.atom_count == 3
    assert [a.formal_charge for a in system.atoms] == [0, 0, -1]
