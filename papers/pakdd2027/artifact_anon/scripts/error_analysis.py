#!/usr/bin/env python3
"""Offline error analysis + entity-coverage ceiling probe over frozen artifacts.

No model calls; reads only released artifacts and the registered corpus texts.

1) Error analysis
   - routing errors of the rule router (route vs. gold type, help/hurt/neutral)
   - oracle top-5 misses per type (where the ceiling itself bites)
   - entity hit@1 misses under Lex+Graph, categorized:
       gold-absent (not in ranked list) vs. misranked (rank 2+)
       edition-family confusion (top-1 shares the gold's series prefix)
       noisy entity mention (short / ASCII-only / code-like)

2) Entity-coverage boost (ceiling probe)
   For entity queries the question embeds an ontology entity name. If a
   candidate asset's registered text contains that entity string, the asset
   is moved to the front of the frozen Lex+Graph ranking (stable within
   groups). This is the content-side analogue of the router's title-coverage
   signal and is deployable (node-name matching already runs at query time).
   Measured on both entity templates (single2 + entity_e1).
   Construct-validity caveat: entity benchmark questions embed the entity
   name by construction (Sect. 8); this probe quantifies remaining headroom,
   it is not proposed as a seventh configuration.

Outputs (next to the other artifacts):
   error_analysis.json, entity_coverage_boost.json
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AR = ROOT / "artifacts"
CORPUS = AR / "corpus"

SYS_MAIN = ["bm25", "lexgraph", "dense", "rrf", "tb", "router", "oracle2"]


def load(name: str):
    return json.loads((AR / name).read_text(encoding="utf-8"))


def recip(ranked: list[str], gold: set[str]) -> tuple[float, int | None]:
    rank = next((i + 1 for i, a in enumerate(ranked) if a in gold), None)
    return (1.0 / rank if rank else 0.0), rank


def metrics(rows: list[dict], key: str = "rank") -> dict:
    n = len(rows)
    if not n:
        return {"n": 0}
    hits = Counter()
    mrr = 0.0
    for r in rows:
        rr = 1.0 / r[key] if r.get(key) else 0.0
        mrr += rr
        for k in (1, 3, 5):
            if r.get(key) and r[key] <= k:
                hits[k] += 1
    return {"n": n, "hit@1": round(hits[1] / n, 4), "hit@3": round(hits[3] / n, 4),
            "hit@5": round(hits[5] / n, 4), "mrr": round(mrr / n, 4)}


def family(asset_id: str) -> str:
    return re.sub(r"[-_]?\d+$", "", asset_id or "")


def noisy_entity(name: str) -> bool:
    s = (name or "").strip()
    if len(s) <= 2:
        return True
    if re.fullmatch(r"[A-Za-z0-9.\-_/]+", s) and len(s) <= 6:
        return True
    return False


def main() -> int:
    bench = load("benchmark.json")
    snap = load("eval_306_snapshot.json")
    bm25 = load("bm25_ablation.json")
    rout = load("routing_eval.json")
    e1 = load("entity_e1_results.json")

    items = bench["items"]
    by_id = {it["id"]: it for it in items}

    sys_rank: dict[str, dict[str, int | None]] = {s: {} for s in SYS_MAIN}
    src = {
        "bm25": bm25["per_item"],
        "lexgraph": snap["per_item"]["baseline"],
        "dense": snap["per_item"]["twostage"],
        "rrf": snap["per_item"]["hybrid_rrf"],
        "tb": snap["per_item"]["hybrid_v3_titleboost"],
        "router": rout["per_item"],
    }
    for s, data in src.items():
        for it in items:
            gold = set(it["gold_asset_ids"])
            _, rank = recip(data[it["id"]]["ranked_assets"], gold)
            sys_rank[s][it["id"]] = rank
    for it in items:
        gold = set(it["gold_asset_ids"])
        s = "bm25" if it["category"] == "single" else "lexgraph"
        _, rank = recip(src[s][it["id"]]["ranked_assets"], gold)
        sys_rank["oracle2"][it["id"]] = rank

    # ---------------- error analysis ----------------
    routing_errors = []
    for it in items:
        if it["category"] == "refuse":
            continue
        rp = rout["per_item"][it["id"]]
        correct_route = "single" if it["category"] == "single" else "single2"
        if rp["route"] != correct_route:
            chosen = "bm25" if rp["route"] == "single" else "lexgraph"
            correct = "lexgraph" if chosen == "bm25" else "bm25"
            rc, cc = sys_rank[chosen][it["id"]], sys_rank[correct][it["id"]]
            rr_c = 1.0 / rc if rc else 0.0
            rr_o = 1.0 / cc if cc else 0.0
            effect = "help" if rr_c > rr_o else ("hurt" if rr_c < rr_o else "neutral")
            routing_errors.append({
                "id": it["id"], "category": it["category"],
                "route": rp["route"], "title_cover": rp["title_cover"],
                "nodes_matched": rp["nodes_matched"],
                "question": it["question"][:60],
                "gold": it["gold_asset_ids"],
                "rank_chosen": rc, "rank_correct": cc, "effect": effect,
            })

    oracle_misses = {}
    for cat in ("single", "single2", "multihop"):
        miss = []
        for it in items:
            if it["category"] != cat:
                continue
            r = sys_rank["oracle2"][it["id"]]
            if not r or r > 5:
                entry = {"id": it["id"], "rank": r, "question": it["question"][:70],
                         "gold": it["gold_asset_ids"],
                         "top1": src["bm25" if cat == "single" else "lexgraph"][it["id"]]["ranked_assets"][:3]}
                if "title_hint" in it:
                    entry["title_hint"] = it["title_hint"]
                if "chain" in it:
                    entry["chain"] = it["chain"]
                miss.append(entry)
        oracle_misses[cat] = miss

    entity_misses = []
    for it in items:
        if it["category"] != "single2":
            continue
        r = sys_rank["lexgraph"][it["id"]]
        if r != 1:
            ranked = src["lexgraph"][it["id"]]["ranked_assets"]
            gold = it["gold_asset_ids"][0]
            top1 = ranked[0] if ranked else None
            entity_misses.append({
                "id": it["id"], "rank": r, "entity": it.get("title_hint", ""),
                "gold": gold, "top1": top1,
                "gold_absent": gold not in ranked,
                "family_confusion": bool(top1 and family(top1) == family(gold)),
                "noisy_entity": noisy_entity(it.get("title_hint", "")),
                "question": it["question"][:50],
            })

    # ---------------- entity-coverage boost ----------------
    texts: dict[str, str] = {}
    for p in sorted(CORPUS.glob("OD-SEA-*.txt")):
        texts[p.stem] = re.sub(r"\s+", "", p.read_text(encoding="utf-8", errors="ignore"))

    def boost(ranked: list[str], entity: str) -> list[str]:
        e = re.sub(r"\s+", "", entity or "")
        if not e:
            return ranked
        hit = [a for a in ranked if a in texts and e in texts[a]]
        if not hit:
            return ranked
        hit_set = set(hit)
        return [a for a in ranked if a in hit_set] + [a for a in ranked if a not in hit_set]

    def eval_boost(per_item: dict, cat_filter=None, entity_of=None) -> tuple[dict, dict, list]:
        before_rows, after_rows = [], []
        flips = []
        for it in items:
            if cat_filter and it["category"] != cat_filter:
                continue
            if it["category"] == "refuse":
                continue
            ent = entity_of(it) if entity_of else it.get("title_hint", "")
            gold = set(it["gold_asset_ids"])
            ranked0 = per_item[it["id"]]["ranked_assets"]
            ranked1 = boost(ranked0, ent)
            _, r0 = recip(ranked0, gold)
            _, r1 = recip(ranked1, gold)
            before_rows.append({"rank": r0})
            after_rows.append({"rank": r1})
            if r0 != r1:
                flips.append({"id": it["id"], "entity": ent, "rank_before": r0,
                              "rank_after": r1, "gold": sorted(gold)})
        return metrics(before_rows), metrics(after_rows), flips

    # signal coverage: gold text contains the entity string
    cover = {"single2": {"n": 0, "gold_covered": 0, "multi_covered": 0}}
    for it in items:
        if it["category"] != "single2":
            continue
        e = re.sub(r"\s+", "", it.get("title_hint", ""))
        cover["single2"]["n"] += 1
        g = it["gold_asset_ids"][0]
        if e and g in texts and e in texts[g]:
            cover["single2"]["gold_covered"] += 1
        n_hit = sum(1 for a, t in texts.items() if e and e in t)
        if n_hit > 1:
            cover["single2"]["multi_covered"] += 1

    b_main, a_main, f_main = eval_boost(snap["per_item"]["baseline"], "single2")

    e1_items = {}
    for qid, v in e1["per_item"]["baseline"].items():
        m = re.match(r"entity-(nod_2026-\d+-\d+)-e1", qid)
        base_id = f"entity-{m.group(1)}" if m else None
        ent = ""
        if base_id and base_id in by_id:
            ent = by_id[base_id].get("title_hint", "")
        e1_items[qid] = {"ranked_assets": v["ranked_assets"], "entity": ent,
                         "gold": by_id.get(base_id, {}).get("gold_asset_ids", [])}
    before_rows, after_rows, flips1 = [], [], []
    for qid, v in e1_items.items():
        if not v["gold"]:
            continue
        gold = set(v["gold"])
        ranked1 = boost(v["ranked_assets"], v["entity"])
        _, r0 = recip(v["ranked_assets"], gold)
        _, r1 = recip(ranked1, gold)
        before_rows.append({"rank": r0})
        after_rows.append({"rank": r1})
        if r0 != r1:
            flips1.append({"id": qid, "entity": v["entity"], "rank_before": r0,
                           "rank_after": r1})
    b_e1, a_e1 = metrics(before_rows), metrics(after_rows)

    # routed ceiling with boost applied to the graph side
    rb, ra, rf = eval_boost(rout["per_item"])

    out_err = {
        "registration": "error-analysis-20261104",
        "routing_errors": routing_errors,
        "routing_error_effects": dict(Counter(e["effect"] for e in routing_errors)),
        "oracle_misses_top5": oracle_misses,
        "entity_hit1_misses_lexgraph": entity_misses,
        "entity_miss_summary": {
            "n_miss": len(entity_misses),
            "gold_absent": sum(1 for e in entity_misses if e["gold_absent"]),
            "misranked": sum(1 for e in entity_misses if not e["gold_absent"]),
            "family_confusion": sum(1 for e in entity_misses if e["family_confusion"]),
            "noisy_entity": sum(1 for e in entity_misses if e["noisy_entity"]),
        },
    }
    out_boost = {
        "registration": "entity-coverage-boost-20261104",
        "signal": "asset registered text contains the query's entity string (whitespace-normalized substring)",
        "signal_coverage": cover,
        "single2_lexgraph_before": b_main,
        "single2_lexgraph_after_boost": a_main,
        "single2_flips": f_main,
        "entity_e1_before": b_e1,
        "entity_e1_after_boost": a_e1,
        "entity_e1_flips": flips1,
        "router_after_boost_on_graph_side": {"before": rb, "after": ra, "flips": rf[:20]},
    }
    (AR / "error_analysis.json").write_text(
        json.dumps(out_err, ensure_ascii=False, indent=2), encoding="utf-8")
    (AR / "entity_coverage_boost.json").write_text(
        json.dumps(out_boost, ensure_ascii=False, indent=2), encoding="utf-8")

    print("== routing errors ==", out_err["routing_error_effects"])
    for e in routing_errors:
        print("  ", e["category"], e["route"], e["effect"], "cov", e["title_cover"],
              "nodes", e["nodes_matched"], "ranks", e["rank_chosen"], "/", e["rank_correct"],
              e["question"][:40])
    print("== oracle top5 misses ==")
    for cat, miss in oracle_misses.items():
        print(f"  {cat}: {len(miss)}")
        for m in miss:
            print("   ", m["id"], "rank", m["rank"], m.get("title_hint") or m.get("chain"),
                  m["question"][:50])
    print("== entity hit@1 misses (lexgraph) ==", out_err["entity_miss_summary"])
    for e in entity_misses:
        print(f"   {e['id']} rank={e['rank']} ent={e['entity']!r} noisy={e['noisy_entity']} "
              f"absent={e['gold_absent']} fam={e['family_confusion']} top1={e['top1']}")
    print("== entity-coverage boost ==")
    print("  signal coverage:", cover)
    print("  single2 lexgraph:", b_main, "->", a_main, "flips:", len(f_main))
    print("  entity_e1:", b_e1, "->", a_e1, "flips:", len(flips1))
    print("  router overall:", rb, "->", ra)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
