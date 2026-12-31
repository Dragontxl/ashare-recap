# -*- coding: utf-8 -*-
"""用调试分支代码重新生成 jhjj 并重装配 combined video_props（供 debug-render 复用）。

在 debug-render 的 prep job 中运行（旧 prep-<date> artifact 已下载到 public/data/<date>/
与 data/<date>/）。流程：
  1. 重跑 jhjj fetch_docs → generate_script → build_audio（新代码：无 closing 收尾段）。
  2. 复用旧 combined views['jhjj']['layout'] 构造 modules/jhjj/data/<date>/layout_report.json。
  3. 重跑 jhjj measure_layout --no-browser（重建 doc.html）+ build_timeline（新 video_props）。
  4. 从旧 combined 反推其余 4 模块的 module video_props（CI 环境无模块级资产）。
  5. 重装配 combined：build_timeline.build(date, module_props_override=...)，自动
     删除 card_01（盘前纪要→集合竞价）、card_02（集合竞价→盘面）桥卡与 jhjj closing 段。
  6. 复制新 jhjj 音频为 public/data/<date>/audio/jhjj_XX.mp3。

用法: python scripts/regenerate_jhjj.py --date 20261229
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from common import normalize_date, public_dir, read_json, setup_stdio, write_json
from build_timeline import build as build_combined

MODULE_ORDER = ["pqjy", "jhjj", "pmfp", "lhbfp", "zjzhw"]


def run(cwd: Path, args: list[str]) -> None:
    print(f"[regenerate] $ {' '.join(args)}", flush=True)
    res = subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                         encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise RuntimeError(
            f"命令失败 ({' '.join(args)}):\n{res.stdout[-800:]}\n{res.stderr[-800:]}"
        )


def _module_props_from_combined(combined: dict, m: str, date: str) -> dict:
    """从旧 combined video_props 反推模块级 video_props（CI 无模块资产时用）。"""
    stage = next(s for s in combined["stages"] if s["module"] == m)
    segs = []
    for s in combined["segments"]:
        if s.get("module") != m:
            continue
        g = dict(s)
        g["index"] = len(segs)
        g["voiceStart"] = s["voiceStart"] - stage["startFrame"]
        for k in ("module", "localIndex", "globalIndex", "audioSrc"):
            g.pop(k, None)
        segs.append(g)
    trs = []
    for t in combined["transitions"]:
        if t.get("module") != m:
            continue
        g = dict(t)
        for k in ("holdStart", "scrollStart", "scrollEnd", "settleEnd", "nextStart"):
            if k in g:
                g[k] -= stage["startFrame"]
        g.pop("module", None)
        g["fromIndex"] = len(trs)
        g["toIndex"] = len(trs) + 1
        trs.append(g)
    view = combined["views"].get(m, {})
    props = {
        "date": date,
        "title": view.get("title") or f"{date} {m}",
        "durationInFrames": stage["len"],
        "fps": combined["fps"],
        "width": combined["width"],
        "height": combined["height"],
        "scale": combined["scale"],
        "softwareTop": combined["softwareTop"],
        "segments": segs,
        "transitions": trs,
        "lead": stage.get("lead", 0),
        "tail": 0,
    }
    props.update(view)
    return props


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)
    root = Path.cwd()
    mod = root / "modules" / "jhjj"

    # 1) 重跑 jhjj fetch/generate/audio（新代码：无 closing 段）
    run(mod, [sys.executable, "scripts/fetch_docs.py", "--date", date, "--force"])
    run(mod, [sys.executable, "scripts/generate_script.py", "--date", date, "--force"])
    run(mod, [sys.executable, "scripts/build_audio.py", "--date", date, "--force"])

    # 2) 复用旧 combined layout 构造 layout_report.json（含 jjlive tables）
    old_props = read_json(public_dir(date) / "video_props.json")
    if not old_props:
        raise RuntimeError(f"combined video_props 缺失: {public_dir(date) / 'video_props.json'}")
    ol = old_props["views"]["jhjj"]["layout"]
    layout = {
        "date": date,
        "jingjia": {
            "clientHeight": ol["jingjia"]["clientHeight"],
            "clientWidth": ol["jingjia"].get("clientWidth", 1558),
            "scrollHeight": ol["jingjia"]["scrollHeight"],
            "maxScroll": ol["jingjia"]["maxScroll"],
            "anchorTops": ol["jingjia"]["anchorTops"],
        },
        "jjlive": {
            "tables": ol["jjlive"]["tables"],
        },
        "targets": ol.get("targets", []),
    }
    write_json(mod / "data" / date / "layout_report.json", layout)
    print(f"[regenerate] 复用旧 layout（anchorTops {len(layout['jingjia']['anchorTops'])} 行，"
          f"maxScroll {layout['jingjia']['maxScroll']}）")

    # 3) jhjj build_timeline（重建 doc.html，不重新测量布局）
    run(mod, [sys.executable, "scripts/measure_layout.py", "--date", date, "--no-browser"])
    doc_path = mod / "public" / "data" / date / "doc.html"
    if doc_path.exists():
        print(f"[regenerate] doc.html 重新生成（{doc_path.stat().st_size} 字节）")
    else:
        print("[regenerate] 警告：doc.html 未生成，build_timeline 可能失败")
    run(mod, [sys.executable, "scripts/build_timeline.py", "--date", date])

    # 4) 反推其余模块 module video_props（CI 无模块资产）
    new_jhjj = read_json(mod / "public" / "data" / date / "video_props.json")
    if not new_jhjj:
        raise RuntimeError(f"jhjj module video_props 缺失: {mod / 'public' / 'data' / date / 'video_props.json'}")
    override = {}
    for m in MODULE_ORDER:
        override[m] = new_jhjj if m == "jhjj" else _module_props_from_combined(old_props, m, date)

    # 5) 重装配 combined（删 card_01/card_02 + jhjj closing 段）
    patched = build_combined(date, module_props_override=override)
    print(f"[regenerate] combined 重装配完成：durationInFrames={patched['durationInFrames']}")

    # 6) 复制新 jhjj 音频到顶层
    pub_audio = public_dir(date) / "audio"
    pub_audio.mkdir(parents=True, exist_ok=True)
    for s in new_jhjj["segments"]:
        src = mod / "public" / "data" / date / "audio" / s["audioFile"]
        dst = pub_audio / f"jhjj_{s['index']:02d}.mp3"
        if src.exists():
            shutil.copy2(src, dst)
            print(f"[regenerate] 音频 {dst.name} <- {s['audioFile']}")
        else:
            print(f"[regenerate] 警告：音频缺失 {src}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
