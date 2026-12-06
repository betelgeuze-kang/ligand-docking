"""Explicit opt-in full reference-v2 energy/raw-force callback for a leaf chart.

This adapter does not change any optimizer default. It evaluates the supplied
finite-cutoff reference model, including its improper terms, without projecting
forces. It adds no solvation or PME and confers no model or pose qualification.
"""

from copy import deepcopy
from dataclasses import asdict, fields, replace
import hashlib
import json

import numpy as np
import torch

from betelgeuze_engine_v2.geometry import RadiusGraphConfig, build_compact_radius_graph
from betelgeuze_engine_v2.molecular import (
    AllAtomSystem,
    canonical_system_sha256,
    canonical_topology_sha256,
    require_valid_all_atom_system,
)
from .reference_forcefield_v2 import (
    REFERENCE_FORCEFIELD_V2_SCIENTIFIC_BLOCKERS,
    ReferenceForceFieldV2Parameters,
    evaluate_reference_force_field_v2,
)
from .terminal_leaf_chart import TerminalLeafChart, Units


class TerminalLeafReferenceObjectiveError(ValueError):
    """The explicit bridge contract was violated before or after dispatch."""


class TerminalLeafReferenceObjective:
    """Callable ``(N,3) float64 angstrom -> (kcal/mol, raw force)``.

    Instantiate with ``opt_in=True`` and pass this object and ``.identity`` to
    ``ConstrainedDescent``. Forces have units kcal/mol/angstrom, with shape
    (N,3); the optimizer alone performs the chart pullback/tangent projection.

    Source coordinates and metadata are snapshotted. Subsequent edits to the
    caller's system do not change this objective. A new system, parameter set,
    or chart requires a new binding and optimizer history. This callback is
    sequential; its counters are not a concurrent evaluation budget.
    """

    VERSION = "terminal-leaf-reference-objective/1"
    MAX_ATOMS = 256

    def __init__(self, system, parameters, chart, *, opt_in=False,
                 max_neighbors=256, max_atoms_per_cell=256):
        if opt_in is not True:
            raise TerminalLeafReferenceObjectiveError("Explicit opt_in=True required")
        if not isinstance(system, AllAtomSystem):
            raise TerminalLeafReferenceObjectiveError("AllAtomSystem required")
        if not isinstance(parameters, ReferenceForceFieldV2Parameters):
            raise TerminalLeafReferenceObjectiveError("ReferenceForceFieldV2Parameters required")
        if not isinstance(chart, TerminalLeafChart):
            raise TerminalLeafReferenceObjectiveError("TerminalLeafChart required")
        if system.cell is not None:
            raise TerminalLeafReferenceObjectiveError("Nonperiodic source required; cell must be None")
        if system.coordinate_unit != "angstrom" or chart.units != Units("angstrom", "kcal/mol"):
            raise TerminalLeafReferenceObjectiveError("Only angstrom/kcal/mol supported; no implicit nm conversion")
        if system.coordinates.device.type != "cpu" or system.coordinates.dtype != torch.float64:
            raise TerminalLeafReferenceObjectiveError("Source requires CPU float64 coordinates")
        if (not 1 <= system.atom_count <= self.MAX_ATOMS or
                tuple(system.coordinates.shape) != (1, system.atom_count, 3)):
            raise TerminalLeafReferenceObjectiveError("One model with 1..256 atoms required")
        if not bool(torch.isfinite(system.coordinates).all().item()):
            raise TerminalLeafReferenceObjectiveError("Finite source coordinates required")
        require_valid_all_atom_system(system)
        chart.assert_history_identity(chart.identity)
        if (chart.n_atoms != system.atom_count or
                chart.reference.tobytes() != system.coordinates.detach().numpy()[0].tobytes()):
            raise TerminalLeafReferenceObjectiveError("Chart reference and source atom order/coordinates must match exactly")
        topology_sha256 = canonical_topology_sha256(system)
        if parameters.topology_sha256 != topology_sha256:
            raise TerminalLeafReferenceObjectiveError("Parameter topology identity mismatch")
        declared = {row.pair: row.target_distance_angstrom for row in parameters.constraints}
        chart_pairs = {tuple(sorted((p, leaf))): d for p, leaf, d in chart.constraints}
        if declared != chart_pairs:
            raise TerminalLeafReferenceObjectiveError("Chart must match all declared unordered constraint pairs and lengths")
        adjacency = {i: set() for i in range(system.atom_count)}
        for bond in system.bonds:
            adjacency[bond.atom_i].add(bond.atom_j)
            adjacency[bond.atom_j].add(bond.atom_i)
        leaves = {leaf for _, leaf, _ in chart.constraints}
        for parent, leaf, _ in chart.constraints:
            if parent in leaves or adjacency[leaf] != {parent}:
                raise TerminalLeafReferenceObjectiveError("Constraints require unique terminal leaves and free parents in the full bond graph")
        for value in (max_neighbors, max_atoms_per_cell):
            if type(value) is not int or not 1 <= value <= 256:
                raise TerminalLeafReferenceObjectiveError("Neighbor capacities must be integers in 1..256")
        self._graph_config = RadiusGraphConfig(
            cutoff_angstrom=parameters.base_parameters.cutoff_angstrom,
            max_neighbors=max_neighbors, max_atoms_per_cell=max_atoms_per_cell,
        )
        # Construct after copying fields so normal system integrity registration
        # runs; deepcopy of an already constructed system skips __post_init__.
        copied_fields = {field.name: deepcopy(getattr(system, field.name))
                         for field in fields(system) if field.name != "coordinates"}
        self._source = replace(system, **copied_fields,
                               coordinates=system.coordinates.detach().clone())
        self._parameters = parameters
        self._chart = chart
        self._binding = dict(
            version=self.VERSION,
            evaluator="reference_forcefield_v2.evaluate_reference_force_field_v2",
            source_system_sha256=canonical_system_sha256(self._source),
            topology_sha256=topology_sha256,
            parameter_fingerprint_sha256=parameters.fingerprint_sha256,
            chart_identity=chart.identity,
            source_coordinate_sha256=hashlib.sha256(chart.reference.tobytes()).hexdigest(),
            coordinate_unit="angstrom", energy_unit="kcal/mol", force_unit="kcal/mol/angstrom",
            force_semantics="unprojected_negative_cartesian_energy_gradient",
            graph_config=asdict(self._graph_config),
        )
        self._identity = hashlib.sha256(json.dumps(
            self._binding, sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode()).hexdigest()
        self.callback_attempts = 0
        self.public_evaluator_dispatches = 0
        self.successful_evaluations = 0
        self.predispatch_failures = 0
        self.evaluation_failures = 0

    @property
    def identity(self):
        return self._identity

    @property
    def provenance(self):
        """Return an independent binding/limits document, without claim promotion."""
        return dict(
            **deepcopy(self._binding), identity=self.identity,
            max_atoms=self.MAX_ATOMS, source_snapshot=True, periodic_supported=False,
            pme_supported=False, fixed_born_solvation_included=False,
            scientifically_validated=False, pose_quality_qualified=False,
            scientific_blockers=list(REFERENCE_FORCEFIELD_V2_SCIENTIFIC_BLOCKERS),
        )

    def _validate_coordinates(self, coordinates):
        self._chart.assert_history_identity(self._binding["chart_identity"])
        try:
            source_sha256 = canonical_system_sha256(self._source)
        except (ValueError, RuntimeError) as exc:
            raise TerminalLeafReferenceObjectiveError("Bound source integrity check failed") from exc
        if (source_sha256 != self._binding["source_system_sha256"] or
                self._parameters.fingerprint_sha256 != self._binding["parameter_fingerprint_sha256"] or
                asdict(self._graph_config) != self._binding["graph_config"]):
            raise TerminalLeafReferenceObjectiveError("Bound source/parameters/graph identity changed")
        if (not isinstance(coordinates, np.ndarray) or coordinates.dtype != np.float64 or
                coordinates.shape != (self._chart.n_atoms, 3) or not np.isfinite(coordinates).all()):
            raise TerminalLeafReferenceObjectiveError("Callback requires finite (N,3) numpy float64 coordinates")
        # Own the input before building a state; never alias caller or chart arrays.
        x = coordinates.copy()
        tolerances = {row.pair: row.tolerance_angstrom for row in self._parameters.constraints}
        for k, (parent, leaf, target) in enumerate(self._chart.constraints):
            delta = x[leaf] - x[parent]
            length = np.linalg.norm(delta)
            tolerance = tolerances[tuple(sorted((parent, leaf)))]
            if (not np.isfinite(length) or length == 0 or
                    abs(length / target - 1) > 1e-10 or abs(length - target) > tolerance):
                raise TerminalLeafReferenceObjectiveError("Coordinates violate a declared distance constraint")
            if float((delta / length) @ self._chart.normals[k]) < self._chart.min_cosine:
                raise TerminalLeafReferenceObjectiveError("Coordinates outside the bound chart hemisphere")
        return x

    def __call__(self, coordinates):
        self.callback_attempts += 1
        dispatched = False
        try:
            x = self._validate_coordinates(coordinates)
            state = self._source.with_coordinates(
                torch.from_numpy(x).unsqueeze(0), operation=self.VERSION,
            )
            neighbors = build_compact_radius_graph(state.coordinates, self._graph_config)
            # A geometry/graph rejection above is not a public E/F dispatch.
            self.public_evaluator_dispatches += 1
            dispatched = True
            evaluation = evaluate_reference_force_field_v2(state, neighbors, self._parameters)
            energy = float(evaluation.term.energy[0].item())
            force = evaluation.term.forces.detach().cpu().numpy()[0].copy()
            if (not np.isfinite(energy) or force.shape != x.shape or
                    force.dtype != np.float64 or not np.isfinite(force).all()):
                raise TerminalLeafReferenceObjectiveError("Public evaluator returned invalid energy/raw force")
            self.successful_evaluations += 1
            return energy, force
        except Exception:
            if dispatched:
                self.evaluation_failures += 1
            else:
                self.predispatch_failures += 1
            raise
