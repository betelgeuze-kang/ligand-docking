"""Step 12 Track 1 Stage 1: bio-metal element coverage and H-metal clash fix."""

from __future__ import annotations

import math

import pytest
import torch

from betelgeuze_engine_v2.docking.p0_validity import (
    DEFAULT_RADII_ANGSTROM,
    METAL_ELEMENTS,
    RadiusPolicy,
    ValidityDiagnosticConfig,
    ValidityDiagnosticError,
    diagnose_pose,
)
import betelgeuze_engine_v2.docking.p0_validity.diagnostics as diagnostics_module
from betelgeuze_engine_v2.docking.p0_validity.diagnostics import (
    METAL_ELEMENTS as DIAGNOSTIC_METAL_ELEMENTS,
    P0_RADII_TABLE_ID,
    POSEBUSTERS_VDW_RADII_ANGSTROM,
    RECEPTOR_HYDROGEN_METAL_CLASH_EXEMPT_ELEMENTS,
    RadiusPolicy as DiagnosticRadiusPolicy,
    ValidityDiagnosticConfig as DiagnosticConfig,
)

NEW_METALS = ("NI", "MN", "CU", "K", "CD", "HG")
NEW_ORGANIC_ELEMENTS = ("B", "SI", "SE")
NEW_ELEMENTS = NEW_METALS + NEW_ORGANIC_ELEMENTS
EXPECTED_METAL_ELEMENTS = frozenset(
    {
        "ZN", "MG", "FE", "MN", "CA", "CU", "CO",
        "NI", "NA", "K", "CD", "HG",
    }
)


def _ligand_chain():
    coordinates = torch.tensor(
        [
            [0.0, 0.0, 0.0],
            [1.4, 0.0, 0.0],
            [2.4, 1.2, 0.0],
        ],
        dtype=torch.float64,
    )
    return coordinates, ["O", "C", "C"], ((0, 1), (1, 2))


def _hydroxyl_ligand():
    coordinates = torch.tensor(
        [
            [0.0, 0.0, 0.0],    # O
            [1.0, 0.0, 0.0],    # unrotated explicit H pointing at receptor Zn
            [-1.4, 0.0, 0.0],   # C
            [-2.4, 1.2, 0.0],   # C
        ],
        dtype=torch.float64,
    )
    return coordinates, ["O", "H", "C", "C"], ((0, 1), (0, 2), (2, 3))


def _minimal_hydroxyl_ligand():
    coordinates = torch.tensor(
        [
            [0.0, 0.0, 0.0],    # O
            [1.0, 0.0, 0.0],    # H
            [-1.4, 0.0, 0.0],   # C
        ],
        dtype=torch.float64,
    )
    return coordinates, ["O", "H", "C"], ((0, 1), (0, 2))


def test_new_bio_metal_and_organic_elements_have_radii_and_metal_membership():
    assert METAL_ELEMENTS == EXPECTED_METAL_ELEMENTS
    assert DIAGNOSTIC_METAL_ELEMENTS == EXPECTED_METAL_ELEMENTS
    assert RECEPTOR_HYDROGEN_METAL_CLASH_EXEMPT_ELEMENTS == METAL_ELEMENTS
    assert "CL" not in RECEPTOR_HYDROGEN_METAL_CLASH_EXEMPT_ELEMENTS
    assert "BR" not in RECEPTOR_HYDROGEN_METAL_CLASH_EXEMPT_ELEMENTS
    assert P0_RADII_TABLE_ID.endswith("/1.1.0")
    for element in NEW_ELEMENTS:
        radius = DEFAULT_RADII_ANGSTROM[element]
        assert math.isfinite(radius)
        assert radius > 0.0
        assert radius == POSEBUSTERS_VDW_RADII_ANGSTROM[element]
    for element in NEW_METALS:
        assert element in METAL_ELEMENTS
    for element in NEW_ORGANIC_ELEMENTS:
        assert element not in METAL_ELEMENTS


def test_new_elements_supported_for_receptor_and_ligand_inputs():
    ligand_coordinates, ligand_elements, bonds = _ligand_chain()
    safe_receptor = torch.tensor(
        [[20.0, 0.0, 0.0], [0.0, 20.0, 0.0]], dtype=torch.float64
    )
    for element in NEW_ELEMENTS:
        receptor_diag = diagnose_pose(
            ligand_coordinates,
            ligand_elements,
            safe_receptor,
            [element, "C"],
            bond_pairs=bonds,
        )
        assert receptor_diag.active_receptor_atom_count == 2
        assert receptor_diag.posebusters_minimum_distance_checked is True
        assert receptor_diag.valid is True
        ligand_diag = diagnose_pose(
            torch.tensor([[0.0, 0.0, 0.0]], dtype=torch.float64),
            [element],
            safe_receptor,
            ["C", "C"],
        )
        assert ligand_diag.active_ligand_atom_count == 1
        assert ligand_diag.posebusters_minimum_distance_checked is True
        assert ligand_diag.posebusters_minimum_distance_passed is True


def test_unknown_element_xx_still_raises_unsupported_element():
    ligand_coordinates, ligand_elements, bonds = _ligand_chain()
    receptor = torch.tensor(
        [[20.0, 0.0, 0.0], [0.0, 20.0, 0.0]], dtype=torch.float64
    )
    with pytest.raises(ValidityDiagnosticError) as exc_info:
        diagnose_pose(
            ligand_coordinates,
            ["C", "XX", "C"],
            receptor,
            ["C", "C"],
            bond_pairs=bonds,
        )
    assert exc_info.value.code == "unsupported_element"
    assert "XX" in exc_info.value.message
    with pytest.raises(ValidityDiagnosticError) as exc_info_receptor:
        diagnose_pose(
            ligand_coordinates,
            ligand_elements,
            receptor,
            ["XX", "C"],
            bond_pairs=bonds,
        )
    assert exc_info_receptor.value.code == "unsupported_element"
    assert "XX" in exc_info_receptor.value.message


@pytest.mark.parametrize("algorithm", ["sparse", "brute_force"])
def test_unrotated_hydroxyl_hydrogen_metal_contact_does_not_invalidate_pose(
    algorithm,
):
    ligand_coordinates, ligand_elements, bonds = _minimal_hydroxyl_ligand()
    receptor = torch.tensor(
        [
            [2.1, 0.0, 0.0],    # Zn coordinated by ligand O at 2.1 A
            [0.0, 8.0, 0.0],    # safe protein C
        ],
        dtype=torch.float64,
    )
    # This pose places the unrotated explicit H only 1.1 A from Zn:
    # 1.1 / (r_H 1.20 + r_Zn 2.01) = 0.343 < 0.55 severe-overlap ratio.
    # It must no longer trigger receptor_ligand_clash.
    h_zn_distance = 2.1 - 1.0
    h_zn_ratio = h_zn_distance / (
        DEFAULT_RADII_ANGSTROM["H"] + DEFAULT_RADII_ANGSTROM["ZN"]
    )
    assert h_zn_ratio < 0.55
    diagnostic = diagnose_pose(
        ligand_coordinates,
        ligand_elements,
        receptor,
        ["ZN", "C"],
        bond_pairs=bonds,
        algorithm=algorithm,
    )
    assert diagnostic.posebusters_minimum_distance_checked is True
    assert diagnostic.posebusters_minimum_distance_passed is True
    assert diagnostic.internal_dg_clash_checked is True
    assert diagnostic.internal_dg_clash_passed is True
    assert diagnostic.receptor_ligand_clash_pair_count == 0
    assert diagnostic.checks["receptor_ligand_vdw_overlap_free"] is True
    assert "receptor_ligand_clash" not in diagnostic.blockers
    # The exempt H-Zn pair remains in evaluated/contact/distance statistics.
    assert diagnostic.receptor_ligand_contact_count == 3
    assert diagnostic.receptor_ligand_evaluated_candidate_pair_count >= 3
    assert diagnostic.receptor_ligand_min_distance_angstrom == pytest.approx(1.1)
    assert diagnostic.valid is True


@pytest.mark.parametrize("halogen", ["CL", "BR"])
def test_hydrogen_halogen_receptor_clash_still_fails_closed(halogen):
    ligand_coordinates, ligand_elements, bonds = _minimal_hydroxyl_ligand()
    receptor = torch.tensor(
        [
            [2.1, 0.0, 0.0],    # ligand H at 1.0 -> 1.1 A from receptor halogen
            [0.0, 8.0, 0.0],    # safe protein C
        ],
        dtype=torch.float64,
    )
    diagnostic = diagnose_pose(
        ligand_coordinates,
        ligand_elements,
        receptor,
        [halogen, "C"],
        bond_pairs=bonds,
    )
    assert diagnostic.receptor_ligand_clash_pair_count == 1
    assert diagnostic.clash_pair_count == 1
    assert diagnostic.checks["receptor_ligand_vdw_overlap_free"] is False
    assert "receptor_ligand_clash" in diagnostic.blockers
    assert diagnostic.valid is False


def test_policy_documents_bind_hydrogen_metal_exemption_and_fingerprint(
    monkeypatch,
):
    expected_elements = sorted(METAL_ELEMENTS)
    policy = DiagnosticRadiusPolicy()
    config = DiagnosticConfig()
    for document in (policy.to_dict(), config.to_dict(), config._body()):
        assert (
            document["ligand_hydrogen_receptor_metal_clash_exempt"] is True
        )
        assert (
            document["ligand_hydrogen_receptor_metal_clash_exempt_direction"]
            == "ligand_h_to_receptor_metal_only"
        )
        assert (
            document["ligand_hydrogen_receptor_metal_clash_exempt_elements"]
            == expected_elements
        )
    original_fingerprint = config.fingerprint_sha256
    original_policy_fingerprint = policy.fingerprint_sha256
    monkeypatch.setattr(
        diagnostics_module,
        "RECEPTOR_HYDROGEN_METAL_CLASH_EXEMPT_ELEMENTS",
        frozenset({"ZN"}),
    )
    changed_policy = DiagnosticRadiusPolicy()
    changed_config = DiagnosticConfig()
    assert changed_policy.fingerprint_sha256 != original_policy_fingerprint
    assert changed_config.fingerprint_sha256 != original_fingerprint
    assert (
        changed_policy.to_dict()[
            "ligand_hydrogen_receptor_metal_clash_exempt_elements"
        ]
        == ["ZN"]
    )
    assert (
        changed_config.to_dict()[
            "ligand_hydrogen_receptor_metal_clash_exempt_elements"
        ]
        == ["ZN"]
    )


def test_protein_heavy_atom_clash_still_fails_closed():
    ligand_coordinates, ligand_elements, bonds = _hydroxyl_ligand()
    receptor = torch.tensor(
        [
            [0.0, 8.0, 0.0],    # safe Zn away from ligand
            [1.0, 0.0, 0.0],    # protein O at 1.0 A from ligand O
        ],
        dtype=torch.float64,
    )
    diagnostic = diagnose_pose(
        ligand_coordinates,
        ligand_elements,
        receptor,
        ["ZN", "O"],
        bond_pairs=bonds,
    )
    assert diagnostic.posebusters_minimum_distance_passed is False
    assert diagnostic.receptor_ligand_clash_pair_count >= 1
    assert diagnostic.checks["receptor_ligand_vdw_overlap_free"] is False
    assert "receptor_ligand_clash" in diagnostic.blockers
    assert diagnostic.valid is False


def test_severe_heavy_atom_metal_clash_still_fails_closed():
    ligand_coordinates, ligand_elements, bonds = _hydroxyl_ligand()
    receptor = torch.tensor(
        [
            [1.5, 0.0, 0.0],    # severe ligand-O <-> receptor-Zn 1.5 A overlap
            [0.0, 8.0, 0.0],
        ],
        dtype=torch.float64,
    )
    diagnostic = diagnose_pose(
        ligand_coordinates,
        ligand_elements,
        receptor,
        ["ZN", "C"],
        bond_pairs=bonds,
    )
    assert diagnostic.receptor_ligand_clash_pair_count >= 1
    assert diagnostic.checks["receptor_ligand_vdw_overlap_free"] is False
    assert "receptor_ligand_clash" in diagnostic.blockers
    assert diagnostic.valid is False


def test_hydrogen_clash_with_receptor_nonmetal_still_fails_closed():
    ligand_coordinates, ligand_elements, bonds = _hydroxyl_ligand()
    receptor = torch.tensor(
        [
            [2.1, 0.0, 0.0],
            [1.5, 0.0, 0.0],    # protein C near ligand H at 1.0 A
        ],
        dtype=torch.float64,
    )
    diagnostic = diagnose_pose(
        ligand_coordinates,
        ligand_elements,
        receptor,
        ["ZN", "C"],
        bond_pairs=bonds,
    )
    assert diagnostic.receptor_ligand_clash_pair_count >= 1
    assert "receptor_ligand_clash" in diagnostic.blockers
    assert diagnostic.valid is False


def test_new_metal_policy_reject_is_enforced():
    ligand_coordinates, ligand_elements, bonds = _ligand_chain()
    receptor = torch.tensor(
        [[20.0, 0.0, 0.0], [0.0, 20.0, 0.0]], dtype=torch.float64
    )
    config = ValidityDiagnosticConfig(
        radius_policy=RadiusPolicy(metal_policy="reject")
    )
    with pytest.raises(ValidityDiagnosticError) as exc_info:
        diagnose_pose(
            ligand_coordinates,
            ligand_elements,
            receptor,
            ["NI", "C"],
            bond_pairs=bonds,
            config=config,
        )
    assert exc_info.value.code == "metal_not_allowed"
