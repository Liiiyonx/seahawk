#!/usr/bin/env python
"""Figure pack for the OCEANS 2027 paper (v4).

Every plotted value is read from an evaluation artifact directory; nothing is typed in by hand.
Vector PDF (for LaTeX) + 600 dpi PNG are written next to each other, plus a low-dpi preview.

Usage:
    python scripts/make_paper_figures_v4.py --artifacts artifacts/evidence-gate-eval-xl \
        --out papers/oceans2027/figures/v4 [--preview-dpi 220]
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.patches import Circle, FancyArrowPatch, FancyBboxPatch, Polygon, Rectangle  # noqa: E402

# Okabe-Ito colour-blind-safe palette; one colour per system across all figures.
INK = "#1A1A1A"
GREY = "#6E6E6E"
OI = {
    "orange": "#E69F00",
    "sky": "#56B4E9",
    "blue": "#0072B2",
    "vermillion": "#D55E00",
    "purple": "#CC79A7",
    "green": "#009E73",
}
SYS = {
    "B0_rule_only": ("B0 rule-only", OI["orange"], "s"),
    "B1_naive_rag": ("B1 citation-hash", OI["purple"], "D"),
    "B2_static_plan_time": ("B2 plan-time check", OI["vermillion"], "v"),
    "B3_dynamic_shield": ("B3 execution re-check", OI["blue"], "o"),
    "B4_fixed_interval": ("B4 fixed-interval re-obs.", OI["sky"], "^"),
    "M5_evidence_value": ("M5 proposed (analytic)", "#000000", "p"),
    "M6_calibrated_gate": ("M6 proposed (calibrated)", OI["green"], "P"),
}
VARIANTS = [
    ("variant:nominal", "nominal"),
    ("variant:delay_drift", "delay + drift"),
    ("variant:plan_changed", "plan changed"),
    ("variant:approval_stale", "approval stale"),
    ("variant:evidence_defect", "evidence defect"),
]
ABLATIONS = [
    ("M5_evidence_value", "M5  full model"),
    ("A1_no_delay_aware", "A1  $-$ delay-awareness"),
    ("A2_no_semantic_support", "A2  $-$ semantic support (L2)"),
    ("A4_no_reobserve", "A4  $-$ re-observation"),
    ("A3_hard_overridable", "A3  hard constraints overridable"),
]


def style() -> None:
    plt.rcParams.update(
        {
            "font.family": "serif",
            "font.serif": ["Times New Roman", "STIXGeneral", "DejaVu Serif"],
            "mathtext.fontset": "stix",
            "font.size": 7.5,
            "axes.titlesize": 8,
            "axes.labelsize": 8,
            "xtick.labelsize": 7,
            "ytick.labelsize": 7,
            "legend.fontsize": 6.8,
            "axes.linewidth": 0.6,
            "axes.edgecolor": INK,
            "axes.labelcolor": INK,
            "text.color": INK,
            "xtick.color": INK,
            "ytick.color": INK,
            "xtick.major.size": 2.4,
            "ytick.major.size": 2.4,
            "xtick.major.width": 0.6,
            "ytick.major.width": 0.6,
            "xtick.direction": "out",
            "ytick.direction": "out",
            "grid.color": "#D5D5D5",
            "grid.linewidth": 0.4,
            "legend.frameon": False,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "savefig.dpi": 600,
        }
    )


def load(d: Path, extra: Path | None = None) -> dict:
    out = {}
    for name in ("results", "risk_coverage", "risk_matched_comparison", "sensitivity", "reobserve_regime_map"):
        src = d / f"{name}.json"
        if extra is not None and not src.exists():
            src = extra / f"{name}.json"
        out[name] = json.loads(src.read_text(encoding="utf-8")) if src.exists() else None
    return out


def save(fig, out: Path, stem: str, preview_dpi: int) -> None:
    fig.savefig(out / f"{stem}.pdf")
    fig.savefig(out / f"{stem}.png", dpi=600)
    (out / "preview").mkdir(exist_ok=True)
    fig.savefig(out / "preview" / f"{stem}.png", dpi=preview_dpi)
    plt.close(fig)


# --------------------------------------------------------------------------- Fig. 1
def rbox(ax, x, y, w, h, fc="#FFFFFF", ec=INK, lw=0.7, r=0.045, ls="-", z=2, alpha=1.0):
    p = FancyBboxPatch(
        (x, y), w, h,
        boxstyle=f"round,pad=0,rounding_size={r}",
        fc=fc, ec=ec, lw=lw, ls=ls, zorder=z, alpha=alpha,
    )
    ax.add_patch(p)
    return p


def arr(ax, p0, p1, color=INK, ls="-", lw=0.75, ms=5.5, z=3):
    a = FancyArrowPatch(
        p0, p1, arrowstyle="-|>", mutation_scale=ms, color=color, lw=lw, linestyle=ls,
        shrinkA=0, shrinkB=0, zorder=z, joinstyle="miter", capstyle="butt",
    )
    ax.add_patch(a)
    return a


def fig_gate(art: dict, out: Path, preview_dpi: int) -> None:
    res = art["results"]
    b2 = res["B2_static_plan_time"]["test"]["unsafe_release_rate"]
    b3 = res["B3_dynamic_shield"]["test"]["unsafe_release_rate"]
    W, H = 7.16, 2.62
    fig = plt.figure(figsize=(W, H))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(0, H)
    ax.set_aspect("equal")
    ax.axis("off")

    def header(x, s):
        ax.text(x, 2.53, s, fontsize=7.6, fontweight="bold", va="center", ha="left")

    header(0.02, "(a)  Evidence ages between approval and execution")
    header(3.10, "(b)  Four layers re-verified at $t_e$")
    header(5.22, "(c)  Three states, not two")

    # ---- (a) timeline -----------------------------------------------------
    y0 = 1.40
    t_obs, t_a, t_e = 0.36, 1.10, 2.15
    ax.plot([0.08, 2.50], [y0, y0], color=INK, lw=0.7, zorder=2)
    arr(ax, (2.43, y0), (2.52, y0), lw=0.7, ms=5)
    ax.text(2.52, y0 - 0.075, "time", fontsize=6.5, ha="right", va="top", color=GREY)
    for t, lab in ((t_obs, "$t_{obs}$"), (t_a, "$t_a$"), (t_e, "$t_e$")):
        ax.plot([t, t], [y0 - 0.035, y0 + 0.035], color=INK, lw=0.8, zorder=4)
        ax.text(t, y0 - 0.06, lab, fontsize=7.2, ha="center", va="top", zorder=6,
                bbox=dict(fc="white", ec="none", pad=0.4))
    cone = Polygon([(t_obs, y0), (t_e, y0 + 0.38), (t_e, y0 - 0.38)], closed=True,
                   fc=OI["blue"], ec="none", alpha=0.10, zorder=1)
    ax.add_patch(cone)
    ax.plot([t_obs, t_e, t_e], [y0, y0 + 0.38, y0 - 0.38], color=OI["blue"], lw=0.5,
            ls=(0, (3, 2)), alpha=0.55, zorder=1.5)
    rng = np.random.default_rng(20260815)
    px = t_e + rng.normal(0, 0.030, 60)
    py = y0 + rng.normal(0.00, 0.100, 60)
    ax.scatter(px, py, s=2.6, color=OI["blue"], alpha=0.75, lw=0, zorder=3)
    zone = Circle((t_e, y0 + 0.21), 0.155, fc="none", ec=OI["green"], lw=0.9, ls=(0, (2.5, 1.5)), zorder=4)
    ax.add_patch(zone)
    ax.text(t_e + 0.235, y0 + 0.21, "work\nzone", fontsize=6.3, color=OI["green"], ha="left", va="center",
            linespacing=1.05)
    ax.text(1.60, y0 - 0.21, "drift  $\\cdot$  plan edit  $\\cdot$  permit lapse", fontsize=6.2,
            style="italic", color=GREY, ha="center", va="center")

    for xc, wdt, lines in (
        (t_obs, 0.60, ("observation", "evidence hash")),
        (t_a, 0.86, ("approval at $t_a$", "binds plan, hashes")),
        (t_e, 0.70, ("execution at $t_e$",)),
    ):
        yb, hb = 1.93, 0.33
        rbox(ax, xc - wdt / 2, yb, wdt, hb, fc="#F4F4F4", lw=0.6)
        n = len(lines)
        for k, s in enumerate(lines):
            yy = yb + hb / 2 + (0.072 if n == 2 else 0) - k * 0.144
            ax.text(xc, yy, s, fontsize=6.3, ha="center", va="center")
        ax.plot([xc, xc], [y0 + 0.03, yb], color=INK, lw=0.55, zorder=1.5)

    rbox(ax, 0.70, 0.52, 0.82, 0.38, fc="#FBE4DA", ec=OI["vermillion"], lw=0.75)
    ax.text(1.11, 0.79, "checked at $t_a$  (B2)", fontsize=6.4, ha="center", va="center", fontweight="bold")
    ax.text(1.11, 0.635, f"unsafe release {b2:.3f}", fontsize=6.8, ha="center", va="center", color=OI["vermillion"],
            fontweight="bold")
    arr(ax, (t_a, y0 - 0.07), (1.11, 0.905), color=OI["vermillion"], lw=0.7, ms=5)
    rbox(ax, 1.78, 0.52, 0.82, 0.38, fc="#DCEBF7", ec=OI["blue"], lw=0.75)
    ax.text(2.19, 0.79, "re-verified at $t_e$  (B3)", fontsize=6.4, ha="center", va="center", fontweight="bold")
    ax.text(2.19, 0.635, f"unsafe release {b3:.3f}", fontsize=6.8, ha="center", va="center", color=OI["blue"],
            fontweight="bold")
    arr(ax, (t_e, y0 - 0.07), (2.19, 0.905), color=OI["blue"], lw=0.7, ms=5)

    # ---- (b) layered gate -------------------------------------------------
    x0, wb, hb = 3.30, 1.30, 0.30
    layers = [
        ("L1", "Citation truth", "SHA-256 vs. registry version"),
        ("L2", "Semantic support", "text supports this action"),
        ("L3", "Applicability", "version, jurisdiction, scope"),
        ("L4", "Authorization", "mandate + permit window"),
    ]
    ys = [1.90, 1.52, 1.14, 0.76]
    for (tag, title, sub), yb in zip(layers, ys):
        rbox(ax, x0, yb, wb, hb, fc="#FAFAFA", lw=0.65)
        ax.add_patch(Rectangle((x0, yb), 0.055, hb, fc=OI["blue"], ec="none", zorder=3, alpha=0.85))
        ax.text(x0 + 0.10, yb + hb - 0.085, tag, fontsize=6.8, fontweight="bold", ha="left", va="center",
                color=OI["blue"])
        ax.text(x0 + 0.225, yb + hb - 0.085, title, fontsize=6.8, fontweight="bold", ha="left", va="center")
        ax.text(x0 + 0.10, yb + 0.085, sub, fontsize=6.2, ha="left", va="center", color="#3A3A3A")
    for ya, yb_ in zip(ys[:-1], ys[1:]):
        arr(ax, (x0 + wb / 2, ya), (x0 + wb / 2, yb_ + hb), lw=0.65, ms=5)
        ax.text(x0 + wb / 2 + 0.05, (ya + yb_ + hb) / 2, "pass", fontsize=6.2, color=GREY, ha="left", va="center")
    rbox(ax, x0, 0.21, wb, 0.40, fc="#DDF0EA", ec=OI["green"], lw=0.8)
    arr(ax, (x0 + wb / 2, ys[3]), (x0 + wb / 2, 0.615), lw=0.65, ms=5)
    ax.text(x0 + wb / 2 + 0.05, 0.685, "sufficient", fontsize=6.2, color=GREY, ha="left", va="center")
    ax.text(x0 + wb / 2, 0.525, "DISPATCH", fontsize=7, fontweight="bold", ha="center", va="center",
            color="#007052")
    ax.text(x0 + wb / 2, 0.375, "certificate binds action,", fontsize=6.2, ha="center", va="center")
    ax.text(x0 + wb / 2, 0.295, "evidence, approval, window", fontsize=6.2, ha="center", va="center")

    xb = 4.72
    ax.plot([xb, xb], [ys[3] + hb / 2, ys[0] + hb / 2], color=INK, lw=0.7, zorder=2)
    for yb in ys:
        ax.plot([x0 + wb, xb], [yb + hb / 2, yb + hb / 2], color=INK, lw=0.7, zorder=2)
    arr(ax, (xb, ys[0] + hb / 2), (5.24, 2.02), lw=0.75)
    arr(ax, (xb, 1.50), (5.24, 1.41), lw=0.75)
    arr(ax, (xb, ys[3] + hb / 2), (5.24, 0.80), lw=0.75)
    ax.text(4.98, 1.525, "evidence gap", fontsize=6.2, ha="center", va="bottom")
    ax.text(4.80, 0.945, "discretion", fontsize=6.2, ha="center", va="bottom")

    # ---- (c) outcomes -----------------------------------------------------
    xc, wc = 5.24, 1.88
    rbox(ax, xc, 1.84, wc, 0.36, fc="#FBE4DA", ec=OI["vermillion"], lw=0.85)
    ax.text(xc + 0.09, 2.10, "DENY", fontsize=7, fontweight="bold", ha="left", va="center", color="#A83B00")
    ax.text(xc + 0.09, 1.955, "hard violation", fontsize=6.3, ha="left", va="center")
    ax.text(xc + wc - 0.08, 1.955, "cannot be overridden", fontsize=6.2, ha="right", va="center",
            color=OI["vermillion"], style="italic")

    rbox(ax, xc, 1.10, wc, 0.62, fc="#FDF0D5", ec="#B87800", lw=0.85)
    ax.text(xc + 0.09, 1.60, "EVIDENCE INSUFFICIENT", fontsize=7, fontweight="bold", ha="left", va="center",
            color="#7A5300")
    ax.text(xc + 0.09, 1.435, "content gap  $\\rightarrow$  re-approve", fontsize=6.3, ha="left", va="center")
    ax.text(xc + 0.09, 1.285, "currency gap  $\\rightarrow$  re-observe,", fontsize=6.3, ha="left", va="center")
    ax.text(xc + 0.09, 1.165, "re-approve or hold (chosen on cost)", fontsize=6.3, ha="left", va="center")

    rbox(ax, xc, 0.62, wc, 0.36, fc="#DCEBF7", ec=OI["blue"], lw=0.85)
    ax.text(xc + 0.09, 0.88, "HUMAN", fontsize=7, fontweight="bold", ha="left", va="center", color="#004C75")
    ax.text(xc + 0.09, 0.735, "lawful discretion, proper authority", fontsize=6.3, ha="left", va="center")

    fb = OI["green"]
    dash = (0, (3.5, 2))
    ax.plot([xc, 5.06, 5.06], [1.16, 1.16, 0.09], color=fb, lw=0.7, ls=dash, zorder=1.6)
    ax.plot([5.06, t_obs], [0.09, 0.09], color=fb, lw=0.7, ls=dash, zorder=1.6)
    arr(ax, (t_obs, 0.09), (t_obs, 1.925), color=fb, lw=0.7, ls=dash, ms=5.5, z=1.6)
    ax.text(1.56, 0.345, "re-observe  $\\Rightarrow$  new evidence hash", fontsize=6.2, style="italic",
            color="#006B4F", ha="center", va="center")
    ax.text(1.56, 0.215, "$\\Rightarrow$  approval binding invalidated  $\\Rightarrow$  re-approval", fontsize=6.2,
            style="italic", color="#006B4F", ha="center", va="center")

    save(fig, out, "fig1_gate", preview_dpi)


# --------------------------------------------------------------------------- Fig. 1 (EA)
def fig_gate_ea(art: dict, out: Path, preview_dpi: int) -> None:
    res = art["results"]
    b2 = res["B2_static_plan_time"]["test"]["unsafe_release_rate"]
    b3 = res["B3_dynamic_shield"]["test"]["unsafe_release_rate"]
    W, H = 6.0, 2.55
    fig = plt.figure(figsize=(W, H))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(0, H)
    ax.set_aspect("equal")
    ax.axis("off")

    def head(x, s):
        ax.text(x, 2.45, s, fontsize=8.0, fontweight="bold", va="center", ha="left")

    head(0.02, "(a)  Evidence ages")
    head(2.12, "(b)  Four layers")
    head(4.12, "(c)  Three outlets")

    # ---- (a) timeline ----------------------------------------------------
    y0 = 1.12
    t_obs, t_a, t_e = 0.30, 0.92, 1.55
    ax.plot([0.10, 1.82], [y0, y0], color=INK, lw=0.8, zorder=2)
    arr(ax, (1.76, y0), (1.84, y0), lw=0.8, ms=5)
    for t, lab in ((t_obs, "$t_{obs}$"), (t_a, "$t_a$"), (t_e, "$t_e$")):
        ax.plot([t, t], [y0 - 0.035, y0 + 0.035], color=INK, lw=0.9, zorder=4)
        ax.text(t, y0 - 0.085, lab, fontsize=7.2, ha="center", va="top", zorder=6,
                bbox=dict(fc="white", ec="none", pad=0.3))
    cone = Polygon([(t_obs, y0), (t_e, y0 + 0.32), (t_e, y0 - 0.32)], closed=True,
                   fc=OI["blue"], ec="none", alpha=0.10, zorder=1)
    ax.add_patch(cone)
    rng = np.random.default_rng(20260815)
    ax.scatter(t_e + rng.normal(0, 0.028, 45), y0 + rng.normal(0, 0.090, 45),
               s=2.8, color=OI["blue"], alpha=0.8, lw=0, zorder=3)
    zone = Circle((t_e, y0 + 0.18), 0.125, fc="none", ec=OI["green"], lw=0.9, ls=(0, (2.5, 1.5)), zorder=4)
    ax.add_patch(zone)
    ax.text(1.70, y0 + 0.18, "work\nzone", fontsize=6.8, color=OI["green"], ha="left", va="center",
            linespacing=1.05)
    ax.text(0.95, 0.82, "drift  $\cdot$  plan edit  $\cdot$  permit lapse", fontsize=7.0,
            style="italic", color=GREY, ha="center", va="center")

    for xc, wdt, lines in (
        (t_obs, 0.50, ("observe", "+ hash")),
        (t_a, 0.58, ("approval", "at $t_a$")),
        (t_e, 0.55, ("execute", "at $t_e$")),
    ):
        yb, hb = 1.68, 0.40
        rbox(ax, xc - wdt / 2, yb, wdt, hb, fc="#F4F4F4", lw=0.6)
        for k, line in enumerate(lines):
            ax.text(xc, yb + hb / 2 + (0.075 if len(lines) == 2 else 0) - k * 0.15,
                    line, fontsize=6.8, ha="center", va="center")
        ax.plot([xc, xc], [y0 + 0.035, yb], color=INK, lw=0.55, zorder=1.5)

    rbox(ax, 0.10, 0.28, 1.72, 0.42, fc="#EAF4EA", ec=OI["green"], lw=0.8)
    ax.text(0.96, 0.56, "approved at $t_a$ $\\neq$ valid at $t_e$", fontsize=7.4, ha="center", va="center",
            fontweight="bold", color="#006B4F")
    ax.text(0.96, 0.40, f"unsafe release: B2 {b2:.3f} $\\rightarrow$ B3 {b3:.3f}", fontsize=6.9,
            ha="center", va="center", color="#006B4F")

    # ---- (b) layered gate ------------------------------------------------
    x0, wb, hb = 2.22, 1.58, 0.34
    layers = [
        ("L1", "citation truth"),
        ("L2", "semantic support"),
        ("L3", "applicability"),
        ("L4", "authorization"),
    ]
    ys = [1.92, 1.52, 1.12, 0.72]
    for (tag, title), yb in zip(layers, ys):
        rbox(ax, x0, yb, wb, hb, fc="#FAFAFA", lw=0.65)
        ax.add_patch(Rectangle((x0, yb), 0.06, hb, fc=OI["blue"], ec="none", zorder=3, alpha=0.85))
        ax.text(x0 + 0.12, yb + hb / 2, tag, fontsize=7.0, fontweight="bold", ha="left", va="center",
                color=OI["blue"])
        ax.text(x0 + 0.40, yb + hb / 2, title, fontsize=7.0, fontweight="bold", ha="left", va="center")
    for ya, yb_ in zip(ys[:-1], ys[1:]):
        arr(ax, (x0 + wb / 2, ya), (x0 + wb / 2, yb_ + hb), lw=0.65, ms=5)
    rbox(ax, x0, 0.24, wb, 0.34, fc="#DDF0EA", ec=OI["green"], lw=0.8)
    arr(ax, (x0 + wb / 2, ys[3]), (x0 + wb / 2, 0.58), lw=0.65, ms=5)
    ax.text(x0 + wb / 2, 0.41, "DISPATCH", fontsize=7.2, fontweight="bold", ha="center", va="center",
            color="#007052")

    # ---- (c) outcomes ----------------------------------------------------
    xc, wc = 4.22, 1.62
    rbox(ax, xc, 1.68, wc, 0.42, fc="#FBE4DA", ec=OI["vermillion"], lw=0.85)
    ax.text(xc + wc / 2, 1.97, "DENY", fontsize=7.4, fontweight="bold", ha="center", va="center", color="#A83B00")
    ax.text(xc + wc / 2, 1.79, "hard violation", fontsize=6.8, ha="center", va="center")

    rbox(ax, xc, 1.06, wc, 0.42, fc="#FDF0D5", ec="#B87800", lw=0.85)
    ax.text(xc + wc / 2, 1.35, "INSUFFICIENT", fontsize=7.2, fontweight="bold", ha="center", va="center",
            color="#7A5300")
    ax.text(xc + wc / 2, 1.17, "evidence gap", fontsize=6.8, ha="center", va="center")

    rbox(ax, xc, 0.44, wc, 0.42, fc="#DCEBF7", ec=OI["blue"], lw=0.85)
    ax.text(xc + wc / 2, 0.73, "HUMAN", fontsize=7.4, fontweight="bold", ha="center", va="center", color="#004C75")
    ax.text(xc + wc / 2, 0.55, "lawful discretion", fontsize=6.8, ha="center", va="center")

    save(fig, out, "fig1_gate_ea", preview_dpi)


# --------------------------------------------------------------------------- Fig. 2
def fig_envelope(art: dict, out: Path, preview_dpi: int) -> None:
    res, rc, rm = art["results"], art["risk_coverage"], art["risk_matched_comparison"]
    fig, (ax, bx) = plt.subplots(1, 2, figsize=(7.16, 2.75), gridspec_kw=dict(width_ratios=[1.0, 1.0]))
    fig.subplots_adjust(left=0.068, right=0.988, top=0.925, bottom=0.18, wspace=0.26)

    floor = min(min(p["unsafe_release_rate"] for p in rc[s]) for s in ("B0_rule_only", "B1_naive_rag"))
    ax.axhspan(0, floor, color="#DCDCDC", lw=0, zorder=0)
    ax.annotate("no rule-only or citation-only setting\nfalls below 0.010",
                xy=(0.335, floor), xytext=(0.40, 0.255), fontsize=6.3, color=GREY, ha="center", va="bottom",
                linespacing=1.25, arrowprops=dict(arrowstyle="-|>", color=GREY, lw=0.5, mutation_scale=5,
                                                  shrinkA=0, shrinkB=0))
    for target in (0.02, 0.05):
        ax.axhline(target, color="#8A8A8A", lw=0.55, ls=(0, (4, 2.5)), zorder=1)
    ax.text(0.505, 0.0565, "target 0.05", fontsize=6.3, color=GREY, ha="right", va="bottom",
            bbox=dict(fc="white", ec="none", alpha=0.75, pad=0.25))
    ax.text(0.505, 0.0265, "target 0.02", fontsize=6.3, color=GREY, ha="right", va="bottom",
            bbox=dict(fc="white", ec="none", alpha=0.75, pad=0.25))
    order = ["B2_static_plan_time", "B0_rule_only", "B1_naive_rag", "B3_dynamic_shield", "B4_fixed_interval",
             "M5_evidence_value", "M6_calibrated_gate"]
    for key in order:
        lab, col, mk = SYS[key]
        pts = rc[key]
        xs = [p["valid_action_coverage"] for p in pts]
        ys = [p["unsafe_release_rate"] for p in pts]
        lw = 1.15 if key.startswith("M") or key == "B3_dynamic_shield" else 0.9
        ax.plot(xs, ys, color=col, lw=lw, marker=mk, ms=2.9 if mk == "D" else 3.3, mec=col, mfc=col,
                label=lab, zorder=4 if key.startswith("M") else 3)
    ax.set_xlim(0.05, 0.70)
    ax.set_ylim(0, 0.55)
    ax.set_xticks([0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7])
    ax.set_yticks([0, 0.1, 0.2, 0.3, 0.4, 0.5])
    ax.grid(True, zorder=0)
    ax.set_axisbelow(True)
    ax.set_xlabel("valid-action coverage")
    ax.set_ylabel("unsafe-release rate")
    ax.legend(loc="upper left", bbox_to_anchor=(0.015, 0.99), ncol=1, handlelength=1.5, handletextpad=0.5,
              borderaxespad=0.0, labelspacing=0.25)

    # ---- (b) zoom on the low-risk region
    xlo, xhi, yhi = 0.25, 0.70, 0.050
    bx.axhline(0.02, color="#8A8A8A", lw=0.55, ls=(0, (4, 2.5)), zorder=1)
    bx.axhline(0.05, color="#8A8A8A", lw=0.55, ls=(0, (4, 2.5)), zorder=1)
    bx.axhline(0.0, color=INK, lw=0.6, zorder=2)
    for key in ("B3_dynamic_shield", "B4_fixed_interval", "M5_evidence_value", "M6_calibrated_gate"):
        lab, col, mk = SYS[key]
        pts = [p for p in rc[key] if xlo <= p["valid_action_coverage"] <= xhi]
        xs = [p["valid_action_coverage"] for p in pts]
        ys = [min(p["unsafe_release_rate"], yhi * 1.04) for p in pts]
        bx.plot(xs, ys, color=col, lw=1.15, marker=mk, ms=3.3, mec=col, mfc=col, label=lab.split(" ", 1)[0],
                zorder=4)
    ring = None
    for key in ("B3_dynamic_shield", "B4_fixed_interval", "M6_calibrated_gate"):
        t = res[key]["test"]
        ring, = bx.plot([t["valid_action_coverage"]], [t["unsafe_release_rate"]], marker="o", ms=8.5, mfc="none",
                        mec=SYS[key][1], mew=1.0, ls="none", zorder=5)
    # knob values along the tuned guard's curve
    offs = {0.5: (5, 1.5, "left"), 0.6: (5, 3.0, "left"), 0.8: (-5, 3.5, "right"), 0.9: (4.5, -6.5, "left"),
            0.95: (-1, -7.5, "right")}
    for p in rc["B3_dynamic_shield"]:
        v = p["value"]
        if v not in offs or not xlo <= p["valid_action_coverage"] <= xhi:
            continue
        dx, dy, ha = offs[v]
        bx.annotate(f"{v:g}", (p["valid_action_coverage"], p["unsafe_release_rate"]), textcoords="offset points",
                    xytext=(dx, dy), fontsize=6, color=OI["blue"], ha=ha, va="center")
    star = None
    star_rows = [
        ("M5_evidence_value", "left", 0.0, -0.0028),
        ("B4_fixed_interval", "right", -0.005, -0.0032),
        ("B3_dynamic_shield", "right", 0.005, 0.0024),
        ("M6_calibrated_gate", "left", 0.005, -0.0028),
    ]
    for key, side, dx, dy in star_rows:
        row = next((r for r in rm if r["system"] == key and r["risk_target"] == 0.0), None)
        if not row or not row.get("feasible"):
            continue
        star, = bx.plot([row["valid_action_coverage"]], [row["unsafe_release_rate"]], marker="*", ms=9.5,
                        mec="#8A6500", mfc="#F5C518", ls="none", zorder=6)
        x, y = row["valid_action_coverage"], row["unsafe_release_rate"]
        va = "bottom" if dy > 0 else "top"
        bx.text(x + dx, y + dy, f"{x:.3f}", fontsize=6.3, ha=side, va=va, color="#7A5300",
                fontweight="bold")
    bx.set_xlim(xlo, xhi)
    bx.set_ylim(-0.0072, yhi)
    bx.set_xticks([0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70])
    bx.set_xticklabels(["0.25", "", "0.35", "", "0.45", "", "0.55", "", "0.65", ""])
    bx.set_yticks([0, 0.01, 0.02, 0.03, 0.04, 0.05])
    bx.grid(True, zorder=0)
    bx.set_axisbelow(True)
    bx.set_xlabel("valid-action coverage")
    bx.set_ylabel("unsafe-release rate")
    handles, labels = bx.get_legend_handles_labels()
    bx.legend(handles + [ring, star],
              labels + ["dev-selected point", "zero-observed unsafe"],
              loc="upper left", bbox_to_anchor=(0.0, 1.005), ncol=2, handlelength=1.3, handletextpad=0.35,
              labelspacing=0.25, columnspacing=1.0, borderaxespad=0.0)
    ax.text(-0.085, 1.035, "(a)", transform=ax.transAxes, fontsize=8, fontweight="bold", ha="left", va="bottom")
    bx.text(-0.125, 1.035, "(b)", transform=bx.transAxes, fontsize=8, fontweight="bold", ha="left", va="bottom")
    save(fig, out, "fig2_envelope", preview_dpi)


# --------------------------------------------------------------------------- Fig. 3
def fig_variants(art: dict, out: Path, preview_dpi: int) -> None:
    res = art["results"]
    g2 = res["B2_static_plan_time"]["grouped"]
    g3 = res["B3_dynamic_shield"]["grouped"]
    fig, axes = plt.subplots(1, 2, figsize=(3.5, 2.30))
    fig.subplots_adjust(left=0.235, right=0.985, top=0.90, bottom=0.27, wspace=0.20)
    y = np.arange(len(VARIANTS))[::-1]
    for ax, metric, xlabel, lo, hi, ticks in (
        (axes[0], "unsafe_release_rate", "unsafe-release rate", -0.21, 0.65, [0, 0.2, 0.4, 0.6]),
        (axes[1], "valid_action_coverage", "valid-action coverage", -0.27, 1.24, [0, 0.5, 1.0]),
    ):
        a = [g2[k][metric] for k, _ in VARIANTS]
        b = [g3[k][metric] for k, _ in VARIANTS]
        for yi, va, vb in zip(y, a, b):
            ax.plot([va, vb], [yi, yi], color="#BDBDBD", lw=1.0, zorder=1)
            ax.text(va - 0.016, yi + 0.20, f"{va:.3f}", fontsize=6.2, color=OI["vermillion"], ha="right",
                    va="bottom")
            ax.text(vb + 0.012, yi - 0.17, f"{vb:.3f}", fontsize=6.2, color=OI["blue"], ha="left", va="top")
        ax.scatter(a, y, s=15, color=OI["vermillion"], marker="v", zorder=3, label="B2: plan-time check")
        ax.scatter(b, y, s=15, color=OI["blue"], marker="o", zorder=3, label="B3: execution-time re-check")
        ax.axvline(0, color=INK, lw=0.6, zorder=2)
        ax.set_xlim(lo, hi)
        ax.set_ylim(-0.62, len(VARIANTS) - 0.45)
        ax.set_yticks(y)
        ax.set_xticks(ticks)
        ax.grid(True, axis="x", zorder=0)
        ax.set_axisbelow(True)
        ax.set_xlabel(xlabel, labelpad=1.5)
        ax.spines["bottom"].set_bounds(0, ticks[-1])
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        ax.tick_params(axis="y", length=0)
    axes[0].set_yticklabels([lab for _, lab in VARIANTS], fontsize=6.9)
    axes[1].set_yticklabels([])
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", bbox_to_anchor=(0.58, 0.005), ncol=2, frameon=False,
               fontsize=6.5, handlelength=1.0, handletextpad=0.3, columnspacing=1.8)
    axes[0].text(-0.44, 1.03, "(a)", transform=axes[0].transAxes, fontsize=8, fontweight="bold",
                 va="bottom")
    axes[1].text(-0.045, 1.03, "(b)", transform=axes[1].transAxes, fontsize=8, fontweight="bold",
                 va="bottom")
    save(fig, out, "fig3_variants", preview_dpi)


# --------------------------------------------------------------------------- Fig. 4
def fig_ablation(art: dict, out: Path, preview_dpi: int) -> None:
    r = art["results"]
    m5 = r["M5_evidence_value"]["test"]["unsafe_release_rate"]
    fig, ax = plt.subplots(figsize=(3.5, 1.78))
    fig.subplots_adjust(left=0.405, right=0.975, top=0.955, bottom=0.215)
    y = np.arange(len(ABLATIONS))[::-1]
    for yi, (key, lab) in zip(y, ABLATIONS):
        t = r[key]["test"]
        ci = r[key]["test_ci95"]["unsafe_release_rate"]
        v = t["unsafe_release_rate"]
        col = INK if key.startswith("M5") else OI["purple"]
        ax.plot([max(ci["lo"], 0.0), ci["hi"]], [yi, yi], color=col, lw=0.9, zorder=2, solid_capstyle="butt")
        ax.plot([v], [yi], marker="D" if key.startswith("M5") else "o", ms=3.4, color=col, zorder=3)
        ratio = v / m5 if m5 > 0 else float("inf")
        if key.startswith("M5"):
            note = "reference"
        elif ratio >= 1.5:
            note = f"${ratio:.0f}\\times$"
        else:
            note = f"${ratio:.1f}\\times$"
        ax.text(max(ci["hi"], 0.012) + 0.006, yi, note, fontsize=5.7, va="center", ha="left",
                color=col if ratio >= 1.5 else GREY)
    ax.axvline(m5, color=INK, lw=0.55, ls=(0, (3, 2)), zorder=1)
    ax.set_yticks(y)
    ax.set_yticklabels([lab for _, lab in ABLATIONS], fontsize=6.1)
    ax.set_ylim(-0.6, len(ABLATIONS) - 0.4)
    ax.set_xlim(-0.004, 0.50)
    ax.set_xticks([0, 0.1, 0.2, 0.3, 0.4])
    ax.set_xlabel("unsafe-release rate (95\\% CI)", labelpad=1.5)
    ax.grid(True, axis="x")
    ax.set_axisbelow(True)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.tick_params(axis="y", length=0)
    save(fig, out, "fig4_ablation", preview_dpi)


# --------------------------------------------------------------------------- Fig. 5
def fig_delay(art: dict, out: Path, preview_dpi: int) -> None:
    sens = art["sensitivity"]["expected_approval_delay_s"]
    fig, ax = plt.subplots(figsize=(3.5, 2.15))
    fig.subplots_adjust(left=0.145, right=0.845, top=0.94, bottom=0.225)
    x = [row["value"] for row in sens]
    cov = [row["valid_action_coverage"] for row in sens]
    cost = [row["mean_total_cost"] for row in sens]
    ax.axvspan(600, 1500, color="#EDEDED", lw=0, zorder=0)
    ax.text(945, 0.272, "default 600–1500 s", fontsize=6.3, color=GREY, ha="center", va="bottom")
    ax.set_xscale("log", base=2)
    ax.plot(x, cov, color=OI["blue"], lw=1.2, marker="o", ms=3.3, zorder=3, clip_on=False)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{v:g}" for v in x])
    ax.minorticks_off()
    ax.set_xlim(255, 8500)
    ylo = math.floor((min(cov) - 0.03) * 20.0) / 20.0
    yhi = math.ceil((max(cov) + 0.04) * 20.0) / 20.0
    ax.set_ylim(ylo, yhi)
    ax.set_yticks(np.arange(math.ceil(ylo * 10) / 10, yhi + 1e-9, 0.1))
    ax.set_xlabel("expected approval delay (s, log scale)")
    ax.set_ylabel("valid-action coverage", color=OI["blue"])
    ax.tick_params(axis="y", colors=OI["blue"])
    ax.grid(True, zorder=0)
    ax.set_axisbelow(True)
    ax2 = ax.twinx()
    ax2.plot(x, cost, color=OI["vermillion"], lw=1.0, ls=(0, (4, 2)), marker="s", ms=2.9, zorder=3, clip_on=False)
    clo = math.floor(min(cost)) - 1
    chi = math.ceil(max(cost)) + 1
    ax2.set_ylim(clo, chi)
    ax2.set_yticks(np.arange(clo + 1, chi, 2))
    ax2.set_ylabel("total cost", color=OI["vermillion"])
    ax2.tick_params(axis="y", colors=OI["vermillion"], labelsize=7.0)
    ax2.spines["right"].set_color(OI["vermillion"])
    ax.spines["left"].set_color(OI["blue"])
    for a in (ax, ax2):
        a.spines["top"].set_visible(False)
    box = dict(boxstyle="square,pad=0.12", fc="white", ec="none", alpha=0.85)
    offs = {0: (4, -6, "left", "top"), 1: (5, 5, "left", "bottom"), 2: (-4, -7, "right", "top"),
            3: (-4, -6, "right", "top"), 4: (-4, -6, "right", "top")}
    for i, (xi, yi) in enumerate(zip(x, cov)):
        dx, dy, ha, va = offs.get(i, offs[0])
        ax.annotate(f"{yi:.3f}", (xi, yi), textcoords="offset points", xytext=(dx, dy), fontsize=6.2,
                    color=OI["blue"], ha=ha, va=va, bbox=box, zorder=5)
    span = yhi - ylo
    ax.text(600, cov[0] + 0.012, "coverage", fontsize=6.9, color=OI["blue"], fontweight="bold", ha="left",
            va="bottom")
    ax.text(600, ylo + (cost[1] + 1.6 - clo) / (chi - clo) * span, "cost", fontsize=6.9, color=OI["vermillion"],
            fontweight="bold", ha="left", va="center")
    ax.texts[0].set_y(ylo + 0.035 * span)
    save(fig, out, "fig5_delay", preview_dpi)


# --------------------------------------------------------------------------- Fig. 6
def fig_regime(art: dict, out: Path, preview_dpi: int) -> None:
    reg = art["reobserve_regime_map"]
    fig, bx = plt.subplots(figsize=(3.5, 2.05))
    fig.subplots_adjust(left=0.215, right=0.86, top=0.925, bottom=0.155)
    lm = sorted({row["loss_missed_window"] for row in reg})
    oc = sorted({row["observation_cost"] for row in reg})
    grid = np.array([[next(r["mean_reobserve"] for r in reg if r["loss_missed_window"] == a and r["observation_cost"] == c)
                      for c in oc] for a in lm])
    vmax = max(100 * grid.max(), 0.5) * 1.12
    cmap = matplotlib.colors.LinearSegmentedColormap.from_list("oi_blues", ["#EDF2F6", "#CFE3F2", "#5FA8D3", "#0B4F7C"])
    im = bx.imshow(grid * 100.0, cmap=cmap, vmin=0, vmax=vmax, aspect="auto", origin="lower")
    bx.set_xticks(np.arange(-0.5, len(oc), 1.0), minor=True)
    bx.set_yticks(np.arange(-0.5, len(lm), 1.0), minor=True)
    bx.grid(which="minor", color="white", lw=0.9)
    bx.tick_params(which="minor", length=0)
    for i in range(grid.shape[0]):
        for j in range(grid.shape[1]):
            v = grid[i, j]
            bx.text(j, i, "0" if v == 0 else f"{100 * v:.1f}", fontsize=5.9, ha="center", va="center",
                    color="white" if 100 * v > 0.55 * vmax else INK)
    di, dj = lm.index(20.0), oc.index(1.0)
    bx.add_patch(Rectangle((dj - 0.5, di - 0.5), 1, 1, fill=False, ec=OI["vermillion"], lw=1.4, zorder=5))
    cax = fig.add_axes([0.885, 0.155, 0.025, 0.77])
    cb = fig.colorbar(im, cax=cax)
    bx.set_xticks(range(len(oc)))
    bx.set_xticklabels([f"{c:g}" for c in oc])
    bx.set_yticks(range(len(lm)))
    bx.set_yticklabels([f"{a:g}" for a in lm])
    bx.set_xlabel("observation cost", labelpad=1.5)
    bx.set_ylabel("loss of a missed window $L_{\\mathrm{missed}}$", labelpad=2)
    bx.tick_params(length=0)
    for s in bx.spines.values():
        s.set_visible(False)
    cb.set_label("re-observation rate (%)", fontsize=6.2, labelpad=2)
    cb.ax.tick_params(labelsize=5.8, length=1.5, width=0.4)
    cb.outline.set_linewidth(0.4)
    bx.text(0.0, 1.045, "red frame: declared defaults", transform=bx.transAxes, fontsize=5.8,
            color=OI["vermillion"], va="bottom")
    save(fig, out, "fig6_regime", preview_dpi)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifacts", default="artifacts/evidence-gate-eval-xl")
    ap.add_argument("--out", default="papers/oceans2027/figures/v4")
    ap.add_argument("--extra", default=None, help="fallback directory for files not yet written by the main run")
    ap.add_argument("--preview-dpi", type=int, default=220)
    ap.add_argument("--only", nargs="*", default=None)
    args = ap.parse_args()
    style()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    art = load(Path(args.artifacts), Path(args.extra) if args.extra else None)
    (out / "figure_sources.json").write_text(
        json.dumps({"artifacts_dir": str(Path(args.artifacts)),
                    "n_test_decisions": art["results"]["M5_evidence_value"]["test"]["n_evaluations"]}, indent=2),
        encoding="utf-8")
    needs = {"fig1_gate": ["results"], "fig1_gate_ea": ["results"], "fig2_envelope": ["results", "risk_coverage", "risk_matched_comparison"],
             "fig3_variants": ["results"], "fig4_ablation": ["results"],
             "fig5_delay": ["sensitivity"], "fig6_regime": ["reobserve_regime_map"]}
    jobs = {
        "fig1_gate": lambda: fig_gate(art, out, args.preview_dpi),
        "fig1_gate_ea": lambda: fig_gate_ea(art, out, args.preview_dpi),
        "fig2_envelope": lambda: fig_envelope(art, out, args.preview_dpi),
        "fig3_variants": lambda: fig_variants(art, out, args.preview_dpi),
        "fig4_ablation": lambda: fig_ablation(art, out, args.preview_dpi),
        "fig5_delay": lambda: fig_delay(art, out, args.preview_dpi),
        "fig6_regime": lambda: fig_regime(art, out, args.preview_dpi),
    }
    for name, fn in jobs.items():
        if args.only and name not in args.only:
            continue
        if any(art[k] is None for k in needs[name]):
            print("skipped", name, "(input artifact not written yet)")
            continue
        try:
            fn()
        except FileNotFoundError as exc:
            print("skipped", name, "(missing input:", exc.filename, ")")
            continue
        print("wrote", name)


if __name__ == "__main__":
    main()
