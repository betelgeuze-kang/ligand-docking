from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tools import inspect_ligand_cpu_recovery_binding as mod


def _pin(path: Path) -> dict:
    raw = path.read_bytes()
    return {"path": str(path), "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


def _write(path: Path, content) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    return path


def _fixture(tmp_path: Path) -> tuple[Path, dict, Path]:
    base = tmp_path / "retained"
    installed = tmp_path / "installed"
    poison = tmp_path / "source-was-executed"
    header = f"from pathlib import Path\nPath({str(poison)!r}).write_text('executed')\nimport nonexistent_source_dependency\n"
    core = _write(installed / "receptor_joint_v1.py", header + """
class _Counter:
    def reserve(self, cap):
        need(self.count < cap)
        self.count += 1
        return self.count
def prepare_receptor_model():
    raise RuntimeError('never execute source')
""")
    cache = _write(installed / "receptor_joint_cached_v1.py", header + """
class CachedReceptorModel:
    def evaluate(self):
        return self._counter.reserve(self._spec.max_evaluations)
def prepare_cached_receptor_model():
    reserve()
""")
    parameters = _write(installed / "receptor_parameter_packet_v1.py", header)
    restore = _write(installed / "receptor_joint_cache_resume_v1.py", header + """
from . import receptor_joint_cached_v1 as _cache
def restore_cached_receptor_model(consumed_evaluations, spec):
    _core.prepare_receptor_model()
    _core._integer(consumed_evaluations, 'consumed_evaluations', minimum=1, maximum=spec.max_evaluations)
    identity = {'spec': _core._spec_document(spec)}
    counter.count = consumed_evaluations
    return object.__new__(_cache.CachedReceptorModel)
""")
    internal = _write(installed / "ligand_internal_observation_v1.py", header + """
def prepare_ligand_internal_model():
    raise RuntimeError('never execute source')
class PreparedLigandInternalModel:
    def evaluate(self):
        require(key not in ledger.seen)
        require(evaluated_key not in ledger.evaluated_seen)
""")
    extended = _write(installed / "cpu_refinement_v1_2/evaluation.py", header + """
class ExtendedEvaluator:
    def evaluate(self):
        raise RuntimeError('never execute source')
""")
    candidate = _write(base / "recovery_parallel/provider_candidate/parallel_cached.py", header + """
from .vendor import receptor_joint_v1 as _core
from .vendor import receptor_joint_cached_v1 as _cached
class ParallelCachedCandidate:
    def __init__(self, model):
        need(type(model) is _cached.CachedReceptorModel)
    def evaluate(self):
        return self._model._counter.reserve(self._model._spec.max_evaluations)
def opt_in(model, profile, cpu_pool):
    return model if profile.total_cpu_threads == 1 else ParallelCachedCandidate(model)
def _evaluate_parallel():
    raise RuntimeError('never execute source')
""")
    sources = {"core": core, "cache_build": cache, "cache_restore": restore,
               "internal_prepare": internal, "extended_evaluator": extended}
    inputs = _write(base / "schema-audit/first-comparison-inputs.json", {
        "schema": "genuine185_first_same_coordinate_comparison_source_audit/1",
        "native_API_calls": 0, "new_EF": 0, "owner_worker_main_calls": 0,
        "registry_contents_accessed": False,
        "execution_blockers": {"source_parent_evaluation_count": 185, "source_parent_evaluation_cap": 185,
                               "remaining_old_authority": 0, "issued_comparison_admission": False,
                               "physical_call_allowed": False, "saved185_nm_key_in_original_exclusions": True,
                               "saved185_angstrom_key_in_original_exclusions": True},
        "source_setup_contract_evidence": {"source_pins": {role: _pin(path) for role, path in sources.items()}},
        # A pointer is never dereferenced even if it names a poisonous file.
        "selection_pins": {"point": {"path": str(poison)}},
    })
    vendor_refs, copies = [], []
    for source in (cache, core, parameters):
        copied = _write(base / "recovery_parallel/provider_candidate/vendor" / source.name, source.read_text())
        copies.append(copied)
        vendor_refs.append({**_pin(source), "candidate_copy": str(copied)})
    provenance = _write(base / "recovery_parallel/provider_candidate/source_provenance.json", {
        "source_only": True, "physical_admission": False, "source_refs": vendor_refs,
        "python": {"path": str(poison)},
    })
    manifest = _write(base / "CONTROL_DELIVERABLE_MANIFEST_R3.json", {
        "schema": "cpu_controls_followup_delivery/3", "launch_allowed": False,
        "physical_execution_issued": False, "new_real_physical_EF": 0, "accepted_native_index": 185,
        "test_counts_overlap_not_additive": True, "remaining_blockers": ["synthetic unqualified production binding"],
        "refs": [_pin(path) for path in (inputs, candidate, provenance, *copies)],
    })
    return manifest, _pin(manifest), poison


def _rewrite_ref(manifest: Path, path: Path) -> dict:
    document = json.loads(manifest.read_text())
    document["refs"] = [_pin(path) if ref["path"] == str(path) else ref for ref in document["refs"]]
    _write(manifest, document)
    return _pin(manifest)


def test_source_audit_never_executes_poisonous_bodies_or_input_pointers(tmp_path):
    _, pin, poison = _fixture(tmp_path)
    report = mod._audit(pin)
    assert report["status"] == "SOURCE_BINDING_INCOMPLETE"
    assert report["errors"] == []
    assert report["physical_launch_allowed"] is False
    assert report["runtime_imports"] == report["real_EF"] == report["lease_or_registry_accesses"] == 0
    assert report["saved_molecular_inputs_opened"] is False
    assert not poison.exists()
    assert report["original_budget"]["consumed"] == report["original_budget"]["cap"] == 185
    assert report["original_budget"]["fresh_diagnostic_budget_bridge_qualified"] is False
    assert all(row["source_bytes_equal"] and not row["loaded_class_identity_verified"] for row in report["vendor_matches"])
    assert report["class_binding"]["loaded_class_identity_verified"] is False
    assert report["source_evidence"]["cache_restore"]["symbols"]["restore_cached_receptor_model"]["calls"]


def test_fixed_manifest_pin_refuses_changed_bytes_before_following_refs(tmp_path):
    manifest, pin, poison = _fixture(tmp_path)
    manifest.write_text(manifest.read_text() + " ")
    report = mod._audit(pin)
    assert report["status"] == "SOURCE_AUDIT_REFUSED"
    assert report["verified_pins"] == []
    assert "bytes/SHA256 changed" in report["errors"][0]
    assert not poison.exists()


def test_public_inspector_never_learns_a_new_root_pin_from_its_contents(tmp_path, monkeypatch):
    manifest, _, _ = _fixture(tmp_path)
    monkeypatch.setattr(mod, "MANIFEST_PATH", manifest)
    report = mod.inspect_binding()
    assert report["status"] == "SOURCE_AUDIT_REFUSED"
    assert report["verified_pins"] == []
    assert "bytes/SHA256 changed" in report["errors"][0]


@pytest.mark.parametrize("relative", ["parallel_cached.py", "vendor/receptor_joint_cached_v1.py"])
def test_candidate_and_vendor_pins_refuse_changed_source(tmp_path, relative):
    manifest, pin, _ = _fixture(tmp_path)
    source = manifest.parent / "recovery_parallel/provider_candidate" / relative
    source.write_text(source.read_text() + "\n")
    report = mod._audit(pin)
    assert "bytes/SHA256 changed" in report["errors"][0]
    assert report["physical_launch_allowed"] is False


def test_selected_installed_source_pin_refuses_same_length_byte_change(tmp_path):
    _, pin, poison = _fixture(tmp_path)
    source = tmp_path / "installed/receptor_joint_cache_resume_v1.py"
    source.write_text(source.read_text().replace("identity =", "identitX ="))
    report = mod._audit(pin)
    assert "bytes/SHA256 changed" in report["errors"][0]
    assert report["physical_launch_allowed"] is False
    assert not poison.exists()


@pytest.mark.parametrize("target", ["root", "inputs"])
def test_duplicate_json_keys_are_refused_even_when_file_pin_matches(tmp_path, target):
    manifest, pin, _ = _fixture(tmp_path)
    path = manifest if target == "root" else manifest.parent / "schema-audit/first-comparison-inputs.json"
    path.write_text(path.read_text()[:-1] + ', "new_EF": 0, "new_EF": 0}')
    pin = _pin(manifest) if target == "root" else _rewrite_ref(manifest, path)
    report = mod._audit(pin)
    assert "duplicate JSON key" in report["errors"][0]


def test_duplicate_selected_symbol_is_refused_without_execution(tmp_path):
    manifest, _, poison = _fixture(tmp_path)
    candidate = manifest.parent / "recovery_parallel/provider_candidate/parallel_cached.py"
    candidate.write_text(candidate.read_text() + "\ndef opt_in():\n    raise RuntimeError('duplicate')\n")
    report = mod._audit(_rewrite_ref(manifest, candidate))
    assert "duplicate source symbol: opt_in" in report["errors"][0]
    assert not poison.exists()


def test_duplicate_manifest_paths_are_refused(tmp_path):
    manifest, _, _ = _fixture(tmp_path)
    document = json.loads(manifest.read_text())
    document["refs"].append(document["refs"][0])
    _write(manifest, document)
    assert "duplicate manifest source path" in mod._audit(_pin(manifest))["errors"][0]


@pytest.mark.parametrize("key,value", [("new_EF", False), ("registry_contents_accessed", 0)])
def test_bool_and_integer_input_roles_are_not_interchangeable(tmp_path, key, value):
    manifest, _, _ = _fixture(tmp_path)
    path = manifest.parent / "schema-audit/first-comparison-inputs.json"
    document = json.loads(path.read_text())
    document[key] = value
    _write(path, document)
    report = mod._audit(_rewrite_ref(manifest, path))
    assert "strict role/value: " + key in report["errors"][0]


def test_boolean_source_byte_count_is_refused(tmp_path):
    manifest, _, _ = _fixture(tmp_path)
    path = manifest.parent / "schema-audit/first-comparison-inputs.json"
    document = json.loads(path.read_text())
    document["source_setup_contract_evidence"]["source_pins"]["core"]["bytes"] = True
    _write(path, document)
    report = mod._audit(_rewrite_ref(manifest, path))
    assert "bytes must be a bounded integer" in report["errors"][0]


def test_direct_reservation_in_restore_is_refused(tmp_path):
    manifest, _, _ = _fixture(tmp_path)
    source = tmp_path / "installed/receptor_joint_cache_resume_v1.py"
    source.write_text(source.read_text().replace("    counter.count =", "    counter.reserve(spec.max_evaluations)\n    counter.count ="))
    inputs = manifest.parent / "schema-audit/first-comparison-inputs.json"
    document = json.loads(inputs.read_text())
    document["source_setup_contract_evidence"]["source_pins"]["cache_restore"] = _pin(source)
    _write(inputs, document)
    report = mod._audit(_rewrite_ref(manifest, inputs))
    assert "restore contains direct E/F or reservation calls" in report["errors"][0]


def test_cli_refuses_physical_execution_option():
    with pytest.raises(SystemExit) as error:
        mod.main(["--execute-physical"])
    assert error.value.code == 2


def test_cli_output_is_exclusive_and_constrained(tmp_path, monkeypatch):
    report = {"errors": [], "physical_launch_allowed": False, "runtime_imports": 0, "real_EF": 0}
    monkeypatch.setattr(mod, "inspect_binding", lambda: report)
    output = tmp_path / "report.json"
    assert mod.main(["--output", str(output)]) == 0
    with pytest.raises(FileExistsError):
        mod.main(["--output", str(output)])
    with pytest.raises(mod.InspectionRefusal, match="under repository artifacts or /tmp"):
        mod.main(["--output", str(Path.home() / "unrequested-source-binding-output.json")])
