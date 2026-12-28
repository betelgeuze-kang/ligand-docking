# G4 Source Whitelist Change Proposal (not applied)

Status: **PROPOSAL ONLY / BLOCKED WITHOUT OWNER APPROVAL**

The frozen G4 contract allows only `BindingDB_direct` (CC BY 4.0) and `RCSB_PDB` (CC0 1.0).
This Stage 2.5.2 W1 audit reconfirms that within that whitelist there is no path to 200/200;
the strongest recovered result is 2 new clean BindingDB Ki groups (0 formal independent_eval
increment under the frozen split; best-case upper bound 4/200 Ki, 0/200 Kd).

## Requested decision (future, not executed here)

1. **ChEMBL (CC BY-SA 3.0)**: technically 406 strict quantitative Kd records → 37 valid 3D records
   → 18 unique groups → 15 kept → **0 clean** (all binding-site identity >= 0.40). Even if the
   license restriction were waived, ChEMBL adds zero G4 eligible groups on the current audit.
2. **PubChem / PDSP**: licenses/terms are not in the whitelist; not acquired for G4 evaluation here.
3. **BioLiP / BioLiP2 / HiQBind / PDBbind**: upstream non-commercial restrictions; fail-closed.

## Recommendation

Do **not** promote ChEMBL or any outside-whitelist source into G4 Tier-A. Keeping the whitelist
unchanged leaves G4 BLOCKED at Ki 2/200, Kd 0/200 (best-case 4/200 if the two new clean BindingDB
groups were reassigned to independent_eval). A license/contract amendment would be a separate
owner decision and still would not by itself satisfy the data-volume criteria.
