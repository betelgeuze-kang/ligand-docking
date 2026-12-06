"""Synthetic-only reference bridge contracts; no molecular input files or runs."""

from dataclasses import replace
import itertools

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from betelgeuze_engine_v2.geometry import RadiusGraphConfig, build_compact_radius_graph
from betelgeuze_engine_v2.molecular import (
    AllAtomSystem, Atom, Bond, Chain, Residue, StructureProvenance, UnitCell,
    canonical_system_sha256, canonical_topology_sha256,
)
from betelgeuze_engine_v2.physics import terminal_leaf_reference_objective as bridge
from betelgeuze_engine_v2.physics.fixed_spd_constrained_minimization import ConstrainedDescent
from betelgeuze_engine_v2.physics.reference_forcefield_v2 import (
    DistanceConstraintParameter, HarmonicOutOfPlaneImproperParameter,
    ReferenceForceFieldV2Parameters, evaluate_reference_force_field_v2,
)
from betelgeuze_engine_v2.physics.reference_parameters import (
    AtomNonbondedParameter, HarmonicAngleParameter, HarmonicBondParameter,
    ReferenceApplicabilityDomain, ReferenceForceFieldParameters,
)
from betelgeuze_engine_v2.physics.terminal_leaf_chart import TerminalLeafChart, Units


def _fixture(*, star=False, whitening="none", length=1.0):
    coordinates = [[0., 0., 0.], [length, 0., 0.]]
    if star:
        coordinates += [[0., 1.2, 0.], [.2, .3, 1.1]]
    n = len(coordinates)
    system = AllAtomSystem(
        system_id="synthetic-leaf-reference-bridge",
        atoms=tuple(Atom(i, f"C{i}", "C", 6, 0) for i in range(n)),
        bonds=tuple(Bond(i - 1, 0, i, source="synthetic") for i in range(1, n)),
        residues=(Residue(0, "SYN", 0, 1, tuple(range(n)), entity_type="non_polymer"),),
        chains=(Chain(0, "S", (0,)),),
        coordinates=torch.tensor([coordinates], dtype=torch.float64),
        provenance=StructureProvenance("unit", source_id="synthetic-only", source_sha256="a" * 64),
        metadata={"scope": {"synthetic": True}},
    )
    base = ReferenceForceFieldParameters(
        parameter_set_id="synthetic-leaf-bridge", parameter_set_version="1",
        topology_sha256=canonical_topology_sha256(system),
        atom_parameters=tuple(AtomNonbondedParameter(i, 1., .02, .01 * (i + 1)) for i in range(n)),
        bonds=tuple(HarmonicBondParameter(0, i, .8, 20.) for i in range(1, n)),
        angles=tuple(HarmonicAngleParameter(i, 0, j, 1.3, 3.)
                     for i, j in itertools.combinations(range(1, n), 2)),
        excluded_pairs=tuple((0, i) for i in range(1, n)),
        cutoff_angstrom=6., switch_start_angstrom=5.,
        applicability_domain=ReferenceApplicabilityDomain(max_atoms=8),
    )
    parameters = ReferenceForceFieldV2Parameters(
        base_parameters=base,
        constraints=(DistanceConstraintParameter(1, 0, 1.),),
        impropers=(HarmonicOutOfPlaneImproperParameter(0, 1, 2, 3, .2, 5.),) if star else (),
    )
    chart = TerminalLeafChart(system.coordinates.numpy()[0], [(0, 1, 1.)],
                              units=Units("angstrom", "kcal/mol"), whitening=whitening)
    return system, parameters, chart


def _direct(system, parameters, coordinates):
    state = system.with_coordinates(torch.tensor(coordinates).unsqueeze(0), operation="synthetic-parity")
    graph = build_compact_radius_graph(state.coordinates, RadiusGraphConfig(6., 256, 256))
    return evaluate_reference_force_field_v2(state, graph, parameters)


def test_raw_normal_force_survives_at_constrained_stationary_point():
    system, parameters, chart = _fixture()
    objective = bridge.TerminalLeafReferenceObjective(system, parameters, chart, opt_in=True)
    x = chart.decode(np.zeros(chart.dimension))
    energy, raw_force = objective(x)
    direct = _direct(system, parameters, x)
    assert energy == direct.term.energy.item() == pytest.approx(.4)
    np.testing.assert_array_equal(raw_force, direct.term.forces.numpy()[0])
    assert np.max(np.linalg.norm(raw_force, axis=1)) == pytest.approx(4.)
    np.testing.assert_allclose(chart.tangent_force(np.zeros(chart.dimension), raw_force), 0., atol=1e-14)
    descent = ConstrainedDescent(chart, objective, objective_identity=objective.identity)
    assert descent.run() == "converged"
    assert descent.calls == 1
    assert np.linalg.norm(descent.state.raw_force) > 1.
    assert objective.callback_attempts == objective.public_evaluator_dispatches == 2
    assert objective.successful_evaluations == 2


@pytest.mark.parametrize("whitening", ["none", "rms"])
def test_full_public_evaluator_parity_and_chart_pullback_finite_difference(whitening):
    system, parameters, chart = _fixture(star=True, whitening=whitening)
    objective = bridge.TerminalLeafReferenceObjective(system, parameters, chart, opt_in=True)
    z = np.linspace(-.02, .025, chart.dimension)
    x = chart.decode(z)
    energy, raw_force = objective(x)
    direct = _direct(system, parameters, x)
    assert energy == direct.term.energy.item()
    np.testing.assert_array_equal(raw_force, direct.term.forces.numpy()[0])
    assert direct.component_energies["harmonic_out_of_plane_improper"].item() > 0
    gradient = chart.pullback(z, -raw_force)
    np.testing.assert_allclose(gradient, -chart.jacobian(z).T @ raw_force.ravel(), atol=1e-14)
    step = 1e-6
    finite_difference = []
    for i in range(chart.dimension):
        delta = np.zeros(chart.dimension)
        delta[i] = step
        finite_difference.append((objective(chart.decode(z + delta))[0] -
                                  objective(chart.decode(z - delta))[0]) / (2 * step))
    np.testing.assert_allclose(gradient, finite_difference, rtol=3e-7, atol=3e-8)
    assert objective.public_evaluator_dispatches == 1 + 2 * chart.dimension


def test_canonical_initial_coordinates_are_evaluated_fresh():
    system, parameters, chart = _fixture(length=1. + 5e-8)
    assert chart.requires_fresh_objective
    objective = bridge.TerminalLeafReferenceObjective(system, parameters, chart, opt_in=True)
    assert objective.public_evaluator_dispatches == 0
    descent = ConstrainedDescent(chart, objective, objective_identity=objective.identity)
    assert descent.run() == "converged"
    np.testing.assert_array_equal(descent.state.x, chart.canonical_reference)
    assert descent.state.energy == _direct(system, parameters, chart.canonical_reference).term.energy.item()
    assert objective.public_evaluator_dispatches == 1


def test_snapshot_has_no_source_input_or_output_alias_and_preserves_provenance():
    system, parameters, chart = _fixture()
    before = canonical_system_sha256(system)
    objective = bridge.TerminalLeafReferenceObjective(system, parameters, chart, opt_in=True)
    x = chart.decode(np.zeros(chart.dimension))
    x_before = x.copy()
    energy, force = objective(x)
    assert canonical_system_sha256(system) == before
    np.testing.assert_array_equal(x, x_before)
    assert not np.shares_memory(x, force)
    assert objective._source.coordinates.data_ptr() != system.coordinates.data_ptr()
    provenance = objective.provenance
    assert provenance["source_system_sha256"] == before
    assert provenance["topology_sha256"] == canonical_topology_sha256(system)
    assert provenance["parameter_fingerprint_sha256"] == parameters.fingerprint_sha256
    assert provenance["chart_identity"] == chart.identity
    assert provenance["force_semantics"] == "unprojected_negative_cartesian_energy_gradient"
    for name in ("periodic_supported", "pme_supported", "fixed_born_solvation_included",
                 "scientifically_validated", "pose_quality_qualified"):
        assert provenance[name] is False
    provenance["graph_config"]["max_neighbors"] = 1
    force[:] = 123.
    system.coordinates[:] = 42.
    energy_after, force_after = objective(x)
    assert energy_after == energy
    assert np.max(abs(force_after)) == pytest.approx(4.)
    assert objective.provenance["graph_config"]["max_neighbors"] == 256
    assert objective.provenance["source_system_sha256"] == before
    assert objective._source.metadata["scope"]["synthetic"] is True
    assert objective._source.atoms[0] is not system.atoms[0]
    assert objective._source.metadata is not system.metadata


@pytest.mark.parametrize("case", [
    "opt_in", "float32", "two_models", "nonfinite", "cell", "nonperiodic_cell",
    "source_nm", "chart_nm", "reference", "atom_order", "topology", "missing_constraint",
    "extra_constraint", "length", "nonterminal", "unbonded", "neighbor_capacity", "atom_capacity",
])
def test_constructor_contract_rejections_happen_without_public_dispatch(monkeypatch, case):
    system, parameters, chart = _fixture(star=True)
    kwargs = {"opt_in": True}
    if case == "opt_in":
        kwargs = {}
    elif case == "float32":
        system = replace(system, coordinates=system.coordinates.float())
    elif case == "two_models":
        system = replace(system, coordinates=system.coordinates.repeat(2, 1, 1))
    elif case == "nonfinite":
        system.coordinates[0, 0, 0] = float("nan")
    elif case in ("cell", "nonperiodic_cell"):
        system = replace(system, cell=UnitCell.orthorhombic(
            [20., 20., 20.], dtype=torch.float64,
            periodic=(case == "cell",) * 3))
    elif case == "source_nm":
        system = replace(system, coordinate_unit="nm")
    elif case == "chart_nm":
        chart = TerminalLeafChart(chart.reference, chart.constraints, units=Units("nm", "kJ/mol"))
    elif case == "reference":
        chart = TerminalLeafChart(chart.reference + .1, chart.constraints, units=chart.units)
    elif case == "atom_order":
        system = replace(system, atoms=tuple(reversed(system.atoms)))
    elif case == "topology":
        system = replace(system, system_id="different-topology")
    elif case == "missing_constraint":
        parameters = replace(parameters, constraints=())
    elif case == "extra_constraint":
        parameters = replace(parameters, constraints=parameters.constraints + (DistanceConstraintParameter(0, 2, 1.2),))
    elif case == "length":
        parameters = replace(parameters, constraints=(DistanceConstraintParameter(0, 1, 1.01),))
    elif case in ("nonterminal", "unbonded"):
        bonds = system.bonds + (Bond(3, 1, 2),) if case == "nonterminal" else tuple(
            replace(row, index=i) for i, row in enumerate(system.bonds[1:]))
        system = replace(system, bonds=bonds)
        parameters = replace(parameters, base_parameters=replace(
            parameters.base_parameters, topology_sha256=canonical_topology_sha256(system)))
    elif case == "neighbor_capacity":
        kwargs["max_neighbors"] = 257
    elif case == "atom_capacity":
        system = replace(system, atoms=tuple(Atom(i, f"C{i}", "C", 6, 0) for i in range(257)),
                         coordinates=torch.zeros((1, 257, 3), dtype=torch.float64))
    called = []
    monkeypatch.setattr(bridge, "evaluate_reference_force_field_v2", lambda *args: called.append(args))
    with pytest.raises(ValueError):
        bridge.TerminalLeafReferenceObjective(system, parameters, chart, **kwargs)
    assert called == []


@pytest.mark.parametrize("case", ["distance", "hemisphere", "dtype", "nonfinite", "shape", "snapshot_tamper"])
def test_callback_validation_failures_are_not_evaluator_dispatches(monkeypatch, case):
    system, parameters, chart = _fixture()
    objective = bridge.TerminalLeafReferenceObjective(system, parameters, chart, opt_in=True)
    x = chart.decode(np.zeros(chart.dimension))
    if case == "distance":
        x[1, 0] = 2.
    elif case == "hemisphere":
        x[1, 0] = -1.
    elif case == "dtype":
        x = x.astype(np.float32)
    elif case == "nonfinite":
        x[1, 1] = np.nan
    elif case == "shape":
        x = x[None]
    elif case == "snapshot_tamper":
        objective._source.coordinates[0, 1, 0] = 2.
    monkeypatch.setattr(bridge, "evaluate_reference_force_field_v2", lambda *args: pytest.fail("unexpected evaluator"))
    with pytest.raises(bridge.TerminalLeafReferenceObjectiveError):
        objective(x)
    assert objective.callback_attempts == objective.predispatch_failures == 1
    assert objective.public_evaluator_dispatches == objective.evaluation_failures == 0


def test_graph_failure_and_public_evaluator_failure_have_separate_counts(monkeypatch):
    system, parameters, chart = _fixture(star=True)
    x = chart.decode(np.zeros(chart.dimension))
    objective = bridge.TerminalLeafReferenceObjective(system, parameters, chart, opt_in=True, max_neighbors=1)
    with pytest.raises(RuntimeError, match="fixed capacity"):
        objective(x)
    assert objective.callback_attempts == objective.predispatch_failures == 1
    assert objective.public_evaluator_dispatches == 0
    objective = bridge.TerminalLeafReferenceObjective(system, parameters, chart, opt_in=True)
    def fail(*args):
        raise RuntimeError("synthetic public evaluator failure")
    monkeypatch.setattr(bridge, "evaluate_reference_force_field_v2", fail)
    with pytest.raises(RuntimeError, match="synthetic public evaluator failure"):
        objective(x)
    assert objective.callback_attempts == objective.public_evaluator_dispatches == objective.evaluation_failures == 1
    assert objective.predispatch_failures == objective.successful_evaluations == 0
