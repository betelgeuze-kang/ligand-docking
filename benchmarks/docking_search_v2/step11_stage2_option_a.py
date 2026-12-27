"""Option A: outcome-blind pre-2021 extension of the frozen W1 audit."""

import argparse
from datetime import datetime, timezone
import importlib.util
from pathlib import Path

HERE = Path(__file__).resolve().parent
W1 = HERE / "step11_stage2_protocol_v2_feasibility.py"
EXTRA = (2020, 2019, 2018, 2017, 2016, 2015)


def engine():
    # Run W1 with isolated paths and year tables. Leave the imported baseline intact.
    spec = importlib.util.spec_from_file_location("_option_a_w1", W1)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.PERSIST_ROOT = m.PERSIST_ROOT.parent / "option_a"
    m.ANALYSIS_DIR = m.PERSIST_ROOT / "analysis"
    m.WORK_DIR = m.PERSIST_ROOT / "work"
    m.FASTA_DIR = m.PERSIST_ROOT / "fasta"
    m.REFERENCE_VARIANTS = (SCOPE,)
    m.FETCH_YEARS += EXTRA
    m.YEAR_RANGE = tuple(range(min(EXTRA), 2027))
    m.CALENDAR_YEAR_RANGE = m.YEAR_RANGE[:-1]
    for y in EXTRA:
        m.YEAR_WINDOWS[y] = {
            "from": f"{y}-01-01T00:00:00Z",
            "to": f"{y}-12-31T23:59:59Z",
        }
    return m


def fetch():
    m = engine()
    m.verify_non_sealing_guard(m.VAULT_ROOT, [])
    for y in EXTRA:
        print("fetch", y, flush=True)
        data = m.fetch_year_metadata(y)
        print(y, data["counts"], flush=True)


BASELINE = HERE / "evidence/step11_stage2_w1_protocol_v2_feasibility.json"
OUTPUT = HERE / "evidence/step11_stage2_1_option_a.json"
SCOPE = "strict_current_g4_scope"
RULE = "span_b"
FROZEN_SHA = "ae8a49caf3c2df647e47ba04d605bcbe54fbc0cd72f6bfb0699dd189e405bc01"


def windows():
    return {
        f"{start}_{end}_{label}": tuple(range(start, end + 1))
        for end, label in ((2025, "calendar"), (2026, "snapshot"))
        for start in (2021, *EXTRA)
    }


def load_inputs(m, baseline):
    provenance = baseline["provenance"]
    for key, record in provenance["frozen_caches"].items():
        if m._sha256_file(record["path"]) != record["sha256_before"]:
            raise RuntimeError(f"historical input drift: {key}")
    bundle = m.load_frozen_bundle([])
    sources = {}
    for year in m.FETCH_YEARS:
        dest = m.ANALYSIS_DIR / f"metadata_{year}_protocol_v2.json"
        if year not in EXTRA:
            ref = provenance["fetched_metadata"][str(year)]
            src = Path(ref["persistent_cache_path"])
            if m._sha256_file(src) != ref["persistent_cache_sha256"]:
                raise RuntimeError(f"metadata drift: {year}")
            m._write_bytes_atomic(dest, src.read_bytes())
        meta, raw = m._load_cached_year_raw_metadata(year)
        graph = meta["graphql_provenance"]
        search = meta["search_provenance"]
        if (
            m._sha256_file(graph["manifest_path"]) != graph["manifest_sha256"]
            or m._sha256_file(search["search_manifest_path"])
            != search["search_manifest_sha256"]
            or search["cache_key"]
            != m.build_search_cache_key(m.query_payload_for_year(year))
            or graph["fields_sha256"] != m.sha256_text(m.GRAPHQL_FULL_FIELDS)
            or len(raw) != search["total_count"]
            or len(raw) != search["n_unique_ids"]
        ):
            raise RuntimeError(f"inconsistent metadata provenance: {year}")
        verified = m._search_manifest_valid(
            Path(search["search_manifest_path"]).parent, m.query_payload_for_year(year)
        )
        if not verified or set(verified["ids"]) != set(raw):
            raise RuntimeError(f"search/GraphQL membership mismatch: {year}")
        window = m.YEAR_WINDOWS[year]
        passing = {}
        for pid, entry in raw.items():
            if entry["rcsb_id"].upper() != pid.upper():
                raise RuntimeError(f"GraphQL ID mismatch: {pid}")
            m.extract_release_year_strict(
                entry["rcsb_accession_info"]["initial_release_date"],
                allowed_years=(year,),
            )
            if year in EXTRA:
                pre = m.prefilter_entry_for_window(
                    pid, entry, window["from"], window["to"]
                )
                if pre["has_passing_ligand"]:
                    passing[pid] = {
                        "pdb_id": pid,
                        "year": year,
                        "initial_release_date": pre["initial_release_date"],
                        "resolution": pre["resolution"],
                        "r_free": pre["r_free"],
                        "chosen_ligand": pre["chosen_ligand"],
                        "passing_ligand_count": len(pre["passing_ligands"]),
                        "polymer_sequences": m.extract_polymer_sequences_from_graphql_entry(
                            entry
                        ),
                    }
        if year in EXTRA and [passing[k] for k in sorted(passing)] != meta["entries"]:
            raise RuntimeError(f"prefilter drift vs GraphQL: {year}")
        sources[year] = {
            "raw": len(raw),
            "missing_fields": meta["counts"]["missing_required_metadata_field_entries"],
            "query_sha256": search["binding_query_sha256"],
            "graphql_manifest_sha256": graph["manifest_sha256"],
            "metadata_sha256": m._sha256_file(dest),
        }
    candidates = m.build_candidate_universe(bundle)
    years = {}
    for year, entries in candidates.items():
        for entry in entries:
            key = entry["pdb_id"].strip().upper()
            if not key or key in years:
                raise RuntimeError(f"duplicate or absent PDB ID: {key}")
            years[key] = year
            if entry["initial_release_date"] > "2026-12-23T00:00:00Z":
                raise RuntimeError("release after snapshot")
    return bundle, candidates, sources


def distribution(m, sizes, p, rho):
    probs = [m.cluster_survival_prob_betabinomial(n, p, rho) for n in sizes]
    stats = m.exact_poisson_binomial_summary(probs)
    for threshold in m.TAIL_THRESHOLDS:
        key = f"prob_ge_{threshold}"
        if not -1e-12 <= stats[key] <= 1 + 1e-12:
            raise ArithmeticError("invalid Poisson-binomial tail")
        stats[key] = max(0.0, min(1.0, stats[key]))
    return {
        k: stats[k]
        for k in ("expected_k", "pi_95", "prob_ge_100", "prob_ge_120", "prob_ge_150")
    }


def historical_pairs(groups, audited, passed):
    """Pair-weighted binary correlation on selected historical entries only."""
    counts = []
    for group in groups:
        members = set(group["members"]) & audited
        if members:
            counts.append((len(members), len(members & passed)))
    pairs = sum(n * (n - 1) for n, k in counts)
    if not pairs:
        raise ValueError("no within-cluster pairs")
    p = sum(k * (n - 1) for n, k in counts) / pairs
    if not 0 < p < 1:
        raise ValueError("no outcome variation")
    joint = sum(k * (k - 1) for n, k in counts) / pairs
    return {
        "entries": sum(n for n, k in counts),
        "passed": sum(k for n, k in counts),
        "groups": len(counts),
        "groups_with_pass": sum(k > 0 for n, k in counts),
        "multi_entry_groups": sum(n > 1 for n, k in counts),
        "unordered_pairs": pairs // 2,
        "pair_endpoint_pass_rate": p,
        "pair_weighted_rho": (joint - p * p) / (p * (1 - p)),
    }


def analyze(m, baseline, bundle, candidates, actions):
    refs = m.build_reference_variants(bundle)
    assets = m.prepare_sequence_assets(candidates, bundle)
    print("MMseqs2", assets["unique_sequence_count"], flush=True)
    searches = m.run_protocol_sequence_searches(assets, action_log=actions)
    rejected = m.process_reference_sequence_hits(searches["reference_search"], refs)
    edges = m.process_self_sequence_hits(searches["self_search"])["edges_by_rule"]
    print("ligand screening", flush=True)
    ligand = m.screen_ligands_against_reference_variants(
        candidates, refs, action_log=actions
    )
    screen = ligand["summary"][SCOPE]
    if screen["reference_fingerprints"] != screen["reference_ligand_smiles"]:
        raise RuntimeError("incomplete reference fingerprints")
    if any(x["max_tanimoto"] < 0 for x in ligand["screen"][SCOPE].values()):
        raise RuntimeError("incomplete fingerprint coverage")
    pipeline = m.compute_funnel_and_survivors(
        candidates,
        refs,
        ligand["screen"],
        rejected["rejected_sids"],
        assets["entry_sids"],
    )
    survivors = pipeline["survivors"][SCOPE]
    params = baseline["empirical_attrition_and_projection_model"]["scenarios"][SCOPE][
        RULE
    ]
    clustering = {}
    for rule in m.RULE_ORDER:
        clustering[rule] = m.cumulative_window_clusters(
            survivors[rule], edges, windows=windows(), rules=(rule,)
        )
    history = m.cumulative_window_clusters(
        survivors[RULE], edges, windows={"history": (2025, 2026)}, rules=(RULE,)
    )["history"]["per_rule"][RULE]
    passed = bundle["data"]["part_b_unified_analysis"]["leakage_analysis"][SCOPE][
        "modes"
    ]["span_sensitivity_B_118"]["clean_pdb_ids"]
    pair_result = historical_pairs(
        history["components"], set(bundle["sets"]["selected_2800_ids"]), set(passed)
    )
    out = {}
    for name, years in windows().items():
        stats = clustering[RULE][name]["per_rule"][RULE]
        groups = stats["components"]
        members = [pid for g in groups for pid in g["members"]]
        expected = {e["pdb_id"] for e in survivors[RULE] if e["year"] in years}
        if set(members) != expected or len(members) != len(expected):
            raise RuntimeError(f"window partition mismatch: {name}")
        sizes = [g["size"] for g in groups]
        if years[0] == 2021:
            old = baseline["window_results"][name]["per_variant"][SCOPE]["per_rule"][
                RULE
            ]["clusters"]
            if stats["cluster_size_histogram"] != old["cluster_size_histogram"]:
                raise RuntimeError(f"baseline cluster drift: {name}")
        out[name] = {
            "years": list(years),
            "entries": len(members),
            "clusters": len(groups),
            "component_sha256": m.sha256_text(m.canonical_json_text(groups)),
            "size_histogram": stats["cluster_size_histogram"],
            "cluster_counts_by_rule": {
                rule: results[name]["per_rule"][rule]["n_clusters"]
                for rule, results in clustering.items()
            },
            "scenarios": {
                scenario: {
                    str(rho): distribution(m, sizes, rates["p_entry"], rho)
                    for rho in m.RHOS
                }
                for scenario, rates in params.items()
            },
        }
        rho = pair_result["pair_weighted_rho"]
        if 0 <= rho <= 1:
            sensitivities = {
                key: distribution(m, sizes, rates["p_entry"], rho)
                for key, rates in params.items()
            }
            out[name]["historical_rho_by_scenario"] = sensitivities
            out[name]["historical_rho_sensitivity"] = sensitivities["empirical_median"]
        else:
            raise RuntimeError("historical correlation outside beta-binomial domain")
    return {
        "windows": out,
        "reference_screen": screen,
        "entry_year_rules": "RCSB initial_release_date, ending 2025-12-31 or 2026-12-23",
        "cluster_unit": "sequence-connected entry components before binding-chain and structural audit",
        "projection_assumptions": "shared W1 entry rates, independent components, exchangeable entries within each component",
        "historical_rho_use": "sensitivity only; 2025+ selected-2800 overlap with historical Span B pass list",
        "historical_selected_2800_intersection": pair_result,
        "annual_funnel": pipeline["funnel"][SCOPE]["per_year"],
        "rates": params,
        "searches": {
            k: {
                key: v[key]
                for key in (
                    "mmseqs_release",
                    "mmseqs_binary_sha256",
                    "query_fasta_sha256",
                    "target_fasta_sha256",
                    "params",
                    "threads",
                    "rows",
                    "output_sha256",
                )
            }
            for k, v in searches.items()
        },
    }


def markdown(report):
    longest = report["windows"]["2015_2026_snapshot"]
    observed = longest["historical_rho_by_scenario"]
    central = observed["empirical_median"]
    lines = [
        "# Step 11 Stage 2.1 · Option A 시간 창 확장 감사",
        "",
        "이 감사는 미승인 타당성 분석이다. 기존 계약과 평가 기준을 유지했다. "
        "G4·G6는 BLOCKED이며 봉인 및 재학습은 승인되지 않았다.",
        "",
        f"**2015~2026년 창을 후속 구조 감사 후보로 권고한다.** "
        f"사전필터와 중복 검사를 통과한 {longest['entries']:,}건은 "
        f"Span B 기준 {longest['clusters']}개 군집이다. 과거 상관계수와 중앙 통과율을 적용한 "
        f"기대 수율은 {central['expected_k']:.1f}개이고, 목표 150개 이상일 확률은 "
        f"{central['prob_ge_150']:.1%}다. 동일 상관계수에서 보수 통과율을 적용하면 "
        f"{observed['conservative']['prob_ge_150']:.1%}로 낮아진다. "
        "이 기간은 기존 계약의 허용 범위 밖이므로 채택에는 개정과 승인이 필요하다.",
        "",
        "## 연도별 선별 결과",
        "",
        "RCSB 공개일 기준. 누락 필드 건수는 원본에 포함되며 별도로 더하지 않는다.",
        "",
        "| 연도 | 검색 결과 | 필수 필드 누락 | 사전필터 통과 | 리간드 검사 후 | Span B 통과 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for y in EXTRA:
        source = report["sources"][str(y)]
        f = report["annual_funnel"][str(y)]
        lines.append(
            f"| {y} | {source['raw']:,} | {source['missing_fields']} | "
            f"{f['prefilter_passing_entries']:,} | {f['post_ligand_filter_entries']} | "
            f"{f['per_rule'][RULE]['novel_prefilter_passing_entries']} |"
        )
    for end, label in ((2026, "snapshot"), (2025, "calendar")):
        scope_note = (
            "2026년 창은 12월 23일 공개분까지 포함한다. "
            if end == 2026
            else "달력 기준 2025년 말까지이며 2026년 구조는 제외한다. "
        )
        lines += [
            "",
            f"## {end}년까지 누적 결과",
            "",
            f"{scope_note}군집 증감은 직전 시작 연도 대비 순증분이다. "
            "새 구조가 기존 군집을 연결할 수 있어 연도별 개수를 단순 합산하지 않았다.",
            "",
            "| 시작 연도 | 엔트리 | 군집 | 증감 | ρ=0 기대값 [95% 예측구간] | P(≥150) | ρ=0.5 기대값 | P(≥100) | P(≥150) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        prev = None
        for y in (2021, *EXTRA):
            row = report["windows"][f"{y}_{end}_{label}"]
            med = row["scenarios"]["empirical_median"]
            a, b = med["0.0"], med["0.5"]
            delta = "—" if prev is None else f"{row['clusters'] - prev:+}"
            prev = row["clusters"]
            lines.append(
                f"| {y} | {row['entries']:,} | {prev} | {delta} | "
                f"{a['expected_k']:.2f} {a['pi_95']} | {a['prob_ge_150'] * 100:.4g}% | "
                f"{b['expected_k']:.2f} | {b['prob_ge_100'] * 100:.4g}% | "
                f"{b['prob_ge_150'] * 100:.4g}% |"
            )
    h = report["historical_selected_2800_intersection"]
    lines += [
        "",
        "## 과거 군집 내 상관계수를 적용한 민감도",
        "",
        f"기존 선별군의 쌍 가중 상관계수 {h['pair_weighted_rho']:.3f}와 W1 중앙 통과율을 적용한 결과다. "
        "확장 기간에서 직접 관측한 통과율은 아직 없다.",
        "",
        "| 시작 연도 | 2025년까지 기대값 | P(≥150) | 2026년까지 기대값 [95% 예측구간] | P(≥150) |",
        "|---|---:|---:|---:|---:|",
    ]
    for y in (2021, *EXTRA):
        a = report["windows"][f"{y}_2025_calendar"]["historical_rho_sensitivity"]
        b = report["windows"][f"{y}_2026_snapshot"]["historical_rho_sensitivity"]
        lines.append(
            f"| {y} | {a['expected_k']:.2f} | {a['prob_ge_150'] * 100:.4g}% | "
            f"{b['expected_k']:.2f} {b['pi_95']} | {b['prob_ge_150'] * 100:.4g}% |"
        )

    lines += [
        "",
        "## 해석과 한계",
        "",
        "기존 strict_current_g4_scope와 Span B 규칙을 적용했다. "
        "메타데이터와 서열로 구성한 군집이며 결합 체인 귀속, 결정 구조, PoseBusters와 3D 누수 검사를 "
        "통과한 최종 표본 수는 미측정이다. 신규 mmCIF 다운로드, 도킹, 학습은 수행하지 않았다.",
        "",
        f"2015~2026년 창에서 국소 일치만으로도 제외하는 민감도 분석은 "
        f"{longest['cluster_counts_by_rule']['local_strict']}개 군집을 남긴다. "
        "JSON의 span_a는 W1 코드에서 양쪽 중 한쪽의 서열 피복률이 80% 이상인 경우를 검사한다. "
        "프로토콜 §5.2의 결정 구조 기반 민감도 검사나 독립 전역 정렬은 수행하지 않았다.",
        "",
        "표는 W1 중앙 시나리오의 엔트리 통과율 0.221367을 모든 연도에 적용한다. "
        "클러스터 내부는 베타-이항 모형, 클러스터 사이는 독립으로 가정한다. "
        "예측구간은 모수 추정 오차와 연도별 분포 변화를 포함하지 않는다. "
        "JSON은 보수·중앙·낙관 시나리오와 5개 상관계수의 확률을 보존한다.",
        "",
        f"기존 2025~2026년 선별 2,800건 중 메타데이터 통과 {h['entries']}건과 "
        f"기존 Span B 감사 통과 목록의 교집합은 {h['passed']}건이다. "
        f"2건 이상인 {h['multi_entry_groups']}개 군집의 {h['unordered_pairs']}개 쌍에서 "
        f"통과 목록 포함 여부의 쌍 가중 상관계수는 {h['pair_weighted_rho']:.3f}이다. "
        "큰 군집과 과거 선별 방식의 영향이 있어 확장 연도에 대한 추정치로 확정하지 않았다.",
        "",
        "이전 연도를 포함하면 공개 시점 기준의 신규성은 낮아질 수 있다. "
        "동결 시점 이후 신규 공개 구조에 대한 전향적 성능을 입증하지 않는다.",
        "",
        "## 재현",
        "",
        "기존 W1 캐시와 고정 MMseqs2 실행 파일이 있는 환경에서 "
        "`python3 -B benchmarks/docking_search_v2/step11_stage2_option_a.py`를 실행한다. "
        "신규 연도의 로컬 메타데이터가 없을 때만 `--fetch`로 RCSB에서 수집한다. "
        "검색 기본 설정과 입력 해시는 동명 JSON에 기록했다.",
    ]
    return "\n".join(lines) + "\n"


def run():
    m = engine()
    actions = []
    m.verify_non_sealing_guard(m.VAULT_ROOT, actions)
    if m._sha256_file(BASELINE) != FROZEN_SHA:
        raise RuntimeError("Stage 2.0 W1 evidence changed")
    baseline = m._read_json(BASELINE)
    bundle, candidates, sources = load_inputs(m, baseline)
    result = analyze(m, baseline, bundle, candidates, actions)
    for k, rec in baseline["provenance"]["frozen_caches"].items():
        if m._sha256_file(rec["path"]) != rec["sha256_before"]:
            raise RuntimeError(f"historical input drift during audit: {k}")
    report = {
        "schema": "step11.option_a.feasibility/1",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "status": "FEASIBILITY_ONLY_PENDING_OWNER_POLICY",
        "reference_scope": SCOPE,
        "rule": RULE,
        "baseline_sha256": FROZEN_SHA,
        "w1_source_sha256": m._sha256_file(W1),
        "source_sha256": m._sha256_file(Path(__file__)),
        "sources": {str(k): v for k, v in sources.items()},
        "mmcif_downloads": 0,
        "stage2_training_authorized": False,
        "guard": m.verify_non_sealing_guard(m.VAULT_ROOT, actions),
        **result,
    }
    text = markdown(report)
    m._write_json_atomic(OUTPUT, report)
    OUTPUT.with_suffix(".md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fetch", action="store_true", help="Allow RCSB metadata requests"
    )
    if parser.parse_args().fetch:
        fetch()
    run()
