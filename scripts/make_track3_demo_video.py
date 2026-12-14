"""赛道三演示视频总装:分镜(storyboard.json+durations.json)→ 逐段 ffmpeg 编码 → concat → 成片。

视频源:
- still 场景: 静态图 zoompan 慢推
- live 场景(s2/s3/s4): Playwright webm 裁剪(按时长配对)
- montage 场景(s8): 4 张存档图轮播
音频: narration/{sid}.mp3 延迟 0.7s + apad;字幕: drawtext 底部字幕条(全部场景统一)。
成片: H.264 1080p30 CRF21 + AAC 160k,loudnorm,首尾淡入淡出。

用法: python scripts/make_track3_demo_video.py [--only-final]
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "artifacts" / "demo-video-track3"
SEG = WORK / "segments"
SEG.mkdir(parents=True, exist_ok=True)
FONT = "font/msyh.ttc"  # 相对 WORK,规避盘符冒号破坏 filter 解析

FFMPEG = "ffmpeg"

# live webm → (场景id, 起剪秒);按时长配对(73.0=s2, 62.4=s3, 72.4=s4)
LIVE_MAP = {
    "s2": {"ss": 38.4},
    "s3": {"ss": 30.0},
    "s4": {"ss": 38.0},
}


def run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=str(WORK))
    if proc.returncode != 0:
        raise SystemExit(f"ffmpeg failed:\n{' '.join(cmd)}\n{proc.stderr[-1200:]}")


def probe_seconds(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(out.stdout.strip())


def wrap_subtitle(text: str, width: int = 46) -> str:
    lines = []
    while text:
        lines.append(text[:width])
        text = text[width:]
    return "\n".join(lines)


def find_live_webms() -> dict[str, Path]:
    webms = sorted((WORK / "scenes").glob("*.webm"))
    assert len(webms) == 3, f"expected 3 webm, got {len(webms)}"
    durs = {w: probe_seconds(w) for w in webms}
    # s2 最长(含慢速登录),s3 最短,s4 次长——按当前实测 73.0/62.4/72.4
    by_dur = sorted(webms, key=lambda w: durs[w])  # 短->长: 62.4(s2) 72.4(s3) 73.0(s4)
    return {"s2": by_dur[0], "s3": by_dur[1], "s4": by_dur[2]}


def drawtext_filter(subtitle: str) -> str:
    FONT_ESC = FONT.replace(":", "\:")
    text = wrap_subtitle(subtitle).replace(":", "\\:").replace("'", "\\'")
    lines = text.count("\n") + 1
    y = 1080 - 130 - (lines - 1) * 54
    return (
        f"drawtext=fontfile={FONT}:text='{text}':fontsize=38:fontcolor=white:"
        f"box=1:boxcolor=0x0a1a2e@0.78:boxborderw=18:line_spacing=14:"
        f"x=110:y={y}"
    )


def build_still(scene: dict, dur: float, img: Path, out: Path) -> None:
    vf = (
        "zoompan=z='min(1+0.00013*on,1.09)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
        ":d=1:fps=30,scale=1920:1080,format=yuv420p,"
        + drawtext_filter(scene["subtitle"])
    )
    run([
        FFMPEG, "-y", "-loop", "1", "-t", str(dur), "-i", str(img),
        "-i", str(WORK / "narration" / f"{scene['id']}.mp3"),
        "-filter_complex", f"[0:v]{vf}[v];[1:a]adelay=700|700,apad[a]",
        "-map", "[v]", "-map", "[a]",
        "-t", str(dur), "-r", "30",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
        out.as_posix(),
    ])


def build_live(scene: dict, dur: float, webm: Path, ss: float, out: Path) -> None:
    have = probe_seconds(webm)
    assert have - ss >= dur - 0.5, f"{scene['id']}: webm {have}s 不够剪 {ss}+{dur}s"
    vf = f"scale=1920:1080,fps=30,format=yuv420p," + drawtext_filter(scene["subtitle"])
    run([
        FFMPEG, "-y", "-ss", str(ss), "-t", str(dur + 0.5), "-i", str(webm),
        "-i", str(WORK / "narration" / f"{scene['id']}.mp3"),
        "-filter_complex", f"[0:v]{vf}[v];[1:a]adelay=700|700,apad[a]",
        "-map", "[v]", "-map", "[a]",
        "-t", str(dur), "-r", "30",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
        out.as_posix(),
    ])


def build_montage(scene: dict, dur: float, imgs: list[Path], out: Path) -> None:
    each = dur / len(imgs)
    inputs: list[str] = []
    filters = []
    for i, img in enumerate(imgs):
        inputs += ["-loop", "1", "-t", f"{each + 0.2:.2f}", "-i", str(img)]
        filters.append(f"[{i}:v]scale=1920:1080,setsar=1[v{i}]")
    concat_in = "".join(f"[v{i}]" for i in range(len(imgs)))
    filters.append(f"{concat_in}concat=n={len(imgs)}:v=1:a=0[vcat]")
    filters.append(f"[vcat]format=yuv420p,{drawtext_filter(scene['subtitle'])}[vout]")
    filters.append(f"[{len(imgs)}:a]adelay=700|700,apad[a]")
    run([
        FFMPEG, "-y", *inputs,
        "-i", str(WORK / "narration" / f"{scene['id']}.mp3"),
        "-filter_complex", ";".join(filters),
        "-map", "[vout]", "-map", "[a]",
        "-t", str(dur), "-r", "30",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
        out.as_posix(),
    ])


def main() -> None:
    storyboard = json.loads((WORK / "storyboard.json").read_text(encoding="utf-8"))
    durations = json.loads((WORK / "durations.json").read_text(encoding="utf-8"))["durations"]
    live = find_live_webms()
    segments: list[Path] = []

    for scene in storyboard["scenes"]:
        sid = scene["id"]
        dur = durations[sid]["video_s"]
        out = SEG / f"{sid}.mp4"
        kind = scene["kind"]
        if kind == "still":
            build_still(scene, dur, WORK / scene["source"], out)
        elif kind == "live":
            build_live(scene, dur, live[sid], LIVE_MAP[sid]["ss"], out)
        elif kind == "montage":
            imgs = sorted((WORK / "stills").glob(scene["source"].split("/")[-1]))
            assert len(imgs) == 4, imgs
            build_montage(scene, dur, imgs, out)
        segments.append(out)
        print(f"segment {sid}: {probe_seconds(out):.1f}s")

    # concat + 最终处理
    list_file = SEG / "concat.txt"
    list_file.write_text(
        "".join(f"file '{p.as_posix()}'\n" for p in segments), encoding="utf-8"
    )
    total = sum(probe_seconds(p) for p in segments)
    final = WORK / "final.mp4"
    run([
        FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", list_file.as_posix(),
        "-vf", f"fade=t=in:st=0:d=0.6,fade=t=out:st={total - 0.9:.2f}:d=0.9,format=yuv420p",
        "-af", "loudnorm=I=-16:TP=-1.5:LRA=11,afade=t=out:st={:.2f}:d=0.9".format(total - 0.9),
        "-c:v", "libx264", "-preset", "slow", "-crf", "21", "-r", "30",
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart",
        final.as_posix(),
    ])
    size_mb = final.stat().st_size / 1e6
    print(f"FINAL: {final} {probe_seconds(final):.1f}s {size_mb:.1f}MB")


if __name__ == "__main__":
    main()
