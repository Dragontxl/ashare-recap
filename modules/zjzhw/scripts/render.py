# -*- coding: utf-8 -*-
"""渲染「总结与展望」成片：逐片段渲染 + 音频对齐 + concat 合并 + ffprobe 校验 + 抽帧核对。

片段化思路（小改动只重渲染目标片段）：
  每个"渲染单元"= 一段语音窗口 + 段间空隙（HOLD+XFADE+SETTLE），即
  单元 i 覆盖帧区间 [voiceStart_i, voiceStart_{i+1})（末段到 total_frames）。
  单元 i 内 Remotion 混音只有段 i 的 Audio（前后为静音），故各单元音视频无缝衔接。
  用 --frames=<a>-<b-1> 渲染单元（useCurrentFrame 仍为全局帧，转场/进度条/字幕正确），
  再对音频做精确时长对齐（AAC padding 累积会漂移），最后 ffmpeg concat -c copy 合并。

用法:
  python scripts/render.py --date 20261225                     # 全量渲染所有片段并合并
  python scripts/render.py --date 20261225 --segments=3        # 只重渲染片段3，合并全部
  python scripts/render.py --date 20261225 --still-only        # 只抽帧核对（需成片已存在）
  python scripts/render.py --date 20261225 --report-only       # 只校验已存在的成片并写 report.json
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from common import ROOT, data_dir, normalize_date, public_dir, setup_stdio, write_json

OUT_DIR = ROOT / "out"
FPS = 30
OUT_NAME = "zjzhw_recap.mp4"


def ffprobe(path: Path) -> dict:
    res = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe 失败: {res.stderr[:300]}")
    return json.loads(res.stdout)


def extract_still(frame: int, out_png: Path, video: Path) -> None:
    """从已渲染成片抽取指定帧（真实渲染路径，视图/交互与成片一致）。"""
    t = frame / FPS
    subprocess.run(
        ["ffmpeg", "-y", "-ss", f"{t:.6f}", "-i", str(video),
         "-frames:v", "1", str(out_png)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return


def extract_stills(video: Path, out_dir: Path, timeline: dict) -> list[dict]:
    """从成片抽取每段两帧：交互启动（voice+30）与交互进行中（voice+75%时长）。"""
    print("[render] 抽帧（成片）：每段 启动帧 + 交互进行帧")
    results = []
    for i, seg in enumerate(timeline["segments"]):
        af = int(seg["audioFrames"])
        f1 = seg["voiceStart"] + 30
        f2 = seg["voiceStart"] + int(af * 0.72)
        for tag, frame in (("a", f1), ("b", f2)):
            still = out_dir / f"still_seg{i}_{tag}.png"
            extract_still(frame, still, video)
            results.append({"index": i, "tag": tag, "frame": frame, "path": str(still)})
    return results


def segment_bounds(timeline: dict) -> list[int]:
    """渲染单元边界：bounds[i]..bounds[i+1] 为单元 i 的帧区间（全局帧）。"""
    segs = timeline["segments"]
    bounds = [0]
    for s in segs[1:]:
        bounds.append(int(s["voiceStart"]))
    bounds.append(int(timeline["total_frames"]))
    return bounds


def render_segment(i: int, bounds: list[int], props: Path, out_dir: Path, concurrency: int) -> int:
    """渲染单元 i → out/seg_{i}.mp4（视频 + 对齐后的音频）。返回该单元帧数。"""
    a, b = bounds[i], bounds[i + 1]
    frames = b - a
    raw = out_dir / f"seg_{i}_raw.mp4"
    ok = out_dir / f"seg_{i}.mp4"
    print(f"[render] 片段{i}: 帧 [{a}, {b}) × {frames} → {ok.name}", flush=True)
    res = subprocess.run(
        ["npx", "remotion", "render", "src/index.ts", "RecapVideo", str(raw),
         f"--frames={a}-{b - 1}",
         f"--props={props}",
         "--concurrency", str(concurrency), "--codec", "h264", "--crf", "18"],
        cwd=ROOT,
    )
    if res.returncode != 0:
        raise SystemExit(f"片段{i} remotion render 失败")
    # 精确对齐音频时长 = 视频时长，避免 AAC padding 在 concat 时累积漂移
    dur = frames / FPS
    res = subprocess.run(
        ["ffmpeg", "-y", "-i", str(raw),
         "-c:v", "copy", "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
         "-t", f"{dur:.6f}", str(ok)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if res.returncode != 0:
        raise SystemExit(f"片段{i} 音频对齐失败: {res.stderr[:300]}")
    raw.unlink(missing_ok=True)
    return frames


def concat_segments(seg_count: int, out_dir: Path, video: Path) -> None:
    """按顺序 concat 所有已渲染单元 → zjzhw_recap.mp4（-c copy）。"""
    parts = [out_dir / f"seg_{i}.mp4" for i in range(seg_count)]
    missing = [p.name for p in parts if not p.exists()]
    if missing:
        raise SystemExit(f"缺少片段，无法合并: {missing}")
    list_file = out_dir / "concat.txt"
    list_file.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    print(f"[render] 合并 {seg_count} 个片段 → {video.name}", flush=True)
    res = subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "concat.txt",
         "-c", "copy", str(video)],
        cwd=out_dir, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if res.returncode != 0:
        raise SystemExit(f"concat 合并失败: {res.stderr[:400]}")
    list_file.unlink(missing_ok=True)


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--segments", default="", help="只重渲染这些片段索引，如 '0,2,5'（增量）")
    ap.add_argument("--render-only", action="store_true", help="渲染+合并，跳过抽帧")
    ap.add_argument("--still-only", action="store_true", help="只抽帧核对，不渲染")
    ap.add_argument("--report-only", action="store_true", help="跳过渲染，仅校验已存在的成片并写 report.json")
    ap.add_argument("--no-concat", action="store_true", help="只渲染目标片段并本地抽帧，不合并成片（不动 zjzhw_recap.mp4）")
    ap.add_argument("--concurrency", type=int, default=4)
    args = ap.parse_args()
    date = normalize_date(args.date)
    props = public_dir(date) / "video_props.json"
    if not props.exists():
        raise SystemExit(f"缺少 {props}，请先运行 scripts/build_timeline.py --date {date}")
    out_dir = OUT_DIR / date
    out_dir.mkdir(parents=True, exist_ok=True)
    video = out_dir / OUT_NAME

    timeline = json.loads((data_dir(date) / "timeline_report.json").read_text(encoding="utf-8"))
    seg_count = len(timeline["segments"])
    bounds = segment_bounds(timeline)

    if args.still_only:
        if not video.exists():
            raise SystemExit(f"缺少 {video}，--still-only 需要先渲染成片")
        extract_stills(video, out_dir, timeline)
        print(f"\n[render] 抽帧完成，输出目录：{out_dir}")
        return 0

    if not args.report_only:
        targets = (
            {int(x) for x in args.segments.split(",") if x.strip() != ""}
            if args.segments else set(range(seg_count))
        )
        bad = targets - set(range(seg_count))
        if bad:
            raise SystemExit(f"片段索引越界: {sorted(bad)}（共 {seg_count} 段）")
        print(f"[render] 目标片段: {sorted(targets)}")
        for i in sorted(targets):
            render_segment(i, bounds, props, out_dir, args.concurrency)
        if not args.no_concat:
            concat_segments(seg_count, out_dir, video)
        else:
            print("[render] --no-concat：跳过合并，成片未更新")
    else:
        if not video.exists():
            raise SystemExit(f"缺少 {video}，无法只生成报告")
        print(f"[render] --report-only：跳过渲染，直接校验 {video}")

    if args.no_concat:
        # 成片未更新，不能从成片抽帧；改为从渲染的目标片段本地抽（单元 i 本地帧 0 = 全局 voiceStart_i）
        if args.report_only:
            raise SystemExit("--no-concat 与 --report-only 互斥")
        print("[render] 抽帧（目标片段本地）：每段 启动帧 + 交互进行帧")
        for i in sorted(targets):
            seg_mp4 = out_dir / f"seg_{i}.mp4"
            seg = timeline["segments"][i]
            af = int(seg["audioFrames"])
            for tag, frame in (("a", 30), ("b", int(af * 0.72))):
                extract_still(frame, out_dir / f"still_seg{i}_{tag}.png", seg_mp4)
    else:
        extract_stills(video, out_dir, timeline)

    if not video.exists():
        print(f"[render] 成片不存在（--no-concat），仅报告目标片段")
        return 0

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
        # --no-concat 时成片未更新，帧数/时长必然不等于最新 timeline，标记 SKIP
        "frame_count_match": (int(nb_frames or 0) == total) if not args.no_concat else None,
        "duration_match": (abs(report["duration_sec"] - total / 30) < 0.35) if not args.no_concat else None,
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
        if v is None:
            print(f"   SKIP {k}")
        else:
            print(f"   {'OK ' if v else 'FAIL'} {k}")
    return 0 if all(v for v in checks.values() if v is not None) else 2


if __name__ == "__main__":
    raise SystemExit(main())
