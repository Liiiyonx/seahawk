#!/usr/bin/env python3
"""Generate LLM paraphrases of the 81 title-lookup questions (package 4).

Purpose: the rule router routes on title bigram coverage >= 0.5, and the
benchmark's title questions quote titles -- a reviewer can argue the router
reads the benchmark's construction, not real queries. Paraphrases remove the
verbatim title while still referring to the same document naturally; the
extension eval then measures how coverage, routing, and BM25's title
advantage degrade.

Model: GLM-5.3 requested; the ModelArts endpoint returns 403
"ModelArts.81006 resource is frozen" for glm-5.3 / glm-5.2 on this account,
so generation runs on the same-family fallback GLM-5.1 (recorded in the
output metadata). One call per item, temperature 0.7, resumable: the output
file is rewritten after every item and completed ids are skipped.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AR = ROOT / "artifacts" / "knowledge-retrieval-eval"
MaaS_URL = "https://api.modelarts-maas.com/v1"
MODEL_REQUESTED = "GLM-5.3"
MODELS = ["glm-5.1", "deepseek-v4-flash"]

PROMPT = """你是在帮助评估一个政务文档检索系统。下面是一个"标题型"查询问题，它照抄了文件的完整标题：

原问题：{q}
文件标题：{title}

请把这个问题改写成一个更口语化、自然的提问，要求：
1. 仍然指向同一份文件，让人能明白问的是哪份文件；
2. 不要照抄完整标题，最多引用标题中最核心的两三个词；
3. 可以用"那个关于……的文件/通知/标准/规范"这类自然说法，也可以省略书名号、文号、机构名等格式要素；
4. 保持提问意图不变（仍然是问这份文件的规定/要求/内容）；
5. 一行输出改写后的问题，不要任何解释。

改写后的问题："""


def load_key() -> str:
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("KNOWLEDGE_LLM_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("KNOWLEDGE_LLM_API_KEY not found")


def chat(model: str, key: str, prompt: str, retries: int = 4) -> str:
    payload = {"model": model, "temperature": 0.7,
               "messages": [{"role": "user", "content": prompt}]}
    for attempt in range(retries):
        req = urllib.request.Request(
            f"{MaaS_URL}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {key}"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                d = json.loads(resp.read().decode("utf-8"))
            return d["choices"][0]["message"]["content"].strip()
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < retries - 1:
                time.sleep(min(60, 10 + 10 * attempt))
                continue
            raise
        except Exception:
            if attempt == retries - 1:
                raise
            time.sleep(5)
    raise RuntimeError("unreachable")


def write_doc(out: list[dict], models_used: list[str]) -> Path:
    doc = {"registration": "R-KN-07-title-paraphrase",
           "run_at": datetime.now(timezone.utc).isoformat(),
           "model_requested": MODEL_REQUESTED,
           "model": models_used[0] if len(models_used) == 1 else "mixed",
           "models_used": models_used,
           "temperature": 0.7,
           "n": len(out), "paraphrases": out}
    path = AR / "title_paraphrases.json"
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def main() -> None:
    bench = json.loads((AR / "benchmark.json").read_text(encoding="utf-8"))
    singles = [q for q in bench["items"] if q["category"] == "single"]
    key = load_key()

    path = AR / "title_paraphrases.json"
    done: dict[str, dict] = {}
    if path.exists():
        prev = json.loads(path.read_text(encoding="utf-8"))
        done = {r["id"]: r for r in prev.get("paraphrases", [])}

    out: list[dict] = []
    models_used: list[str] = []
    for i, it in enumerate(singles):
        if it["id"] in done:
            out.append(done[it["id"]])
            continue
        prompt = PROMPT.format(q=it["question"], title=it.get("title_hint", ""))
        ans, used = None, None
        for model in MODELS:
            try:
                ans = chat(model, key, prompt)
                used = model
                break
            except Exception as exc:
                print(f"  {it['id']} {model} failed: {exc}", flush=True)
        if ans is None:
            write_doc(out, models_used)
            raise SystemExit("all models failed; partial results saved")
        ans = re.sub(r"^(改写后的问题|问题)[:：]?\s*", "", ans).strip().strip('"')
        out.append({"id": it["id"], "paraphrase": ans,
                    "original": it["question"], "model": used})
        if used not in models_used:
            models_used.append(used)
        write_doc(out, models_used)
        if (i + 1) % 5 == 0:
            print(f"  {i+1}/{len(singles)}", flush=True)

    write_doc(out, models_used)
    print("written title_paraphrases.json n=", len(out), "models=", models_used)
    for r in out[:5]:
        print(" ", r["id"], "|", r["paraphrase"][:60])


if __name__ == "__main__":
    main()
