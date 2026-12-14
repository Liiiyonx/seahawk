#!/usr/bin/env python3
"""Extension evaluations for PAKDD 2027 hardening (three question sets).

  refuse_ext  - 40 new out-of-domain refusal questions across adjacent
                regulatory domains (fire, food safety, securities,
                meteorology, work safety, housing, healthcare, transport,
                education, agriculture). No gold; purpose: powered
                abstention analysis (package 1).
  entity_e1   - the second entity template "{X}工作应遵循哪些规定？" over
                the SAME 100 benchmark entities, making the paper's
                "two templates per entity" claim true and enabling entity
                leave-one-out (package 1/2 companion).
  title_para  - LLM-paraphrased title queries (natural reference to the
                document without quoting the full title); robustness of the
                router's title-coverage signal against circularity
                (package 4). Consumes title_paraphrases.json.

Systems per question (identical to the frozen run): Lex+Graph (production
API), BM25 (deterministic local index), Dense+Rerank (BGE-M3 + reranker,
cached), RRF / TB hybrids, rule router (title bigram coverage >= 0.5).
Refuse items record top-1 scores of the three abstention configurations.

Usage: python scripts/retrieval_extension_eval.py --set refuse_ext|entity_e1|title_para
Writes artifacts/knowledge-retrieval-eval/<set>_results.json (unique names;
shared caches are grow-only).
"""
from __future__ import annotations

import argparse
import json
import math
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AR = ROOT / "artifacts" / "knowledge-retrieval-eval"
BENCH = AR / "benchmark.json"
EMB_CACHE = AR / "embeddings_cache.json"

API_BASE = "http://127.0.0.1:18000/api/v1"
MaaS_URL = "https://api.modelarts-maas.com/v1"
EMBED_MODEL = "bge-m3"
RERANK_MODEL = "bge-reranker-v2-m3"
CHUNK_CHARS = 800
TOPK_DENSE = 30
TOPK_RERANK_DOCS = 20
K1, B = 1.5, 0.75

REFUSE_EXT = [
    # fire safety
    "高层民用建筑消防安全管理的责任主体是谁？",
    "公众聚集场所投入使用前的消防安全检查如何申请？",
    "消防技术服务机构的资质维护要求是什么？",
    "森林防火期内野外用火的审批程序有哪些？",
    # food safety
    "食品经营许可证的换证流程和现场核查要求是什么？",
    "学校食堂从业人员健康管理制度有哪些规定？",
    "网络餐饮服务第三方平台的食物留存义务是什么？",
    "进口冷链食品的预防性消毒规范由哪个部门制定？",
    # securities / futures
    "证券公司客户交易结算资金的三方存管制度依据什么文件？",
    "私募基金管理人登记的实缴出资要求是多少？",
    "期货交易所在异常波动时可采取哪些临时处置措施？",
    # meteorology
    "升放无人驾驶自由气球的审批权限在哪个部门？",
    "气象探测环境保护范围的划定标准是什么？",
    # work safety
    "危险化学品重大危险源的辨识分级依据哪个标准？",
    "生产经营单位安全生产费用提取和使用管理办法的适用范围？",
    "特种作业操作证的复审周期是怎样规定的？",
    "有限空间作业的气体检测顺序有什么要求？",
    # housing / construction
    "商品房预售许可证的取得条件包含哪些？",
    "住宅专项维修资金的归属和续筹办法依据什么规定？",
    "建筑起重机械安装验收合格后多少日内须办理使用登记？",
    # healthcare
    "医疗机构药品采购两票制的执行范围包括哪些？",
    "第二类医疗器械经营备案需要提交什么材料？",
    "处方药网络销售的实名制要求依据什么办法？",
    # transport
    "道路运输从业资格证的继续教育周期如何计算？",
    "超限运输车辆行驶公路的许可条件是什么？",
    "网约车平台公司的数据接入义务由哪个文件规定？",
    # education
    "校外培训机构预收费的监管账户要求是什么？",
    "义务教育阶段学科类校外培训的政府指导价如何制定？",
    # agriculture / rural
    "农村土地经营权流转合同的备案要求有哪些？",
    "生猪定点屠宰厂的设立审批依据什么条例？",
    "农药经营许可的延续申请期限是怎样规定的？",
    # environment-adjacent but absent from corpus (city level)
    "城市生活垃圾分类投放管理责任人的确定办法？",
    "建筑施工夜间噪声污染的豁免情形有哪些？",
    # water / fisheries-adjacent but out of corpus
    "河道采砂许可证的年度总量控制指标由谁下达？",
    "内陆渔业船舶的船名号编制规则是什么？",
    # energy
    "电力设施保护区内的作业审批程序是什么？",
    "燃气经营企业的从业人员培训考核要求有哪些？",
    # customs / ports
    "进境粮食指定的口岸检疫处理设施要求是什么？",
    # emergency
    "地震应急避难场所的场址选择有什么技术要求？",
    # finance-adjacent
    "融资担保公司担保责任余额的集中度限制是多少？",
    # culture / tourism
    "营业性演出门票的销售实名制要求依据什么规定？",
    # civil affairs
    "养老机构预收服务费的监管办法由什么文件规定？",
]


def load_key() -> str:
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("KNOWLEDGE_LLM_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("KNOWLEDGE_LLM_API_KEY not found")


def http_json(url: str, payload: dict, headers: dict, timeout: int = 120) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers}, method="POST")
    for attempt in range(30):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 29:
                wait = min(60, 8 + 6 * attempt)
                print(f"  429 -> sleep {wait}s", flush=True)
                time.sleep(wait)
                continue
            raise
        except Exception:
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("unreachable")


def backend_search(query: str, top_k: int = 8) -> list[dict]:
    d = http_json(f"{API_BASE}/knowledge/search",
                  {"query": query, "limit": top_k, "hop_depth": 1}, {})
    data = d.get("data") or d
    return data.get("results", []) or data.get("hits", [])


def get(path: str) -> dict:
    with urllib.request.urlopen(API_BASE + path, timeout=60) as r:
        return json.loads(r.read().decode("utf-8")).get("data", {})


def chunk_text(text: str, size: int = CHUNK_CHARS) -> list[str]:
    text = (text or "").strip()
    return [text[i:i + size] for i in range(0, len(text), size)] if text else []


TOKEN_RE = re.compile(r"[\u4e00-\u9fff]+|[A-Za-z0-9]+")


def tokenize(text: str) -> list[str]:
    toks: list[str] = []
    for run in TOKEN_RE.findall((text or "").lower()):
        if re.match(r"[\u4e00-\u9fff]", run):
            toks.extend(run[i:i + 2] for i in range(len(run) - 1))
        else:
            toks.append(run)
    return toks


class BM25Index:
    def __init__(self, docs: list[list[str]]):
        from collections import Counter
        self.tf = [Counter(d) for d in docs]
        self.N = len(docs)
        self.dlen = [len(d) for d in docs]
        self.avgdl = sum(self.dlen) / self.N if self.N else 1.0
        df: Counter = Counter()
        for c in self.tf:
            df.update(c.keys())
        self.idf = {t: math.log(1.0 + (self.N - n + 0.5) / (n + 0.5))
                    for t, n in df.items()}

    def scores(self, qtoks: list[str]) -> list[float]:
        out = []
        for i in range(self.N):
            tf, dl = self.tf[i], self.dlen[i]
            s = 0.0
            for t in qtoks:
                f = tf.get(t)
                if f:
                    s += self.idf.get(t, 0.0) * f * (K1 + 1) / (
                        f + K1 * (1 - B + B * dl / self.avgdl))
            out.append(s)
        return out


def embed(texts: list[str], key: str, cache: dict) -> list[list[float]]:
    missing = [t for t in texts if t not in cache]
    for i in range(0, len(missing), 16):
        batch = missing[i:i + 16]
        d = http_json(f"{MaaS_URL}/embeddings",
                      {"model": EMBED_MODEL, "input": batch},
                      {"Authorization": f"Bearer {key}"})
        vecs = [item["embedding"] for item in sorted(d["data"], key=lambda x: x["index"])]
        for t, v in zip(batch, vecs):
            cache[t] = v
        time.sleep(0.3)
    return [cache[t] for t in texts]


def cosine(a, b) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def rank_assets_from_scores(pairs):
    best: dict[str, float] = {}
    for aid, s in pairs:
        if aid not in best or s > best[aid]:
            best[aid] = s
    return [a for a, _ in sorted(best.items(), key=lambda kv: -kv[1])]


def rrf_fuse(rank_a, rank_b, k: int = 60):
    scores: dict[str, float] = {}
    for ranking in (rank_a, rank_b):
        for i, aid in enumerate(ranking):
            scores[aid] = scores.get(aid, 0.0) + 1.0 / (k + i + 1)
    return [a for a, _ in sorted(scores.items(), key=lambda kv: -kv[1])]


def rerank(query: str, docs: list[str], key: str, rrcache: dict) -> list[dict]:
    import hashlib, threading
    k = hashlib.sha1(("|".join([query] + docs)).encode("utf-8")).hexdigest()
    if k in rrcache:
        return rrcache[k]
    d = http_json(f"{MaaS_URL}/rerank",
                  {"model": RERANK_MODEL, "query": query, "documents": docs},
                  {"Authorization": f"Bearer {key}"})
    rrcache[k] = d["results"]
    return d["results"]


def bigrams(s: str) -> set[str]:
    s = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]+", "", s or "")
    return {s[i:i + 2] for i in range(len(s) - 1)} | ({s} if len(s) <= 2 else set())


def build_questions(which: str, bench: dict) -> list[dict]:
    if which == "refuse_ext":
        return [{"id": f"refuse-ext-{i+1:02d}", "question": q,
                 "gold_asset_ids": [], "category": "refuse"}
                for i, q in enumerate(REFUSE_EXT)]
    if which == "entity_e1":
        items = []
        for it in bench["items"]:
            if it["category"] != "single2":
                continue
            m = re.match(r"关于(.+?)的管理要求是什么", it["question"])
            if not m:
                raise SystemExit(f"cannot parse entity from {it['id']}")
            items.append({"id": it["id"] + "-e1",
                          "question": f"{m.group(1)}工作应遵循哪些规定？",
                          "gold_asset_ids": it["gold_asset_ids"],
                          "category": "single2"})
        return items
    if which == "title_para":
        src = json.loads((AR / "title_paraphrases.json").read_text(encoding="utf-8"))
        by_id = {q["id"]: q for q in bench["items"]}
        out = []
        for rec in src["paraphrases"]:
            orig = by_id[rec["id"]]
            out.append({"id": rec["id"] + "-para", "question": rec["paraphrase"],
                        "gold_asset_ids": orig["gold_asset_ids"],
                        "category": "single", "original_question": orig["question"],
                        "title_hint": orig.get("title_hint", "")})
        return out
    raise SystemExit(f"unknown set {which}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", required=True,
                    choices=["refuse_ext", "entity_e1", "title_para"])
    args = ap.parse_args()

    bench = json.loads(BENCH.read_text(encoding="utf-8"))
    items = build_questions(args.set, bench)
    print(f"set={args.set} items={len(items)}")

    key = load_key()
    cache = json.loads(EMB_CACHE.read_text(encoding="utf-8")) if EMB_CACHE.exists() else {}
    rrcache = json.loads((AR / "rerank_cache.json").read_text(encoding="utf-8")) \
        if (AR / "rerank_cache.json").exists() else {}

    # corpus chunks (same construction as frozen run)
    page = get("/knowledge/assets?page=1&page_size=100")
    assets = page.get("items", [])
    chunks = []
    for a in assets:
        detail = get(f"/knowledge/assets/{a['asset_id']}")
        versions = detail.get("versions") or [{}]
        v0 = versions[0] or {}
        content = v0.get("content_text") or json.dumps(
            v0.get("content_json") or {}, ensure_ascii=False)
        title = a.get("title", "")
        for ci, ck in enumerate(chunk_text(content)):
            chunks.append({"asset_id": a["asset_id"],
                           "chunk_id": f"{a['asset_id'][:12]}-{ci}",
                           "text": f"{title}\n{ck}"[:1600]})
    titles = {a["asset_id"]: a.get("title", "") for a in assets}
    print(f"corpus: {len(assets)} assets -> {len(chunks)} chunks")

    print("embedding chunks (cached) ...")
    chunk_vecs = embed([c["text"] for c in chunks], key, cache)
    NL = chr(10)
    boosted = {c["asset_id"]: [] for c in chunks}
    for a in assets:
        detail = get(f"/knowledge/assets/{a['asset_id']}")
        versions = detail.get("versions") or [{}]
        v0 = versions[0] or {}
        content = v0.get("content_text") or json.dumps(
            v0.get("content_json") or {}, ensure_ascii=False)
        t = a.get("title", "")
        for ck in chunk_text(content):
            boosted[a["asset_id"]].append(NL.join([t, t, t, ck])[:1800])
    boost_texts, boost_owner = [], []
    for aid, lst in boosted.items():
        for tx in lst:
            boost_texts.append(tx)
            boost_owner.append(aid)
    boost_vecs = embed(boost_texts, key, cache)

    idx = BM25Index([tokenize(c["text"]) for c in chunks])

    per_item = {"baseline": {}, "bm25": {}, "twostage": {},
                "rrf": {}, "tb": {}, "router": {}}
    for i, it in enumerate(items):
        q = it["question"]
        # baseline Lex+Graph
        hits = backend_search(q, top_k=8)
        ranked_a = [h["asset_id"] for h in hits]
        per_item["baseline"][it["id"]] = {
            "ranked_assets": ranked_a,
            "top1_score": hits[0].get("score", 0.0) if hits else 0.0}
        # BM25
        sc = idx.scores(tokenize(q))
        per_item["bm25"][it["id"]] = {
            "ranked_assets": rank_assets_from_scores(
                [(c["asset_id"], s) for c, s in zip(chunks, sc)])[:8],
            "top1_score": max(sc) if sc else 0.0}
        # dense + rerank
        qvec = embed([q], key, cache)[0]
        scored = [(c["asset_id"], cosine(qvec, v)) for c, v in zip(chunks, chunk_vecs)]
        dense_ranked = rank_assets_from_scores(scored)
        order = sorted(range(len(scored)), key=lambda j: -scored[j][1])[:TOPK_RERANK_DOCS]
        cand = [chunks[j] for j in order]
        rr = rerank(q, [c["text"][:1200] for c in cand], key, rrcache)
        pairs = [(cand[r["index"]]["asset_id"], r["relevance_score"]) for r in rr]
        per_item["twostage"][it["id"]] = {
            "ranked_assets": rank_assets_from_scores(pairs)[:8],
            "top1_score": max((p[1] for p in pairs), default=0.0)}
        # hybrids
        scored_v3 = [(aid, cosine(qvec, v))
                     for aid, v in zip(boost_owner, boost_vecs)]
        dense_v3 = rank_assets_from_scores(scored_v3)
        per_item["rrf"][it["id"]] = {"ranked_assets": rrf_fuse(ranked_a, dense_ranked)[:8]}
        per_item["tb"][it["id"]] = {"ranked_assets": rrf_fuse(ranked_a, dense_v3)[:8]}
        # rule router (title bigram coverage over titles, same formula)
        qbi = bigrams(q)
        best_cover = 0.0
        for t in titles.values():
            tb = bigrams(t)
            if tb:
                best_cover = max(best_cover, len(qbi & tb) / len(tb))
        use = "bm25" if best_cover >= 0.5 else "baseline"
        per_item["router"][it["id"]] = {
            "ranked_assets": per_item[use][it["id"]]["ranked_assets"],
            "top1_score": per_item[use][it["id"]]["top1_score"],
            "title_cover": round(best_cover, 3), "route": use}
        if (i + 1) % 10 == 0:
            print(f"  {i+1}/{len(items)}")

    # persist caches
    EMB_CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    (AR / "rerank_cache.json").write_text(
        json.dumps(rrcache, ensure_ascii=False), encoding="utf-8")

    # metrics for answerable sets
    summary = {}
    if args.set != "refuse_ext":
        def m(per):
            h1 = h5 = rr_s = 0.0
            for it in items:
                ranked = per[it["id"]]["ranked_assets"]
                gold = set(it["gold_asset_ids"])
                pos = next((k + 1 for k, a in enumerate(ranked) if a in gold), 0)
                h1 += pos == 1
                h5 += 1 <= pos <= 5
                rr_s += 1.0 / pos if pos else 0.0
            n = len(items)
            return {"n": n, "hit@1": round(h1 / n, 4), "hit@5": round(h5 / n, 4),
                    "mrr": round(rr_s / n, 4)}
        summary = {c: m(per_item[c]) for c in per_item}
        covs = [per_item["router"][it["id"]]["title_cover"] for it in items]
        summary["title_cover"] = {"min": min(covs), "max": max(covs),
                                  "ge_0.5": sum(c >= 0.5 for c in covs),
                                  "n": len(covs)}
    else:
        summary = {
            c: {"top1_min": round(min(per_item[c][i["id"]]["top1_score"] for i in items), 6),
                "top1_max": round(max(per_item[c][i["id"]]["top1_score"] for i in items), 6),
                "top1_median": round(sorted(
                    per_item[c][i["id"]]["top1_score"] for i in items)[len(items) // 2], 6)}
            for c in ("baseline", "bm25", "twostage")}

    out = {"registration": f"R-KN-07-ext-{args.set}",
           "run_at": datetime.now(timezone.utc).isoformat(),
           "benchmark_ontology_version": bench.get("ontology_version_id"),
           "n_items": len(items), "summary": summary, "per_item": per_item}
    out_path = AR / f"{args.set}_results.json"
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1)[:1500])
    print("written:", out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
