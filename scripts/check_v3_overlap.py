"""k=8 word n-gram overlap of main_v3.tex prose against companion drafts,
earlier own drafts, and the fetched public-source corpus.

Bibliography, tables, figures and math are excluded (standard practice:
reference titles and numeric tables are not prose). Reports shared 8-grams
merged into passages so flagged text can be paraphrased.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
K = 8


def tex_words(path: Path) -> list[str]:
    t = path.read_text(encoding="utf-8")
    t = re.sub(r"(?<!\\)%.*", "", t)
    t = t.split("\\begin{thebibliography}")[0]
    for env in ("table\\*", "table", "figure\\*", "figure", "equation", "tikzpicture"):
        t = re.sub(r"\\begin\{" + env + r"\}.*?\\end\{" + env + r"\}", " ", t, flags=re.S)
    t = t.split("\\begin{abstract}")[-1]
    t = re.sub(r"\\(cite|ref|eqref|label|url|href)\*?(\[[^\]]*\])?\{[^{}]*\}", " ", t)
    for _ in range(6):
        t = re.sub(r"\\(textbf|emph|texttt|textrm|textsc|underline|shortstack)(\[[^\]]*\])?\{([^{}]*)\}",
                   r"\3", t)
    t = re.sub(r"\$[^$]*\$", " ", t)
    t = re.sub(r"\\[a-zA-Z]+\*?(\[[^\]]*\])?", " ", t)
    t = t.replace("{", " ").replace("}", " ").replace("~", " ").replace("\\", " ")
    return re.findall(r"[a-z]+(?:'[a-z]+)?|\d+(?:\.\d+)*", t.lower())


def plain_words(path: Path) -> list[str]:
    t = path.read_text(encoding="utf-8", errors="replace").lower()
    return re.findall(r"[a-z]+(?:'[a-z]+)?|\d+(?:\.\d+)*", t)


def ngrams(words: list[str], k: int = K) -> dict[tuple, int]:
    return {tuple(words[i:i + k]): i for i in range(len(words) - k + 1)}


def passages(words: list[str], hits: list[int], k: int = K) -> list[str]:
    hits = sorted(set(hits))
    out, start, prev = [], None, None
    for h in hits + [10**9]:
        if prev is None or h - prev > k:
            if start is not None:
                out.append(" ".join(words[start:prev + k]))
            start = h
        prev = h
    return out


def main() -> int:
    target = tex_words(ROOT / "papers" / "oceans2027" / "main_v3.tex")
    tg = ngrams(target)
    sources: list[tuple[str, list[str]]] = []
    for rel in ("papers/pakdd2027/main.tex", "papers/pakdd2027/main_elsevier.tex",
                "papers/oceans2027/main.tex", "papers/oceans2027/main_rev.tex"):
        p = ROOT / rel
        if p.exists():
            sources.append((rel, tex_words(p)))
    for p in sorted((ROOT / "artifacts" / "originality-check-20261116" / "source_text").glob("*.txt")):
        sources.append(("source_text/" + p.name, plain_words(p)))
    total_flag = 0
    for name, words in sources:
        sg = ngrams(words)
        shared = sorted(set(tg) & set(sg), key=lambda g: tg[g])
        if not shared:
            print(f"{name}: 0 shared {K}-grams")
            continue
        ps = passages(target, [tg[g] for g in shared])
        total_flag += len(shared)
        print(f"{name}: {len(shared)} shared {K}-grams "
              f"({100 * len(shared) / len(tg):.2f}% of target), {len(ps)} passages")
        for p in sorted(ps, key=len, reverse=True):
            print("   |", p)
    print(f"TOTAL shared {K}-grams across sources: {total_flag} "
          f"of {len(tg)} target {K}-grams")
    return 0


if __name__ == "__main__":
    sys.exit(main())