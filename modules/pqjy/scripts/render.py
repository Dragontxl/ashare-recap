# -*- coding: utf-8 -*-
"""渲染样片：remotion render + ffprobe 校验 + 抽帧核对。

用法: python scripts/render.py --date 20261225 [--stills]
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

from common import ROOT, data_dir, normalize_date, public_dir, setup_stdio, write_json

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
OUT_DIR = ROOT / "out"


def ffprobe(path: Path) -> dict:
    res = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe 失败: {res.stderr[:300]}")
    return json.loads(res.stdout)


def extract_still(frame: int, out_png: Path, props: Path, date: str) -> None:
    subprocess.run(
        ["npx", "remotion", "still", "src/index.ts", "RecapVideo", str(out_png),
         "--frame", str(frame), f"--props={props}",
         f"--browser-executable={CHROME}", "--log=error"],
        cwd=ROOT, check=False,
    )
    return


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--render-only", action="store_true", help="跳过抽帧，直接全量渲染")
    ap.add_argument("--still-only", action="store_true", help="只抽帧核对，不渲染整片")
    ap.add_argument("--report-only", action="store_true", help="跳过渲染，仅校验已存在的成片并写 report.json")
    ap.add_argument("--concurrency", type=int, default=4)
    args = ap.parse_args()
    date = normalize_date(args.date)
    props = public_dir(date) / "video_props.json"
    if not props.exists():
        raise SystemExit(f"缺少 {props}，请先运行 scripts/prepare.py --date {date}")
    out_dir = OUT_DIR / date
    out_dir.mkdir(parents=True, exist_ok=True)
    video = out_dir / "panqian_recap.mp4"

    timeline = json.loads((data_dir(date) / "timeline_report.json").read_text(encoding="utf-8"))

    # 1) 抽帧：每段语音开始 30 帧后（滚动已到位并停在锚点上方 90px）
    if not args.render_only and not args.report_only:
        print("[render] 抽帧：开场 / 各段到位帧")
        for i, seg in enumerate(timeline["segments"]):
            frame = seg["voiceStart"] + 30
            still = out_dir / f"still_seg{i}.png"
            extract_still(frame, still, props, date)
            print(f"   seg{i} frame={frame} -> {still}")

    if args.still_only:
        print(f"\n[render] 抽帧完成，输出目录：{out_dir}")
        return 0

    # 2) 全量渲染
    if not args.report_only:
        print(f"[render] 渲染 {video}")
        res = subprocess.run(
            ["npx", "remotion", "render", "src/index.ts", "RecapVideo", str(video),
             f"--props={props}", f"--browser-executable={CHROME}",
             "--concurrency", str(args.concurrency), "--codec", "h264", "--crf", "18"],
            cwd=ROOT,
        )
        if res.returncode != 0:
            raise SystemExit("remotion render 失败")
    else:
        if not video.exists():
            raise SystemExit(f"缺少 {video}，无法只生成报告")
        print(f"[render] --report-only：跳过渲染，直接校验 {video}")

    info = ffprobe(video)
    fmt = info.get("format", {})
    streams = info.get("streams", [])
    vstream = next((s for s in streams if s.get("codec_type") == "video"), {})
    astream = next((s for s in streams if s.get("codec_type") == "audio"), {})
    nb_frames = vstream.get("nb_frames")
    report = {
        "date": date,
        "video": str(video),
        "size_bytes": video.stat().st_size,
        "duration_sec": float(fmt.get("duration") or 0),
        "bitrate": fmt.get("bit_rate"),
        "video": {
            "codec": vstream.get("codec_name"),
            "resolution": f"{vstream.get('width')}x{vstream.get('height')}",
            "fps": vstream.get("r_frame_rate"),
            "nb_frames": nb_frames,
            "pix_fmt": vstream.get("pix_fmt"),
        },
        "audio": {
            "codec": astream.get("codec_name"),
            "sample_rate": astream.get("sample_rate"),
            "channels": astream.get("channels"),
        },
        "timeline": timeline,
    }
    write_json(out_dir / "report.json", report)

    total = timeline["total_frames"]
    fps_num, fps_den = (vstream.get("r_frame_rate") or "30/1").split("/")
    actual_fps = float(fps_num) / float(fps_den)
    checks = {
        "video_exists": video.exists(),
        "resolution_1920x1080": report["video"]["resolution"] == "1920x1080",
        "fps_30": abs(actual_fps - 30) < 0.01,
        "frame_count_match": int(nb_frames or 0) == total,
        "duration_match": abs(report["duration_sec"] - total / 30) < 0.35,
        "audio_present": bool(astream),
        "size_above_3mb": video.stat().st_size > 3 * 1024 * 1024,
    }
    report["checks"] = checks
    write_json(out_dir / "report.json", report)

    print(f"\n[render] 输出：{video}")
    print(f"   分辨率 {report['video']['resolution']} 帧率 {actual_fps:.3f} "
          f"帧数 {nb_frames}/{total} 时长 {report['duration_sec']:.2f}s "
          f"大小 {video.stat().st_size / 1024 / 1024:.2f}MB 音频 {report['audio']['codec']}")
    for k, v in checks.items():
        print(f"   {'OK ' if v else 'FAIL'} {k}")
    return 0 if all(checks.values()) else 2


if __name__ == "__main__":
    raise SystemExit(main())
