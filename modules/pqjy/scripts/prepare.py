# -*- coding: utf-8 -*-
"""一键准备：素材 → 布局测量 → 时间轴 → Remotion props。

用法: python scripts/prepare.py --date 20261225 [--skip-fetch]
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from common import data_dir, normalize_date, read_json, setup_stdio

SCRIPTS = Path(__file__).resolve().parent


def run(*args: str) -> None:
    print(f"\n>>> {Path(args[0]).name} {' '.join(args[1:])}", flush=True)
    res = subprocess.run([sys.executable, *(str(a) for a in args)], cwd=SCRIPTS.parent)
    if res.returncode != 0:
        raise SystemExit(f"命令失败: {args}")


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--skip-fetch", action="store_true")
    ap.add_argument("--skip-layout", action="store_true")
    ap.add_argument("--skip-audio", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)

    if not args.skip_fetch and not (d / "meta.json").exists():
        run(SCRIPTS / "fetch_docs.py", "--date", date)
    if not args.skip_audio and not (d / "audio_manifest.json").exists():
        run(SCRIPTS / "build_audio.py", "--date", date)
    if not args.skip_layout:
        run(SCRIPTS / "measure_layout.py", "--date", date)
    run(SCRIPTS / "build_timeline.py", "--date", date)

    layout = read_json(d / "layout_report.json")
    tl = read_json(d / "timeline_report.json")
    print(f"\n[prepare] 完成：总时长 {tl['duration_sec']}s（{tl['total_frames']} 帧），"
          f"滚动容器 {layout['scrollHeight']}px / 视口 {layout['clientHeight']}px，"
          f"与真实基准最大偏差 {layout['comparison'].get('max_abs_delta', 'N/A')}px")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
