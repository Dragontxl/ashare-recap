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

from common import data_dir, normalize_date, public_dir, read_json, setup_stdio, write_json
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

    # 2) 构造 layout_report.json（含 jjlive tables 几何，供 build_timeline 计算滚动目标）。
    #    若 git 内已提交最新的 layout_report.json（列3 字号放大后本地重测的 jjlive 几何），
    #    则优先使用；否则复用旧 combined layout。复用旧几何会在字号/行高变化时使高亮滚动错位。
    #    old_props 同时供步骤4 反推其余模块 module video_props，必须始终读取。
    layout_path = mod / "data" / date / "layout_report.json"
    git_layout = read_json(layout_path) if layout_path.exists() else None
    old_props = read_json(public_dir(date) / "video_props.json")
    if not old_props:
        raise RuntimeError(f"combined video_props 缺失: {public_dir(date) / 'video_props.json'}")
    if git_layout and git_layout.get("jjlive", {}).get("tables"):
        layout = git_layout
        db = layout["jjlive"]["tables"].get("daban") or {}
        print(f"[regenerate] 使用 git 内 layout_report.json（jjlive 几何已更新，"
              f"daban maxScroll={db.get('maxScroll', '?')} rows={len(db.get('rowTops') or {})}）")
    else:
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
        write_json(layout_path, layout)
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

    # 4.5) 同步 combined audio_manifest 的 jhjj 条目（关键修复）
    # 旧 prep artifact 的 combined manifest 是 7 段（无 jjlive、含 closing），而新模块
    # 段是 8 段（含 jjlive、无 closing）。若直接用旧 manifest，build_combined 会把
    # localIndex 0-6 的 audioSrc 映射错位、localIndex 7 无匹配而保留模块命名
    # data/<date>/audio/seg_XX.mp3（顶层未复制该名 → 渲染 404）。
    # 这里用新模块段重建 jhjj 条目，命名与步骤 6 复制一致（jhjj_<idx>.<ext>）。
    manifest_path = data_dir(date) / "combined" / "audio_manifest.json"
    combined_manifest = read_json(manifest_path) or {}
    combined_segs = [a for a in (combined_manifest.get("segments") or []) if a.get("module") != "jhjj"]
    jhjj_copies = []  # (idx, audio_file, pub_name) 供步骤 6 复制
    for s in new_jhjj["segments"]:
        idx = int(s["index"])
        audio_file = s.get("audioFile") or f"seg_{idx:02d}.mp3"
        ext = audio_file.rsplit(".", 1)[-1] if "." in audio_file else "mp3"
        pub_name = f"jhjj_{idx:02d}.{ext}"
        e = dict(s)
        e["module"] = "jhjj"
        e["localIndex"] = idx
        e["audioSrc"] = f"data/{date}/audio/{pub_name}"
        e["audio_file"] = audio_file
        e.pop("index", None)
        e.pop("audioFile", None)
        combined_segs.append(e)
        jhjj_copies.append((idx, audio_file, pub_name))
    combined_manifest["segments"] = combined_segs
    write_json(manifest_path, combined_manifest)
    print(f"[regenerate] combined audio_manifest jhjj 同步：{len(jhjj_copies)} 段")

    # 5) 重装配 combined（删 card_01/card_02 + jhjj closing 段）
    patched = build_combined(date, module_props_override=override)
    print(f"[regenerate] combined 重装配完成：durationInFrames={patched['durationInFrames']}")

    # 6) 复制新 jhjj 音频到顶层（命名与同步后的 manifest audioSrc 一致）
    pub_audio = public_dir(date) / "audio"
    pub_audio.mkdir(parents=True, exist_ok=True)
    for idx, audio_file, pub_name in jhjj_copies:
        src = mod / "public" / "data" / date / "audio" / audio_file
        dst = pub_audio / pub_name
        if src.exists():
            shutil.copy2(src, dst)
            print(f"[regenerate] 音频 {pub_name} <- {audio_file}")
        else:
            print(f"[regenerate] 警告：音频缺失 {src}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
