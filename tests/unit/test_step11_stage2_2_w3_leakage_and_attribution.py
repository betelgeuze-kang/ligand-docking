"""Unit tests for Step 11 Stage 2.2 W3 eligibility gate engine.

CI-safe: every test that touches ``/home/betelgeuze/.betelgeuze/...`` local
artifacts calls ``pytest.skip`` when they are absent.  The synthetic end-to-end
tests use small self-contained fixtures and a pure-Python fake MMseqs2 search
backend, while separate tests exercise the real pinned MMseqs2 ``15-6f452``
binary when available.
"""

from __future__ import annotations

import gzip
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

MODULE_PATH = (
    Path(__file__).resolve().parents[2]
    / "benchmarks"
    / "docking_search_v2"
    / "step11_stage2_2_leakage_and_attribution.py"
)


def _load_module():
    name = "step11_stage2_2_leakage_and_attribution_under_test"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def m():
    previous = sys.modules.get("torch", "ABSENT")
    sys.modules.setdefault("torch", None)
    module = _load_module()
    yield module
    if previous == "ABSENT":
        sys.modules.pop("torch", None)
    else:
        sys.modules["torch"] = previous


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Synthetic fixture builders
# ---------------------------------------------------------------------------

_AA = "ACDEFGHIKLMNPQRSTVWY"


def _unique_sequence(name: str, length: int = 40) -> str:
    """Deterministic pseudo-random sequence with low unrelated identity."""
    digest = hashlib.sha256(name.encode()).digest()
    chars = []
    state = int.from_bytes(digest, "big")
    for index in range(length):
        state = (state * 6364136223846793005 + 1442695040888963407) % (
            1 << 64
        )
        chars.append(_AA[(state >> 32) % len(_AA)])
    return "".join(chars)


def _mutate(sequence: str, positions) -> str:
    chars = list(sequence)
    for index in positions:
        current = chars[index]
        replacement = _AA[(_AA.index(current) + 3) % len(_AA)]
        chars[index] = replacement
    return "".join(chars)


def _read_fasta(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    current = None
    chunks: list[str] = []
    for line in path.read_text().splitlines():
        if line.startswith(">"):
            if current is not None:
                out[current] = "".join(chunks)
            current = line[1:].split()[0]
            chunks = []
        else:
            chunks.append(line.strip())
    if current is not None:
        out[current] = "".join(chunks)
    return out


def _fake_search_factory(m):
    """Pure-Python MMseqs2-like local/full-length alignment backend."""

    def fake_search(
        query_fasta,
        target_fasta,
        output_tsv,
        meta_path,
        tmp_dir,
        params,
        *,
        force=False,
        mmseqs_binary=None,
        expected_binary_sha256=None,
        command_runner=None,
    ):
        from pathlib import Path

        normalized = m._normalize_search_params(params)
        fmt = normalized["format_output"]
        fmt_cols = tuple(str(fmt).split(","))
        query_records = _read_fasta(Path(query_fasta))
        target_records = _read_fasta(Path(target_fasta))
        min_seq_id = float(normalized["min_seq_id"])
        rows: list[str] = []
        for qid, qseq in query_records.items():
            for tid, tseq in target_records.items():
                if len(qseq) != len(tseq) or not qseq:
                    continue
                matches = sum(1 for a, b in zip(qseq, tseq) if a == b)
                identity = matches / float(len(qseq))
                if identity < min_seq_id:
                    continue
                alnlen = len(qseq)
                values = {
                    "query": qid,
                    "target": tid,
                    "fident": f"{identity:.3f}",
                    "alnlen": str(alnlen),
                    "qlen": str(len(qseq)),
                    "tlen": str(len(tseq)),
                    "qstart": "1",
                    "qend": str(alnlen),
                    "tstart": "1",
                    "tend": str(alnlen),
                    "evalue": "1e-5",
                    "bits": "100",
                    "qaln": qseq,
                    "taln": tseq,
                }
                rows.append(
                    "\t".join(str(values.get(col, "")) for col in fmt_cols)
                )
        output_path = Path(output_tsv)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            ("\n".join(rows) + "\n") if rows else ""
        )
        qinfo = m.inspect_fasta(query_fasta)
        tinfo = m.inspect_fasta(target_fasta)
        provenance = {
            "schema": m.PROVENANCE_SCHEMA,
            "query_fasta_path": str(query_fasta),
            "query_fasta_sha256": qinfo["sha256"],
            "query_fasta_records": qinfo["records"],
            "query_fasta_bases": qinfo["bases"],
            "target_fasta_path": str(target_fasta),
            "target_fasta_sha256": tinfo["sha256"],
            "target_fasta_records": tinfo["records"],
            "target_fasta_bases": tinfo["bases"],
            "mmseqs_binary": str(m.MMSEQS_BINARY),
            "mmseqs_binary_sha256": m.MMSEQS_BINARY_SHA256_EXPECTED,
            "mmseqs_release": m.MMSEQS_RELEASE,
            "params": normalized,
        }
        provenance["binding_sha256"] = m.sha256_text(
            json.dumps(provenance, sort_keys=True, separators=(",", ":"))
        )
        meta = {
            "schema": m.PROVENANCE_SCHEMA,
            "provenance": provenance,
            "command": ["fake-mmseqs2"],
            "returncode": 0,
            "elapsed_sec": 0.0001,
            "rows": len(rows),
            "output_path": str(output_path),
            "output_sha256": m.sha256_file(output_path),
            "stderr_tail": "",
            "cache_hit": False,
            "cache_reason": "fake_backend",
        }
        Path(meta_path).parent.mkdir(parents=True, exist_ok=True)
        Path(meta_path).write_text(json.dumps(meta, indent=2) + "\n")
        return meta

    return fake_search


# ---------------------------------------------------------------------------
# Synthetic end-to-end environment
# ---------------------------------------------------------------------------


def _build_synthetic_environment(tmp_path: Path, m) -> dict:
    """Create a self-contained synthetic W2/manifest/reference/LIT world."""

    tmp_path.mkdir(parents=True, exist_ok=True)
    work_root = tmp_path / "work"
    vault_root = tmp_path / "vault"
    vault_root.mkdir(parents=True, exist_ok=True)
    seq_dir = tmp_path / "fixtures"
    seq_dir.mkdir(parents=True, exist_ok=True)

    # Canonical reference ligands (strict & verified) and combined extras.
    from rdkit import RDLogger

    RDLogger.DisableLog("rdApp.*")

    def _desc(smiles):
        return m._rdkit_mol_fp(smiles)

    ref_smiles_strict = ["CCO", "c1ccccc1"]
    ref_smiles_extra = ["CCCCCCCC"]  # combined protected only
    ref_smiles_verified = ["CCO"]
    strict_smiles_set = {_desc(s)["canonical_smiles"] for s in ref_smiles_strict}
    verified_smiles_set = {
        _desc(s)["canonical_smiles"] for s in ref_smiles_verified
    }
    extra_smiles_set = {_desc(s)["canonical_smiles"] for s in ref_smiles_extra}
    combined_smiles_set = strict_smiles_set | extra_smiles_set
    strict_ik = {_desc(s)["inchikey"] for s in ref_smiles_strict}
    verified_ik = {_desc(s)["inchikey"] for s in ref_smiles_verified}
    extra_ik = {_desc(s)["inchikey"] for s in ref_smiles_extra}
    combined_ik = strict_ik | extra_ik

    # Reference sequences.
    ref_full = {
        "R0": _unique_sequence("REF0"),
        "R1": _unique_sequence("REF1"),
        "R2": _unique_sequence("REF2"),
        "R3": _unique_sequence("REF3"),
    }
    extra_seq = _unique_sequence("EXTRA")
    site_s0 = "MKTAYIAKQR"
    site_f0 = "WYFGSLLKKT"
    site_exs = "ACDEFGHIKL"
    ref_site = {"S0": site_s0, "F0": site_f0}
    protected_full = {**ref_full, "ex:EXTRA:0": extra_seq}
    protected_site = {
        "S0": site_s0,
        "F0": site_f0,
        "exs:EXTRA:0": site_exs,
    }
    ref_full_path = seq_dir / "ref_full.fasta"
    ref_full_path.write_text(
        "".join(f">{k}\n{v}\n" for k, v in ref_full.items())
    )
    ref_full_map = [
        {
            "id": rid,
            "seq_sha256": _sha256_text(seq),
            "length": len(seq),
            "cohorts": ["synthetic_ref"],
            "pdb_ids": [f"ref{idx}"],
            "n_pdb_ids": 1,
        }
        for idx, (rid, seq) in enumerate(ref_full.items())
    ]
    (seq_dir / "ref_full_map.json").write_text(
        json.dumps(ref_full_map, indent=2)
    )
    ref_site_path = seq_dir / "ref_site.fasta"
    ref_site_path.write_text(
        "".join(f">{k}\n{v}\n" for k, v in ref_site.items())
    )
    ref_site_map = [
        {
            "id": "S0",
            "length": len(site_s0),
            "cohorts": ["synthetic_ref"],
            "pdb_ids": ["sref1"],
            "ref_type": "crystal_site_le5A",
        },
        {
            "id": "F0",
            "length": len(site_f0),
            "cohorts": ["synthetic_ref"],
            "pdb_ids": ["sref2"],
            "ref_type": "full_chain_fallback",
        },
    ]
    (seq_dir / "ref_site_map.json").write_text(
        json.dumps(ref_site_map, indent=2)
    )
    protected_full_path = seq_dir / "protected_full_targets.fasta"
    protected_full_path.write_text(
        "".join(f">{k}\n{v}\n" for k, v in protected_full.items())
    )
    protected_site_path = seq_dir / "protected_site_targets.fasta"
    protected_site_path.write_text(
        "".join(f">{k}\n{v}\n" for k, v in protected_site.items())
    )
    protected_refs = {
        "counts": {
            "combined_full_target_sequences": len(protected_full),
            "combined_site_target_sequences": len(protected_site),
        },
        "full_target_sources": {
            **{rid: "prior_g4" for rid in ref_full},
            "ex:EXTRA:0": "existing772",
        },
        "site_target_sources": {
            "S0": "prior_g4_crystal_site_le5A",
            "F0": "prior_g4_full_chain_fallback",
            "exs:EXTRA:0": "existing772_crystal_site_le5A",
        },
        "reference_ligand_sets_by_source": {
            "prior_g4_smiles": sorted(strict_smiles_set),
            "prior_g4_inchikeys": sorted(strict_ik),
            "existing772_smiles": sorted(extra_smiles_set),
            "existing772_inchikeys": sorted(extra_ik),
            "priority313_smiles": [],
            "priority313_inchikeys": [],
        },
        "reference_ligand_smiles": sorted(combined_smiles_set),
        "reference_ligand_inchikeys": sorted(combined_ik),
        "reference_pdb_ids_by_source": {
            "prior_g4_lower": ["refpdb1", "ovlp"],
            "existing772_lower": ["extrapdb"],
            "priority313_lower": [],
        },
        "reference_pdb_ids": sorted(
            {"refpdb1", "ovlp", "extrapdb"}
        ),
    }
    protected_refs_path = seq_dir / "protected_reference_sequences.json"
    protected_refs_path.write_text(json.dumps(protected_refs, indent=2))
    scope_sets = {
        m.SCOPE_STRICT: {
            "pdb_ids": ["refpdb1", "ovlp"],
            "ligand_canonical_smiles": sorted(strict_smiles_set),
            "ligand_inchikeys": sorted(strict_ik),
            "full_target_ids": sorted(ref_full),
            "site_target_ids": ["S0", "F0"],
        },
        m.SCOPE_VERIFIED: {
            "pdb_ids": ["refpdb1"],
            "ligand_canonical_smiles": sorted(verified_smiles_set),
            "ligand_inchikeys": sorted(verified_ik),
            "full_target_ids": ["R0", "R3"],
            "site_target_ids": ["S0"],
        },
    }
    scope_sets_path = seq_dir / "part_b_g4_scope_sets.json"
    scope_sets_path.write_text(json.dumps(scope_sets, indent=2))

    # Specific synthetic sequences.
    a_seq = _unique_sequence("A")
    b_seq = _unique_sequence("B")
    c1_seq = _unique_sequence("C1")
    c2_seq = _mutate(c1_seq, range(0, 8))
    s1_seq = _unique_sequence("S1PREFIX")[:20] + _unique_sequence("S1SUFFIX")[:20]
    s2_seq = _unique_sequence("S2PREFIX")[:20] + _unique_sequence("S2SUFFIX")[:20]
    mid_seq = s1_seq[:20] + s2_seq[20:]
    # Ensure S1 and S2 do not directly match (distinct 20aa halves).
    leak_full_seq = _mutate(ref_full["R0"], range(0, 8))
    union_a_seq = _unique_sequence("UNIONA")
    union_b_seq = _mutate(ref_full["R2"], range(0, 8))
    site_leak_seq = _unique_sequence("SITELEAKCHAIN")
    site_clean_seq = _unique_sequence("SITECLEANCHAIN")
    fallback_leak_seq = _unique_sequence("FALLBACKLEAKCHAIN")
    site_missing_seq = _unique_sequence("SITEMISSINGCHAIN")
    lig_exact_seq = _unique_sequence("LIGEXACTCHAIN")
    lig_pdb_seq = _unique_sequence("LIGPDBCHAIN")
    lig_lit_seq = _unique_sequence("LIGLITCHAIN")
    lig_combined_seq = _unique_sequence("LIGCOMBINEDCHAIN")
    combined_leak_seq = extra_seq
    contradict_seq = _unique_sequence("CONTRADICTCHAIN")
    miss_seq_seq = _unique_sequence("MISSINGSEQCHAIN")
    missing_contacts_seq = _unique_sequence("MISSINGCONTACTSCHAIN")
    xleak_seq = _unique_sequence("XLEAKCHAIN")
    xseq_seq = _unique_sequence("P4ONLY")  # equals p4cc train sequence
    p4_train_aa = _unique_sequence("P4TRAIN1")
    p4_train_bb = _unique_sequence("P4TRAIN2")
    p4_only_seq = xseq_seq

    safe_site_clean = _mutate(site_s0, range(0, 7))  # 3/10 = 0.30 identity
    normal_site = "HHHHEEEEGG"  # low identity to all synthetic site targets
    for _target_site in (site_s0, site_f0, site_exs):
        assert (
            sum(a == b for a, b in zip(normal_site, _target_site)) / 10
            < 0.40
        )
    safe_ligand = "CC(=O)Oc1ccccc1C(=O)O"  # aspirin
    lit_ligand = "CCN(CC)CCOC(=O)c1ccccc1"  # procaine
    p4_only_ligand = "CCCCC(=O)O"  # valeric acid
    combined_only_ligand = "CCCCCCCC"  # octane

    def _chain_record(
        auth_id,
        sequence,
        site_sequence,
        residue_count=5,
        atom_count=12,
        min_dist=3.1,
    ):
        record = {
            "auth_asym_id": auth_id,
            "label_asym_id": auth_id,
            "entity_id": f"E{auth_id}",
            "contact_residue_count": residue_count,
            "contact_atom_count": atom_count,
            "min_heavy_atom_distance_angstrom": min_dist,
            "seq_sha256": _sha256_text(sequence),
            "polymer_sequence": sequence,
            "sequence_source": "synthetic",
        }
        if site_sequence is not None:
            record["binding_site_sequence"] = site_sequence
            record["binding_site_length"] = len(site_sequence)
        return record

    def _contacts(
        contacting_chains,
        all_polymer_chains=None,
        ligand_ccd="LIG",
    ):
        all_chains = all_polymer_chains
        if all_chains is None:
            all_chains = [
                {
                    "auth_asym_id": rec["auth_asym_id"],
                    "label_asym_id": rec.get("label_asym_id", rec["auth_asym_id"]),
                    "seq_sha256": rec["seq_sha256"],
                    "polymer_sequence": rec.get("polymer_sequence"),
                    "sequence_length": len(rec.get("polymer_sequence") or ""),
                }
                for rec in contacting_chains
                if rec.get("polymer_sequence")
            ]
        return {
            "ligand_ccd": ligand_ccd,
            "ligand_chain": "L",
            "ligand_seqid": "1",
            "ligand_heavy_atom_count": 20,
            "contact_cutoff_angstrom": 5.0,
            "contacting_chains": contacting_chains,
            "contacting_chain_count": len(contacting_chains),
            "all_polymer_chains": all_chains,
            "binding_site_sequence_order": "polymer_chain_residue_order",
        }

    # Define entries: (pdb_id, prelim_cluster, seq_for_metadata, ligand_smiles,
    #                  resolution, r_free, w2_entry_payload)
    structures = []

    def _add_structure(
        pdb_id,
        prelim_cluster,
        sequence,
        ligand_smiles,
        *,
        resolution=2.0,
        r_free=0.20,
        contacts=None,
        pb_kind="pass",
        extra_metadata_sequences=None,
        site_sequence=normal_site,
    ):
        structures.append(
            {
                "pdb_id": pdb_id,
                "prelim_cluster": prelim_cluster,
                "sequence": sequence,
                "extra_metadata_sequences": extra_metadata_sequences or [],
                "ligand_smiles": ligand_smiles,
                "resolution": resolution,
                "r_free": r_free,
                "contacts": contacts,
                "pb_kind": pb_kind,
                "site_sequence": site_sequence,
            }
        )

    # PB passing clean/duplicate cluster PC_A: A1, A2, A3 same sequence.
    for pdb_id, res, rfree in (
        ("A1", 2.0, 0.20),
        ("A2", 1.8, 0.25),
        ("A3", 1.8, 0.18),
    ):
        _add_structure(
            pdb_id,
            "PC_A",
            a_seq,
            safe_ligand,
            resolution=res,
            r_free=rfree,
            contacts=_contacts(
                [_chain_record("A", a_seq, normal_site, 6, 15, 2.8)]
            ),
            site_sequence=normal_site,
        )
    # PC_B: single clean structure B1.
    _add_structure(
        "B1",
        "PC_B",
        b_seq,
        safe_ligand,
        contacts=_contacts(
            [_chain_record("A", b_seq, normal_site)]
        ),
    )
    # PC_C1 / PC_C2 merge into one final binding-chain cluster.
    _add_structure(
        "C1",
        "PC_C1",
        c1_seq,
        safe_ligand,
        contacts=_contacts([_chain_record("A", c1_seq, normal_site)]),
    )
    _add_structure(
        "C2",
        "PC_C2",
        c2_seq,
        safe_ligand,
        contacts=_contacts([_chain_record("A", c2_seq, normal_site)]),
    )
    # PC_SPLIT: S1, S2 connected only via non-surviving MID.
    _add_structure(
        "S1",
        "PC_SPLIT",
        s1_seq,
        safe_ligand,
        contacts=_contacts([_chain_record("A", s1_seq, normal_site)]),
    )
    _add_structure(
        "S2",
        "PC_SPLIT",
        s2_seq,
        safe_ligand,
        contacts=_contacts([_chain_record("A", s2_seq, normal_site)]),
    )
    _add_structure(
        "MID",
        "PC_MID",
        mid_seq,
        "CCO",  # leaks strict-scope reference ligand, excluded post-gates
        contacts=_contacts([_chain_record("A", mid_seq, normal_site)]),
    )
    # Union partner leakage: primary clean chain A, partner chain B leaks R2.
    _add_structure(
        "UNIONLEAK",
        "PC_UNION",
        union_a_seq,
        safe_ligand,
        extra_metadata_sequences=[union_b_seq],
        contacts=_contacts(
            [
                _chain_record("A", union_a_seq, normal_site, 9, 25, 2.4),
                _chain_record(
                    "B", union_b_seq, normal_site, 4, 9, 3.0
                ),
            ],
            ligand_ccd="LIG",
        ),
    )
    # Full-chain strict leak.
    _add_structure(
        "LEAKFULL",
        "PC_LEAKFULL",
        leak_full_seq,
        safe_ligand,
        contacts=_contacts([_chain_record("A", leak_full_seq, normal_site)]),
    )
    # Combined protected-only sequence leak (existing772 EXTRA).
    _add_structure(
        "COMBINEDLEAK",
        "PC_COMBINED",
        combined_leak_seq,
        safe_ligand,
        contacts=_contacts(
            [_chain_record("A", combined_leak_seq, normal_site)]
        ),
    )
    # Site gapped true crystal / fallback / missing / clean boundary.
    _add_structure(
        "SITELEAK",
        "PC_SITE",
        site_leak_seq,
        safe_ligand,
        contacts=_contacts(
            [_chain_record("A", site_leak_seq, site_s0)]
        ),
    )
    _add_structure(
        "SITECLEAN",
        "PC_SITE",
        site_clean_seq,
        safe_ligand,
        contacts=_contacts(
            [_chain_record("A", site_clean_seq, safe_site_clean)]
        ),
    )
    _add_structure(
        "FALLBACKLEAK",
        "PC_SITE",
        fallback_leak_seq,
        safe_ligand,
        contacts=_contacts(
            [_chain_record("A", fallback_leak_seq, site_f0)]
        ),
    )
    _add_structure(
        "SITEMISSING",
        "PC_SITE",
        site_missing_seq,
        safe_ligand,
        contacts=_contacts(
            [_chain_record("A", site_missing_seq, None)]
        ),
    )
    # Ligand exact / PDB overlap / LIT / combined-only ligand leaks.
    _add_structure(
        "LIGEXACT",
        "PC_LIG",
        lig_exact_seq,
        "CCO",
        contacts=_contacts([_chain_record("A", lig_exact_seq, normal_site)]),
    )
    _add_structure(
        "OVLP",
        "PC_LIG",
        lig_pdb_seq,
        safe_ligand,
        contacts=_contacts([_chain_record("A", lig_pdb_seq, normal_site)]),
    )
    _add_structure(
        "LIGLIT",
        "PC_LIG",
        lig_lit_seq,
        lit_ligand,
        contacts=_contacts([_chain_record("A", lig_lit_seq, normal_site)]),
    )
    _add_structure(
        "LIGCOMBINED",
        "PC_LIG",
        lig_combined_seq,
        combined_only_ligand,
        contacts=_contacts(
            [_chain_record("A", lig_combined_seq, normal_site)]
        ),
    )
    # Contradictory contact counts / duplicate auth chain IDs -> UNKNOWN.
    _add_structure(
        "CONTRADICT",
        "PC_ATTR",
        contradict_seq,
        safe_ligand,
        contacts=_contacts(
            [
                {
                    **_chain_record("A", contradict_seq, normal_site),
                    "contact_residue_count": 5,
                    "contact_atom_count": 3,
                }
            ]
        ),
    )
    _add_structure(
        "DUPLICATE_CHAIN",
        "PC_ATTR",
        _unique_sequence("DUPLICATE_A"),
        safe_ligand,
        contacts=_contacts(
            [
                _chain_record("A", _unique_sequence("DUPLICATE_A"), normal_site),
                _chain_record("A", _unique_sequence("DUPLICATE_B"), normal_site),
            ],
            all_polymer_chains=[],
        ),
    )
    _add_structure(
        "MISSINGSEQ",
        "PC_ATTR",
        miss_seq_seq,
        safe_ligand,
        contacts=_contacts(
            [
                {
                    "auth_asym_id": "A",
                    "contact_residue_count": 5,
                    "contact_atom_count": 12,
                    "min_heavy_atom_distance_angstrom": 3.0,
                }
            ],
            all_polymer_chains=[],
        ),
    )
    _add_structure(
        "MISSINGCONTACTS",
        "PC_ATTR",
        missing_contacts_seq,
        safe_ligand,
        contacts={
            "ligand_ccd": "LIG",
            "contacting_chains": [],
            "all_polymer_chains": [
                {
                    "auth_asym_id": "A",
                    "seq_sha256": _sha256_text(missing_contacts_seq),
                    "polymer_sequence": missing_contacts_seq,
                }
            ],
        },
    )
    # Clean structures overlapping P4 (audit-only) only.
    _add_structure(
        "XLEAK",
        "PC_P4AUDIT_X",
        xleak_seq,
        p4_only_ligand,
        contacts=_contacts(
            [_chain_record("A", xleak_seq, safe_site_clean)]
        ),
    )
    _add_structure(
        "XSEQ",
        "PC_P4AUDIT_S",
        xseq_seq,
        safe_ligand,
        contacts=_contacts(
            [_chain_record("A", xseq_seq, safe_site_clean)]
        ),
    )
    # Non-PB-passing entries.
    _add_structure(
        "NONPB_CRYST",
        "PC_NONPB",
        _unique_sequence("NONPB_CRYST"),
        safe_ligand,
        contacts=None,
        pb_kind="cryst_reject",
    )
    _add_structure(
        "NONPB_PB",
        "PC_NONPB",
        _unique_sequence("NONPB_PB"),
        safe_ligand,
        contacts=None,
        pb_kind="pb_reject",
    )
    _add_structure(
        "NONPB_DL",
        "PC_NONPB",
        _unique_sequence("NONPB_DL"),
        safe_ligand,
        contacts=None,
        pb_kind="download_fail",
    )

    # Manifest and W2 detail.
    sids: dict[str, str] = {}
    sid_counter = 0

    def _sid_for(sequence):
        nonlocal sid_counter
        for sid, seq in sids.items():
            if seq == sequence:
                return sid
        sid = f"s{sid_counter:06d}"
        sid_counter += 1
        sids[sid] = sequence
        return sid

    manifest_entries = []
    w2_entries = []
    prelim_members: dict[str, list[str]] = {}
    for item in structures:
        pdb_id = item["pdb_id"]
        prelim_members.setdefault(item["prelim_cluster"], []).append(pdb_id)
        ligand = item["ligand_smiles"]
        desc = _desc(ligand)
        chosen = {
            "ccd": "LIG",
            "name": "Synthetic ligand",
            "smiles": ligand,
            "inchikey": desc["inchikey"],
            "formula": "C10 H10",
            "mw": 200.0,
            "heavy_atoms": 15,
            "rotors": 2,
            "stereo_specified": True,
        }
        metadata_sequences = [item["sequence"]] + list(
            item["extra_metadata_sequences"]
        )
        manifest_entry = {
            "pdb_id": pdb_id,
            "year": 2024,
            "sequences": [_sid_for(s) for s in metadata_sequences],
            "preliminary_cluster_id": item["prelim_cluster"],
            "preliminary_cluster_size": 0,
            "initial_release_date": "2024-06-01T00:00:00Z",
            "resolution": item["resolution"],
            "r_free": item["r_free"],
            "chosen_ligand": chosen,
            "passing_ligand_count": 1,
            "source_flags": {},
        }
        manifest_entries.append(manifest_entry)
        pb_kind = item["pb_kind"]
        if pb_kind == "pass":
            contacts = item["contacts"]
            if contacts is None:
                contacts = _contacts(
                    [
                        _chain_record(
                            "A", item["sequence"], item["site_sequence"]
                        )
                    ]
                )
            w2_contacts = dict(contacts)
            if "contacting_chains" in w2_contacts:
                w2_contacts["contacting_chains"] = [
                    dict(rec) for rec in w2_contacts["contacting_chains"]
                ]
            w2_contacts["all_polymer_chains"] = [
                dict(rec) for rec in w2_contacts.get("all_polymer_chains") or []
            ]
            w2_entry = {
                "pdb_id": pdb_id,
                "year": 2024,
                "preliminary_cluster_id": item["prelim_cluster"],
                "preliminary_cluster_size": 0,
                "initial_release_date": "2024-06-01T00:00:00Z",
                "resolution": item["resolution"],
                "r_free": item["r_free"],
                "source_flags": {},
                "chosen_ligand": chosen,
                "download": {"ok": True, "cif_sha256": "abc"},
                "crystallography": {"status": "pass", "reason": None},
                "posebusters": {
                    "status": "pass",
                    "pb": {
                        "dock": {"all_pass": True, "failed": []},
                        "redock": {"all_pass": True, "failed": []},
                    },
                },
                "pb_pass": True,
                "contacts": w2_contacts,
            }
        elif pb_kind == "cryst_reject":
            w2_entry = {
                "pdb_id": pdb_id,
                "year": 2024,
                "preliminary_cluster_id": item["prelim_cluster"],
                "preliminary_cluster_size": 0,
                "initial_release_date": "2024-06-01T00:00:00Z",
                "resolution": item["resolution"],
                "r_free": item["r_free"],
                "source_flags": {},
                "chosen_ligand": chosen,
                "download": {"ok": True, "cif_sha256": "abc"},
                "crystallography": {
                    "status": "reject",
                    "reason": "occupancy_not_one",
                },
                "posebusters": None,
                "pb_pass": False,
                "contacts": None,
            }
        elif pb_kind == "pb_reject":
            w2_entry = {
                "pdb_id": pdb_id,
                "year": 2024,
                "preliminary_cluster_id": item["prelim_cluster"],
                "preliminary_cluster_size": 0,
                "initial_release_date": "2024-06-01T00:00:00Z",
                "resolution": item["resolution"],
                "r_free": item["r_free"],
                "source_flags": {},
                "chosen_ligand": chosen,
                "download": {"ok": True, "cif_sha256": "abc"},
                "crystallography": {"status": "pass", "reason": None},
                "posebusters": {"status": "reject", "reason": "pb_failed"},
                "pb_pass": False,
                "contacts": None,
            }
        else:  # download_fail
            w2_entry = {
                "pdb_id": pdb_id,
                "year": 2024,
                "preliminary_cluster_id": item["prelim_cluster"],
                "preliminary_cluster_size": 0,
                "initial_release_date": "2024-06-01T00:00:00Z",
                "resolution": item["resolution"],
                "r_free": item["r_free"],
                "source_flags": {},
                "chosen_ligand": chosen,
                "download": {"ok": False, "error": "synthetic"},
                "crystallography": None,
                "posebusters": None,
                "pb_pass": False,
                "contacts": None,
            }
        w2_entries.append(w2_entry)
    # Fill preliminary cluster sizes and member lists.
    preliminary_clusters = []
    for cid in sorted(prelim_members):
        members = sorted(prelim_members[cid])
        preliminary_clusters.append(
            {"cluster_id": cid, "members": members, "size": len(members)}
        )
        for entry in manifest_entries:
            if entry["preliminary_cluster_id"] == cid:
                entry["preliminary_cluster_size"] = len(members)
        for entry in w2_entries:
            if entry["preliminary_cluster_id"] == cid:
                entry["preliminary_cluster_size"] = len(members)
    # option_a FASTA mapping sids.
    option_a_fasta = seq_dir / "all_years_prefilter_unique_sequences.fasta"
    option_a_fasta.write_text(
        "".join(f">{sid}\n{seq}\n" for sid, seq in sorted(sids.items()))
    )
    manifest = {
        "schema_id": "betelgeuze.step11_stage2_2_frozen_population_1801/1.0.0",
        "window": "synthetic",
        "window_start_utc": "2015-01-01T00:00:00Z",
        "window_end_utc": "2026-12-23T00:00:00Z",
        "reference_scope": m.SCOPE_STRICT,
        "rule": "span_b",
        "n_entries": len(manifest_entries),
        "n_preliminary_clusters": len(preliminary_clusters),
        "preliminary_clusters": preliminary_clusters,
        "entries": manifest_entries,
    }
    manifest_path = seq_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2))
    manifest_sha = m.sha256_file(manifest_path)
    w2_detail = {
        "schema_id": "betelgeuze.step11_stage2_2_w2_structural_pb_1801_detail/1.0.0",
        "manifest_sha256": manifest_sha,
        "n_entries": len(w2_entries),
        "n_preliminary_clusters": len(preliminary_clusters),
        "contact_cutoff_angstrom": 5.0,
        "entries": w2_entries,
    }
    w2_path = seq_dir / "w2_structural_pb_1801_detail.json"
    w2_path.write_text(json.dumps(w2_detail, indent=2))

    # Synthetic LIT-PCBA manifest + two targets (4 rows total).
    lit_root = seq_dir / "lit_pcba"
    lit_root.mkdir(parents=True, exist_ok=True)
    t1_dir = lit_root / "T1"
    t2_dir = lit_root / "T2"
    t1_dir.mkdir()
    t2_dir.mkdir()

    def _write_gz(path: Path, rows: list[tuple[str, str]]):
        with gzip.open(path, "wt", encoding="utf-8") as handle:
            handle.write("ligand_id\tsmiles\n")
            for ligand_id, smiles in rows:
                handle.write(f"{ligand_id}\t{smiles}\n")
        return path

    t1_act = _write_gz(
        t1_dir / "actives.tsv.gz",
        [("act1", lit_ligand), ("act2", "CCCC")],
    )
    t1_dec = _write_gz(
        t1_dir / "decoys.tsv.gz", [("dec1", "CCCCC")]
    )
    t2_act = _write_gz(t2_dir / "actives.tsv.gz", [])
    t2_dec = _write_gz(
        t2_dir / "decoys.tsv.gz", [("dec2", "c1ccc2ccccc2c1")]
    )
    lit_metas = {}
    for tid, act, dec in (
        ("T1", t1_act, t1_dec),
        ("T2", t2_act, t2_dec),
    ):
        meta_path = lit_root / tid / "ligands_metadata.json"
        meta_payload = {
            "ligand_sets": {
                "actives_tsv_gz": {
                    "path": str(act),
                    "n": 2 if tid == "T1" else 0,
                    "sha256": m.sha256_file(act),
                },
                "decoys_tsv_gz": {
                    "path": str(dec),
                    "n": 1,
                    "sha256": m.sha256_file(dec),
                },
            }
        }
        meta_path.write_text(json.dumps(meta_payload, indent=2))
        lit_metas[tid] = str(meta_path)
    lit_manifest = {
        "targets": {
            "T1": {
                "status": "ok",
                "matched_smiles": 3,
                "metadata_path": lit_metas["T1"],
            },
            "T2": {
                "status": "ok",
                "matched_smiles": 1,
                "metadata_path": lit_metas["T2"],
            },
        }
    }
    lit_manifest_path = seq_dir / "lit_manifest.json"
    lit_manifest_path.write_text(json.dumps(lit_manifest, indent=2))

    # Synthetic P4/P5b training reference (p4cc is P4-only).
    p4_scopes = {
        "P4": {
            "pdb_ids": ["p4aa", "p4bb", "p4cc"],
            "ligand_records": {
                "p4aa": {
                    "raw_smiles": "Cn1cnc2c1c(=O)n(C)c(=O)n2C",
                    "canonical_smiles": _desc(
                        "Cn1cnc2c1c(=O)n(C)c(=O)n2C"
                    )["canonical_smiles"],
                    "inchikey": _desc("Cn1cnc2c1c(=O)n(C)c(=O)n2C")[
                        "inchikey"
                    ],
                },
                "p4bb": {
                    "raw_smiles": "Cc1ccc2c(c1)NC(=O)C2",
                    "canonical_smiles": _desc("Cc1ccc2c(c1)NC(=O)C2")[
                        "canonical_smiles"
                    ],
                    "inchikey": _desc("Cc1ccc2c(c1)NC(=O)C2")["inchikey"],
                },
                "p4cc": {
                    "raw_smiles": p4_only_ligand,
                    "canonical_smiles": _desc(p4_only_ligand)[
                        "canonical_smiles"
                    ],
                    "inchikey": _desc(p4_only_ligand)["inchikey"],
                },
            },
            "sequence_texts_by_hash": {
                _sha256_text(p4_train_aa): p4_train_aa,
                _sha256_text(p4_train_bb): p4_train_bb,
                _sha256_text(p4_only_seq): p4_only_seq,
            },
            "sequence_to_pdbs": {
                _sha256_text(p4_train_aa): ["p4aa"],
                _sha256_text(p4_train_bb): ["p4bb"],
                _sha256_text(p4_only_seq): ["p4cc"],
            },
        },
        "P5b": {
            "pdb_ids": ["p4aa", "p4bb"],
            "ligand_records": {
                "p4aa": {
                    "raw_smiles": "Cn1cnc2c1c(=O)n(C)c(=O)n2C",
                    "canonical_smiles": _desc(
                        "Cn1cnc2c1c(=O)n(C)c(=O)n2C"
                    )["canonical_smiles"],
                    "inchikey": _desc("Cn1cnc2c1c(=O)n(C)c(=O)n2C")[
                        "inchikey"
                    ],
                },
                "p4bb": {
                    "raw_smiles": "Cc1ccc2c(c1)NC(=O)C2",
                    "canonical_smiles": _desc("Cc1ccc2c(c1)NC(=O)C2")[
                        "canonical_smiles"
                    ],
                    "inchikey": _desc("Cc1ccc2c(c1)NC(=O)C2")["inchikey"],
                },
            },
            "sequence_texts_by_hash": {
                _sha256_text(p4_train_aa): p4_train_aa,
                _sha256_text(p4_train_bb): p4_train_bb,
            },
            "sequence_to_pdbs": {
                _sha256_text(p4_train_aa): ["p4aa"],
                _sha256_text(p4_train_bb): ["p4bb"],
            },
        },
    }
    p4_p5b_reference = {
        "scopes": p4_scopes,
        "provenance": {
            "synthetic": True,
            "p4_count": 3,
            "p5b_count": 2,
        },
    }

    paths = m.EnginePaths(
        manifest=manifest_path,
        w2_detail=w2_path,
        work_root=work_root,
        option_a_fasta=option_a_fasta,
        scope_sets=scope_sets_path,
        ref_full_fasta=ref_full_path,
        ref_site_fasta=ref_site_path,
        ref_full_map=seq_dir / "ref_full_map.json",
        ref_site_map=seq_dir / "ref_site_map.json",
        protected_refs=protected_refs_path,
        protected_full_fasta=protected_full_path,
        protected_site_fasta=protected_site_path,
        lit_manifest=lit_manifest_path,
        train_manifest=seq_dir / "unused_train.json",
        p4_audit_evidence=seq_dir / "unused_p4_evidence.json",
        p4_audit_work_dir=seq_dir / "unused_p4_work",
        p4_audit_mmseqs_dir=seq_dir / "unused_p4_mmseqs",
        evidence_json=tmp_path / "evidence.json",
        evidence_md=tmp_path / "evidence.md",
        vault_root=vault_root,
        enforce_frozen_scope_counts=False,
        default_manifest_is_frozen_1801=False,
    )
    return {
        "paths": paths,
        "p4_p5b_reference": p4_p5b_reference,
        "sids": sids,
        "sequences": {
            "a": a_seq,
            "b": b_seq,
            "c1": c1_seq,
            "c2": c2_seq,
            "s1": s1_seq,
            "s2": s2_seq,
            "mid": mid_seq,
            "ref_full": ref_full,
            "ref_site": ref_site,
            "site_s0": site_s0,
            "site_f0": site_f0,
        },
        "prelim_clusters": sorted(prelim_members),
        "lit_expected_rows": 4,
        "lit_expected_targets": 2,
    }


def test_synthetic_end_to_end_engine(monkeypatch, m, tmp_path):
    env = _build_synthetic_environment(tmp_path, m)
    monkeypatch.setattr(
        m, "run_provenance_bound_search", _fake_search_factory(m)
    )
    evidence = m.build_stage2_2_evidence(
        env["paths"],
        p4_p5b_reference=env["p4_p5b_reference"],
        lit_expected_rows=env["lit_expected_rows"],
        lit_expected_targets=env["lit_expected_targets"],
        lit_max_workers=1,
        write_detail=True,
    )
    assert evidence["status"] == "COMPLETED"
    assert evidence["locked_v1_exists"] is False
    assert evidence["vault_sealed"] is False
    assert evidence["STAGE2_TRAINING_AUTHORIZED"] is False
    assert evidence["G4_STATUS"] == "BLOCKED"
    assert evidence["G6_STATUS"] == "BLOCKED"
    assert evidence["claim_flags"] == {
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }
    w2_funnel = evidence["w2_funnel"]
    assert w2_funnel["manifest_entries"] == len(env["paths"].manifest.read_text() and json.loads(env["paths"].manifest.read_text())["entries"])
    assert w2_funnel["pb_pass_count"] == 26
    assert w2_funnel["non_pb_pass_count"] == 3
    assert w2_funnel["non_pb_breakdown"] == {
        "download_failed": 1,
        "posebusters_rejected": 1,
        "structural_rejected": 1,
    }
    conservation = w2_funnel["conservation"]
    assert conservation["all_conservation_checks_pass"] is True
    assert conservation["pb_pass_equals_clean_plus_rejected_union"] is True
    # Attribution failures counted explicitly.
    attr = evidence["binding_chain_attribution"]
    assert attr["pb_pass_unknown_count"] == 4  # CONTRADICT, DUP, MISSINGSEQ, MISSINGCONTACTS
    assert attr["pb_pass_assigned_count"] == 22
    # Channel rejections.
    funnel = evidence["eligibility_funnel"]
    channels = funnel["governing_channel_rejected_counts"]
    assert channels["binding_chain_attribution_unknown"] == 4
    assert channels["full_chain_span_b_strict_current_g4_scope"] == 2  # LEAKFULL, UNIONLEAK
    assert "LEAKFULL" in funnel["governing_channel_rejected_pdb_ids"]["full_chain_span_b_strict_current_g4_scope"]
    assert "UNIONLEAK" in funnel["governing_channel_rejected_pdb_ids"]["full_chain_span_b_strict_current_g4_scope"]
    assert "COMBINEDLEAK" not in funnel["governing_channel_rejected_pdb_ids"]["full_chain_span_b_strict_current_g4_scope"]
    assert "full_chain_span_b_combined_protected_scope" not in funnel["governing_channel_rejected_pdb_ids"]
    assert "COMBINEDLEAK" in evidence["full_chain_sequence_leakage"]["scopes"][m.SCOPE_COMBINED]["rejected_pdb_ids"][m.RULE_SPAN_B]
    assert funnel["combined_protected_self_overlap_diagnostic"]["pb_full_chain_span_b_overlap_count"] == 3
    assert channels["pdb_id_overlap_strict_current_g4_scope"] == 1
    assert "ovlp" == funnel["governing_channel_rejected_pdb_ids"]["pdb_id_overlap_strict_current_g4_scope"][0].lower()
    assert "LIGEXACT" in funnel["governing_channel_rejected_pdb_ids"]["ligand_exact_smiles_or_inchikey_strict_current_g4_scope"]
    assert "ligand_exact_smiles_or_inchikey_combined_protected_scope" not in funnel["governing_channel_rejected_pdb_ids"]
    assert "LIGCOMBINED" not in funnel["governing_channel_rejected_pdb_ids"]["ligand_exact_smiles_or_inchikey_strict_current_g4_scope"]
    assert "LIGLIT" in funnel["governing_channel_rejected_pdb_ids"]["lit_pcba_ligand_overlap"]
    assert "SITELEAK" in funnel["governing_channel_rejected_pdb_ids"]["binding_site_gapped_true_crystal_ge_0.40"]
    assert "FALLBACKLEAK" in funnel["governing_channel_rejected_pdb_ids"]["binding_site_gapped_fallback_partial_3d_site_unverified_ge_0.40"]
    assert "SITEMISSING" in funnel["governing_channel_rejected_pdb_ids"]["binding_site_sequence_missing"]
    # Clean eligible (strict prior_g4 ONLY; existing772-only COMBINEDLEAK & LIGCOMBINED
    # are NOT self-excluded!): A1,A2,A3,B1,C1,C2,S1,S2,SITECLEAN,XLEAK,XSEQ,COMBINEDLEAK,LIGCOMBINED = 13
    clean = set(funnel["clean_eligible_pdb_ids"])
    assert clean == {
        "A1", "A2", "A3", "B1", "C1", "C2", "S1", "S2",
        "SITECLEAN", "XLEAK", "XSEQ", "COMBINEDLEAK", "LIGCOMBINED",
    }
    assert funnel["clean_eligible_count"] == 13
    # Site gapped fallback label honesty.
    site = evidence["binding_site_gapped_leakage"]
    assert site["fallback_portion_label"] == "PARTIAL_3D_SITE_UNVERIFIED"
    assert site["rejected_fallback_partial_3d_site_unverified_count"] == 1
    assert site["rejected_true_crystal_site_count"] == 1
    # LIT scan assertions.
    lit = evidence["lit_pcba_scan"]
    assert lit["summary"]["n_lit_rows_scanned"] == 4
    assert lit["summary"]["declared_total_rows"] == 4
    assert lit["summary"]["invalid_rows"] == 0
    assert lit["row_count_matches_declared_total"] is True
    assert lit["summary"]["n_bad_queries_union"] == 1
    assert lit["lit_bad_pdb_ids"] == ["LIGLIT"]
    # Final recomputation:
    # Final clusters: A cluster (A1,A2,A3 -> rep A3), B1, C1+C2 merged, S1, S2,
    # SITECLEAN, XLEAK, XSEQ, COMBINEDLEAK, LIGCOMBINED => 10
    final = evidence["final_independent_binding_chain_clusters"]
    assert final["K_realized"] == 10
    reps = {r["pdb_id"]: r for r in final["representatives"]}
    assert "A3" in reps and reps["A3"]["cluster_member_count"] == 3
    assert "C1" in reps and "C2" not in reps
    assert reps["C1"]["cluster_member_pdb_ids"] == ["C1", "C2"]
    assert reps["C1"]["cluster_member_count"] == 2
    assert "S1" in reps and "S2" in reps and reps["S1"]["cluster_id"] != reps["S2"]["cluster_id"]
    assert final["reference_linked_final_cluster_count"] == 0
    assert final["reference_linked_excluded_count"] == 0
    assert final["selected_representative_reference_linked_count"] == 0
    # Preliminary mapping:
    prelim = evidence["preliminary_to_final_cluster_mapping"]
    assert prelim["n_preliminary_clusters"] == len(env["prelim_clusters"])
    assert prelim["preliminary_clusters_split_into_multiple_final_clusters_count"] == 1
    split_details = prelim["preliminary_clusters_split_details"]
    assert split_details[0]["preliminary_cluster_id"] == "PC_SPLIT"
    assert prelim["final_clusters_merging_multiple_preliminary_clusters_count"] == 1
    merged = prelim["final_clusters_merging_preliminary_details"][0]
    assert set(merged["preliminary_cluster_ids"]) == {"PC_C1", "PC_C2"}
    # P4/P5b cross-audit honest nonzero counts.
    cross = evidence["p4_p5b_cross_leakage_audit"]
    assert cross["P4"]["train_pdb_count"] == 3
    assert cross["P5b"]["train_pdb_count"] == 2
    assert cross["P4"]["ligand_overlap"]["exact_canonical_smiles_candidate_pdb_ids"] == ["XLEAK"]
    assert cross["P5b"]["ligand_overlap"]["exact_canonical_smiles_candidate_count"] == 0
    assert "XSEQ" in cross["P4"]["sequence_forward_candidate_to_train"]["candidate_hit_pdb_ids"]["span_b"]
    assert cross["P5b"]["sequence_forward_candidate_to_train"]["candidate_hit_counts"]["span_b"] == 0
    assert cross["P4"]["sequence_reverse_train_to_candidate"]["candidate_hit_counts"]["span_b"] >= 1
    # Lock-1 classification & non-sealing flags.
    lock1 = evidence["lock1_classification"]
    assert lock1["n_independent_clusters"] == 10
    assert lock1["status"] == "BLOCKED_HARD_MIN_NOT_MET"
    assert lock1["lock1_sealing_allowed"] is False
    assert lock1["locked_v1_exists"] is False
    assert lock1["vault_sealed"] is False
    assert lock1["STAGE2_TRAINING_AUTHORIZED"] is False
    assert lock1["G4_STATUS"] == "BLOCKED"
    assert lock1["G6_STATUS"] == "BLOCKED"
    # Evidence writing <2 MiB and markdown.
    out = m.write_stage2_2_evidence(evidence, env["paths"])
    assert out["json_bytes"] < m.MAX_EVIDENCE_BYTES
    assert env["paths"].evidence_json.is_file()
    assert env["paths"].evidence_md.is_file()
    md = env["paths"].evidence_md.read_text()
    assert "K_realized" in md
    assert "BLOCKED_HARD_MIN_NOT_MET" in md
    assert "PARTIAL_3D_SITE_UNVERIFIED" in md


# ---------------------------------------------------------------------------
# Constants, guards, Zero-Torch
# ---------------------------------------------------------------------------


def test_module_constants_and_thresholds_locked(m):
    assert m.MAX_EVIDENCE_BYTES == 2 * 1024 * 1024
    assert m.MAX_MMSEQS_THREADS == 2
    assert m.FULL_CHAIN_MIN_FIDENT == 0.30
    assert m.FULL_CHAIN_MIN_COVERAGE == 0.80
    assert m.BINDING_SITE_MIN_IDENTITY == 0.40
    assert m.LIGAND_ECFP4_TANIMOTO_MAX == 0.85
    assert m.BINDING_SITE_CONTACT_CUTOFF_ANGSTROM == 5.0
    assert m.MORGAN_ECFP4_RADIUS == 2
    assert m.MORGAN_ECFP4_NBITS == 2048
    assert m.LIT_PCBA_EXPECTED_ROWS == 1565523
    assert m.LIT_PCBA_EXPECTED_TARGETS == 10
    assert m.LIT_PCBA_MAX_INVALID_ROWS == 0
    assert m.MMSEQS_RELEASE == "15-6f452"
    assert (
        m.MMSEQS_BINARY_SHA256_EXPECTED
        == "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7"
    )
    assert m.STAGE2_TRAINING_AUTHORIZED is False
    assert m.G4_STATUS == "BLOCKED"
    assert m.G6_STATUS == "BLOCKED"
    assert m.CLAIM_FLAGS == {
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }


def test_zero_torch_import_subprocess(tmp_path):
    from tests.unit._vault_test_fixtures import make_isolated_pre_sealing_vault

    isolated_vault = make_isolated_pre_sealing_vault(tmp_path)
    script = (
        "import sys, importlib.util\n"
        "sys.modules['torch'] = None\n"
        f"spec = importlib.util.spec_from_file_location('w3', {str(MODULE_PATH)!r})\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "sys.modules['w3'] = mod\n"
        "spec.loader.exec_module(mod)\n"
        "guard = mod.verify_non_sealing_guard(sys.argv[1])\n"
        "assert guard['zero_torch_runtime'] is True\n"
        "assert guard['locked_v1_exists'] is False\n"
        "assert sys.modules.get('torch') is None\n"
        "assert mod.load_contract_module().classify_lock1_cluster_count_status(99)['status'] == 'BLOCKED_HARD_MIN_NOT_MET'\n"
        "print('ZERO_TORCH_OK')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script, str(isolated_vault)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "ZERO_TORCH_OK" in proc.stdout
    assert "torch" not in proc.stderr.lower()


def test_non_sealing_guard_fail_closed(monkeypatch, m, tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    guard = m.verify_non_sealing_guard(vault)
    assert guard["locked_v1_exists"] is False
    assert guard["vault_sealed"] is False
    assert guard["zero_torch_runtime"] is True
    assert guard["claim_flags"] == m.CLAIM_FLAGS
    (vault / "locked_v1").mkdir()
    with pytest.raises(RuntimeError, match="locked_v1"):
        m.verify_non_sealing_guard(vault)
    (vault / "locked_v1").rmdir()
    monkeypatch.setitem(sys.modules, "torch", object())
    with pytest.raises(RuntimeError, match="Torch"):
        m.verify_non_sealing_guard(vault)


# ---------------------------------------------------------------------------
# Manifest and W2 detail normalization / completeness
# ---------------------------------------------------------------------------


def test_manifest_loader_and_validation_errors(m, tmp_path):
    env = _build_synthetic_environment(tmp_path, m)
    manifest = m.load_population_manifest(env["paths"].manifest)
    assert manifest["n_entries"] == 29
    assert manifest["n_preliminary_clusters"] == 15
    assert len(manifest["entries_by_pdb"]) == 29

    base = json.loads(env["paths"].manifest.read_text())
    bad = json.loads(json.dumps(base))
    bad["n_entries"] = 28
    p = tmp_path / "bad_n.json"
    p.write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="n_entries"):
        m.load_population_manifest(p)

    bad = json.loads(json.dumps(base))
    bad["entries"][1]["pdb_id"] = bad["entries"][0]["pdb_id"]
    p = tmp_path / "dup.json"
    p.write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="duplicate"):
        m.load_population_manifest(p)

    bad = json.loads(json.dumps(base))
    bad["entries"][0]["chosen_ligand"]["smiles"] = ""
    p = tmp_path / "no_lig.json"
    p.write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="chosen_ligand"):
        m.load_population_manifest(p)

    bad = json.loads(json.dumps(base))
    bad["preliminary_clusters"][0]["members"] = []
    p = tmp_path / "empty_cluster.json"
    p.write_text(json.dumps(bad))
    with pytest.raises(ValueError):
        m.load_population_manifest(p)


def test_w2_detail_loader_and_completeness_failures(m, tmp_path):
    env = _build_synthetic_environment(tmp_path, m)
    manifest = m.load_population_manifest(env["paths"].manifest)
    detail = m.load_w2_detail(env["paths"].w2_detail, manifest)
    assert detail["n_entries"] == 29
    assert detail["status"] is None
    pb = [
        e for e in detail["entries"].values() if e["pb_pass"]
    ]
    assert len(pb) == 26
    entry_a3 = detail["entries"]["A3"]
    assert entry_a3["pb_pass"] is True
    assert entry_a3["j"] == 2
    assert len(entry_a3["contacting_chains"]) == 1
    assert len(entry_a3["chains"]) >= 1
    assert entry_a3["binding_site_sequences"] == ["HHHHEEEEGG"]
    assert entry_a3["contacting_chains"][0]["seq_sha256"] == _sha256_text(
        env["sequences"]["a"]
    )
    assert detail["entries"]["NONPB_DL"]["pb_reason"] == "download_failed"
    assert detail["entries"]["NONPB_CRYST"]["pb_reason"].startswith(
        "structural_"
    )

    # Missing file -> explicit not-ready error.
    with pytest.raises(m.W2DetailNotReadyError):
        m.load_w2_detail(tmp_path / "nope.json", manifest)

    raw = json.loads(env["paths"].w2_detail.read_text())

    def _mutant(modifier):
        payload = json.loads(json.dumps(raw))
        modifier(payload)
        path = tmp_path / f"mutant_{abs(hash(json.dumps(payload))) % 100000}.json"
        path.write_text(json.dumps(payload))
        return path

    # In-progress status.
    p = _mutant(lambda d: d.__setitem__("status", "IN_PROGRESS"))
    with pytest.raises(m.W2DetailNotReadyError, match="status"):
        m.load_w2_detail(p, manifest)

    # Partial checkpoint: download record present but crystallography missing.
    p = _mutant(
        lambda d: next(
            e for e in d["entries"] if e["pdb_id"] == "A1"
        ).__setitem__("crystallography", None)
    )
    with pytest.raises(m.W2DetailNotReadyError, match="incomplete entries"):
        m.load_w2_detail(p, manifest)

    # Missing PB result for crystallography-pass entry.
    p = _mutant(
        lambda d: next(
            e for e in d["entries"] if e["pdb_id"] == "A1"
        ).__setitem__("posebusters", None)
    )
    with pytest.raises(m.W2DetailNotReadyError, match="incomplete entries"):
        m.load_w2_detail(p, manifest)

    # pb_pass flag contradiction.
    def _contradict(d):
        e = next(x for x in d["entries"] if x["pdb_id"] == "A1")
        e["posebusters"]["status"] = "reject"

    p = _mutant(_contradict)
    with pytest.raises(m.W2DetailNotReadyError, match="incomplete entries"):
        m.load_w2_detail(p, manifest)

    # Missing contacts for PB-passing entry.
    p = _mutant(
        lambda d: next(
            e for e in d["entries"] if e["pdb_id"] == "A1"
        ).__setitem__("contacts", None)
    )
    with pytest.raises(m.W2DetailNotReadyError, match="incomplete entries"):
        m.load_w2_detail(p, manifest)

    # n_entries mismatch / unexpected PDB / manifest sha mismatch.
    p = _mutant(lambda d: d.__setitem__("n_entries", 28))
    with pytest.raises(m.W2DetailNotReadyError, match="n_entries"):
        m.load_w2_detail(p, manifest)
    p = _mutant(
        lambda d: d["entries"][0].__setitem__("pdb_id", "ZZZZ")
    )
    with pytest.raises(m.W2DetailNotReadyError):
        m.load_w2_detail(p, manifest)
    p = _mutant(lambda d: d.__setitem__("manifest_sha256", "0" * 64))
    with pytest.raises(m.W2DetailNotReadyError, match="manifest_sha256"):
        m.load_w2_detail(p, manifest)


def test_w2_entry_normalization_pb_structural_variants(m):
    manifest_entry = {
        "pdb_id": "TEST",
        "j": 7,
        "resolution": 2.0,
        "r_free": 0.2,
        "chosen_ligand": {"smiles": "CCO"},
    }
    # Canonical W2 schema variants.
    entry = m.normalize_w2_entry(
        {
            "pdb_id": "TEST",
            "download": {"ok": True},
            "crystallography": {"status": "pass"},
            "posebusters": {
                "status": "pass",
                "pb": {
                    "dock": {"all_pass": True, "failed": []},
                    "redock": {"all_pass": True, "failed": []},
                },
            },
            "pb_pass": True,
            "contacts": {
                "contacting_chains": [
                    {
                        "auth_asym_id": "A",
                        "contact_residue_count": 4,
                        "contact_atom_count": 9,
                        "min_heavy_atom_distance_angstrom": 3.2,
                        "seq_sha256": _sha256_text("ACDE"),
                        "polymer_sequence": "ACDE",
                        "binding_site_sequence": "AC",
                    }
                ],
                "all_polymer_chains": [
                    {
                        "auth_asym_id": "A",
                        "seq_sha256": _sha256_text("ACDE"),
                        "polymer_sequence": "ACDE",
                    }
                ],
            },
        },
        manifest_entry,
    )
    assert entry["pb_pass"] is True
    assert entry["j"] == 7
    assert entry["binding_site_sequences"] == ["AC"]
    assert len(entry["contacting_chains"]) == 1
    # Dock/redock failure fails closed.
    bad_pb = m.normalize_w2_entry(
        {
            "pdb_id": "TEST",
            "download": {"ok": True},
            "crystallography": {"status": "pass"},
            "posebusters": {
                "status": "pass",
                "pb": {
                    "dock": {"all_pass": True, "failed": []},
                    "redock": {
                        "all_pass": False,
                        "failed": ["bond_lengths"],
                    },
                },
            },
            "pb_pass": True,
        },
        manifest_entry,
    )
    assert bad_pb["pb_pass"] is False
    # Structural reject overrides PB pass.
    bad_struct = m.normalize_w2_entry(
        {
            "pdb_id": "TEST",
            "download": {"ok": True},
            "crystallography": {
                "status": "reject",
                "reason": "occupancy_not_one",
            },
            "posebusters": {"status": "pass"},
            "pb_pass": True,
        },
        manifest_entry,
    )
    assert bad_struct["pb_pass"] is False
    assert "structural_occupancy_not_one" in bad_struct["pb_reason"]
    # Missing PB evidence fails closed.
    missing_pb = m.normalize_w2_entry(
        {
            "pdb_id": "TEST",
            "download": {"ok": True},
            "crystallography": {"status": "pass"},
            "posebusters": None,
            "pb_pass": False,
        },
        manifest_entry,
    )
    assert missing_pb["pb_pass"] is False


# ---------------------------------------------------------------------------
# Sequence geometry / predicates
# ---------------------------------------------------------------------------


def test_span_geometry_uses_exact_aligned_span_not_alnlen(m):
    # Gap-inflated alnlen=100 but aligned span=40 out of qlen=100 -> qcov=0.4.
    hit = {
        "fident": 0.35,
        "alnlen": 100,
        "qlen": 100,
        "tlen": 100,
        "qstart": 1,
        "qend": 40,
        "tstart": 1,
        "tend": 40,
    }
    geometry = m.compute_span_geometry(hit)
    assert geometry["valid"] is True
    assert geometry["query_span"] == 40
    assert geometry["target_span"] == 40
    assert geometry["query_span_coverage"] == pytest.approx(0.40)
    assert geometry["target_span_coverage"] == pytest.approx(0.40)
    flags = m.evaluate_span_hit(hit)
    assert flags[m.RULE_SPAN_B] is False
    assert flags[m.RULE_SPAN_A] is False
    assert flags[m.RULE_LOCAL] is True
    # Exact 0.30 / 0.80 boundary is inclusive.
    boundary = {
        "fident": 0.30,
        "alnlen": 80,
        "qlen": 100,
        "tlen": 100,
        "qstart": 1,
        "qend": 80,
        "tstart": 1,
        "tend": 80,
    }
    flags = m.evaluate_span_hit(boundary)
    assert flags[m.RULE_SPAN_B] is True
    assert flags[m.RULE_SPAN_A] is True
    assert flags[m.RULE_LOCAL] is True
    # Span A accepts one side >=0.80; Span B requires both.
    span_a_only = {
        "fident": 0.35,
        "alnlen": 80,
        "qlen": 100,
        "tlen": 400,
        "qstart": 1,
        "qend": 80,
        "tstart": 1,
        "tend": 80,
    }
    flags = m.evaluate_span_hit(span_a_only)
    assert flags[m.RULE_SPAN_B] is False
    assert flags[m.RULE_SPAN_A] is True
    assert flags[m.RULE_LOCAL] is True
    # Invalid / missing spans fail closed.
    for bad in (
        {},
        {**boundary, "qstart": 0},
        {**boundary, "qend": 101},
        {**boundary, "qlen": 0},
        {**boundary, "fident": float("nan")},
    ):
        flags = m.evaluate_span_hit(bad)
        assert flags == {
            m.RULE_SPAN_B: False,
            m.RULE_SPAN_A: False,
            m.RULE_LOCAL: False,
        }


def test_site_gapped_parser_exact_identity_and_fail_closed(m, tmp_path):
    def _row(qaln, taln, fident, alnlen=None, extra=False):
        if alnlen is None:
            alnlen = len(qaln)
        cols = [
            "s0|P|site|0",
            "st0",
            f"{fident:.3f}",
            str(alnlen),
            str(len(qaln)),
            str(len(taln)),
            "1",
            str(len(qaln)),
            "1",
            str(len(taln)),
            "1e-5",
            "100",
            qaln,
            taln,
        ]
        if extra:
            cols.append("EXTRA")
        return "\t".join(cols)

    path = tmp_path / "site.tsv"
    # 4 identical non-gap columns out of alnlen=10 -> exactly 0.40 reject.
    path.write_text(
        "query\ttarget\tfident\talnlen\tqlen\ttlen\tqstart\tqend\t"
        "tstart\ttend\tevalue\tbits\tqaln\ttaln\n"
        + _row("A-CDEFGHIJ", "A-CDEXXXXX", 0.40, 10) + "\n"
        + _row("A-CDEFGHIJ", "A-CDFXXXXX", 0.30, 10) + "\n"
    )
    hits, validation = m.parse_site_gapped_output(path)
    assert len(hits) == 2
    # Gap column '-' does not count as an identity even when both are gaps.
    assert hits[0]["identical_nongap_columns"] == 4
    assert hits[0]["gapped_identity"] == pytest.approx(0.40)
    assert hits[0]["rule_binding_site_reject"] is True
    assert hits[1]["gapped_identity"] == pytest.approx(0.30)
    assert hits[1]["rule_binding_site_reject"] is False
    assert validation["rows_checked"] == 2
    assert validation["threshold_0.40_gapped_identity_positive_rows"] == 1
    assert validation["qaln_taln_length_invariant_failures"] == 0

    # Length invariant mismatch fails closed.
    bad = tmp_path / "bad_len.tsv"
    bad.write_text(_row("ACDE", "ACDEF", 0.8, 4) + "\n")
    with pytest.raises(ValueError, match="length invariant"):
        m.parse_site_gapped_output(bad)
    # Wrong column count fails closed.
    bad2 = tmp_path / "bad_cols.tsv"
    bad2.write_text(_row("ACDE", "ACDE", 1.0, 4, extra=True) + "\n")
    with pytest.raises(ValueError, match="columns"):
        m.parse_site_gapped_output(bad2)
    # Non-positive alnlen fails closed.
    bad3 = tmp_path / "bad_aln.tsv"
    bad3.write_text(_row("ACDE", "ACDE", 1.0, 4).replace("\t4\t4\t4", "\t0\t4\t4") + "\n")
    with pytest.raises(ValueError):
        m.parse_site_gapped_output(bad3)


def test_build_span_b_components_deterministic_and_reference_linked(m):
    hashes = ["a" * 64, "b" * 64, "c" * 64, "d" * 64]
    ref_hash = "e" * 64
    components = m.build_span_b_components(
        hashes + [ref_hash],
        [
            (hashes[0], hashes[1]),
            (hashes[1], hashes[2]),
            (hashes[3], ref_hash),
            (hashes[0], hashes[0]),
        ],
        [ref_hash],
    )
    cid_a = components["seq_to_cluster"][hashes[0]]["cluster_id"]
    expected = _sha256_text("\n".join(sorted(hashes[:3])))
    assert cid_a == expected
    assert components["seq_to_cluster"][hashes[2]]["cluster_id"] == cid_a
    assert components["seq_to_cluster"][hashes[3]]["reference_linked"] is True
    assert components["seq_to_cluster"][hashes[0]]["reference_linked"] is False
    assert sorted(
        components["seq_to_cluster"][hashes[3]]["reference_member_hashes"]
    ) == [ref_hash]
    # Deterministic under reversed input order.
    reversed_components = m.build_span_b_components(
        list(reversed(hashes + [ref_hash])),
        list(reversed([(hashes[2], hashes[1]), (hashes[0], hashes[1])])),
        [ref_hash],
    )
    assert (
        reversed_components["seq_to_cluster"][hashes[0]]["cluster_id"]
        == cid_a
    )
    # Isolated node singleton component id is sha256(hash).
    isolated = m.build_span_b_components([hashes[0]], [], [])
    assert (
        isolated["seq_to_cluster"][hashes[0]]["cluster_id"]
        == _sha256_text(hashes[0])
    )


# ---------------------------------------------------------------------------
# Provenance-bound search runner / parsers
# ---------------------------------------------------------------------------


def test_provenance_bound_search_cache_and_fail_closed_guards(m, tmp_path):
    # Parameter validation.
    with pytest.raises(ValueError, match="threads_out_of_polite_range"):
        m._normalize_search_params(
            {**m.DEFAULT_LOCAL_SEARCH_PARAMS, "threads": 4}
        )
    with pytest.raises(ValueError, match="format_output"):
        m._normalize_search_params(
            {**m.DEFAULT_LOCAL_SEARCH_PARAMS, "format_output": ""}
        )
    with pytest.raises(ValueError, match="missing required key"):
        m._normalize_search_params({"min_seq_id": 0.25})

    query = tmp_path / "q.fasta"
    target = tmp_path / "t.fasta"
    query.write_text(">q0\nACDEFGHIKL\n")
    target.write_text(">t0\nACDEFGHIKL\n")
    empty = tmp_path / "empty.fasta"
    empty.write_text("")
    with pytest.raises(RuntimeError, match="FASTA missing or empty"):
        m.inspect_fasta(empty)
    fake_binary = tmp_path / "mmseqs_fake"
    fake_binary.write_text("#!/bin/sh\nexit 0\n")
    fake_binary.chmod(0o755)
    binary_sha = m.sha256_file(fake_binary)
    with pytest.raises(RuntimeError, match="sha256 mismatch"):
        m.compute_provenance_binding(
            query,
            target,
            m.DEFAULT_LOCAL_SEARCH_PARAMS,
            mmseqs_binary=fake_binary,
            expected_binary_sha256="0" * 64,
        )
    with pytest.raises(RuntimeError, match="FASTA missing or empty"):
        m.compute_provenance_binding(
            empty,
            target,
            m.DEFAULT_LOCAL_SEARCH_PARAMS,
            mmseqs_binary=fake_binary,
            expected_binary_sha256=binary_sha,
        )

    calls = {"n": 0}

    def runner(command, env):
        calls["n"] += 1
        output = Path(command[4])
        output.write_text(
            "cs_q\tseq_t\t1.000\t10\t10\t10\t1\t10\t1\t10\t1e-5\t100\n"
        )
        return subprocess.CompletedProcess(command, 0, "", "")

    out = tmp_path / "out.tsv"
    meta_path = tmp_path / "out.meta.json"
    meta = m.run_provenance_bound_search(
        query,
        target,
        out,
        meta_path,
        tmp_path / "tmp",
        m.DEFAULT_LOCAL_SEARCH_PARAMS,
        mmseqs_binary=fake_binary,
        expected_binary_sha256=binary_sha,
        command_runner=runner,
    )
    assert calls["n"] == 1
    assert meta["schema"] == "v2_provenance_bound"
    assert meta["provenance"]["schema"] == "v2_provenance_bound"
    assert meta["provenance"]["query_fasta_sha256"] == m.sha256_file(query)
    assert meta["provenance"]["target_fasta_sha256"] == m.sha256_file(target)
    assert meta["provenance"]["params"]["threads"] == 2
    assert meta["rows"] == 1
    assert meta["cache_hit"] is False
    # Exact same inputs reuse cache.
    meta2 = m.run_provenance_bound_search(
        query,
        target,
        out,
        meta_path,
        tmp_path / "tmp",
        m.DEFAULT_LOCAL_SEARCH_PARAMS,
        mmseqs_binary=fake_binary,
        expected_binary_sha256=binary_sha,
        command_runner=runner,
    )
    assert calls["n"] == 1
    assert meta2["cache_hit"] is True
    # Changed params invalidate cache.
    changed = {**m.DEFAULT_LOCAL_SEARCH_PARAMS, "max_seqs": 19999}
    meta3 = m.run_provenance_bound_search(
        query,
        target,
        out,
        meta_path,
        tmp_path / "tmp",
        changed,
        mmseqs_binary=fake_binary,
        expected_binary_sha256=binary_sha,
        command_runner=runner,
    )
    assert calls["n"] == 2
    assert meta3["cache_hit"] is False
    # Changed query invalidates cache.
    query.write_text(">q0\nACDEFGHIKM\n")
    meta4 = m.run_provenance_bound_search(
        query,
        target,
        out,
        meta_path,
        tmp_path / "tmp",
        changed,
        mmseqs_binary=fake_binary,
        expected_binary_sha256=binary_sha,
        command_runner=runner,
    )
    assert calls["n"] == 3
    assert meta4["cache_hit"] is False
    # Command content checks: --add-self-matches emitted ONLY for self-search (query == target).
    cmd_self = m.build_mmseqs_command(
        query,
        query,
        out,
        tmp_path / "tmp",
        {
            **m.DEFAULT_LOCAL_SEARCH_PARAMS,
            "seq_id_mode": 1,
            "add_self_matches": 1,
        },
        mmseqs_binary=fake_binary,
    )
    assert "--seq-id-mode" in cmd_self
    assert "--add-self-matches" in cmd_self
    assert cmd_self[cmd_self.index("--threads") + 1] == "2"
    cmd_cross = m.build_mmseqs_command(
        query,
        target,
        out,
        tmp_path / "tmp",
        {
            **m.DEFAULT_LOCAL_SEARCH_PARAMS,
            "seq_id_mode": 1,
            "add_self_matches": 1,
        },
        mmseqs_binary=fake_binary,
    )
    assert "--add-self-matches" not in cmd_cross


def test_site_coverage_rule_rejects_full_site_and_ignores_tripeptide_noise(m):
    # Spurious 3-residue tripeptide match (alnlen=3 / qlen=13, gid=1.0) MUST NOT reject.
    tripeptide_hit = {
        "gapped_identity": 1.0,
        "alnlen": 3,
        "qlen": 13,
        "tlen": 431,
    }
    assert m._site_hit_passes_coverage_rule(tripeptide_hit, is_fallback=True) is False
    assert m._site_hit_passes_coverage_rule(tripeptide_hit, is_fallback=False) is False
    # True >=80% coverage hit (alnlen=11 / qlen=13, gid=0.45) MUST reject.
    true_hit = {
        "gapped_identity": 0.45,
        "alnlen": 11,
        "qlen": 13,
        "tlen": 431,
    }
    assert m._site_hit_passes_coverage_rule(true_hit, is_fallback=True) is True
    assert m._site_hit_passes_coverage_rule(true_hit, is_fallback=False) is True
    # Crystal site target shorter than query (tlen=10, qlen=15, alnlen=8 -> 8 >= 0.8*10).
    crystal_short_target = {
        "gapped_identity": 0.40,
        "alnlen": 8,
        "qlen": 15,
        "tlen": 10,
    }
    assert m._site_hit_passes_coverage_rule(crystal_short_target, is_fallback=False) is True
    assert m._site_hit_passes_coverage_rule(crystal_short_target, is_fallback=True) is False
    # Below 0.40 identity never rejects regardless of coverage.
    low_id = {
        "gapped_identity": 0.399,
        "alnlen": 15,
        "qlen": 15,
        "tlen": 15,
    }
    assert m._site_hit_passes_coverage_rule(low_id, is_fallback=True) is False
    assert m._site_hit_passes_coverage_rule(low_id, is_fallback=False) is False


def test_real_mmseqs2_span_and_site_gapped_search_if_available(m, tmp_path):
    if not m.MMSEQS_BINARY.is_file():
        pytest.skip("pinned local MMseqs2 binary not available")
    query = tmp_path / "q.fasta"
    target = tmp_path / "t.fasta"
    query.write_text(">cs_a\nACDEFGHIKLMNPQRSTVWYACDEFGHIKLMNPQRSTVWY\n")
    target.write_text(
        ">seq_a\nACDEFGHIKLMNPQRSTVWYACDEFGHIKLMNPQRSTVWY\n"
        ">seq_b\nACDEFGHIKLMNPQRSTVWYACDEFGHIKLMNPQRSTVWX\n"
    )
    out = tmp_path / "span.tsv"
    meta_path = tmp_path / "span.meta.json"
    meta = m.run_provenance_bound_search(
        query,
        target,
        out,
        meta_path,
        tmp_path / "span_tmp",
        m.DEFAULT_SELF_SEARCH_PARAMS,
    )
    assert meta["schema"] == "v2_provenance_bound"
    assert meta["provenance"]["mmseqs_binary_sha256"] == (
        m.MMSEQS_BINARY_SHA256_EXPECTED
    )
    assert meta["provenance"]["params"]["threads"] == 2
    hits = m.parse_span_output(out)
    assert hits
    assert any(h["target"] == "seq_b" for h in hits)
    meta_cached = m.run_provenance_bound_search(
        query,
        target,
        out,
        meta_path,
        tmp_path / "span_tmp",
        m.DEFAULT_SELF_SEARCH_PARAMS,
    )
    assert meta_cached["cache_hit"] is True
    # Real qaln/taln gapped site search.
    site_query = tmp_path / "sq.fasta"
    site_target = tmp_path / "st.fasta"
    site_query.write_text(">s0|P|site|0\nMKTAYIAKQRQISFVKSHFS\n")
    site_target.write_text(
        ">st0\nMKTAYIAKAAQISFVKSHFS\n>st1\nWWWWWWWWWWWWWWWWWWWW\n"
    )
    smeta = m.run_provenance_bound_search(
        site_query,
        site_target,
        tmp_path / "site.tsv",
        tmp_path / "site.meta.json",
        tmp_path / "site_tmp",
        m.DEFAULT_SITE_SEARCH_PARAMS,
    )
    shits, sval = m.parse_site_gapped_output(smeta["output_path"])
    assert smeta["schema"] == "v2_provenance_bound"
    assert sval["qaln_taln_length_invariant_failures"] == 0
    assert any(h["target"] == "st0" for h in shits)
    hit0 = next(h for h in shits if h["target"] == "st0")
    assert hit0["gapped_identity"] == pytest.approx(0.9)


# ---------------------------------------------------------------------------
# Binding-chain attribution guards
# ---------------------------------------------------------------------------


def test_binding_chain_attribution_contract_guards(m):
    digest_a = _sha256_text("ACDE")
    digest_b = _sha256_text("FGHI")
    assignments = {
        "OK1": [
            {
                "auth_asym_id": "A",
                "contact_residue_count": 5,
                "contact_atom_count": 12,
                "min_heavy_atom_distance_angstrom": 2.7,
                "seq_sha256": digest_a,
                "cluster_id": "K1",
            }
        ],
        "MULTI": [
            {
                "auth_asym_id": "A",
                "contact_residue_count": 10,
                "contact_atom_count": 25,
                "min_heavy_atom_distance_angstrom": 2.4,
                "seq_sha256": digest_a,
                "cluster_id": "K1",
            },
            {
                "auth_asym_id": "B",
                "contact_residue_count": 4,
                "contact_atom_count": 10,
                "min_heavy_atom_distance_angstrom": 2.9,
                "seq_sha256": digest_b,
                "cluster_id": "K2",
            },
        ],
        "CONTRADICT": [
            {
                "auth_asym_id": "A",
                "contact_residue_count": 5,
                "contact_atom_count": 3,
                "min_heavy_atom_distance_angstrom": 2.5,
                "seq_sha256": digest_a,
                "cluster_id": "K1",
            }
        ],
        "DUP": [
            {
                "auth_asym_id": "A",
                "contact_residue_count": 5,
                "contact_atom_count": 12,
                "min_heavy_atom_distance_angstrom": 2.5,
                "seq_sha256": digest_a,
                "cluster_id": "K1",
            },
            {
                "auth_asym_id": "A",
                "contact_residue_count": 4,
                "contact_atom_count": 9,
                "min_heavy_atom_distance_angstrom": 3.5,
                "seq_sha256": digest_b,
                "cluster_id": "K2",
            },
        ],
        "MISSING_CLUSTER": [
            {
                "auth_asym_id": "A",
                "contact_residue_count": 5,
                "contact_atom_count": 12,
                "min_heavy_atom_distance_angstrom": 2.5,
                "seq_sha256": digest_a,
                "cluster_id": "",
            }
        ],
        "MISSING_SEQ": [
            {
                "auth_asym_id": "A",
                "contact_residue_count": 5,
                "contact_atom_count": 12,
                "min_heavy_atom_distance_angstrom": 2.5,
                "seq_sha256": "",
                "cluster_id": "K1",
            }
        ],
        "MISSING_CONTACTS": [],
        "ZERO_ATOMS": [
            {
                "auth_asym_id": "A",
                "contact_residue_count": 5,
                "contact_atom_count": 0,
                "min_heavy_atom_distance_angstrom": 2.5,
                "seq_sha256": digest_a,
                "cluster_id": "K1",
            }
        ],
        "BEYOND_CUTOFF": [
            {
                "auth_asym_id": "A",
                "contact_residue_count": 5,
                "contact_atom_count": 12,
                "min_heavy_atom_distance_angstrom": 6.0,
                "seq_sha256": digest_a,
                "cluster_id": "K1",
            }
        ],
    }
    batch = m.run_contract_batch_attribution(assignments)
    results = batch["results"]
    assert results["OK1"]["status"] == "ASSIGNED"
    assert results["OK1"]["assigned_cluster_id"] == "K1"
    assert results["OK1"]["attribution_mode"] == "SINGLE_BINDING_CLUSTER"
    assert results["MULTI"]["status"] == "ASSIGNED"
    assert results["MULTI"]["assigned_cluster_id"] == "K1"
    assert results["MULTI"]["is_multi_cluster_interface"] is True
    assert results["MULTI"]["leakage_audit_cluster_ids"] == ["K1", "K2"]
    assert results["MULTI"]["all_contacting_cluster_ids"] == ["K1", "K2"]
    for pdb_id in (
        "CONTRADICT",
        "DUP",
        "MISSING_CLUSTER",
        "MISSING_SEQ",
        "MISSING_CONTACTS",
        "ZERO_ATOMS",
        "BEYOND_CUTOFF",
    ):
        assert results[pdb_id]["status"] == "UNKNOWN_BINDING_CHAIN_CLUSTER"
        assert results[pdb_id]["assigned_cluster_id"] is None
        assert results[pdb_id]["is_usable_for_sealed_r5"] is False
        assert results[pdb_id]["fail_closed_reasons"]
    assert batch["unknown_count"] == 7
    assert batch["assigned_count"] == 2
    # Precheck override (e.g. seq_sha256 mismatch) fails closed too.
    precheck_batch = m.run_contract_batch_attribution(
        {"OK1": assignments["OK1"]},
        precheck_errors_by_pdb={"OK1": ["seq_sha256_sequence_mismatch:A"]},
    )
    assert precheck_batch["results"]["OK1"]["status"] == (
        "UNKNOWN_BINDING_CHAIN_CLUSTER"
    )
    assert "seq_sha256_sequence_mismatch:A" in precheck_batch["results"][
        "OK1"
    ]["validation_errors"]
    # Cross-PDB conflicting seq_sha256 -> cluster_id mapping fails closed.
    conflict_batch = m.run_contract_batch_attribution(
        {
            "P1": [
                {
                    "auth_asym_id": "A",
                    "contact_residue_count": 5,
                    "contact_atom_count": 12,
                    "min_heavy_atom_distance_angstrom": 2.5,
                    "seq_sha256": digest_a,
                    "cluster_id": "K1",
                }
            ],
            "P2": [
                {
                    "auth_asym_id": "A",
                    "contact_residue_count": 5,
                    "contact_atom_count": 12,
                    "min_heavy_atom_distance_angstrom": 2.5,
                    "seq_sha256": digest_a,
                    "cluster_id": "K2",
                }
            ],
        }
    )
    assert conflict_batch["results"]["P1"]["status"] == (
        "UNKNOWN_BINDING_CHAIN_CLUSTER"
    )
    assert conflict_batch["results"]["P2"]["status"] == (
        "UNKNOWN_BINDING_CHAIN_CLUSTER"
    )
    assert conflict_batch["cross_pdb_seq_cluster_conflicts"]


def test_global_pairwise_verification_reuse_and_min_length_formula(
    monkeypatch, m, tmp_path
):
    seq_dir = tmp_path / "seq"
    seq_dir.mkdir()
    paths = m.EnginePaths(work_root=tmp_path / "work")
    # Query length 100 vs target length 30 with 12 identities:
    # identities/max(1,min(100,30)) = 12/30 = 0.40 >= 0.30 -> reject.
    query_seq = "A" * 12 + "C" * 88
    target_short = "A" * 12 + "D" * 18
    # Two chains in the same candidate j=0: one leaking, one clean -> union reject.
    pb_entries = [{"pdb_id": "P1", "j": 0}]
    target_id = m.FULL_TARGET_PREFIX + m.sequence_sha256(target_short)
    result = m.evaluate_global_pairwise_rejections(
        paths,
        pb_entries,
        {"P1": ["h1", "h2"]},
        {
            "h1": query_seq,
            "h2": "E" * 40,
            m.sequence_sha256(target_short): target_short,
        },
        {0: {target_id}},
        min_identity=0.30,
    )
    assert "P1" in result["rejected_pdb_ids"]
    assert result["worst_case"][4] == pytest.approx(0.40)
    # Clean candidate (8/30 = 0.266 < 0.30) not rejected.
    clean_query = "A" * 8 + "C" * 92
    result_clean = m.evaluate_global_pairwise_rejections(
        paths,
        [{"pdb_id": "P2", "j": 1}],
        {"P2": ["h3"]},
        {
            "h3": clean_query,
            m.sequence_sha256(target_short): target_short,
        },
        {1: {target_id}},
        min_identity=0.30,
    )
    assert result_clean["rejected_pdb_ids"] == []
    # Spy confirms the frozen G6 implementation is reused.
    g6 = m.load_g6_module(paths)
    called = {"n": 0}
    original = g6.compute_global_pairwise_rejections

    def spy(*args, **kwargs):
        called["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(g6, "compute_global_pairwise_rejections", spy)
    m.evaluate_global_pairwise_rejections(
        paths,
        [{"pdb_id": "P2", "j": 1}],
        {"P2": ["h3"]},
        {
            "h3": clean_query,
            m.sequence_sha256(target_short): target_short,
        },
        {1: {target_id}},
        min_identity=0.30,
    )
    assert called["n"] == 1


def test_global_pairwise_empty_target_fail_closed_and_completeness_provenance(
    m, tmp_path
):
    """P1-06: missing target sequence text must fail closed, never []."""

    paths = m.EnginePaths(work_root=tmp_path / "work")
    query_seq = "A" * 12 + "C" * 88
    target_short = "A" * 12 + "D" * 18
    target_hash = m.sequence_sha256(target_short)
    target_id = m.FULL_TARGET_PREFIX + target_hash

    with pytest.raises(RuntimeError, match="target sequence text missing"):
        m.evaluate_global_pairwise_rejections(
            paths,
            [{"pdb_id": "P1", "j": 0}],
            {"P1": ["h1"]},
            {"h1": query_seq},
            {0: {target_id}},
            min_identity=0.30,
            total_scope_target_count=10,
        )

    # One missing target digest among multiple candidate targets also fails.
    other_target = "E" * 30
    other_hash = m.sequence_sha256(other_target)
    with pytest.raises(RuntimeError, match="target sequence text missing"):
        m.evaluate_global_pairwise_rejections(
            paths,
            [{"pdb_id": "P1", "j": 0}],
            {"P1": ["h1"]},
            {
                "h1": query_seq,
                other_hash: other_target,
                target_hash: target_short,
            },
            {
                0: {
                    target_id,
                    m.FULL_TARGET_PREFIX
                    + m.sequence_sha256("MISSING_Q"),
                }
            },
            min_identity=0.30,
            total_scope_target_count=10,
        )

    # Honest completeness provenance on a successful alignment.
    result = m.evaluate_global_pairwise_rejections(
        paths,
        [{"pdb_id": "P1", "j": 0}],
        {"P1": ["h1", "h2"]},
        {
            "h1": query_seq,
            "h2": "E" * 40,
            target_hash: target_short,
        },
        {0: {target_id}},
        min_identity=0.30,
        total_scope_target_count=5,
    )
    assert result["search_completeness_scope"] == (
        "mmseqs2_prescreened_candidates_not_exhaustive_all_pairs"
    )
    assert result["possible_all_pairs_count"] == 2 * 5
    assert result["aligned_pair_fraction_of_all_pairs"] == pytest.approx(
        result["aligned_pairs"] / result["possible_all_pairs_count"]
    )


# ---------------------------------------------------------------------------
# Ligand zero-leakage / ECFP4 / LIT-PCBA streaming scan
# ---------------------------------------------------------------------------


def test_ligand_scope_screening_boundaries_and_fail_closed(m, tmp_path):
    env = _build_synthetic_environment(tmp_path, m)
    manifest = m.load_population_manifest(env["paths"].manifest)
    w2 = m.load_w2_detail(env["paths"].w2_detail, manifest)
    refs = m.load_reference_bundle(env["paths"])
    pb_entries = [
        e for e in w2["entries"].values() if e["pb_pass"]
    ]
    screen = m.screen_ligands_against_scopes(
        env["paths"], pb_entries, manifest, refs
    )
    strict = screen["scopes"][m.SCOPE_STRICT]
    assert "LIGEXACT" in strict["rejected_pdb_ids_by_channel"][
        "exact_canonical_smiles"
    ]
    assert "LIGEXACT" in strict["rejected_pdb_ids_by_channel"][
        "exact_inchikey"
    ]
    assert "OVLP" in strict["rejected_pdb_ids_by_channel"]["pdb_id_overlap"]
    assert "LIGCOMBINED" not in strict["rejected_pdb_ids_by_channel"][
        "exact_canonical_smiles"
    ]
    combined = screen["scopes"][m.SCOPE_COMBINED]
    assert "LIGCOMBINED" in combined["rejected_pdb_ids_by_channel"][
        "exact_canonical_smiles"
    ]
    assert screen["rows_by_pdb"]["A1"]["scopes"][m.SCOPE_STRICT][
        "excluded"
    ] is False
    # Invalid ligand SMILES fails closed.
    broken = dict(manifest)
    broken_entries = {
        k: dict(v) for k, v in manifest["entries_by_pdb"].items()
    }
    broken_entry = dict(broken_entries["A1"])
    broken_entry["chosen_ligand"] = {**broken_entry["chosen_ligand"], "smiles": "not_a_smiles[[["}
    broken_entries["A1"] = broken_entry
    broken["entries_by_pdb"] = broken_entries
    broken_entry_pb = dict(w2["entries"]["A1"])
    broken_entry_pb["chosen_ligand"] = broken_entry["chosen_ligand"]
    broken_screen = m.screen_ligands_against_scopes(
        env["paths"], [broken_entry_pb], broken, refs
    )
    row = broken_screen["rows_by_pdb"]["A1"]
    assert row["status"] != "OK"
    assert row["scopes"][m.SCOPE_STRICT]["excluded"] is True
    assert "ligand_parse_failed" in row["scopes"][m.SCOPE_STRICT][
        "exclusion_reasons"
    ]


def test_ligand_ecfp4_only_tanimoto_rejection_and_inchikey(m):
    # Stereo enantiomers: different canonical SMILES/InChIKey but identical
    # Morgan ECFP4 -> ECFP4-only Tanimoto rejection.
    ref_smiles = "C[C@@H](N)C(=O)O"
    cand_smiles = "C[C@H](N)C(=O)O"
    ref_desc = m._rdkit_mol_fp(ref_smiles)
    cand_desc = m._rdkit_mol_fp(cand_smiles)
    assert ref_desc["canonical_smiles"] != cand_desc["canonical_smiles"]
    assert ref_desc["inchikey"] != cand_desc["inchikey"]
    assert (
        m._max_tanimoto_against_fps(cand_desc["fp"], [ref_desc["fp"]])
        == pytest.approx(1.0)
    )
    manifest = {
        "entries_by_pdb": {
            "X": {
                "pdb_id": "X",
                "chosen_ligand": {
                    "smiles": cand_smiles,
                    "inchikey": cand_desc["inchikey"],
                },
            }
        }
    }
    ref_bundle = {
        "scopes": {
            scope: {
                "pdb_ids": set(),
                "ligand_canonical_smiles": {ref_desc["canonical_smiles"]},
                "ligand_inchikeys": {ref_desc["inchikey"]},
            }
            for scope in m.SCOPE_ORDER
        }
    }
    # screen_ligands_against_scopes needs a paths object only for signature;
    # pass a minimal EnginePaths without touching its files.
    screen = m.screen_ligands_against_scopes(
        m.EnginePaths(), [{"pdb_id": "X"}], manifest, ref_bundle
    )
    row = screen["rows_by_pdb"]["X"]["scopes"][m.SCOPE_STRICT]
    assert row["exact_canonical_smiles"] is False
    assert row["exact_inchikey"] is False
    assert row["max_tanimoto"] == pytest.approx(1.0)
    assert row["tanimoto_ge_0.85"] is True
    assert row["excluded"] is True


def test_lit_pcba_streaming_scan_assertions_and_cache(m, tmp_path):
    env = _build_synthetic_environment(tmp_path, m)
    query_records = [
        {
            "pdb_id": "P_LIT",
            "canonical_smiles": m._rdkit_mol_fp(
                "CCN(CC)CCOC(=O)c1ccccc1"
            )["canonical_smiles"],
            "inchikey": m._rdkit_mol_fp(
                "CCN(CC)CCOC(=O)c1ccccc1"
            )["inchikey"],
        },
        {
            "pdb_id": "P_SAFE",
            "canonical_smiles": m._rdkit_mol_fp(
                "CC(=O)Oc1ccccc1C(=O)O"
            )["canonical_smiles"],
            "inchikey": m._rdkit_mol_fp(
                "CC(=O)Oc1ccccc1C(=O)O"
            )["inchikey"],
        },
    ]
    work_dir = tmp_path / "lit_work"
    result = m.run_lit_pcba_streaming_scan(
        query_records,
        env["paths"].lit_manifest,
        work_dir,
        expected_rows=4,
        expected_targets=2,
        max_workers=1,
    )
    summary = result["summary"]
    assert summary["n_lit_rows_scanned"] == 4
    assert summary["declared_total_rows"] == 4
    assert summary["invalid_rows"] == 0
    assert summary["malformed_rows"] == 0
    assert summary["row_count_matches_declared_total"] is True
    assert summary["invalid_rows_zero"] is True
    assert summary["n_exact_canonical_smiles_overlap"] == 1
    assert summary["n_bad_queries_union"] == 1
    assert result["bad_canonical_smiles"] == [
        m._rdkit_mol_fp("CCN(CC)CCOC(=O)c1ccccc1")["canonical_smiles"]
    ]
    cached = m.run_lit_pcba_streaming_scan(
        query_records,
        env["paths"].lit_manifest,
        work_dir,
        expected_rows=4,
        expected_targets=2,
        max_workers=1,
    )
    assert cached["cache_hit"] is True
    # Query change invalidates cache.
    changed = m.run_lit_pcba_streaming_scan(
        query_records[:1],
        env["paths"].lit_manifest,
        work_dir,
        expected_rows=4,
        expected_targets=2,
        max_workers=1,
    )
    assert changed["cache_hit"] is False
    # Row-count mismatch fails closed.
    with pytest.raises(RuntimeError, match="declared row total mismatch"):
        m.run_lit_pcba_streaming_scan(
            query_records,
            env["paths"].lit_manifest,
            tmp_path / "lit_bad_rows",
            expected_rows=5,
            expected_targets=2,
            max_workers=1,
        )
    # Target count mismatch fails closed.
    with pytest.raises(RuntimeError, match="target count mismatch"):
        m.run_lit_pcba_streaming_scan(
            query_records,
            env["paths"].lit_manifest,
            tmp_path / "lit_bad_targets",
            expected_rows=4,
            expected_targets=3,
            max_workers=1,
        )
    # Invalid SMILES row fails closed.
    bad_root = tmp_path / "lit_invalid"
    bad_root.mkdir()
    bad_gz = bad_root / "actives.tsv.gz"
    with gzip.open(bad_gz, "wt", encoding="utf-8") as handle:
        handle.write("ligand_id\tsmiles\n")
        handle.write("bad1\tnot_a_smiles[[[\n")
    bad_meta = bad_root / "meta.json"
    bad_meta.write_text(
        json.dumps(
            {
                "ligand_sets": {
                    "actives_tsv_gz": {
                        "path": str(bad_gz),
                        "n": 1,
                        "sha256": m.sha256_file(bad_gz),
                    },
                    "decoys_tsv_gz": {
                        "path": str(bad_gz),
                        "n": 1,
                        "sha256": m.sha256_file(bad_gz),
                    },
                }
            }
        )
    )
    bad_manifest = bad_root / "manifest.json"
    bad_manifest.write_text(
        json.dumps(
            {
                "targets": {
                    "T1": {
                        "status": "ok",
                        "matched_smiles": 2,
                        "metadata_path": str(bad_meta),
                    }
                }
            }
        )
    )
    with pytest.raises(RuntimeError, match="invalid row count must be 0"):
        m.run_lit_pcba_streaming_scan(
            query_records,
            bad_manifest,
            tmp_path / "lit_bad_work",
            expected_rows=2,
            expected_targets=1,
            max_workers=1,
        )


def test_lit_pcba_ecfp4_only_and_optional_inchikey_column(m, tmp_path):
    lit_root = tmp_path / "lit"
    lit_root.mkdir()
    query_smiles = "C[C@H](N)C(=O)O"  # L-alanine
    lib_smiles = "C[C@@H](N)C(=O)O"  # D-alanine: ECFP4 identical, SMILES differ
    query = {
        "pdb_id": "P1",
        "canonical_smiles": m._rdkit_mol_fp(query_smiles)[
            "canonical_smiles"
        ],
        "inchikey": m._rdkit_mol_fp(query_smiles)["inchikey"],
    }
    gz = lit_root / "actives.tsv.gz"
    with gzip.open(gz, "wt", encoding="utf-8") as handle:
        handle.write("ligand_id\tsmiles\tinchikey\n")
        handle.write(
            f"a1\t{lib_smiles}\t"
            f"{m._rdkit_mol_fp(lib_smiles)['inchikey']}\n"
        )
    meta_path = lit_root / "meta.json"
    meta_path.write_text(
        json.dumps(
            {
                "ligand_sets": {
                    "actives_tsv_gz": {
                        "path": str(gz),
                        "n": 1,
                        "sha256": m.sha256_file(gz),
                    },
                    "decoys_tsv_gz": {
                        "path": str(gz),
                        "n": 1,
                        "sha256": m.sha256_file(gz),
                    },
                }
            }
        )
    )
    manifest_path = lit_root / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "targets": {
                    "T1": {
                        "status": "ok",
                        "matched_smiles": 2,
                        "metadata_path": str(meta_path),
                    }
                }
            }
        )
    )
    result = m.run_lit_pcba_streaming_scan(
        [query],
        manifest_path,
        lit_root / "work",
        expected_rows=2,
        expected_targets=1,
        max_workers=1,
    )
    summary = result["summary"]
    assert summary["n_lit_rows_scanned"] == 2
    assert summary["invalid_rows"] == 0
    assert summary["n_exact_canonical_smiles_overlap"] == 0
    assert summary["n_tanimoto_ge_0.85"] == 1
    assert summary["library_inchikey_column_present_in_any_file"] is True
    assert summary["n_exact_inchikey_overlap"] == 0  # distinct enantiomers
    assert summary["n_bad_queries_union"] == 1


# ---------------------------------------------------------------------------
# Representative selection / lock-1 / CLI / real artifact guards
# ---------------------------------------------------------------------------


def test_representative_selection_order_deterministic(m):
    members = [
        {"pdb_id": "Z9", "resolution": 1.8, "r_free": 0.18},
        {"pdb_id": "A1", "resolution": 1.8, "r_free": 0.18},
        {"pdb_id": "B2", "resolution": 1.8, "r_free": 0.25},
        {"pdb_id": "C3", "resolution": 2.0, "r_free": 0.10},
    ]
    chosen = m.select_cluster_representative(members)
    assert chosen["pdb_id"] == "A1"
    # Lower resolution wins over lower r_free.
    chosen2 = m.select_cluster_representative(
        [
            {"pdb_id": "B", "resolution": 2.0, "r_free": 0.10},
            {"pdb_id": "A", "resolution": 1.5, "r_free": 0.27},
        ]
    )
    assert chosen2["pdb_id"] == "A"
    # Lower r_free wins at equal resolution.
    chosen3 = m.select_cluster_representative(
        [
            {"pdb_id": "A", "resolution": 2.0, "r_free": 0.20},
            {"pdb_id": "B", "resolution": 2.0, "r_free": 0.18},
        ]
    )
    assert chosen3["pdb_id"] == "B"
    with pytest.raises(ValueError):
        m.select_cluster_representative([])


def test_lock1_three_state_classification_and_non_sealing(m):
    for n, expected in (
        (0, "BLOCKED_HARD_MIN_NOT_MET"),
        (99, "BLOCKED_HARD_MIN_NOT_MET"),
        (100, "HARD_MIN_MET_TARGET_NOT_MET"),
        (149, "HARD_MIN_MET_TARGET_NOT_MET"),
        (150, "TARGET_MET_PENDING_OTHER_GATES"),
        (300, "TARGET_MET_PENDING_OTHER_GATES"),
    ):
        result = m.classify_lock1_with_contract(n)
        assert result["status"] == expected
        assert result["n_independent_clusters"] == n
        assert result["hard_min"] == 100
        assert result["target"] == 150
        assert result["lock1_sealing_allowed"] is False
        assert result["locked_v1_exists"] is False
        assert result["vault_sealed"] is False
        assert result["STAGE2_TRAINING_AUTHORIZED"] is False
        assert result["G4_STATUS"] == "BLOCKED"
        assert result["G6_STATUS"] == "BLOCKED"
        assert result["claim_flags"] == m.CLAIM_FLAGS
        assert isinstance(result["protocol_sha256"], str)
        assert len(result["protocol_sha256"]) == 64
        assert result["protocol_v2_1_sha256"] == (
            "0909eda3c2e355ecdbbcc3acd0fbb89a2b146e79a6bf43f00d0ad3d31a2863d8"
        )
        assert result["parent_protocol_v2_sha256"] == (
            "fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1"
        )
        assert result["protocol_sha256"] == result["protocol_v2_1_sha256"]
        assert result["protocol_version"] == "2.1.0-draft-amendment"
    with pytest.raises(ValueError):
        m.classify_lock1_with_contract(-1)


def test_lock1_v2_1_digest_binding_and_policy_rebuild_tiers(m, tmp_path):
    """P1-05: Lock-1 binds to validated v2.1 contract and parent lineage."""

    paths = m.EnginePaths(work_root=tmp_path / "work")
    result = m.classify_lock1_with_contract(101, paths)
    assert result["status"] == "HARD_MIN_MET_TARGET_NOT_MET"
    assert result["protocol_v2_1_sha256"] == (
        "0909eda3c2e355ecdbbcc3acd0fbb89a2b146e79a6bf43f00d0ad3d31a2863d8"
    )
    assert result["parent_protocol_v2_sha256"] == (
        "fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1"
    )
    assert result["protocol_sha256"] == result["protocol_v2_1_sha256"]
    assert result["lock1_sealing_allowed"] is False
    assert str(paths.amendment_module).endswith(
        "step11_sealed_r5_protocol_v2_1_amendment.py"
    )
    assert paths.w1_contract_json.is_file()

    committed = json.loads(
        (
            Path(__file__).resolve().parents[2]
            / "benchmarks"
            / "docking_search_v2"
            / "evidence"
            / "step11_stage2_2_w3_leakage_and_attribution.json"
        ).read_text(encoding="utf-8")
    )
    assert committed["lock1_classification"]["protocol_v2_1_sha256"] == (
        result["protocol_v2_1_sha256"]
    )
    assert committed["lock1_classification"]["parent_protocol_v2_sha256"] == (
        result["parent_protocol_v2_sha256"]
    )
    assert committed["lock1_classification"]["protocol_sha256"] == (
        result["protocol_v2_1_sha256"]
    )
    assert committed["lock1_classification"]["protocol_version"] == (
        "2.1.0-draft-amendment"
    )
    rebuilds = committed["eligibility_funnel"]["policy_graph_rebuilds"]
    assert len(rebuilds) == 8
    for block in rebuilds.values():
        assert block["protocol_v2_1_sha256"] == result[
            "protocol_v2_1_sha256"
        ]
        assert block["parent_protocol_v2_sha256"] == result[
            "parent_protocol_v2_sha256"
        ]


def test_governing_full_chain_rejected_is_span_b_union_global_pairwise(m):
    """P1-07: governing_full_chain_rejected_pdb_ids must equal the union."""

    committed = json.loads(
        (
            Path(__file__).resolve().parents[2]
            / "benchmarks"
            / "docking_search_v2"
            / "evidence"
            / "step11_stage2_2_w3_leakage_and_attribution.json"
        ).read_text(encoding="utf-8")
    )
    strict = committed["full_chain_sequence_leakage"]["scopes"][
        m.SCOPE_STRICT
    ]
    span_b = set(strict["rejected_pdb_ids"]["span_b"])
    global_pw = set(strict["rejected_pdb_ids"]["global_pairwise"])
    governing = set(strict["governing_full_chain_rejected_pdb_ids"])
    assert governing == span_b | global_pw
    assert len(governing) == 225
    assert len(governing) != 0
    assert strict["channel_rejected_counts"][
        "governing_span_b_or_global_pairwise_union"
    ] == len(governing)


def test_cli_missing_w2_returns_not_ready(m, tmp_path, monkeypatch):
    env = _build_synthetic_environment(tmp_path, m)
    orig_engine_paths = m.EnginePaths
    iso_vault = env["paths"].vault_root

    def _isolated_engine_paths(*args, **kwargs):
        kwargs.setdefault("vault_root", iso_vault)
        return orig_engine_paths(*args, **kwargs)

    monkeypatch.setattr(m, "DEFAULT_VAULT_ROOT", iso_vault)
    monkeypatch.setattr(m, "EnginePaths", _isolated_engine_paths)
    missing = tmp_path / "missing_w2.json"
    rc = m.main(
        [
            "--manifest",
            str(env["paths"].manifest),
            "--w2-detail",
            str(missing),
            "--work-root",
            str(tmp_path / "cli_work"),
            "--output-json",
            str(tmp_path / "cli.json"),
            "--output-md",
            str(tmp_path / "cli.md"),
        ]
    )
    assert rc == 2
    assert not (tmp_path / "cli.json").exists()
    rc2 = m.main(
        [
            "--manifest",
            str(env["paths"].manifest),
            "--w2-detail",
            str(env["paths"].w2_detail),
            "--work-root",
            str(tmp_path / "cli_work"),
            "--check-w2-ready",
        ]
    )
    assert rc2 == 0


def test_synthetic_evidence_no_raw_sequences_or_coordinates(m, tmp_path):
    env = _build_synthetic_environment(tmp_path, m)
    monkeypatch_mod = pytest.MonkeyPatch()
    monkeypatch_mod.setattr(
        m, "run_provenance_bound_search", _fake_search_factory(m)
    )
    try:
        evidence = m.build_stage2_2_evidence(
            env["paths"],
            p4_p5b_reference=env["p4_p5b_reference"],
            lit_expected_rows=4,
            lit_expected_targets=2,
            lit_max_workers=1,
            write_detail=True,
        )
    finally:
        monkeypatch_mod.undo()
    text = json.dumps(evidence)
    assert "<2 MiB" not in text
    for sequence in (
        env["sequences"]["a"],
        env["sequences"]["b"],
        env["sequences"]["s1"],
        env["sequences"]["ref_full"]["R0"],
    ):
        assert sequence not in text
    for forbidden_key in ('"atom_pos"', '"coordinates"', '"x":'):
        assert forbidden_key not in text
    assert len(text.encode("utf-8")) < m.MAX_EVIDENCE_BYTES
    # Exact preliminary mapping histogram from the synthetic plan.
    prelim = evidence["preliminary_to_final_cluster_mapping"]
    assert prelim["n_preliminary_clusters"] == 15
    assert prelim["preliminary_clusters_with_0_clean_structures"] == 5
    assert prelim["preliminary_clusters_with_1_clean_structure"] == 8
    assert prelim["preliminary_clusters_with_ge2_clean_structures"] == 2
    assert prelim["preliminary_clusters_split_into_multiple_final_clusters_count"] == 1
    assert prelim["final_clusters_merging_multiple_preliminary_clusters_count"] == 1
    # Verified-scope sensitivity counts.
    verify = evidence["eligibility_funnel"]["verified_scope_sensitivity"]
    assert verify["verified_channel_rejected_counts"][
        "full_chain_span_b_verified_g4_scope"
    ] == 1
    assert verify["strict_clean_also_verified_clean_count"] == 13
    # Full-chain sensitivities independently graph-rebuilt (P1-02).
    sens = evidence["eligibility_funnel"]["full_chain_rule_sensitivities"]
    assert sens["global_pairwise_ge_0.30_strict_prior_g4"]["independent_graph_rebuilt"] is True
    assert sens["global_pairwise_ge_0.30_strict_prior_g4"]["final_clusters_remaining_count"] == 10
    rebuilds = evidence["eligibility_funnel"]["policy_graph_rebuilds"]
    assert len(rebuilds) == 8
    assert rebuilds["strict_protocol_v2_verbatim"]["rebuilt_K_realized"] == 10
    assert rebuilds["span_b_plus_stage15_site_cov"]["rebuilt_K_realized"] == 10
    # Global pairwise verification rejects strict leaks independently.
    strict_full = evidence["full_chain_sequence_leakage"]["scopes"][
        m.SCOPE_STRICT
    ]
    assert strict_full["channel_rejected_counts"]["global_pairwise"] == 2
    assert strict_full["span_b_vs_global_pairwise_discrepancy"] == {
        "span_b_only": [],
        "global_pairwise_only": [],
    }
    assert set(strict_full["governing_full_chain_rejected_pdb_ids"]) == (
        set(strict_full["rejected_pdb_ids"]["span_b"])
        | set(strict_full["rejected_pdb_ids"]["global_pairwise"])
    )
    for block in rebuilds.values():
        assert block["protocol_v2_1_sha256"] == (
            "0909eda3c2e355ecdbbcc3acd0fbb89a2b146e79a6bf43f00d0ad3d31a2863d8"
        )
        assert block["parent_protocol_v2_sha256"] == (
            "fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1"
        )
    # Detail JSON persisted only under persistent work root.
    detail_info = evidence["input_provenance"]["full_candidate_detail"]
    assert detail_info["bytes"] > 0
    assert str(env["paths"].work_root) in detail_info["path"]
    assert len(detail_info["sha256"]) == 64


# ---------------------------------------------------------------------------
# Local artifact checks (CI-safe skips)
# ---------------------------------------------------------------------------


def test_real_manifest_and_reference_bundle_if_available(m):
    if not m.DEFAULT_MANIFEST_PATH.is_file():
        pytest.skip("local frozen 1,801 manifest not available")
    manifest = m.load_population_manifest(
        m.DEFAULT_MANIFEST_PATH,
        expected_entries=1801,
        expected_preliminary_clusters=479,
    )
    assert manifest["n_entries"] == 1801
    assert manifest["n_preliminary_clusters"] == 479
    assert len(manifest["entries_by_pdb"]) == 1801
    required = [
        m.DEFAULT_SCOPE_SETS_PATH,
        m.DEFAULT_REF_FULL_FASTA,
        m.DEFAULT_REF_SITE_FASTA,
        m.DEFAULT_REF_FULL_MAP,
        m.DEFAULT_REF_SITE_MAP,
        m.DEFAULT_PROTECTED_REFS_PATH,
        m.DEFAULT_PROTECTED_FULL_FASTA,
        m.DEFAULT_PROTECTED_SITE_FASTA,
        m.DEFAULT_OPTION_A_FASTA,
    ]
    if not all(p.is_file() for p in required):
        pytest.skip("local frozen reference caches not available")
    refs = m.load_reference_bundle(m.EnginePaths())
    counts = refs["counts"]
    assert counts["strict_full_target_ids"] == 4775
    assert counts["verified_full_target_ids"] == 3590
    assert counts["protected_full_target_ids"] == 5982
    assert counts["protected_site_target_rows"] == 6261
    assert counts["protected_site_true_crystal_rows"] == 1486
    assert counts["protected_site_fallback_rows"] == 4775
    assert counts["ref_full_sequences"] == 4775
    assert counts["ref_site_sequences"] == 5083
    assert counts["strict_ligand_smiles"] == 7050
    assert counts["verified_ligand_smiles"] == 5727
    assert counts["combined_ligand_smiles"] == 7870
    assert counts["combined_ligand_inchikeys"] == 8136
    assert counts["combined_pdb_ids"] == 22565
    assert len(refs["scopes"][m.SCOPE_STRICT]["pdb_ids"]) == 21548
    assert len(refs["scopes"][m.SCOPE_STRICT]["ligand_inchikeys"]) == 7312
    assert len(refs["scopes"][m.SCOPE_VERIFIED]["pdb_ids"]) == 4928
    assert len(refs["scopes"][m.SCOPE_VERIFIED]["ligand_inchikeys"]) == 6048
    # G4 raw pool sequence-hash count is contained in strict full targets.
    ref_full_map = refs["ref_full_map"]
    g4_hashes = {
        r["seq_sha256"]
        for r in ref_full_map.values()
        if "G4-BindingDB-pool" in (r.get("cohorts") or [])
    }
    assert len(g4_hashes) == 1263


def test_real_local_w2_detail_if_complete(m):
    if not m.DEFAULT_W2_DETAIL_PATH.is_file():
        pytest.skip("local W2 detail not available yet")
    if not m.DEFAULT_MANIFEST_PATH.is_file():
        pytest.skip("local manifest not available")
    manifest = m.load_population_manifest(m.DEFAULT_MANIFEST_PATH)
    try:
        detail = m.load_w2_detail(m.DEFAULT_W2_DETAIL_PATH, manifest)
    except m.W2DetailNotReadyError as exc:
        pytest.skip(f"local W2 detail still in progress: {exc}")
    assert detail["n_entries"] == 1801
    assert detail["sha256"] and len(detail["sha256"]) == 64
    pb_pass = sum(1 for e in detail["entries"].values() if e["pb_pass"])
    assert pb_pass >= 0


def test_real_p4_p5b_reference_if_available(m):
    paths = m.EnginePaths()
    required = [
        paths.train_manifest,
        paths.p4_audit_evidence,
        paths.p4_audit_work_dir / "p4_vs_eval5_easysearch.tsv",
        paths.p4_audit_work_dir / "p4_vs_eval5_easysearch.meta.json",
    ]
    if not all(p.is_file() for p in required):
        pytest.skip("local P4/P5b caches not available")
    ref = m.load_p4_p5b_reference(paths)
    assert ref["scopes"]["P4"]["pdb_count"] == 3744
    assert ref["scopes"]["P5b"]["pdb_count"] == 3413
    assert (
        ref["provenance"]["p4_surviving_pdb_ids_sha256"]
        == m.FROZEN_P4_PDB_IDS_SHA256
    )
    assert (
        ref["provenance"]["p5b_surviving_pdb_ids_sha256"]
        == m.FROZEN_P5B_PDB_IDS_SHA256
    )


def test_committed_evidence_if_present_is_valid_and_under_2mib(m):
    if not m.DEFAULT_EVIDENCE_JSON.is_file():
        pytest.skip("real W3 evidence not generated yet")
    raw_bytes = m.DEFAULT_EVIDENCE_JSON.read_bytes()
    assert len(raw_bytes) < m.MAX_EVIDENCE_BYTES
    evidence = json.loads(raw_bytes)
    assert evidence["schema_id"] == m.SCHEMA_ID
    assert evidence["status"] == "COMPLETED"
    assert evidence["locked_v1_exists"] is False
    assert evidence["vault_sealed"] is False
    assert evidence["STAGE2_TRAINING_AUTHORIZED"] is False
    assert evidence["G4_STATUS"] == "BLOCKED"
    assert evidence["G6_STATUS"] == "BLOCKED"
    assert evidence["claim_flags"] == m.CLAIM_FLAGS
    conservation = evidence["w2_funnel"]["conservation"]
    assert conservation["all_conservation_checks_pass"] is True
    assert evidence["w2_funnel"]["manifest_entries"] == 1801
    assert evidence["w2_funnel"]["pb_pass_count"] + evidence["w2_funnel"][
        "non_pb_pass_count"
    ] == 1801
    lock1 = evidence["lock1_classification"]
    assert lock1["n_independent_clusters"] == evidence[
        "final_independent_binding_chain_clusters"
    ]["K_realized"]
    assert lock1["lock1_sealing_allowed"] is False
    assert lock1["status"] in {
        "BLOCKED_HARD_MIN_NOT_MET",
        "HARD_MIN_MET_TARGET_NOT_MET",
        "TARGET_MET_PENDING_OTHER_GATES",
    }
    lit = evidence["lit_pcba_scan"]["summary"]
    assert lit["n_lit_rows_scanned"] == 1565523
    assert lit["invalid_rows"] == 0
    assert evidence["binding_site_gapped_leakage"]["fallback_portion_label"] == (
        "PARTIAL_3D_SITE_UNVERIFIED"
    )
    md_path = m.DEFAULT_EVIDENCE_MD
    if md_path.is_file():
        md = md_path.read_text()
        assert "K_realized" in md
        assert "BLOCKED_HARD_MIN_NOT_MET" in md or "TARGET" in md


def test_local_locked_v1_absent_if_vault_available(m, tmp_path):
    """Pre-sealing absence & synthetic post-sealing fail-closed guard on isolated vault fixture."""
    from tests.unit._vault_test_fixtures import (
        make_isolated_pre_sealing_vault,
        synthetic_readonly_post_sealing_vault,
    )

    isolated_vault = make_isolated_pre_sealing_vault(tmp_path)
    assert not (isolated_vault / "locked_v1").exists()
    guard = m.verify_non_sealing_guard(isolated_vault)
    assert guard["locked_v1_exists"] is False
    with synthetic_readonly_post_sealing_vault(tmp_path) as (post_vault, _):
        with pytest.raises(RuntimeError, match="locked_v1"):
            m.verify_non_sealing_guard(post_vault)


def test_stage2_2_1_bridge_node_removal_splits_rebuilt_cluster_graph(
    monkeypatch, m, tmp_path
):
    """P1-02 regression: removing bridge B in A--B--C MUST rebuild into 2 clusters."""

    seq_a = "A" * 40 + "C" * 40
    seq_b = "A" * 40 + "D" * 40
    seq_c = "E" * 40 + "D" * 40
    ha = m.sequence_sha256(seq_a)
    hb = m.sequence_sha256(seq_b)
    hc = m.sequence_sha256(seq_c)
    ref_seq = "W" * 80
    hr = m.sequence_sha256(ref_seq)

    def _entry(pdb_id: str, seq: str, h: str, res: float):
        return {
            "pdb_id": pdb_id,
            "resolution": res,
            "r_free": 0.20,
            "preliminary_cluster_id": "PC_BRIDGE",
            "contacting_chains": [
                {
                    "auth_asym_id": "A",
                    "polymer_sequence": seq,
                    "seq_sha256": h,
                    "contact_residue_count": 10,
                    "contact_atom_count": 20,
                    "min_heavy_atom_distance_angstrom": 3.0,
                }
            ],
        }

    entries_abc = [_entry("P_A", seq_a, ha, 1.5), _entry("P_B", seq_b, hb, 1.6), _entry("P_C", seq_c, hc, 1.7)]
    entries_ac = [_entry("P_A", seq_a, ha, 1.5), _entry("P_C", seq_c, hc, 1.7)]
    candidate_universe = {
        "seq_text_by_hash": {ha: seq_a, hb: seq_b, hc: seq_c},
    }
    reference_bundle = {
        "ref_seq_by_hash": {hr: ref_seq},
        "scopes": {m.SCOPE_STRICT: {"full_target_hashes": {hr}}},
    }

    def fake_search(q_fasta, t_fasta, out_tsv, meta_json, tmp_dir, params, **kwargs):
        q_seqs = m.read_fasta_sequences(q_fasta)
        t_seqs = m.read_fasta_sequences(t_fasta)
        rows = []
        for qid, qseq in q_seqs.items():
            for tid, tseq in t_seqs.items():
                qh = m._strip_sequence_id_prefix(qid)
                th = m._strip_sequence_id_prefix(tid)
                # Connect A--B and B--C at fident=0.50, full coverage; NOT A--C!
                if {qh, th} in ({ha, hb}, {hb, hc}) or qh == th:
                    rows.append(
                        f"{qid}\t{tid}\t0.500\t80\t80\t80\t1\t80\t1\t80\t1e-10\t100"
                    )
        Path(out_tsv).parent.mkdir(parents=True, exist_ok=True)
        Path(out_tsv).write_text("\n".join(rows) + ("\n" if rows else ""), encoding="utf-8")
        return {"output_path": str(out_tsv), "provenance": {}}

    monkeypatch.setattr(m, "run_provenance_bound_search", fake_search)
    paths = m.EnginePaths(work_root=tmp_path / "work")
    paths.ensure_work_root()
    res_abc = m.recompute_final_binding_chain_clusters(
        paths, entries_abc, candidate_universe, reference_bundle, search_tag="bridge_abc"
    )
    assert res_abc["K_realized"] == 1
    res_ac = m.recompute_final_binding_chain_clusters(
        paths, entries_ac, candidate_universe, reference_bundle, search_tag="bridge_ac"
    )
    # Removing bridge node B splits A and C into TWO independent clusters!
    assert res_ac["K_realized"] == 2
    assert {r["pdb_id"] for r in res_ac["representatives"]} == {"P_A", "P_C"}


def test_stage2_2_1_verbatim_site_rejects_partial_hit_vs_stage15_coverage(
    monkeypatch, m, tmp_path
):
    """P0-02 regression: §5.3 verbatim rejects partial gid>=0.40; Stage 1.5 cov allows it."""

    paths = m.EnginePaths(work_root=tmp_path / "work_site")
    paths.ensure_work_root()
    pb_entries = [
        {
            "j": 0,
            "pdb_id": "PARTIAL1",
            "binding_site_sequences": ["ACDEFGHIKLMNPQR"],  # len=15
            "contacting_chains": [],
        }
    ]
    tseq = "ACDEF" + "W" * 95  # len=100
    th = m.sequence_sha256(tseq)
    reference_bundle = {
        "ref_site_fasta_path": str(tmp_path / "ref_site.fasta"),
        "ref_site_fasta_sha256": "0" * 64,
        "ref_seq_by_hash": {th: tseq},
        "site_target_entries": [
            {
                "orig_id": "fb_0",
                "seq_sha256": th,
                "source": "prior_g4_full_chain_fallback",
                "ref_type": "full_chain_fallback",
                "is_fallback": True,
                "in_strict_scope": True,
                "in_verified_scope": True,
            }
        ],
        "scopes": {
            m.SCOPE_STRICT: {"site_target_ids": {"fb_0"}},
            m.SCOPE_VERIFIED: {"site_target_ids": {"fb_0"}},
        },
    }

    def fake_site_search(q_fasta, t_fasta, out_tsv, meta_json, tmp_dir, params, **kwargs):
        # 5-aa local alignment out of qlen=15 -> gid=3/5=0.60 >= 0.40,
        # but alnlen=5 < 0.80*15=12 so Stage 1.5 coverage rule does NOT reject.
        row = "s0|PARTIAL1|site|0\tst_0\t0.600\t5\t15\t100\t1\t5\t1\t5\t1.0\t20\tACDEF\tACDWW\n"
        Path(out_tsv).parent.mkdir(parents=True, exist_ok=True)
        Path(out_tsv).write_text(row, encoding="utf-8")
        return {"output_path": str(out_tsv), "provenance": {}}

    monkeypatch.setattr(m, "run_provenance_bound_search", fake_site_search)
    res = m.screen_binding_site_gapped_leakage(paths, pb_entries, reference_bundle)
    counts = res["counts"]
    assert counts["governing_site_rule"] == "protocol_v2_sec5_3_verbatim_gapped_identity_ge_0.40"
    assert counts["rejected_union_pdb_ids"] == ["PARTIAL1"]
    assert counts["stage15_coverage_sensitivity_union_pdb_ids"] == []
    assert counts["verbatim_vs_stage15_coverage_delta_count"] == 1


def test_stage2_2_1_non_prior_g4_self_sibling_external_separation(m):
    """P1-04 regression: separates exact self, intra-1801 sibling, and external non-1801."""

    seq_self = "A" * 50
    seq_sib = "C" * 50
    seq_ext = "D" * 50
    hs = m.sequence_sha256(seq_self)
    hb = m.sequence_sha256(seq_sib)
    he = m.sequence_sha256(seq_ext)
    manifest = {"entries_by_pdb": {"P_SELF": {}, "P_SIB1": {}, "P_SIB2": {}, "P_EXT": {}}}
    candidate_universe = {
        "screening_hashes_by_pdb": {
            "P_SELF": [hs],
            "P_SIB1": [hb],
            "P_EXT": [he],
        }
    }
    reference_bundle = {
        "full_sources": {
            "ex:P_SELF:0": "existing772",
            "ex:P_SIB2:0": "existing772",
            "ex:OUTSIDE1:0": "existing772",
        },
        "protected_full_fasta": {
            "ex:P_SELF:0": seq_self,
            "ex:P_SIB2:0": seq_sib,
            "ex:OUTSIDE1:0": seq_ext,
        },
    }
    span_hits = [
        {"query": f"{m.FULL_QUERY_PREFIX}{hs}", "target": f"{m.FULL_TARGET_PREFIX}{hs}", "fident": 1.0, "alnlen": 50, "qlen": 50, "tlen": 50, "qstart": 1, "qend": 50, "tstart": 1, "tend": 50},
        {"query": f"{m.FULL_QUERY_PREFIX}{hb}", "target": f"{m.FULL_TARGET_PREFIX}{hb}", "fident": 1.0, "alnlen": 50, "qlen": 50, "tlen": 50, "qstart": 1, "qend": 50, "tstart": 1, "tend": 50},
        {"query": f"{m.FULL_QUERY_PREFIX}{he}", "target": f"{m.FULL_TARGET_PREFIX}{he}", "fident": 1.0, "alnlen": 50, "qlen": 50, "tlen": 50, "qstart": 1, "qend": 50, "tstart": 1, "tend": 50},
    ]
    sep = m.analyze_non_prior_g4_protected_pool_separation(
        ["P_SELF", "P_SIB1", "P_EXT"],
        manifest,
        candidate_universe,
        reference_bundle,
        span_hits,
    )
    assert sep["span_b_same_pdb_self_only_count"] == 1
    assert sep["span_b_intra_1801_sibling_only_count"] == 1
    assert sep["span_b_external_non1801_count"] == 1
    assert sep["span_b_external_non1801_pdb_ids"] == ["P_EXT"]


@pytest.mark.parametrize("missing", [{}, {"2": ""}, {"2": "  "}])
def test_partial_manifest_sequence_coverage_fails_closed(missing):
    mod = _load_module()
    with pytest.raises(ValueError, match="Unresolved manifest sequence for 1ABC: 2"):
        mod.build_candidate_sequence_universe(
            {"entries": {"1ABC": {}}},
            {"entries_by_pdb": {"1ABC": {"sequences": [1, 2]}}},
            {"1": "ACDE", **missing},
        )
