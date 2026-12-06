# Opt-in terminal-leaf reference objective

`TerminalLeafReferenceObjective` binds the explicit terminal-leaf chart and
constrained solver to the public reference-v2 force evaluator. It returns the
full energy and **unprojected** Cartesian force. The solver performs the
pullback and tangent projection, so a tangent stationary point can still have
a nonzero raw force. Report both quantities.

```python
from betelgeuze_engine_v2.physics.terminal_leaf_reference_objective import (
    TerminalLeafReferenceObjective,
)
from betelgeuze_engine_v2.physics.fixed_spd_constrained_minimization import (
    ConstrainedDescent,
)

# system, parameters and chart must share the exact input identity.
objective = TerminalLeafReferenceObjective(system, parameters, chart, opt_in=True)
solver = ConstrainedDescent(chart, objective, objective_identity=objective.identity)
status = solver.run()
```

The input is one CPU float64 model with 1–256 atoms, angstrom coordinates and
kcal/mol energy. It has no cell or fixed receptor subset. Every declared
distance constraint must appear in the chart with the same target length.
Each constrained leaf must also be terminal in the full bond graph. The source
system is copied; subsequent caller edits do not change the bound objective.
Different chemistry, parameters, coordinates, or chart require a new binding.

The callable accepts an `(N, 3)` NumPy float64 array and returns
`(energy_kcal_per_mol, raw_force_kcal_per_mol_angstrom)`. Invalid geometry and
radius-graph construction failures are counted before public evaluator
dispatch. `callback_attempts`, `public_evaluator_dispatches`,
`successful_evaluations`, `predispatch_failures`, and `evaluation_failures` are
separate sequential counters. They are not an external resource supervisor or
a durable restart journal; optimizer callback counts alone do not include
independent diagnostics.

This bridge retains the supplied reference-v2 finite-cutoff model and its
improper terms. It adds no solvent, PME, extended signed-Fourier/linear-angle
parameter support, or protein–ligand cross evaluator. In particular it does
not replace the historical BACE/Thrombin V3 prepared workflow. There is no
default route, CLI, installed-wheel, experimental-pose or scientific
qualification change.

The synthetic tests verify direct evaluator parity, finite-difference chart
pullbacks, a nonzero normal force at tangent stationarity, identity rejection,
copy isolation and dispatch accounting. Molecular convergence and appropriate
pose remain separate open validation tasks.
