# Step 11 Stage 1.4 — W1 G4 Full BindingDB CC BY 4.0 Yield Audit & PR #653 qaln/taln 71→18 Precision Audit

- **Schema/stage**: `betelgeuze.step11_stage1_4_w1_g4_full_ccby_audit/1.0.0` / `STEP11_STAGE1_4_RESEARCH_DISCOVERY`; base `98ab9c4bdcb9276d7cfda22d7efcdfd9fb977c20`; branch `w1/step11-stage1-4-g4-full-ccby`; worker code commit `7f738969b4392f2d3f587c938f531fb4c2641ca6`
- **Claim flags**: all `False` `{"calibrated": false, "claim_safe": false, "product_qualified": false, "scientific_validity_green": false, "scientifically_validated": false}`
- **Hard boundaries**: GPU `0`, Torch imported `False`, training/R4.1/Sealed-R5/vault `0`, restricted data ingested `0`, locked_v1 exists `False`

## 1. PR #653 qaln/taln binding-site precision dissection (71→18)

- Cached FASTAs query SHA-256 `2f12b16537eb6c98935c0ebb38c4d27400d543157bbfd069b9f80d2e4321fb60`, target SHA-256 `3bfee48394260de9d295edbcd55b9af45103faa4638ba38dc1c585396236d7f2`; new persistent dir `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/g4_qaln`, output `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/g4_qaln/search.m8` SHA `aea8120bb8151dbf8f6652cabe03b375c5abb85d3bfe9079780b8647404dc47b`
- Hits **`3369`**; all `len(qaln)==len(taln)==alnlen`=`True`; legacy qseq/tseq rows rejected by fail-closed validation `3324/3369`
- Groups `328`; corrected `binding_site_identity>=0.40` groups **`296`**; legacy 71 clean newly flagged **`53`**; remaining clean **`18`**; PR #653 reproduced=`True`
- Remaining 18 clean: Tier-A Strict `{'Kd': 0, 'Ki': 3}`, Tier-B `{'Kd': 8, 'Ki': 7}`; Stage 1.1 v2 manifest splits `{'train': 2, 'dev': 7, 'calibration': 1, 'independent_eval': 8}`; Tier-A strict split counts `{'independent_eval|Ki': 3}`
- Full per-group qaln/taln work file: `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/g4_qaln/qaln_group_details.json` SHA `4ff994705989320864c571240f0dc3a451a28b98e1505e98c063b9190152edb1` bytes `364765`

### Exact 53 newly flagged legacy-clean groups

| # | group_id | tier | assay | ligand InChIKey | max identity | hit fident | alnlen | prior seq hash (prefix) | cohorts | candidate contact PDBs |
|---:|---|---|---|---|---:|---:|---:|---|---|---|
| 1 | `G4GROUP:035a9aceee864c4a03f0` | Tier-A_Strict | Kd | `CSFKTRORRCGDRY-XLIONFOSSA-N` | 0.95 | 0.995 | 422 | `fbe0498a772813f0` | `PB-Unseen-100` | `4cx4` |
| 2 | `G4GROUP:0549d78a8b7636459d07` | Tier-A_Strict | Kd | `CSFKTRORRCGDRY-XLIONFOSSA-N` | 1.0 | 1.0 | 422 | `fbe0498a772813f0` | `PB-Unseen-100` | `4uh1,5fvq,5fvr` |
| 3 | `G4GROUP:1456216052dd9c4b254f` | Tier-A_Strict | Ki | `TUAXAWZDVAYXFN-UHFFFAOYSA-N` | 1.0 | 1.0 | 422 | `fbe0498a772813f0` | `PB-Unseen-100` | `4uh1,5fvq,5fvr` |
| 4 | `G4GROUP:162383b14e7d2dd3b993` | Tier-B_Relaxed-Conditions | Ki | `GIPCBGDQVGKMPO-UHFFFAOYSA-N` | 1.0 | 1.0 | 254 | `d6b0b4205bfba349` | `CASF-2016-285` | `1mq5,1mq6,2bqw` |
| 5 | `G4GROUP:1affa0b250490b03cf1d` | Tier-A_Strict | Kd | `ZWYPXJQSZOXLSP-NQIIRXRSSA-N` | 1.0 | 1.0 | 422 | `fbe0498a772813f0` | `PB-Unseen-100` | `4uh1,5fvq,5fvr` |
| 6 | `G4GROUP:1b2fa6ecb4935eb31520` | Tier-A_Strict | Ki | `QJETXLUKROHQMG-UHFFFAOYSA-N` | 1.0 | 1.0 | 422 | `fbe0498a772813f0` | `PB-Unseen-100` | `4uh1,5fvq,5fvr` |
| 7 | `G4GROUP:2487362816cbb96ee170` | Tier-A_Strict | Ki | `IRKPNOLLMNHSOU-UHFFFAOYSA-N` | 1.0 | 1.0 | 254 | `d6b0b4205bfba349` | `CASF-2016-285` | `1mq5,1mq6,2bqw` |
| 8 | `G4GROUP:2d8f07f1597c4e513a93` | Tier-A_Strict | Ki | `TUAXAWZDVAYXFN-UHFFFAOYSA-N` | 0.95 | 0.995 | 422 | `fbe0498a772813f0` | `PB-Unseen-100` | `4cx4` |
| 9 | `G4GROUP:3a4433b130b6bb501806` | Tier-B_Relaxed-Conditions | Ki | `JXDYKVIHCLTXOP-UHFFFAOYSA-N` | 0.5 | 0.236 | 545 | `4db19f1688e8ce8c` | `R3.5-train-4269` | `2bk5` |
| 10 | `G4GROUP:3aec293590449db65a6a` | Tier-A_Strict | Ki | `FIZKTFMGWNHPMZ-UHFFFAOYSA-N` | 1.0 | 1.0 | 254 | `d6b0b4205bfba349` | `CASF-2016-285` | `1mq5,1mq6,2bqw` |
| 11 | `G4GROUP:3bf37d4b3657f1f2ee66` | Tier-A_Strict | Ki | `RNOYCNIZOAIUSV-LSWMGQQCSA-N` | 1.0 | 1.0 | 259 | `37317b05f433b689` | `CASF-2016-285,CASF-85,PoseBusters-120` | `1g30,1g32` |
| 12 | `G4GROUP:4394adef9cff7655981d` | Tier-B_Relaxed-Conditions | Ki | `ROSNVSQTEGHUKU-UHFFFAOYSA-N` | 0.722222 | 0.587 | 155 | `39a4f53e3f1072b5` | `CASF-2016-285` | `830c` |
| 13 | `G4GROUP:44cdd4a5f6f7ed2f7b20` | Tier-B_Relaxed-Conditions | Ki | `KKIJAAYVRSUCNW-UHFFFAOYSA-N` | 1.0 | 0.962 | 323 | `3f7754e0a895ca6e` | `Sealed-R4-Drug-120` | `8gqt` |
| 14 | `G4GROUP:5143650db9c995b481c0` | Tier-A_Strict | Ki | `PRMSFVUWLBPPLY-UHFFFAOYSA-N` | 1.0 | 1.0 | 254 | `d6b0b4205bfba349` | `CASF-2016-285` | `1mq5,1mq6,2bqw` |
| 15 | `G4GROUP:54c8b9abb49a0e51033c` | Tier-A_Strict | Ki | `FTXKVJPIFDKIID-YBAXTEPTSA-N` | 0.583333 | 0.563 | 94 | `1cd5567fdc502988` | `R3.5-train-4269` | `3f7i` |
| 16 | `G4GROUP:5a4c301c57d8db2a65a3` | Tier-A_Strict | Ki | `MJZJYWCQPMNPRM-UHFFFAOYSA-N` | 0.684211 | 0.301 | 159 | `0b3dfcaf972bfc9a` | `Sealed-R4-Drug-120` | `3um8` |
| 17 | `G4GROUP:6279114f36e79cbeef98` | Tier-A_Strict | Ki | `JIRXORZYIXSWOB-UHFFFAOYSA-N` | 0.666667 | 0.594 | 158 | `39a4f53e3f1072b5` | `CASF-2016-285` | `2jnp` |
| 18 | `G4GROUP:65aadce2c825b5cb4770` | Tier-B_Relaxed-Conditions | Ki | `HPKJGHVHQWJOOT-ZJOUEHCJSA-N` | 1.0 | 0.962 | 323 | `3f7754e0a895ca6e` | `Sealed-R4-Drug-120` | `8gqt` |
| 19 | `G4GROUP:672aeb69a41db480efbb` | Tier-A_Strict | Ki | `BMQMRSICTKGCCO-JOCHJYFZSA-N` | 0.809524 | 0.382 | 243 | `677456eb0b3e02e1` | `CASF-2016-285` | `2bz6` |
| 20 | `G4GROUP:6e92b20ee9bb750e03ad` | Tier-A_Strict | Ki | `ZOCADHRNWNJARU-UHFFFAOYSA-N` | 0.5 | 0.236 | 545 | `4db19f1688e8ce8c` | `R3.5-train-4269` | `1oja,2xfp` |
| 21 | `G4GROUP:6efdebb4245f8a665040` | Tier-B_Relaxed-Conditions | Ki | `BDLMBQRBNPDCSS-UHFFFAOYSA-N` | 1.0 | 1.0 | 254 | `d6b0b4205bfba349` | `CASF-2016-285` | `1mq5,1mq6,2bqw` |
| 22 | `G4GROUP:77d28a2faf0801f20237` | Tier-A_Strict | Ki | `VXONTEUOQXFJJS-UHFFFAOYSA-N` | 1.0 | 1.0 | 254 | `d6b0b4205bfba349` | `CASF-2016-285` | `1mq5,1mq6,2bqw` |
| 23 | `G4GROUP:7c6d7ab34684f1712ad1` | Tier-B_Relaxed-Conditions | Ki | `SIHDSSYICQEWRS-UHFFFAOYSA-N` | 1.0 | 0.996 | 284 | `2184a7e953be9a3c` | `CASF-2016-285` | `3h0a` |
| 24 | `G4GROUP:7e62c90ec38041632103` | Tier-A_Strict | Ki | `QJETXLUKROHQMG-UHFFFAOYSA-N` | 1.0 | 0.997 | 422 | `fbe0498a772813f0` | `PB-Unseen-100` | `5g0o` |
| 25 | `G4GROUP:81281c5ab53627955c2b` | Tier-A_Strict | Ki | `RNOYCNIZOAIUSV-LSWMGQQCSA-N` | 1.0 | 1.0 | 254 | `d6b0b4205bfba349` | `CASF-2016-285` | `1mq5,1mq6,2bqw` |
| 26 | `G4GROUP:847ed986fe7b4c158411` | Tier-A_Strict | Ki | `PGYOHIAQCFZQDK-AUUYWEPGSA-N` | 0.809524 | 0.382 | 243 | `677456eb0b3e02e1` | `CASF-2016-285` | `2bz6` |
| 27 | `G4GROUP:898f9848b09e4aaab1ee` | Tier-A_Strict | Ki | `NPNSVNGQJGRSNR-UHFFFAOYSA-N` | 1.0 | 1.0 | 254 | `d6b0b4205bfba349` | `CASF-2016-285` | `1mq5,1mq6,2bqw` |
| 28 | `G4GROUP:96261df130e2d7dc9b54` | Tier-A_Strict | Kd | `NAVMQTYZDKMPEU-UHFFFAOYSA-N` | 0.44 | 0.309 | 249 | `64031bfcca91c440` | `PoseBusters-120` | `4k6i` |
| 29 | `G4GROUP:969bf7280dd57c0e925a` | Tier-B_Relaxed-Conditions | Ki | `JSQZLEYFOOSZPU-UHFFFAOYSA-N` | 1.0 | 1.0 | 254 | `d6b0b4205bfba349` | `CASF-2016-285` | `1mq5,1mq6,2bqw` |
| 30 | `G4GROUP:995e97aafbef25ba16b7` | Tier-A_Strict | Ki | `JMGUSOLCNQVZCT-UHFFFAOYSA-N` | 0.5 | 0.236 | 545 | `4db19f1688e8ce8c` | `R3.5-train-4269` | `1oja,2xfp` |
| 31 | `G4GROUP:9f9694d0ecfb11dc65e5` | Tier-B_Relaxed-Conditions | Ki | `YAAKSJLUBVPBIM-UHFFFAOYSA-N` | 1.0 | 1.0 | 254 | `d6b0b4205bfba349` | `CASF-2016-285` | `1mq5,1mq6,2bqw` |
| 32 | `G4GROUP:b262a5afdb1720a4ab91` | Tier-B_Relaxed-Conditions | Ki | `DHQWCSDZTRDSRP-XIBGDNMGSA-N` | 1.0 | 0.962 | 323 | `3f7754e0a895ca6e` | `Sealed-R4-Drug-120` | `8gqt` |
| 33 | `G4GROUP:b7c6408f30f6a7e21baf` | Tier-A_Strict | Ki | `BAILAIZRWKFZJT-UHFFFAOYSA-N` | 1.0 | 0.997 | 422 | `fbe0498a772813f0` | `PB-Unseen-100` | `5g0o` |
| 34 | `G4GROUP:bde5fba4fc9a8e6cc55d` | Tier-B_Relaxed-Conditions | Ki | `UVSAHJWEJXWVGO-UHFFFAOYSA-N` | 1.0 | 1.0 | 254 | `d6b0b4205bfba349` | `CASF-2016-285` | `1mq5,1mq6,2bqw` |
| 35 | `G4GROUP:bf0f037e20232116d266` | Tier-A_Strict | Ki | `NZNFLUOJACWZKX-UHFFFAOYSA-N` | 1.0 | 1.0 | 254 | `d6b0b4205bfba349` | `CASF-2016-285` | `1mq5,1mq6,2bqw` |
| 36 | `G4GROUP:caa97663d01780102f36` | Tier-B_Relaxed-Conditions | Kd | `QAPAJIZPZGWAND-UHFFFAOYSA-N` | 0.8 | 0.51 | 341 | `6258acd3ad7c921e` | `PoseBusters-120` | `5byy` |
| 37 | `G4GROUP:cbf2344b9485cb974aa4` | Tier-B_Relaxed-Conditions | Ki | `BWTYNJYIHZVAOW-UHFFFAOYSA-N` | 0.666667 | 0.594 | 158 | `39a4f53e3f1072b5` | `CASF-2016-285` | `2jnp` |
| 38 | `G4GROUP:cd5646237c27830ba29c` | Tier-A_Strict | Kd | `ZWYPXJQSZOXLSP-NQIIRXRSSA-N` | 0.95 | 0.995 | 422 | `fbe0498a772813f0` | `PB-Unseen-100` | `4cx4` |
| 39 | `G4GROUP:cfae7645d045e51d72db` | Tier-A_Strict | Ki | `JXDYKVIHCLTXOP-UHFFFAOYSA-N` | 0.5 | 0.236 | 545 | `4db19f1688e8ce8c` | `R3.5-train-4269` | `1oja,2xfp` |
| 40 | `G4GROUP:d16aed03450002a5b01f` | Tier-A_Strict | Ki | `DNCVZNVETAOAJO-PPYZAHLJSA-N` | 1.0 | 1.0 | 254 | `d6b0b4205bfba349` | `CASF-2016-285` | `1mq5,1mq6,2bqw` |
| 41 | `G4GROUP:db97cf8ed06bc1f0cfb5` | Tier-A_Strict | Ki | `MJZJYWCQPMNPRM-UHFFFAOYSA-N` | 0.631579 | 0.295 | 159 | `0b3dfcaf972bfc9a` | `Sealed-R4-Drug-120` | `1j3k` |
| 42 | `G4GROUP:de49b134384d558b0bd3` | Tier-B_Relaxed-Conditions | Ki | `LLHSZBPXQIOQJJ-UHFFFAOYSA-N` | 1.0 | 1.0 | 254 | `d6b0b4205bfba349` | `CASF-2016-285` | `1mq5,1mq6,2bqw` |
| 43 | `G4GROUP:e3de40e41491c69e671c` | Tier-A_Strict | Ki | `AIXUYZODYPPNAV-SNVBAGLBSA-N` | 0.5 | 0.236 | 545 | `4db19f1688e8ce8c` | `R3.5-train-4269` | `1oja,2xfp` |
| 44 | `G4GROUP:e5b969e8ccd57e194fe0` | Tier-B_Relaxed-Conditions | Ki | `FRACPXUHUTXLCX-BELIEFIBSA-N` | 1.0 | 0.962 | 323 | `3f7754e0a895ca6e` | `Sealed-R4-Drug-120` | `8gqt` |
| 45 | `G4GROUP:e7fe68a3aea6dac869bf` | Tier-A_Strict | Ki | `YUXWMCKGSHXUGW-UHFFFAOYSA-N` | 1.0 | 1.0 | 422 | `fbe0498a772813f0` | `PB-Unseen-100` | `4uh1,5fvq,5fvr` |
| 46 | `G4GROUP:ef67e238c3fbed55ccc8` | Tier-A_Strict | Ki | `IRKPNOLLMNHSOU-UHFFFAOYSA-N` | 1.0 | 1.0 | 259 | `37317b05f433b689` | `CASF-2016-285,CASF-85,PoseBusters-120` | `1g30,1g32` |
| 47 | `G4GROUP:efc98f6f4d476dfe8ba8` | Tier-A_Strict | Ki | `ULBPQWIGZUGPHU-UHFFFAOYSA-N` | 1.0 | 0.996 | 259 | `b71adc7bcc7fb142` | `CASF-2016-285` | `1t65,2am9,2ama` |
| 48 | `G4GROUP:f28f2d1ac64d88908aca` | Tier-B_Relaxed-Conditions | Ki | `WLZISXXOYYGJNT-UHFFFAOYSA-N` | 0.666667 | 0.594 | 158 | `39a4f53e3f1072b5` | `CASF-2016-285` | `2jnp` |
| 49 | `G4GROUP:f2da5a4dd319d8a05774` | Tier-A_Strict | Ki | `CRFICMUDNBIMKL-UHFFFAOYSA-N` | 0.809524 | 0.382 | 243 | `677456eb0b3e02e1` | `CASF-2016-285` | `2bz6` |
| 50 | `G4GROUP:f2e896b1455766ce2a2e` | Tier-B_Relaxed-Conditions | Kd | `FNNKXGWDBVPDKY-UHFFFAOYSA-N` | 1.0 | 1.0 | 467 | `24287d8386aaf401` | `R3.5-train-4269` | `4c1m` |
| 51 | `G4GROUP:f40001e8a355f1ac2729` | Tier-A_Strict | Ki | `BAILAIZRWKFZJT-UHFFFAOYSA-N` | 1.0 | 1.0 | 422 | `fbe0498a772813f0` | `PB-Unseen-100` | `4uh1,5fvq,5fvr` |
| 52 | `G4GROUP:f7fb04f40c9f0dae361b` | Tier-A_Strict | Ki | `UTFTUBTWHNJKBO-UHFFFAOYSA-N` | 1.0 | 1.0 | 422 | `fbe0498a772813f0` | `PB-Unseen-100` | `4uh1,5fvq,5fvr` |
| 53 | `G4GROUP:f928b343929f7d7ac365` | Tier-B_Relaxed-Conditions | Ki | `NIAAGQAEVGMHPM-UHFFFAOYSA-N` | 1.0 | 1.0 | 300 | `1af8d0c236b5cabc` | `Sealed-R4-Drug-120` | `2z94` |

### Stage 1.3 wording correction (old files untouched)

- Retraction: The Stage 1.3 conclusion must not be read as 'N>=200 unreachable under any rule correction/revision'; that broader claim is retracted. The Stage 1.3 evidence files remain untouched for provenance.
- Corrected Korean wording (exact): `현재 동결 기준 및 조사된 복구 시나리오에서 하한 미달`
- Corrected English: Under the current frozen rules and the investigated recovery scenarios only — not under any possible rule revision — the N>=200 lower bound is not met.
- Old quote: exact-rule recovery=0; hypothetical near-identical recovery with strict local cached CIF 3D confirmation yields 25 new Tier-A groups, all removed by existing leakage filters (0 clean new groups); metadata-only upper bound yields 98 new Tier-A groups, 0 clean under strict leakage filters; even ignoring fail-closed missing-contact-set and unscanned-new-ligand flags (not allowed) at most 37 new Ki clean groups -> max total Tier-A Ki clean 33+37=70 <200 and Kd 5 <200; absolute theoretical all-2616-record dedup upper bound has 727 Tier-A groups (126 Kd/601 Ki) but assumes all rules satisfied and cannot be reached without new authorized data acquisition and governance verification.

## 2. Full BindingDB CC BY 4.0 archive discovery & raw audit

- Catalog `https://www.bindingdb.org/rwd/bind/chemsearch/marvin/Download.jsp` HTTP `200` bytes `33352`; archive `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/BindingDB_All_202612_tsv.zip` bytes `594896669` md5 `e7742cf2bb73e7febe4430f7bc2f2d3e` sidecar match `True` sha256 `35d5d09c35e296162a66216d471038e6c3415a7a54a024bc2c1e37149bfcb86c`
- Raw rows **`3247008`**; direct CC BY 4.0 whitelist rows **`93088`**; rejected rows **`3153920`**; raw source counts `{"CSAR": 818, "ChEMBL": 1658234, "Curated from the literature by BindingDB": 93088, "D3R": 2990, "PDSP Ki": 27715, "PubChem": 102553, "Taylor Research Group, UCSD": 274, "US Patent": 1351383, "WIPO": 9953}`
- Direct-only JSONL `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/direct_ccby_rows.jsonl` bytes `57426292` sha `7ee346214e4509d3fb0e4f6532cfa81561c54163b34b2eb112af60a6537386ae`; no restricted-row dataset created
- Downloads estimate `594935919` bytes (<=15 GiB=`True`); disk free `125.488` GiB (>=50 GiB=`True`); max HTTP workers `1`

## 3. Full CC BY 4.0 direct-curated funnel

- Funnel counts `{"candidate_endpoints_after_stage1_strict_rules_and_rdkit": 2628, "direct_ccby_whitelist_rows": 93088, "empty_2d_no_pdb_rows": 86283, "ic50_or_ec50_only_rows": 3732, "malformed_pdb_rows": 0, "no_affinity_field_rows": 448, "numeric_endpoints_on_valid_pdb_rows": 2628, "raw_bindingdb_all_rows": 3247008, "rejected_non_direct_rows": 3153920, "rows_with_numeric_kd_or_ki": 2625, "unique_candidate_pdb_ids": 11983, "valid_pdb_id_rows": 6805}`
- Ligand match `{"ligand_match_connectivity_block_and_formula": 336, "ligand_match_exact_inchikey": 65519, "pdb_occurrences_checked": 66474, "pdb_occurrences_metadata_missing": 26, "pdb_occurrences_metadata_present": 66448, "pdb_occurrences_no_ligand_match": 593, "records_with_ligand_match": 2617, "records_without_ligand_match": 11}`
- Sequence verification `{"endpoint_records_no_ligand_match": 11, "endpoint_records_no_verifying_sequence_match": 2040, "endpoint_records_with_verified_structure_metadata": 577, "ligand_and_sequence_matched_pdb_occurrences": 1185, "ligand_matched_pdb_occurrences_sequence_mismatch": 64670, "verified_unique_pdb_count": 458}`
- mmCIF confirmation `{"confirmed_records": 576, "confirmed_unique_pdb_count": 455, "hits_ligand_and_sequence_confirmed": 1180, "hits_ligand_atoms_confirmed": 1180, "hits_ligand_atoms_not_confirmed": 5, "unconfirmed_records": 1, "unique_pdbs_with_cif_parsed": 458}`; new CIFs downloaded `0`
- Binding-site contact sets: target seqs `123`, with contacts `116`, missing `7`, total sets `429`
- Dedup `{"assay_type_counts": {"Kd": 99, "Ki": 229}, "conflict_groups": 16, "groups_total": 328, "input_confirmed_records": 576, "input_records": 576, "kept_groups": 328, "new_group_ids_vs_stage1_328": [], "overlap_with_stage1_328_groups": 328, "tier_condition_counts": {"Tier-A_Strict": 167, "Tier-B_Relaxed-Conditions": 161}, "unique_groups": 344}`
- Prior-cohort leakage: hits `3369`, flag counts `{"binding_site_contact_set_missing_for_some_target_seq": 8, "binding_site_identity_ge_0.40": 296, "full_chain_identity_ge_0.30": 218, "ligand_exact_canonical_smiles_overlap": 57, "ligand_exact_inchikey_overlap": 57, "ligand_tanimoto_ge_0.85": 63, "lit_pcba_ligand_exact_canonical_smiles_overlap": 67, "lit_pcba_ligand_tanimoto_ge_0.85": 76, "pdb_id_overlap_raw_cell": 60, "pdb_id_overlap_verified": 22}`, clean groups **`18`**, qaln/taln binding-site>=0.40 groups `296`
- Binding-site 3D coverage status **`PARTIAL_3D_SITE_UNVERIFIED`** (`["candidate_contact_sets_incomplete:116/123 (missing 7)", "prior_3d_contact_extraction_not_executed"]`)

## 4. Projected unified splits, governance verifier, gate & N>=200 verdict

- Projected clean groups `18`, components `9`, splits `{"calibration": 0, "dev": 3, "independent_eval": 6, "train": 9}`
- Governance verifier `verify_unified_split_independence`: pass=`True`, violations=`0`, unique_group_count=`18`, unique_tier_a_eval_counts=`{"Kd": 0, "Ki": 2}`
- Projected Tier-A Strict unique group counts `{"Kd": 0, "Ki": 3}`; projected Tier-A independent_eval counts `{"Kd": 0, "Ki": 2}`
- Official gate (binding-site PARTIAL): **`BLOCKED`**, failed checks `['binding_site_coverage_not_verified_3d_complete', 'tier_a_eval_min_n_not_met']`
- Hypothetical if 3D binding-site coverage later verified (not authorized): verdict `BLOCKED`, failed checks `['tier_a_eval_min_n_not_met']`
- Diagnose sensitivity `{"claim_flags": {"calibrated": false, "claim_safe": false, "product_qualified": false, "scientific_validity_green": false, "scientifically_validated": false}, "diagnostic_floor_valid": true, "diagnostic_min_eval_n": 200, "diagnostic_only": true, "max_tier_a_eval_count": 2, "official_failed_checks": ["binding_site_coverage_not_verified_3d_complete", "tier_a_eval_min_n_not_met"], "official_promotion_authorized": false, "official_verdict": "BLOCKED", "would_meet_diagnostic_floor": false}`
- Net new vs Stage 1 legacy baseline `{"net_new_full_direct_minus_articles_legacy": {"clean_groups": -53, "tier_a_strict_independent_eval_counts": {"Kd": -1, "Ki": -2}, "tier_a_strict_unique_group_counts": {"Kd": -5, "Ki": -30}}, "stage1_4_full_bindingdb_direct_projected": {"clean_groups": 18, "split_counts_projected": {"calibration": 0, "dev": 3, "independent_eval": 6, "train": 9}, "tier_a_strict_independent_eval_counts": {"Kd": 0, "Ki": 2}, "tier_a_strict_unique_group_counts": {"Kd": 0, "Ki": 3}}, "stage1_articles_corrected_qaln_taln_18_clean": {"clean_groups": 18, "split_counts_using_stage1_1_v2_manifest": {"calibration": 1, "dev": 7, "independent_eval": 8, "train": 2}, "tier_a_strict_split_counts_using_stage1_1_v2_manifest": {"independent_eval|Ki": 3}, "tier_a_strict_unique_group_counts": {"Kd": 0, "Ki": 3}, "tier_b_relaxed_counts": {"Kd": 8, "Ki": 7}}, "stage1_articles_legacy_baseline_71_clean": {"clean_groups": 71, "note": "Stage 1 Articles baseline before corrected qaln/taln binding-site cut; historical Stage 1.1 v2 manifest preserved untouched.", "tier_a_strict_independent_eval_counts": {"Kd": 1, "Ki": 4}, "tier_a_strict_unique_group_counts": {"Kd": 5, "Ki": 33}}}`
- **N>=200 verdict**: `{"honest_verdict": "FAIL: projected Tier-A Strict independent_eval counts {'Kd': 0, 'Ki': 2} remain far below N>=200; binding-site 3D coverage stays PARTIAL_3D_SITE_UNVERIFIED; gate BLOCKED on ['binding_site_coverage_not_verified_3d_complete', 'tier_a_eval_min_n_not_met'].", "max_tier_a_eval_count": 2, "n_ge_200_met": false, "official_failed_checks": ["binding_site_coverage_not_verified_3d_complete", "tier_a_eval_min_n_not_met"], "official_gate_verdict": "BLOCKED", "projected_tier_a_independent_eval_counts": {"Kd": 0, "Ki": 2}, "threshold_min_eval_n": 200}`

## 5. Limitations / unknowns

- BindingDB All_202612 archive is a mixed official release: only 93,088 of 3,247,008 raw rows carry the strict direct BindingDB raw Curation/DataSource label; all other 3,153,920 rows are restricted/unknown sources and were rejected/never written to any derived dataset.
- Local Stage 1 BindingDB Articles snapshot (93,709 rows; 93,023 direct) differs slightly from All_202612 direct subset (93,088 direct rows): full direct has 2 extra candidate endpoint records/PDB IDs 4ug2,4uhr plus 65 extra direct rows overall and is missing 1 local candidate record; full funnel is computed from the All archive, baseline comparisons are explicit.
- RCSB metadata for overlapping PDB IDs was reused from frozen Stage 1 CC0 caches; only IDs missing from frozen cache were queried live via GraphQL with retry/backoff (10 light IDs -> 2 returned 4ug2/4uhr; 8 absent) and missing verified CIFs only downloaded when absent locally; all HTTP provenance is in bindingdb_full/http_requests.jsonl.
- Binding-site 3D coverage remains PARTIAL_3D_SITE_UNVERIFIED: prior-side 3D contact reference sets extracted=0/5,084 PDBs and candidate contact-set coverage is incomplete for some target sequences; no full 3D binding-site zero-leakage claim is made; hypothetical gate result if 3D coverage were later verified is clearly separated.
- LIT-PCBA ligand scan was not re-run over the full 1.5M library for any new group ligand absent from the frozen Stage1 manually scanned set; such groups are fail-closed flagged UNKNOWN_NOT_SCANNED; no overclaim.
- BindingDB CC BY 4.0 license basis comes from frozen Stage 1 contract/raw label whitelist; catalog page was inspected live and download links recorded; no definitive legal conclusions beyond documented terms; no restricted-source archive was downloaded or ingested.
- Original /tmp/step11_stage1/mmseqs_ready.json receipt is absent after environment tmp cleanup; gate MMseqs2 input revalidates frozen Stage 1.1 attestation plus current raw binary/stage meta/output SHAs and Stage 1.4 new qaln/taln stage SHAs; absence documented.
- PR #653 qaln/taln reproduction uses exactly cached Stage 1 FASTAs and same MMseqs2 options with corrected gapped qaln,taln output; legacy Stage 1 qseq/tseq data are rejected and fail closed (3324/3369 legacy rows fail length validation).
- Full archive compressed download 594,896,669 bytes; uncompressed ~9.02 GB was never extracted as a whole; only direct-only compact JSONL and derived direct-only files were written; disk free remains above 50 GiB and total downloads under 15 GiB.
- All claim_flags remain False; results are research/discovery only, not product/scientific qualification.
