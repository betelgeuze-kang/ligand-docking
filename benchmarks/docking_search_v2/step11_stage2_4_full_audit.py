"""Exhaustive paired-column replay of frozen Stage 2.2 records. No model execution."""

import argparse
import random
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import step11_stage2_2_2_global_pairwise_audit as w

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = ROOT / "docs/protocols/SEALED_R5_PROTOCOL_V2_2.md"
CACHE = w.STAGE22_ROOT / "v22_2294ec02f"
EVIDENCE = Path(__file__).parent / "evidence/step11_stage2_4"
SHA = "2af45af5fc5e18be81229c8b41536f91001cdf5a2ce684d9184b4f1b7bd4f0d3"


def require(value, reason):
    if not value:
        raise ValueError(reason)


def inputs():
    import Bio

    w.verify_non_sealing_guard(w.DEFAULT_VAULT_ROOT)
    paths = w.AuditPaths()
    files = {
        PROTOCOL: SHA,
        Path(
            w.__file__
        ): "21e19a30f76dbee95d5b5b255a40d61a39b5509e11b25a369e0aee94d89f1ad5",
        w.CONTRACT_MODULE_PATH: "dcb47d54135551a009fd68afab423f098a1aed38bbb6e76ec63fb8b583e65305",
        paths.w3_evidence: "4c03f1bac247244d98cdd6ade4186697a59d8aa9146ac271fb23f062c27290e1",
        paths.manifest: "a751eb77d771a46519249684dedb253e3cf51018b27d7e542b3a39bf8718267b",
        paths.w2_detail: "36fc6c11586f8509097ce6bf56e04f65568b64961aa3c855d6433d49d655de93",
        paths.option_a_fasta: "d08fcb62acf5c509a429a497c153edf676c09d81fc8407d8d5bd183e8356d4c9",
        w.DEFAULT_REF_FULL_FASTA: w.REF_FULL_SHA256_EXPECTED,
        EVIDENCE
        / "strict_277.tsv": "68378ef59cebe74c8d942c31426181c9bade5bf98926dfb0202cef298b98399c",
    }
    for path, sha in files.items():
        require(w.sha256_file(path) == sha, str(path))
    require(Bio.__version__ == "1.81", "alignment version")
    d = w.load_audit_inputs(paths)
    seqs = w.read_fasta(paths.option_a_fasta)
    ids = sorted(i for i, row in d["w2_by_pdb"].items() if row["pb_pass"] is True)
    require(
        len(ids) == 573 and len(d["w2_by_pdb"]) == len(d["manifest_by_pdb"]) == 1801,
        "denominators",
    )
    owners, queries, contacts = {}, {}, {}
    for i in ids:
        row = d["w2_by_pdb"][i]
        manifest = [seqs[k] for k in d["manifest_by_pdb"][i]["sequences"]]
        contact = w._extract_contacting_chain_records(row)
        require(manifest and contact, i)
        chains = {w.sequence_sha256(x): x for x in manifest}
        for record in [*w._extract_chain_sequence_records(row), *contact]:
            seq = w._sequence_from_chain_record(record)
            h = w._digest_from_chain_record(record)
            require(seq and h == w.sequence_sha256(seq), i + " chain")
            chains[h] = seq
        queries.update(chains)
        owners[i] = sorted(chains)
        contacts[i] = contact
    require(
        all(owners[i] == d["pdb_to_hashes"][i] for i in d["clean_pdbs"]),
        "W3 sequence drift",
    )
    targets = d["ref_seq_by_hash"]
    require(
        len(targets) == 4775 and set(targets) == set(d["target_hashes"]), "target scope"
    )
    require(
        all(
            v and w.sequence_sha256(v) == k
            for table in (queries, targets)
            for k, v in table.items()
        ),
        "sequence digest",
    )
    meta = dict(
        protocol=SHA,
        aligner=w.SCHEMA_ALIGNER_PARAMS,
        bio=Bio.__version__,
        queries=sorted(queries),
        targets=sorted(targets),
        owners=owners,
        files={p.name: h for p, h in files.items()},
    )
    return d, queries, targets, contacts, meta


def covered(i, p, a, b):
    return p >= 50 and 5 * p >= 4 * max(a, b) and 10 * i >= 3 * p


def measure(aligner, a, b):
    c = aligner.align(a, b)[0].counts()
    return c.identities, c.identities + c.mismatches


def init_worker(queries, targets):
    global Q, T, aligner
    Q, T, aligner = queries, sorted(targets.items()), w.create_global_pairwise_aligner()


def run_row(q):
    a = Q[q]
    n = len(a)
    control = None
    if n >= 50:
        shuffled = list(a)
        random.Random("20261227:" + q).shuffle(shuffled)
        shuffled = "".join(shuffled)
        mutated = "".join(
            x if (j + 1) % 4 else ("A" if x != "A" else "G") for j, x in enumerate(a)
        )
        control = dict(
            self_hit=covered(*measure(aligner, a, a), n, n),
            mutant_hit=covered(*measure(aligner, a, mutated), n, n),
            tested=0,
            hits=0,
        )
    data = []
    for _, b in T:
        m = len(b)
        data.append(measure(aligner, a, b))
        if control is not None and min(n, m) >= 50 and 5 * min(n, m) >= 4 * max(n, m):
            control["tested"] += 1
            control["hits"] += int(covered(*measure(aligner, shuffled, b), n, m))
    path = CACHE / (q + ".row")
    w.write_json_atomic(path, dict(query=q, control=control, data=data))
    return q, w.sha256_file(path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=2, choices=range(1, 7))
    args = parser.parse_args()
    _, queries, targets, _, meta = inputs()
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / "matrix.json"
    if path.exists():
        require(w.read_json(path) == meta, "stale matrix")
    else:
        w.write_json_atomic(path, meta)
    ledger = CACHE / "rows.tsv"
    done = {}
    if ledger.exists():
        for line in ledger.read_text().splitlines():
            k, h = line.split()
            require(
                k in queries
                and k not in done
                and w.sha256_file(CACHE / (k + ".row")) == h,
                "resume",
            )
            done[k] = h
    print(len(queries), len(targets), len(done), flush=True)
    todo = sorted(set(queries) - set(done), key=lambda k: (-len(queries[k]), k))
    with (
        ProcessPoolExecutor(
            args.workers, initializer=init_worker, initargs=(queries, targets)
        ) as pool,
        ledger.open("a", buffering=1) as log,
    ):
        for j, (q, h) in enumerate(pool.map(run_row, todo), 1):
            print(q, h, sep="\t", file=log)
            if j % 25 == 0:
                print(j, len(todo), flush=True)
    w.verify_non_sealing_guard(w.DEFAULT_VAULT_ROOT)


if __name__ == "__main__":
    main()
