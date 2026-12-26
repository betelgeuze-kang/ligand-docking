# Third-Party Data and Tool Licenses (Step 11 Stage 1)

> **Claim boundary:** this document records license/provenance boundaries only;
> all claim flags remain `False` (`claim_safe=False`, `calibrated=False`,
> `scientifically_validated=False`, `scientific_validity_green=False`,
> `product_qualified=False`). It is not legal advice. Commercial-clean
> qualification is limited to the explicit whitelist below; any unlisted or
> ambiguous source fails closed.

## 1. Whitelisted commercial-clean sources

### BindingDB direct-curated articles — CC BY 4.0

- **Source / attribution:** BindingDB (The Binding Database), direct-curated
  articles. Please cite BindingDB and the original source articles according
  to BindingDB's attribution guidance:
  - BindingDB: https://www.bindingdb.org/
  - License: Creative Commons Attribution 4.0 International (CC BY 4.0),
    https://creativecommons.org/licenses/by/4.0/
- **Commercial use:** permitted with attribution (`commercial_use=true`,
  `attribution_required=true`).
- **Exact boundary:** only rows whose curation data source is **BindingDB
  direct-curated** (`Curation/DataSource == "Data from BindingDB"` /
  canonical source `BindingDB_direct`) are eligible. **ChEMBL-imported rows
  inside BindingDB are excluded and quarantined** from the G4 pool; they
  must never be pooled with direct-curated rows or treated as CC BY 4.0.
- **Governance enforcement:**
  `benchmarks/docking_search_v2/step11_data_governance.py::validate_source_license`
  whitelists only `BindingDB_direct`/`BindingDB` (direct) and rejects
  ChEMBL/ChEMBL-imported rows. `validate_kd_ki_separation` keeps Kd and Ki
  strictly separated and rejects IC50/EC50/unknown assays; Tier-B
  relaxed-condition rows remain diagnostic-only and are never promoted to
  Tier-A G4 PASS without separate owner approval.

### RCSB PDB structures — CC0 1.0

- **Source / attribution:** RCSB Protein Data Bank (https://www.rcsb.org/).
- **License:** CC0 1.0 Universal Public Domain Dedication,
  https://creativecommons.org/publicdomain/zero/1.0/
- **Commercial use:** permitted (`commercial_use=true`); attribution is not
  legally required under CC0 1.0 (courtesy citation of RCSB PDB and the
  original PDB entries is good practice).
- **Exact boundary:** structures downloaded from RCSB PDB (including RCSB
  PDB CC0 Sealed-R5 Lock-1 candidate structures and crystal coordinates used
  for external PoseBusters 0.3.1 crystal self-check only) are allowed.
  Sealed-R5 may be touched only for manifest/lock metadata and crystal
  self-check; **zero docking, rescoring, model inference, or RMSD evaluation
  runs on Sealed-R5** are permitted in Stage 1.

## 2. External standalone tool (not redistributed)

### MMseqs2 15-6f452 — GPL-3.0 (standalone CLI, offline clustering only)

- **Tool:** MMseqs2 release `15-6f452`
  (https://github.com/soedinglab/MMseqs2/releases/tag/15-6f452).
- **License:** GNU General Public License v3.0 (GPL-3.0).
- **Usage boundary:** installed outside the repository under
  `/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/` (binary
  `mmseqs/bin/mmseqs`, pinned by binary SHA-256 in
  `/tmp/step11_stage1/mmseqs_ready.json` and verified by
  `verify_mmseqs2_attestation`). It is invoked as a standalone subprocess
  CLI for offline sequence clustering/leakage checks (full-chain and
  binding-site thresholds per the frozen G4/G6 contract) only.
- **No linking / no redistribution:** MMseqs2 is **not** imported, linked,
  embedded, or distributed; it is not distributed in the Betelgeuze runtime, Python package,
  product image (`Dockerfile.product`), or ROCm image (`Dockerfile.rocm`).
  Its GPL-3.0 obligations do not extend to the product runtime; any future
  redistribution of MMseqs2 binaries must be reviewed separately.
- **No raw data in git:** MMseqs2 binaries, archives, clustering databases,
  and raw datasets remain outside git under
  `/home/betelgeuze/.betelgeuze/` and `/tmp/step11_stage1/`; only small
  text evidence/attestation hashes are committed.

## 3. Explicit quarantine table

The following sources are **rejected fail-closed** for G4 commercial-clean
use and must not enter the Tier-A Strict dataset, Tier-B promotion, or any
commercial product/runtime artifact:

| Source | License / restriction | Status | Handling |
| --- | --- | --- | --- |
| ChEMBL | CC BY-SA 3.0 (share-alike) | **QUARANTINED / REJECTED** | Excluded, including ChEMBL-imported rows inside BindingDB; share-alike cannot be mixed into commercial-clean whitelist |
| HiQBind | BioLiP non-commercial (NC) upstream | **QUARANTINED / REJECTED** | No commercial-clean G4 qualification |
| PDBbind v2020 | Non-commercial (NC) | **QUARANTINED / REJECTED** | Public benchmark/regression reporting only under existing boundaries; no commercial-clean G4 pool |
| BioLiP / BioLiP2 | Non-commercial (NC) | **QUARANTINED / REJECTED** | Excluded from commercial-clean G4 pool |
| PubChem | Rejected / not on explicit whitelist | **QUARANTINED / REJECTED** | Unknown/unlisted license terms; fail-closed |
| PDSP | Rejected / not on explicit whitelist | **QUARANTINED / REJECTED** | Unknown/unlisted license terms; fail-closed |
| blank / unknown | Not whitelisted | **QUARANTINED / REJECTED** | Missing/ambiguous source fails closed |
| `-e_v040` / docking-energy surrogate labels | Prohibited surrogate affinity fallback | **PROHIBITED** | Never allowed as G4 affinity labels; fail-closed by `validate_no_surrogate_affinity` |

## 4. Fail-closed operational summary

- `validate_source_license`: only `BindingDB_direct`/`BindingDB` (direct
  BindingDB-curated rows) and `RCSB_PDB`/`RCSB_PDB_CC0` are allowed;
  all quarantined/unknown/blank sources raise structured errors
  (`license_sharealike_or_noncommercial`, `license_not_whitelisted`).
- `validate_kd_ki_separation`: Kd and Ki are never pooled in one dataset or
  aggregate; IC50/EC50/unknown assays fail closed.
- `validate_no_surrogate_affinity`: `-e_v040`, `e_v040`, docking-energy, or
  surrogate affinity labels/fields fail closed.
- `verify_mmseqs2_attestation`: receipt schema, binary existence, binary
  SHA-256, and version `15-6f452` are verified fail-closed.
- `verify_sealed_r5_vault_lock1` / `detect_vault_tampering`: Sealed-R5 Lock-1
  requires `LOCK1_UNTOUCHED`, zero docking/model/RMSD runs, matching SHA-256
  digests, non-writable files (`mode & 0o222 == 0`), and no extra/missing/
  tampered files; any mismatch fails closed.
