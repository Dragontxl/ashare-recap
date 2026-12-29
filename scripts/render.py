# -*- coding: utf-8 -*-
"""渲染合并成片：10 个渲染单元 × 4 个渲染进程并行 + 逐单元音频对齐 + concat + 校验。

用法:
    python scripts/render.py --date 20261225 [--workers 4] [--remotion-concurrency 1]
                             [--units 0,2,5] [--report-only] [--still-only]

「四并行」= 4 个 worker 线程，各持一个 remotion 子进程（--concurrency 1），
从 10 个单元队列按预计时长从长到短动态领取任务。每单元独立渲染 + 音频对齐
（AAC padding 累积会漂移），再 ffmpeg concat -c copy 合并成片。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from common import FPS, OUT_DIR, data_dir, normalize_date, now_iso, public_dir, read_json, setup_stdio, write_json

OUT_NAME = "a_share_recap.mp4"
COMPOSITION = "RecapVideo"
ENTRY = "src/index.ts"


def ffprobe(path: Path) -> dict:
    res = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe 失败: {res.stderr[:300]}")
    return json.loads(res.stdout)


def extract_still(frame: int, out_png: Path, video: Path) -> None:
    t = frame / FPS
    subprocess.run(["ffmpeg", "-y", "-ss", f"{t:.6f}", "-i", str(video),
                    "-frames:v", "1", str(out_png)],
                   capture_output=True, text=True, encoding="utf-8", errors="replace")


def render_unit(unit: dict, props: Path, out_dir: Path, remotion_concurrency: int,
                cmd_log: list, lock: threading.Lock, browser: str | None = None) -> dict:
    """渲染一个单元（子进程阻塞；在线程池中运行）。"""
    u = unit["unit"]
    a, b = unit["frames"]
    frames = b - a
    raw = out_dir / f"unit_{u:02d}_raw.mp4"
    ok = out_dir / f"unit_{u:02d}.mp4"
    done = out_dir / f"unit_{u:02d}.done"
    start = time.time()
    cmd = ["npx", "remotion", "render", ENTRY, COMPOSITION, str(raw),
           f"--frames={a}-{b - 1}", f"--props={props}",
           "--concurrency", str(remotion_concurrency), "--codec", "h264", "--crf", "18"]
    if browser:
        cmd += ["--browser-executable", browser]
    res = subprocess.run(cmd, cwd=str(props.parent.parent.parent.parent))
    if res.returncode != 0:
        raise RuntimeError(f"unit_{u} remotion render 失败（rc={res.returncode}）")
    dur = frames / FPS
    res = subprocess.run(
        ["ffmpeg", "-y", "-i", str(raw), "-c:v", "copy", "-c:a", "aac",
         "-ar", "48000", "-ac", "2", "-b:a", "128k", "-t", f"{dur:.6f}", str(ok)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if res.returncode != 0:
        raise RuntimeError(f"unit_{u} 音频对齐失败: {res.stderr[:300]}")
    raw.unlink(missing_ok=True)
    done.write_text(now_iso(), encoding="utf-8")
    dur_sec = time.time() - start
    with lock:
        cmd_log.append({"unit": u, "cmd": " ".join(cmd)})
    return {"unit": u, "frames": [a, b], "durationSec": round(dur_sec, 3)}


def concat_units(unit_count: int, out_dir: Path, video: Path) -> None:
    parts = [out_dir / f"unit_{u:02d}.mp4" for u in range(unit_count)]
    missing = [p.name for p in parts if not p.exists()]
    if missing:
        raise SystemExit(f"缺少单元，无法合并: {missing}")
    list_file = out_dir / "concat.txt"
    list_file.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    res = subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "concat.txt",
         "-c", "copy", str(video)],
        cwd=out_dir, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if res.returncode != 0:
        raise SystemExit(f"concat 合并失败: {res.stderr[:400]}")
    list_file.unlink(missing_ok=True)


def extract_stills(video: Path, out_dir: Path, units: list[dict]) -> list[dict]:
    out = []
    for unit in units:
        a, b = unit["frames"]
        for tag, frac in (("a", 0.35), ("b", 0.8)):
            frame = a + int((b - a) * frac)
            still = out_dir / f"still_unit{unit['unit']:02d}_{tag}.png"
            extract_still(frame, still, video)
            out.append({"unit": unit["unit"], "tag": tag, "frame": frame, "path": str(still)})
    return out


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--remotion-concurrency", type=int, default=1)
    ap.add_argument("--browser-executable", default="", help="Chrome 可执行路径（默认取 CHROME_BIN 环境变量）")
    ap.add_argument("--units", default="", help="只渲染这些单元，如 '0,2,5'（增量）")
    ap.add_argument("--no-concat", action="store_true")
    ap.add_argument("--still-only", action="store_true")
    ap.add_argument("--report-only", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)
    props = public_dir(date) / "video_props.json"
    if not props.exists():
        raise SystemExit(f"缺少 {props}，请先运行 build_timeline.py")
    out_dir = OUT_DIR / date
    out_dir.mkdir(parents=True, exist_ok=True)
    video = out_dir / OUT_NAME
    video_props = read_json(props)
    units = video_props.get("units") or []
    if not units:
        raise SystemExit("video_props 缺 units，请重跑 build_timeline.py")

    if args.still_only:
        if not video.exists():
            raise SystemExit(f"缺少 {video}，--still-only 需先渲染成片")
        extract_stills(video, out_dir, units)
        print(f"[render] 抽帧完成：{out_dir}")
        return 0

    if not args.report_only:
        targets = (
            {int(x) for x in args.units.split(",") if x.strip() != ""}
            if args.units else set(range(len(units)))
        )
        # 按预计时长从长到短入队（减少末尾长尾）
        queue = sorted([u for u in units if u["unit"] in targets],
                       key=lambda u: -(u["frames"][1] - u["frames"][0]))
        print(f"[render] 待渲染 {len(queue)} 单元，{args.workers} 个 worker 并行，"
              f"每进程 --concurrency {args.remotion_concurrency}")
        lock = threading.Lock()
        cmd_log = []
        results = []
        browser = args.browser_executable or os.environ.get("CHROME_BIN", "") or None
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(render_unit, u, props, out_dir,
                                   args.remotion_concurrency, cmd_log, lock, browser): u
                       for u in queue}
            for fut in as_completed(futures):
                u = futures[fut]
                try:
                    r = fut.result()
                    results.append(r)
                    print(f"[worker] unit_{u['unit']:02d} done in {r['durationSec']}s", flush=True)
                except Exception as e:  # noqa: BLE001
                    raise SystemExit(f"unit_{u['unit']:02d} 失败: {e}")
        results.sort(key=lambda r: r["unit"])
        if not args.no_concat:
            concat_units(len(units), out_dir, video)
            print(f"[render] 合并完成 → {video.name}")
        else:
            print("[render] --no-concat：跳过合并")
        if not args.no_concat:
            extract_stills(video, out_dir, units)
        else:
            print("[render] 抽帧跳过（--no-concat）")
    else:
        if not video.exists():
            raise SystemExit(f"缺少 {video}，--report-only 需先渲染成片")
        print(f"[render] --report-only：仅校验 {video}")

    if not video.exists():
        print("[render] 成片未更新（--no-concat），跳过校验")
        return 0

    info = ffprobe(video)
    fmt = info.get("format", {})
    streams = info.get("streams", [])
    vs = next((s for s in streams if s.get("codec_type") == "video"), {})
    as_ = next((s for s in streams if s.get("codec_type") == "audio"), {})
    total = video_props["durationInFrames"]
    fps_num, fps_den = (vs.get("r_frame_rate") or "30/1").split("/")
    actual_fps = float(fps_num) / float(fps_den)
    checks = {
        "video_exists": video.exists(),
        "resolution_1920x1080": f"{vs.get('width')}x{vs.get('height')}" == "1920x1080",
        "fps_30": abs(actual_fps - 30) < 0.01,
        "frame_count_match": int(vs.get("nb_frames") or 0) == total,
        "duration_match": abs(float(fmt.get("duration") or 0) - total / 30) < 0.35,
        "audio_present": bool(as_),
        "size_above_3mb": video.stat().st_size > 3 * 1024 * 1024,
    }
    report = {
        "date": date, "generatedAt": now_iso(), "video": str(video),
        "size_bytes": video.stat().st_size,
        "duration_sec": float(fmt.get("duration") or 0),
        "video": {"codec": vs.get("codec_name"), "resolution": f"{vs.get('width')}x{vs.get('height')}",
                  "fps": vs.get("r_frame_rate"), "nb_frames": vs.get("nb_frames"),
                  "pix_fmt": vs.get("pix_fmt")},
        "audio": {"codec": as_.get("codec_name"), "sample_rate": as_.get("sample_rate"),
                  "channels": as_.get("channels")},
        "units": results if not args.report_only else [{"unit": u["unit"], "frames": u["frames"]} for u in units],
        "commands": cmd_log if not args.report_only else [],
        "checks": checks,
    }
    write_json(out_dir / "render_report.json", report)
    print(f"\n[render] 输出：{video}")
    print(f"   分辨率 {report['video']['resolution']} 帧率 {actual_fps:.3f} "
          f"帧数 {vs.get('nb_frames')}/{total} 时长 {report['duration_sec']:.2f}s "
          f"大小 {video.stat().st_size / 1024 / 1024:.2f}MB 音频 {report['audio']['codec']}")
    for k, v in checks.items():
        print(f"   {'OK ' if v else 'FAIL'} {k}")
    return 0 if all(checks.values()) else 2


if __name__ == "__main__":
    raise SystemExit(main())
