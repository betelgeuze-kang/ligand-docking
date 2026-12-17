# R7 / Wave 8–9 — 1GPK CASF Loader and Frozen PDB Complex Provider

Status: synthetic/static development only. This document describes two new,
opt-in seams for SF-1A preparation. Wave 9 hardening (extensionless frozen
manifest filenames, split REV7/artifact SHA identities, mandatory bwrap
isolation with pinned RDKit runtime identity) is documented below.

- `RealCASFLoader` — a concrete `CASFTwoMolTupleLoader`.
- `FrozenPDBComplexProvider` — a concrete `FrozenComplexProvider`.

Neither component activates a production default, scores a molecule, runs
minimisation or docking, or reads a real CASF path by itself. The runner's
blocked defaults and explicit approval/claim/source gates remain authoritative.

## 1. Public interfaces

```python
from betelgeuze_engine_v2.docking.r7_1gpk_casf_loader import (
    FROZEN_CANDIDATE_BINDINGS,
    FROZEN_CANDIDATE_FILENAMES,
    FROZEN_CANDIDATE_SHA256,
    RealCASFLoader,
    frozen_candidate_bindings,
    prevalidate_candidate_file_binding,
    write_synthetic_casf_pickle,
)

RealCASFLoader(
    input_dir: str | os.PathLike[str],
    *,
    expected_sha256_by_candidate: collections.abc.Mapping[str, str] | None = None,
    expected_filename_by_candidate: collections.abc.Mapping[str, str] | None = None,
    user_site: str | os.PathLike[str] | None = None,
)
RealCASFLoader.load(*, candidate_id: str, expected_sha256: str) -> CASFTwoMolTuple
RealCASFLoader.candidate_path(candidate_id: str) -> pathlib.Path
prevalidate_candidate_file_binding(
    candidate_id: str, *, filename: str, sha256: str
) -> dict[str, str]          # candidate_id + filename + SHA contract, no I/O
write_synthetic_casf_pickle(
    input_dir, candidate_id, mol0, mol1, *, filename: str | None = None
) -> pathlib.Path
```

`FROZEN_CANDIDATE_FILENAMES`, `FROZEN_CANDIDATE_SHA256`, and
`FROZEN_CANDIDATE_BINDINGS` are read-only exports derived from the frozen pins
in `r7_1gpk_preparation.py` (`FROZEN_CASF_CANDIDATE_FILENAMES`,
`FROZEN_CASF_FILE_SHA256`, and `frozen_casf_candidate_bindings()`); the same
values are also available as `prep.prevalidate_frozen_casf_candidate_binding`.

```python
from betelgeuze_engine_v2.docking.r7_1gpk_complex_provider import (
    FrozenPDBComplexProvider,
)

FrozenPDBComplexProvider(
    complex_pdb_path: str | pathlib.Path,
    *,
    expected_complex_sha256: str,
    frame_freeze_path: str | pathlib.Path,
    expected_frame_freeze_sha256: str,
    reference_mapping_path: str | pathlib.Path,
    expected_reference_mapping_sha256: str,          # REV7 result digest (5ccb0142…)
    expected_reference_mapping_artifact_sha256: str | None = None,  # JSON byte SHA
)
FrozenPDBComplexProvider.load() -> FrozenComplexInput
```

Wave 9 split identity contract (all four names are carried in
`provider.report`):

| Identity | Field / pin | Meaning |
| --- | --- | --- |
| REV7 result digest | `rev7_reference_mapping_sha256` = `reference_mapping_sha256` = `5ccb0142…6645` | stored REV7 atom-correspondence result; unchanged |
| JSON artifact byte SHA | `reference_mapping_artifact_sha256` = `prep.REFERENCE_MAPPING_ARTIFACT_SHA256` | SHA-256 of `r7-sf1a-reference-mapping-artifact.json` bytes |
| reference coordinates | `reference_coordinates_sha256` = `None` | deferred; `PENDING_COORDINATE_BINDING` until approved preparation binds them |
| frozen complex PDB | `frame_complex_sha256` | frozen 1gpk complex frame SHA |

The constructor rejects a REV7 pin other than `5ccb0142…6645`, an artifact pin
equal to the REV7 pin, or the legacy/zero placeholder; `load()` verifies the
JSON artifact bytes against the artifact pin **and** requires the embedded
`rev7_reference_mapping_sha256` to equal the pinned REV7 digest. Swapping the
two pins, or tampering either value, fails closed with
`REFERENCE_MAPPING_SHA_MISMATCH`.

Both implementations satisfy the existing protocols in
`r7_1gpk_preparation_runner.py`; no protocol change is required. Wiring is
explicit:

```python
binding_inputs = SF1ABindingInputs(
    candidate_set=runner.build_candidate_set_for_approval(
        approval, synthetic_qa=True     # synthetic QA only
    ),
    casf_loader=RealCASFLoader(candidate_dir, expected_sha256_by_candidate=pins),
    complex_provider=FrozenPDBComplexProvider(...),
)
```

`synthetic_qa=True` is a QA-only mode that aligns preparation frozen maps with
synthetic approval pins for the duration of the call and restores them
afterwards. It must never be used for a real run.

## 2. CASF tuple file convention and SHA binding

The deterministic filename is the frozen manifest `file` value itself — there
is **no** automatic extension appending:

```text
<input_dir>/1gpk_159     (frozen manifest file; not 1gpk_159.pickle)
<input_dir>/1gpk_182
<input_dir>/1gpk_194
<input_dir>/1gpk_231
```

Wave 9 frozen binding map (`FROZEN_CANDIDATE_FILENAMES` / 
`FROZEN_CANDIDATE_SHA256` / `FROZEN_CANDIDATE_BINDINGS`), derived from the
frozen pins in `r7_1gpk_preparation.py`:

| candidate_id | frozen file | frozen CASF SHA-256 |
| --- | --- | --- |
| `1gpk_159` | `1gpk_159` | `4039eeb7e307f57394ba1226428b7acde64701a98b60aee484b44081b1d2d3ad` |
| `1gpk_182` | `1gpk_182` | `c86cda7533a2acd9b489937d6b39bd2c325e067f856ddcb41680b50a5c8ab038` |
| `1gpk_194` | `1gpk_194` | `7a0e9741262a1cdf433ee3567a91be7ec5fa937d2e758d3486d881479bf16e72` |
| `1gpk_231` | `1gpk_231` | `747aa4cafab501e6f4de8d5654a0baec9858478bf78f6653bff7732b326cb2fe` |

`prevalidate_candidate_file_binding(candidate_id, filename=..., sha256=...)` is
the pre-validation contract (no file I/O): it rejects unknown candidates
(`CANDIDATE_NOT_APPROVED`), a filename that is not the frozen extensionless
manifest file (including `.pickle`, `INVALID_FIELD`), a missing/invalid SHA,
and a SHA different from the frozen pin (`CASF_FILE_SHA_MISMATCH`). A
`.pickle`-only candidate file on disk is therefore **never** auto-extended or
opened. `RealCASFLoader(...).candidate_path()` resolves the path directly from
the frozen manifest `file` value (or an explicit
`expected_filename_by_candidate` map, which must itself match the frozen map;
mismatch or a missing approved-candidate entry fails closed).

Valid candidate ids are one safe filename component matching
`^[A-Za-z0-9][A-Za-z0-9_.-]*$` (the approved ids are `1gpk_159`, `1gpk_182`,
`1gpk_194`, `1gpk_231`). The loader:

1. Verifies the pinned RDKit runtime identity and bwrap isolation availability
   **before** touching the input path (see §2.1).
2. Resolves the candidate path from the filename map and requires it to remain
   immediately below `input_dir`; traversal (`..`, nested paths, absolute
   candidate ids) is rejected before any file access, and symlinked candidate
   files are rejected. A `.pickle`-only sibling is rejected, never used as a
   fallback.
3. Reads the raw file bytes and computes SHA-256.
4. Requires the actual SHA to equal both the caller's `expected_sha256` and,
   when the constructor map was supplied, the map entry for that candidate.
   A missing map entry is a mismatch, not an implicit pass. Candidate id,
   filename, and SHA are bound together.
5. Passes the bytes, not a path, to the existing isolated child
   (`isolated_pickle_loader`) with `isolation="bwrap"`. The child repeats the
   SHA check and uses a restricted unpickler. The parent process never calls
   `pickle.load`. The child's imported `rdkit/__init__.py` and
   `rdkit/Chem/rdchem.so` SHAs must equal the pinned runtime identity
   (`loader_identity.PINNED`: `rdkit_init_sha256`, `rdkit_rdchem_so_sha256`)
   and live under the approved user site; `loader.runtime_identity` exposes the
   verified `rdkit_init_path`, `rdkit_init_sha256`, `rdkit_rdchem_so_path`,
   `rdkit_rdchem_so_sha256`, and `inspector_sha256`. If bwrap is unavailable,
   the loader fails before reading candidate bytes.
6. Requires the payload to be exactly a two-element `tuple`:
   Mol0 = ligand, Mol1 = pocket diagnostics.
7. Rebuilds both RDKit molecules and restores every conformer at full
   precision. Atom order and conformer ids are preserved; coordinates are
   compared with the child payload.

The return object is the existing frozen dataclass:

```python
CASFTwoMolTuple(
    candidate_id=candidate_id,
    file_sha256=actual_sha256,
    ligand_molecule=mol0,
    pocket_molecule=mol1,
)
```

Mol1 is never used as a ligand. A non-tuple, a tuple of the wrong length, a
non-molecule, an empty ligand, a ligand without a conformer, or a role swap fails
closed. The ligand role check is the frozen SF-1A source shape: 37 total atoms,
18 heavy atoms, 19 hydrogens, `C15H19N2O`, net charge `+1`. The pocket role check
only requires a non-empty RDKit molecule; a pocket without a conformer is
allowed because diagnostics do not require coordinates.

`write_synthetic_casf_pickle` is a test helper. It writes the extensionless
frozen manifest filename (`<input_dir>/1gpk_159`) with pickle protocol 4 and
returns the path; an explicit extensionless `filename` override is available
for synthetic candidate ids, while frozen candidates reject any override that
is not their frozen filename (and `.pickle` names are always rejected). It
performs no SHA pinning. Synthetic fixtures are loaded through the same bwrap +
pinned-RDKit isolation path in tests as real inputs.

### 2.1 Isolation failure mode

`RealCASFLoader.load` calls `iso.verify_default_identity()`,
`iso.assert_runtime_matches(user_site)`, and `iso.require_os_isolation()`
before candidate path resolution or byte reads. Missing bwrap or a mismatched
in-process RDKit runtime raises `CASF_TUPLE_INVALID` ("OS-level isolation
(bwrap) is unavailable…" / "pinned RDKit runtime identity check failed") and
leaves `loader.runtime_identity == {}`. A child that imports a different RDKit
is caught by `_verify_child_runtime` with `CASF_TUPLE_INVALID`.

## 3. Frozen complex provider

### 3.1 Verification order

The provider reads and verifies all three raw files before parsing any PDB/JSON
structure:

| Input | Required pin | Failure code |
| --- | --- | --- |
| complex PDB bytes | `expected_complex_sha256` | `FRAME_COMPLEX_SHA_MISMATCH` |
| frame-freeze JSON bytes | `expected_frame_freeze_sha256` | `FRAME_FREEZE_SHA_MISMATCH` |
| reference-mapping artifact JSON bytes | `expected_reference_mapping_artifact_sha256` (default `prep.REFERENCE_MAPPING_ARTIFACT_SHA256`) | `REFERENCE_MAPPING_SHA_MISMATCH` |
| REV7 atom-correspondence result | `expected_reference_mapping_sha256` (must be `5ccb0142…6645`) | `REFERENCE_MAPPING_SHA_MISMATCH` |

The returned `FrozenComplexInput` carries the verified actual SHAs for all three
files; its `reference_mapping_sha256` is the REV7 result digest `5ccb0142…6645`
(the runner/approval anchor), while `provider.report` separately records
`reference_mapping_artifact_sha256`. The existing runner compares those values
with the approval and frozen anchors again, so a provider cannot widen the pin
by returning a different value.

### 3.2 Receptor policy implementation

The frozen policy is
`docs/r7/R7-SF-1A-RECEPTOR-PREPARATION-POLICY.md`. The provider's deterministic
implementation is:

- Read only the first PDB `MODEL` (or the whole file when no `MODEL` records
  exist). Parse fixed-column `ATOM` / `HETATM` records.
- Receptor atoms are `ATOM` records with a non-hydrogen element. Polymer
  hydrogens (element `H`, `D`, or a hydrogen-looking atom name when the element
  column is blank) are excluded and counted in the report.
- HETATM records are not receptor atoms: the HUP reference ligand, cofactors,
  ligands, and waters are excluded from the receptor. Water residue names are
  `HOH`, `WAT`, `DOD`, `H2O`, `SOL`; other hetero residues are recorded as
  excluded hetero residues.
- Alternate locations (altloc columns) at the same
  `(record, residue key, atom name)` are resolved deterministically by highest
  occupancy, then lowest altloc character. Non-winning records are counted in
  `discarded_altloc_atom_count`. After resolution the selected atom is written
  with a blank altloc before RDKit parsing, so RDKit does not perform a second
  altloc selection and drop a lone `B` record.
- Atom order is the parsed file order, with only excluded atoms removed. There
  is no renumbering, reordering, or coordinate transformation.
- RDKit parses the selected receptor with `sanitize=False`,
  `removeHs=False`, and proximity bonding. The provider verifies RDKit's atom
  count, order, symbols, and coordinates against its own parse.

No pocket cutoff is applied. `pocket_atom_indices` is every receptor atom index,
in order, and `POCKET_DEFINITION` is `"all_receptor_atoms"`. This is deliberate:
the frozen 1GPK receptor/pocket contract does not define a distance cutoff, and
the preparation contract treats Mol1 pocket data as diagnostics only.

### 3.3 Reference ligand extraction

The reference ligand is the single `HUP` residue at chain `A`, residue sequence
`1540` (insertion code blank):
`HUP:A:1540 `. The provider requires exactly one such residue, extracts all its
heavy atoms (no hydrogens), and requires 18 atoms with `C15N2O`. The
reference molecule is built without proximity bonding, preserving the PDB atom
order and the frozen complex Cartesian frame. The returned molecule is the
`reference_molecule` field of `FrozenComplexInput`.

### 3.4 Frame-freeze JSON (minimal documented schema)

The provider accepts the existing frame-freeze contract identifier
`r7-1a3b-correspondence/1.0.0`. A minimal artifact is:

```json
{
  "contract": "r7-1a3b-correspondence/1.0.0",
  "artifacts": {
    "/path/to/1gpk_complex.pdb": {
      "sha256": "<64 lowercase hex>",
      "bytes": 12345,
      "residues": [
        {
          "key": "HUP:A:1540 ",
          "atoms": 18,
          "element_counts": {"C": 15, "N": 2, "O": 1}
        }
      ]
    }
  }
}
```

The artifact is selected by exact path, basename, or the target prefix
`1gpk`; with one artifact the sole entry is accepted. `sha256` must equal the
actual complex SHA. `bytes`, `residues`, `atoms`, and `element_counts` are
validated when present; a HUP residue entry, if present, must state 18 atoms and
`C15N2O`. Unknown fields are tolerated. The frame freeze does not replace the
complex pin; it is an additional consistency check.

### 3.5 Reference-mapping JSON artifact (Wave 9 contract)

The legacy conflated contract `r7-sf1a-reference-mapping/1.0.0` is retired and
rejected. The provider now requires
`r7-sf1a-reference-mapping-artifact/1.0.0`, a metadata-only JSON artifact whose
bytes are pinned by `REFERENCE_MAPPING_ARTIFACT_SHA256`
(`e7fc564e2c992bc46e85ea154863d0e7ce2d98fbd6c3e0df8610a14a46da4d9e`):

```json
{
  "contract": "r7-sf1a-reference-mapping-artifact/1.0.0",
  "schema_version": "1.0.0",
  "status": "METADATA_ONLY_PENDING_COORDINATE_BINDING",
  "target_id": "1gpk",
  "rev7_mapping_contract": "r7-1b7-correspondence/1.0.0",
  "rev7_reference_mapping_sha256": "5ccb0142…6645",
  "reference_ligand_key": "HUP:A:1540 ",
  "reference_heavy_atom_count": 18,
  "reference_heavy_element_counts": {"C": 15, "N": 2, "O": 1},
  "reference_coordinate_frame": "CARTESIAN_FROZEN_COMPLEX",
  "frame_evidence_contract": "r7-1b6-frame-evidence/1.0.0",
  "frame_complex_sha256": "<frozen complex sha>",
  "frame_freeze_sha256": "<frozen freeze sha>",
  "reference_coordinates_sha256": null,
  "reference_coordinates_status": "PENDING_COORDINATE_BINDING",
  "source_evidence": {
    "rev7_rows": {"path": "r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.rows.tsv", "sha256": "0a8d7bc2…891a"},
    "rev7_eligibility_rows": {"path": "r7-evidence/r7-1a3b-rev7/selection/eligibility.rows.tsv", "sha256": "21cde335…9a18"}
  }
}
```

Required fields include the new contract, `rev7_reference_mapping_sha256`,
`rev7_mapping_contract`, `target_id`, `reference_ligand_key`,
`reference_heavy_atom_count` (18), `reference_heavy_element_counts` (C15N2O),
`reference_coordinate_frame` (`CARTESIAN_FROZEN_COMPLEX`),
`frame_evidence_contract` (`r7-1b6-frame-evidence/1.0.0`),
`frame_complex_sha256`, `frame_freeze_sha256`,
`reference_coordinates_sha256` (must be `null` until approval binds actual
coordinates), `reference_coordinates_status`
(`PENDING_COORDINATE_BINDING`), and `source_evidence` with the exact pinned
REV7 rows and eligibility rows paths/SHAs. The committed artifact
(`r7-evidence/r7-1gpk-loader-w9/sf1a-reference-mapping-artifact.json`) also
carries `candidate_rev7_mapping_sha256` (the four approved candidates),
`rev7_reference_row` (stored REV7 metadata row for `1gpk_ligand`,
`correspondence_status=UNIQUE_MAPPING`, `atoms=18`, `role=ligand_alias`),
`pending_until_approval`, and `notes`; `schema_version` is `1.0.0` and
`status` is `METADATA_ONLY_PENDING_COORDINATE_BINDING`. The artifact is generated
deterministically from stored REV7 evidence + frozen metadata by
`tools/r7/build_sf1a_reference_mapping_artifact.py` (`build_artifact()`,
`artifact_bytes()`, `artifact_sha256()`, CLI `--check`/`--print-sha`); it never
reads real CASF or molecular files. Actual reference coordinates remain
`null`/pending until an approved preparation binds them; the generator does
not read historical evidence for modification and only writes the new artifact
file.

### 3.6 Provider report

After a successful `load()`, `provider.report` / `provider.last_report` is a
JSON-safe dict containing:

- verified SHAs (complex, frame freeze, REV7 mapping digest, mapping artifact
  byte SHA, and null/pending reference coordinates), complex byte size,
  source/selected atom counts;
- receptor/reference/pocket atom counts and `pocket_atom_indices`;
- `reference_ligand_key`, `reference_residue_key`, and a residue record;
- `excluded_hetero_residues`, `excluded_water_residues`, and combined
  `excluded_residues` (with residue keys, atom counts, element counts);
- excluded counts (hetero, water, receptor hydrogens, total atoms/residues) and
  `discarded_altloc_atom_count`.

`provider.excluded_residues` is the same list as the report's combined
`excluded_residues`. No report field is used as a ligand or for scoring.

## 4. Failure codes

| Code | Loader | Provider |
| --- | --- | --- |
| `CASF_FILE_SHA_MISMATCH` | missing/invalid/duplicate-pin mismatch, tampered bytes | — |
| `CASF_TUPLE_INVALID` | missing file, non-frozen filename (including `.pickle`), filename map mismatch/missing entry, traversal, symlink, non-tuple, wrong tuple length, bwrap unavailable, RDKit runtime identity mismatch (parent or child) | — |
| `LIGAND_ROLE_INVALID` | Mol0 not the frozen ligand shape | — |
| `POCKET_ROLE_INVALID` | Mol1 non-Mol/empty | — |
| `FRAME_COMPLEX_SHA_MISMATCH` | — | complex SHA pin, malformed PDB/RDKit count mismatch, missing HUP-producing record |
| `FRAME_FREEZE_SHA_MISMATCH` | — | freeze SHA pin, malformed/wrong-contract/artifact mismatch |
| `REFERENCE_MAPPING_SHA_MISMATCH` | — | mapping SHA pin, anchor/key/schema mismatch, missing/duplicate HUP, wrong reference shape |

`REAL_CASF_LOADING_BLOCKED` is the runner's fallback when an unexpected
exception escapes a seam. The two new classes do not use it to block their own
synthetic work; the blocked defaults (`BlockedRealCASFLoader`,
`BlockedFrozenComplexProvider`) remain unchanged and are still the production
default.

There is no retry, no fallback path, no alternate filename probing, and no
network access in either class. Errors are `PreparationError` with the existing
`code`, `message`, and optional `candidate_id` attributes.

## 5. Limits and non-goals

- Synthetic/static only. The tests build pickles and a synthetic PDB under
  `tmp_path`; they do not read CASF data or invoke the scorer.
- No docking, minimisation, scoring, or production-default activation.
- No real CASF path is read by importing either module.
- The provider's PDB parser is intentionally narrow (fixed columns, first
  model, one HUP residue). It is a contract fixture reader, not a general PDB
  library.
- Atom order is preserved, but RDKit's pickle round-trip stores coordinates at
  single precision; loader tests compare restored coordinates with a tolerance
  of `1e-6` Angstrom. The raw file bytes are still pinned exactly.
- Integration into the runner's CLI is owned by the runner/CLI change; these
  classes only expose the constructor and `load()` interfaces above.
