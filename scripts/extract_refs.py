"""Extract the cited bibitems of a .tex file from main_v4.tex into a standalone bibliography file.

Usage: python extract_refs.py <source.tex> <target.tex> <out.tex>
Keeps the reference wording identical to the full paper so the two cannot drift apart.
"""
import re
import sys
from pathlib import Path

src, target, out = (Path(p) for p in sys.argv[1:4])
main = src.read_text(encoding="utf-8")
doc = target.read_text(encoding="utf-8")
body = re.sub(r"(?<!\\)%.*", "", doc)  # strip comments, but keep escaped "\%"
keys = []
for m in re.finditer(r"\\cite\{([^}]*)\}", body):
    for k in m.group(1).split(","):
        k = k.strip()
        if k and k not in keys:
            keys.append(k)

bib = re.search(r"\\begin\{thebibliography\}\{\d+\}(.*?)\\end\{thebibliography\}", main, re.S).group(1)
items = {m.group(1): m.group(0) for m in re.finditer(r"\\bibitem\{([^}]*)\}.*?(?=\\bibitem\{|\Z)", bib, re.S)}
missing = [k for k in keys if k not in items]
assert not missing, f"cited but not in main bibliography: {missing}"
text = "\\begin{thebibliography}{%d}\n" % max(len(keys), 10) + "\n".join(items[k].strip() for k in keys) + "\n\\end{thebibliography}\n"
out.write_text(text, encoding="utf-8", newline="\n")
print(f"wrote {out.name}: {len(keys)} references (first-citation order)")
