# Step 9 W2 production Docker E2E receptor fixture provenance

- **Fixture:** `tests/fixtures/step9_w2/1crn_protein.pdb`
- **Source:** RCSB PDB entry **1CRN** (crambin, chain A), "Water structure of a
  hydrophobic protein at atomic resolution. Pentagon rings of water molecules
  in crystals of crambin", 1.50 Å X-ray structure, 46 amino-acid residues.
- **Source URL:** <https://files.rcsb.org/download/1CRN.pdb>
- **Retrieved:** 2026-12-25
- **Source SHA-256:**
  `42199a30a0701864a2a5cc76cd7f35cc544cd0e65fbcf63e03c166543249b811`
- **Derived fixture SHA-256:**
  `7037e74184e9195b1588e3a82aa7f6e263c8a81ab85ec04e1443522bef184265`
- **License / terms:** RCSB PDB structure data are released under the
  **CC0 1.0 Universal** public-domain dedication
  (<https://www.rcsb.org/pages/policies>,
  <https://creativecommons.org/publicdomain/zero/1.0/>).
  Primary citation: M. M. Teeter, "Water structure of a hydrophobic protein at
  atomic resolution: Pentagon rings of water molecules in crystals of
  crambin", *Proceedings of the National Academy of Sciences USA* 81 (1984)
  6014-6018, DOI `10.1073/pnas.81.19.6014`. Related structure citation:
  W. A. Hendrickson and M. M. Teeter, "Structure of the hydrophobic protein
  crambin determined directly from the anomalous scattering of sulphur",
  *Nature* 290 (1981) 107-113.
- **Local conversion:** Coordinate-only derivative created by retaining the
  fixed-column content of the original `ATOM  `, `TER   `, and `END` records
  (trailing blank line padding trimmed) and dropping
  non-coordinate metadata/annotation records (`HEADER`, `TITLE`, `REMARK`,
  `HELIX`, `SHEET`, `SSBOND`, `ORIGX*`, `SCALE*`, `CONECT`, `MASTER`) because
  the repository's bounded strict receptor parser rejects connectivity
  records (`SSBOND`/`CONECT`) and non-coordinate metadata. Atom names,
  residue names/numbers, chain IDs, coordinates, occupancies, B-factors, and
  element fields are unchanged. No atoms or residues were added or removed;
  the three disulfide SG coordinates remain as in 1CRN, but their `SSBOND`
  connectivity annotations are not present in this coordinate-only PDB.
- **Contents verified:** 46 residues, 327 `ATOM` records, 0 `HETATM` records,
  chain A, 15 standard amino-acid residue types.
