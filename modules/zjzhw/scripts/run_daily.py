# -*- coding: utf-8 -*-
"""每日整体生成入口：一条命令跑完「取数 → 解析 → 图表 → 解说词 → 配音 → 时间轴 → 渲染」。

管线统一规划，但每段独立子进程（分段生成）：失败即停、可重跑、可校验。
默认到 build_timeline 为止（数据/音频/时间轴就绪），渲染可选（render 耗时约小时级，
需显式 --render 才触发）。

用法:
    python scripts/run_daily.py --date 20261225                     # 取数→时间轴（幂等，已产出即跳过）
    python scripts/run_daily.py --date 20261225 --force             # 全量重跑数据/音频阶段
    python scripts/run_daily.py --date 20261225 --render            # 渲染全部段 + concat（--render-only）
    python scripts/run_daily.py --date 20261225 --render --segments 0,1,2,3,4
    python scripts/run_daily.py --date 20261225 --from parse        # 从某阶段开始
    python scripts/run_daily.py --date 20261225 --stop-after build_audio

依赖：fetch_docs.py（ashare.ldragon.xyz 双源）、fetch_market.py（新浪行情）。
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from common import DATA_DIR, PUBLIC_DATA_DIR, date_dash, normalize_date, setup_stdio

PY = sys.executable


def stage_output(date: str) -> dict:
    """每个阶段的产物路径（存在即视为该阶段已完成，可跳过）。"""
    d = DATA_DIR / date
    return {
        "fetch_docs": d / "summary_today.txt",
        "fetch_market": d / "market" / "market_meta.json",
        "parse": d / "views.json",
        "make_charts": PUBLIC_DATA_DIR / date / "charts" / "kline.png",
        "build_script": d / "script.json",
        "build_audio": d / "audio" / "voiceover.mp3",
        "build_timeline": PUBLIC_DATA_DIR / date / "video_props.json",
    }


def argv(name: str, date: str, force: bool) -> list[str]:
    if name in ("fetch_docs", "fetch_market"):
        return [f"scripts/{name}.py", "--date", date] + (["--force"] if force else [])
    if name == "build_audio":
        return ["scripts/build_audio.py", "--date", date] + (["--force"] if force else [])
    if name in ("parse", "make_charts", "build_script", "build_timeline"):
        return [f"scripts/{name}.py", "--date", date]
    raise ValueError(f"未知阶段 {name}")


def run_stage(name: str, date: str, force: bool) -> bool:
    args = [PY, "-X", "utf8"] + argv(name, date, force)
    print(f"\n=== [{name}] ===", flush=True)
    proc = subprocess.run(args, cwd=Path(__file__).resolve().parent.parent)
    return proc.returncode == 0


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser(description="每日整体生成（管线统一 + 分段子进程）")
    ap.add_argument("--date", required=True)
    ap.add_argument("--force", action="store_true", help="重跑已有产物的阶段（fetch/script/audio）")
    ap.add_argument("--render", action="store_true", help="渲染全部段并 concat")
    ap.add_argument("--segments", default="", help="只渲染这些段索引（增量），如 '0,1,2,3,4'")
    ap.add_argument("--concurrency", type=int, default=1, help="渲染并发（默认 1，防 Chrome OOM）")
    ap.add_argument("--from", dest="from_stage", default="", help="从某阶段开始，如 parse")
    ap.add_argument("--stop-after", default="", help="执行到某阶段为止，如 build_audio")
    args = ap.parse_args()

    date = normalize_date(args.date)
    order = ["fetch_docs", "fetch_market", "parse", "make_charts",
             "build_script", "build_audio", "build_timeline"]
    outputs = stage_output(date)
    print(f"[run] 日期 {date_dash(date)} | 阶段：{' → '.join(order)}", flush=True)

    started = False
    for name in order:
        if args.from_stage:
            started = started or name == args.from_stage
            if not started:
                continue
        out = outputs.get(name)
        if out is not None and out.exists() and not args.force:
            print(f"[run] [{name}] 已产出 {out}，跳过（--force 重跑）", flush=True)
        else:
            if not run_stage(name, date, args.force):
                print(f"[run] 失败于阶段 [{name}]，停止。修复后可用 --from {name} 续跑。", flush=True)
                return 1
        if args.stop_after and name == args.stop_after:
            print(f"[run] 已到 --stop-after={name}，停止。", flush=True)
            return 0

    # 渲染（可选）
    if args.render:
        print("\n=== [render] ===", flush=True)
        r_args = [PY, "-X", "utf8", "render.py", "--date", date,
                  "--render-only", "--concurrency", str(args.concurrency)]
        if args.segments:
            r_args += ["--segments", args.segments]
        proc = subprocess.run(r_args, cwd=Path(__file__).resolve().parent.parent)
        if proc.returncode != 0:
            print("[run] 渲染失败，停止。", flush=True)
            return 1

    print("\n[run] 完成（默认不含渲染；如需渲染请加 --render）", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
