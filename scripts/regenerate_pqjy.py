# -*- coding: utf-8 -*-
"""用调试分支代码重新生成 pqjy 并补丁 combined video_props（供 debug-render 复用）。

在 debug-render 的 prep job 中运行（旧 prep-<date> artifact 已下载到 public/data/<date>/
与 data/<date>/）。流程：
  1. 重跑 pqjy fetch_docs → generate_script → build_audio（新代码，需 AGNES/TTS/DOC secrets）。
  2. 复用旧 combined views['pqjy']['layout'] 构造 modules/pqjy/data/<date>/layout_report.json
     （文档几何与段落无关，anchorTops 含全部行，新锚点行 top 与实测一致）。
  3. 重跑 pqjy build_timeline（重算 targets）。
  4. 补丁 combined video_props：替换 pqjy segments/transitions/views，后移后续内容。
  5. 复制新 pqjy 音频为 public/data/<date>/audio/pqjy_XX.mp3。

用法: python scripts/regenerate_pqjy.py --date 20261229
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from common import data_dir, normalize_date, public_dir, read_json, setup_stdio, write_json

FPS = 30
LEAD = 30
CARD_LEAD = 24
CARD_TAIL = 24
CARD_FADE = 12
MODULE_CN = {"pqjy": "盘前纪要复盘", "jhjj": "集合竞价复盘", "pmfp": "盘面复盘",
             "lhbfp": "龙虎榜复盘", "zjzhw": "总结展望"}


def run(cwd: Path, args: list[str]) -> None:
    print(f"[regenerate] $ {' '.join(args)}", flush=True)
    res = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise RuntimeError(f"命令失败 ({' '.join(args)}):\n{res.stdout[-800:]}\n{res.stderr[-800:]}")


def patch_combined(old: dict, new: dict, date: str) -> dict:
    """替换 pqjy segments/transitions/views，后移后续内容，重算 units。"""
    pqjy_stage = next(s for s in old["stages"] if s["module"] == "pqjy")
    pqjy_offset = pqjy_stage["startFrame"]
    old_pqjy_len = pqjy_stage["len"]
    new_pqjy_len = new["durationInFrames"]
    delta = new_pqjy_len - old_pqjy_len
    print(f"[regenerate] pqjy_offset={pqjy_offset} old_len={old_pqjy_len} new_len={new_pqjy_len} delta={delta}")

    # 1) 替换 pqjy segments
    new_segs = new["segments"]
    pqjy_indices = [i for i, s in enumerate(old["segments"]) if s.get("module") == "pqjy"]
    if len(pqjy_indices) != len(new_segs):
        raise RuntimeError(f"pqjy 段数不匹配: {len(pqjy_indices)} vs {len(new_segs)}")
    for old_i, ns in zip(pqjy_indices, new_segs):
        g = dict(ns)
        g["voiceStart"] = ns["voiceStart"] + pqjy_offset
        g["module"] = "pqjy"
        g["localIndex"] = ns["index"]
        g["index"] = old_i
        g["audioSrc"] = f"data/{date}/audio/pqjy_{ns['index']:02d}.mp3"
        old["segments"][old_i] = g

    # 2) 替换 pqjy transitions
    new_tr_global = []
    for t in new["transitions"]:
        g = dict(t)
        for k in ("holdStart", "scrollStart", "scrollEnd", "settleEnd", "nextStart"):
            if k in g:
                g[k] = g[k] + pqjy_offset
        g["module"] = "pqjy"
        new_tr_global.append(g)
    tr_pqjy = [i for i, t in enumerate(old["transitions"]) if t.get("module") == "pqjy"]
    if len(tr_pqjy) != len(new_tr_global):
        raise RuntimeError(f"pqjy transitions 不匹配: {len(tr_pqjy)} vs {len(new_tr_global)}")
    for old_i, nt in zip(tr_pqjy, new_tr_global):
        old["transitions"][old_i] = nt

    # 3) 偏移非 pqjy 内容
    for s in old["segments"]:
        if s.get("module") == "pqjy":
            continue
        if s.get("module") == "card" and s.get("cardKey") == "card_00":
            continue
        if "voiceStart" in s:
            s["voiceStart"] += delta
    for t in old["transitions"]:
        if t.get("module") == "pqjy":
            continue
        for k in ("holdStart", "scrollStart", "scrollEnd", "settleEnd", "nextStart"):
            if k in t:
                t[k] += delta
    for c in old["chapters"]:
        if c.get("id") == "pqjy":
            continue
        for k in ("startFrame", "endFrame", "voiceStart"):
            if k in c:
                c[k] += delta
    for s in old["stages"]:
        if s.get("module") == "pqjy":
            continue
        for k in ("startFrame", "endFrame"):
            if k in s:
                s[k] += delta
    for c in old["cards"]:
        if c.get("cardKey") == "card_00":
            continue
        for k in ("startFrame", "endFrame", "voiceStart"):
            if k in c:
                c[k] += delta
    old["durationInFrames"] += delta

    # 4) pqjy stage/chapter 用新值
    pq_stage = next(s for s in old["stages"] if s["module"] == "pqjy")
    pq_stage["endFrame"] = pqjy_offset + new_pqjy_len
    pq_stage["len"] = new_pqjy_len
    pq_stage["lead"] = new_segs[0]["voiceStart"]
    pq_ch = next(c for c in old["chapters"] if c.get("id") == "pqjy")
    pq_first_voice = new_segs[0]["voiceStart"] + pqjy_offset
    pq_ch["startFrame"] = pq_first_voice
    pq_ch["endFrame"] = pqjy_offset + new_pqjy_len
    pq_ch["voiceStart"] = pq_first_voice

    # 5) 重算 units
    card_starts = {}
    for seg in old["segments"]:
        if seg.get("module") == "card":
            card_starts[seg["cardKey"]] = seg["voiceStart"] - (LEAD if seg["cardKey"] == "card_00" else CARD_LEAD)
    ch_first = {c["id"]: c["voiceStart"] for c in old["chapters"]}
    b1, b2, b3, b4 = (card_starts[f"card_{i:02d}"] for i in (1, 2, 3, 4))
    c1, c2, c3, c4, c5 = (ch_first[m] for m in ("pqjy", "jhjj", "pmfp", "lhbfp", "zjzhw"))
    total = old["durationInFrames"]
    old["units"] = [
        {"unit": 0, "frames": [0, c1], "content": "开场卡+lead"},
        {"unit": 1, "frames": [c1, b1], "content": "pqjy"},
        {"unit": 2, "frames": [b1, c2], "content": "桥1"},
        {"unit": 3, "frames": [c2, b2], "content": "jhjj"},
        {"unit": 4, "frames": [b2, c3], "content": "桥2"},
        {"unit": 5, "frames": [c3, b3], "content": "pmfp"},
        {"unit": 6, "frames": [b3, c4], "content": "桥3"},
        {"unit": 7, "frames": [c4, b4], "content": "lhbfp"},
        {"unit": 8, "frames": [b4, c5], "content": "桥4"},
        {"unit": 9, "frames": [c5, total], "content": "zjzhw+tail"},
    ]

    # 6) 替换 views['pqjy']
    STRUCT_KEYS = {"date", "title", "durationInFrames", "fps", "width", "height",
                   "scale", "softwareTop", "segments", "transitions", "lead", "tail"}
    old["views"]["pqjy"] = {k: v for k, v in new.items() if k not in STRUCT_KEYS}
    return old


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)
    root = Path.cwd()
    mod = root / "modules" / "pqjy"

    # 1) 重跑 pqjy fetch/generate/audio（新代码）
    run(mod, [sys.executable, "scripts/fetch_docs.py", "--date", date, "--force"])
    run(mod, [sys.executable, "scripts/generate_script.py", "--date", date, "--force"])
    run(mod, [sys.executable, "scripts/build_audio.py", "--date", date, "--force"])

    # 2) 复用旧 combined layout 构造 layout_report.json
    old_props = read_json(public_dir(date) / "video_props.json")
    ol = old_props["views"]["pqjy"]["layout"]
    layout = {
        "date": date,
        "clientHeight": ol["clientHeight"],
        "clientWidth": ol.get("clientWidth", 1558),
        "scrollHeight": ol["scrollHeight"],
        "maxScroll": ol["maxScroll"],
        "anchorTops": ol["anchorTops"],
        "targets": ol.get("targets", []),
    }
    write_json(mod / "data" / date / "layout_report.json", layout)
    print(f"[regenerate] 复用旧 layout（anchorTops {len(layout['anchorTops'])} 行，maxScroll {layout['maxScroll']}）")

    # 3) pqjy build_timeline（需 doc.html；用新下载的 panqian.txt 重新生成，
    #    不复用旧 prep 的 doc.html——旧产物可能来自错误的源（如竞价分析））
    #    注意：measure_layout --no-browser 只 build_doc_html 不重新测量（复用旧 layout）。
    run(mod, [sys.executable, "scripts/measure_layout.py", "--date", date, "--no-browser"])
    doc_path = mod / "public" / "data" / date / "doc.html"
    if doc_path.exists():
        print(f"[regenerate] doc.html 重新生成（panqian.txt → {doc_path}，{doc_path.stat().st_size} 字节）")
    else:
        print("[regenerate] 警告：doc.html 未生成，build_timeline 可能失败")
    run(mod, [sys.executable, "scripts/build_timeline.py", "--date", date])

    # 4) 补丁 combined
    new_props = read_json(mod / "public" / "data" / date / "video_props.json")
    patched = patch_combined(old_props, new_props, date)
    write_json(public_dir(date) / "video_props.json", patched)
    print(f"[regenerate] combined video_props 补丁完成：durationInFrames={patched['durationInFrames']}")

    # 5) 复制新 pqjy 音频
    pub_audio = public_dir(date) / "audio"
    pub_audio.mkdir(parents=True, exist_ok=True)
    for s in new_props["segments"]:
        src = mod / "public" / "data" / date / "audio" / s["audioFile"]
        dst = pub_audio / f"pqjy_{s['index']:02d}.mp3"
        shutil.copy2(src, dst)
        print(f"[regenerate] 音频 {dst.name} <- {s['audioFile']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
