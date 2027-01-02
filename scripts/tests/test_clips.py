# -*- coding: utf-8 -*-
"""片段（clip）计划 / 复用判定单测（纯函数，合成 props）。"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from clips import build_clip_plan, compute_plan, group_clips  # noqa: E402


def _seg(module, local, voice_start, duration, narration, index, **extra):
    seg = {
        "index": index, "module": module, "localIndex": local,
        "kind": "topic", "chapter": "章", "title": f"{module}-{local}", "part": "",
        "narration": narration, "voiceStart": voice_start, "audioFrames": duration,
        "durationFrames": duration, "cues": [{"text": narration[:4], "raw": narration,
                                              "startFrame": 0, "endFrame": duration}],
        "audioSrc": f"data/20260101/audio/{module}_{local:02d}.mp3",
    }
    seg.update(extra)
    return seg


def _props():
    # card: [0,100)；pqjy stage [100,1000)：lead 30，两段（voiceStart 130 / 600），尾 45
    # jhjj stage [1000,2000)：lead 30，一段（voiceStart 1030）
    segs = [
        {"index": 0, "module": "card", "cardKey": "card_00", "kind": "opening",
         "chapter": "开场", "title": "今日总览", "narration": "开场词", "voiceStart": 30,
         "audioFrames": 46, "durationFrames": 46, "cues": [], "chips": [], "metrics": {}},
        _seg("pqjy", 0, 130, 200, "盘前第一段", 1, line=3),
        _seg("pqjy", 1, 600, 355, "盘前第二段", 2, line=4),
        _seg("jhjj", 0, 1030, 925, "竞价第一段", 3, line=5),
    ]
    return {
        "date": "20260101", "title": "1月1日 A 股复盘", "durationInFrames": 2000,
        "fps": 30, "width": 1920, "height": 1080, "scale": 1.2, "softwareTop": 104,
        "lead": 30, "tail": 24, "cardLead": 24, "cardTail": 24, "cardFade": 12,
        "chapters": [
            {"id": "pqjy", "no": 1, "name": "盘前纪要复盘", "startFrame": 130, "endFrame": 1000},
            {"id": "jhjj", "no": 2, "name": "集合竞价复盘", "startFrame": 1030, "endFrame": 2000},
        ],
        "stages": [
            {"module": "pqjy", "startFrame": 100, "endFrame": 1000, "lead": 30, "len": 900},
            {"module": "jhjj", "startFrame": 1000, "endFrame": 2000, "lead": 30, "len": 1000},
        ],
        "cards": [{"cardKey": "card_00", "startFrame": 0, "endFrame": 100, "voiceStart": 30, "len": 100}],
        "segments": segs,
        "transitions": [
            {"fromIndex": 0, "toIndex": 1, "holdStart": 330, "scrollStart": 354,
             "scrollEnd": 402, "settleEnd": 408, "nextStart": 408, "module": "pqjy"},
        ],
        "views": {
            "pqjy": {"docHtml": "<html/>", "layout": {"targets": [0, 100]}},
            "jhjj": {"docHtml": "<html/>", "views": {"x": {"reveal": 0.4}}},
        },
    }


def test_plan_partition():
    plan = build_clip_plan(_props())
    ids = [c["clipId"] for c in plan["clips"]]
    assert ids == ["card_00", "pqjy_00", "pqjy_01", "jhjj_00"], ids
    frames = {c["clipId"]: c["frames"] for c in plan["clips"]}
    assert frames["card_00"] == [0, 100], frames
    assert frames["pqjy_00"] == [100, 600], frames
    assert frames["pqjy_01"] == [600, 1000], frames
    assert frames["jhjj_00"] == [1000, 2000], frames
    assert plan["totalFrames"] == 2000


def _shift_after(props, threshold, delta):
    """模拟时间轴：>= threshold 的绝对时间字段整体后移 delta（cue 相对帧不动）。"""
    keys = ("voiceStart", "startFrame", "endFrame", "holdStart", "scrollStart",
            "scrollEnd", "settleEnd", "nextStart")

    def bump(o):
        if isinstance(o, dict):
            for k, v in list(o.items()):
                if k == "cues":
                    continue
                if k in keys and isinstance(v, int) and v >= threshold:
                    o[k] = v + delta
                else:
                    bump(v)
        elif isinstance(o, list):
            for x in o:
                bump(x)

    bump(props)
    props["durationInFrames"] += delta


def test_signature_invariance_and_change():
    base = _props()
    p1 = build_clip_plan(base)

    # 1) 改 pqjy_00：文本+时长变化，后续时间整体后移 → 只有 pqjy_00 需重渲
    props = copy.deepcopy(base)
    seg = next(s for s in props["segments"] if s.get("module") == "pqjy" and s.get("localIndex") == 0)
    old_end = seg["voiceStart"] + seg["durationFrames"]
    seg["durationFrames"] += 60
    seg["audioFrames"] += 60
    seg["narration"] = "改过的第一段"
    seg["cues"].append({"text": "x", "raw": "x", "startFrame": 100, "endFrame": 160})
    _shift_after(props, old_end, 60)
    p2 = build_clip_plan(props)
    cmp = compute_plan(p2, p1)
    assert cmp["to_render"] == ["pqjy_00"], cmp["to_render"]
    assert set(cmp["reused"]) == {"card_00", "pqjy_01", "jhjj_00"}

    # 2) 改最后一段（不改变后续任何时间）→ 只有该段需重渲
    props = copy.deepcopy(base)
    seg = next(s for s in props["segments"] if s.get("module") == "jhjj")
    seg["narration"] = "竞价改过"
    p3 = build_clip_plan(props)
    cmp = compute_plan(p3, p1)
    assert cmp["to_render"] == ["jhjj_00"], cmp["to_render"]

    # 3) 无旧 manifest → 全部重渲
    cmp = compute_plan(p1, None)
    assert len(cmp["to_render"]) == 4 and not cmp["reused"]


def test_group_clips():
    plan = build_clip_plan(_props())
    groups = group_clips(plan["clips"], 2)
    assert len(groups) == 2
    all_ids = [cid for g in groups for cid in g["clips"]]
    assert sorted(all_ids) == sorted(c["clipId"] for c in plan["clips"])
    groups = group_clips(plan["clips"], 99)
    assert len(groups) == len(plan["clips"])


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS {name}")
    print("all clips tests passed")
