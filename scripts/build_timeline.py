# -*- coding: utf-8 -*-
"""合并五模块时间轴 + 开场卡 → 统一 video_props.json。

用法:
    python scripts/build_timeline.py --date 20261225 [--skip-module-timeline]

流程:
    1. 重跑五模块 build_timeline（先删 voiceover.mp3，按新音频重生成模块 video_props）。
    2. 读各模块 video_props，重基 voiceStart/transitions 到全局帧；
       所有章节过渡页（card_01..card_04）已去掉，全局段序：
       [card_00, pqjy..., jhjj..., pmfp..., lhbfp..., zjzhw...]。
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


def _card_segs(date: str, keys: list[str] | None = None) -> dict[str, dict]:
    cards = (read_json(data_dir(date) / "combined" / "cards.json") or {}).get("cards", [])
    audio = (read_json(data_dir(date) / "combined" / "audio_manifest.json") or {}).get("segments", [])
    by_card = {}
    for a in audio:
        if a.get("module") == "card" and a.get("cardKey"):
            by_card[a["cardKey"]] = a
    out = {}
    for c in cards:
        if keys is not None and c["cardKey"] not in keys:
            continue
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


def module_props_from_combined(combined: dict, m: str, date: str) -> dict:
    """从旧 combined video_props 反推模块级 video_props（未改动模块复用）。"""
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


def build(date: str, module_props_override: dict[str, dict] | None = None) -> dict:
    date = normalize_date(date)
    # 1) 重跑模块 build_timeline（regenerate 时可注入已生成/反推的模块 props，跳过重跑）
    if module_props_override is None:
        for m in MODULES:
            timeline_module(m, date)

    # 2) 读模块 video_props
    module_props = {}
    for m in MODULES:
        if module_props_override is not None and m in module_props_override:
            module_props[m] = module_props_override[m]
            continue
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

    # 所有章节过渡页（card_01..card_04）已去掉，仅保留 card_00 开场卡。
    MODULE_CARDS: dict[str, str] = {}
    card_order = ["card_00"]
    cards = _card_segs(date, card_order)

    # 3) 全局装配
    blocks: list[tuple[str, object]] = [("card", card_order[0])]
    for m in MODULES:
        blocks.append(("module", m))
        bridge = MODULE_CARDS.get(m)
        if bridge:
            blocks.append(("card", bridge))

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

    # 4) 渲染单元边界（动态：跟随 blocks 装配，已删除的桥卡不产生独立单元）
    units = []
    ch_first = {m: chapter_bounds[m][0] for m in MODULES}
    # 各卡 block 起点
    card_starts = {}
    for seg in segments:
        if seg.get("module") == "card":
            card_starts[seg["cardKey"]] = seg["voiceStart"] - (LEAD if seg["cardKey"] == "card_00" else CARD_LEAD)

    # 边界序列：模块章节起点与桥卡起点交错（含开场卡起点 0 与总时长终点）
    pts: list[tuple[int, str]] = [(0, "开场卡+lead")]
    for kind, payload in blocks:
        if kind == "card":
            if payload == "card_00":
                continue
            pts.append((card_starts[payload], payload))
        else:
            pts.append((ch_first[payload], payload))
    pts.append((total_frames, "tail"))
    units = [
        {"unit": i, "frames": [st, pts[i + 1][0]], "content": label}
        for i, (st, label) in enumerate(pts[:-1])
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
          f"{len(props['units'])} 渲染单元")
    for c in props["chapters"]:
        print(f"   章节{c['no']} {c['name']} [{c['startFrame']},{c['endFrame']}]")
    for u in props["units"]:
        print(f"   unit_{u['unit']:02d} [{u['frames'][0]},{u['frames'][1]}] {u['content']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
