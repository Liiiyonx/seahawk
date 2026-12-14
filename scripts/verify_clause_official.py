"""Re-verify the six registered clause texts against the official MEE full-text page.

Offline: raw-page SHA-256 and per-clause text SHA-256 must match the registry.
Online (optional): re-fetch official_urls[0]; its SHA-256 must equal the registered
raw_page_html hash and contain each clause verbatim. Legal interpretation /
MEPL-to-code article mapping remains pending domain review (not checked here).
"""
import hashlib
import json
import sys
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REG = ROOT / "artifacts/standard-clauses/ecological_environment_code_2026.json"
RAW = ROOT / "artifacts/standard-clauses/raw/ecological_environment_code_mee_20260313.html"
OUT = ROOT / ("artifacts/standard-clauses/official_reverify_%s.json" % date.today().strftime("%Y%m%d"))

SIX = ["第三百六十二条", "第三百七十一条", "第三百七十五条",
       "第三百七十七条", "第三百七十九条", "第三百八十条"]


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def main() -> int:
    d = json.loads(REG.read_text(encoding="utf-8"))
    st = d["standards"][0]
    raw = RAW.read_bytes()
    rec = {
        "verified_on": date.today().isoformat(),
        "standard_code": st["standard_code"],
        "official_url": st["official_urls"][0],
        "raw_page_sha256": sha(raw),
        "raw_page_matches_registry": sha(raw) == st["sha256"]["raw_page_html"],
        "clauses": {},
    }
    ok = rec["raw_page_matches_registry"]
    by_no = {c["clause_no"]: c for c in st["clauses"]}
    for no in SIX:
        c = by_no[no]
        m = sha(c["text"].encode("utf-8")) == c["sha256"]
        ok &= m
        rec["clauses"][no] = {"text_sha256_matches": m}

    live = {"attempted": False}
    if "--live" in sys.argv:
        live["attempted"] = True
        try:
            with urllib.request.urlopen(st["official_urls"][0], timeout=40) as r:
                b = r.read()
            live["bytes"] = len(b)
            live["sha256"] = sha(b)
            live["matches_registry_raw"] = sha(b) == st["sha256"]["raw_page_html"]
            t = b.decode("utf-8", errors="ignore")
            import re as _re
            flat = _re.sub(r"\s+", "", _re.sub(r"<[^>]+>", "", t))
            live["all_six_verbatim_present"] = all(
                _re.sub(r"\s+", "", by_no[no]["text"]) in flat for no in SIX
            )
            ok &= live["matches_registry_raw"] and live["all_six_verbatim_present"]
        except Exception as e:  # network optional; offline integrity still stands
            live["error"] = str(e)
    rec["live_refetch"] = live
    rec["all_checks_passed"] = bool(ok)
    rec["remaining_boundary"] = ("MEPL-to-code article-number mapping and legal "
                                 "interpretation remain pending_domain_review")
    OUT.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(rec, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())