# Step 9 Wave B W2 RCSB receptor fixtures provenance

Both fixtures are real RCSB PDB **1CRN** (crambin, chain A) structures,
46 amino-acid residues / 327 atoms, released under the **CC0 1.0 Universal**
public-domain dedication (<https://www.rcsb.org/pages/policies>,
<https://creativecommons.org/publicdomain/zero/1.0/>).

Primary citation: M. M. Teeter, "Water structure of a hydrophobic protein at
atomic resolution: Pentagon rings of water molecules in crystals of crambin",
*Proceedings of the National Academy of Sciences USA* 81 (1984) 6014-6018,
DOI `10.1073/pnas.81.19.6014`.

## `1crn_protein.cif` (mmCIF with `_struct_conn` disulfides)

- **Source URL:** <https://files.rcsb.org/download/1CRN.cif>
- **Retrieved:** 2026-12-25
- **Source SHA-256:**
  `23787562c427d7c1abe5420e86d5f1d0a6c7007dec1e8ce85645a6d69c32e8ba`
- **Fixture SHA-256:**
  `6615f5696b5e46c80e15e90646cac18ab8f229f8fb537a25e98d320761bba25e`
- **Conversion:** Full RCSB mmCIF retained verbatim with trailing blank line
  padding trimmed (67,302 bytes). All mmCIF categories, including the three
  `_struct_conn` disulfide records (`disulf1` CYS 3-CYS 40, `disulf2`
  CYS 4-CYS 32, `disulf3` CYS 16-CYS 26), are preserved. The bounded strict
  receptor parser rejects `_struct_conn`; the production Docker E2E scenario
  exercises deterministic RCSB cleaning (`clean_rcsb_receptor=True` /
  `receptor_cleaning="rcsb_opt_in"`, connectivity
  `record_unrepresented`, altloc `highest_occupancy`).

## `1crn_ssbond.pdb` (PDB with `SSBOND`/`CONECT` connectivity records)

- **Source URL:** <https://files.rcsb.org/download/1CRN.pdb>
- **Retrieved:** 2026-12-25
- **Source SHA-256:**
  `42199a30a0701864a2a5cc76cd7f35cc544cd0e65fbcf63e03c166543249b811`
- **Fixture SHA-256:**
  `70d220e4a130cf78e31aca7007324fd5917e2a2b7136bf7b8b15f360e1c95fd3`
- **Conversion:** Coordinate/connectivity-only derivative (26,439 bytes)
  retaining the original `ATOM  `, `TER   `, `END`, `HELIX`, `SHEET`,
  `SSBOND`, and `CONECT` records (trailing blank padding trimmed). Header,
  remarks, `CRYST1` (non-orthorhombic cell unsupported by the bounded strict
  PDB parser), `ORIGX*`, `SCALE*`, and master records were removed. All 327
  atoms / 46 residues, all three `SSBOND` disulfide records, and all six
  `CONECT` disulfide-bond records are preserved. Strict parsing fails closed
  on the connectivity records; deterministic RCSB cleaning
  (`clean_rcsb_receptor=True`) succeeds with
  `receptor_connectivity_policy="record_unrepresented"`.
