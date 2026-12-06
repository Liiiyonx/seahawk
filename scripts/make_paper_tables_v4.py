#!/usr/bin/env python
"""LaTeX table bodies + a numbers sheet for the OCEANS 2027 paper (v4).

Every value is read from an evaluation artifact directory, so the tables and the prose
numbers cannot drift from the measured results. Nothing is typed in by hand.

Usage:
    python scripts/make_paper_tables_v4.py --artifacts artifacts/evidence-gate-eval-xl \
        --out papers/oceans2027/tables_v4
"""

from __future__ import annotations

import argparse
import json
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROWS = [
    ("baselines", "Baselines (dev-tuned)"),
    ("B0_rule_only", "B0 rule-only"),
    ("B1_naive_rag", "B1 citation-hash guard"),
    ("B2_static_plan_time", "B2 plan-time check"),
    ("B3_dynamic_shield", "B3 execution re-check"),
    ("B4_fixed_interval", "B4 fixed-interval"),
    ("proposed", "Proposed gate (M5 untuned; M6 threshold from dev)"),
    ("M5_evidence_value", "M5 analytic rule"),
    ("M6_calibrated_gate", "M6 calibrated gate"),
    ("ablations", "Ablations of M5"),
    ("A1_no_delay_aware", "A1 $-$ delay-awareness"),
    ("A2_no_semantic_support", "A2 $-$ semantic support"),
    ("A3_hard_overridable", "A3 hard overridable"),
    ("A4_no_reobserve", "A4 $-$ re-observation"),
]
RISK_ORDER = [
    ("B0_rule_only", "B0 rule-only"),
    ("B1_naive_rag", "B1 citation-hash guard"),
    ("B2_static_plan_time", "B2 plan-time check"),
    ("B3_dynamic_shield", "B3 execution re-check"),
    ("B4_fixed_interval", "B4 fixed-interval"),
    ("M5_evidence_value", "M5 analytic rule"),
    ("M6_calibrated_gate", "M6 calibrated gate"),
]


def fixed(x: float, places: int) -> str:
    quantum = Decimal(1).scaleb(-places)
    return format(Decimal(str(x)).quantize(quantum, rounding=ROUND_HALF_UP), f".{places}f")


def f3(x: float) -> str:
    return fixed(x, 3)


def ci(lo: float, hi: float) -> str:
    """IEEE-style interval: leading zeros dropped inside brackets."""
    a, b = f3(max(lo, 0.0)), f3(hi)
    return "[" + a.lstrip("0") + ", " + b.lstrip("0") + "]"


def stack(value: str, interval: str) -> str:
    # Top-align the point estimate with the row label; a centered \shortstack
    # leaves the point estimate floating between rows and the CI below it.
    return f"\\begin{{tabular}}[t]{{@{{}}r@{{}}}}{value}\\\\{{\\tiny {interval}}}\\end{{tabular}}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifacts", default="artifacts/evidence-gate-eval-xl")
    ap.add_argument("--out", default="papers/oceans2027/tables_v4")
    ap.add_argument("--extra", default="",
                    help="fallback directories (separated by ';') for artifacts not yet written in --artifacts; "
                         "the source actually used is printed for every file")
    args = ap.parse_args()
    d = Path(args.artifacts)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    extra = [Path(p) for p in args.extra.split(";") if p.strip()]

    def J(name):
        for base in [d] + extra:
            p = base / f"{name}.json"
            if p.exists():
                if base != d:
                    print(f"[fallback] {name}.json <- {base}")
                return json.loads(p.read_text(encoding="utf-8"))
        raise FileNotFoundError(f"{name}.json not found in {[d] + extra}")

    res = J("results")
    rm = J("risk_matched_comparison")
    rc = J("risk_coverage")
    sens = J("sensitivity")
    reg = J("reobserve_regime_map")
    approx = J("drift_approximation_check")
    bench = J("benchmark_manifest")
    xl = J("xl_manifest") if (d / "xl_manifest.json").exists() else {}

    # ---------------------------------------------------------------- Table II
    cells = {}
    for key, _ in ROWS:
        if key in ("baselines", "proposed", "ablations"):
            continue
        t = res[key]["test"]
        c = res[key]["test_ci95"]
        thr = res[key]["threshold_used"]
        cells[key] = {
            "unsafe": (t["unsafe_release_rate"], c["unsafe_release_rate"]["lo"], c["unsafe_release_rate"]["hi"]),
            "cov": (t["valid_action_coverage"], c["valid_action_coverage"]["lo"], c["valid_action_coverage"]["hi"]),
            "cost": t["mean_total_cost"],
            "interv": t["mean_interventions"],
            "reobs": t["mean_reobserve"],
            "thr": "---" if thr is None else fixed(thr, 2).rstrip("0") + ("0" if fixed(thr, 2).endswith("0") else ""),
        }
    def build_table(rows) -> list[str]:
        # bold only among rows whose unsafe-rate upper CI bound is at or below the 0.02 risk target
        safe = [k for k, _ in rows if k in cells and cells[k]["unsafe"][2] <= 0.02]
        best_cost = min(cells[k]["cost"] for k in safe)
        best_interv = min(cells[k]["interv"] for k in safe)
        lines = []
        for key, label in rows:
            if key in ("baselines", "proposed", "ablations"):
                lines.append(f"\\multicolumn{{7}}{{@{{}}l}}{{\\textit{{{label}}}}}\\\\[1pt]")
                continue
            c = cells[key]
            cost = ("\\textbf{" if abs(c["cost"] - best_cost) < 1e-12 else "") + fixed(c["cost"], 2) + (
                "}" if abs(c["cost"] - best_cost) < 1e-12 else "")
            interv = ("\\textbf{" if abs(c["interv"] - best_interv) < 1e-12 else "") + fixed(c["interv"], 3) + (
                "}" if abs(c["interv"] - best_interv) < 1e-12 else "")
            lines.append(
                f"{label} & {c['thr']} & {stack(f3(c['unsafe'][0]), ci(*c['unsafe'][1:]))} & "
                f"{stack(f3(c['cov'][0]), ci(*c['cov'][1:]))} & {cost} & {interv} & {fixed(c['reobs'], 3)}\\\\"
            )
        # A whole tabular is written (not just the body): a bare \input cannot open the first cell of a
        # table row, because the alignment template is inserted before \multicolumn's \omit.
        return (
            ["\\begin{tabular}{@{}lcccccc@{}}", "\\toprule",
             "System & $\\tau$ & Unsafe & Coverage & Cost & Interv. & Re-obs. \\\\", "\\midrule"]
            + lines + ["\\bottomrule", "\\end{tabular}"]
        )

    (out / "tab_results.tex").write_text("\n".join(build_table(ROWS)) + "\n", encoding="utf-8")
    # The two-page extended abstract drops the ablation block (A1--A4 are reported in
    # its prose) so the table and all five references fit on page two.
    rows_ea = [r for r in ROWS if r[0] not in
               ("ablations", "A1_no_delay_aware", "A2_no_semantic_support",
                "A3_hard_overridable", "A4_no_reobserve")]
    (out / "tab_results_ea.tex").write_text("\n".join(build_table(rows_ea)) + "\n", encoding="utf-8")

    # --------------------------------------------------------------- Table III
    # cell = coverage (cost); one column per risk target; bold = best feasible coverage
    TARGETS = (0.0, 0.02, 0.05)
    by_sys = {key: {r["risk_target"]: r for r in rm if r["system"] == key} for key, _ in RISK_ORDER}
    best = {}
    for target in TARGETS:
        feas = [rows[target]["valid_action_coverage"] for rows in by_sys.values()
                if target in rows and rows[target].get("feasible")]
        if feas:
            best[target] = f3(max(feas))

    def rcell(r, target):
        if not (r and r.get("feasible")):
            return "---"
        cov = f3(r["valid_action_coverage"])
        cost = r.get("mean_total_cost", r.get("total_cost"))
        txt = f"{cov}{{\\scriptsize({fixed(cost, 2)})}}" if isinstance(cost, (int, float)) else cov
        return f"\\textbf{{{txt}}}" if cov == best.get(target) and txt.startswith(cov) else txt

    lines = []
    for key, label in RISK_ORDER:
        rows = by_sys[key]
        minrisk = min(p["unsafe_release_rate"] for p in rc[key])
        lines.append(f"{label} & {f3(minrisk)} & " + " & ".join(rcell(rows.get(t), t) for t in TARGETS) + "\\\\")
    tab = (
        ["\\begin{tabular}{@{}lcccc@{}}", "\\toprule",
         "& & \\multicolumn{3}{c}{Unsafe-release target} \\\\", "\\cmidrule(lr){3-5}",
         "System & Min.\\ risk & 0.00 & 0.02 & 0.05 \\\\", "\\midrule"]
        + lines + ["\\bottomrule", "\\end{tabular}"]
    )
    (out / "tab_riskmatched.tex").write_text("\n".join(tab) + "\n", encoding="utf-8")

    # ------------------------------------------------------------- numbers sheet
    def g(key):
        t = res[key]["test"]
        c = res[key]["test_ci95"]
        return {
            "threshold": res[key]["threshold_used"],
            "unsafe": t["unsafe_release_rate"], "unsafe_ci": [c["unsafe_release_rate"]["lo"], c["unsafe_release_rate"]["hi"]],
            "coverage": t["valid_action_coverage"],
            "coverage_ci": [c["valid_action_coverage"]["lo"], c["valid_action_coverage"]["hi"]],
            "over_refusal": t["over_refusal_rate"],
            "acceptable": t["acceptable_rate"],
            "cost": t["mean_total_cost"],
            "interventions": t["mean_interventions"],
            "reobserve": t["mean_reobserve"],
            "reapprove": t["mean_reapprove"],
            "n": t["n_evaluations"], "n_base_events": t["n_base_events"],
            "denominator_unsafe": t["denominator_unsafe"],
            "denominator_beneficial": t["denominator_beneficial"],
            "variants": {k: {"unsafe": v["unsafe_release_rate"], "coverage": v["valid_action_coverage"], "n": v["n_evaluations"]}
                         for k, v in res[key]["grouped"].items() if k.startswith("variant:")},
        }

    matched = {}
    for target in (0.0, 0.02, 0.05):
        matched[str(target)] = {}
        for key, _ in RISK_ORDER:
            r = next(r for r in rm if r["system"] == key and r["risk_target"] == target)
            matched[str(target)][key] = r
    sheet = {
        "artifacts_dir": str(d),
        "xl": {k: xl.get(k) for k in ("n_base_events", "n_cases", "dev_events", "test_events", "counts_by_family", "quick_mode", "with_delay_grid")},
        "benchmark": bench,
        "systems": {k: g(k) for k in res},
        "min_unsafe_over_sweep": {k: min(p["unsafe_release_rate"] for p in v) for k, v in rc.items()},
        "risk_matched": matched,
        "sensitivity": {k: [{kk: vv for kk, vv in row.items() if kk in
                             ("value", "unsafe_release_rate", "valid_action_coverage", "mean_total_cost", "mean_reobserve", "mean_interventions")}
                            for row in rows] for k, rows in sens.items()},
        "regime_map": reg,
        "approx": {"summary": {k: v for k, v in approx.items() if k != "rows"}, "n_rows": len(approx.get("rows", []))},
    }
    (out / "numbers_v4.json").write_text(json.dumps(sheet, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("wrote tables to", out)


if __name__ == "__main__":
    main()
