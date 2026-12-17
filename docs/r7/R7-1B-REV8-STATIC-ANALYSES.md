# R7-1B REV8 — Static Analyses

Status: **documentation only** — no CASF input was loaded, no molecule was
prepared/deserialised, no docking, minimisation or scorer call was made, and no
git operation was performed. Evidence below comes from the stored REV7 rows
(`r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.rows.tsv`, 370 rows, 35-column
legacy schema), the frozen complex composition
(`r7-evidence/r7-1a3b/complex-freeze.json`), the REV7 result/report documents
and the source contracts. REV7 evidence is preserved byte-for-byte and is not
rewritten by REV8.

## 1. 2xb8 pocket deficit — 70 rows `PARTIAL_SUBSET`, fraction 0.8681

### 1.1 Stored evidence

| item | value |
| --- | --- |
| rows with `PARTIAL_SUBSET` | 70 / 370, all 2xb8: 68 numbered + 2 `ligand_alias` |
| 2xb8 pocket status counts | `SUBSET_VERIFIED` 1 (`2xb8_776`), `PARTIAL_SUBSET` 70 |
| pocket fraction range (2xb8) | 0.7467 – 0.9535 (only `2xb8_776` = 1.0000) |
| example `detail` | `pocket PARTIAL_SUBSET (86.81% matched)` |
| rows with fraction 0.8681 | `2xb8`, `2xb8_28`, `2xb8_ligand` |
| 2xb8 status / eligibility | 70 `FAILED` (47 numbered `SENSITIVITY_MAPPING_AMBIGUOUS` + 21 numbered `UNIQUENESS_UNVERIFIED` + 2 alias), 1 `PASS` (`2xb8_776`, `SENSITIVITY_MAPPING_AMBIGUOUS`) |
| 2xb8 complex frozen composition | ATOM 1,071 / HETATM 115: `XNW:A:1144` 22 atoms (C15 O7), `SO4:A:1145..1151` 7×5 atoms, `TRS:A:1152` 8 atoms (C4 N O3), 50 `HOH` |
| other targets | 1gpk 66/66, 3b27 73/73, 3uo4 87/87, 4ivc 73/73 `SUBSET_VERIFIED` (fraction 1.0000) |

### 1.2 Code path (read-only inspection)

`tools/r7/run_coordinate_correspondence.py::evaluate_row` computes, after the
ligand correspondence:

```python
pocket = pocket_overlap(
    tuple(mol1["elements"]),
    [tuple(xyz) for xyz in mol1["coords"]],
    complex_data["protein"][0],
    complex_data["protein"][1],
)
```

* `mol1` is the candidate-specific **pocket** molecule of the frozen
  `(Mol0 pose, Mol1 pocket)` payload. R7-1A-3A recorded that Mol1 composition
  varies per candidate (73–199 atoms), i.e. it is not the common receptor.
* `complex_data["protein"]` is `parse_protein_atoms(pdb_text)`, which collects
  only lines that start with `ATOM` (element from columns 77–78 with fallback to
  the atom name, coordinates from columns 31–38/39–46/47–54). `HETATM` records
  are not part of the protein universe. (`parse_residue_coords`/`parse_residues`
  use `HETATM`, water excluded — that is the ligand/identity universe, a
  different one.)
* `pocket_overlap` (`betelgeuze_engine_v2/docking/ligand_residue_correspondence.py:272`)
  counts a Mol1 atom as matched only if a **same-element** protein atom lies
  within `tolerance = 0.5` Å; `fraction = matched / len(mol1)`; `>= 0.99`
  `SUBSET_VERIFIED`, `>= 0.5` `PARTIAL_SUBSET`, else `NOT_SUBSET`.
* The row stores only `pocket_status` and `pocket_fraction`; the Mol1 atom
  count, its element composition and the unmatched atoms are not stored.

### 1.3 Exact mechanism

The 2xb8 pocket payload contains atoms that come from HETATM residues of the
complex (the co-crystal ligand `XNW`, the seven `SO4`, `TRS`, and/or waters)
in addition to protein ATOM atoms. `pocket_overlap` can only match against the
1,071 ATOM atoms of `2xb8_complex.pdb`; a HETATM-derived Mol1 atom has no
same-element ATOM atom within 0.5 Å at the same coordinates, so it is
unmatched. The recorded fraction is therefore `1 - (#HETATM-derived Mol1 atoms
in this candidate) / (#Mol1 atoms)`. Because the externally generated Mol1
pocket changes per candidate (it is a per-candidate truncated pocket, not the
common receptor), the fraction varies 0.7467–0.9535 across the 70 rows; the
one row with fraction 1.0 (`2xb8_776`) has a pocket payload without those
atoms. This agrees with the R7-1A-3B result note ("PARTIAL_SUBSET 70 (2xb8의
SO4·TRS 등 부속 분자 포함)") and with the R7-1A-3A audit that records 2xb8's
HETATM composition (`XNW 22, SO4 35, TRS 8`).

The stored rows do **not** carry the Mol1 atom count, so the exact number of
unmatched atoms per row cannot be derived from stored evidence and is not
guessed here; the mechanism is established from the comparison universe and
the frozen composition, not from a per-row atom accounting.

### 1.4 Contract or chemistry?

**Contract/instrument asymmetry, not a chemistry or pose verdict.** The C3
pocket contract ("Mol1 is an atom-level coordinate subset of the shared
receptor") is implemented against an ATOM-only universe, while the externally
generated pocket molecule is not contractually restricted to ATOM-derived
atoms. A HETATM-derived atom in Mol1 can never pass an ATOM-only subset test;
the check is an atom-identity/coordinate coincidence test (same element within
0.5 Å), not a measure of receptor-pocket chemistry or complementarity.

The chemical question — whether `SO4`/`TRS`/co-crystal ligand/water belong to
the receptor pocket definition — is separate and legitimate, but it is not
resolved by this check. Consequences:

* The 70 `FAILED` / excluded 2xb8 rows must not be reported as ligand-pose or
  mapping failures; under the current contract the fail-closed outcome is
  correct, but the cause is the universe mismatch.
* This affects 70 of 71 2xb8 rows, including the 21 rows that also lose
  `UNIQUENESS_UNVERIFIED` on the surviving legacy enumeration accounting; in
  REV8, when a new run writes the counters, the 21 rows complete their
  enumeration but remain `FAILED` at the pocket gate (`EXCLUDED_POCKET_EVIDENCE`
  by the current rules branch order), never `PRIMARY`.
* Recommendation (not executed in REV8): a new contract version that either
  restricts Mol1 to ATOM-derived atoms before the check, or extends the
  comparison universe to the declared HETATM cofactors/additives with the
  excluded set recorded in the row. That needs a separate approval, a re-run
  and new evidence; REV8 does not change the pocket gate and does not relax
  `SUBSET_VERIFIED`/`PARTIAL_SUBSET`.

## 2. 3uo4 symmetry-mapping sensitivity — design to measure 78 ambiguous + 7 unverified rows

### 2.1 Stored state

| item | value |
| --- | --- |
| 3uo4 rows | 87 = 85 numbered + 2 alias; all `PASS`, pocket `SUBSET_VERIFIED`, frame `SHARED_COMPLEX_FRAME` |
| ligand | `0C0:A:1`, 29 heavy atoms (C23 N4 O2), frozen complex also has 3 `EDO` (C2 O2, 4 atoms each) |
| correspondence | `ELEMENT_CONNECTIVITY_PRESERVING`, `visited/total = 8/32`, `graph_scope` same for all rows |
| eligibility | 78 numbered `SENSITIVITY_MAPPING_AMBIGUOUS` (gap 0.000134–0.233938 Å, median 0.039742), 7 numbered `UNIQUENESS_UNVERIFIED` (gap 0.265387–0.441850 Å; files `3uo4_260/282/289/329/343/374/710`), 2 alias `EXCLUDED_REFERENCE_ALIAS` |
| REV8 accounting forecast | with complete counters (8 valid + 24 rejected = 32 visited) the 7 `UNIQUENESS_UNVERIFIED` rows would become `UNIQUE_MAPPING`; whether they reach `PRIMARY` also requires frames/pins to pass. This is a forecast only; stored REV7 rows are unchanged |

The current reference graph (`ligand_reference_connectivity.py`, contract
`r7-1b4-pdb-connectivity/1.0.0`) is built from PDB `CONECT` records and is
**element + connectivity only**: bond orders, aromaticity, stereo and formal
charge are not interpreted, by design; the correspondence claim is
`ELEMENT_CONNECTIVITY_PRESERVING`, never a chemical-equivalence claim. The
class total 32 and graph-valid 8 are therefore counts of the symmetry group of
that unlabelled element graph, not of the chemical graph.

### 2.2 Question

How many of the 78 `SENSITIVITY_MAPPING_AMBIGUOUS` and 7
`UNIQUENESS_UNVERIFIED` rows change classification when the symmetry group is
computed under a **chemically-aware** contract (bond orders, aromaticity,
formal charge, resonance/tautomer policy, stereo) instead of the current
unlabelled element+connectivity graph?

### 2.3 Measurement design (doc only; requires a future approved real-input static run)

1. **Freeze a new contract `C_sym2`.** Define the reference-side chemical graph:
   atom elements, atom count, connectivity, bond orders (from the PDB chemical
   component dictionary for `0C0` or an explicitly named perception rule),
   aromatic flags, formal charges, stereo; specify how resonance/tautomer and
   H/D are treated. State explicitly that automorphisms of `C_sym2` are the
   allowed mappings; no geometric fallback.
2. **Inputs (read-only in the future run):** the frozen `3uo4` complex PDB
   (SHA pinned), the 87 frozen `(Mol0 pose, Mol1 pocket)` payloads, the stored
   REV7 rows. Record identity pins as in REV7. No docking, preparation,
   minimisation or scoring.
3. **Per-row recomputation:** for each of the 87 rows, recompute the
   correspondence between Mol0 heavy atoms and `0C0:A:1` under `C_sym2`,
   keeping the REV8 counters (`enumeration_total`, `enumeration_visited`,
   `graph_valid_count`, `graph_rejected_count`, `rmsd_evaluated_count`,
   `exhaustive`). Do not reuse the stored `visited/total` as input.
4. **Outcome measures (per row and aggregated):**
   * orbit count and orbit sizes of the chemical automorphism group (as a
     partition of all assignments, not raw enumerations);
   * best / second aligned-RMSD and gap per orbit, using the existing metric;
   * classification: `UNIQUE_MAPPING` (one orbit, gap ≥ 0.25 Å),
     `AMBIGUOUS_MAPPING`, `INVALID_MAPPING`;
   * 2×3 transition table for the 85 numbered rows: stored status
     (`SENSITIVITY_MAPPING_AMBIGUOUS` / `UNIQUENESS_UNVERIFIED`) × new status;
   * exact lists of rows that move and why (which automorphisms disappear
     under bond order/aromaticity/charge, their RMSDs and gaps).
5. **Controls:** the same recomputation on the 4ivc and 2xb8 target graphs
   without changing their policy (4ivc copy policy stays); synthetic fixtures
   with bond-order-distinguished rings (e.g. pyridine vs benzene-like
   permutations), charged groups, and a case where chemical symmetry is
   *larger* than element symmetry (to prove the contract does not only shrink
   the group); `C_sym2` must be deterministic and versioned.
6. **Acceptance criteria (for a later contract change request):** a row may
   change only if the chemical graph symmetry is the reason; the count of rows
   whose classification changes must be reported, and the stored REV7 PRIMARY
   population must not be expanded by editing stored results. 78/7 rows keep
   their current REV7 outcome until a new approved run produces new evidence.

### 2.4 Risks/limits

* PDB `CONECT` has no bond orders; a chemical contract needs a ligand
  dictionary or an explicit perception rule, and that choice can itself change
  the automorphism group. It must be frozen before measurement.
* Gap thresholds were defined for the existing element/connectivity graph;
  changing the allowed mapping set changes gaps and may move rows in either
  direction. The 0.25 Å threshold is a policy parameter to re-examine, not a
  chemistry fact.
* This is a sensitivity analysis; it cannot prove 3uo4 candidates are
  correctly mapped, only whether the current 78/7 split is an artifact of the
  unlabelled graph.

## 3. 4ivc copy equivalence — contract design (policy unchanged in REV8)

### 3.1 Stored state and current policy

| item | value |
| --- | --- |
| 4ivc rows | 73 = 71 numbered + 2 alias; `PASS`/all `SUBSET_VERIFIED`; frame `SHARED_COMPLEX_FRAME` |
| ligand copies | `1J6:A:1201` and `1J6:B:1201`, each 24 atoms (C18 N5 O) |
| frozen complex | also 4 `PTR` residues (`A:1034/A:1035/B:1034/B:1035`, 16 atoms each) |
| correspondence | `UNIQUE_MAPPING` per copy, `visited/total = 2/4`; `ligand_status = AMBIGUOUS`, `copy_status = AMBIGUOUS` |
| eligibility | 71 numbered `COPY_EQUIVALENCE_UNVERIFIED`, 2 alias `EXCLUDED_REFERENCE_ALIAS` |
| current rule | `r7_selection_rules.decide`: `ligand_status == AMBIGUOUS` or `copy_status == AMBIGUOUS` → never picks a copy; `COPY_EQUIVALENCE_VERIFIED` does not exist in the current contract. R7-1A-3B rejected `RESOLVED_BY_COORDINATES` because both copies were frame-consistent (0.0000 Å) |

### 3.2 Proposed certificate contract `copy-equivalence/1.0.0` (design only)

Two crystal copies of the reference ligand may be called **interchangeable**
only if all of the following conditions pass; the certificate is recorded in
full (copy keys, operator, tolerances, hashes, atom counts) and failing any
condition keeps `COPY_EQUIVALENCE_UNVERIFIED`:

1. **Identity:** same residue name / chemical component identifier (or an
   explicit atom-level mapping), same heavy-atom count and element multiset,
   same bond graph under the frozen connectivity contract (and bond
   orders/formal charge if `C_sym2` is active). Protonation, tautomer and
   stereo must be identical or declared equivalent under a named rule; mixed
   protonation/tautomer states are not interchangeable.
2. **Symmetry operator:** a crystallographic or declared NCS operator that
   maps copy A atom positions onto copy B positions must be read from the
   frozen complex header (SMTRY/MTRIX/CRYST1 or a declared operator list) and
   applied to copy A; the operator must not be fitted post hoc to the copies
   for the purpose of the check. Per-atom element-matched displacement under
   the operator must be ≤ 0.5 Å (and the matched atom-index mapping recorded).
   No declared operator → `COPY_EQUIVALENCE_UNVERIFIED` (never guessed).
3. **Receptor environment:** the receptor atoms within a declared cutoff
   (e.g. 6 Å; also a 10 Å sensitivity run) of copy A, mapped through the same
   operator, must match the environment of copy B by element and residue
   identity within the coordinate tolerance; occupancy and altloc handling
   declared; any differing residue/atom or distance beyond tolerance →
   `NOT_EQUIVALENT` (or unverified if the environment record is incomplete).
   The receptor universe must be stated (ATOM + declared cofactors; water
   excluded, as in the current parse).
4. **Ligand match to the pose:** each copy's correspondence to the pose ligand
   must be recomputed under the same correspondence contract; the mapping to
   A and the mapping to B must be element-consistent and the aligned-RMSD
   difference between the two copy mappings must be within a declared
   tolerance (e.g. ≤ 0.01 Å) for the equivalence claim. A pose that maps
   differently to the two copies does not make the copies interchangeable for
   that pose.
5. **Provenance:** both copies must be HETATM residues of the same frozen
   complex PDB with the approved target/complex SHA and the same freeze SHA;
   the certificate records the row's `mapping_sha256`, both copy keys, the
   operator id, tolerance values and a hash of the environment comparison.
6. **Decision table (future, not in REV8):**
   * all conditions pass → `COPY_EQUIVALENCE_VERIFIED` (a new selection-rules
     contract may then select a copy; not implemented in REV8);
   * any condition missing/ambiguous → `COPY_EQUIVALENCE_UNVERIFIED`
     (current);
   * explicit chemical/geometric difference → `NOT_EQUIVALENT` (copy
     ambiguity stays, no selection).
7. **Tests (synthetic only, future contract):** identity operator → equivalent;
   translation operator declared in header → equivalent; operator missing →
   unverified; different protonation/formula → not equivalent; receptor
   environment differing by one atom/residue → not equivalent; altloc/occupancy
   difference → not equivalent or unverified; boundary cases at the 0.5 Å and
   cutoff tolerances; a pose whose mapping differs between copies → not
   interchangeable for that pose.

### 3.3 What would have to be measured before any relaxation (future, no execution in REV8)

For `4ivc`: read the frozen `4ivc_complex.pdb` header (SMTRY/MTRIX/CRYST1) and
determine whether the two `1J6` copies are related by a declared operator;
compute the operator-applied per-atom displacement and RMSD; compare the
receptor environments around `A:1201` and `B:1201` after the operator
(including the four `PTR` modified residues and both chains); verify whether
the two copies' mappings to each candidate pose are element-consistent. Until
that is done and approved, 4ivc's 71 numbered rows remain
`COPY_EQUIVALENCE_UNVERIFIED` and no copy is selected by coordinates; the 2
alias rows stay `EXCLUDED_REFERENCE_ALIAS`.

## 4. Cross-cutting note on legacy rows

The stored REV7 rows have 35 columns and no REV8 counter columns. The REV8
invariants are therefore verified on synthetic fixtures only; for legacy rows
the read-only verification in `r7-evidence/r7-1b8/verification.json`
(`legacy_rows`) reports what is checkable: 370 rows, 231 rows with
`visited < total` and `exhaustive = true`, 28 numbered `UNIQUENESS_UNVERIFIED`
(2xb8 21, 3uo4 7), and the 2xb8 `FAILED` decomposition 47 + 21 + 2 = 70.
`enumeration_visited` and `graph_rejected_count` cannot be reconstructed from
the legacy columns. REV8 applies to new runs; stored REV7 evidence is not
rewritten.
