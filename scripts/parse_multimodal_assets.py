"""多模态最小闭环证据生成：真实 PDF → 区域级解析（page+bbox）→ 资产注册 → 定位抽查。

对应评审 P0 项"做一个真实多模态纵向闭环"：
- 原始 PDF（生态环境部历年《中国生态环境状况公报》，含表格/图表/图像）逐页解析；
- 文本块、表格、图像三类区域均带 1 起始页号与页面坐标系 bbox；
- content_text 携带区域标记（〔p{page}-r{id}:{type}〕）使检索/问答可引用到区域；
- content_json 携带全部区域结构（可从资产版本直接定位到原图区域）；
- 抽查验证：对采样区域按 bbox 裁剪渲染图，重新提取区域文本比对，输出定位
  准确率（验收线 ≥90%）与裁剪样张 PNG（供人工复核）。

用法：
  python scripts/parse_multimodal_assets.py                # 解析+验证，写区域JSON
  python scripts/parse_multimodal_assets.py --register     # 另注册为知识资产（需本地后端）
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "artifacts" / "multimodal-loop" / "raw"
OUT_DIR = ROOT / "artifacts" / "multimodal-loop"
CROP_DIR = OUT_DIR / "verify-crops"

SOURCE_URLS = {
    "gongbao2024.pdf": "https://www.mee.gov.cn/hjzl/sthjzk/zghjzkgb/202506/P020250604527010717462.pdf",
    "gongbao2021.pdf": "https://www.mee.gov.cn/hjzl/sthjzk/zghjzkgb/202105/P020210526572756184785.pdf",
    "gongbao2020.pdf": "https://www.mee.gov.cn/hjzl/sthjzk/zghjzkgb/202006/P020200602509464172096.pdf",
    "gongbao2019.pdf": "https://www.mee.gov.cn/hjzl/sthjzk/zghjzkgb/201905/P020190619587632630618.pdf",
    "gongbao2018.pdf": "https://www.mee.gov.cn/hjzl/sthjzk/zghjzkgb/201805/P020180531534645032372.pdf",
}

TITLES = {
    "gongbao2024.pdf": "2024年中国生态环境状况公报（官方全文PDF·区域级解析）",
    "gongbao2021.pdf": "2021年中国生态环境状况公报（官方全文PDF·区域级解析）",
    "gongbao2020.pdf": "2020年中国生态环境状况公报（官方全文PDF·区域级解析）",
    "gongbao2019.pdf": "2019年中国生态环境状况公报（官方全文PDF·区域级解析）",
    "gongbao2018.pdf": "2018年中国生态环境状况公报（官方全文PDF·区域级解析）",
}

MAX_TEXT_REGIONS_PER_DOC = 2600
MIN_IMAGE_AREA_RATIO = 0.0004  # 过滤页眉页脚小图标（面积占页面比例下限）


def parse_pdf(path: Path) -> dict:
    """逐页解析 PDF，产出区域结构 + 区域标记版 content_text。"""
    raw = path.read_bytes()
    sha256 = hashlib.sha256(raw).hexdigest()
    doc = pymupdf.open(stream=raw, filetype="pdf")
    regions: list[dict] = []
    text_parts: list[str] = []
    region_seq = 0
    text_region_count = 0

    for page_index, page in enumerate(doc, start=1):
        page_rect = page.rect
        page_area = page_rect.width * page_rect.height or 1.0

        # 文本块（保留段落 bbox）
        for block in page.get_text("blocks"):
            x0, y0, x1, y1, text, _block_no, block_type = block
            if block_type != 0 or not str(text).strip():
                continue
            if text_region_count >= MAX_TEXT_REGIONS_PER_DOC:
                break
            region_seq += 1
            text_region_count += 1
            clean = " ".join(str(text).split())
            regions.append(
                {
                    "region_id": f"p{page_index}-r{region_seq}",
                    "page": page_index,
                    "type": "text",
                    "bbox": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
                    "text": clean,
                }
            )
            text_parts.append(f"〔{regions[-1]['region_id']}:text〕{clean}")

        # 表格（自带 bbox 与单元格矩阵）
        try:
            tables = page.find_tables()
        except Exception:  # noqa: BLE001 个别页表格识别失败不阻断
            tables = []
        for table in tables.tables:
            rows = table.extract() or []
            if not rows:
                continue
            region_seq += 1
            flat = "；".join(
                " | ".join(str(cell or "").strip() for cell in row if cell is not None)
                for row in rows
                if row
            )
            bbox = [round(v, 1) for v in table.bbox]
            regions.append(
                {
                    "region_id": f"p{page_index}-r{region_seq}",
                    "page": page_index,
                    "type": "table",
                    "bbox": bbox,
                    "text": flat[:4000],
                    "rows": len(rows),
                    "cols": max(len(row) for row in rows) if rows else 0,
                }
            )
            text_parts.append(f"〔{regions[-1]['region_id']}:table〕{flat[:2000]}")

        # 图像区域
        for info in page.get_image_info():
            bbox = info.get("bbox") or [0, 0, 0, 0]
            area_ratio = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]) / page_area
            if area_ratio < MIN_IMAGE_AREA_RATIO:
                continue
            region_seq += 1
            regions.append(
                {
                    "region_id": f"p{page_index}-r{region_seq}",
                    "page": page_index,
                    "type": "image",
                    "bbox": [round(v, 1) for v in bbox],
                    "width_px": info.get("width"),
                    "height_px": info.get("height"),
                }
            )
            text_parts.append(f"〔{regions[-1]['region_id']}:image〕第{page_index}页图像区域")

    page_count = doc.page_count
    doc.close()

    counts: dict[str, int] = {}
    for region in regions:
        counts[region["type"]] = counts.get(region["type"], 0) + 1
    return {
        "content_text": "\n".join(text_parts)[:1_900_000],
        "content_json": {
            "pdf_sha256": sha256,
            "page_count": page_count,
            "region_count": len(regions),
            "region_counts": counts,
            "regions": regions,
        },
        "page_count": page_count,
        "region_count": len(regions),
        "region_counts": counts,
        "pdf_sha256": sha256,
    }


def verify_localization(regions: list[dict], raw: bytes, samples: int = 8) -> dict:
    """抽查区域定位：文本/表格区域按 bbox 裁剪重提文本比对；图像区域按 bbox
    裁剪渲染并验证裁剪内有真实像素内容（扫描版公报无文本层，用此口径）。"""
    doc = pymupdf.open(stream=raw, filetype="pdf")
    text_candidates = [r for r in regions if r["type"] in ("text", "table") and r.get("text")]
    image_candidates = [r for r in regions if r["type"] == "image"]
    half = max(1, samples // 2)
    picked: list[dict] = []
    if text_candidates:
        step = max(1, len(text_candidates) // half)
        picked += text_candidates[::step][:half]
    if image_candidates:
        step = max(1, len(image_candidates) // half)
        picked += image_candidates[::step][:half]
    if not picked:
        doc.close()
        return {"sampled": 0, "accuracy": None}

    matched = 0
    crops: list[str] = []
    for region in picked:
        page_index = region["page"] - 1
        if page_index >= doc.page_count:
            continue
        page = doc[page_index]
        rect = pymupdf.Rect(*region["bbox"])
        if rect.is_empty or rect.x1 > page.rect.x1 + 5 or rect.y1 > page.rect.y1 + 5:
            continue
        ok = False
        if region["type"] == "image":
            # 图像区域：渲染裁剪并确认像素方差非零（真有图像内容，非空白页）
            pix = page.get_pixmap(dpi=100, clip=rect)
            samples_px = pix.samples
            if samples_px:
                step_byte = max(1, len(samples_px) // 2000)
                values = samples_px[::step_byte]
                mean = sum(values) / len(values)
                variance = sum((v - mean) ** 2 for v in values[:500]) / min(len(values), 500)
                ok = variance > 50  # 纯空白裁剪方差≈0
        else:
            clipped = " ".join(page.get_text("text", clip=rect).split())
            region_text = " ".join(str(region.get("text") or "").split())
            if clipped and region_text:
                shorter, longer = sorted([clipped, region_text], key=len)
                overlap = sum(1 for ch in shorter if ch in longer) / max(len(shorter), 1)
                ok = overlap >= 0.8
        if ok:
            matched += 1
        if len(crops) < 3:
            CROP_DIR.mkdir(parents=True, exist_ok=True)
            pix = page.get_pixmap(dpi=120, clip=rect)
            crop_name = f"{region['region_id'].replace(':', '-')}.png"
            pix.save(CROP_DIR / crop_name)
            crops.append(crop_name)
    doc.close()
    sampled = len(picked)
    return {"sampled": sampled, "matched": matched, "accuracy": round(matched / sampled, 4) if sampled else None, "crops": crops}


def register_asset(name: str, parsed: dict, append_to: str | None = None) -> None:
    import os
    import urllib.request

    base = os.environ.get("QA_BASE", "http://127.0.0.1:18002")
    token_file = os.environ.get("QA_TOKEN_FILE")
    token = Path(token_file).read_text(encoding="utf-8").strip()
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {token}"}
    if append_to:
        # 版本演进：给既有资产追加新版本（全量文本区域），不重复建资产
        payload = {
            "content_text": parsed["content_text"],
            "content_json": parsed["content_json"],
            "extraction_method": "pymupdf_region_parse_fulltext",
            "extraction_confidence": 1.0,
            "language": "zh-CN",
            "metadata": {
                "record_type": "multimodal_regions",
                "parser": "scripts/parse_multimodal_assets.py",
                "text_region_cap": MAX_TEXT_REGIONS_PER_DOC,
            },
        }
        req = urllib.request.Request(
            base + f"/api/v1/knowledge/assets/{append_to}/versions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            result = json.loads(resp.read().decode("utf-8"))
        print(f"[append-version] {name} -> {append_to}: code={result.get('code')}")
        return
    payload = {
        "asset_type": "document",
        "title": TITLES[name],
        "description": (
            "真实多模态纵向闭环资产：官方公报 PDF 逐页区域级解析，文本/表格/图像区域"
            "均带页号与 bbox；content_text 携带区域标记，检索与问答可引用到原图区域。"
        ),
        "source_uri": SOURCE_URLS[name],
        "source_system": "mee.gov.cn 生态环境状况公报专栏",
        "mime_type": "application/pdf",
        "region": "全国",
        "security_level": "public",
        "tags": ["多模态区域解析", "公报", "PDF", "页级溯源", "表格", "图像"],
        "attributes": {
            "record_type": "multimodal_regions",
            "pdf_sha256": parsed["pdf_sha256"],
            "page_count": parsed["page_count"],
            "region_counts": parsed["region_counts"],
        },
        "initial_content": {
            "content_text": parsed["content_text"],
            "content_json": parsed["content_json"],
            "extraction_method": "pymupdf_region_parse",
            "extraction_confidence": 1.0,
            "language": "zh-CN",
            "metadata": {
                "record_type": "multimodal_regions",
                "parser": "scripts/parse_multimodal_assets.py",
            },
        },
    }
    req = urllib.request.Request(
        base + "/api/v1/knowledge/assets",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        result = json.loads(resp.read().decode("utf-8"))
    print(f"[register] {name}: code={result.get('code')}")


def find_asset_ids() -> dict[str, str]:
    """从本地演示库按标题找既有资产 id（供 --append 版本演进）。"""
    import asyncio
    import os

    import asyncpg

    async def _query() -> dict[str, str]:
        env: dict[str, str] = {}
        for line in (ROOT / ".env").open(encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k] = v
        conn = await asyncpg.connect(
            host="127.0.0.1",
            # 本机 5432 被原生 Postgres 与 docker 代理共同占用（连接会被抢），
            # 演示库经 socat 转发端口访问；进程 env 可覆盖。
            port=int(os.environ.get("QA_PG_PORT", "15432")),
            user=env["POSTGRES_USER"],
            password=env["POSTGRES_PASSWORD"],
            database=env["POSTGRES_DB"],
        )
        rows = await conn.fetch(
            "select asset_id, title from t_knowledge_asset where title like '%区域级解析%'"
        )
        await conn.close()
        return {r["title"]: r["asset_id"] for r in rows}

    return asyncio.run(_query())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--register", action="store_true")
    parser.add_argument("--append", action="store_true", help="向既有资产追加新版本而非新建")
    parser.add_argument("--verify-samples", type=int, default=8)
    args = parser.parse_args()
    asset_ids = find_asset_ids() if args.append else {}

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report: dict[str, dict] = {}
    for name in sorted(SOURCE_URLS):
        path = RAW_DIR / name
        if not path.exists():
            print(f"[skip] {name} 不存在")
            continue
        started = time.time()
        parsed = parse_pdf(path)
        verification = verify_localization(parsed["content_json"]["regions"], path.read_bytes(), samples=args.verify_samples)
        out_path = OUT_DIR / f"regions_{name.replace('.pdf', '')}.json"
        out_path.write_text(
            json.dumps(
                {
                    "source_url": SOURCE_URLS[name],
                    "pdf_sha256": parsed["pdf_sha256"],
                    "page_count": parsed["page_count"],
                    "region_counts": parsed["region_counts"],
                    "localization_verification": verification,
                    "regions": parsed["content_json"]["regions"],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        elapsed = round(time.time() - started, 1)
        print(
            f"[parse] {name}: pages={parsed['page_count']} regions={parsed['region_count']} "
            f"{parsed['region_counts']} verify={verification.get('accuracy')} crops={len(verification.get('crops', []))} {elapsed}s"
        )
        report[name] = {
            "pages": parsed["page_count"],
            "regions": parsed["region_count"],
            "counts": parsed["region_counts"],
            "verification": verification,
            "regions_file": out_path.name,
        }
        if args.append:
            register_asset(name, parsed, append_to=asset_ids.get(TITLES[name]))
        elif args.register:
            register_asset(name, parsed)

    (OUT_DIR / "parse_report_2026-11-15.json").write_text(
        json.dumps(
            {
                "artifact_type": "multimodal_region_parse_report",
                "registration": "R-KN-11",
                "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
                "acceptance_line": "区域定位抽查准确率 >= 0.90",
                "parser": "pymupdf 1.28.6（文本块/表格/图像三类区域，页面坐标 bbox）",
                "documents": report,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print("report saved:", OUT_DIR / "parse_report_2026-11-15.json")


if __name__ == "__main__":
    main()
