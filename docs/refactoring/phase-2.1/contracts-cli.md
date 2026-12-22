# Phase 2.1 W3 - CLI compatibility and common contracts

## Scope and result

This change covers the facade CLI, the run-request and run-receipt
contracts, their JSON schemas, and the documentation examples. It does not
change `facade.py` (W1 boundary) or packaging metadata (W2 boundary), and it
does not add an execution path.

## CLI compatibility

### Documentation examples

`docs/refactoring/phase-2/facade.md` had examples that did not match the
owning argparse interfaces:

- the product CLI takes a positional status command (`capabilities`, not
  `--status`);
- `engine-v2 verify-result` requires `--input`;
- standalone `prepare-receptor` requires both `--input` and `--output`.

The examples now use those exact forms. A regression test parses the
documented forms with the owning product, dispatch, and standalone parsers.

### Pass-through argument handling

Pass-through is handled before the embedding argparse parser sees receiver
arguments. The three pass-through commands are `product`, `engine-v2`, and
`engine-v2-standalone`. Their remaining tokens are forwarded in the original
order without adding or removing options, including an explicit `--` and a
receiver `--help`. This fixes the previous behavior where receiver options
before a positional argument could be interpreted by the facade and where
`engine-v2 --help` printed the facade's help.

The facade itself remains a verbatim forwarder. The CLI does not rewrite
receiver arguments to make an invalid receiver invocation valid.

### Permission boundary

Pass-through is still subject to the W1 read-only-by-default boundary.
`engine-v2 verify-result` and `verify-bundle` are delegated without an
explicit flag only when they do not request an output artifact. Writes,
docking execution, all standalone commands, and unknown dispatch commands
require the facade-level `--allow-execution` option placed before the
subcommand. The flag changes only facade permission; it does not rewrite the
receiver arguments or create a new capability.

### Error boundary

| Failure source | Observable behavior |
| --- | --- |
| App-owned argparse usage error | argparse writes usage to stderr and raises `SystemExit(2)` |
| `FacadeError` (for example an unavailable receiver import) | app writes the structured JSON error to stderr and returns 2; no traceback |
| Product receiver argparse usage error | receiver argparse raises `SystemExit(2)` and owns the stderr text |
| Engine v2 dispatch usage error | receiver argparse raises `SystemExit(2)` for parser-owned failures; command-level failures may instead return 2 with the receiver's failure document |
| Engine v2 standalone parse or command failure | receiver returns 2 and writes its canonical JSON failure document to stderr |
| Receiver `--help` | owned by the receiver: dispatch help returns 0; argparse help may raise `SystemExit(0)` |

The app catches only `FacadeError`; receiver argparse `SystemExit` remains
receiver-owned. This preserves existing CLI behavior but means callers that
embed `main()` must handle `SystemExit` just as they do when calling the
receivers directly.

## Contract validation

`RunRequest` and `RunReceipt` now validate their in-memory values in
`__post_init__`, and `from_dict` validates the exact top-level JSON-schema
shape before construction:

- wrong or missing `schema_version`, missing required fields, and unexpected
  top-level fields are rejected;
- required string fields must be non-empty; whitespace-only values are
  rejected;
- `inputs`, `config`, and `error` (when non-null) must be mappings;
- `status` remains a non-empty owner-defined string; the existing schema has
  no enum, so no status vocabulary was invented;
- `code_revision` is required but may be an empty string, matching the
  schema;
- `artifacts` must be a sequence of mappings; each artifact requires a
  non-empty `path` and a `sha256` of exactly 64 lowercase hexadecimal
  characters; optional `size` must be a non-negative integer and is not
  accepted as a boolean, float, or string; extra artifact keys remain
  allowed and are preserved in `to_dict`;
- receipt `error` remains either null or a mapping with owner-defined
  contents.

The receipt schema was tightened to the same artifact rules
(`path.minLength = 1`, `sha256` pattern `^[0-9a-f]{64}$`). Top-level
required/additional-property rules and the capability golden projection are
unchanged. The existing golden receipt fixture used the invalid placeholder
`"abc"`; it now uses a 64-character lowercase hex placeholder so the fixture
exercises the serialization shape without weakening the new validation.

## Test result

Local focused run:

```text
python3 -m pytest -q tests/unit/test_betelgeuze_app_cli_compat.py \
  tests/unit/test_betelgeuze_app_contracts.py \
  tests/golden/test_betelgeuze_app_facade.py -p no:cacheprovider
102 passed
```

This includes 12 existing golden/app tests and 90 new CLI/contract tests.

## Remaining compatibility risks

- Error output is not one schema: app `FacadeError` JSON, argparse plain
  stderr, dispatch failure documents, and standalone failure documents have
  different owners and shapes. Consumers must not assume one unified error
  document.
- Receiver `SystemExit` is intentionally not converted to an integer by the
  facade. Embedded callers must keep handling it.
- `status` has no enum and `error` has no semantic schema. Typos or
  incompatible future status vocabularies are only prevented from being
  empty or non-string.
- `RunRequest`/`RunReceipt` validate mappings but do not deep-freeze nested
  values; `to_dict` returns shallow copies.
- Only the first token is treated as the pass-through command. Leading
  facade options such as `--version` retain app-parser behavior.
- Schema alignment was checked structurally in tests; no runtime dependency
  on a JSON Schema validator was added.
- No docking, installation, CI, scorer, evaluator, or molecular execution was
  performed as part of this review.
