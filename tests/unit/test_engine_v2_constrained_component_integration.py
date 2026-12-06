"""Repository import/source boundary checks; numerical callbacks are synthetic."""
import copy
import hashlib
import importlib.util
from pathlib import Path

import numpy as np
import pytest

from betelgeuze_engine_v2.physics import fixed_spd_constrained_minimization as optimizer
from betelgeuze_engine_v2.physics.terminal_leaf_chart import TerminalLeafChart, Units


def test_direct_chart_import_is_the_optimizer_chart_class():
    # The cloud prototype dynamically loaded a second class under another name.
    chart = TerminalLeafChart([[0., 0., 0.]], [], units=Units('nm', 'kJ/mol'))
    calls = []

    def objective(x):
        calls.append(x.copy())
        return float(np.sum(x * x) / 2), -x

    solver = optimizer.ConstrainedDescent(
        chart, objective, objective_identity='synthetic-package-import-v1',
        config=optimizer.Config(max_evaluations=1, max_accepted=0),
    )
    assert optimizer.Chart is TerminalLeafChart
    assert optimizer.Units is Units
    assert solver.run() == 'converged'
    assert len(calls) == solver.calls == 1
    assert solver.accepted == 0


def test_packaged_sources_bind_identity_without_a_cloud_path():
    chart_path = Path(optimizer.CHART_PATH)
    repository = Path(__file__).resolve().parents[2]
    assert chart_path.resolve() == repository / 'betelgeuze_engine_v2/physics/terminal_leaf_chart.py'
    assert chart_path.parent == Path(optimizer.__file__).parent
    assert chart_path.name == 'terminal_leaf_chart.py'
    assert hashlib.sha256(chart_path.read_bytes()).hexdigest() == optimizer.CHART_SHA256
    assert hashlib.sha256(Path(optimizer.__file__).read_bytes()).hexdigest() == optimizer.MODULE_SHA256


def test_previous_source_checkpoint_is_not_silently_migrated():
    chart = TerminalLeafChart([[0., 0., 0.]], [], units=Units('nm', 'kJ/mol'))
    called = []

    def objective(x):
        called.append(True)
        return 0., np.zeros_like(x)

    solver = optimizer.ConstrainedDescent(chart, objective, objective_identity='synthetic-zero-v1')
    solver.run()
    checkpoint = copy.deepcopy(solver.checkpoint())
    prior_identity = solver._identity_payload()
    prior_identity['source'] = '0' * 64  # A different implementation, even with valid checksum.
    checkpoint['payload']['identity'] = optimizer._hash(prior_identity)
    checkpoint['sha256'] = optimizer._hash(checkpoint['payload'])
    with pytest.raises(optimizer.OptimizerError, match='incompatible or malformed'):
        optimizer.ConstrainedDescent.restore(
            checkpoint, chart, objective, objective_identity='synthetic-zero-v1',
        )
    assert len(called) == 1  # Refused before spending a fresh verification call.


def test_changed_chart_is_rejected_before_import(tmp_path):
    module_path = tmp_path / 'fixed_spd_constrained_minimization.py'
    module_path.write_bytes(Path(optimizer.__file__).read_bytes())
    (tmp_path / 'terminal_leaf_chart.py').write_text("raise AssertionError('chart executed')\n")
    spec = importlib.util.spec_from_file_location('isolated_guard.optimizer', module_path)
    module = importlib.util.module_from_spec(spec)
    with pytest.raises(RuntimeError, match='Reviewed chart source mismatch'):
        spec.loader.exec_module(module)
