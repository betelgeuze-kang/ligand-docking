# No-execution statement — Wave 17 Agent C (Independent QA)

This evidence was produced without any real scorer, native extension, CASF
loader, docking, scoring, molecular computation, or production pose.

- No real scorer, native evaluator, or worker was invoked.
- No CASF data was loaded or materialized.
- No docking, molecular dynamics, or scientific calculation was run.
- No network, GPU, or external scientific tool was invoked.
- All requests, approvals, ledgers, binding stores, scorers, evaluator
  counters, resource monitors, clocks, and result payloads are synthetic
  Python test doubles created under pytest `tmp_path`.
- The only subprocess activity in the verification commands is `python3
  -m py_compile` / `python3 -m pytest`; the new tests themselves do not spawn
  subprocesses.
- The binding registry environment variable and `tempfile.gettempdir` are
  isolated per test so synthetic approvals cannot touch the ambient `/tmp`
  registry. Tests that exercise the production classification use a
  production-classified synthetic ledger under pytest `tmp_path`, not a real
  production ledger or scorer.
- Wave 15 historical evidence was read-only. The analyzer and reproduction
  tools wrote only under this Wave 17 Agent C evidence directory.
- Wave 14/15/16 evidence, fixtures, product source, and the Wave 17 baseline
  were not edited by Agent C.
