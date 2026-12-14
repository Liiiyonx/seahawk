"""Machine-verify every number in main_v3.tex against artifacts.

Decision layer: artifacts/evidence-gate-eval/*.json (Tables II-IV, prose,
regime map, drift, clause audit) + figures/*.dat byte identity.
Perception: artifacts/metrics/public_floatwaste_*.json (Table V + findings).
Knowledge: artifacts/ontology-evidence-audit/latest.json +
artifacts/knowledge-retrieval-eval/{routing_eval,benchmark,router_equivalence}.json.
Bench: artifacts/bench/twin_loopback_latency.json.
Rounding: decimal ROUND_HALF_UP (matches manuscript convention).
Exit non-zero on any mismatch. Companion to papers/verify_numbers.py (which
covers the original draft and the PAKDD companion).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EV = ROOT / "artifacts" / "evidence-gate-eval"
TEX = (ROOT / "papers" / "oceans2027" / "main_v3.tex").read_text(encoding="utf-8")

results = json.loads((EV / "results.json").read_text(encoding="utf-8"))
rm = json.loads((EV / "risk_matched_comparison.json").read_text(encoding="utf-8"))
sens = json.loads((EV / "sensitivity.json").read_text(encoding="utf-8"))
regime = json.loads((EV / "reobserve_regime_map.json").read_text(encoding="utf-8"))
drift = json.loads((EV / "drift_approximation_check.json").read_text(encoding="utf-8"))
clause = json.loads((EV / "clause_mapping_audit.json").read_text(encoding="utf-8"))
bench = json.loads((ROOT / "artifacts" / "bench" / "twin_loopback_latency.json").read_text(encoding="utf-8"))

fails: list[str] = []


def check_round(x, nd: int) -> float:
    from decimal import Decimal, ROUND_HALF_UP
    return float(Decimal(str(x)).quantize(Decimal(1).scaleb(-nd), rounding=ROUND_HALF_UP))


def check(name: str, got, want, nd: int) -> None:
    q = check_round(got, nd)
    if q != float(want):
        fails.append(f"{name}: tex={want} artifact_rounded={q}")


def table_block(label: str) -> str:
    seg = TEX.split(f"\\label{{{label}}}")[1]
    return seg.split("\\end{tabular}")[0]


SYS = {
    "B0": "B0_rule_only", "B1": "B1_naive_rag", "B2": "B2_static_plan_time",
    "B3": "B3_dynamic_shield", "B4": "B4_fixed_interval", "M5": "M5_evidence_value",
    "M6": "M6_calibrated_gate",
    "A1": "A1_no_delay_aware", "A2": "A2_no_semantic_support",
    "A3": "A3_hard_overridable", "A4": "A4_no_reobserve",
}

# ---- Table II ----
for line in table_block("tab:results").splitlines():
    line = line.strip()
    if "&" not in line or line.startswith(("System", "\\toprule", "\\midrule")):
        continue
    f = [x.strip() for x in line.replace("\\phantom{0}", "").replace("\\textbf{", "").replace("}", "").split("&")]
    if len(f) != 9 or f[0][:2] not in SYS:
        continue
    r = results[SYS[f[0][:2]]]["test"]
    ci = results[SYS[f[0][:2]]]["test_ci95"]
    tag = f[0][:2]
    check(f"T2 {tag} unsafe", r["unsafe_release_rate"], f[2], 4)
    lo, hi = re.findall(r"[\d.]+", f[3])
    check(f"T2 {tag} unsafe ci lo", ci["unsafe_release_rate"]["lo"], lo, 3)
    check(f"T2 {tag} unsafe ci hi", ci["unsafe_release_rate"]["hi"], hi, 3)
    check(f"T2 {tag} coverage", r["valid_action_coverage"], f[4], 4)
    lo, hi = re.findall(r"[\d.]+", f[5])
    check(f"T2 {tag} cov ci lo", ci["valid_action_coverage"]["lo"], lo, 3)
    check(f"T2 {tag} cov ci hi", ci["valid_action_coverage"]["hi"], hi, 3)
    check(f"T2 {tag} cost", r["mean_total_cost"], f[6], 2)
    check(f"T2 {tag} interv", r["mean_interventions"], f[7], 3)
    check(f"T2 {tag} reobs", r["mean_reobserve"], f[8].rstrip("\\"), 3)

# ---- Table III ----
for line in table_block("tab:riskmatched").splitlines():
    line = line.strip()
    if "&" not in line or line.startswith(("System", "\\toprule", "\\midrule")):
        continue
    f = [x.strip().replace("\\textbf{", "").replace("}", "").rstrip("\\").strip()
         for x in line.split("&")]
    if len(f) != 5 or f[0][:2] not in SYS:
        continue
    key = SYS[f[0][:2]]
    entries = [e for e in rm if e["system"] == key]
    minrisk = min(
        e["unsafe_release_rate"] if e["feasible"] else e["min_achievable_unsafe"]
        for e in entries
    )
    check(f"T3 {f[0][:2]} minrisk", minrisk, f[1], 4)
    for col, target in ((2, 0.0), (3, 0.02), (4, 0.05)):
        e = next(x for x in entries if x["risk_target"] == target)
        if f[col] == "---":
            if e["feasible"]:
                fails.append(f"T3 {f[0][:2]} @{target}: tex --- but feasible")
        else:
            if not e["feasible"]:
                fails.append(f"T3 {f[0][:2]} @{target}: tex value but infeasible")
            else:
                check(f"T3 {f[0][:2]} cov@{target}", e["valid_action_coverage"], f[col], 4)
for sysname, target, want in (("B3", 0.0, "7.20"), ("M6", 0.0, "6.43"),
                              ("B3", 0.02, "6.23"), ("M5", 0.02, "8.18"),
                              ("M6", 0.02, "5.48"), ("B4", 0.02, "10.82"),
                              ("B3", 0.05, "6.88"), ("M5", 0.05, "10.73"),
                              ("M6", 0.05, "5.48")):
    e = next(x for x in rm if x["system"] == SYS[sysname] and x["risk_target"] == target)
    check(f"T3 cost {sysname}@{target}", e["mean_total_cost"], want, 2)
for sysname, want in (("B3", "0.5278"), ("M6", "0.5389")):
    e = next(x for x in rm if x["system"] == SYS[sysname] and x["risk_target"] == 0.0)
    check(f"T3 {sysname} cov@0", e["valid_action_coverage"], want, 4)

# ---- Table IV ----
delay_rows = {int(e["value"]): e for e in sens["expected_approval_delay_s"]}
for line in table_block("tab:delay").splitlines():
    line = line.strip()
    if "&" not in line or line.startswith(("Delay", "\\toprule", "\\midrule")):
        continue
    f = [x.strip().replace("\\phantom{0}", "") for x in line.split("&")]
    if len(f) != 4 or not f[0].isdigit():
        continue
    e = delay_rows[int(f[0])]
    check(f"T4 delay{f[0]} cov", e["valid_action_coverage"], f[1], 4)
    check(f"T4 delay{f[0]} cost", e["mean_total_cost"], f[2], 2)
    check(f"T4 delay{f[0]} reobs", e["mean_reobserve"], f[3].rstrip("\\"), 3)

# ---- prose: per-variant decomposition ----
for tag, variant, want in (("B2", "delay_drift", "0.616"), ("B2", "plan_changed", "0.231"),
                           ("B2", "approval_stale", "0.679"), ("B2", "evidence_defect", "0.000"),
                           ("B3", "delay_drift", "0.000"), ("B3", "plan_changed", "0.009"),
                           ("B3", "approval_stale", "0.009"), ("A3", "nominal", "0.390")):
    g = results[SYS[tag]]["grouped"][f"variant:{variant}"]
    check(f"prose {tag} {variant} unsafe", g["unsafe_release_rate"], want, 3)
g = results["B3_dynamic_shield"]["grouped"]["variant:delay_drift"]
check("prose B3 drift-stress coverage", g["valid_action_coverage"], "0.375", 3)

# ---- prose: regime map ----
fire = [c for c in regime if c["observation_cost"] == 0.25 and c["loss_missed_window"] >= 10
        and c["mean_reobserve"] > 0.01]
if len(fire) != 5:
    fails.append(f"regime firing cells: {len(fire)} != 5")
mid = [c for c in regime if c["observation_cost"] in (1, 4) and c["loss_missed_window"] >= 10]
zero = [c for c in regime if c["observation_cost"] == 10 or c["loss_missed_window"] == 5]
if any(c["mean_reobserve"] != 0 for c in zero):
    fails.append("regime: nonzero reobserve at cost 10 or L=5")
for name, cells, want in (("fire rate", fire, 0.029), ("mid rate", mid, 0.007)):
    mean = sum(c["mean_reobserve"] for c in cells) / len(cells)
    mx = max(c["mean_reobserve"] for c in cells)
    if check_round(mean, 3) != want and check_round(mx, 3) != want:
        fails.append(f"regime {name}: mean={mean:.4f} max={mx:.4f} tex={want}")

# ---- drift / clause / bench / figures ----
check("drift max", drift["max_abs_diff"], "0.032", 3)
check("drift mean", drift["mean_abs_diff"], "0.0045", 4)
if clause["n_rules"] != 6 or clause["n_providing_cleanup_authorization"] != 0 \
        or not clause["all_pending_domain_review"]:
    fails.append("clause audit counts mismatch")
check("bench gen median", bench["command_to_ack_ms"]["median"], "0.15", 2)
check("bench consume median", bench["ack_consume_advance_commit_ms"]["median"], "4.1", 1)
check("bench consume p95", bench["ack_consume_advance_commit_ms"]["p95"], "5.8", 1)
check("bench rebuild", bench["tracker_rebuild_from_ledger_ms"], "8.0", 1)

# ---- SITL closed-loop acceptance ----
sitl = json.loads((ROOT / "artifacts" / "bench" / "sitl_e2e_summary.json").read_text(encoding="utf-8"))
check("SITL assertions", sitl["n_assertions"], "32", 0)
check("SITL pass", sitl["n_pass"], "31", 0)
check("SITL advisory", sitl["n_advisory"], "1", 0)
m = re.search(r"All (\d+) assertions pass", TEX)
check("prose SITL assertions", sitl["n_assertions"], m.group(1), 0)

# ---- drifter scale comparison (mild-drift limitation) ----
drf = json.loads((ROOT / "artifacts" / "drift-drifter-validation"
                  / "drifter_sigma_comparison.json").read_text(encoding="utf-8"))
check("drifter n_traj", drf["n_trajectories_used"], "17", 0)
check("drifter n_points", drf["n_points"], "4070", 0)
ratios = [drf["lags"][k]["ratio_obs_model"] for k in ("4", "8", "16", "32")]
m = re.search(r"roughly \$([\d.]+)\$--\$([\d.]+)\\times\$ the declared calm", TEX)
check("drifter ratio lo", min(ratios), m.group(1), 1)
check("drifter ratio hi", max(ratios), m.group(2), 1)

# ---- live clause-text re-verification ----
rev = json.loads((ROOT / "artifacts" / "standard-clauses"
                  / "official_reverify_20261120.json").read_text(encoding="utf-8"))
if not (rev["all_checks_passed"] and rev["live_refetch"]["matches_registry_raw"]
        and rev["live_refetch"]["all_six_verbatim_present"]
        and all(c["text_sha256_matches"] for c in rev["clauses"].values())):
    fails.append("clause live re-verification not all passed")

# ---- prose: M6 zero-risk dominance headline ----
m = re.search(r"coverage ([\d.]+) vs\.\\ ([\d.]+)", TEX)
e6 = next(x for x in rm if x["system"] == "M6_calibrated_gate" and x["risk_target"] == 0.0)
e3 = next(x for x in rm if x["system"] == "B3_dynamic_shield" and x["risk_target"] == 0.0)
check("prose M6 cov@0 headline", e6["valid_action_coverage"], m.group(1), 3)
check("prose B3 cov@0 headline", e3["valid_action_coverage"], m.group(2), 3)

for dat in (ROOT / "papers" / "oceans2027" / "figures").glob("*.dat"):
    src = EV / dat.name
    if not src.exists() or src.read_bytes() != dat.read_bytes():
        fails.append(f"figure dat differs from artifact: {dat.name}")

# ---- perception: Table V + prose findings ----
MET = ROOT / "artifacts" / "metrics"
w960 = json.loads((MET / "public_floatwaste_world_test_imgsz960.json").read_text(encoding="utf-8"))
w1280 = json.loads((MET / "public_floatwaste_world_test_imgsz1280.json").read_text(encoding="utf-8"))
y11 = json.loads((MET / "public_floatwaste_yolo11_test.json").read_text(encoding="utf-8"))
PER = {"Zero-shot, imgsz 960": w960, "Zero-shot, imgsz 1280": w1280}
seed = json.loads((MET / "seed_repeat_summary.json").read_text(encoding="utf-8"))
for line in table_block("tab:main").splitlines():
    line = line.strip()
    if "&" not in line or line.startswith(("Channel", "\\toprule", "\\midrule")):
        continue
    f = [x.strip().replace("\\textbf{", "").replace("}", "").rstrip("\\").strip()
         for x in line.split("&")]
    if len(f) != 4 or f[0] not in PER:
        continue
    m = PER[f[0]]["metrics"]
    check(f"T5 {f[0]} mAP50", m["headline"]["mAP50"], f[1], 4)
    check(f"T5 {f[0]} mAP50_95", m["headline"]["mAP50_95"], f[2], 4)
    check(f"T5 {f[0]} bestF1", m["per_class"]["litter"]["best_f1"]["f1"], f[3], 4)
check("T5 caption images", y11["denominators"]["images"], "400", 0)
check("T5 caption boxes", y11["denominators"]["gt_boxes"], "1490", 0)
m = re.search(r"Fine-tuned YOLO11s, 1280 & (.+?) \\\\", TEX)
for cell, key in zip(m.group(1).split("&"), ("mAP50", "mAP50_95", "best_f1")):
    nums = re.findall(r"\d\.\d{4}", cell)
    check(f"T5 seed {key} mean", seed["best"][key]["mean"], nums[0], 4)
    check(f"T5 seed {key} std", seed["best"][key]["std"], nums[1], 4)

m = re.search(r"\$([\d.]+) \\to ([\d.]+)\$ mAP@0\.5 \(\$([\d.]+)\\times\$[,)]", TEX)
check("prose(1) from", w960["metrics"]["headline"]["mAP50"], m.group(1), 3)
check("prose(1) to", seed["best"]["mAP50"]["mean"], m.group(2), 3)
check("prose(1) mult", seed["best"]["mAP50"]["mean"] / w960["metrics"]["headline"]["mAP50"],
      m.group(3), 1)
op = w960["metrics"]["per_class"]["litter"]["at_conf_0.05"]
m = re.search(r"precision ([\d.]+) at\s+recall ([\d.]+) \((\d+) false positives against "
              r"1\{,\}(\d+) misses\)", TEX)
check("prose(2) precision", op["precision"], m.group(1), 4)
check("prose(2) recall", op["recall"], m.group(2), 4)
check("prose(2) fp", op["fp"], m.group(3), 0)
check("prose(2) fn", op["fn"], "1" + m.group(4), 0)
m = re.search(r"\$([\d.]+) \\to ([\d.]+)\$\) by producing more low-confidence false\s+"
              r"positives \(detections ([\d{},]+) \$\\to\$ ([\d{},]+)\)", TEX)
check("prose(3) from", w960["metrics"]["headline"]["mAP50"], m.group(1), 3)
check("prose(3) to", w1280["metrics"]["headline"]["mAP50"], m.group(2), 3)
check("prose(3) det960", sum(v["detections"] for v in w960["metrics"]["by_region"].values()),
      m.group(3).replace("{,}", ""), 0)
check("prose(3) det1280", sum(v["detections"] for v in w1280["metrics"]["by_region"].values()),
      m.group(4).replace("{,}", ""), 0)

import yaml
manifest = yaml.safe_load((ROOT / "ml" / "datasets" / "manifests_public"
                           / "test_floatwaste_2024.yaml").read_text(encoding="utf-8"))
imgs = sorted((ROOT / manifest["location"]["images"]).iterdir())
region_imgs: dict[str, int] = {}
for it in imgs:
    reg = it.name.split("__")[0]
    region_imgs[reg] = region_imgs.get(reg, 0) + 1
m = re.search(r"is ([\d.]+)\s+in-domain \(Indonesia, (\d+) images/(\d+) boxes\) but "
              r"([\d.]+) on NSW \((\d+)/(\d+)\) and\s+([\d.]+) on Tasmania "
              r"\((\d+)/(\d+)\)", TEX)
yr = y11["metrics"]["by_region"]
check("prose(4) Indonesia", seed["best"]["by_region_mAP50"]["Indonesia"]["mean"], m.group(1), 4)
check("prose(4) Indonesia imgs", region_imgs["Indonesia"], m.group(2), 0)
check("prose(4) Indonesia imgs artifact", yr["Indonesia"]["images"], m.group(2), 0)
check("prose(4) Indonesia boxes", yr["Indonesia"]["gt_boxes"], m.group(3), 0)
check("prose(4) NSW", seed["best"]["by_region_mAP50"]["NSW"]["mean"], m.group(4), 4)
check("prose(4) NSW imgs", region_imgs["NSW"], m.group(5), 0)
check("prose(4) NSW imgs artifact", yr["NSW"]["images"], m.group(5), 0)
check("prose(4) NSW boxes", yr["NSW"]["gt_boxes"], m.group(6), 0)
check("prose(4) Hobart", seed["best"]["by_region_mAP50"]["Hobart"]["mean"], m.group(7), 4)
check("prose(4) Hobart imgs", region_imgs["Hobart"], m.group(8), 0)
check("prose(4) Hobart imgs artifact", yr["Hobart"]["images"], m.group(8), 0)
check("prose(4) Hobart boxes", yr["Hobart"]["gt_boxes"], m.group(9), 0)
lb = seed["last_minus_best_by_region_mAP50"]
pos = sum(1 for r in lb.values() for v in r["per_seed"] if v > 0)
m = re.search(r"positive in (\d+) of 9 seed--region pairs", TEX)
check("prose(4) pos count", pos, m.group(1), 0)
m = re.search(r"NSW, seed~2,\s+\$-([\d.]+)\$", TEX)
check("prose(4) exception", -lb["NSW"]["per_seed"][2], m.group(1), 3)
m = re.search(r"Zero-shot is ([\d.]+)/([\d.]+)/([\d.]+) on the same regions", TEX)
wr = w960["metrics"]["by_region"]
for g, reg in zip(m.groups(), ("Indonesia", "NSW", "Hobart")):
    check(f"prose(4) zs {reg}", wr[reg]["litter"]["mAP50"], g, 4)
m = re.search(r"would be ([\d.]+) \(zero-shot\) and ([\d.]+)\s+\(fine-tuned", TEX)
bw_zs = sum(v["litter"]["mAP50"] * v["gt_boxes"] for v in w960["metrics"]["by_region"].values()) \
    / w960["denominators"]["gt_boxes"]
bw_ft = sum(seed["best"]["by_region_mAP50"][r]["mean"] * yr[r]["gt_boxes"] for r in yr) \
    / y11["denominators"]["gt_boxes"]
check("prose box-weighted zs", bw_zs, m.group(1), 3)
check("prose box-weighted ft", bw_ft, m.group(2), 3)
m = re.search(r"Seed std reaches ([\d.]+) mAP@0\.5 on NSW", TEX)
check("boundaries NSW std", seed["best"]["by_region_mAP50"]["NSW"]["std"], m.group(1), 4)

# ---- knowledge prose ----
KA = ROOT / "artifacts" / "knowledge-retrieval-eval"
ont = json.loads((ROOT / "artifacts" / "ontology-evidence-audit" / "latest.json").read_text(encoding="utf-8"))
route = json.loads((KA / "routing_eval.json").read_text(encoding="utf-8"))
kb = json.loads((KA / "benchmark.json").read_text(encoding="utf-8"))
eq = json.loads((KA / "router_equivalence.json").read_text(encoding="utf-8"))
m = re.search(r"(\d+) nodes,\s+(\d+) relations over (\d+) assets", TEX)
check("know nodes", ont["counts"]["nodes"], m.group(1), 0)
check("know relations", ont["counts"]["relations"], m.group(2), 0)
check("know assets", ont["counts"]["docs"], m.group(3), 0)
pp = ont["precision_proxy"]
m = re.search(r"([\d.]+)\\% of\s+citations verify verbatim \((\d+)/(\d+)\), (\d+)\\% of "
              r"relation endpoints are traceable,\s+(\d+)\\% of relations are fully "
              r"traceable, and (\d+)\\% of node names", TEX)
cv, ce, cf = pp["citation_verifiable"], pp["relation_endpoint_traceable"], pp["relation_fully_traceable"]
check("know citation pct", 100 * int(cv.split("/")[0]) / int(cv.split("/")[1]), m.group(1), 1)
check("know citation n", int(cv.split("/")[0]), m.group(2), 0)
check("know citation d", int(cv.split("/")[1]), m.group(3), 0)
check("know endpoint pct", 100 * int(ce.split("/")[0]) / int(ce.split("/")[1]), m.group(4), 0)
check("know full pct", 100 * int(cf.split("/")[0]) / int(cf.split("/")[1]), m.group(5), 0)
check("know node pct", 100 * pp["node_name_traceable_rate"], m.group(6), 0)
m = re.search(r"(\d+)-question type-stratified benchmark", TEX)
check("know n questions", sum(kb["counts"].values()), m.group(1), 0)
m = re.search(r"([\d.]+)\\% hit@5 on two-hop and ([\d.]+)\\% on entity queries", TEX)
check("know two-hop", 100 * route["routed_rule"]["per_category"]["multihop"]["hit@5"], m.group(1), 1)
check("know entity", 100 * route["routed_rule"]["per_category"]["single2"]["hit@5"], m.group(2), 1)
m = re.search(r"attains ([\d.]+)\\% overall hit@5", TEX)
check("know overall", 100 * route["routed_rule"]["overall"]["hit@5"], m.group(1), 1)
m = re.search(r"on only (\w+) of (\d+) answerable queries", TEX)
check("know disagree", eq["disagreeing_pairs"], {"six": 6}[m.group(1)], 0)
check("know answerable", eq["n_answerable"], m.group(2), 0)

if fails:
    print("MISMATCHES:")
    for f in fails:
        print(" -", f)
    sys.exit(1)
print("ALL V3 DECISION-LAYER NUMBER CHECKS PASSED")