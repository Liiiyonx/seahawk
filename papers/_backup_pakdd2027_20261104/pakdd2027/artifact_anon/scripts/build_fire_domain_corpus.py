#!/usr/bin/env python3
"""Build the second regulatory domain (fire safety) inside the isolated stack.

Pipeline (all against http://127.0.0.1:18001, the isolated compose stack in
deploy/docker-compose.fire.yml -- the production 27-asset corpus is untouched):

  1. purge the seeded demo knowledge rows (demo corpus is marine-domain)
  2. harvest public fire-safety regulatory documents (open web: gov.cn /
     mem.gov.cn / standards notices), extract main text from HTML
  3. register each document as a versioned knowledge asset
  4. run deterministic ontology extraction, approve all candidates, publish
     (mirrors the marine-domain lifecycle; LLM extraction off -- rule-based
     only, same as the marine corpus's rule layer)

Writes artifacts/knowledge-retrieval-eval/fire_domain_manifest.json with
asset ids, version ids, ontology version id, node/relation counts.
"""
from __future__ import annotations

import json
import re
import time
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AR = ROOT / "artifacts" / "knowledge-retrieval-eval"
API = "http://127.0.0.1:18001/api/v1"
USER, PASS = "admin", "admin123456"

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

# Public regulatory texts: full official documents or authoritative reposts.
# Chosen for diversity of instrument types (regulations, rules, standards
# notices, technical codes) matching the marine corpus's mix.
SOURCES = [
    ("FIRE-LAW", "中华人民共和国消防法（2021修正）",
     "https://www.samr.gov.cn/zw/zfxxgk/fdzdgknr/bgt/art/2023/art_e9e34f0731c249a891ea9c925e17f237.html"),
    ("FIRE-HIGHRISE", "高层民用建筑消防安全管理规定",
     "https://www.mem.gov.cn/gk/zfxxgkpt/fdzdgknr/gz11/202106/t20210621_405573.shtml"),
    ("FIRE-TECHSVC", "社会消防技术服务管理规定",
     "https://www.mem.gov.cn/gk/zfxxgkpt/fdzdgknr/202109/t20210923_398961.shtml"),
    ("FIRE-FIREINV", "火灾事故调查规定",
     "https://www.mem.gov.cn/gk/zfxxgkpt/fdzdgknr/gz11/201207/t20120717_405721.shtml"),
    ("FIRE-SUPERVISE", "消防监督检查规定",
     "https://www.mem.gov.cn/gk/zfxxgkpt/fdzdgknr/gz11/201207/t20120717_405707.shtml"),
    ("FIRE-UNITS", "机关、团体、企业、事业单位消防安全管理规定",
     "https://www.gov.cn/gongbao/content/2001/content_60947.htm"),
    ("FIRE-PRODUCT", "消防产品监督管理规定",
     "https://www.mem.gov.cn/gk/zfxxgkpt/fdzdgknr/gz11/201208/t20120813_405722.shtml"),
    ("FIRE-ENGINEER", "注册消防工程师管理规定",
     "https://www.mem.gov.cn/gk/zfxxgkpt/fdzdgknr/gz11/201703/t20170316_405724.shtml"),
    ("FIRE-DESIGNREVIEW", "建设工程消防设计审查验收管理暂行规定",
     "https://www.gov.cn/zhengce/202309/content_6901878.htm"),
]


class TextExtract(HTMLParser):
    """Main-content text extractor: skip scripts/styles, keep block text."""

    SKIP = {"script", "style", "nav", "header", "footer"}

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        if tag in ("p", "div", "br", "li", "h1", "h2", "h3", "h4", "tr"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def fetch_text(url: str) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
    if raw[:2] == b"\x1f\x8b":  # some CDNs force gzip regardless of Accept-Encoding
        import gzip
        raw = gzip.decompress(raw)
    html = raw.decode("utf-8", errors="ignore")
    p = TextExtract()
    p.feed(html)
    text = "".join(p.parts)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)  # strip control chars
    text = re.sub(r"[ \t\u3000]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    # keep the legal core: from first article marker or 800 chars in
    m = re.search(r"(第一章|第一条|为了)", text)
    if m:
        text = text[m.start():]
    return text.strip()


def token_headers() -> dict:
    tok = urllib.request.Request(
        f"{API}/auth/login",
        data=json.dumps({"username": USER, "password": PASS}).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(tok, timeout=30) as r:
        d = json.loads(r.read().decode())
    return {"Authorization": "Bearer " + d["data"]["access_token"],
            "Content-Type": "application/json"}


def api(path: str, payload=None, headers=None, method=None):
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
    req = urllib.request.Request(
        API + path, data=body, headers=headers or {"Content-Type": "application/json"},
        method=method or ("POST" if body is not None else "GET"))
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())


def main() -> int:
    H = token_headers()

    # 1. purge demo knowledge rows via psql inside the isolated container
    import subprocess
    purge = (
        "docker exec seasight-fire-postgres psql -U seasight -d seasight -c \""
        "TRUNCATE t_knowledge_asset_version, t_knowledge_asset, "
        "t_ontology_relation, t_ontology_node, t_ontology_version, "
        "t_decision_evidence, t_decision_trace CASCADE;\"")
    print(subprocess.run(purge, shell=True, capture_output=True, text=True).stdout.strip())

    manifest = {"built_at": datetime.now(timezone.utc).isoformat(),
                "stack": "isolated fire-domain (deploy/docker-compose.fire.yml)",
                "assets": [], "errors": []}
    for slug, title, url in SOURCES:
        try:
            text = fetch_text(url)
            if len(text) < 800:
                raise ValueError(f"text too short: {len(text)}")
            asset_id = slug
            payload = {
                "asset_id": asset_id, "asset_type": "document", "title": title,
                "description": f"第二监管域（消防）公开法规文本: {title}",
                "source_uri": url, "source_system": "公开法规采集",
                "mime_type": "text/plain", "region": "全国", "security_level": "public",
                "tags": ["消防", "第二监管域"],
                "initial_content": {"content_text": text,
                                    "extraction_method": "html_text_rule"}}
            r = api("/knowledge/assets", payload, H)
            vid = r["data"]["versions"][0]["version_id"]
            manifest["assets"].append({"asset_id": asset_id, "title": title,
                                       "source_url": url, "version_id": vid,
                                       "chars": len(text)})
            print(f"  registered {asset_id} ({len(text)} chars)")
            time.sleep(0.4)
        except Exception as exc:
            manifest["errors"].append({"url": url, "error": f"{type(exc).__name__}: {exc}"[:200]})
            print(f"  SKIP {title}: {type(exc).__name__} {str(exc)[:80]}")

    if len(manifest["assets"]) < 6:
        print("too few sources survived:", len(manifest["assets"]))
        (AR / "fire_domain_manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return 1

    # 4. deterministic ontology extraction over all registered versions
    vids = [a["version_id"] for a in manifest["assets"]]
    created = api("/knowledge/ontology/versions",
                  {"name": "fire-domain-ontology",
                   "description": "消防第二域本体（规则抽取）"}, H)
    ov_id = created["data"]["version_id"]
    ex = api("/knowledge/ontology/extract", {
        "ontology_version_id": ov_id, "asset_version_ids": vids,
        "max_nodes": 30, "max_relations": 60}, H)
    nodes = ex["data"].get("nodes", [])
    rels = ex["data"].get("relations", [])
    print(f"extracted: {len(nodes)} nodes, {len(rels)} relations")

    # approve all candidates (rule-based extraction, mirrors marine lifecycle)
    for n in nodes:
        api(f"/knowledge/ontology/nodes/{n['node_id']}/review",
            {"decision": "approved", "note": "pilot auto-approve (rule-based)"}, H)
    for rel in rels:
        api(f"/knowledge/ontology/relations/{rel['relation_id']}/review",
            {"decision": "approved", "note": "pilot auto-approve (rule-based)"}, H)
    pub = api(f"/knowledge/ontology/versions/{ov_id}/publish", {}, H)
    manifest["ontology_version_id"] = ov_id
    manifest["nodes"] = len(nodes)
    manifest["relations"] = len(rels)
    manifest["published"] = pub["data"].get("status", "published")

    (AR / "fire_domain_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print("written fire_domain_manifest.json;",
          len(manifest["assets"]), "assets;",
          manifest.get("nodes"), "nodes;",
          manifest.get("relations"), "relations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
