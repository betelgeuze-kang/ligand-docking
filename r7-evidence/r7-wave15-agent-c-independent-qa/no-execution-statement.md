# No-execution statement — Wave 15 Agent C (Independent QA)

This evidence was produced without real molecular or native execution.

- No real scorer was invoked.
- No native extension was loaded or executed.
- No CASF data, docking, scoring, molecular computation, or production pose was used.
- No network, GPU, or external scientific tool was invoked.
- All scorer, resource-monitor, evaluator-counter, runtime-identity, and clock objects are Python fakes defined in `tests/unit/test_r7_wave15_independent_qa.py` or already present in the Wave 14 control harness.
- Every test uses `tmp_path` and pure JSON/Python ledger operations. No global state is modified beyond an autouse fixture that removes `BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY` so durable-binding tests stay inside their temporary directories.
- The only subprocess used by a test is a synthetic Python child process for the process-restart reuse scenario. It reads a synthetic approval artifact and performs ledger verification only; it never invokes a scorer, factory, or native extension.
- Wave 14 evidence was not edited. It was checked read-only by hashing the entries of the key Wave 14 `FILE-SHA.tsv` manifests before and after this QA work.
- Test execution was limited to the targeted unit modules named in `test-run.log`; the full molecular/native suite was not run.
