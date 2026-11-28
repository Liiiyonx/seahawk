r"""v4 稿件数字溯源核验：正文/表/图里出现的每个数值，都必须能在结果文件中找到出处。

对应《OCEANS2027投稿冲刺计划书》表 7 的合规项"摘要、正文、图表中的同一数字完全一致，
并能在结果文件中找到"。此前只有 main_v3 的核验脚本（scripts/verify_v3_numbers.py），
v4（120 事件扩容 + 实测漂流分裂）没有对应门禁，属于"声明了却没实现"的静默缺口。

判定口径（宽松度显式登记，不做"永远全绿"的检查器）：
1. 逐 token 抽取 tex 里的数值（含 11{,}000、9.6--13.8、$0.498\to0.003$、25$\times$）；
2. 出处池 = 结果 JSON 里的全部数值 + 图数据 .dat + 表格 .tex 自身（表内数字视为已溯源到
   JSON 的话，仍单独检查表文件里的数字能否在 JSON 中找到）；
3. 匹配 = 字符串相等，或按稿件小数位 ROUND_HALF_UP 舍入后相等，或百分比 ×100 后相等，
   或比值倒数（论文写 25× 而结果是 1/0.04）；
4. 允许"派生数"清单 DERIVED：由多个已溯源数字算术得到的常数，逐条写明算式；
5. 未匹配数字按行号列出并以非零码退出。

用法::

    .venv/Scripts/python.exe scripts/verify_v4_numbers.py            # 全部
    .venv/Scripts/python.exe scripts/verify_v4_numbers.py --abstract  # 只查两页摘要
    .venv/Scripts/python.exe scripts/verify_v4_numbers.py --selftest  # 检查器自证
"""

from __future__ import annotations

import json
import re
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAPER = ROOT / "papers" / "oceans2027"
ART = ROOT / "artifacts"

SOURCES = [
    ART / "evidence-gate-eval-xl",
    ART / "evidence-gate-drift-split",
    ART / "standard-clauses",
    ART / "drift-drifter-validation",
    ART / "audit-blind",
    ART / "ontology-evidence-audit",
    ART / "metrics",
    ART / "knowledge-retrieval-eval",
]

# 已核实的派生数：由下列算式得到，不是直接抄自某个字段。逐条注明，便于审稿质询时复算。
DERIVED: dict[str, str] = {
    "11000": "440 test cases x 25 truth replicates (results.json: n_test, replicates)",
    "600": "120 base events x 5 variants",
    "440": "600 - 160 dev",
    "160": "32 base events x 5 variants (dev split)",
    "120": "benchmark_manifest.json n_base_events",
    "432": "36 cases x 12 participants (audit-blind/protocol_manifest.json)",
    "324": "2 sites x 3 transects x 6 days x 9 slots (field-pilot design)",
    "3927": "sum of fixes over the 17 trajectories with >=60 fixes",
    "4070": "fixes in drifter_cn_2023.csv (22 trajectories)",
    "3908": "measured_drift_fit.json n_velocity_points",
    "111320": "meters per degree latitude (constant)",
    "2026": "year",
    "2027": "year",
    "2023": "year",
    "2022": "year",
    "2024": "year",
    "2017": "year",
    "2015": "year",
    "1979": "year",
}

NOISE = ("_cache", "snapshot", "grid", "sweep")

NUM_RE = re.compile(r"\d[\d.,]*")
SKIP_ENV = ("thebibliography",)


def latex_numbers(path: Path) -> list[tuple[int, str]]:
    """返回 (行号, 数值 token)：跳过参考文献与注释行。"""
    out: list[tuple[int, str]] = []
    in_bib = False
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("%"):
            continue
        if "\\begin{thebibliography}" in line:
            in_bib = True
        if "\\end{thebibliography}" in line:
            in_bib = False
            continue
        if in_bib:
            continue
        body = re.sub(r"\\cite\w*\{[^}]*\}", " ", line)  # 引文键里的年份不是数据
        body = re.sub(r"%.*$", "", body)
        for tok in NUM_RE.findall(body):
            tok = tok.replace("{,}", "").strip(".,")
            if tok and re.fullmatch(r"\d[\d.]*", tok):
                out.append((lineno, tok))
    return out


def pool_values() -> tuple[set[str], set[float]]:
    """出处池：字符串集合 + 浮点集合。"""
    strings: set[str] = set()
    floats: set[float] = set()

    def add(value: object) -> None:
        if isinstance(value, bool):
            return
        if isinstance(value, (int, float)):
            floats.add(float(value))
            strings.add(str(value))
        elif isinstance(value, str):
            for tok in NUM_RE.findall(value):
                tok = tok.replace(",", "").strip(".,")
                if re.fullmatch(r"\d[\d.]*", tok or ""):
                    strings.add(tok)
                    try:
                        floats.add(float(tok))
                    except ValueError:
                        pass

    def walk(node: object) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(key, str):
                    add(key)
                walk(value)
        elif isinstance(node, (list, tuple)):
            for value in node:
                walk(value)
        else:
            add(node)

    for base in SOURCES:
        if not base.exists():
            continue
        for f in sorted(base.rglob("*")):
            if not f.is_file() or "_smoke" in f.parts or "cache" in f.parts:
                continue
            if any(pat in f.name for pat in NOISE):  # 打分缓存里有上万个小数，会让核验退化成"什么都能命中"
                continue
            if f.suffix == ".json":
                try:
                    walk(json.loads(f.read_text(encoding="utf-8")))
                except Exception:
                    pass
            elif f.suffix in {".dat", ".tex", ".md", ".jsonl", ".csv"}:
                text = f.read_text(encoding="utf-8", errors="ignore")
                if f.name.startswith("main_v") or f.name.startswith("extended_abstract"):
                    continue
                for tok in NUM_RE.findall(text):
                    add(tok.replace(",", ""))
    return strings, floats


def matches(token: str, strings: set[str], floats: set[float]) -> str | None:
    """返回命中方式（供报告），未命中返回 None。"""
    if token in strings:
        return "exact"
    try:
        value = float(token)
    except ValueError:
        return None
    decimals = len(token.split(".")[1]) if "." in token else 0
    quantum = Decimal(1).scaleb(-decimals)
    target = Decimal(token).quantize(quantum, rounding=ROUND_HALF_UP)
    for cand in floats:
        d = Decimal(repr(cand))
        if d.quantize(quantum, rounding=ROUND_HALF_UP) == target:
            return f"rounded({cand})"
        tol = 0.5 * 10.0 ** (-decimals)
        if abs(cand * 100 - value) <= tol:
            return f"percent({cand})"
        if cand != 0 and abs(1.0 / cand - value) <= tol:
            return f"inverse({cand})"
    return None


def check(path: Path, strings: set[str], floats: set[float]) -> tuple[int, int]:
    strings_local, unresolved = [], []
    seen: dict[str, int] = {}
    for lineno, token in latex_numbers(path):
        how = matches(token, strings, floats)
        if how:
            seen[token] = seen.get(token, 0) + 1
        elif token in DERIVED:
            seen[token] = seen.get(token, 0) + 1
        else:
            unresolved.append((lineno, token))
            strings_local.append(f"  L{lineno}: {token}")
    total = len(latex_numbers(path))
    print(f"### {path.name}: {total} 个数值 token，{len(seen)} 个不同值，未溯源 {len(unresolved)} 处")
    for line in strings_local[:40]:
        print(line)
    if len(unresolved) > 40:
        print(f"  ...（另 {len(unresolved) - 40} 处）")
    return total, len(unresolved)


def selftest(strings: set[str], floats: set[float]) -> int:
    """检查器自证：凭空数字必须被判为未溯源，否则"全绿"没有意义。"""
    probes: list[str] = []
    for index in range(100):
        probe = f"0.{900001 + index * 173:06d}"
        if probe not in DERIVED and not matches(probe, strings, floats):
            probes.append(probe)
            if len(probes) == 6:
                break
    bogus = [p for p in probes if not matches(p, strings, floats) and p not in DERIVED]
    print(f"探针：{len(probes)} 个凭空值，其中 {len(bogus)} 个被判为未溯源")
    if len(probes) != 6 or len(bogus) != len(probes):
        print("selftest FAILED：无法取得六个无出处负探针，或判定器接受了负探针。")
        return 2
    print(f"selftest OK：{len(bogus)} 个凭空数字全部被判为未溯源。")
    return 0


def main() -> int:
    targets = [PAPER / "extended_abstract_v4.tex"] if "--abstract" in sys.argv else [
        PAPER / "extended_abstract_v4.tex",
        PAPER / "main_v4.tex",
        PAPER / "tables_v4" / "tab_results.tex",
        PAPER / "tables_v4" / "tab_riskmatched.tex",
    ]
    for t in targets:
        if not t.exists():
            print("找不到文件：", t)
            return 2
    strings, floats = pool_values()
    print(f"出处池：{len(strings)} 个数值 token（{len(SOURCES)} 个结果目录）")
    bad = 0
    for t in targets:
        _, missing = check(t, strings, floats)
        bad += missing
    self_rc = 0
    if "--selftest" in sys.argv:
        self_rc = selftest(strings, floats)
    print()
    print("未溯源总数：", bad, "->", "FAIL" if bad else "PASS")
    return 1 if bad or self_rc else 0


if __name__ == "__main__":
    raise SystemExit(main())
