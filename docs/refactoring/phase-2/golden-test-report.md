# Golden test report

## Golden file

`tests/golden/facade_capability_golden.json`

The golden is a compact projection of 58 capability rows. It deliberately
excludes prose-only fields and includes the fields that change decisions:

- registry key and producer;
- status and claim state;
- accounting, scientific, internal, public, and customer execution flags;
- bounded claim-safe state;
- owner, risk, and blockers.

## Test

`tests/golden/test_betelgeuze_app_facade.py`

The test rebuilds the snapshot from the repository's actual product matrix
and Engine v2 capability snapshot, projects the same fields, and compares the
result with the committed golden.

## Observed result

```text
12 passed in 1.58s
```

The broader related suite also passed:

```text
38 passed in 2.32s
```

(matrix + product CLI + product capability surface + facade/golden)

## Update rule

A golden change must be accompanied by a capability registry or contract
change. It must not be regenerated merely to silence a failure.
