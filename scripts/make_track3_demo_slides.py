"""赛道三演示视频静态卡生成(1920×1080,深海主题,Microsoft YaHei)。

产出 artifacts/demo-video-track3/slides/{s1_title,s10_close}.png
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "artifacts" / "demo-video-track3" / "slides"
OUT.mkdir(parents=True, exist_ok=True)

W, H = 1920, 1080
BG = (10, 26, 46)
ACCENT = (94, 200, 255)
GREEN = (43, 213, 118)
TEXT = (232, 241, 248)
MUTED = (159, 182, 201)

FONT_DIR = Path("C:/Windows/Fonts")


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    name = "msyhbd.ttc" if bold else "msyh.ttc"
    return ImageFont.truetype(str(FONT_DIR / name), size)


def base_canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)
    # 顶部与底部的细微光晕带
    for y in range(H):
        t = y / H
        if t < 0.18:
            a = int(28 * (1 - t / 0.18))
            draw.line([(0, y), (W, y)], fill=(BG[0] + a, BG[1] + a + 6, BG[2] + a + 14))
        elif t > 0.86:
            a = int(20 * ((t - 0.86) / 0.14))
            draw.line([(0, y), (W, y)], fill=(BG[0] + a, BG[1] + a, BG[2] + a + 8))
    # 网格点阵
    for x in range(80, W, 120):
        for y in range(90, H, 120):
            draw.ellipse([(x, y), (x + 3, y + 3)], fill=(30, 69, 104))
    return img, draw


def center_text(draw, y, text, f, color, letter_spacing=0):
    if letter_spacing:
        widths = [draw.textlength(ch, font=f) + letter_spacing for ch in text]
        total = sum(widths) - letter_spacing
        x = (W - total) / 2
        for ch, w in zip(text, widths):
            draw.text((x, y), ch, font=f, fill=color)
            x += w
    else:
        w = draw.textlength(text, font=f)
        draw.text(((W - w) / 2, y), text, font=f, fill=color)


def s1_title() -> None:
    img, draw = base_canvas()
    center_text(draw, 300, "华为 ICT 大赛 · 创新赛赛道三", font(34), ACCENT, letter_spacing=6)
    center_text(draw, 386, "基于 Nexent 的领域资产认知智能体", font(40), MUTED)
    center_text(draw, 470, "探海灵眸 Oceanus", font(110, bold=True), TEXT)
    # 分隔线
    draw.line([(760, 640), (1160, 640)], fill=(30, 69, 104), width=3)
    center_text(draw, 680, "面向海洋环境治理,把原始文件变成可定位、可审计的证据链", font(34), TEXT)
    chips = ["多模态资产认知", "智能体编排 · MCP/Skill", "本体 · 标准条款", "检索推理 · 决策溯源"]
    f_chip = font(26)
    widths = [draw.textlength(t, font=f_chip) + 48 for t in chips]
    total = sum(widths) + 24 * (len(chips) - 1)
    x = (W - total) / 2
    for t, w in zip(chips, widths):
        draw.rounded_rectangle([(x, 800), (x + w, 858)], radius=29, outline=(30, 69, 104), width=2)
        draw.text((x + 24, 808), t, font=f_chip, fill=MUTED)
        x += w + 24
    center_text(draw, 940, "福州理工学院 · 潮汐守望队 · 李涌翔", font(24), (95, 122, 146), letter_spacing=2)
    img.save(OUT / "s1_title.png")
    print("s1 ok")


def s10_close() -> None:
    img, draw = base_canvas()
    center_text(draw, 210, "一条完整、不可伪造的证据链", font(56, bold=True), TEXT)
    steps = [
        "原始文件\nSHA256",
        "解析区域\npage+bbox",
        "资产版本",
        "标准条款",
        "本体",
        "MCP 调用",
        "推理结论",
        "审计回溯",
    ]
    box_w, box_h, gap = 200, 110, 24
    total = len(steps) * box_w + (len(steps) - 1) * gap
    x0 = (W - total) / 2
    f_step = font(24)
    f_sub = font(17)
    for i, label in enumerate(steps):
        x = x0 + i * (box_w + gap)
        draw.rounded_rectangle(
            [(x, 380), (x + box_w, 380 + box_h)], radius=14,
            fill=(15, 39, 64), outline=(30, 69, 104), width=2,
        )
        lines = label.split("\n")
        if len(lines) == 2:
            draw.text((x + (box_w - draw.textlength(lines[0], font=f_step)) / 2, 400), lines[0], font=f_step, fill=TEXT)
            draw.text((x + (box_w - draw.textlength(lines[1], font=f_sub)) / 2, 442), lines[1], font=f_sub, fill=GREEN)
        else:
            draw.text((x + (box_w - draw.textlength(label, font=f_step)) / 2, 415), label, font=f_step, fill=TEXT)
        if i < len(steps) - 1:
            ay = 380 + box_h / 2
            draw.line([(x + box_w + 4, ay), (x + box_w + gap - 4, ay)], fill=ACCENT, width=3)
            draw.polygon([(x + box_w + gap - 12, ay - 6), (x + box_w + gap - 4, ay), (x + box_w + gap - 12, ay + 6)], fill=ACCENT)
    center_text(draw, 560, "每一环都由可复现脚本产出并留痕:SHA256、page+bbox、登记号、单元测试、真机运行记录", font(28), MUTED)
    regs = "R-KN-09 引用审计   ·   R-KN-10 条款模型   ·   R-KN-11 多模态闭环   ·   R-NX-08/10 托管实测   ·   R-KN-07 检索基准"
    center_text(draw, 640, regs, font(24), ACCENT)
    center_text(draw, 790, "探海灵眸 Oceanus", font(64, bold=True), TEXT)
    center_text(draw, 890, "谢谢观看", font(30), MUTED, letter_spacing=10)
    img.save(OUT / "s10_close.png")
    print("s10 ok")


if __name__ == "__main__":
    s1_title()
    s10_close()
