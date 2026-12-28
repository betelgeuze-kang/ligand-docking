# Stage 2.5.2 W1 — G4 affinity recovery strategy & P1 ledger audit

## 한국어 요약

- 기존 동결 Tier-A_Strict 독립 평가는 **Ki 2/200, Kd 0/200**이며 G4는 **BLOCKED**를 유지한다.
- P1의 `no_target_sequence_match_in_cif` 907건은 **무효 활동 레코드 요약 발생 수**이고, 비교(hit) 단위로는 **918건**, 고유 활동으로는 **129건**(무효 전용 119 + 유효 활동 중복 10)이다. 두 단위를 분리한 원장과 회귀 테스트를 추가했다.
- 허용 출처(BindingDB_direct CC BY 4.0 + RCSB PDB CC0 1.0) 내에서 PDB 메타데이터가 없던 Tier-A 정량행 8,946개를 RCSB CCD/서열/3D 접촉으로 재검증해 clean group 6개(기존 중복 4 + 신규 2)를 확인했다. 신규 2개는 모두 Ki이며 결합 분할에서 dev에 배정되고 동결 평가 분할 증가분은 **0**이다.
- ChEMBL(CC BY-SA 3.0)은 계약상 **부적격**이며, 2,064 → 406 Kd → 37 3D → 18 그룹 → 15 유지 → **clean 0**(Leakage·LIT-PCBA 신규 스캔 포함)이므로 신규 적격 증가분은 없다.
- 최선의 상한 가정에서도 Ki 4/200, Kd 0/200에 불과하다. 허용 목록 밖 출처 변경 제안서는 별도 파일로 분리했고 승인 없이 적용하지 않았다. 공식 K=101 및 기존 증적/캐시는 변경하지 않았다.

- Generated: 2026-12-27T18:18:55Z
- Branch/HEAD: `codex/step11-s25-w1-g4` / `71db2b8c1bec9a2f7f64f7605d07cacc2f1f6ec7`
- Verdict: **BLOCKED** — G4 hard minima remain unmet; no sealing/training authorized.
- Existing frozen Tier-A_Strict independent_eval: **Ki 2/200, Kd 0/200**.

## 1. P1 remediation: 907 occurrences vs 129 activities

P1 conflated the invalid-activity record summary occurrence count with the unique-activity denominator.

- Unique activities: **406** (valid **37**, invalid **369**)
- Comparison/hit denominator: **969** (37 valid + 932 non-valid)
- `no_target_sequence_match_in_cif`: **907** invalid-activity summary occurrences, **918** comparison/hit occurrences, **129** unique activities, **119** invalid-activity-only, **10** valid activities also carrying **11** non-valid comparisons.
- Reconciliation pass: **True**

| reason | nonvalid hit occ | nonvalid unique acts | invalid summary occ | invalid summary unique acts | valid hit occ | record summary count |
|---|---:|---:|---:|---:|---:|---:|
| ligand_element_composition_mismatch | 10 | 5 | 10 | 5 | 0 | 10 |
| no_ligand_contacting_chain_sequence_match | 4 | 4 | 4 | 4 | 0 | 4 |
| no_ligand_pdb_mapping | 0 | 0 | 246 | 246 | 0 | 246 |
| no_target_sequence_match_in_cif | 918 | 129 | 907 | 119 | 0 | 907 |
| valid | 0 | 0 | 0 | 0 | 0 | 37 |
| valid_strict_3d_ligand_target_contact | 0 | 0 | 0 | 0 | 37 | 37 |

Multi-reason activity distribution: {"0": 273, "1": 128, "2": 5}

## 2. ChEMBL bottleneck (informational, license-ineligible)

- License check: **False** — ChEMBL is explicitly rejected by the frozen G4 contract (CC BY-SA 3.0); its audit is informational only and cannot be promoted.
- Funnel: 2,064 raw → **406** Kd (=nM) → **37** strict 3D → **18** unique groups → **15** kept (**3** conflicts) → **0** clean.
- So the zero-new-eligible result is jointly explained by: license rejection; multi-target/PDB 3D validation loss (safe filter); 3 conflict drops and binding-site leakage; LIT-PCBA was also scanned in this follow-up (15 ligands: 0 exact, 0 Tanimoto>=0.85).

## 3. BindingDB-direct + RCSB PDB recovery

- Universe: 9,999 Tier-A numeric rows → **9967** RDKit-valid (1021 with existing PDB metadata, 8946 without); 32 RDKit-invalid.
- RCSB CCD/sequence recovery: 774 CCD compounds; 74597 entries scanned → 3365 target-matching entries → 1058 triples / 568 rows / 565 PDBs.
- Strict 3D (5 Å contact, formula/identity, target-chain match): 581 synthetic target records → **553** valid, 28 invalid; **548** valid rows, **540** PDBs, **329** IKs, **1402** valid hits.
- Dedup: 552 endpoints → 395 unique keys → **381** kept groups (14 conflicts); leakage flags: `{"binding_site_contact_set_missing_for_some_target_seq": 6, "binding_site_identity_ge_0.40": 370, "full_chain_identity_ge_0.30": 244, "ligand_exact_canonical_smiles_overlap": 59, "ligand_exact_inchikey_overlap": 63, "ligand_tanimoto_ge_0.85": 81, "lit_pcba_ligand_exact_canonical_smiles_overlap": 80, "lit_pcba_ligand_tanimoto_ge_0.85": 89, "pdb_id_overlap_raw_cell": 38}`.
- Clean groups: **6**; baseline-overlapping **4**, new **2**.
- Baseline-overlap note: `G4GROUP:6d3f793ad3a9df122ede` is Tier-B in the frozen baseline (2 records, median 0.4516 nM) while the recovered Tier-A projection contains only `BDB:40833:Ki` (0.407 nM); baseline evidence is not overwritten. The other three overlaps (827, c180, cad2) match their frozen Tier-A records.

| new clean group | assay | median nM | ligand InChIKey | PDBs | DOI/PMID |
|---|---|---:|---|---|---|
| G4GROUP:31649e5a97693745d6ff | Ki | 1.45e+05 | ZYIBCZWVLDODOL-LURJTMIESA-N | 3I4A | 10.3109/14756366.2011.573480/21740101 |
| G4GROUP:5cfd1e4fbce6190a2090 | Ki | 1.3e+04 | XMBSMMCPKFDGEO-ZETCQYMHSA-N | 2JAJ | 10.3109/14756366.2011.573480/21740101 |

## 4. Split independence and G4 entry conditions

- Frozen baseline kept unchanged: **{'Kd': 0, 'Ki': 2}**.
- Fresh combined-20 split assigns new clean groups to: [('G4GROUP:31649e5a97693745d6ff', 'dev'), ('G4GROUP:5cfd1e4fbce6190a2090', 'dev')]; baseline mismatches: **11**.
- Therefore formal new independent_eval increment = **0**; best-case upper bound if both new clean counts counted = **{'Kd': 0, 'Ki': 4}** (deficit {'Kd': 200, 'Ki': 196}). Even that upper bound is far below 200/200.
- Exposure: new clean2 PDBs fail-closed overlaps = `{'eval_canonical_900_unique_pdb': 0, 'historical_docking_rmsd_models_union': 0, 'locked_v1_sealed_runs': 0, 'strict_prior_g4_scope_21548': 0, 'training_manifest_4269': 0}`; failures = `{}`; new2 exposure zero = `True`; locked_v1 exists = `False`.
- **G4_STATUS = BLOCKED.** No new eligible source via whitelist; ChEMBL cannot be used without owner approval.

## 5. Source acquisition strategy & separate license proposal

- Whitelisted sources exhausted: BindingDB_direct recovery yields only 2 new clean Ki groups (dev split; 0 formal eval increment); RCSB PDB only supplies structural evidence. ChEMBL is license-rejected and also has 0 clean groups. LIT-PCBA was scanned; new2 ligands have 0 hits.
- Outside-whitelist sources (ChEMBL CC BY-SA 3.0; PubChem/PDSP/BioLiP/HiQBind/PDBbind) are **not applied**. A separate owner-change proposal is recorded in `out_of_whitelist_source_change_proposal.md`.

## 6. Reproduction

```bash
python3 benchmarks/docking_search_v2/step11_stage2_5_2_w1_g4_recovery_audit.py
python3 -m pytest -q tests/unit/test_step11_stage2_5_2_w1_g4_recovery.py
python3 -m ruff check benchmarks/docking_search_v2/step11_stage2_5_2_w1_g4_recovery_audit.py tests/unit/test_step11_stage2_5_2_w1_g4_recovery.py
```

Committed compact evidence is under `benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w1/`; large read-only caches remain under `~/.betelgeuze/benchmarks/step11_stage2_5_2/w1/`.
