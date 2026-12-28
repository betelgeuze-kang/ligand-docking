"""Stage 2.4. Read frozen W2/W3 data and score v2.2 without modifying historical receipts."""

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import step11_stage2_4_full_audit as audit
from step11_stage2_4_full_audit import CACHE, EVIDENCE, covered, require, w

SEARCH_HASHES = {
    "span": "fa0c8c0d2ebd4e32aee398afa3b641a46f71adfca7638c4b8071e9b264083f93",
    "short": "92c466b283b60140a19d7b5af25cf6539810986b55659ddb6680d65b8ce26031",
}
OLD = "full_chain_global_pairwise_strict_current_g4_scope"
VARIANTS = ("legacy", "primary", "before_external", "wider_domain")


def local_flags(queries, targets):
    flags = defaultdict(set)
    files = w.DEFAULT_W3_SEARCH_DIR.parent / "sequences"
    for name, table, prefix, sha in [
        (
            "global_candidate_query",
            queries,
            "cs_",
            "f89b2c332f491d3bce4fd20b46492c40162c024c389d73eb1758663613a1620e",
        ),
        (
            "global_candidate_plus_reference_target",
            targets,
            "seq_",
            "78dd86a55b99b354d18d21dde8f3593e8f056b35a4ee643bf5637687f96338a6",
        ),
    ]:
        path = files / (name + ".fasta")
        require(w.sha256_file(path) == sha, name)
        fasta = w.read_fasta(path)
        require(
            all(fasta[prefix + k] == v for k, v in table.items()), name + " coverage"
        )
    for mode, sha in SEARCH_HASHES.items():
        path = w.DEFAULT_W3_SEARCH_DIR / f"global_{mode}_search.tsv"
        require(w.sha256_file(path) == sha, mode)
        for line in path.read_text().splitlines():
            q, t, fident, n, ql, tl, *_ = line.split()
            q, t = q.removeprefix("cs_"), t.removeprefix("seq_")
            if q not in queries or t not in targets:
                continue
            require(
                int(ql) == len(queries[q]) and int(tl) == len(targets[t]),
                "local length",
            )
            if int(n) >= 50:
                if float(fident) >= 0.50:
                    flags[q].add("domain50")
                if mode == "span" and float(fident) >= 0.30:
                    flags[q].add("domain30")
    return flags


def read_matrix(queries, targets, meta, flags):
    require(w.read_json(CACHE / "matrix.json") == meta, "matrix binding")
    rows = [s.split() for s in (CACHE / "rows.tsv").read_text().splitlines()]
    require(len(rows) == len(queries) and set(dict(rows)) == set(queries), "rows")
    controls = Counter()
    counts = Counter()
    per_query = {}
    for q, sha in sorted(rows):
        path = CACHE / (q + ".row")
        require(w.sha256_file(path) == sha, "matrix digest")
        row = w.read_json(path)
        require(row["query"] == q and len(row["data"]) == len(targets), "matrix shape")
        a = queries[q]
        n = len(a)
        c = row["control"]
        hits = Counter()
        if n < 50:
            flags[q].add("short_hold")
            require(c is None, "short control")
        else:
            require(
                c["tested"]
                == sum(
                    5 * min(n, len(b)) >= 4 * max(n, len(b)) and len(b) >= 50
                    for b in targets.values()
                ),
                "null denominator",
            )
            require(
                0 <= c["hits"] <= c["tested"]
                and type(c["self_hit"]) is type(c["mutant_hit"]) is bool,
                "control",
            )
            controls.update(
                dict(
                    queries=1,
                    self_hits=int(c["self_hit"]),
                    mutant_hits=int(c["mutant_hit"]),
                    null_pairs=c["tested"],
                    null_hits=c["hits"],
                    null_positive_queries=int(c["hits"] > 0),
                )
            )
        for t, (i, p) in zip(meta["targets"], row["data"], strict=True):
            b = targets[t]
            m = len(b)
            require(
                type(i) is type(p) is int and 0 <= i <= p <= min(n, m), "pair counts"
            )
            if 10 * i >= 3 * min(n, m):
                hits["legacy"] += 1
            if covered(i, p, n, m):
                hits["paired"] += 1
            if q == t:
                hits["duplicate"] += 1
            if m < 50 and b in a:
                hits["short_match" if m >= 15 else "micro_report"] += 1
        counts.update(hits)
        per_query[q] = hits
        flags[q].update(hits)
    return controls, counts, per_query


def dispositions(why):
    common = why - {
        "legacy",
        "paired",
        "short_match",
        "short_hold",
        "duplicate",
        "domain50",
        "domain30",
        "micro_report",
        "external",
    }
    primary = why - {"legacy", "domain30", "micro_report"}
    return {
        "legacy": not common and "legacy" not in why,
        "primary": not primary,
        "before_external": not (primary - {"external"}),
        "wider_domain": not primary and "domain30" not in why,
    }


def control_pass(c):
    return (
        0 < c["queries"] == c["self_hits"] == c["mutant_hits"]
        and 20 * c["null_positive_queries"] <= c["queries"]
    )


def rebuild(name, ids, d, contacts, queries):
    binary, sha = w._resolve_mmseqs_binary()
    require(sha == w.MMSEQS_BINARY_SHA256_EXPECTED, "mmseqs")
    r = w.recompute_binding_chain_clusters(
        sorted(ids),
        contacts,
        d["manifest_by_pdb"],
        queries,
        d["target_hashes"],
        d["ref_seq_by_hash"],
        CACHE / "graphs" / name,
        binary=binary,
        binary_sha=sha,
    )
    members = {}
    for rep in r["representatives"]:
        require(rep["pdb_id"] in rep["cluster_member_pdb_ids"], "representative")
        for pid in rep["cluster_member_pdb_ids"]:
            require(pid not in members, "duplicate member")
            members[pid] = rep["pdb_id"]
    unknown = set(r["final_unknown_pdb_ids"])
    linked = set(r["reference_linked_excluded_pdb_ids"])
    require(
        set(members) | unknown | linked == ids
        and len(members) + len(unknown) + len(linked) == len(ids),
        "graph partition",
    )
    require(
        r["K_realized"]
        == len(set(members.values()))
        == len(set(r["final_cluster_ids"]))
        == len(r["representatives"]),
        "K",
    )
    w.write_json_atomic(CACHE / (name + ".json"), r)
    return dict(
        surviving=len(ids),
        assigned=len(members),
        unknown=len(unknown),
        reference_linked=len(linked),
        K=r["K_realized"],
    ), {
        i: members.get(i, "UNKNOWN" if i in unknown else "REFERENCE_LINKED")
        for i in ids
    }


def main():
    d, queries, targets, contacts, meta = audit.inputs()
    require(
        len(queries) == 307
        and set(meta["owners"]) == set(d["w3"]["w2_funnel"]["pb_pass_pdb_ids"]),
        "PB membership",
    )
    flags = local_flags(queries, targets)
    controls, counts, hits = read_matrix(queries, targets, meta, flags)
    owners = meta["owners"]
    ids = set(owners)
    funnel = d["w3"]["eligibility_funnel"]
    channels = {
        k: set(v) for k, v in funnel["governing_channel_rejected_pdb_ids"].items()
    }
    require(
        {k: len(v) for k, v in channels.items()}
        == funnel["governing_channel_rejected_counts"],
        "historical counts",
    )
    require(
        ids - set.union(*channels.values()) == set(d["clean_pdbs"]),
        "historical partition",
    )
    prior = channels.pop(OLD)
    ext = set(
        funnel["combined_protected_self_overlap_diagnostic"][
            "span_b_external_non1801_pdb_ids"
        ]
    )
    require(
        len(ext) == 87 and ext <= ids and len(prior) == 225, "external or global drift"
    )
    channels["external"] = ext
    reasons = {
        i: {k for k, v in channels.items() if i in v}.union(*(flags[q] for q in qs))
        for i, qs in owners.items()
    }
    require(all("legacy" in reasons[i] for i in prior), "lost legacy rejection")
    with (EVIDENCE / "strict_277.tsv").open() as f:
        old = {
            r["pdb_id"]: int(r["all_hit_pairs"])
            for r in csv.DictReader(f, delimiter="\t")
        }
    require(
        set(old) == set(d["clean_pdbs"])
        and all(sum(hits[q]["legacy"] for q in owners[i]) == v for i, v in old.items()),
        "277 replay",
    )
    require(
        sum(hits[q]["legacy"] for q in d["clean_hashes"]) == 20032, "prior hit count"
    )
    graphs = {}
    reps = {}
    for name in VARIANTS:
        keep = {i for i in ids if dispositions(reasons[i])[name]}
        graphs[name], reps[name] = rebuild(name, keep, d, contacts, queries)
    with (EVIDENCE / "all_573.tsv").open("w") as f:
        print(
            "pdb_id",
            "polymer_count",
            "legacy_hit_pairs",
            "paired_hit_pairs",
            "all_flags",
            *VARIANTS,
            sep="\t",
            file=f,
        )
        for i in sorted(ids):
            print(
                i,
                len(owners[i]),
                *(sum(hits[q][k] for q in owners[i]) for k in ("legacy", "paired")),
                ",".join(sorted(reasons[i])) or "-",
                *(reps[name].get(i, "EXCLUDED") for name in VARIANTS),
                sep="\t",
                file=f,
            )
    with (EVIDENCE / "controls.tsv").open("w") as stream:
        print(
            "query_sha256",
            "length",
            "self",
            "mutant",
            "null_tested",
            "null_hits",
            "legacy",
            "paired",
            "row_sha256",
            sep="\t",
            file=stream,
        )
        for line in sorted((CACHE / "rows.tsv").read_text().splitlines()):
            q, sha = line.split()
            c = w.read_json(CACHE / (q + ".row"))["control"]
            vals = (
                [int(c[k]) for k in ("self_hit", "mutant_hit", "tested", "hits")]
                if c
                else ["NA"] * 4
            )
            print(
                q,
                len(queries[q]),
                *vals,
                hits[q]["legacy"],
                hits[q]["paired"],
                sha,
                sep="\t",
                file=stream,
            )
    result = dict(
        scope="research_only_replay_2294ec02f",
        qualification="BLOCKED",
        lock1_sealing_allowed=False,
        training_authorized=False,
        control_ledger_sha256=w.sha256_file(EVIDENCE / "controls.tsv"),
        protocol_sha256=audit.SHA,
        guard=w.verify_non_sealing_guard(w.DEFAULT_VAULT_ROOT),
        controls=controls,
        control_pass=control_pass(controls),
        structures=len(ids),
        queries=len(queries),
        references=len(targets),
        pairs=len(queries) * len(targets),
        pair_counts=counts,
        flag_counts=Counter(k for ks in reasons.values() for k in ks),
        graphs=graphs,
        matrix_sha256=w.sha256_file(CACHE / "matrix.json"),
        rows_sha256=w.sha256_file(CACHE / "rows.tsv"),
        script_sha256=w.sha256_file(Path(__file__)),
        matrix_script_sha256=w.sha256_file(Path(audit.__file__)),
        search_sha256=SEARCH_HASHES,
        ledger_sha256=w.sha256_file(EVIDENCE / "all_573.tsv"),
    )
    w.write_json_atomic(CACHE / "summary.json", result)
    # A portable machine-readable appendix. Historical JSON inventories are frozen.
    portable = {k: v for k, v in result.items() if k != "guard"}
    portable["guards"] = {
        k: result["guard"][k]
        for k in (
            "G4_STATUS",
            "G6_STATUS",
            "locked_v1_exists",
            "vault_sealed",
            "claim_flags",
        )
    }
    w.write_text_atomic(
        EVIDENCE / "receipt.md",
        "# Stage 2.4 research replay · protocol 2.2\n\n```json\n"
        + json.dumps(portable, indent=2, sort_keys=True)
        + "\n```\n",
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
