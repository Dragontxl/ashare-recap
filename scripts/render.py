# -*- coding: utf-8 -*-
"""渲染合并成片：多单元并行渲染 + 逐段音频对齐 + concat + 校验。

三种模式:
  1) 单元模式（默认，兼容旧流水线）:
       python scripts/render.py --date 20261225 [--workers 4] [--remotion-concurrency 1]
                                [--units 0,2,5] [--no-concat] [--report-only] [--still-only]
     渲染 video_props 里的 units（默认全部），逐单元独立渲染 + 音频对齐，再 concat 成片。

  2) 分块模式（GitHub runner 30–60min 并行方案）:
       # block job i（N 个并行，各独立 runner，各占 4 核）
       python scripts/render.py --date 20261225 --block-idx i --blocks N \
                                --workers 4 --remotion-concurrency 2
       # 渲染第 i 块的帧区间 [start,end)，内部按 --workers 切成子段并行渲染，
       # 再 concat（视频 copy + 音频重编码）→ out/<date>/block_<i:02d>.mp4
       # finish job（合并 + 校验 + 抽帧 + 报告）
       python scripts/render.py --date 20261225 --concat-blocks --blocks N

「四并行」= 4 个 worker 线程，各持一个 remotion 子进程（--concurrency 1/2）。
分块模式每块内部同样 4 并行子段，单块独占 4 核 → 约 64 帧/min。
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from common import FPS, OUT_DIR, ROOT, data_dir, normalize_date, now_iso, public_dir, read_json, setup_stdio, write_json
from clips import build_clip_plan, group_clips

OUT_NAME = "a_share_recap.mp4"
COMPOSITION = "RecapVideo"
ENTRY = "src/index.ts"
# 单段 remotion 渲染硬超时：正常 ~657 帧/段约 8–10min；但慢 runner/重内容可能 20–45min
# （如 block 10 的 lhbfp+桥4 段）。给 45min 让慢但持续推进的区间完成，真正的挂死
# （>45min 无推进）才触发 → 杀进程组并对半细分重试，避免 70min 无输出被 run 取消。
SEGMENT_TIMEOUT = 45 * 60
# 对半细分下限：帧区间低于此仍失败则放弃（暴露精确坏帧区间，便于诊断/占位）。
MIN_RANGE = 8


def ffprobe(path: Path) -> dict:
    res = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe 失败: {res.stderr[:300]}")
    return json.loads(res.stdout)


def valid_segment(path: Path, frames: int) -> bool:
    """子段是否可作为增量复用：存在、非空、时长≈frames/FPS（ffprobe 校验）。"""
    if not path.exists() or path.stat().st_size < 1024:
        return False
    try:
        info = ffprobe(path)
        dur = float(info.get("format", {}).get("duration", 0))
        return abs(dur - frames / FPS) < 0.75
    except Exception:
        return False


def extract_still(frame: int, out_png: Path, video: Path) -> None:
    t = frame / FPS
    subprocess.run(["ffmpeg", "-y", "-ss", f"{t:.6f}", "-i", str(video),
                    "-frames:v", "1", str(out_png)],
                   capture_output=True, text=True, encoding="utf-8", errors="replace")


def _render_attempt(start: int, end: int, tag: str, props: Path, out_dir: Path,
                    remotion_concurrency: int, browser: str | None, scale: float = 1.0) -> None:
    """单次渲染 [start,end) → {tag}.mp4（视频 copy + 音频 aac 重编码对齐）。

    成功返回 None；失败清理产物并抛 RuntimeError（超时杀进程组）。
    每个区间是独立 remotion 渲染（首帧为关键帧），音频以 -t dur 对齐避免 AAC padding 漂移。
    """
    frames = end - start
    raw = out_dir / f"{tag}_raw.mp4"
    ok = out_dir / f"{tag}.mp4"
    cmd = ["npx", "remotion", "render", ENTRY, COMPOSITION, str(raw),
           f"--frames={start}-{end - 1}", f"--props={props}",
           "--concurrency", str(remotion_concurrency), "--codec", "h264", "--crf", "18",
           "--scale", str(scale)]
    if browser:
        cmd += ["--browser-executable", browser]
    dur = frames / FPS
    try:
        proc = subprocess.Popen(cmd, cwd=str(props.parent.parent.parent.parent),
                                start_new_session=True)
        proc.communicate(timeout=SEGMENT_TIMEOUT)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        # remotion 挂死（卡某一帧不返回）：杀整个进程组
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        try:
            proc.wait(timeout=30)
        except Exception:
            pass
        raw.unlink(missing_ok=True)
        ok.unlink(missing_ok=True)
        raise RuntimeError(f"{tag} remotion render 超时（>{SEGMENT_TIMEOUT}s），已杀进程组")
    if rc != 0:
        raw.unlink(missing_ok=True)
        ok.unlink(missing_ok=True)
        raise RuntimeError(f"{tag} remotion render 失败（rc={rc}）")
    res = subprocess.run(
        ["ffmpeg", "-y", "-i", str(raw), "-c:v", "copy", "-c:a", "aac",
         "-ar", "48000", "-ac", "2", "-b:a", "128k", "-t", f"{dur:.6f}", str(ok)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=300,
    )
    if res.returncode != 0:
        raw.unlink(missing_ok=True)
        ok.unlink(missing_ok=True)
        raise RuntimeError(f"{tag} 音频对齐失败: {res.stderr[:300]}")
    raw.unlink(missing_ok=True)


def render_segment(start: int, end: int, tag: str, props: Path, out_dir: Path,
                   remotion_concurrency: int, cmd_log: list, lock: threading.Lock,
                   browser: str | None = None, scale: float = 1.0) -> dict:
    """渲染 [start,end) 为独立 mp4；3 次尝试全失败后对半细分递归（新 Chrome 会话），保证推进。

    对半细分降低单次渲染帧数与资源占用：挂死/过慢区间用新会话重试，正常区间独立成片，
    最后 concat（视频 copy + 音频重编码）回 {tag}.mp4，规避单点挂死拖垮整块。
    """
    frames = end - start
    start_t = time.time()
    last_err = ""
    for attempt in range(1, 4):  # 3 次尝试（Chrome 启动超时 / remotion 挂死等间歇性故障）
        try:
            _render_attempt(start, end, tag, props, out_dir, remotion_concurrency, browser, scale)
            break
        except RuntimeError as e:
            last_err = str(e)
            (out_dir / f"{tag}.mp4").unlink(missing_ok=True)
            if attempt < 3:
                print(f"[render] {tag} 第{attempt}次失败，{5 * attempt}s 后重试: {last_err}", flush=True)
                time.sleep(5 * attempt)
    else:
        # 3 次全失败：对半细分（新 Chrome 会话），继续推进而非放弃整段
        if frames > MIN_RANGE:
            mid = (start + end) // 2
            lt, rt = f"{tag}_l", f"{tag}_r"
            print(f"[render] {tag} 细分 [{start},{end})={frames}帧 → "
                  f"[{start},{mid})+[{mid},{end})（{last_err}）", flush=True)
            render_segment(start, mid, lt, props, out_dir, remotion_concurrency,
                           cmd_log, lock, browser, scale)
            render_segment(mid, end, rt, props, out_dir, remotion_concurrency,
                           cmd_log, lock, browser, scale)
            concat_segments([lt, rt], out_dir, out_dir / f"{tag}.mp4", frames, reencode_audio=True)
            for t in (lt, rt):
                (out_dir / f"{t}.mp4").unlink(missing_ok=True)
            print(f"[render] {tag} 细分合并完成 [{start},{end})={frames}帧", flush=True)
        else:
            raise RuntimeError(f"{tag} 渲染失败（细分到 {frames} 帧仍失败）: {last_err}")
    dur_sec = time.time() - start_t
    with lock:
        cmd_log.append({"tag": tag, "cmd": f"frames {start}-{end}"})
    return {"tag": tag, "frames": [start, end], "durationSec": round(dur_sec, 3)}


def render_unit(unit: dict, props: Path, out_dir: Path, remotion_concurrency: int,
                cmd_log: list, lock: threading.Lock, browser: str | None = None,
                scale: float = 1.0) -> dict:
    """渲染一个单元（子进程阻塞；在线程池中运行）。"""
    u = unit["unit"]
    a, b = unit["frames"]
    r = render_segment(a, b, f"unit_{u:02d}", props, out_dir, remotion_concurrency,
                       cmd_log, lock, browser, scale)
    (out_dir / f"unit_{u:02d}.done").write_text(now_iso(), encoding="utf-8")
    r["unit"] = u
    return r


def concat_segments(tags: list[str], out_dir: Path, video: Path, total_frames: int,
                    reencode_audio: bool = True) -> None:
    """按顺序 concat 片段 → video。视频 -c copy（各片段首帧为关键帧，无缝）。

    reencode_audio=True 时音频重编码为一条连续 AAC 流（-t total_dur 精确定长），
    规避逐段 AAC priming 造成的拼接间隙。
    """
    # 统一为绝对路径：ffmpeg cwd=out_dir，若 out_dir 相对则输出路径会被嵌套解析
    out_dir = Path(out_dir).resolve()
    video = Path(video)
    if not video.is_absolute():
        video = out_dir / video.name
    parts = [out_dir / f"{t}.mp4" for t in tags]
    missing = [p.name for p in parts if not p.exists()]
    if missing:
        raise SystemExit(f"缺少片段，无法合并: {missing}")
    list_file = out_dir / "concat.txt"
    list_file.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    dur = total_frames / FPS
    cmd = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "concat.txt",
           "-c:v", "copy"]
    if reencode_audio:
        cmd += ["-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k", "-t", f"{dur:.6f}"]
    else:
        cmd += ["-c", "copy"]
    cmd.append(str(video))
    res = subprocess.run(cmd, cwd=out_dir, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        # 真实错误在 stderr 尾部（版本横幅在前），截尾部便于定位
        raise SystemExit(f"concat 合并失败: {res.stderr[-2000:]}")
    list_file.unlink(missing_ok=True)


def concat_units(unit_count: int, out_dir: Path, video: Path, total_frames: int) -> None:
    concat_segments([f"unit_{u:02d}" for u in range(unit_count)], out_dir, video, total_frames)


# ---------------------------------------------------------------------------
# 段级 clip 渲染/合并（片段复用：只重渲被改段，其余 clip 从 R2 复用）
# ---------------------------------------------------------------------------

def concat_clip_files(clip_paths: list[Path], out_dir: Path, video: Path, total_frames: int) -> None:
    """按顺序合并 clip mp4（视频 copy + 音频重编码为连续 AAC）。"""
    out_dir = Path(out_dir).resolve()
    parts = [Path(p).resolve() for p in clip_paths]
    missing = [p.name for p in parts if not p.exists()]
    if missing:
        raise SystemExit(f"缺少 clip 文件，无法合并: {missing}")
    list_file = out_dir / "concat_clips.txt"
    list_file.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
    dur = total_frames / FPS
    video = Path(video)
    if not video.is_absolute():
        video = out_dir / video.name
    cmd = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_file.name),
           "-c:v", "copy", "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
           "-t", f"{dur:.6f}", str(video)]
    res = subprocess.run(cmd, cwd=str(out_dir), capture_output=True, text=True,
                         encoding="utf-8", errors="replace")
    list_file.unlink(missing_ok=True)
    if res.returncode != 0:
        raise SystemExit(f"concat clip 合并失败: {res.stderr[-2000:]}")


def render_clip(clip: dict, props: Path, out_dir: Path, workers: int,
                remotion_concurrency: int, browser: str | None, scale: float = 1.0) -> dict:
    """渲染单个 clip → out/<date>/clips/<clipId>.mp4。"""
    a, b = int(clip["frames"][0]), int(clip["frames"][1])
    clips_dir = Path(out_dir) / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)
    tag = str(clip["clipId"])
    r = render_range(a, b, tag, props, clips_dir, max(workers, 1),
                     remotion_concurrency, browser, scale)
    r["clip"] = tag
    return r


def render_clip_group(clip_ids: list[str], plan: dict, props: Path, out_dir: Path,
                      workers: int, remotion_concurrency: int, browser: str | None,
                      scale: float = 1.0) -> list[dict]:
    by_id = {c["clipId"]: c for c in plan.get("clips") or []}
    results = []
    for cid in clip_ids:
        clip = by_id.get(cid)
        if not clip:
            raise SystemExit(f"clip 计划中不存在: {cid}")
        results.append(render_clip(clip, props, out_dir, workers, remotion_concurrency,
                                   browser, scale))
    return results


def block_range(idx: int, n: int, total: int) -> tuple[int, int]:
    """第 idx 块（共 n 块）的帧区间 [start, end)，保证无缝且总和恰为 total。"""
    return idx * total // n, (idx + 1) * total // n


def split_range(start: int, end: int, w: int) -> list[tuple[int, int]]:
    """把 [start,end) 切成至多 w 个非空子区间（并行渲染用）。"""
    n = end - start
    subs = []
    for k in range(w):
        sa = start + n * k // w
        sb = start + n * (k + 1) // w
        if sb > sa:
            subs.append((sa, sb))
    return subs


def render_range(a: int, b: int, tag: str, props: Path, out_dir: Path,
                 workers: int, remotion_concurrency: int, browser: str | None,
                 scale: float = 1.0) -> dict:
    """渲染任意帧区间 [a,b) → {tag}.mp4：内部按 workers 切子段并行，再 concat。"""
    subs = split_range(a, b, workers)
    lock = threading.Lock()
    cmd_log = []
    tags = [f"{tag}_sub_{k:02d}" for k in range(len(subs))]
    missing = []
    for k, (sa, sb) in enumerate(subs):
        t = tags[k]
        if valid_segment(out_dir / f"{t}.mp4", sb - sa):
            print(f"[render] {t} 复用已合成子段 [{sa},{sb})={sb - sa}帧（增量）", flush=True)
        else:
            missing.append((sa, sb, t))
    if missing:
        with ThreadPoolExecutor(max_workers=len(subs)) as pool:
            futs = {pool.submit(render_segment, sa, sb, t, props, out_dir,
                                remotion_concurrency, cmd_log, lock, browser, scale): (sa, sb)
                    for sa, sb, t in missing}
            for fut in as_completed(futs):
                fut.result()  # 失败即抛出
    video = out_dir / f"{tag}.mp4"
    concat_segments(tags, out_dir, video, b - a, reencode_audio=True)
    for t in tags:
        (out_dir / f"{t}.mp4").unlink(missing_ok=True)
    print(f"[render] {tag} 完成：帧 [{a},{b}) = {b - a} 帧 → {video.name}", flush=True)
    return {"tag": tag, "frames": [a, b], "durationSec": round((b - a) / FPS, 3),
            "commands": cmd_log}


def render_block(idx: int, n: int, total: int, props: Path, out_dir: Path,
                 workers: int, remotion_concurrency: int, browser: str | None,
                 scale: float = 1.0) -> dict:
    """渲染第 idx 块：内部按 workers 切子段并行渲染，再 concat 为 block_<idx>.mp4。"""
    a, b = block_range(idx, n, total)
    r = render_range(a, b, f"block_{idx:02d}", props, out_dir, workers,
                     remotion_concurrency, browser, scale)
    r["block"] = idx
    return r


def concat_blocks(n: int, out_dir: Path, video: Path, total: int) -> None:
    concat_segments([f"block_{i:02d}" for i in range(n)], out_dir, video, total)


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


def verify_and_report(date: str, out_dir: Path, video: Path, video_props: dict,
                      results: list[dict], cmd_log: list, report_only: bool,
                      frame_tol: int = 16) -> int:
    """ffprobe 校验成片并写 render_report.json。返回退出码。"""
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
        # -c:v copy 的 concat 在块/clip 边界（时间戳不连续）有固有帧丢失（每段 0–1 帧）。
        # 容差按段数给定（默认 ±16，对应 15 块）：覆盖固有丢失但不掩盖真实坏片
        # （真坏片会差数百/上千帧）。时长由 duration_match 严格保证（±0.35s）。
        "frame_count_match": abs(int(vs.get("nb_frames") or 0) - total) <= frame_tol,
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
        "units": results if not report_only else [{"unit": u["unit"], "frames": u["frames"]} for u in video_props.get("units", [])],
        "commands": cmd_log if not report_only else [],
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
    ap.add_argument("--block-idx", type=int, default=-1, help="分块模式：渲染第 idx 块")
    ap.add_argument("--blocks", type=int, default=1, help="分块模式：总块数")
    ap.add_argument("--concat-blocks", action="store_true", help="分块模式：合并全部块成片并校验")
    # 调试局部渲染：任意帧区间出 mp4（复用分块内部逻辑），或单帧 still 出 png
    ap.add_argument("--frame-start", type=int, default=-1, help="调试：起始帧（含）")
    ap.add_argument("--frame-end", type=int, default=-1, help="调试：结束帧（不含）")
    ap.add_argument("--debug-tag", default="debug", help="调试：输出文件名前缀")
    ap.add_argument("--still-frame", type=int, default=-1, help="调试：渲染单帧 PNG（绝对帧号）")
    ap.add_argument("--scale", type=float, default=1.0, help="输出缩放（如 0.5 加速预览）")
    # 段级 clip 模式（片段复用：只重渲被改段）
    ap.add_argument("--plan", default="", help="clip 计划 JSON（默认 data/<date>/clips_plan.json）")
    ap.add_argument("--write-plan", action="store_true", help="生成 clip 计划（不渲染）")
    ap.add_argument("--emit-matrix", action="store_true", help="配合 --write-plan：输出 clips_matrix=/clip_groups= 供 GITHUB_OUTPUT")
    ap.add_argument("--clip-id", default="", help="只渲染指定 clip（如 pqjy_01）")
    ap.add_argument("--clip-group", default="", help="只渲染第 i 组 clip（全量运行）")
    ap.add_argument("--clip-groups", type=int, default=0, help="clip 分组总数（配合 --clip-group，默认 --blocks）")
    ap.add_argument("--concat-clips", action="store_true", help="按 clip 计划合并 out/<date>/clips/*.mp4 成片并校验")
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
    total = video_props["durationInFrames"]
    if not units:
        raise SystemExit("video_props 缺 units，请重跑 build_timeline.py")
    browser = args.browser_executable or os.environ.get("CHROME_BIN", "") or None
    plan_path = Path(args.plan) if args.plan else (data_dir(date) / "clips_plan.json")

    # ---- clip 计划（全量运行 prep 阶段生成；不渲染）----
    if args.write_plan:
        plan = build_clip_plan(video_props)
        write_json(plan_path, plan)
        if args.emit_matrix:
            groups = group_clips(plan["clips"], args.blocks)
            matrix = {"include": [{"job": f"g{i}"} for i in range(len(groups))]}
            print("clips_matrix=" + json.dumps(matrix, ensure_ascii=False, separators=(",", ":")))
            print(f"clip_groups={len(groups)}")
            print(f"clips_count={len(plan['clips'])}")
            return 0
        print(f"[render] clip 计划已写入 {plan_path}（{len(plan['clips'])} 个 clip）")
        return 0

    # ---- clip 模式：单 clip（修改重跑矩阵）----
    if args.clip_id:
        plan = read_json(plan_path)
        if not plan:
            raise SystemExit(f"缺少 clip 计划 {plan_path}，请先运行 build_timeline.py / apply_edit.py")
        r = render_clip_group([args.clip_id], plan, props, out_dir, max(args.workers, 1),
                              args.remotion_concurrency, browser, args.scale)
        write_json(out_dir / f"clip_{args.clip_id}_report.json", {
            "date": date, "generatedAt": now_iso(), "results": r})
        print(f"[render] clip {args.clip_id} 完成", flush=True)
        return 0

    # ---- clip 模式：全量运行按组渲染（矩阵 job 内渲染该组全部 clip）----
    if args.clip_group != "":
        plan = read_json(plan_path)
        if not plan:
            raise SystemExit(f"缺少 clip 计划 {plan_path}，请先运行 build_timeline.py")
        n = args.clip_groups or args.blocks
        groups = group_clips(plan["clips"], n)
        gi = int(args.clip_group)
        if gi < 0 or gi >= len(groups):
            raise SystemExit(f"--clip-group {gi} 超出分组数 {len(groups)}")
        g = groups[gi]
        r = render_clip_group(g["clips"], plan, props, out_dir, max(args.workers, 1),
                              args.remotion_concurrency, browser, args.scale)
        write_json(out_dir / f"clips_group_{gi:02d}_report.json", {
            "date": date, "generatedAt": now_iso(), "group": gi, "clips": g["clips"], "results": r})
        print(f"[render] clip 组 {gi}（{len(g['clips'])} 个）完成", flush=True)
        return 0

    # ---- clip 模式：合并全部 clip + 校验 + 抽帧（finish job）----
    if args.concat_clips:
        plan = read_json(plan_path)
        if not plan:
            raise SystemExit(f"缺少 clip 计划 {plan_path}")
        clip_paths = [out_dir / "clips" / f"{c['clipId']}.mp4" for c in plan["clips"]]
        concat_clip_files(clip_paths, out_dir, video, total)
        print(f"[render] clip 合并完成 → {video.name}", flush=True)
        extract_stills(video, out_dir, units)
        results = [{
            "clip": c["clipId"], "frames": c["frames"],
            "durationSec": round((c["frames"][1] - c["frames"][0]) / FPS, 3),
        } for c in plan["clips"]]
        return verify_and_report(date, out_dir, video, video_props, results, [],
                                 report_only=False, frame_tol=16 + len(plan["clips"]))

    # ---- 调试：单帧 still（超快，验证布局/中文/进度条位置）----
    if args.still_frame >= 0:
        frame = args.still_frame
        out_png = out_dir / f"debug_still_{frame}.png"
        cmd = ["npx", "remotion", "still", ENTRY, COMPOSITION, str(out_png),
               f"--frame={frame}", f"--props={props}", "--scale", str(args.scale)]
        if browser:
            cmd += ["--browser-executable", browser]
        last_err = ""
        for attempt in range(1, 4):
            res = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                                 encoding="utf-8", errors="replace")
            if res.returncode == 0:
                print(f"[render] still 完成：frame {frame} → {out_png}", flush=True)
                return 0
            last_err = (res.stderr or res.stdout)[-300:]
            print(f"[render] still 第{attempt}次失败: {last_err}", flush=True)
            time.sleep(3 * attempt)
        raise SystemExit(f"still 渲染失败（frame {frame}）: {last_err}")

    # ---- 调试：任意帧区间出 mp4 ----
    if args.frame_start >= 0 and args.frame_end > args.frame_start:
        r = render_range(args.frame_start, args.frame_end, args.debug_tag, props, out_dir,
                         max(args.workers, 1), args.remotion_concurrency, browser, args.scale)
        write_json(out_dir / f"{args.debug_tag}_report.json", {
            "date": date, "generatedAt": now_iso(), "scale": args.scale, **r})
        return 0

    # ---- 分块：单块渲染（block job）----
    if args.block_idx >= 0:
        if args.block_idx >= args.blocks:
            raise SystemExit(f"--block-idx {args.block_idx} 超出 --blocks {args.blocks}")
        r = render_block(args.block_idx, args.blocks, total, props, out_dir,
                         max(args.workers, 1), args.remotion_concurrency, browser)
        write_json(out_dir / f"block_{args.block_idx:02d}_report.json", {
            "date": date, "generatedAt": now_iso(), "blocks": args.blocks, **r})
        return 0

    # ---- 分块：合并全部块 + 校验 + 抽帧（finish job）----
    if args.concat_blocks:
        concat_blocks(args.blocks, out_dir, video, total)
        print(f"[render] 分块合并完成 → {video.name}")
        extract_stills(video, out_dir, units)
        results = []
        for i in range(args.blocks):
            rep = read_json(out_dir / f"block_{i:02d}_report.json") or {}
            results.append({"block": i, "frames": rep.get("frames"), "durationSec": rep.get("durationSec")})
        return verify_and_report(date, out_dir, video, video_props, results, [], report_only=False)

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
            concat_units(len(units), out_dir, video, total)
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

    return verify_and_report(date, out_dir, video, video_props, results, cmd_log,
                             report_only=args.report_only)


if __name__ == "__main__":
    raise SystemExit(main())
