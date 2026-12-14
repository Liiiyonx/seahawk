"""生成赛道三演示视频口播(edge-tts, YunxiNeural)+时长计划。

产出 narration/{sid}.mp3 与 durations.json(scene_id → {narration_s, video_s})。
"""
from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path

import edge_tts

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "artifacts" / "demo-video-track3"
NARR = WORK / "narration"
NARR.mkdir(parents=True, exist_ok=True)

storyboard = json.loads((WORK / "storyboard.json").read_text(encoding="utf-8"))
VOICE = "zh-CN-YunxiNeural"
RATE = "+6%"


async def synth(text: str, out: Path) -> None:
    tts = edge_tts.Communicate(text, VOICE, rate=RATE)
    await tts.save(str(out))


def probe_seconds(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(out.stdout.strip())


async def main() -> None:
    durations = {}
    for scene in storyboard["scenes"]:
        sid = scene["id"]
        mp3 = NARR / f"{sid}.mp3"
        await synth(scene["narration"], mp3)
        narr_s = probe_seconds(mp3)
        video_s = max(round(narr_s + 1.6, 2), float(scene["min_seconds"]))
        durations[sid] = {"narration_s": round(narr_s, 2), "video_s": video_s}
        print(f"{sid}: narration={narr_s:.1f}s video={video_s}s")
    total = sum(d["video_s"] for d in durations.values())
    print(f"TOTAL video: {total:.1f}s = {int(total // 60)}:{int(total % 60):02d}")
    (WORK / "durations.json").write_text(
        json.dumps({"durations": durations, "total_s": round(total, 1)}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    asyncio.run(main())
