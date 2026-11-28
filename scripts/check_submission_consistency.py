r"""投稿包一致性只读自检：门户短摘要的字符闸门 + 数字必须与两页摘要一致。

计划书表 7 的两条合规项：
1. 门户短摘要不超过 2250 字符；
2. 门户短摘要中的数字与两页摘要一致。

本脚本把两页摘要 tex（含 \input 的表格）里出现的数值集合作为"允许集"，逐个核对门户
摘要里的数值 token；缺失即非零退出。检查器自身带 `--selftest`：注入一个稿件里没有的
数字，必须被抓到，否则说明比较逻辑失效（防止"永远全绿"）。

用法::

    .venv/Scripts/python.exe scripts/check_submission_consistency.py
    .venv/Scripts/python.exe scripts/check_submission_consistency.py --selftest
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAPER = ROOT / "papers" / "oceans2027"
PORTAL = PAPER / "submission" / "portal_short_abstract.txt"
ABSTRACT_TEX = PAPER / "extended_abstract_v4.tex"
CHAR_LIMIT = 2250

NUM_RE = re.compile(r"\d[\d.,]*")


def normalize(text: str) -> str:
    """把 LaTeX 数值写法（11{,}000、$9.5$--$16.6\times$）归一成可比较的普通文本。"""
    text = text.replace("{,}", "").replace("~", " ")
    text = re.sub(r"\\times|\\cdot", " ", text)
    text = re.sub(r"(?<=\d),(?=\d)", "", text)  # 11,000 与 11{,}000 归一
    return text


def numbers(text: str) -> set[str]:
    out = set()
    for token in NUM_RE.findall(normalize(text)):
        cleaned = token.strip(".,")
        if cleaned:
            out.add(cleaned)
    return out


def allowed_pool() -> str:
    """两页摘要正文 + 它 input 的表格 + 结果 JSON：数字的真实出处集合。"""
    src = ABSTRACT_TEX.read_text(encoding="utf-8")
    chunks = [src]
    for inc in re.findall(r"\\input\{([^}]*)\}", src):
        for cand in (PAPER / inc, PAPER / (inc + ".tex"), ROOT / inc):
            if cand.exists():
                chunks.append(cand.read_text(encoding="utf-8"))
                break
    results = ROOT / "artifacts" / "evidence-gate-eval-xl" / "results.json"
    if results.exists():
        chunks.append(results.read_text(encoding="utf-8"))
    return "\n".join(chunks)


def portal_abstract() -> str:
    lines = PORTAL.read_text(encoding="utf-8").splitlines()
    body: list[str] = []
    capture = False
    for line in lines:
        if line.startswith("=== Abstract"):
            capture = True
            continue
        if capture and line.startswith("==="):
            break
        if capture:
            body.append(line)
    if not capture:
        raise SystemExit(f"门户文件里没有 '=== Abstract' 分节标记：{PORTAL}")
    return "\n".join(body).strip()


def report(abstract: str | None = None) -> int:
    abstract = portal_abstract() if abstract is None else abstract
    chars = len(abstract)
    pool = numbers(allowed_pool())
    used = numbers(abstract)
    missing = sorted(used - pool, key=lambda s: [float(x) if re.fullmatch(r"[\d.]+", x) else 0 for x in [s]])

    print(f"门户短摘要：{chars} 字符 / 上限 {CHAR_LIMIT} -> {'OK' if chars <= CHAR_LIMIT else 'OVER by %d' % (chars - CHAR_LIMIT)}")
    print(f"词数：{len(abstract.split())}")
    print(f"两页摘要允许数字集合：{len(pool)} 个；门户摘要使用：{len(used)} 个")
    if missing:
        print("门户摘要中出现、但两页摘要与其表格/结果文件里找不到的数字：")
        for m in missing:
            print(f"  - {m}")
    else:
        print("全部数字可在两页摘要（含表 I）或结果文件中找到出处。")
    return 1 if missing or chars > CHAR_LIMIT else 0


def selftest() -> int:
    """注入一个稿件里不存在的数字，检查器必须报缺失。"""
    abstract = portal_abstract()
    fake = "0.0137"
    if fake in numbers(abstract):
        print("selftest 前提不成立：稿件里已有 0.0137，换一个注入值")
        return 1
    patched = abstract + f" Spurious {fake} for selftest."
    used = numbers(patched)
    pool = numbers(allowed_pool())
    if fake not in used - pool:
        print("selftest FAILED：检查器无法发现凭空数字，比较逻辑失效，结论不可信。")
        return 2
    print(f"数字自证 OK：注入的 {fake} 被检出为无出处数字。")
    if report("x" * (CHAR_LIMIT + 1)) != 1:
        print(f"selftest FAILED：{CHAR_LIMIT + 1} 字符未被拒绝，字符闸门失效。")
        return 2
    print(f"字符自证 OK：{CHAR_LIMIT + 1} 字符被非零码拒绝。")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(selftest() or report())
    raise SystemExit(report())
