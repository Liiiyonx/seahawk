#!/usr/bin/env python3
"""Machine-verify every headline number in both paper drafts against artifacts.

Sources of truth (post id-collision fix, 2026-10-26):
  artifacts/knowledge-retrieval-eval/{significance.json, bm25_ablation.json,
  eval_306_snapshot.json, routing_eval.json, benchmark.json}
  artifacts/ontology-evidence-audit/latest.json
  docs/competitions/public-floatwaste-benchmark.md (OCEANS numbers verbatim)

Exit non-zero on any mismatch.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVAL = ROOT / "artifacts" / "knowledge-retrieval-eval"

fails: list[str] = []


def check(name: str, tex: str, expected: str) -> None:
    if expected not in tex:
        fails.append(f"{name}: expected {expected!r} not found in tex")
    else:
        print(f"  ok {name}: {expected}")


def h3(x: float) -> str:
    # display form: 3 decimals, leading zero stripped, 1.000 kept
    return "1.000" if x >= 0.9995 else f"{x:.3f}".lstrip("0")


def cells_close(got: tuple[str, ...], exp4: list[float]) -> bool:
    """Numeric comparison with 3-decimal display tolerance."""
    if len(got) != len(exp4):
        return False
    for g, e in zip(got, exp4):
        try:
            if abs(float(g) - e) > 0.0006:
                return False
        except ValueError:
            return False
    return True


sig = json.loads((EVAL / "significance.json").read_text(encoding="utf-8"))
bm25 = json.loads((EVAL / "bm25_ablation.json").read_text(encoding="utf-8"))
snap = json.loads((EVAL / "eval_306_snapshot.json").read_text(encoding="utf-8"))
route = json.loads((EVAL / "routing_eval.json").read_text(encoding="utf-8"))
bench = json.loads((EVAL / "benchmark.json").read_text(encoding="utf-8"))
audit = json.loads((ROOT / "artifacts/ontology-evidence-audit/latest.json").read_text(encoding="utf-8"))

pakdd = (ROOT / "papers/pakdd2027/main.tex").read_text(encoding="utf-8")
oceans = (ROOT / "papers/oceans2027/main.tex").read_text(encoding="utf-8")
fw = (ROOT / "docs/competitions/public-floatwaste-benchmark.md").read_text(encoding="utf-8")

print("== PAKDD: main table (hit@1/hit@5/MRR per config x type) ==")
CELL = r"(?:\\best\{)?([.\d]+)(?:\})?"
name_map = {"bm25": "BM25", "baseline": "Lex+Graph", "twostage": "Dense+Rerank",
            "hybrid_rrf": "RRF Hybrid", "hybrid_v3_titleboost": "TB Hybrid"}
for cfg, texname in name_map.items():
    m = re.search(re.escape(texname) + r"\s*" + (r"\s*&\s*" + CELL) * 9, pakdd)
    if not m:
        fails.append(f"main table row not found: {texname}")
        continue
    got = m.groups()
    exp4 = []
    for cat in ("single", "single2", "multihop"):
        v = sig["metrics"][cfg][cat]
        exp4 += [v["hit@1"], v["hit@5"], v["mrr"]]
    if not cells_close(got, exp4):
        fails.append(f"main table {texname}: tex={got} expected(4dp)={exp4}")
    else:
        print(f"  ok {texname}: {'/'.join(h3(x) for x in exp4)}")
# router row from routing_eval.json
m = re.search("Rule router" + r"\s*" + (r"\s*&\s*" + CELL) * 9, pakdd)
if not m:
    fails.append("main table row not found: Rule router")
else:
    got = m.groups()
    exp4 = []
    for cat in ("single", "single2", "multihop"):
        v = route["routed_rule"]["per_category"][cat]
        exp4 += [v["hit@1"], v["hit@5"], v["mrr"]]
    if not cells_close(got, exp4):
        fails.append(f"main table Rule router: tex={got} expected(4dp)={exp4}")
    else:
        print(f"  ok Rule router: {'/'.join(h3(x) for x in exp4)}")

print("== PAKDD: audit / benchmark / refuse / significance / router claims ==")
audit_rep = json.loads((ROOT / "artifacts/ontology-evidence-audit/audit_repaired.json").read_text(encoding="utf-8"))
check("audit citation init", pakdd, "302/336 (89.9\\%)")
check("audit citation final", pakdd, "336/336 (100\\%)")
check("audit endpoints init", pakdd, "180/200 (90.0\\%)")
check("audit endpoints final", pakdd, "190/200 (95.0\\%)")
check("audit full init", pakdd, "170/200 (85.0\\%)")
check("audit full final", pakdd, "190/200 (95.0\\%)")
check("audit node init", pakdd, "96/100 (96.0\\%)")
check("audit node final", pakdd, "100/100 (100\\%)")
check("abstract audit", pakdd, "336/336 citations verbatim and 100/100 node names")
check("contrib audit", pakdd, "verifies 336/336 citations and 100/100")
check("audit rule-side failures", pakdd, "come from the rule")
check("audit llm all verbatim", pakdd, "every one of the 33 LLM-extracted")
_rp = json.loads((ROOT / "artifacts/ontology-evidence-audit/repaired_evidence.json").read_text(encoding="utf-8"))
_m = Counter(x.get("extraction_method") for x in _rp["quote_repairs"])
if _m != Counter({"rule": 34}):
    fails.append(f"repair methods drifted (expect 34 rule-only): {_m}")
if len(_rp["quote_repairs"]) != 34 or len(_rp["node_repairs"]) != 4:
    fails.append("repair counts drifted (34 quotes / 4 nodes)")
else:
    print("  ok repair provenance: 34 rule-side citation failures + 4 node aliases")
_p0, _p1 = audit["precision_proxy"], audit_rep["precision_proxy"]
if _p0["citation_verifiable"] != "302/336" or _p0["relation_endpoint_traceable"] != "180/200" \
   or _p0["relation_fully_traceable"] != "170/200" or _p0["node_name_traceable_rate"] != 0.96:
    fails.append(f"initial audit artifact drifted: {_p0['citation_verifiable']}")
if _p1["citation_verifiable"] != "336/336" or _p1["relation_endpoint_traceable"] != "190/200" \
   or _p1["relation_fully_traceable"] != "190/200" or _p1["node_name_traceable_rate"] != 1.0:
    fails.append(f"repaired audit artifact drifted: {_p1['citation_verifiable']}")
if not fails or all("audit" not in f for f in fails):
    print("  ok audit artifacts (initial 302/336 + repaired 336/336) drift-checked")
counts = bench["counts"]
check("counts title", pakdd, f"& {counts['single']} &")
check("counts entity", pakdd, f"& {counts['single2']} &")
check("counts multihop", pakdd, f"& {counts['multihop']} &")
check("counts refuse", pakdd, f"& {counts['refuse']} &")
check("n=306", pakdd, "306")
check("refuse lex row", pakdd, "0 / 7.5 / 123 & 1.5 / 18 / 93")
check("refuse bm25 row", pakdd, "6.34 / 7.60 / 22.19 & 1.85 / 5.69 / 13.72")
check("refuse dense row", pakdd, ".00052 / .0022 / .543 & .00010 / .0014 / .0050")
check("refuse auc lex", pakdd, ".906 & 57 (.842)")
check("refuse auc bm25", pakdd, ".959 & 9.58 (.871)")
check("refuse auc dense", pakdd, ".967 &")
check("ext e1 lex", pakdd, ".650/.980/.774")
check("ext e1 bm25", pakdd, ".590/.830/.685")
check("ext e1 dense", pakdd, ".510/.760/.618")
check("ext para bm25", pakdd, ".901/1.000/.944")
check("ext para dense", pakdd, ".926/1.000/.960")
check("ext para router", pakdd, ".827/1.000/.904")
check("learned router p", pakdd, "$p{=}7.9{\\times}10^{-6}$")
check("ext e1 p bm25", pakdd, "$p{=}.045$")
check("ext e1 p dense", pakdd, "$p{=}.003$")
check("ext para p dense-router", pakdd, "$p{=}.006$")
check("ext para p dense-bm25", pakdd, "$p{=}.31$")
check("coverage drop", pakdd, ".731$\\to$.514")
check("para router drop", pakdd, "(.840$\\to$.827)")
check("powered pool", pakdd, "47 out-of-domain queries")
check("dense v1 title lift", pakdd, ".481$\\to$.864")
check("dense v1 multihop lift", pakdd, ".725$\\to$.942")
check("sig title bm25", pakdd, "$4.8{\\times}10^{-8}$")
check("sig title fusion", pakdd, "$1.1{\\times}10^{-7}$")
check("sig entity dense", pakdd, "$1.5{\\times}10^{-7}$")
check("sig entity bm25", pakdd, "$1.3{\\times}10^{-2}$")
check("sig multihop dense", pakdd, "$7.7{\\times}10^{-8}$")
check("sig multihop bm25", pakdd, "$1.6{\\times}10^{-3}$")
check("router vs baseline", pakdd, "$p{=}2.3{\\times}10^{-7}$")
check("router vs bm25", pakdd, "$p{=}3.3{\\times}10^{-4}$")
route_p = {k: v["p"] for k, v in route["wilcoxon"].items()}
if abs(route_p["routed_rule vs baseline"] - 2.314e-07) > 2e-8:
    fails.append(f"router p vs baseline drifted: {route_p['routed_rule vs baseline']}")
if abs(route_p["routed_rule vs bm25"] - 3.297e-04) > 3e-6:
    fails.append(f"router p vs bm25 drifted: {route_p['routed_rule vs bm25']}")
if not (0.09 < route_p["routed_rule vs oracle_v2"] < 0.12):
    fails.append(f"router p vs oracle_v2 drifted: {route_p['routed_rule vs oracle_v2']}")
print("  ok router p-values vs routing_eval.json (drift-checked)")
check("holm note", pakdd, "largest adjusted $p$ .013")
sweep = json.loads((EVAL / "routing_threshold_sweep.json").read_text(encoding="utf-8"))
h5s = [s["overall"]["hit@5"] for s in sweep["sweep"] if 0.2 <= s["threshold"] <= 0.5]
if not (min(h5s) >= 0.95 and max(h5s) <= 0.9701):
    fails.append(f"sweep plateau claim broken: h5 in [0.2,0.5] = {sorted(set(h5s))}")
else:
    print(f"  ok sweep plateau: h5 {min(h5s):.3f}-{max(h5s):.3f} within [.95,.97]")
check("sweep sentence", pakdd, ".95--.97 for any cutoff in $[0.2, 0.5]$")
check("sweep mrr gain", pakdd, "$.023$ MRR (paired $p{=}.022$)")
check("sweep lower cutoff", pakdd, "a lower cutoff (0.2)")
check("router vs oracle", pakdd, "$p{=}.10$")
check("router disagreement", pakdd, "six of the 301 answerable queries")
check("router disagreement short", pakdd, "six of 301")
_rt = json.loads((EVAL / "router_equivalence.json").read_text(encoding="utf-8"))
if _rt["disagreeing_pairs"] != 6 or _rt["n_answerable"] != 301:
    fails.append(f"router/oracle disagreement drifted: {_rt['disagreeing_pairs']}/{_rt['n_answerable']}")
if abs(_rt["mrr_oracle"] - 0.8546) > 5e-4 or abs(_rt["mrr_router"] - 0.848) > 5e-4:
    fails.append(f"router/oracle MRR drifted: {_rt['mrr_router']} vs {_rt['mrr_oracle']}")
if not (_rt["ci95_low"] <= -0.0066 <= _rt["ci95_high"] or _rt["ci95_high"] >= 0):
    fails.append(f"router CI drifted: {_rt['ci95_low']}, {_rt['ci95_high']}")
check("router MRR gap", pakdd, "MRR gap .007")
check("router CI tex", pakdd, "(95\\% CI $[-.015,0]$")
if _rt["hit@5_router"] != _rt["hit@5_oracle"]:
    fails.append("hit@5 no longer identical between router and oracle")
else:
    print(f"  ok router/oracle agreement: {_rt['disagreeing_pairs']}/301 differ, "
          f"hit@5 identical {_rt['hit@5_router']}, MRR {_rt['mrr_router']} vs {_rt['mrr_oracle']}")
check("router overall", pakdd, "hit@5 .970 / MRR .848")
check("oracle overall", pakdd, "hit@5 .970 / MRR .855")
check("router titles", pakdd, "73/81")
check("router accuracy", pakdd, "93.0\\% (280/301")
conf = route["confusion"]
check("conf title", pakdd, "Title (81) & 73 & 8")
check("conf entity", pakdd, "Entity (100) & 5 & 95")
check("conf multihop", pakdd, "Multi-hop (120) & 8 & 112")
if conf.get("single->bm25") != 73 or conf.get("single->graph") != 8 \
   or conf.get("single2->bm25") != 5 or conf.get("single2->graph") != 95 \
   or conf.get("multihop->bm25") != 8 or conf.get("multihop->graph") != 112:
    fails.append(f"router confusion mismatch: {conf}")
else:
    print("  ok confusion matrix vs routing_eval.json")
check("abstract bm25 h@1", pakdd, "(hit@1 .901)")
check("abstract graph", pakdd, "(hit@5 .930/.983)")

print("== PAKDD: extension / powered abstention drift ==")
ap = json.loads((EVAL / "abstention_powered.json").read_text(encoding="utf-8"))
c = ap["configs"]


def close(name, got, exp, tol):
    if abs(got - exp) > tol:
        fails.append(f"drift {name}: {got} != {exp} (tol {tol})")
    else:
        print(f"  ok drift {name}")


close("refuse lex p5", c["lex_graph"]["answerable"]["p5"], 7.5, 0.05)
close("refuse lex ref max", c["lex_graph"]["refusal"]["max"], 93.0, 0.5)
close("refuse lex auc", c["lex_graph"]["score_auc_answerable_vs_refusal"], 0.9056, 5e-4)
close("refuse bm25 ref max", c["bm25"]["refusal"]["max"], 13.72, 0.005)
close("refuse bm25 ans min", c["bm25"]["answerable"]["min"], 6.34, 0.01)
close("refuse dense ref max", c["dense_rerank"]["refusal"]["max"], 0.00502, 5e-5)
close("refuse dense auc", c["dense_rerank"]["score_auc_answerable_vs_refusal"], 0.9672, 5e-4)
close("transfer lex->dense", c["lex_graph"]["threshold_portability"]["dense_rerank"]["applied_from_lex_graph_cutoff_acc"], 0.1351, 5e-4)
para_r = json.loads((EVAL / "title_para_results.json").read_text(encoding="utf-8"))
close("para router h1", para_r["summary"]["router"]["hit@1"], 0.8272, 5e-4)
close("para dense h1", para_r["summary"]["twostage"]["hit@1"], 0.9259, 5e-4)
close("para bm25 h1", para_r["summary"]["bm25"]["hit@1"], 0.9012, 5e-4)
close("para cover ge05", para_r["summary"]["title_cover"]["ge_0.5"], 48, 0.5)
e1r = json.loads((EVAL / "entity_e1_results.json").read_text(encoding="utf-8"))
close("e1 lex h5", e1r["summary"]["baseline"]["hit@5"], 0.98, 5e-4)
close("e1 bm25 h5", e1r["summary"]["bm25"]["hit@5"], 0.83, 5e-4)
close("e1 dense h5", e1r["summary"]["twostage"]["hit@5"], 0.76, 5e-4)
esig = json.loads((EVAL / "extension_significance.json").read_text(encoding="utf-8"))
close("e1 p lex-bm25", esig["entity_e1"]["baseline vs bm25"]["p"], 0.0446, 5e-4)
close("e1 p lex-dense", esig["entity_e1"]["baseline vs twostage"]["p"], 0.00266, 5e-5)
close("para p dense-router", esig["title_para"]["twostage vs router"]["p"], 0.00586, 5e-5)
close("para p dense-bm25", esig["title_para"]["bm25 vs twostage"]["p"], 0.3125, 5e-4)
lrb = json.loads((EVAL / "learned_router_baseline.json").read_text(encoding="utf-8"))
close("learned acc", lrb["route_accuracy_vs_system_choice"]["learned"], 0.8173, 5e-4)
close("rule acc", lrb["route_accuracy_vs_system_choice"]["rule"], 0.7409, 5e-4)
close("learned p", lrb["wilcoxon_rule_vs_learned_rr"]["p"], 7.856e-06, 1e-7)
dv = json.loads((EVAL / "dense_variants.json").read_text(encoding="utf-8"))
close("dv v1 title h1", dv["per_category"]["single"]["V1_400_rerank"]["hit@1"], 0.8642, 5e-4)
close("dv v1 multihop h5", dv["per_category"]["multihop"]["V1_400_rerank"]["hit@5"], 0.9417, 5e-4)
close("dv frozen multihop h5", dv["per_category"]["multihop"]["frozen_dense_rerank_800"]["hit@5"], 0.725, 5e-4)
fe = json.loads((EVAL / "fire_domain_eval.json").read_text(encoding="utf-8"))
close("fire dense title h1", fe["per_category"]["title"]["dense_rerank"]["hit@1"], 1.0, 5e-4)
close("fire bm25 title h1", fe["per_category"]["title"]["bm25"]["hit@1"], 0.7778, 5e-4)
close("fire lex entity h1", fe["per_category"]["entity"]["lex_graph"]["hit@1"], 0.96, 5e-4)
close("fire refuse lex max", fe["refuse_scores"]["lex_graph"]["max"], 489.0, 0.5)
check("fire probe in tex", pakdd, "9 fire-safety statutes, 82 questions")

print("== PAKDD: error analysis + entity-coverage boost (2026-11-04) ==")
ea = json.loads((EVAL / "error_analysis.json").read_text(encoding="utf-8"))
eb = json.loads((EVAL / "entity_coverage_boost.json").read_text(encoding="utf-8"))
om = ea["oracle_misses_top5"]
if len(om["single2"]) != 7 or len(om["multihop"]) != 2 or len(om["single"]) != 0:
    fails.append(f"oracle miss counts drifted: "
                 f"{ {k: len(v) for k, v in om.items()} }")
else:
    print("  ok oracle misses: 7 entity + 2 multi-hop + 0 title")
check("tex oracle misses", pakdd, "(7 entity, 2 multi-hop)")
es = ea["entity_miss_summary"]
if es["n_miss"] != 40 or es["gold_absent"] != 3 or es["family_confusion"] != 17:
    fails.append(f"entity miss summary drifted: {es}")
else:
    print("  ok entity misses: 40 total / 17 family")
check("tex family count", pakdd, "17 confuse")
re_ = ea["routing_error_effects"]
if re_.get("hurt") != 5 or re_.get("help") != 1 or re_.get("neutral") != 15:
    fails.append(f"routing error effects drifted: {re_}")
else:
    print("  ok misroute effects: 5 hurt / 1 help / 15 neutral")
check("tex misroute hurt", pakdd, "title misroutes (coverage .41--.49) cost a rank")
b2, a2 = eb["single2_lexgraph_before"], eb["single2_lexgraph_after_boost"]
close("boost single2 before h1", b2["hit@1"], 0.60, 5e-4)
close("boost single2 after h1", a2["hit@1"], 0.74, 5e-4)
close("boost single2 after mrr", a2["mrr"], 0.8316, 5e-4)
b1_, a1_ = eb["entity_e1_before"], eb["entity_e1_after_boost"]
close("boost e1 before h1", b1_["hit@1"], 0.65, 5e-4)
close("boost e1 after h1", a1_["hit@1"], 0.77, 5e-4)
rb_, ra_ = (eb["router_after_boost_on_graph_side"]["before"],
            eb["router_after_boost_on_graph_side"]["after"])
close("boost router before h1", rb_["hit@1"], 0.7475, 5e-4)
close("boost router after h1", ra_["hit@1"], 0.794, 5e-4)
close("boost router before mrr", rb_["mrr"], 0.848, 5e-4)
close("boost router after mrr", ra_["mrr"], 0.8784, 5e-4)
check("tex boost entity", pakdd, ".600$\\to$.740")
check("tex boost p single2", pakdd, "$p{=}2.3{\\times}10^{-4}$")
check("tex boost router mrr", pakdd, ".848$\\to$.878")
check("tex boost ceiling caveat", pakdd, "ceiling probe, not a seventh configuration")

print("== OCEANS: detection numbers appear verbatim in the fact-source doc ==")
for num in ("0.1432", "0.0930", "0.2702", "0.1155", "0.0744", "0.2417",
            "0.5135", "0.3444", "0.5376", "0.7229", "0.3341", "0.4029",
            "0.1299", "0.2105", "0.2408", "0.5054", "0.0631", "7,906",
            "27,583", "0.5665", "0.5114"):
    check(f"fw {num}", fw, num)
    check(f"oceans {num}", oceans, num)
check("oceans audit", oceans, "89.9\\%")
check("oceans 21 tools", oceans, "21 read-only tools")
check("oceans ontology", oceans, "100 nodes, 200 relations over 27 assets")

print()
if fails:
    print("FAILURES:")
    for f in fails:
        print(" ", f)
    sys.exit(1)
print("ALL NUMBER CHECKS PASSED")

