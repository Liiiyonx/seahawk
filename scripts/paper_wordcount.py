r"""只读统计 extended_abstract / main 词数；500--1000 词为待门户核实的内部保守闸门。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

PAPER_DIR = Path(__file__).resolve().parents[1] / "papers" / "oceans2027"

MACROS_WITH_ARG = (
    "cite", "ref", "label", "input", "todo", "renewcommand", "setlength",
    "usepackage", "documentclass", "IEEEauthorblockN", "IEEEauthorblockA",
    "includegraphics", "caption", "author", "title", "newcommand", "href",
)


def words(text: str) -> list[str]:
    s = text
    for macro in MACROS_WITH_ARG:
        s = re.sub(r"\\" + macro + r"\*?(?:\s*\[[^\]]*\])?\s*\{[^{}]*\}", " ", s)
    s = re.sub(r"\\(begin|end)\s*\{[^{}]*\}", " ", s)
    s = re.sub(r"\\[a-zA-Z@]+", " ", s)
    s = re.sub(r"[{}$_&%]", " ", s)
    return [w for w in re.split(r"\s+", s) if re.search("[A-Za-z0-9]", w)]


def section_breakdown(tex: Path) -> None:
    src = tex.read_text(encoding="utf-8")
    print(f"### {tex.name}")
    body = src[src.find("\\begin{document}"):]
    bib = body.find("\\input{extended_abstract_v4_refs")
    if bib < 0:
        bib = body.find("\\begin{thebibliography}")
    if bib < 0:
        bib = len(body)
    core = body[:bib]

    abstract = ""
    if "\\begin{abstract}" in src:
        a = src.find("\\begin{abstract}")
        abstract = src[a:src.find("\\end{abstract}", a)]
    print(f"  abstract paragraph words : {len(words(abstract))}")
    print(f"  whole body words         : {len(words(core))}  (internal target <=1000 -> "
          f"{'OK' if len(words(core)) <= 1000 else 'OVER by %d' % (len(words(core)) - 1000)})")

    parts = re.split(r"(?=\\section\{)", core)
    total = 0
    for part in parts:
        head = re.match(r"\\section\{([^{}]*)\}", part)
        if not head:
            continue
        count = len(words(part))
        total += count
        print(f"    {head.group(1):48s} {count:5d}")
    print(f"    {'(front matter: title/keywords)':48s} {len(words(core)) - total:5d}")


if __name__ == "__main__":
    targets = [Path(a) for a in sys.argv[1:]] or [PAPER_DIR / "extended_abstract_v4.tex"]
    for target in targets:
        section_breakdown(target if target.is_absolute() else PAPER_DIR / target)
