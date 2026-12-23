"""Step 3 Commit 1 unit tests: Hotfix 3.0a (RLock stress), 3.0b (E_int Pauli Core), 3.0c (stereo gate)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import numpy as np
import pytest
import torch

from betelgeuze_engine_v2.docking.p0_refinement import P0TorsionRotor
from betelgeuze_engine_v2.docking.scorer_v2 import (
    ScorerV2Config,
    ScorerV2Session,
    python_reference_score_and_grad,
)
from betelgeuze_engine_v2.molecular.models import (
    AllAtomSystem,
    Atom,
    Bond,
    Chain,
    Residue,
    StructureProvenance,
    atomic_number_for_element,
)
from betelgeuze_engine_v2.molecular.serialization import (
    canonical_coordinates_sha256,
    canonical_system_sha256,
    canonical_topology_sha256,
)
from betelgeuze_engine_v2 import stack_round3_integrity_compat as sric


def _mini_sys(
    atoms_spec: list[tuple[str, str, tuple[float, float, float]]],
    bonds_spec: list[tuple[int, int, float]] = (),
    *,
    system_id: str = "hotfix",
) -> AllAtomSystem:
    atoms = [
        Atom(
            index=i,
            name=name,
            element=el,
            atomic_number=atomic_number_for_element(el),
            residue_index=0,
            partial_charge_e=0.0,
        )
        for i, (name, el, _xyz) in enumerate(atoms_spec)
    ]
    bonds = [
        Bond(index=bi, atom_i=min(a, b), atom_j=max(a, b), order=order)
        for bi, (a, b, order) in enumerate(bonds_spec)
    ]
    res = Residue(
        index=0,
        name="LIG",
        chain_index=0,
        sequence_number=1,
        atom_indices=tuple(range(len(atoms))),
        entity_type="non_polymer",
        hetero=True,
    )
    ch = Chain(index=0, chain_id="A", residue_indices=(0,))
    return AllAtomSystem(
        system_id=system_id,
        atoms=tuple(atoms),
        bonds=tuple(bonds),
        residues=(res,),
        chains=(ch,),
        coordinates=torch.tensor([[xyz for _, _, xyz in atoms_spec]], dtype=torch.float64),
        provenance=StructureProvenance(source_format="synthetic", source_id=system_id),
    )


def test_hotfix_3_0a_canonical_sha_cache_thread_safety_stress() -> None:
    """8-thread concurrent stress test on _CANONICAL_SHA_CACHE with RLock + bounded LRU."""
    systems = [
        _mini_sys(
            [("C1", "C", (float(k), 0.0, 0.0)), ("O1", "O", (float(k) + 1.4, 0.0, 0.0))],
            [(0, 1, 1.0)],
            system_id=f"stress_{k}",
        )
        for k in range(60)
    ]
    expected = {s.system_id: canonical_system_sha256(s) for s in systems}

    def worker(wid: int) -> None:
        for step in range(40):
            s = systems[(wid * 7 + step) % len(systems)]
            assert canonical_system_sha256(s) == expected[s.system_id]
            t_sha = canonical_topology_sha256(s)
            c_sha = canonical_coordinates_sha256(s)
            assert len(t_sha) == 64 and len(c_sha) == 64

    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(worker, w) for w in range(8)]
        for f in futs:
            f.result()

    assert len(sric._CANONICAL_SHA_CACHE) <= sric._CANONICAL_SHA_CACHE_MAX


@pytest.mark.parametrize("soft_core", [False, True])
def test_hotfix_3_0b_internal_pauli_core_blocks_078A_fusion_and_grad_parity(soft_core: bool) -> None:
    """0.78 A internal heavy clash gets > +200 kcal/mol penalty; Rust vs Python < 1e-12; FD grad < 1e-6."""
    # Far-away receptor so only E_int acts
    rec = _mini_sys([("C1", "C", (50.0, 50.0, 50.0))], system_id="far_rec")
    # 5-carbon chain folded so C0 and C4 (graph_dist=4) are 0.78 A apart, plus H0 and H4 (graph_dist=6) 0.78 A apart
    lig = _mini_sys(
        [
            ("C0", "C", (0.0, 0.0, 0.0)),
            ("C1", "C", (1.5, 0.0, 0.0)),
            ("C2", "C", (2.2, 1.3, 0.0)),
            ("C3", "C", (1.2, 2.2, 0.2)),
            ("C4", "C", (0.78, 0.0, 0.0)),  # 0.78 A from C0!
            ("H0", "H", (0.0, -1.0, 0.0)),
            ("H4", "H", (0.78, -1.0, 0.0)),  # 0.78 A from H0!
        ],
        [(0, 1, 1.0), (1, 2, 1.0), (2, 3, 1.0), (3, 4, 1.0), (0, 5, 1.0), (4, 6, 1.0)],
        system_id="folded_chain",
    )
    rotors = (P0TorsionRotor(axis_atom_a=1, axis_atom_b=2, moving_atoms=(3, 4, 6)),)
    cfg = ScorerV2Config(w_box=0.0)
    sess = ScorerV2Session(rec, lig, (0.0, 0.0, 0.0), (40.0, 40.0, 40.0), rotors=rotors, config=cfg)

    coords = lig.coordinates[0].numpy().copy()
    rust_terms = sess.score_terms(coords, soft_core=soft_core)
    rust_val, rust_grad = sess.score_and_grad(coords, soft_core=soft_core)
    py_terms, py_grad = python_reference_score_and_grad(
        sess.typing, coords, (0.0, 0.0, 0.0), (20.0, 20.0, 20.0), cfg, soft_core=soft_core
    )

    if not soft_core:
        # C0-C4 at 0.78 A alone contributes 80*(2.618-0.78)^2 = +270.3 kcal/mol > 200 kcal/mol!
        assert rust_terms["internal"] > 200.0, f"internal={rust_terms['internal']}"
    assert abs(rust_val - py_terms["total_score"]) < 1.0e-12
    assert abs(rust_terms["internal"] - py_terms["internal"]) < 1.0e-12
    assert float(np.max(np.abs(rust_grad - py_grad))) < 1.0e-12

    # Central finite-difference gradient check (< 1e-6)
    eps = 1.0e-6
    fd = np.zeros_like(coords)
    for i in range(coords.shape[0]):
        for d in range(3):
            p = coords.copy(); m = coords.copy()
            p[i, d] += eps; m[i, d] -= eps
            ep, _ = sess.score_and_grad(p, soft_core=soft_core)
            em, _ = sess.score_and_grad(m, soft_core=soft_core)
            fd[i, d] = (ep - em) / (2.0 * eps)
    assert float(np.max(np.abs(rust_grad - fd))) < 1.0e-6


def test_hotfix_3_0c_benchmark_init_stereo_gate_rejects_inverted_and_accepts_valid(
    tmp_path,
) -> None:
    """Hotfix 3.0c: PoseBusters init_sdf gate catches inverted chirality & passes valid SMILES-init."""
    from rdkit import Chem
    from rdkit.Chem import AllChem
    from tools.benchmark_init_stereo_gate import (
        build_validated_smiles_init_ligand,
        check_init_sdf_posebusters_stereo,
    )

    # Create a chiral crystal ligand (L-alanine-like chiral center) + minimal receptor PDB
    crystal = Chem.AddHs(Chem.MolFromSmiles("C[C@H](N)C(=O)OCC"))
    params = AllChem.ETKDGv3()
    params.randomSeed = 42
    assert AllChem.EmbedMolecule(crystal, params) == 0
    crystal_sdf = tmp_path / "crystal.sdf"
    w = Chem.SDWriter(str(crystal_sdf))
    w.SetForceV3000(False)
    w.write(crystal)
    w.close()

    rec_pdb = tmp_path / "receptor.pdb"
    rec_pdb.write_text(
        "ATOM      1  CA  ALA A   1      20.000  20.000  20.000  1.00 10.00           C  \n"
        "END\n",
        encoding="utf-8",
    )

    # 1. Validated builder produces a PoseBusters stereo-valid init_sdf
    init_mol, smiles, status, diag = build_validated_smiles_init_ligand(
        crystal, crystal_sdf, rec_pdb, np.array([0.0, 0.0, 0.0]), base_seed=2026, max_attempts=10
    )
    assert status == "ok" and init_mol is not None and diag["tetrahedral_chirality"] is True
    assert diag["double_bond_stereochemistry"] is True

    # 2. Mirror-inverted coordinates (x -> -x) must be REJECTED by check_init_sdf_posebusters_stereo
    inv = Chem.Mol(crystal)
    conf = inv.GetConformer(0)
    for i in range(inv.GetNumAtoms()):
        p = conf.GetAtomPosition(i)
        conf.SetAtomPosition(i, (-p.x, p.y, p.z))
    inv_sdf = tmp_path / "inverted.sdf"
    w2 = Chem.SDWriter(str(inv_sdf))
    w2.SetForceV3000(False)
    w2.write(inv)
    w2.close()
    ok_inv, diag_inv = check_init_sdf_posebusters_stereo(inv_sdf, crystal_sdf, rec_pdb)
    assert ok_inv is False
    assert diag_inv["tetrahedral_chirality"] is False

