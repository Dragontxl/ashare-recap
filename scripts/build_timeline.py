# -*- coding: utf-8 -*-
"""合并五模块时间轴 + 开场/桥段卡 → 统一 video_props.json。

用法:
    python scripts/build_timeline.py --date 20261225 [--skip-module-timeline]

流程:
    1. 重跑五模块 build_timeline（先删 voiceover.mp3，按新音频重生成模块 video_props）。
    2. 读各模块 video_props，重基 voiceStart/transitions 到全局帧；
       在模块间插入桥段卡；全局段序：
       [card_00, pqjy..., card_01, jhjj..., card_02, pmfp..., card_03, lhbfp..., card_04, zjzhw...]。
    3. 汇总 views（按模块键）、chapters（5 章）、transitions（模块内，重基）、
       渲染单元边界（10 单元）、durationInFrames。
    4. 复制各模块 public 资产（charts/图片/layout）到 combine/public/data/<date>/。
    5. 写 public/data/<date>/video_props.json + data/<date>/timeline_report.json。

卡时序：CARD_LEAD / CARD_TAIL / CARD_FADE（common.py 已定义）。
"""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from common import (
    CARD_FADE,
    CARD_LEAD,
    CARD_TAIL,
    FPS,
    LEAD,
    MODULES,
    data_dir,
    module_public_dir,
    module_root,
    normalize_date,
    now_iso,
    public_dir,
    read_json,
    setup_stdio,
    write_json,
)
from modules_runner import timeline_module

MODULE_CN = {"pqjy": "盘前纪要复盘", "jhjj": "集合竞价复盘", "pmfp": "盘面复盘",
             "lhbfp": "龙虎榜复盘", "zjzhw": "总结展望"}


def _card_segs(date: str) -> dict[str, dict]:
    cards = (read_json(data_dir(date) / "combined" / "cards.json") or {}).get("cards", [])
    audio = (read_json(data_dir(date) / "combined" / "audio_manifest.json") or {}).get("segments", [])
    by_card = {}
    for a in audio:
        if a.get("module") == "card" and a.get("cardKey"):
            by_card[a["cardKey"]] = a
    out = {}
    for c in cards:
        a = by_card.get(c["cardKey"])
        if not a:
            raise RuntimeError(f"卡片音频缺失: {c['cardKey']}，请先运行 build_audio.py")
        out[c["cardKey"]] = {
            **c,
            "module": "card", "kind": c["kind"], "chapter": c["chapter"],
            "title": c["title"], "narration": a["narration"],
            "audioSrc": a["audioSrc"], "audioFrames": a["audio_frames"],
            "durationFrames": a["audio_frames"], "cues": a["cues"],
            "revealAt": CARD_FADE,
        }
    return out


def _copy_public_assets(date: str) -> None:
    dst_base = public_dir(date)
    for m in MODULES:
        src = module_public_dir(m, date)
        if not src.exists():
            continue
        for item in src.iterdir():
            if item.name in ("audio", "video_props.json"):
                continue
            dst = dst_base / item.name
            if item.is_dir():
                shutil.copytree(item, dst, dirs_exist_ok=True)
            else:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, dst)


def build(date: str) -> dict:
    date = normalize_date(date)
    # 1) 重跑模块 build_timeline
    for m in MODULES:
        timeline_module(m, date)

    # 2) 读模块 video_props
    module_props = {}
    for m in MODULES:
        p = module_public_dir(m, date) / "video_props.json"
        props = read_json(p)
        if not props:
            raise RuntimeError(f"模块 video_props 缺失: {p}")
        module_props[m] = props

    # 模块段 → 统一 audioSrc（build_audio 落盘到 combine/public/data/<date>/audio/<module>_XX.<ext>）
    audio_manifest = (read_json(data_dir(date) / "combined" / "audio_manifest.json") or {})
    audio_src_map = {}
    for a in audio_manifest.get("segments", []):
        if a.get("module") and a.get("module") != "card":
            audio_src_map[(a["module"], a.get("localIndex"))] = a.get("audioSrc", "")

    cards = _card_segs(date)
    card_order = ["card_00", "card_01", "card_02", "card_03", "card_04"]

    # 3) 全局装配
    blocks: list[tuple[str, object]] = [("card", card_order[0])]
    for i, m in enumerate(MODULES):
        blocks.append(("module", m))
        if i < len(MODULES) - 1:
            blocks.append(("card", card_order[i + 1]))

    segments: list[dict] = []
    transitions: list[dict] = []
    chapters: list[dict] = []
    chapter_bounds: dict[str, tuple[int, int, int]] = {}  # m -> (start, voiceStart, end)
    stages: list[dict] = []  # 模块渲染舞台（含 lead）
    card_stages: list[dict] = []  # 卡片舞台
    cursor = 0

    for kind, payload in blocks:
        if kind == "card":
            seg = dict(cards[payload])
            if payload == "card_00":
                seg["voiceStart"] = cursor + LEAD
                block_len = LEAD + seg["audioFrames"] + CARD_TAIL
            else:
                seg["voiceStart"] = cursor + CARD_LEAD
                block_len = CARD_LEAD + seg["audioFrames"] + CARD_TAIL
            seg["durationFrames"] = block_len
            seg["index"] = len(segments)
            segments.append(seg)
            card_stages.append({"cardKey": payload, "startFrame": cursor,
                                "endFrame": cursor + block_len, "voiceStart": seg["voiceStart"],
                                "len": block_len})
            cursor += block_len
        else:
            m = payload
            props = module_props[m]
            offset = cursor
            segs = props.get("segments") or []
            # 模块首段全局 voiceStart（章节起点）
            first_voice = segs[0]["voiceStart"] + offset if segs else offset
            for s in segs:
                g = dict(s)
                g["voiceStart"] = s["voiceStart"] + offset
                g["module"] = m
                g.setdefault("localIndex", s.get("index"))
                unif = audio_src_map.get((m, s.get("index"))) or audio_src_map.get((m, g.get("localIndex")))
                if unif:
                    g["audioSrc"] = unif
                g["index"] = len(segments)
                segments.append(g)
            for tr in props.get("transitions") or []:
                t = dict(tr)
                for k in ("holdStart", "scrollStart", "scrollEnd", "settleEnd", "nextStart"):
                    if k in t:
                        t[k] = t[k] + offset
                t["module"] = m
                transitions.append(t)
            block_end = offset + props.get("durationInFrames", 0)
            module_lead = segs[0]["voiceStart"] if segs else 0
            stages.append({"module": m, "startFrame": offset, "endFrame": block_end,
                           "lead": module_lead, "len": props.get("durationInFrames", 0)})
            chapter_bounds[m] = (first_voice, first_voice, block_end)
            cursor = block_end

    # 章节
    for i, m in enumerate(MODULES):
        start, voice, end = chapter_bounds[m]
        chapters.append({"id": m, "no": i + 1, "name": MODULE_CN[m],
                         "startFrame": start, "endFrame": end, "voiceStart": voice})

    total_frames = cursor
    total_sec = total_frames / FPS

    # 4) 渲染单元边界
    units = []
    ch_first = {m: chapter_bounds[m][0] for m in MODULES}
    # 各卡 block 起点
    card_starts = {}
    for seg in segments:
        if seg.get("module") == "card":
            card_starts[seg["cardKey"]] = seg["voiceStart"] - (LEAD if seg["cardKey"] == "card_00" else CARD_LEAD)

    b1, b2, b3, b4 = (card_starts.get(f"card_{i:02d}") for i in (1, 2, 3, 4))
    c1, c2, c3, c4, c5 = (ch_first[m] for m in MODULES)
    units = [
        {"unit": 0, "frames": [0, c1], "content": "开场卡+lead"},
        {"unit": 1, "frames": [c1, b1], "content": "pqjy"},
        {"unit": 2, "frames": [b1, c2], "content": "桥1"},
        {"unit": 3, "frames": [c2, b2], "content": "jhjj"},
        {"unit": 4, "frames": [b2, c3], "content": "桥2"},
        {"unit": 5, "frames": [c3, b3], "content": "pmfp"},
        {"unit": 6, "frames": [b3, c4], "content": "桥3"},
        {"unit": 7, "frames": [c4, b4], "content": "lhbfp"},
        {"unit": 8, "frames": [b4, c5], "content": "桥4"},
        {"unit": 9, "frames": [c5, total_frames], "content": "zjzhw+tail"},
    ]

    # 5) views 汇总：各模块数据容器（docHtml/layout/jjlive/panmian/views）
    STRUCT_KEYS = {"date", "title", "durationInFrames", "fps", "width", "height",
                   "scale", "softwareTop", "segments", "transitions", "lead", "tail"}
    views = {m: {k: v for k, v in module_props[m].items() if k not in STRUCT_KEYS}
             for m in MODULES}

    props = {
        "date": date,
        "title": f"{date[4:6]}月{date[6:8]}日 A 股复盘",
        "durationInFrames": total_frames,
        "fps": FPS, "width": 1920, "height": 1080,
        "scale": 1.2, "softwareTop": 104,
        "chapters": chapters,
        "segments": segments,
        "transitions": transitions,
        "views": views,
        "units": units,
        "stages": stages,
        "cards": card_stages,
        "lead": LEAD, "tail": CARD_TAIL,
        "cardLead": CARD_LEAD, "cardTail": CARD_TAIL, "cardFade": CARD_FADE,
        "generatedAt": now_iso(),
    }
    write_json(public_dir(date) / "video_props.json", props)

    # 6) 复制模块 public 资产
    _copy_public_assets(date)

    report = {
        "date": date, "generatedAt": now_iso(), "fps": FPS,
        "total_frames": total_frames, "duration_sec": round(total_sec, 3),
        "chapters": chapters, "units": units,
        "segment_count": len(segments), "transition_count": len(transitions),
    }
    write_json(data_dir(date) / "timeline_report.json", report)
    return props


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)
    props = build(date)
    print(f"[timeline] {date} 完成：{len(props['segments'])} 段，"
          f"共 {props['durationInFrames']} 帧（{props['durationInFrames']/FPS:.1f}s），"
          f"10 渲染单元")
    for c in props["chapters"]:
        print(f"   章节{c['no']} {c['name']} [{c['startFrame']},{c['endFrame']}]")
    for u in props["units"]:
        print(f"   unit_{u['unit']:02d} [{u['frames'][0]},{u['frames'][1]}] {u['content']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
