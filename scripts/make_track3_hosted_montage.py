"""S8 托管平台实测存档合成:R-NX-10 编号截图等比放入 1080p 深色画布+标题条。

产出 artifacts/demo-video-track3/stills/s8_hosted_{1..4}.png
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "artifacts/nexent-platform-acceptance/evidence/hosted-qa-2026-10-25"
OUT = ROOT / "artifacts/demo-video-track3/stills"
OUT.mkdir(parents=True, exist_ok=True)

W, H = 1920, 1080
BG = (10, 26, 46)

PICKS = [
    ("04-调用详情-调用链-LLM-MCP-LLM.png", "托管运行调用链:LLM → MCP → LLM"),
    ("08-MCP调用2-输出-17条事件真实数据.png", "MCP knowledge 工具真实返回:17 条事件数据"),
    ("09-预览-运行成功50s-事件数据回答.png", "托管平台内运行成功:50s 完整回答"),
    ("11-结构化回答-evt_demo_0001坐标置信度.png", "结构化回答:事件坐标与置信度逐项可溯"),
]

F_TITLE = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 52)
F_CAP = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 34)
F_TAG = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 24)


def compose(src_name: str, caption: str, idx: int) -> None:
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)
    draw.text((110, 70), "华为 AgentArts 托管平台 · 实测存档", font=F_TITLE, fill=(232, 241, 248))
    tag = "R-NX-08 / R-NX-10 · 2026-10 实测"
    tw = draw.textlength(tag, font=F_TAG)
    draw.rounded_rectangle([(W - 110 - tw - 36, 74), (W - 110 + 18, 128)], radius=27, outline=(255, 120, 100), width=2)
    draw.text((W - 110 - tw - 12, 88), tag, font=F_TAG, fill=(255, 143, 122))

    src = Image.open(SRC / src_name).convert("RGB")
    # 内容区:标题条下 y=170..870,截图 contain
    area_w, area_h = W - 220, 700
    scale = min(area_w / src.width, area_h / src.height)
    fitted = src.resize((int(src.width * scale), int(src.height * scale)), Image.LANCZOS)
    x = (W - fitted.width) // 2
    y = 180 + (area_h - fitted.height) // 2
    # 细边框
    img.paste(fitted, (x, y))
    draw.rectangle([(x - 2, y - 2), (x + fitted.width + 1, y + fitted.height + 1)], outline=(30, 69, 104), width=2)
    draw.text((110, 142), caption, font=F_CAP, fill=(94, 200, 255))
    out = OUT / f"s8_hosted_{idx}.png"
    img.save(out)
    print("saved:", out.name)


for i, (name, cap) in enumerate(PICKS, 1):
    compose(name, cap, i)
