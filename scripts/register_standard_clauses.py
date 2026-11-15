"""标准条款知识模型证据生成：现行《生态环境法典》条款级录入 + 已废止《海洋环境保护法》替代关系登记。

对应评审 P0 项"建立标准条款知识模型"：
- 现行标准：《中华人民共和国生态环境法典》（2026-03-12 十四届全国人大四次会议通过，
  主席令第七十号公布，2026-08-15 施行）——海洋环境领域现行有效上位法。
- 替代关系：《中华人民共和国海洋环境保护法》（2023-10-24 修订，主席令第十二号公布，
  2024-01-01 施行）随法典施行整体废止（法典第一千二百四十二条明列），登记为
  "已废止历史版本 + superseded_by"，演示有效版本与替代关系建模。
- 条款来源：生态环境部官网全文页（服务端渲染，可直抓），原始页面 SHA256 留痕。

用法：
  python scripts/register_standard_clauses.py            # 抓取+解析，写注册表 JSON
  python scripts/register_standard_clauses.py --register # 另把条款注册为知识资产（需本地后端）

产出：
  artifacts/standard-clauses/raw/                        # 原始页面留痕
  artifacts/standard-clauses/ecological_environment_code_2026.json  # 条款级注册表
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "artifacts" / "standard-clauses"
RAW_DIR = OUT_DIR / "raw"

OFFICIAL_URL = "https://www.mee.gov.cn/ywgz/fgbz/fl/202603/t20260313_1146496.shtml"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

ARTICLE_RE = re.compile(r"^(第[一二三四五六七八九十百千零〇两]+条)")
CHAPTER_RE = re.compile(r"^(第[一二三四五六七八九十百千零〇两]+章)[　\s]*(.+)$")
NUMERAL = r"[一二三四五六七八九十百千零〇两]+"

DOMAIN_KEYWORDS = [
    "倾倒", "倾倒区", "排污口", "监测", "许可", "垃圾", "船舶", "疏浚物",
    "围填海", "溢油", "海洋环境污染", "海上焚烧", "应急预案", "生态保护",
]

# 每章条款的适用域（人工归纳，写进注册表，评委可按域检索条款）。
CHAPTER_APPLIES = {
    "一般规定": "海洋污染防治总体要求与制度衔接",
    "陆源污染物海洋污染防治": "入海排污口设置与陆源污染物排放监管",
    "工程建设项目海洋污染防治": "海洋工程建设项目的污染防治要求",
    "废弃物倾倒海洋污染防治": "海洋倾废许可、倾倒区选划与倾倒作业监管",
    "船舶海洋污染防治": "船舶污染物排放与接收管理",
}


def fetch_official_page(offline: bool = False) -> tuple[bytes, str]:
    cached = RAW_DIR / "ecological_environment_code_mee_20260313.html"
    if offline and cached.exists():
        raw = cached.read_bytes()
        return raw, hashlib.sha256(raw).hexdigest()
    req = urllib.request.Request(OFFICIAL_URL, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read()
    digest = hashlib.sha256(raw).hexdigest()
    return raw, digest


def html_to_lines(raw: bytes) -> list[str]:
    import html as html_lib

    text = raw.decode("utf-8", "replace")
    text = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "\n", text)
    text = html_lib.unescape(text)
    return [line.strip() for line in text.split("\n") if line.strip()]


def last_index(lines: list[str], pattern: re.Pattern[str]) -> int | None:
    """取正文位置（目录在前、正文在后，取最后一次出现的标题行）。"""
    found = None
    for i, line in enumerate(lines):
        if pattern.match(line) and len(line) <= 40:
            found = i
    return found


def parse_articles(lines: list[str], start: int, end: int) -> dict[str, dict]:
    """把 [start, end) 行区间按 条款锚点 切成 {条款号: {text, line_start, line_end}}。

    行号为去标签文本行号（1 起，正文行区间内），可复现：任何人重新抓取官方页
    并按同一抽取流程处理，应得到相同行号与逐字文本（另有逐条 SHA256 双保险）。
    """
    articles: dict[str, dict] = {}
    current: str | None = None
    for idx, line in enumerate(lines[start:end], start=start + 1):
        match = ARTICLE_RE.match(line)
        if match:
            current = match.group(1)
            rest = line[match.end() :].strip()
            articles[current] = {"lines": [rest] if rest else [], "line_start": idx, "line_end": idx}
        elif current:
            articles[current]["lines"].append(line)
            articles[current]["line_end"] = idx
    out: dict[str, dict] = {}
    for no, payload in articles.items():
        text = "".join(payload["lines"])
        if text:
            out[no] = {"text": text, "line_start": payload["line_start"], "line_end": payload["line_end"]}
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--register", action="store_true", help="注册为知识资产（需本地后端）")
    parser.add_argument("--offline", action="store_true", help="复用已缓存官方页(不再联网)")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    raw, raw_sha256 = fetch_official_page(offline=args.offline)
    raw_path = RAW_DIR / "ecological_environment_code_mee_20260313.html"
    raw_path.write_bytes(raw)
    print(f"[fetch] {OFFICIAL_URL} -> {raw_path.name} ({len(raw)} bytes) sha256={raw_sha256[:16]}…")

    lines = html_to_lines(raw)

    # 正文各章边界（取最后一次出现 = 正文而非目录）
    def chapter_bounds(title: str) -> tuple[int, int]:
        pattern = re.compile(rf"^第{title}章[　\s]*{re.escape('')}|^第{title}章")
        # 标题行形如 “第十四章　废弃物倾倒海洋污染防治”
        hits = [
            i
            for i, line in enumerate(lines)
            if re.match(rf"^第{title}章[　\s]", line) and len(line) <= 40
        ]
        if not hits:
            raise SystemExit(f"未找到章节 第{title}章")
        start = hits[-1]
        return start, len(lines)

    marine_idx = None
    for i, line in enumerate(lines):
        if line.startswith("第四分编") and "海洋污染防治" in line and len(line) <= 30:
            marine_idx = i  # 正文在后，循环取最后一次
    if marine_idx is None:
        raise SystemExit("未找到 第四分编 海洋污染防治")

    # 分编内各章（第十一章~第十五章）的正文行号
    chapter_lines = {
        "一般规定": marine_idx,
        "陆源污染物海洋污染防治": None,
        "工程建设项目海洋污染防治": None,
        "废弃物倾倒海洋污染防治": None,
        "船舶海洋污染防治": None,
    }
    for i in range(marine_idx, min(marine_idx + 200, len(lines))):
        match = CHAPTER_RE.match(lines[i])
        if match and match.group(2) in chapter_lines:
            chapter_lines[match.group(2)] = i
    ends = sorted(v for v in chapter_lines.values() if v is not None and v != marine_idx) + [
        marine_idx + 200
    ]
    ranges: dict[str, tuple[int, int]] = {}
    for name, start in chapter_lines.items():
        if name == "一般规定":
            ranges[name] = (start, chapter_lines["陆源污染物海洋污染防治"] or start)
        else:
            nxt = min([e for e in ends if e > start], default=start + 60)
            ranges[name] = (start, nxt)

    clauses: list[dict[str, object]] = []
    chapter_clause_meta: dict[str, dict] = {}
    plan = {"一般规定": 2, "陆源污染物海洋污染防治": 2, "工程建设项目海洋污染防治": 1,
            "废弃物倾倒海洋污染防治": None, "船舶海洋污染防治": 2}
    for chapter, limit in plan.items():
        start, end = ranges[chapter]
        articles = parse_articles(lines, start + 1, end)
        nos = list(articles)
        picked = nos if limit is None else nos[:limit]
        for no in picked:
            payload = articles[no]
            text = payload["text"]
            keywords = [kw for kw in DOMAIN_KEYWORDS if kw in text]
            clauses.append(
                {
                    "clause_no": no,
                    "chapter": chapter,
                    "chapter_applies_to": CHAPTER_APPLIES[chapter],
                    "text": text,
                    "keywords": keywords,
                }
            )
        chapter_clause_meta[chapter] = {
            no: {"line_start": articles[no]["line_start"], "line_end": articles[no]["line_end"]}
            for no in picked
        }

    # 施行与废止条款（第一千二百四十二条）：法典施行日期 + 废止清单
    whole = parse_articles(lines, 0, len(lines))
    final_clause = whole.get("第一千二百四十二条") or {}
    if final_clause:
        clauses.append(
            {
                "clause_no": "第一千二百四十二条",
                "chapter": "附则",
                "chapter_applies_to": "法典施行日期与旧法废止清单（替代关系依据）",
                "text": final_clause["text"],
                "keywords": ["施行", "废止", "海洋环境保护法"],
            }
        )
        chapter_clause_meta["附则"] = {
            "第一千二百四十二条": {
                "line_start": final_clause["line_start"],
                "line_end": final_clause["line_end"],
            }
        }

    text_blob = "\n".join(f"{c['clause_no']} {c['text']}" for c in clauses)
    text_sha256 = hashlib.sha256(text_blob.encode("utf-8")).hexdigest()
    # 逐条来源:行号(官方页去标签文本,可复现)+字符偏移(text_blob 内)+逐条 SHA256
    cursor = 0
    for c in clauses:
        seg = f"{c['clause_no']} {c['text']}"
        meta = chapter_clause_meta.get(c["chapter"], {}).get(c["clause_no"], {})
        c["source_line_start"] = meta.get("line_start")
        c["source_line_end"] = meta.get("line_end")
        c["char_offset_start"] = cursor
        c["char_offset_end"] = cursor + len(seg)
        c["sha256"] = hashlib.sha256(c["text"].encode("utf-8")).hexdigest()
        cursor += len(seg) + 1

    registry = {
        "artifact_type": "standard_clause_registry",
        "registration": "R-KN-10",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "standards": [
            {
                "standard_code": "EEC-2026",
                "internal_label": "内部登记码（生态环境法典），非官方文号",
                "title": "中华人民共和国生态环境法典",
                "status": "现行有效",
                "promulgation": {
                    "adopted_by": "第十四届全国人民代表大会第四次会议",
                    "adopted_on": "2026-03-12",
                    "presidential_order": "主席令第七十号",
                    "effective_from": "2026-08-15",
                },
                "official_urls": [OFFICIAL_URL],
                "source_note": "生态环境部官网全文页（服务端渲染），原始页面留痕于 raw/",
                "sha256": {
                    "raw_page_html": raw_sha256,
                    "extracted_clauses_text": text_sha256,
                },
                "retrieved_at": time.strftime("%Y-%m-%d"),
                "supersedes": [
                    {
                        "standard_code": "MEPL-2023-REV",
                        "title": "中华人民共和国海洋环境保护法（2023 修订）",
                        "presidential_order": "主席令第十二号",
                        "effective_from": "2024-01-01",
                        "repealed_on": "2026-08-15",
                        "repeal_basis": "生态环境法典第一千二百四十二条明列废止",
                        "status": "已废止（历史版本）",
                        "official_reference": "https://www.news.cn/politics/leaders/2023-10/24/c_1129935360.htm",
                    }
                ],
                "clause_count": len(clauses),
                "clauses": clauses,
                "honest_boundary": [
                    "条款原文逐字摘自官方全文页；适用域与关键词为人工归纳，非官方释义",
                    "海洋环境保护法内容编入法典的具体条文号映射未逐条核对，仅登记废止事实",
                    "本表不替代执法依据；演示口径为'条款级检索与溯源能力'，非法律意见",
                ],
            }
        ],
    }

    out_path = OUT_DIR / "ecological_environment_code_2026.json"
    out_path.write_text(json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[registry] {out_path} clauses={len(clauses)}")
    for clause in clauses:
        preview = clause["text"][:28].replace("\n", "")
        print(f"  {clause['clause_no']} [{clause['chapter']}] {preview}…")
    if args.register:
        register_assets(registry)


def register_assets(registry: dict) -> None:
    """把条款注册为知识资产（本地后端 API），并登记已废止旧法的替代关系资产。"""
    import os
    import sys

    base = os.environ.get("QA_BASE", "http://127.0.0.1:18002")
    token_file = os.environ.get("QA_TOKEN_FILE")
    if not token_file or not Path(token_file).exists():
        print("[register] 缺 QA_TOKEN_FILE，跳过资产注册")
        return
    token = Path(token_file).read_text(encoding="utf-8").strip()

    import urllib.request

    def post(path: str, payload: dict) -> dict:
        req = urllib.request.Request(
            base + path,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))

    std = registry["standards"][0]
    flat_text = "\n".join(
        f"【{c['clause_no']}·{c['chapter']}】{c['text']}" for c in std["clauses"]
    )
    flat_text += (
        f"\n【施行与废止】{std['title']}自{std['promulgation']['effective_from']}起施行；"
        "《中华人民共和国海洋环境保护法（2023修订）》随本法施行整体废止。"
    )
    payload = {
        "asset_type": "document",
        "title": "中华人民共和国生态环境法典（海洋污染防治条款摘录）",
        "description": (
            "现行有效上位法的条款级知识资产：登记发布机关、文号、施行日期、官方URL、"
            "SHA256 与逐条原文；同批登记已废止《海洋环境保护法》的替代关系。"
        ),
        "source_uri": OFFICIAL_URL,
        "source_system": "mee.gov.cn 官方全文页",
        "region": "全国",
        "security_level": "public",
        "standard_codes": ["EEC-2026", "MEPL-2023-REV"],
        "tags": ["生态环境法典", "海洋污染防治", "倾倒", "排污口", "现行有效", "条款级"],
        "attributes": {
            "standard_registry_ref": "artifacts/standard-clauses/ecological_environment_code_2026.json",
            "sha256_raw_page": std["sha256"]["raw_page_html"],
            "sha256_clauses_text": std["sha256"]["extracted_clauses_text"],
            "effective_from": std["promulgation"]["effective_from"],
            "presidential_order": std["promulgation"]["presidential_order"],
        },
        "initial_content": {
            "content_text": flat_text,
            "content_json": {
                "standard_code": std["standard_code"],
                "status": std["status"],
                "clauses": [
                    {k: c[k] for k in ("clause_no", "chapter", "chapter_applies_to", "text", "keywords")}
                    for c in std["clauses"]
                ],
            },
            "extraction_method": "official_fulltext_clause_extraction",
            "extraction_confidence": 1.0,
            "language": "zh-CN",
            "valid_from": "2026-08-15T00:00:00+08:00",
            "metadata": {
                "record_type": "standard_clauses_current",
                "clause_count": len(std["clauses"]),
            },
        },
    }
    result = post("/api/v1/knowledge/assets", payload)
    print("[register] 法典条款资产:", result.get("code"), (result.get("data") or {}).get("asset_id"))

    repealed = std["supersedes"][0]
    repealed_payload = {
        "asset_type": "document",
        "title": "中华人民共和国海洋环境保护法（2023修订）【已废止·历史版本】",
        "description": (
            "已废止历史版本登记：2024-01-01 施行，随《生态环境法典》2026-08-15 施行整体废止"
            "（法典第一千二百四十二条明列）。登记替代关系，用于演示有效版本治理；"
            "本资产不含该法条款原文。"
        ),
        "source_uri": repealed["official_reference"],
        "source_system": "新华社受权发布（主席令第十二号）",
        "region": "全国",
        "security_level": "public",
        "standard_codes": ["MEPL-2023-REV"],
        "tags": ["已废止", "历史版本", "被生态环境法典替代", "海洋环境保护法"],
        "attributes": {
            "status": "repealed",
            "repealed_on": repealed["repealed_on"],
            "superseded_by": "EEC-2026",
            "effective_from": repealed["effective_from"],
            "presidential_order": repealed["presidential_order"],
        },
        "initial_content": {
            "content_text": (
                "《中华人民共和国海洋环境保护法》（2023-10-24 第十四届全国人大常委会第六次会议修订通过，"
                "主席令第十二号公布，2024-01-01 施行）已随《中华人民共和国生态环境法典》"
                "（2026-03-12 通过，主席令第七十号公布）自 2026-08-15 起施行而整体废止"
                "（法典第一千二百四十二条明列废止清单）。本登记仅记录版本状态与替代关系，"
                "不收录该法条款原文；现行海洋环境领域请求应检索 EEC-2026（生态环境法典）。"
            ),
            "extraction_method": "manual_registry",
            "extraction_confidence": 1.0,
            "language": "zh-CN",
            "valid_from": "2024-01-01T00:00:00+08:00",
            "valid_to": "2026-08-15T00:00:00+08:00",
            "metadata": {"record_type": "standard_clauses_repealed"},
        },
    }
    result2 = post("/api/v1/knowledge/assets", repealed_payload)
    print("[register] 废止旧法登记资产:", result2.get("code"), (result2.get("data") or {}).get("asset_id"))


if __name__ == "__main__":
    main()
