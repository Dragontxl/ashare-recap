# -*- coding: utf-8 -*-
"""片段（clip）规划与复用判定：把统一 video_props 切成「段级」可独立渲染/复用的帧区间。

clip 定义（全局帧区间，首尾相接覆盖整片）：
  - card_00 开场卡：[cards[0].startFrame, cards[0].endFrame)
  - 模块段（module m 第 k 段）：
      start = (k == 0 ? stage.startFrame : seg[k].voiceStart)
      end   = (k < n-1 ? seg[k+1].voiceStart : stage.endFrame)
    即每段包含本段语音 + 段尾 hold/scroll/settle 过渡到下一段（最后一段含 tail）。

复用判定用 signature：只包含「影响本 clip 画面像素」的输入（模块 views 去掉 reveal 时机字段
后的摘要、本段相对 clip 起点的字段、本段到下一段的 transition、下一段标题、章节信息等），
不包含任何全局时间轴量（整片时长/全局起始帧/模块总时长），因此：
  - 别的章节/别的段时长变化不会改变本 clip 的 signature；
  - 同一模块内更早的段时长变化只会平移全局帧号，clip 内容不变（signature 不变）。

用法：
    python scripts/clips.py --date 20261231 [--write] [--old-manifest data/20261231/clips_plan.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from common import (
    data_dir,
    normalize_date,
    now_iso,
    public_dir,
    read_json,
    setup_stdio,
    sha256_text,
    write_json,
)

SIG_VERSION = 1
_TIMING_KEYS = ("holdStart", "scrollStart", "scrollEnd", "settleEnd", "nextStart")
_REVEAL_KEYS = {"chainsplit"}


def canonical_json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def strip_reveal(obj):
    """递归去掉 reveal 时机字段（reveal/reveals/shortReveal/... 与 chainSplit）。

    这些字段由解说词/音频时长派生，单独变化时已体现在 clip 自身的段字段里；
    去掉它们可避免「同模块另一段改了时长 → 本段 reveal 数值变化 → 误判本段需重渲」。
    """
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if "reveal" in kl or kl in _REVEAL_KEYS:
                continue
            out[k] = strip_reveal(v)
        return out
    if isinstance(obj, list):
        return [strip_reveal(x) for x in obj]
    return obj


def views_digest(module_views: dict) -> str:
    return sha256_text(canonical_json(strip_reveal(module_views or {})))


def _rel_segment(seg: dict, clip_start: int) -> dict:
    """段字段（时间改为相对 clip 起点），去掉与画面无关的全局标识。"""
    out = {}
    for k, v in seg.items():
        if k in ("index", "module", "localIndex", "globalIndex"):
            continue
        if k == "voiceStart":
            out["relVoiceStart"] = int(v) - int(clip_start)
            continue
        out[k] = v
    return out


def _rel_transition(tr: dict, clip_start: int) -> dict:
    out = {}
    for k, v in tr.items():
        if k in ("module", "fromIndex", "toIndex"):
            continue
        if k in _TIMING_KEYS:
            out[k] = int(v) - int(clip_start)
        else:
            out[k] = v
    return out


def _sig(obj: dict) -> str:
    return sha256_text(canonical_json(obj))


def build_clip_plan(props: dict) -> dict:
    """从合并 video_props 生成 clip 计划（含每个 clip 的 signature）。"""
    date = props.get("date", "")
    total = int(props.get("durationInFrames", 0))
    segments = props.get("segments") or []
    stages = props.get("stages") or []
    chapters = {c.get("id"): c for c in (props.get("chapters") or [])}
    chapter_count = len(chapters) or len(stages)
    views = props.get("views") or {}
    transitions = props.get("transitions") or []
    lead = props.get("lead", 30)
    tail = props.get("tail", 24)
    scale = props.get("scale", 1.2)
    software_top = props.get("softwareTop", 104)

    clips: list[dict] = []

    # 1) 卡片 clip（开场卡）
    for c in props.get("cards") or []:
        ck = c.get("cardKey")
        seg = next((s for s in segments if s.get("cardKey") == ck), None)
        if not seg:
            continue
        a, b = int(c["startFrame"]), int(c["endFrame"])
        sig_obj = {
            "v": SIG_VERSION,
            "kind": "card",
            "date": date,
            "cardKey": ck,
            "len": int(c.get("len", b - a)),
            "cardFade": props.get("cardFade", 12),
            "segment": _rel_segment(seg, a),
        }
        clips.append({
            "clipId": ck,
            "kind": "card",
            "module": "card",
            "localIndex": None,
            "segmentIndex": seg.get("index"),
            "chapter": seg.get("chapter", "开场"),
            "title": seg.get("title", ck),
            "frames": [a, b],
            "signature": _sig(sig_obj),
        })

    # 2) 模块段 clip
    for stage_idx, st in enumerate(stages):
        m = st.get("module")
        segs = sorted(
            [s for s in segments if s.get("module") == m and not s.get("cardKey")],
            key=lambda s: int(s.get("localIndex", s.get("index", 0))),
        )
        if not segs:
            continue
        stage_start = int(st["startFrame"])
        stage_end = int(st["endFrame"])
        vd = views_digest(views.get(m) or {})
        chapter = chapters.get(m) or {}
        chapter_name = chapter.get("name") or m
        chapter_no = int(chapter.get("no") or (stage_idx + 1))
        show_ending = stage_idx == len(stages) - 1
        trs = [t for t in transitions if t.get("module") == m]

        for k, seg in enumerate(segs):
            clip_start = stage_start if k == 0 else int(seg["voiceStart"])
            clip_end = int(segs[k + 1]["voiceStart"]) if k < len(segs) - 1 else stage_end
            if clip_end <= clip_start:
                raise RuntimeError(f"clip 区间非法: {m}#{k} [{clip_start},{clip_end})")
            next_seg = segs[k + 1] if k < len(segs) - 1 else None
            tr = next((t for t in trs if int(t.get("fromIndex", -1)) == k), None) if next_seg else None
            sig_obj = {
                "v": SIG_VERSION,
                "kind": "module",
                "module": m,
                "date": date,
                "chapterName": chapter_name,
                "chapterNo": chapter_no,
                "chapterCount": chapter_count,
                "showEnding": show_ending,
                "scale": scale,
                "softwareTop": software_top,
                "lead": lead,
                "tail": tail,
                "viewsDigest": vd,
                "segment": _rel_segment(seg, clip_start),
                "transition": _rel_transition(tr, clip_start) if tr else None,
                "nextSegment": (
                    {
                        "title": next_seg.get("title", ""),
                        "part": next_seg.get("part", ""),
                        "chapter": next_seg.get("chapter", ""),
                    }
                    if next_seg
                    else None
                ),
            }
            clips.append({
                "clipId": f"{m}_{int(seg.get('localIndex', k)):02d}",
                "kind": "module",
                "module": m,
                "localIndex": int(seg.get("localIndex", k)),
                "segmentIndex": seg.get("index"),
                "chapter": seg.get("chapter", ""),
                "title": seg.get("title", ""),
                "frames": [clip_start, clip_end],
                "signature": _sig(sig_obj),
            })

    clips.sort(key=lambda c: c["frames"][0])
    # 覆盖校验：首尾相接、恰好覆盖 [0, total)
    cur = 0
    for c in clips:
        a, b = c["frames"]
        if a != cur:
            raise RuntimeError(f"clip 不连续: {c['clipId']} start={a} 期望 {cur}")
        if b <= a:
            raise RuntimeError(f"clip 空区间: {c['clipId']} [{a},{b})")
        cur = b
    if cur != total:
        raise RuntimeError(f"clip 总帧数 {cur} != durationInFrames {total}")

    return {
        "date": date,
        "generatedAt": now_iso(),
        "totalFrames": total,
        "clipCount": len(clips),
        "clips": clips,
    }


def plan_for_date(date: str) -> dict:
    props = read_json(public_dir(date) / "video_props.json")
    if not props:
        raise SystemExit(f"缺少 {public_dir(date) / 'video_props.json'}，请先运行 build_timeline.py")
    return build_clip_plan(props)


def compute_plan(new_plan: dict, old_manifest: dict | None) -> dict:
    """对比新旧 manifest，标出可复用/需重渲染 clip。"""
    old_map = {}
    if old_manifest:
        for c in old_manifest.get("clips") or []:
            if c.get("clipId"):
                old_map[c["clipId"]] = c
    to_render: list[str] = []
    reused: list[str] = []
    changed: list[dict] = []
    for c in new_plan["clips"]:
        old = old_map.get(c["clipId"])
        same = bool(old and old.get("signature") == c["signature"])
        c["reuse"] = same
        if same:
            reused.append(c["clipId"])
        else:
            to_render.append(c["clipId"])
            changed.append({
                "clipId": c["clipId"],
                "reason": "new" if old is None else "signature_changed",
                "title": c.get("title", ""),
                "frames": c["frames"],
            })
    out = dict(new_plan)
    out["reused"] = reused
    out["to_render"] = to_render
    out["changed"] = changed
    return out


def group_clips(clips: list[dict], n_groups: int) -> list[dict]:
    """把 clip 按帧数均衡分成 n_groups 组（全量渲染用）。"""
    n_groups = max(1, min(int(n_groups), len(clips)))
    groups = [{"group": i, "clips": [], "frames": 0} for i in range(n_groups)]
    for c in sorted(clips, key=lambda x: -(x["frames"][1] - x["frames"][0])):
        g = min(groups, key=lambda x: x["frames"])
        g["clips"].append(c["clipId"])
        g["frames"] += c["frames"][1] - c["frames"][0]
    for g in groups:
        g["clips"].sort(key=lambda cid: next(c["frames"][0] for c in clips if c["clipId"] == cid))
    groups.sort(key=lambda g: g["group"])
    return groups


def render_matrix(plan: dict, full: bool, n_groups: int) -> list[dict]:
    """生成 workflow render matrix 条目：[{"job": "..."}]。"""
    if full:
        return [{"job": f"g{i}"} for i in range(max(1, min(int(n_groups), len(plan["clips"]))))]
    return [{"job": cid} for cid in plan.get("to_render") or []]


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser(description="片段规划与复用判定")
    ap.add_argument("--date", required=True)
    ap.add_argument("--write", action="store_true", help="写入 data/<date>/clips_plan.json")
    ap.add_argument("--old-manifest", default="", help="旧 clips manifest 路径（R2 下载）")
    ap.add_argument("--full", action="store_true", help="全量运行：输出分组 matrix")
    ap.add_argument("--groups", type=int, default=15)
    args = ap.parse_args()
    date = normalize_date(args.date)
    plan = plan_for_date(date)
    old = read_json(args.old_manifest) if args.old_manifest else None
    if old:
        plan = compute_plan(plan, old)
    out_path = data_dir(date) / "clips_plan.json"
    if args.write:
        write_json(out_path, plan)
        print(f"[clips] 写入 {out_path}")
    print(f"[clips] {date}: {plan['clipCount']} 个 clip，共 {plan['totalFrames']} 帧")
    for c in plan["clips"]:
        a, b = c["frames"]
        flag = ""
        if old:
            flag = " 复用" if c.get("reuse") else " 重渲染"
        print(f"   {c['clipId']:10s} [{a:6d},{b:6d}) {b - a:5d}帧  {c['title']}{flag}")
    if old:
        print(f"[clips] 复用 {len(plan['reused'])}，重渲染 {len(plan['to_render'])}: {plan['to_render']}")
    if args.full:
        groups = group_clips(plan["clips"], args.groups)
        print("[clips] groups:", json.dumps(groups, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
