# R7 SF-1C Data Contract — Wave 16 Report (Agent A)

Schema: `r7-wave16-agent-a-data-contract-audit-report/1.0.0` (version 1). Mode: `read_only_audit_with_synthetic_checks`.

## 1. Executive summary

Wave 16 re-audits the 15 SF-1B→SF-1C data-contract findings carried into Wave 16: five Wave 14 resolutions are preserved, nine blockers and one gap remain, and Wave 16 closes or partially closes **zero** findings. No product values, pocket/scorer/charge/scientific authority, or scientific validation are invented.

| Metric | Before Wave 16 | After Wave 16 | Delta |
| --- | ---: | ---: | ---: |
| Recorded findings | 15 | 15 | 0 |
| Resolved (Wave 14 preserved) | 5 | 5 | 0 |
| Remaining blockers | 9 | 9 | 0 |
| Remaining gaps | 1 | 1 | 0 |
| Materialized product values | 0 | 0 | 0 |
| Scientifically validated rows | 0 | 0 | 0 |
| Provenance matrix rows | 116 | 116 | 0 |
| Request-blocker rows | 16 | 16 | 0 |

New closures in Wave 16: `[]`. Partial closures: `[]`. Product value materialized rows: 0. Scientifically validated rows: 0. Matrix consistent: `True`.

Wave16 closes zero of the remaining ten findings (nine blockers and one gap) and partially closes zero. The five Wave14 resolved findings are preserved. No scientific authority, pocket, scorer, charge, or product value is invented.

## 2. Scope, no-execution, and method

No real scoring, CASF, docking, native extension, or molecular computation was run. Agent A only read stored files, computed SHA-256 digests, re-ran the read-only Wave 15 audit in memory, and ran synthetic unit tests. worker_calls=0; scorer_calls=0; evaluator_calls=0 in this work.

- stored JSON/TSV/Markdown file reads under r7-evidence
- SHA-256 file hashing and manifest verification
- read-only Wave15 audit regeneration in memory (no writes)
- source-text inspection for bridge constants/charge/pocket/authority paths
- synthetic unit tests in tests/unit/test_r7_wave16_data_contract.py

The audit tool is `tools/r7/audit_sf1b_sf1c_data_contract_wave16.py`. Its report is `r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json`; the 116-row field provenance matrix is `provenance-matrix.tsv`; the 15-row status table is `finding-status.tsv`; the 16-row request-blocker table is `request-blocker-status.tsv`.

## 3. Evidence integrity, hashes, and declared drift

Wave 14 evidence hashes: README `f16886db996b386063e971dc64b44d10eca676fddf3ce7d2ca0ce16134d5689e`, audit report `50c8043bf8f7fb1a1274c5092e2f7e0d9da5d4d8dc529d724a33f41702209f9d`, FILE-SHA `8807dcb2ed809e50b4dfb270be330073b926c95a57248f26c2b51dc4014cadbc`; all match. Wave 15 evidence hashes: README `efba4054f0a650fb165091ea7a5f2c981bccc333482e0a2875465171ddabd5d7`, audit report `7bc10a9132ef492da83a1adc9d61b77879e8ccfebcc6cd1a90dfa3eafa140423`, provenance matrix `b2c9feb8a3672f714a290cf670a94785d01543ce9a93e7b1dd412717bbba91bf`, FILE-SHA `3803d2a286016b47403ee07d34f0a1d7a2cbd8d2db34a2ba8efb1e7d305f1698`; all match. The Wave 15 manifest has 6 entries and is hash-consistent with its expected entries; the committed Wave 15 report was not modified.

Wave 16 baseline manifest: `r7-evidence/r7-wave16-baseline/FILE-SHA.tsv` (SHA-256 `cd90d7d751acd319b1f8296e6aa03c6378c0bf9c73661edab673fedb8768b7e6`, 490 entries), unchanged. Wave 15 committed report SHA-256: `7bc10a9132ef492da83a1adc9d61b77879e8ccfebcc6cd1a90dfa3eafa140423`. Wave 15 evidence manifest SHA-256: `3803d2a286016b47403ee07d34f0a1d7a2cbd8d2db34a2ba8efb1e7d305f1698`.

### Declared drift (exactly four paths)

MAIN confirmed the allowed Wave 16 drift set. Any fifth path fails the audit. Wave 15 report/evidence and the Wave 16 baseline manifest are unchanged.

| Path | Wave 15 pin | Current Wave 16 SHA-256 | Changed | Owner | Reason |
| --- | --- | --- | --- | --- | --- |
| `betelgeuze_engine_v2/docking/external_real_scorer_entry.py` | `dfa8661956ddde6b59a278e484216f6cdbbfe744fc3d54946efe0f5f1000ad3a` | `55bb11cd94bc6104592882aab9671c712dc31b00bdc4f448d1aac3d159d821d1` | True | MAIN | Wave16 P0-2/P0-3 execution-entry lane |
| `betelgeuze_engine_v2/docking/external_scoring_runner.py` | `49f48bfea6ef176a868290aa546a0820fba9d7b20f36d5f21aabadc5016517a0` | `3ae917e8fc42f72c5c4643c328fa2c7b322bb1260a5d5efe57be02b6a6632ee5` | True | Agent B | Wave16 P0-1 execution-runner lane |
| `tests/unit/test_r7_wave15_execution_controls.py` | `a48070ec0e29a6325b65fff9f0184cff0c702f5303afb61d94015b1f377165cd` | `179a5c2c6fe46b8498861e356c50bfd87ed766b29300ff0ea9667df813928cfd` | True | MAIN | Wave16 declared drift for the execution-controls test (MAIN-confirmed) |
| `tests/unit/test_r7_wave15_data_contract.py` | `dc3102a7fed4311fd5c0cc24688547c60914e706213744480d8de56f8d0a57de` | `24b83b3e4024e92907e2760bce9e123927d7d340712b6767f30bb174a5bd5be4` | True | MAIN | explicit Wave16 declared-drift allowance (MAIN-owned edit) |

Additional drift paths: `[]`. Observed drift paths: `['betelgeuze_engine_v2/docking/external_real_scorer_entry.py', 'betelgeuze_engine_v2/docking/external_scoring_runner.py', 'tests/unit/test_r7_wave15_execution_controls.py', 'tests/unit/test_r7_wave15_data_contract.py']`. Key contract source drift: `[]`. Drift check passed: `True`.

### Current source hashes

| Path | SHA-256 |
| --- | --- |
| `betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py` | `417f6a25cb168e11a979bbc6645a274e1bc7e292cd854a53b9efa0fb06b76ff5` |
| `betelgeuze_engine_v2/docking/external_scoring_context.py` | `cfc3c52c3df38a85912748bec53991143edf4d16597cdf8687d672c7b56c665d` |
| `betelgeuze_engine_v2/docking/external_pose_adapter.py` | `e3b3c3e7efa762e1409855da43331996c2edef9a7bcdba330fdec61795cd6379` |
| `betelgeuze_engine_v2/docking/external_real_scorer_inputs.py` | `d628a0a9078c9ff29c0f823539765d6abbdb6fa4041fa320f6e26a0e4c77e254` |
| `betelgeuze_engine_v2/docking/external_real_scorer_worker.py` | `247c076f4359cdd7b3837d5bed031d2a99a0e5e319c38d4270b78019c4a75779` |
| `betelgeuze_engine_v2/docking/proposals.py` | `e868c6e2c3db7affc7e854d441edbc2a31c3a14641078d84dde66d64474ec5c4` |
| `betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py` | `d9c7febb240353be6ad5e369ac7008ee5b41049e038c01a1d020a6242575a79f` |
| `betelgeuze_engine_v2/docking/r7_sf1b_prepared_run.py` | `4e57d704a37f9352cdb7422e7920bcb501e751a09e24ab7b75c0193174814bf8` |
| `docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md` | `490580b2947fd593430feed8c1f7364a7bd13ce7ce51cfa68b8d75af6ee5b778` |
| `tests/unit/test_r7_sf1b_sf1c_product_bridge.py` | `c7c6f268a8bf9e49ced56d864860888bb37f14cb4d1cb6ad3608b0ad46188b37` |
| `tools/r7/audit_sf1b_sf1c_data_contract.py` | `f05302b83ed537242e84d7c033fe34c72682b1c9de2ea2c4303d2c7bc75facf1` |
| `tools/r7/audit_sf1b_sf1c_data_contract_wave15.py` | `8b144dd2dbab2a0d729d753e6f72499ccbed9f63681458ca18a72051f369f2b3` |
| `betelgeuze_engine_v2/docking/external_scorer_connector.py` | `18ec2e733a850ccabee9d9e326040dc5e58615b73e672781d02f2fd8b919c1c8` |
| `betelgeuze_engine_v2/docking/external_real_scorer_entry.py` | `55bb11cd94bc6104592882aab9671c712dc31b00bdc4f448d1aac3d159d821d1` |
| `betelgeuze_engine_v2/docking/external_scoring_runner.py` | `3ae917e8fc42f72c5c4643c328fa2c7b322bb1260a5d5efe57be02b6a6632ee5` |
| `betelgeuze_engine_v2/docking/external_real_scorer_adapter.py` | `9c9fa62cd0dcae113a3a4ef7c4fff717c2943ef7072ba1d82d1013d94dfb98e9` |
| `tests/unit/test_r7_wave15_execution_controls.py` | `179a5c2c6fe46b8498861e356c50bfd87ed766b29300ff0ea9667df813928cfd` |
| `tests/unit/test_r7_wave15_independent_qa.py` | `9a5faaf54149b717a5852798d82dc0fca0439cd3d6c9a6476430e1dc827e5a55` |
| `tests/unit/test_r7_wave15_data_contract.py` | `24b83b3e4024e92907e2760bce9e123927d7d340712b6767f30bb174a5bd5be4` |
| `tools/r7/audit_sf1b_sf1c_data_contract_wave16.py` | `e01791c3d77069d6a9947c27c55c02dede2d951ee2520125bd7256be0f12c22b` |
| `tests/unit/test_r7_wave16_data_contract.py` | `be45536a2f6dc68f280c00357994fdbc88c362096c2f2506c5e882c76d5ddd0c` |

The full evidence/report/test hashes are in `r7-evidence/r7-wave16-agent-a-data-contract/FILE-SHA.tsv` (which excludes itself).

## 4. Stored input facts

- **SF-1A run:** `r7-evidence/r7-sf1a-1gpk-001/sf1a-run`; candidates `1gpk_159, 1gpk_182, 1gpk_194, 1gpk_231`; result `COMPLETED` with 4 rows; candidate arrays present for all four candidates.
  - `1gpk_159`: 37 atoms, 39 bonds, 19 explicit H, 18 heavy atoms; charge model `formal-charge/1.0.0`; charge policy `r7-sf1a-formal-charge-only/1.0.0`; 37 formal charges; partial-charge/Gasteiger text hits none.
  - `1gpk_182`: 37 atoms, 39 bonds, 19 explicit H, 18 heavy atoms; charge model `formal-charge/1.0.0`; charge policy `r7-sf1a-formal-charge-only/1.0.0`; 37 formal charges; partial-charge/Gasteiger text hits none.
  - `1gpk_194`: 37 atoms, 39 bonds, 19 explicit H, 18 heavy atoms; charge model `formal-charge/1.0.0`; charge policy `r7-sf1a-formal-charge-only/1.0.0`; 37 formal charges; partial-charge/Gasteiger text hits none.
  - `1gpk_231`: 37 atoms, 39 bonds, 19 explicit H, 18 heavy atoms; charge model `formal-charge/1.0.0`; charge policy `r7-sf1a-formal-charge-only/1.0.0`; 37 formal charges; partial-charge/Gasteiger text hits none.
- **SF-1B reentry:** `r7-evidence/r7-sf1b-1gpk-001/reentry.json` (SHA-256 `ea5ffcbbfd80d858d0208006751f871911210dbd38e0953ca70d12ff11aec70d`, contract `r7-sf1b-reentry/1.0.0`); context has exactly 14 keys and no product-context key; 4 proposal identities; worker dry-run receipt has keys `candidate_ids, contract, evaluator_calls, request_sha256, scorer_called, serialized_bytes`, no request body, 0 evaluator calls, `scorer_called=False`.
- **Receptor reference:** `r7-evidence/r7-sf1a-1gpk-001/sf1a-run/receptor_reference.json` has 4162 pocket atom indices and `pocket_definition_sha256=5c7a5ed3ebf4fd07de889de13da84fab7890391ed8d3970ab369d3f0141bb7cf`, but pocket geometry present is `False`; no center/radius or authority pin.
- **Reference record:** `r7-evidence/r7-sf1a-1gpk-001/sf1a-run/reference/record.json` has 18 atoms and no product reference fields; SF-1A contains no partial-charge values (`True`). No stored product objects are present in SF-1A/SF-1B (`True`).
- **Bridge source:** `betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py` SHA-256 `417f6a25cb168e11a979bbc6645a274e1bc7e292cd854a53b9efa0fb06b76ff5`; Gasteiger function at line 206, RDKit compute at line 215 with 12 iterations and `throwOnParamFailure=True`; charge model template `rdkit-gasteiger-v1-iterations-12/rdkit-{rdkit_version}`; ChargeModelEvidence at line 544; product topology class `ExternalLigandTopology`; `_validate_pocket` at line 792 requires known-pocket scope and frame/source-artifact pin; `ProductBridgeAuthority` at line 495 requires caller-supplied fields.
- **Authority scan:** 210 stored JSON files scanned, 0 parse errors, product-object hits `[]`, authority-document hits `[]`; no stored product object or authority document exists.

## 5. Per-finding status and evidence

Severity and status: 11 historical blockers + 4 historical gaps; 5 resolved items are preserved, 9 blockers and 1 gap remain open. `authority_required` marks findings requiring caller or scientific authority; every open finding also requires real stored product materialization.

| Finding | Severity | Wave 14 status | Wave 16 status | Authority required | Matrix rows |
| --- | --- | --- | --- | --- | ---: |
| `CTX-SCHEMA-001` | BLOCKER | IMPLEMENTED_IN_BRIDGE_SOURCE_NOT_MATERIALIZED | OPEN_IN_WAVE16_UNCHANGED | True | 16 |
| `PROPOSAL-IDENTITY-001` | BLOCKER | IMPLEMENTED_IN_BRIDGE_SOURCE_NOT_MATERIALIZED | OPEN_IN_WAVE16_UNCHANGED | False | 15 |
| `LIGAND-TOPOLOGY-001` | BLOCKER | IMPLEMENTED_IN_BRIDGE_SOURCE_NOT_MATERIALIZED | OPEN_IN_WAVE16_UNCHANGED | False | 7 |
| `LIGAND-CHARGE-001` | BLOCKER | IMPLEMENTED_IN_BRIDGE_SOURCE_NOT_MATERIALIZED | OPEN_IN_WAVE16_UNCHANGED | True | 11 |
| `LIGAND-REFERENCE-001` | BLOCKER | IMPLEMENTED_IN_BRIDGE_SOURCE_NOT_MATERIALIZED | OPEN_IN_WAVE16_UNCHANGED | False | 7 |
| `CANDIDATE-POSE-001` | BLOCKER | IMPLEMENTED_IN_BRIDGE_SOURCE_NOT_MATERIALIZED | OPEN_IN_WAVE16_UNCHANGED | False | 14 |
| `CANDIDATE-INGESTION-001` | BLOCKER | IMPLEMENTED_IN_BRIDGE_SOURCE_NOT_MATERIALIZED | OPEN_IN_WAVE16_UNCHANGED | True | 28 |
| `SCORER-IDENTITY-001` | BLOCKER | REMAINING_REQUIRES_CALLER_AUTHORITY | OPEN_IN_WAVE16_UNCHANGED | True | 16 |
| `WORKER-REQUEST-001` | BLOCKER | IMPLEMENTED_IN_BRIDGE_SOURCE_NOT_MATERIALIZED | OPEN_IN_WAVE16_UNCHANGED | True | 11 |
| `PRODUCT-INTEGRATION-001` | GAP | REMAINING | OPEN_IN_WAVE16_UNCHANGED | True | 2 |
| `CONTRACT-CONFLICT-001` | BLOCKER | RESOLVED_FOR_DEVELOPMENT_BRIDGE_ONLY | RESOLVED_IN_WAVE14_PRESERVED | False | 0 |
| `PRODUCT-WORKER-BUG-001` | BLOCKER | RESOLVED_BY_SOURCE_FIX | RESOLVED_IN_WAVE14_PRESERVED | False | 0 |
| `DOC-CONTRACT-001` | GAP | RESOLVED_WRITTEN_CONTRACT_EXISTS | RESOLVED_IN_WAVE14_PRESERVED | False | 0 |
| `RECEPTOR-DIGEST-001` | GAP | RESOLVED_BY_STORED_MAPPING_AND_SOURCE | RESOLVED_IN_WAVE14_PRESERVED | False | 0 |
| `CANDIDATE-SCOPE-001` | GAP | RESOLVED_BY_STORED_DATA_AND_BRIDGE_CHECK | RESOLVED_IN_WAVE14_PRESERVED | False | 0 |

### CTX-SCHEMA-001 (BLOCKER, Wave 16: OPEN_IN_WAVE16_UNCHANGED)

- **Input source:** r7-evidence/r7-sf1b-1gpk-001/reentry.json#/context (14 SF1B provenance keys, contract r7-sf1b-prepared-context/1.1.0); r7-evidence/r7-sf1a-1gpk-001/sf1a-run/ligands/*/{record.json,topology.json}; r7-evidence/r7-sf1a-1gpk-001/sf1a-run/receptor_reference.json; betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py
- **Required field:** product ExternalScoringContext (schema_id, target_id, receptor_system_sha256, receptor_atom_count, ligand_topology, ligand_partial_charges_sha256, charge_model, reference, pocket_definition_sha256, scorer_id, scorer_version, scorer_config_sha256, problem_fingerprint_sha256, search_space_fingerprint_sha256, contract) and TargetContextInputs; SF1B context is provenance only
- **Identity transformation:** Bridge-constructed only: map product receptor_system_sha256 from SF1B context.receptor_identity_sha256 (canonical_system(receptor)); build ligand topology/charges and reference binding from loaded SF1A records; take scorer identity from the caller pin; add the product schema_id/contract constants. The 14 stored SF1B context keys are not a product context.
- **Missing/unverified:** No stored product ExternalScoringContext. Stored reentry context has exactly 14 SF1B keys and no product schema_id, ligand_topology object, reference object, charge_model, scorer fields, or product problem/search fingerprints. Wave15 bridge coverage is synthetic only; no real product object exists.
- **Closure gate:** An authorized SF1C bridge run must materialize and store the complete product ExternalScoringContext (and TargetContextInputs) for pinned SF1A/SF1B inputs with caller-supplied scorer authority. Synthetic bridge tests alone do not close this blocker.
- **Wave 14/15 evidence:** Stored context keys=['artifact_sha256', 'bound_set_digest_sha256', 'candidate_bindings', 'common_target_sha256', 'contract', 'ligand_system_sha256', 'pocket_definition_sha256', 'receptor_coordinates_sha256', 'receptor_identity_sha256', 'receptor_system_sha256', 'reference_coordinates_sha256', 'reference_identity_sha256', 'reference_sha256', 'target_id']; product dataclass fields are not all present.
- **Wave 16 evidence:** r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json source_drift, stored_evidence_recheck, authority_scan, bridge_source_audit, and provenance matrix; Wave15 evidence and current source hashes verified read-only.
- **Partial closure:** none; audited missing field and bridge requirement only; **resolved:** False; **resolved in Wave 16:** False; **source change required:** False; **product value materialized:** False; **scientifically validated:** False.

### PROPOSAL-IDENTITY-001 (BLOCKER, Wave 16: OPEN_IN_WAVE16_UNCHANGED)

- **Input source:** r7-evidence/r7-sf1b-1gpk-001/reentry.json#/proposal_identities (4 [candidate_id, sha256] pairs, contract r7-sf1b-candidate-proposal-binding/1.0.0) and #/worker_dry_run; r7-evidence/r7-sf1a-1gpk-001/sf1a-run/candidate_arrays/*.json
- **Required field:** product proposal fingerprint/object (schema_id betelgeuze.engine_v2_docking_proposal/2.1.0) and ExternalProposal; SF1B proposal identities are provenance only
- **Identity transformation:** The bridge consumes SF1B identities as provenance-only and recomputes product proposal fingerprints from SF1A prepared coordinates through the product proposal path; an SF1B hash is never copied as a product fingerprint. A synthetic test asserts the identities differ.
- **Missing/unverified:** Stored reentry has only 4 SF1B candidate_id/sha256 pairs. There is no product proposal object, no product proposal fingerprint, and no stored product identity transformation for these inputs; bridge coverage is synthetic only.
- **Closure gate:** Store product proposals/fingerprints derived from pinned SF1A candidates with the authorized bridge run, and demonstrate identity inequality against SF1B identities. Synthetic-only inequality does not close.
- **Wave 14/15 evidence:** Stored proposal identities use SF1B r7-sf1b-candidate-proposal-binding/1.0.0; zero product DockingProposal fingerprint values are stored.
- **Wave 16 evidence:** r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json source_drift, stored_evidence_recheck, authority_scan, bridge_source_audit, and provenance matrix; Wave15 evidence and current source hashes verified read-only.
- **Partial closure:** none; audited missing product proposal objects only; **resolved:** False; **resolved in Wave 16:** False; **source change required:** False; **product value materialized:** False; **scientifically validated:** False.

### LIGAND-TOPOLOGY-001 (BLOCKER, Wave 16: OPEN_IN_WAVE16_UNCHANGED)

- **Input source:** r7-evidence/r7-sf1a-1gpk-001/sf1a-run/ligands/1gpk_{159,182,194,231}/{record.json,topology.json}; each record atom_count=37, bond_count=39; bridge ExternalLigandTopology construction
- **Required field:** product ExternalLigandTopology (schema_id, elements, bonds, formal_charges, system_sha256) and AllAtomSystem topology body
- **Identity transformation:** Bridge converts SF1A ligand records to all-atom systems, verifies formal charges/atom order against the SF1A records, and builds ExternalLigandTopology from the charged representative system; elements are uppercased and bonds are integer endpoint pairs. The resulting topology is not persisted.
- **Missing/unverified:** Stored SF1A artifacts contain molecule records, topology graphs (37 atoms, 39 bonds) and formal-charge digests, but no product ExternalLigandTopology object. No partial charges are stored in SF1A. The bridge topology builder has only synthetic test coverage in stored evidence.
- **Closure gate:** Materialize and store the product ExternalLigandTopology object from a pinned SF1A load under the authorized SF1C run; verify shared topology scope. Source implementation alone does not close.
- **Wave 14/15 evidence:** No product ligand_topology object (elements/bonds/formal_charges) is present in stored reentry or SF1A.
- **Wave 16 evidence:** r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json source_drift, stored_evidence_recheck, authority_scan, bridge_source_audit, and provenance matrix; Wave15 evidence and current source hashes verified read-only.
- **Partial closure:** none; audited stored molecule inputs only; **resolved:** False; **resolved in Wave 16:** False; **source change required:** False; **product value materialized:** False; **scientifically validated:** False.

### LIGAND-CHARGE-001 (BLOCKER, Wave 16: OPEN_IN_WAVE16_UNCHANGED)

- **Input source:** r7-evidence/r7-sf1a-1gpk-001/sf1a-run/ligands/*/record.json source_record.charge_model='formal-charge/1.0.0', charge_policy='r7-sf1a-formal-charge-only/1.0.0', formal_charges[37]; bridge _gasteiger_partial_charges/_charge_model_name/_build_ligand_systems
- **Required field:** product ligand_partial_charges_sha256 and charge_model, plus ChargeModelEvidence (charge_model, rdkit_version, digest_schema_id, partial_charges_sha256, total_charge_e, atom_count, scientifically_validated, claim_safe, limitation)
- **Identity transformation:** Bridge computes RDKit Gasteiger partial charges from each loaded SF1A molecule (ComputeGasteigerCharges(copy, 12, throwOnParamFailure=True)), names the model rdkit-gasteiger-v1-iterations-12/rdkit-{rdkit_version}, and hashes elements/formal charges/partial-charge hex/atom order into the r7-sf1c-partial-charge-digest/1.0.0 payload. ChargeModelEvidence defaults scientifically_validated=False and claim_safe=False.
- **Missing/unverified:** No stored partial charges, charge_model, RDKit version, or ChargeModelEvidence in SF1A/SF1B. SF1A stores only formal-charge/1.0.0. The Gasteiger values are a bridge computation, not a stored scientific authority; the source explicitly marks them not scientifically validated.
- **Closure gate:** A real authorized run must store the RDKit/Gasteiger evidence and product partial-charge digest with caller/scorer acceptance of the charge model. Wave 16 must not invent values or claim scientific authority; synthetic Gasteiger checks do not close.
- **Wave 14/15 evidence:** Stored candidates use only formal-charge/1.0.0; candidate_count=4. No partial charges or charge_model are stored.
- **Wave 16 evidence:** r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json source_drift, stored_evidence_recheck, authority_scan, bridge_source_audit, and provenance matrix; Wave15 evidence and current source hashes verified read-only.
- **Partial closure:** none; charge model and scientific validation remain caller-owned; **resolved:** False; **resolved in Wave 16:** False; **source change required:** False; **product value materialized:** False; **scientifically validated:** False.

### LIGAND-REFERENCE-001 (BLOCKER, Wave 16: OPEN_IN_WAVE16_UNCHANGED)

- **Input source:** r7-evidence/r7-sf1a-1gpk-001/sf1a-run/receptor_reference.json (reference_atom_count=18, reference_mapping_sha256=5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645); reference/record.json; receptor/record.json; reentry context reference hashes
- **Required field:** product ExternalReferenceBinding (schema_id, reference_ligand_sha256, reference_residue_sha256, mapping_sha256, coordinate_frame_id) and reference fingerprint
- **Identity transformation:** Bridge derives the product reference binding from loaded SF1A reference/receptor records using its own reference scheme (reference ligand/residue digests, R7-1B mapping, frame), and carries its fingerprint into the product context. It does not treat an SF1B reference hash as a product ExternalReferenceBinding.
- **Missing/unverified:** No stored product ExternalReferenceBinding object or product reference fingerprint. SF1A has reference coordinates/atom order/mapping evidence only; SF1B has reference coordinate/identity/hash provenance values.
- **Closure gate:** Store the product ExternalReferenceBinding from a pinned authorized bridge run and bind its fingerprint into the product context. Synthetic bridge checks do not close.
- **Wave 14/15 evidence:** SF1B reference_sha256/reference_identity_sha256/...reference_mapping_sha256 are not a product ExternalReferenceBinding object.
- **Wave 16 evidence:** r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json source_drift, stored_evidence_recheck, authority_scan, bridge_source_audit, and provenance matrix; Wave15 evidence and current source hashes verified read-only.
- **Partial closure:** none; audited missing product reference object only; **resolved:** False; **resolved in Wave 16:** False; **source change required:** False; **product value materialized:** False; **scientifically validated:** False.

### CANDIDATE-POSE-001 (BLOCKER, Wave 16: OPEN_IN_WAVE16_UNCHANGED)

- **Input source:** r7-evidence/r7-sf1a-1gpk-001/sf1a-run/candidate_arrays/1gpk_{159,182,194,231}.json (prepared_coordinates[37], prepared_atom_order[37]); result.json candidate rows; bridge pose adapter
- **Required field:** product ExternalPoseInput/ExternalProposal objects (schema_id, target_id, candidate_id, source_kind, coordinates, elements, topology_sha256, partial_charges_sha256, reference_sha256, context fingerprint, frame, units, atom mapping, proposal index/fingerprint)
- **Identity transformation:** The bridge adapts SF1A preparared candidate coordinate/atom-order arrays into product pose inputs and proposals, using the product context binding and product proposal builder. The stored SF1A arrays remain SF1A inputs, not product pose/proposal objects.
- **Missing/unverified:** SF1A stores prepared coordinates and atom order only; SF1B reentry has no product pose input or proposal object. No stored file materializes the product transport/identity fields for a candidate.
- **Closure gate:** Run the authorized bridge over the pinned SF1A candidates and store the product ExternalPoseInput/ExternalProposal objects or their complete product identity records. Synthetic adapter tests do not close.
- **Wave 14/15 evidence:** SF1A contains prepared coordinates and atom order only; stored SF1B reentry contains no product pose/proposal objects.
- **Wave 16 evidence:** r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json source_drift, stored_evidence_recheck, authority_scan, bridge_source_audit, and provenance matrix; Wave15 evidence and current source hashes verified read-only.
- **Partial closure:** none; audited SF1A candidate arrays only; **resolved:** False; **resolved in Wave 16:** False; **source change required:** False; **product value materialized:** False; **scientifically validated:** False.

### CANDIDATE-INGESTION-001 (BLOCKER, Wave 16: OPEN_IN_WAVE16_UNCHANGED)

- **Input source:** r7-evidence/r7-sf1a-1gpk-001/sf1a-run/candidate_arrays/*.json and result.json (4 completed candidates); bridge prepare_candidate_scoring_inputs/PreparedTargetScoringInputs
- **Required field:** product PreparedCandidateScoringInput and PreparedTargetScoringInputs (contracts r7-sf-external-prepared-candidate-scoring-input/1.0.0 and r7-sf-external-prepared-target-scoring-inputs/1.0.0; scorer binding, context identity, mapping digests, proposal fingerprints)
- **Identity transformation:** Bridge calls prepare_candidate_scoring_inputs and builds PreparedTargetScoringInputs through the product context/scorer binding path; it binds proposal fingerprints and mapping/coordinate evidence. Prepared inputs are not stored in SF1A or SF1B.
- **Missing/unverified:** No PreparedCandidateScoringInput or PreparedTargetScoringInputs are stored in SF1B reentry or SF1A. SF1A result.json has SF1A candidate rows only; SF1B worker receipt has no prepared product bodies.
- **Closure gate:** Materialize and persist the prepared product inputs for all four pinned candidates from an authorized SF1C run with caller scorer authority. Synthetic construction tests do not close.
- **Wave 14/15 evidence:** No prepared product inputs are stored in SF1B reentry or SF1A.
- **Wave 16 evidence:** r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json source_drift, stored_evidence_recheck, authority_scan, bridge_source_audit, and provenance matrix; Wave15 evidence and current source hashes verified read-only.
- **Partial closure:** none; audited SF1A completed rows only; **resolved:** False; **resolved in Wave 16:** False; **source change required:** False; **product value materialized:** False; **scientifically validated:** False.

### SCORER-IDENTITY-001 (BLOCKER, Wave 16: OPEN_IN_WAVE16_UNCHANGED)

- **Input source:** r7-evidence/r7-sf1b-1gpk-001/reentry.json context/worker_dry_run (no scorer identity fields); r7-evidence scan for scorer pin/config/backend/authority contract objects; bridge ProductBridgeAuthority and external_real_scorer_inputs pin contracts
- **Required field:** caller-supplied ScorerIdentityPin (scorer_id, scorer_version, module, qualname, source path/digest, config/context fingerprints, backend id, native pin/receipt, contract), scorer config schema betelgeuze.engine_v2_scorer_v1_config/1.0.0, backend receipt binding, and ProductBridgeAuthority
- **Identity transformation:** The bridge requires scorer identity/config/backend/authority as explicit caller inputs and wires them into the product context and worker request; it never invents pins or receipts. ProductBridgeAuthority verifies the SF1A manifest/approval/claim digests and records explicit scope. No stored SF1B value supplies these identities.
- **Missing/unverified:** Stored SF1B reentry has no scorer identity/config/backend/authority receipt fields. Wave16's JSON object scan found no stored product scorer pin, native extension pin, backend receipt binding, scorer config, or product authority object in r7-evidence (excluding Wave16 evidence). Caller authority is absent.
- **Closure gate:** Obtain and store real caller/scorer authority documents with the scorer identity pin, native extension pin, backend receipt binding, config, and product authority, then run the authorized bridge. Wave 16 must not fabricate them; synthetic pins do not close.
- **Wave 14/15 evidence:** SF1B reentry has no scorer identity/config/backend/authority receipt fields; bridge requires caller authority/scorer pin.
- **Wave 16 evidence:** r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json source_drift, stored_evidence_recheck, authority_scan, bridge_source_audit, and provenance matrix; Wave15 evidence and current source hashes verified read-only.
- **Partial closure:** none; no caller/scorer authority documents exist; **resolved:** False; **resolved in Wave 16:** False; **source change required:** False; **product value materialized:** False; **scientifically validated:** False.

### WORKER-REQUEST-001 (BLOCKER, Wave 16: OPEN_IN_WAVE16_UNCHANGED)

- **Input source:** r7-evidence/r7-sf1b-1gpk-001/reentry.json#/worker_dry_run (contract r7-sf1b-worker-serialization-dry-run/1.0.0, request_sha256=f68367c5481dc175c84017e1553eef28656f9263140ae36d246d59111c24e2b9, serialized_bytes=2662, evaluator_calls=0, scorer_called=false); bridge worker payload builder
- **Required field:** product worker request contract r7-sf1-native-scorer-worker-request/1.0.0 body (target_id, context, context_fingerprint_sha256, scorer pin/config/backend/receipt, proposal, target receptor/ligand/pocket, options)
- **Identity transformation:** The bridge builds one product worker payload per candidate via build_worker_payload over the prepared product context/proposal and caller scorer authority. The SF1B worker_dry_run receipt is only a serialization dry-run digest; it is not a product request body.
- **Missing/unverified:** Stored worker_dry_run has keys candidate_ids, contract, evaluator_calls, request_sha256, scorer_called, serialized_bytes only; no request body, context, scorer fields, or worker invocation. request_sha256 cannot substitute for the missing product request.
- **Closure gate:** Produce and store the complete product worker request body under caller authority (without invoking a real scorer unless separately authorized) for the pinned candidates. A dry-run receipt or synthetic payload does not close.
- **Wave 14/15 evidence:** Stored worker_dry_run contract=r7-sf1b-worker-serialization-dry-run/1.0.0; product contract=r7-sf1-native-scorer-worker-request/1.0.0; receipt stores no request body.
- **Wave 16 evidence:** r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json source_drift, stored_evidence_recheck, authority_scan, bridge_source_audit, and provenance matrix; Wave15 evidence and current source hashes verified read-only.
- **Partial closure:** none; audited dry-run receipt only; **resolved:** False; **resolved in Wave 16:** False; **source change required:** False; **product value materialized:** False; **scientifically validated:** False.

### PRODUCT-INTEGRATION-001 (GAP, Wave 16: OPEN_IN_WAVE16_UNCHANGED)

- **Input source:** r7-evidence/r7-sf1a-1gpk-001/sf1a-run/** and r7-evidence/r7-sf1b-1gpk-001/reentry.json; Wave13/14/15 reports and bridge source. No stored SF1C product integration artifacts.
- **Required field:** authorized end-to-end product bridge integration output: preserved product context/proposal/candidate-input/worker-request artifacts plus the product bridge result and execution/authority receipts
- **Identity transformation:** Requires an authorized SF1C run through the product bridge over the pinned SF1A and SF1B inputs; the bridge must transform stored SF1A records and SF1B provenance into the product objects. No such run or stored output exists in Wave16 evidence.
- **Missing/unverified:** Wave13/14/15 record synthetic bridge tests only; no real persisted product objects and no authorized SF1C integration run. Wave16 adds no source change and no run; all 116 provenance rows remain unmaterialized/unscientifically validated. worker_calls=0; scorer_calls=0.
- **Closure gate:** Explicit authorized SF1C execution (SF1C approval/request separate from the development bridge; production HOLD and sf1c_real_scoring NOT_AUTHORIZED in Wave15 revalidation) must run and persist the product outputs. Wave16 cannot close this gap and runs no computation.
- **Wave 14/15 evidence:** Wave 13 summary records synthetic bridge tests only, worker_calls=0, scorer_calls=0; no real persisted product objects exist.
- **Wave 16 evidence:** r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json source_drift, stored_evidence_recheck, authority_scan, bridge_source_audit, and provenance matrix; Wave15 evidence and current source hashes verified read-only.
- **Partial closure:** none; gap requires authorized SF1C execution; **resolved:** False; **resolved in Wave 16:** False; **source change required:** False; **product value materialized:** False; **scientifically validated:** False.

### CONTRACT-CONFLICT-001 (BLOCKER, Wave 16: RESOLVED_IN_WAVE14_PRESERVED)

- **Input source:** docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md (sha 490580b2947fd593430feed8c1f7364a7bd13ce7ce51cfa68b8d75af6ee5b778); bridge contract r7-sf1c-product-bridge/1.0.0
- **Required field:** written amendment plus bridge contract authorizing the development bridge only; separate SF1C execution approval
- **Identity transformation:** Resolution records that the amendment and bridge contract resolve the development-only contract conflict; they do not materialize data and do not authorize SF1C execution. Execution remains separate.
- **Missing/unverified:** No missing item in the resolved scope. The amendment still says '46-character proposal identity' at line 13 while stored identities are 64 hex; that documentation discrepancy is tracked as a Wave16 residual and is not fixed in shared files. Execution approval remains absent.
- **Closure gate:** Preserved resolution; re-open only if the amendment/bridge contract or development-only authorization scope changes. It cannot authorize real scoring or close any open data-contract finding.
- **Wave 14/15 evidence:** Amendment document exists=True; amendment contract=r7-sf1c-product-bridge-amendment/1.0.0; execution remains NOT_GRANTED per Wave 13 summary.
- **Wave 16 evidence:** r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json source_drift, stored_evidence_recheck, authority_scan, bridge_source_audit, and provenance matrix; Wave15 evidence and current source hashes verified read-only.
- **Partial closure:** none; preserved Wave14 resolution only; **resolved:** True; **resolved in Wave 16:** False; **source change required:** False; **product value materialized:** False; **scientifically validated:** False.

### PRODUCT-WORKER-BUG-001 (BLOCKER, Wave 16: RESOLVED_IN_WAVE14_PRESERVED)

- **Input source:** betelgeuze_engine_v2/docking/external_real_scorer_worker.py current source; _validate_context_ligand_identity checks context.ligand_topology.system_sha256 and canonical_system_sha256(ligand)
- **Required field:** worker must not expect the non-existent SF1B attribute context.ligand_system_sha256
- **Identity transformation:** Source fix verified statically: _validate_context_ligand_identity checks context.ligand_topology.system_sha256 and canonical_system_sha256(ligand). No worker execution, real scoring, or runtime validation is performed.
- **Missing/unverified:** Runtime execution is not performed in Wave16; the resolution is static source evidence only. Stored Wave15/16 evidence includes no worker invocation (worker_calls=0, scorer_calls=0) and no product worker request materialization.
- **Closure gate:** Preserved source-resolution; runtime verification would require separate authorization and is outside Wave16. Static verification does not substitute for a real product run.
- **Wave 14/15 evidence:** Current external_real_scorer_worker._validate_context_ligand_identity checks context.ligand_topology.system_sha256 and canonical_system_sha256(ligand); Wave 13 summary records 45 worker tests passing.
- **Wave 16 evidence:** r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json source_drift, stored_evidence_recheck, authority_scan, bridge_source_audit, and provenance matrix; Wave15 evidence and current source hashes verified read-only.
- **Partial closure:** none; preserved Wave14 source resolution only; **resolved:** True; **resolved in Wave 16:** False; **source change required:** False; **product value materialized:** False; **scientifically validated:** False.

### DOC-CONTRACT-001 (GAP, Wave 16: RESOLVED_IN_WAVE14_PRESERVED)

- **Input source:** docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md exists and hashes to 490580b2947fd593430feed8c1f7364a7bd13ce7ce51cfa68b8d75af6ee5b778; Wave15 documentation check
- **Required field:** written product bridge/amendment contract defining development-only bridge scope and separate SF1C execution approval
- **Identity transformation:** The document defines a development-only product bridge contract and keeps SF1C execution approval separate. It is written contract evidence, not a materialized product data value.
- **Missing/unverified:** Written contract exists. Residual discrepancy: amendment line 13 says '46-character proposal identity' while stored SF1B proposal identities and bridge proposal fingerprints are 64-character hex. Agent A cannot edit the shared amendment; Wave16 reports this to MAIN. Execution approval is still absent.
- **Closure gate:** Preserved written-contract gap resolution; doc correction is a separate MAIN/docs action and does not close open data-contract findings.
- **Wave 14/15 evidence:** Amendment document exists=True; sha256=490580b2947fd593430feed8c1f7364a7bd13ce7ce51cfa68b8d75af6ee5b778.
- **Wave 16 evidence:** r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json source_drift, stored_evidence_recheck, authority_scan, bridge_source_audit, and provenance matrix; Wave15 evidence and current source hashes verified read-only.
- **Partial closure:** none; preserved Wave14 written-contract resolution only; **resolved:** True; **resolved in Wave 16:** False; **source change required:** False; **product value materialized:** False; **scientifically validated:** False.

### RECEPTOR-DIGEST-001 (GAP, Wave 16: RESOLVED_IN_WAVE14_PRESERVED)

- **Input source:** r7-evidence/r7-sf1b-1gpk-001/reentry.json context.receptor_identity_sha256=bf38142c6efd353a74229da2b3304c50d9c6e27187ae5269eaba00ff5a160007, context.receptor_system_sha256=fea26ee06e884946ae41ffaecb12be4971a8921d58b37b54ff4e8b797cc9b619; r7-evidence/r7-sf1a-1gpk-001/sf1a-run/receptor/record.json; bridge
- **Required field:** product receptor_system_sha256 must be the canonical_system(receptor) digest, mapped from SF1B context.receptor_identity_sha256, not the same-named SF1B context.receptor_system_sha256 field
- **Identity transformation:** Mapping resolution: product receptor_system_sha256 <- SF1B context.receptor_identity_sha256 (bf38142c...), which equals the SF1A canonical receptor system digest; do not copy the same-named SF1B context.receptor_system_sha256 (fea26ee0...). The mapping still requires materialization in an actual product context.
- **Missing/unverified:** No product context is stored; the mapping is source-level resolution only. Both SF1B fields remain distinct, and the product field is not materialized in Wave16 evidence.
- **Closure gate:** Preserved mapping resolution; product receptor_system_sha256 is closed for data-contract mapping purposes but materialization is tracked by CTX-SCHEMA-001. Re-open if the stored receptor/SF1B values change.
- **Wave 14/15 evidence:** Stored SF1B context.receptor_identity_sha256=bf38142c6efd353a74229da2b3304c50d9c6e27187ae5269eaba00ff5a160007 is the canonical_system(receptor) digest; product bridge uses the same canonical derivation. The same-named SF1B context.receptor_system_sha256 is SF1A preparation provenance and is not the product value.
- **Wave 16 evidence:** r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json source_drift, stored_evidence_recheck, authority_scan, bridge_source_audit, and provenance matrix; Wave15 evidence and current source hashes verified read-only.
- **Partial closure:** none; preserved Wave14 mapping resolution only; **resolved:** True; **resolved in Wave 16:** False; **source change required:** False; **product value materialized:** False; **scientifically validated:** False.

### CANDIDATE-SCOPE-001 (GAP, Wave 16: RESOLVED_IN_WAVE14_PRESERVED)

- **Input source:** r7-evidence/r7-sf1a-1gpk-001/sf1a-run/ligands/1gpk_{159,182,194,231}/{record.json,topology.json} and candidate_arrays/*.json; Wave14 stored candidate_count=4, unique topology digests=1, unique charge digests=1, unique prepared coordinate digests=4
- **Required field:** all stored candidates share one ligand topology and formal-charge scope; bridge enforces shared ligand topology/partial charges across all candidates
- **Identity transformation:** Stored data satisfy the common-scope condition (one topology/charge scope, four prepared coordinate identities). The bridge enforces the same shared topology/charge scope on the converted ligand systems before building the product context.
- **Missing/unverified:** The scope check is a source/data check; no product objects are materialized. Wave16 adds no new candidate data, partial charges, or product binding. Scope is preserved for the four stored candidates.
- **Closure gate:** Preserved scope resolution; re-open if stored SF1A candidate/topology/charge scope changes. Materialization is tracked by CTX-SCHEMA-001.
- **Wave 14/15 evidence:** Stored candidate_count=4; unique topology digests=1; unique charge digests=1; unique prepared coordinate digests=4.
- **Wave 16 evidence:** r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json source_drift, stored_evidence_recheck, authority_scan, bridge_source_audit, and provenance matrix; Wave15 evidence and current source hashes verified read-only.
- **Partial closure:** none; preserved Wave14 stored-data scope resolution only; **resolved:** True; **resolved in Wave 16:** False; **source change required:** False; **product value materialized:** False; **scientifically validated:** False.

## 6. Request-blocker cross-check

The 16-row request package remains open: six request-only rows (`PIN-RUNTIME-IDENTITY`, `PIN-SCORER-IDENTITY`, `POCKET-AUTHORITY-001`, `SF1C-REQUEST-001`, `SF1C-APPROVAL-001`, `RUNTIME-METADATA-REVIEW`), nine data-contract blockers, and the shared `PRODUCT-INTEGRATION-001` gap. Seven rows are request-level when the shared gap is included.

| Blocker | Scope | Also request-level | Status | Resolved | Authority | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| `PIN-RUNTIME-IDENTITY` | request_level | True | OPEN_REQUEST_LEVEL_WAVE16 | False | True | r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json#/remaining/request_blocker_ids, #/gates, #/authorization |
| `PIN-SCORER-IDENTITY` | request_level | True | OPEN_REQUEST_LEVEL_WAVE16 | False | True | r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json#/remaining/request_blocker_ids, #/gates, #/authorization |
| `POCKET-AUTHORITY-001` | request_level | True | OPEN_REQUEST_LEVEL_WAVE16 | False | True | r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json#/remaining/request_blocker_ids, #/gates, #/authorization |
| `SF1C-REQUEST-001` | request_level | True | OPEN_REQUEST_LEVEL_WAVE16 | False | True | r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json#/remaining/request_blocker_ids, #/gates, #/authorization |
| `SF1C-APPROVAL-001` | request_level | True | OPEN_REQUEST_LEVEL_WAVE16 | False | True | r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json#/remaining/request_blocker_ids, #/gates, #/authorization |
| `PRODUCT-INTEGRATION-001` | data_contract_gap | True | OPEN_IN_WAVE16_UNCHANGED | False | True | r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json finding; r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json#/remaining/request_blocker_ids |
| `RUNTIME-METADATA-REVIEW` | request_level | True | OPEN_REQUEST_LEVEL_WAVE16 | False | True | r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json#/remaining/request_blocker_ids, #/gates, #/authorization |
| `CTX-SCHEMA-001` | data_contract_blocker | False | OPEN_IN_WAVE16_UNCHANGED | False | True | r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json finding; r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json#/remaining/request_blocker_ids |
| `PROPOSAL-IDENTITY-001` | data_contract_blocker | False | OPEN_IN_WAVE16_UNCHANGED | False | False | r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json finding; r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json#/remaining/request_blocker_ids |
| `LIGAND-TOPOLOGY-001` | data_contract_blocker | False | OPEN_IN_WAVE16_UNCHANGED | False | False | r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json finding; r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json#/remaining/request_blocker_ids |
| `LIGAND-CHARGE-001` | data_contract_blocker | False | OPEN_IN_WAVE16_UNCHANGED | False | True | r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json finding; r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json#/remaining/request_blocker_ids |
| `LIGAND-REFERENCE-001` | data_contract_blocker | False | OPEN_IN_WAVE16_UNCHANGED | False | False | r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json finding; r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json#/remaining/request_blocker_ids |
| `CANDIDATE-POSE-001` | data_contract_blocker | False | OPEN_IN_WAVE16_UNCHANGED | False | False | r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json finding; r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json#/remaining/request_blocker_ids |
| `CANDIDATE-INGESTION-001` | data_contract_blocker | False | OPEN_IN_WAVE16_UNCHANGED | False | True | r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json finding; r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json#/remaining/request_blocker_ids |
| `SCORER-IDENTITY-001` | data_contract_blocker | False | OPEN_IN_WAVE16_UNCHANGED | False | True | r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json finding; r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json#/remaining/request_blocker_ids |
| `WORKER-REQUEST-001` | data_contract_blocker | False | OPEN_IN_WAVE16_UNCHANGED | False | True | r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json finding; r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json#/remaining/request_blocker_ids |

## 7. Can Wave 16 source improvements close remaining findings?

No closure or partial closure is supported by the current evidence. The bridge source already contains construction paths (context, topology, reference/pocket validation, Gasteiger charge path, proposals, prepared inputs, worker payloads), but these are source-only and synthetic tests do not materialize stored product artifacts. The current bridge Gasteiger path is explicitly `scientifically_validated=False`/`claim_safe=False` and fails closed; no charge-model acceptance, RDKit version, scorer pin, authority receipt, or pocket definition geometry is stored.

| Wave 15 matrix status | Rows |
| --- | ---: |
| requires caller or scientific authority | 23 |
| source-implemented but not materialized | 49 |
| synthetic verified | 43 |
| unresolved | 1 |

Matrix rows by finding: CTX-SCHEMA-001=16, PROPOSAL-IDENTITY-001=15, LIGAND-TOPOLOGY-001=7, LIGAND-CHARGE-001=11, LIGAND-REFERENCE-001=7, CANDIDATE-POSE-001=14, CANDIDATE-INGESTION-001=28, SCORER-IDENTITY-001=16, WORKER-REQUEST-001=11, PRODUCT-INTEGRATION-001=2, CONTRACT-CONFLICT-001=0, PRODUCT-WORKER-BUG-001=0, DOC-CONTRACT-001=0, RECEPTOR-DIGEST-001=0, CANDIDATE-SCOPE-001=0. The single unresolved row belongs to `PRODUCT-INTEGRATION-001`; rows marked `requires caller or scientific authority` cannot be materialized without authority, and rows marked `synthetic verified` remain unmaterialized product fields.

**Authority-required findings:** `CTX-SCHEMA-001`, `LIGAND-CHARGE-001`, `CANDIDATE-INGESTION-001`, `SCORER-IDENTITY-001`, `WORKER-REQUEST-001`, `PRODUCT-INTEGRATION-001`. **No single Wave 16 source edit can close any of the ten open findings**; all require caller/scientific authority or an authorized SF1C run that persists real product objects.

## 8. Residual risks

- **WAVE16-RESIDUAL-ENTRY-DRIFT:** external_real_scorer_entry.py is actively changed by the MAIN execution lane; the report records a snapshot of old/current SHA-256 values. — declared drift; not a data-contract source.
- **WAVE16-RESIDUAL-RUNNER-TEST-DRIFT:** external_scoring_runner.py (Agent B), tests/unit/test_r7_wave15_data_contract.py (MAIN declared-drift allowance), and tests/unit/test_r7_wave15_execution_controls.py (MAIN) are the other three declared drift paths. Wave15 report/evidence are not re-pinned; any fifth path fails. — declared drift; Wave15 report not rewritten.
- **WAVE16-RESIDUAL-DOC-CHARCOUNT:** docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md line 13 says '46-character' proposal identity while stored identities are 64 hex. — documentation residual; shared file not edited by Agent A.
- **WAVE16-RESIDUAL-POCKET-AUTHORITY:** Stored SF1A receptor_reference.json has pocket_atom_indices and pocket_definition_sha256 only; it has no PocketDefinition geometry (center/radius) or authority/implementation pin. The bridge requires a caller-supplied PocketDefinition. — OPEN; caller authority required (POCKET-AUTHORITY-001).
- **WAVE16-RESIDUAL-CHARGE-NOT-SCIENTIFIC:** Bridge Gasteiger partial charges are not stored and are explicitly marked scientifically_validated=False/claim_safe=False; no RDKit version or charge-model acceptance is stored with SF1A/SF1B. — OPEN; scientific/caller authority required.
- **WAVE16-RESIDUAL-REFERENCE-SCHEME:** Product ExternalReferenceBinding is built only in bridge source; no stored product reference object exists. — OPEN; materialization required.
- **WAVE16-RESIDUAL-NO-REAL-EXECUTION:** No authorized SF1C run, real scoring, docking, CASF, native execution, or worker/scorer invocation exists; worker_calls=0 and scorer_calls=0. — OPEN; PRODUCT-INTEGRATION-001 gap.
- **WAVE16-RESIDUAL-WAVE15-TEST-DRIFT:** The current Wave15 data-contract test pins Wave15 report hashes; MAIN added the explicit declared-drift allowance for the four allowed paths (including execution_controls) without rewriting Wave15 evidence. — MAIN-owned; declared drift.
- **WAVE16-RESIDUAL-NO-NEW-CLOSURE:** Wave16 adds no source materialization and closes/partially closes zero findings; all 116 matrix rows remain unmaterialized and scientifically unvalidated. — honest no-closure status.

## 9. Reported to MAIN

- **Wave15 pinned-source declared drift** (REPORTED_TO_MAIN): Declared drift is exactly {external_real_scorer_entry.py, external_scoring_runner.py, tests/unit/test_r7_wave15_data_contract.py, tests/unit/test_r7_wave15_execution_controls.py}; old/new SHA-256 values are in source_drift. Additional drift fails this audit. Wave15 report/evidence and the Wave16 baseline manifest are unchanged. Action: MAIN owns the Wave15 test declared-drift allowance; Agent A did not edit it.
- **No shared-source edit from Agent A** (NO_SOURCE_CHANGE_FROM_AGENT_A): No source-code change is required from Agent A for the remaining findings. All 10 open findings need caller/scientific authority or an authorized SF1C run that materializes product objects; none can be closed by a synthetic audit or by inventing values. Action: Lead/MAIN to decide whether to commission an authorized SF1C run and caller authority artifacts.
- **Wave16 shared product improvement candidates** (ASSESSED): No Wave16 source improvement can close the remaining 9 blockers + 1 gap without the caller/scorer authority and stored product materialization. Bridge source already implements construction paths but remains source-only. Action: Do not treat source-only implementation or synthetic tests as closure.
- **Amendment doc discrepancy** (REPORTED_TO_MAIN): docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md line 13 says '46-character' proposal identity; stored SF1B proposal identities and product proposal fingerprints are 64-character hex. Agent A may not edit this shared Wave14/15 source. Action: MAIN/docs owner may correct the sentence in a separate authorized change.
- **Pocket/charge authority gaps** (REPORTED_TO_MAIN): Stored SF1A pocket evidence lacks geometry/authority and stored charge evidence is formal-charge only; bridge Gasteiger is not scientifically validated. Caller must supply PocketDefinition and charge-model acceptance/authority. Action: Keep POCKET-AUTHORITY-001, LIGAND-CHARGE-001, SCORER-IDENTITY-001 OPEN.

## 10. Test and reproduction record

Agent A ran only synthetic tests and targeted existing data-contract tests; no product execution. Final combined run: **42 passed** (17 new Wave 16 tests plus 25 targeted existing data-contract tests). Final test log: `r7-evidence/r7-wave16-agent-a-data-contract/test-log.txt`. Test file: `tests/unit/test_r7_wave16_data_contract.py`.

```bash
python3 tools/r7/audit_sf1b_sf1c_data_contract_wave16.py --summary
python3 tools/r7/audit_sf1b_sf1c_data_contract_wave16.py --write-evidence --summary
pytest -q tests/unit/test_r7_wave16_data_contract.py tests/unit/test_r7_wave15_data_contract.py tests/unit/test_r7_sf1b_sf1c_data_contract.py
```

No file under Wave 14/15 evidence, no shared product module, no fixture, no Wave 15 test, and no Wave 16 baseline manifest was edited by Agent A. The tool is read-only except the explicit `--write-evidence` mode that writes this evidence directory.
