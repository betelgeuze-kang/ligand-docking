"""Portable Stage 2.4 checks. No molecular execution or access to the private vault."""

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
B = ROOT / "benchmarks/docking_search_v2"
sys.path.insert(0, str(B))
try:
    import step11_stage2_4_full_audit as audit
    import step11_stage2_4_report as report
finally:
    sys.path.pop(0)
E = audit.EVIDENCE


def read(name):
    with (E / name).open() as f:
        return list(csv.DictReader(f, delimiter="\t"))


def receipt():
    return json.loads(
        (E / "receipt.md").read_text().split("```json\n")[1].split("\n```")[0]
    )


@pytest.mark.parametrize(
    "pair,expected",
    [
        ((15, 50, 50, 50), True),
        ((14, 50, 50, 50), False),
        ((45, 49, 49, 49), False),
        ((24, 80, 100, 100), True),
        ((24, 79, 100, 100), False),
        ((24, 80, 100, 101), False),
        ((4, 10, 10, 1000), False),
    ],
)
def test_paired_boundaries(pair, expected):
    assert audit.covered(*pair) is expected


def test_diagnostic_separation():
    assert report.dispositions({"legacy", "micro_report"}) == dict(
        legacy=False, primary=True, before_external=True, wider_domain=True
    )
    for flag in ("short_match", "short_hold", "duplicate", "domain50", "paired"):
        assert not report.dispositions({flag})["primary"]
    assert report.dispositions({"external"})["before_external"]
    assert not report.dispositions({"external"})["primary"]
    assert not report.dispositions({"domain30"})["wider_domain"]
    assert not any(report.dispositions({"unknown"}).values())


def test_method_holds():
    counts = dict(queries=20, self_hits=20, mutant_hits=20, null_positive_queries=1)
    assert report.control_pass(counts)
    assert not report.control_pass(dict(counts, null_positive_queries=2))
    assert not report.control_pass(dict(counts, mutant_hits=19))


@pytest.mark.parametrize(
    "issue", ["missing", "duplicate", "tamper", "invalid", "short_row"]
)
def test_incomplete_matrix_fails_closed(tmp_path, monkeypatch, issue):
    monkeypatch.setattr(report, "CACHE", tmp_path)
    meta = {"targets": ["t"]}
    (tmp_path / "matrix.json").write_text(json.dumps(meta))
    path = tmp_path / "q.row"
    path.write_text(
        json.dumps(
            {
                "query": "q",
                "control": None,
                "data": []
                if issue == "short_row"
                else [[3 if issue == "invalid" else 1, 2]],
            }
        )
    )
    ledger = "q " + audit.w.sha256_file(path) + "\n"
    (tmp_path / "rows.tsv").write_text(
        ledger * {"missing": 0, "duplicate": 2}.get(issue, 1)
    )
    if issue == "tamper":
        path.write_text("{}")
    with pytest.raises(ValueError):
        report.read_matrix({"q": "AA"}, {"t": "AA"}, meta, {"q": set()})


def test_fixed_provenance_and_denominators():
    r = receipt()
    for key, path in [
        ("matrix_script_sha256", Path(audit.__file__)),
        ("script_sha256", Path(report.__file__)),
        ("protocol_sha256", audit.PROTOCOL),
        ("control_ledger_sha256", E / "controls.tsv"),
        ("ledger_sha256", E / "all_573.tsv"),
    ]:
        assert r[key] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert r["protocol_sha256"] == audit.SHA
    assert r["qualification"] == "BLOCKED"
    assert r["training_authorized"] is r["lock1_sealing_allowed"] is False
    assert r["guards"]["G4_STATUS"] == r["guards"]["G6_STATUS"] == "BLOCKED"
    assert not any(r["guards"]["claim_flags"].values())
    assert r["guards"]["locked_v1_exists"] is r["guards"]["vault_sealed"] is False
    assert r["pairs"] == r["queries"] * r["references"] == 307 * 4775
    assert r["structures"] == 573
    controls = read("controls.tsv")
    assert len(controls) == len({c["query_sha256"] for c in controls}) == 307
    eligible = [c for c in controls if int(c["length"]) >= 50]
    assert len(eligible) == 273
    assert r["controls"] == dict(
        queries=len(eligible),
        self_hits=sum(int(c["self"]) for c in eligible),
        mutant_hits=sum(int(c["mutant"]) for c in eligible),
        null_pairs=sum(int(c["null_tested"]) for c in eligible),
        null_hits=sum(int(c["null_hits"]) for c in eligible),
        null_positive_queries=sum(int(c["null_hits"]) > 0 for c in eligible),
    )
    assert report.control_pass(r["controls"]) == r["control_pass"]
    for k in ["legacy", "paired"]:
        assert sum(int(c[k]) for c in controls) == r["pair_counts"].get(k, 0)


def test_ledger_reconstructs_every_decision():
    r = receipt()
    w3 = json.loads(audit.w.DEFAULT_W3_EVIDENCE_PATH.read_text())
    rows = read("all_573.tsv")
    ids = {row["pdb_id"] for row in rows}
    assert len(ids) == len(rows) == 573
    assert ids == set(w3["w2_funnel"]["pb_pass_pdb_ids"])
    old = read("strict_277.tsv")
    assert (
        hashlib.sha256((E / "strict_277.tsv").read_bytes()).hexdigest()
        == "68378ef59cebe74c8d942c31426181c9bade5bf98926dfb0202cef298b98399c"
    )
    assert len(old) == 277 and all(int(i["survives"]) == 0 for i in old)
    assert {i["pdb_id"] for i in old} == set(
        w3["eligibility_funnel"]["clean_eligible_pdb_ids"]
    )
    assert all(
        int(i["all_hit_pairs"])
        == next(
            int(row["legacy_hit_pairs"]) for row in rows if row["pdb_id"] == i["pdb_id"]
        )
        for i in old
    )
    flags = {i["pdb_id"]: set(i["all_flags"].split(",")) - {"-"} for i in rows}
    assert Counter(k for group in flags.values() for k in group) == r["flag_counts"]
    for key, pdbs in w3["eligibility_funnel"][
        "governing_channel_rejected_pdb_ids"
    ].items():
        if key != report.OLD:
            assert set(pdbs) == {i for i in ids if key in flags[i]}
    for name in report.VARIANTS:
        members = {i["pdb_id"]: i[name] for i in rows if i[name] != "EXCLUDED"}
        assert set(members) == {i for i in ids if report.dispositions(flags[i])[name]}
        reps = set(members.values()) - {"UNKNOWN", "REFERENCE_LINKED"}
        assert all(members[rep] == rep for rep in reps)
        assert r["graphs"][name] == dict(
            surviving=len(members),
            K=len(reps),
            assigned=sum(v in reps for v in members.values()),
            unknown=list(members.values()).count("UNKNOWN"),
            reference_linked=list(members.values()).count("REFERENCE_LINKED"),
        )


def test_local_dense_matrix_replay(monkeypatch, tmp_path):
    """Audit frozen rows when mounted. The portable receipts remain mandatory."""
    here = audit.CACHE
    if not (here / "matrix.json").exists():
        pytest.skip("private Stage 2.4 matrix not mounted")
    from Bio import Align
    import random
    from tests.unit._vault_test_fixtures import make_isolated_pre_sealing_vault

    monkeypatch.setattr(audit.w, "DEFAULT_VAULT_ROOT", make_isolated_pre_sealing_vault(tmp_path))
    d, q, t, _, m = audit.inputs()
    r = receipt()
    assert json.loads((here / "matrix.json").read_text()) == m
    assert audit.w.sha256_file(here / "rows.tsv") == r["rows_sha256"]
    assert audit.w.sha256_file(here / "matrix.json") == r["matrix_sha256"]
    old = audit.w.DEFAULT_CACHE_ROOT / "full_20261227_tLWULLg4"
    assert (old / "metadata.json").exists()
    assert json.loads((old / "metadata.json").read_text())["T"] == m["targets"]
    rng = random.Random(2294)
    aligner = Align.PairwiseAligner()
    aligner.mode = "global"
    aligner.match_score = 2
    aligner.mismatch_score = -1
    aligner.open_gap_score = -10
    aligner.extend_gap_score = -0.5
    controls = {c["query_sha256"]: c["row_sha256"] for c in read("controls.tsv")}
    exact = 0
    checked = 0
    aggregates = Counter()
    for h in sorted(q):
        path = here / (h + ".row")
        assert audit.w.sha256_file(path) == controls[h]
        data = json.loads(path.read_text())["data"]
        n = len(q[h])
        assert len(data) == 4775
        if h in d["clean_hashes"]:
            assert [
                i / min(n, len(t[k]))
                for (i, _), k in zip(data, m["targets"], strict=True)
            ] == json.loads((old / (h + ".row")).read_text())
            exact += len(data)
        for j in rng.sample(range(len(data)), 2):
            b = t[m["targets"][j]]
            u, v = list(aligner.align(q[h], b)[0])
            columns = [(x, y) for x, y in zip(u, v, strict=True) if "-" not in (x, y)]
            assert data[j] == [sum(x == y for x, y in columns), len(columns)]
            checked += 1
        for (i, p), k in zip(data, m["targets"], strict=True):
            length = len(t[k])
            if i / min(n, length) >= 0.30:
                aggregates["legacy"] += 1
            if p >= 50 and p / n >= 0.8 and p / length >= 0.8 and i / p >= 0.30:
                aggregates["paired"] += 1
    assert checked == 614 and exact == 639850
    for k in ("paired", "legacy"):
        assert r["pair_counts"].get(k, 0) == aggregates[k]
