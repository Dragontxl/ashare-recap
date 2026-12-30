# -*- coding: utf-8 -*-
"""「总结与展望」：合并脚本 + 音频，生成 Remotion video_props.json 与时间轴报告。

无文档滚动，转场只做视图交叉淡入（sentiment/intraday/kline/outlook）。
揭示时机由解说词 cue 注入（解说到哪、对应数据在哪出现，已出现保留）。

产出：
  public/data/<date>/video_props.json
  public/data/<date>/audio/*.mp3（各段配音）
  data/<date>/audio/voiceover.mp3（整轨配音时间轴）
  data/<date>/timeline_report.json

用法: python scripts/build_timeline.py --date 20261225
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

from common import data_dir, normalize_date, public_dir, read_json, setup_stdio, write_json

FPS = 30
LEAD = 30
HOLD = 24
XFADE = 18
SETTLE = 6
TAIL = 45


def char_reveal(narration: str, cues: list[dict], trigger: str, audio_frames: int) -> float | None:
    """按解说词字符位置换算揭示进度（0-1），保证画面出现时间与解说一致。

    cue 由配音阶段按权重分配帧区间；累计各 cue 的字符数即可把
    「解说词中第 idx 个字符」映射到该段时间轴上的帧，再换算为进度。
    返回 None 表示未命中（调用方回退到等距槽位）。
    """
    text = re.sub(r"\s+", "", narration)
    trig = re.sub(r"\s+", "", trigger)
    idx = text.find(trig)
    if idx < 0:
        return None
    acc = 0
    for cue in cues:
        raw = re.sub(r"\s+", "", cue.get("raw", cue.get("text", "")))
        end = acc + len(raw)
        if idx < end:
            inner = (idx - acc) / max(1, len(raw))
            frame = cue["startFrame"] + inner * (cue["endFrame"] - cue["startFrame"])
            return max(0.0, min(0.99, frame / max(1, audio_frames)))
        acc = end
    return min(0.97, idx / max(1, len(text)))


def assign_char_reveals(narration: str, cues: list[dict], audio_frames: int,
                        order: list[tuple]) -> dict:
    result: dict = {}
    total = len(order)
    for pos, (key, trigger) in enumerate(order):
        t = char_reveal(narration, cues, trigger, audio_frames)
        if t is None:
            t = 0.06 + (0.92 - 0.06) * (pos / max(1, total))
        result[key] = t
    return result


def apply_sentiment_reveals(views: dict, seg: dict) -> None:
    sen = views.get("sentiment") or {}
    metrics = sen.get("metrics") or []
    narration = seg["narration"]
    order = [(f"m{i}", m.get("label", "")) for i, m in enumerate(metrics)]
    # 综合判断以该段 summary 开头几字为锚（出现于解说词该处，随说随现）
    summary = sen.get("summary") or ""
    anchor = re.sub(r"\s+", "", summary)[:6] or "分化出清"
    order.append(("summary", anchor))
    r = assign_char_reveals(narration, seg["cues"], seg["audioFrames"], order)
    for i, m in enumerate(metrics):
        m["reveal"] = round(r.get(f"m{i}", 0.4), 4)
    sen["summaryReveal"] = round(r.get("summary", 0.85), 4)
    sen["reveal"] = round(r.get("m0", 0.06), 4)


def apply_intraday_reveals(views: dict, seg: dict) -> None:
    idx = views.get("index") or {}
    narration = seg["narration"]
    chart_t = char_reveal(narration, seg["cues"], "上证指数", seg["audioFrames"])
    chart_t = 0.05 if chart_t is None else chart_t
    # 图表出现后右侧整面板一次淡入（不边讲边出）
    panel_t = chart_t + 0.06
    idx["intradayReveals"] = [round(chart_t, 4), round(panel_t, 4)]
    idx["reveal"] = round(chart_t, 4)


def apply_kline_reveals(views: dict, seg: dict) -> None:
    idx = views.get("index") or {}
    narration = seg["narration"]
    chart_t = char_reveal(narration, seg["cues"], "上证指数", seg["audioFrames"])
    chart_t = 0.05 if chart_t is None else chart_t
    # 图表出现后右侧整面板一次淡入（不边讲边出）
    panel_t = chart_t + 0.06
    idx["klineReveals"] = [round(chart_t, 4), round(panel_t, 4)]
    idx["reveal"] = round(chart_t, 4)


def apply_outlook_structure_reveals(views: dict, seg: dict) -> None:
    out = views.get("outlook") or {}
    narration = seg["narration"]
    order = [("structure", "后市资金结构"), ("short", "短线策略"), ("mid", "中线策略")]
    r = assign_char_reveals(narration, seg["cues"], seg["audioFrames"], order)
    out["structureReveal"] = round(r.get("structure", 0.06), 4)
    out["shortReveal"] = round(r.get("short", 0.25), 4)
    out["midReveal"] = round(r.get("mid", 0.55), 4)
    strategies = [s for s in (out.get("strategies") or []) if isinstance(s, dict)]
    if len(strategies) >= 1:
        strategies[0]["reveal"] = out["shortReveal"]
    if len(strategies) >= 2:
        strategies[1]["reveal"] = out["midReveal"]


def apply_outlook_risks_reveals(views: dict, seg: dict) -> None:
    out = views.get("outlook") or {}
    risks = [x for x in (out.get("risks") or []) if isinstance(x, dict)]
    narration = seg["narration"]
    order = []
    for i, x in enumerate(risks):
        order.append((f"r{i}", x.get("title", "")))
    order.append(("summary", "综合来看"))
    r = assign_char_reveals(narration, seg["cues"], seg["audioFrames"], order)
    for i, x in enumerate(risks):
        x["reveal"] = round(r.get(f"r{i}", 0.3 + i * 0.15), 4)
    out["riskSummaryReveal"] = round(r.get("summary", 0.85), 4)


def inject_reveals(views: dict, seg: dict) -> None:
    view = seg.get("view", "sentiment")
    mode = (seg.get("focus") or {}).get("mode", "")
    if view == "sentiment":
        apply_sentiment_reveals(views, seg)
    elif view == "intraday":
        apply_intraday_reveals(views, seg)
    elif view == "kline":
        apply_kline_reveals(views, seg)
    elif view == "outlook":
        if mode == "risks":
            apply_outlook_risks_reveals(views, seg)
        else:
            apply_outlook_structure_reveals(views, seg)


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
        "ffmpeg", "-y", *inputs,
        "-filter_complex", filt,
        "-map", "[mix]", "-t", f"{total_sec:.3f}",
        "-c:a", "libmp3lame", "-b:a", "128k", str(out_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise RuntimeError(f"voiceover 拼接失败: {res.stderr[:400]}")


def to_cues(cues: list[dict]) -> list[dict]:
    return [
        {"text": c["text"], "raw": c.get("raw", c["text"]),
         "startFrame": int(c["start_frame"]), "endFrame": int(c["end_frame"])}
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
    for seg in audio["segments"]:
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
            "view": seg.get("view", "sentiment"),
            "focus": seg.get("focus", {"mode": "intro"}),
            "audioFile": seg["audio_file"],
            "audioSrc": f"data/{date}/audio/{seg['audio_file']}",
            "voiceStart": voice_start,
            "audioFrames": frames,
            "durationFrames": frames,
            "cues": to_cues(seg["cues"]),
        })
        voice_start += frames + (HOLD + XFADE + SETTLE if seg["index"] < len(audio["segments"]) - 1 else 0)

    for seg in segments:
        inject_reveals(views, seg)

    transitions = []
    for i in range(len(segments) - 1):
        from_seg = segments[i]
        hold_start = from_seg["voiceStart"] + from_seg["durationFrames"]
        transitions.append({
            "fromIndex": i, "toIndex": i + 1,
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
        "title": script.get("title") or f"{date} 复盘总结与展望",
        "durationInFrames": total_frames,
        "fps": FPS, "width": 1920, "height": 1080,
        "scale": 1.2, "softwareTop": 104,
        "views": views, "segments": segments, "transitions": transitions,
        "lead": LEAD, "tail": TAIL,
    }
    write_json(pub / "video_props.json", props)

    vo_segments = [{"path": pub / "audio" / seg["audioFile"], "voiceStart": seg["voiceStart"]}
                   for seg in segments]
    voiceover = d / "audio" / "voiceover.mp3"
    if not voiceover.exists():
        ffmpeg_concat(vo_segments, voiceover, total_sec)
    print(f"[timeline] voiceover={voiceover} ({total_sec:.2f}s)")

    report = {
        "date": date, "fps": FPS, "lead": LEAD, "hold": HOLD, "xfade": XFADE,
        "settle": SETTLE, "tail": TAIL, "total_frames": total_frames,
        "duration_sec": round(total_sec, 3),
        "voiceover_sec": round(audio["voiceover_sec"], 3),
        "segments": [
            {"index": s["index"], "kind": s["kind"], "title": s["title"],
             "view": s["view"], "focus": s["focus"], "voiceStart": s["voiceStart"],
             "audioFrames": s["audioFrames"], "endFrame": s["voiceStart"] + s["durationFrames"],
             "duration_sec": round(s["audioFrames"] / FPS, 3)}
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
