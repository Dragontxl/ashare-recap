# -*- coding: utf-8 -*-
"""龙虎榜复盘：合并脚本 + 音频，生成 Remotion video_props.json 与时间轴报告。

无文档滚动，转场只做五视图交叉淡入（视图切换）。每段带 view/focus 驱动交互演示，
揭示时机由解说词 cue 注入（解说到哪、对应数据在哪出现，已出现保留）。

产出：
  public/data/<date>/video_props.json   Remotion render/still 的 --props 输入
  public/data/<date>/audio/*.mp3        各段配音（供 staticFile）
  data/<date>/audio/voiceover.mp3       整段配音时间轴（含静音间隔）
  data/<date>/timeline_report.json      时间轴核对报告

用法: python scripts/build_timeline.py --date 20261225
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from common import data_dir, normalize_date, public_dir, read_json, setup_stdio, write_json

FPS = 30
LEAD = 30        # 开场前停留
HOLD = 24        # 语音结束后停留（0.8s）
XFADE = 18       # 三视图交叉淡入（0.6s）
SETTLE = 6       # 到位后停顿（0.2s）
TAIL = 45        # 收尾后停留

# 各视图 reveal 触发词顺序（数据驱动，触发词出现在解说词 cue 即揭示）。
# key → (view, focus) 分派；每个揭示项 (target_key, 触发词)。
OVERVIEW_ORDER = [
    ("sentiment", "市场情绪"),
    ("structure", "资金结构"),
    ("battlefield", "主要战场"),
    ("leaders", "龙头"),
    ("exits", "出逃"),
]


def first_cue(cues: list[dict], trigger: str, start: int, audio_frames: int):
    for j in range(start, len(cues)):
        if trigger in cues[j]["text"]:
            return j, cues[j]["startFrame"] / max(1, audio_frames)
    return None, None


def assign_reveals(cues: list[dict], audio_frames: int, order: list[tuple]) -> dict:
    """按解说词 cue 给揭示项分配时机（0-1，相对该段语音窗口）。

    用游标保证单调递增；触发词未命中时按叙事位置在 [0.06, 0.92] 均分兜底。
    """
    result: dict = {}
    cursor = 0
    last = 0.0
    total = len(order)
    for pos, (key, trigger) in enumerate(order):
        j, t = first_cue(cues, trigger, cursor, audio_frames)
        if t is not None:
            cursor = j + 1
        else:
            t = 0.06 + (0.92 - 0.06) * (pos / max(1, total))
        t = max(t, last)
        result[key] = t
        last = t
    return result


def apply_overview_reveals(views: dict, seg: dict) -> None:
    ov = views.get("overview") or {}
    r = assign_reveals(seg["cues"], seg["audioFrames"], OVERVIEW_ORDER)
    ov["reveals"] = [round(r[k], 4) for k in ("sentiment", "structure", "battlefield", "leaders", "exits")]
    ov["reveal"] = round(r["sentiment"], 4)


def apply_rank_reveals(rows: list[dict], seg: dict) -> None:
    order = [(str(i), row.get("name", "")) for i, row in enumerate(rows)]
    r = assign_reveals(seg["cues"], seg["audioFrames"], order)
    for i, row in enumerate(rows):
        row["reveal"] = round(r.get(str(i), 0.5), 4)


def apply_seat_reveals(views: dict, seg: dict) -> None:
    seats = views.get("seats") or []
    coop = views.get("coop") or []
    res = views.get("resonance") or []
    order: list[tuple] = []
    for i, s in enumerate(seats):
        # 用营业部地名片段作触发词（短名含「·」可能被 cue 切分）
        short = s.get("short") or s.get("name") or ""
        trigger = ""
        for frag in ("西安西大街", "长宁区江苏路", "宁波和济街", "江苏路", "彩田路", "和济街"):
            if frag in short:
                trigger = frag
                break
        order.append((f"seat{i}", trigger or short))
    for i, c in enumerate(coop):
        order.append((f"coop{i}", c.get("target", "")))
    for i, x in enumerate(res):
        order.append((f"res{i}", x.get("direction", "")))
    r = assign_reveals(seg["cues"], seg["audioFrames"], order)
    for i, s in enumerate(seats):
        s["reveal"] = round(r.get(f"seat{i}", 0.5), 4)
    for i, c in enumerate(coop):
        c["reveal"] = round(r.get(f"coop{i}", 0.5), 4)
    for i, x in enumerate(res):
        x["reveal"] = round(r.get(f"res{i}", 0.5), 4)


def apply_trend_reveals(rows: list[dict], seg: dict) -> None:
    order = [(r.get("dim", str(i)), r.get("dim", "")) for i, r in enumerate(rows)]
    r = assign_reveals(seg["cues"], seg["audioFrames"], order)
    for i, row in enumerate(rows):
        row["reveal"] = round(r.get(row.get("dim", str(i)), 0.5), 4)


def apply_reason_reveals(rows: list[dict], seg: dict) -> None:
    order = [(r.get("name", str(i)), r.get("name", "")) for i, r in enumerate(rows)]
    r = assign_reveals(seg["cues"], seg["audioFrames"], order)
    for i, row in enumerate(rows):
        row["reveal"] = round(r.get(row.get("name", str(i)), 0.5), 4)


def inject_reveals(views: dict, seg: dict) -> None:
    view = seg.get("view", "overview")
    mode = (seg.get("focus") or {}).get("mode", "")
    if view == "overview":
        # 收尾（cards）是总览唯一展示段：按其解说 cue 注入 overview.reveals
        if mode == "cards" or mode == "intro":
            apply_overview_reveals(views, seg)
    elif view == "rank":
        apply_rank_reveals(views.get("netBuy") or [], seg) if mode == "buy" else \
            apply_rank_reveals(views.get("netSell") or [], seg)
    elif view == "org":
        apply_rank_reveals(views.get("orgBuy") or [], seg) if mode == "buy" else \
            apply_rank_reveals(views.get("orgSell") or [], seg)
    elif view == "seat":
        apply_seat_reveals(views, seg)
    elif view == "trend":
        if mode == "trend":
            apply_trend_reveals(views.get("trend") or [], seg)
        elif mode == "reasons":
            apply_reason_reveals(views.get("reasons") or [], seg)


def ffmpeg_concat(segments: list[dict], out_path: Path, total_sec: float) -> None:
    inputs: list[str] = []
    for seg in segments:
        inputs += ["-i", str(seg["path"])]
    n = len(segments)
    parts = []
    for i, seg in enumerate(segments):
        start_ms = int(round(seg["voiceStart"] / FPS * 1000))
        parts.append(f"[{i}:a]aresample=44100,adelay={start_ms}|{start_ms}[a{i}]")
    parts.append("".join(f"[a{i}]" for i in range(n)) + f"amix=inputs={n}:normalize=0,apad[mix]")
    filt = ";".join(parts)
    cmd = [
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", filt,
        "-map", "[mix]",
        "-t", f"{total_sec:.3f}",
        "-c:a", "libmp3lame", "-b:a", "128k",
        str(out_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise RuntimeError(f"voiceover 拼接失败: {res.stderr[:400]}")


def to_cues(cues: list[dict]) -> list[dict]:
    return [
        {
            "text": c["text"],
            "raw": c.get("raw", c["text"]),
            "startFrame": int(c["start_frame"]),
            "endFrame": int(c["end_frame"]),
        }
        for c in cues
    ]


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)
    pub = public_dir(date)

    script = read_json(d / "script.json")
    audio = read_json(d / "audio_manifest.json")
    views = read_json(d / "views.json")

    segments = []
    voice_start = LEAD
    for idx, seg in enumerate(audio["segments"]):
        src = d / "audio" / seg["audio_file"]
        dst = pub / "audio" / seg["audio_file"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        frames = int(seg["audio_frames"])
        segments.append({
            "index": seg["index"],
            "kind": seg["kind"],
            "chapter": seg.get("chapter") or seg["title"],
            "title": seg["title"],
            "part": seg.get("part", ""),
            "narration": seg["narration"],
            "view": seg.get("view", "overview"),
            "focus": seg.get("focus", {"mode": "intro"}),
            "audioFile": seg["audio_file"],
            "audioSrc": f"data/{date}/audio/{seg['audio_file']}",
            "voiceStart": voice_start,
            "audioFrames": frames,
            "durationFrames": frames,
            "cues": to_cues(seg["cues"]),
        })
        voice_start += frames + (HOLD + XFADE + SETTLE if idx < len(audio["segments"]) - 1 else 0)

    # 按 view/focus 注入 reveal 时机
    for seg in segments:
        inject_reveals(views, seg)

    transitions = []
    for i in range(len(segments) - 1):
        from_seg = segments[i]
        hold_start = from_seg["voiceStart"] + from_seg["durationFrames"]
        transitions.append({
            "fromIndex": i,
            "toIndex": i + 1,
            "holdStart": hold_start,
            "scrollStart": hold_start + HOLD,
            "scrollEnd": hold_start + HOLD + XFADE,
            "settleEnd": hold_start + HOLD + XFADE + SETTLE,
            "nextStart": hold_start + HOLD + XFADE + SETTLE,
        })

    last_end = segments[-1]["voiceStart"] + segments[-1]["durationFrames"]
    total_frames = last_end + TAIL
    total_sec = total_frames / FPS

    props = {
        "date": date,
        "title": script.get("title") or f"{date} 龙虎榜复盘",
        "durationInFrames": total_frames,
        "fps": FPS,
        "width": 1920,
        "height": 1080,
        "scale": 1.2,
        "softwareTop": 104,
        "views": views,
        "segments": segments,
        "transitions": transitions,
        "lead": LEAD,
        "tail": TAIL,
    }
    write_json(pub / "video_props.json", props)

    # 整轨配音
    vo_segments = [{
        "path": pub / "audio" / seg["audioFile"],
        "voiceStart": seg["voiceStart"],
    } for seg in segments]
    voiceover = d / "audio" / "voiceover.mp3"
    if not voiceover.exists():
        ffmpeg_concat(vo_segments, voiceover, total_sec)
    print(f"[timeline] voiceover={voiceover} ({total_sec:.2f}s)")

    report = {
        "date": date,
        "fps": FPS,
        "lead": LEAD,
        "hold": HOLD,
        "xfade": XFADE,
        "settle": SETTLE,
        "tail": TAIL,
        "total_frames": total_frames,
        "duration_sec": round(total_sec, 3),
        "voiceover_sec": round(audio["voiceover_sec"], 3),
        "segments": [
            {
                "index": s["index"],
                "kind": s["kind"],
                "title": s["title"],
                "view": s["view"],
                "focus": s["focus"],
                "voiceStart": s["voiceStart"],
                "audioFrames": s["audioFrames"],
                "endFrame": s["voiceStart"] + s["durationFrames"],
                "duration_sec": round(s["audioFrames"] / FPS, 3),
            }
            for s in segments
        ],
        "transitions": transitions,
    }
    write_json(d / "timeline_report.json", report)
    print(f"[timeline] 完成：{len(segments)} 段，共 {total_frames} 帧（{total_sec:.2f}s）")
    for s in segments:
        print(f"   段{s['index']} [{s['title']}] view={s['view']} focus={s['focus']} "
              f"voice@{s['voiceStart']} 时长 {s['audioFrames'] / FPS:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
