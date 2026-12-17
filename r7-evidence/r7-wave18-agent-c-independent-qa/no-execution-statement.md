# No-execution statement — Wave 18 Agent C (Independent QA)

This QA was produced without any real scorer, native extension, CASF loader,
docking, scoring, molecular computation, or production pose.

- No real scorer, native evaluator, worker, or production product factory
  backend was invoked.  Production-factory tests use a sentinel
  `scorer_loader`/`supervisor` that raises or records a call and never
  enters a scoring backend.
- No CASF data was loaded or materialized.
- No docking, molecular dynamics, or scientific calculation was run.
- No network, GPU, or external scientific tool was invoked.
- All requests, approvals, ledgers, binding stores, scorers, evaluator
  counters, resource monitors, clocks, and result payloads are synthetic
  Python test doubles created under pytest `tmp_path`.
- The only subprocess activity in verification is `python3 -m pytest` /
  `python3 -m py_compile`; the new tests themselves do not spawn subprocesses.
- The binding-registry environment variable, `XDG_STATE_HOME`, `HOME`, and
  the runner's `tempfile.gettempdir` proxy are isolated per test into
  `tmp_path`.  Production-classified stores are synthetic directories under
  `tmp_path`, not a real production ledger or scorer.
- Agent C owns only `tests/unit/test_r7_wave18_independent_qa.py` and this
  evidence directory.  Product source, shared fixtures, Wave 14–17 tests and
  evidence, the Wave 18 baseline, and other agents' artifacts were read only
  and were not edited.
