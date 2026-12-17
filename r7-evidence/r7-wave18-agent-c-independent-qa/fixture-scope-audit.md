# P1 fixture-scope audit — Wave 18 Agent C

## Audited file

`tests/unit/conftest.py`
sha256 `d8e35ac2591db97db69ab00a6c23ae5edc608ba245f16ba93b92f5ff2feff8b7`
(same hash as the Wave 18 baseline; unchanged while this audit ran).

The file declares exactly:

```python
_LEGACY_PRODUCTION_PATH_TESTS = frozenset({
    "test_r7_sf_wave5_entry.py",
    "test_r7_independent_wave6_contract.py",
    "test_r7_independent_wave6_integration.py",
    "test_r7_sf_wave7_worker.py",
})
```

and one autouse fixture:

```python
@pytest.fixture(autouse=True)
def _legacy_production_binding_store(request, monkeypatch):
    if request.path.name not in _LEGACY_PRODUCTION_PATH_TESTS:
        return
    tmp_path = request.getfixturevalue("tmp_path")
    temp_boundary = tmp_path / "not-a-temp-root"
    temp_boundary.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(temp_boundary))
    monkeypatch.setenv(
        "BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY",
        str(tmp_path / "binding-registry"),
    )
```

## Independent checks

All checks below are encoded in
`tests/unit/test_r7_wave18_independent_qa.py` and passed:

1. `test_wave18_legacy_fixture_scope_is_exactly_the_historical_four_files` —
   asserts the scope is byte-for-byte the four historical Wave 5–7 files and
   that Wave 15/16/17/18 production-boundary test filenames are not in it.
2. `test_wave18_legacy_fixture_does_not_touch_nonlegacy_tests` — calls the
   unwrapped fixture hook for each Wave 15/16/17/18 production-boundary file
   and asserts it does not request `tmp_path`, does not change
   `tempfile.gettempdir()`, and does not change
   `BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY`.
3. `test_wave18_legacy_fixture_changes_temp_and_binding_env_only_for_legacy` —
   for `test_r7_sf_wave5_entry.py`, confirms the fixture redirects
   `tempfile.gettempdir()` to `<tmp_path>/not-a-temp-root` and the binding
   registry to `<tmp_path>/binding-registry`.
4. `test_wave18_no_other_conftest_changes_temp_or_binding_registry` — scans
   every `tests/**/conftest.py`; the only hits for `gettempdir` or
   `BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY` are in `tests/unit/conftest.py`.
5. `test_wave18_unit_conftest_has_one_guarded_autouse_fixture` — AST check
   confirms exactly one autouse fixture and its guarded function name.

## Conclusion

The autouse environment override is scoped to the four historical Wave 5–7
files only.  Non-legacy production-boundary tests do not inherit the
legacy `tempfile` or binding-registry redirect.  No scope expansion was
found and no scope expansion is recommended.  The Wave 18 independent QA
file itself is not in the fixture set; its own autouse fixture independently
isolates the binding environment and temp boundary inside `tmp_path`.
