# -*- coding: utf-8 -*-
"""合并脚本 + 音频 + 布局，生成 Remotion 视频 props 与时间轴报告（集合竞价版）。

产出：
  public/data/<date>/video_props.json   Remotion render/still 的 --props 输入
  public/data/<date>/audio/*.mp3        各段配音（供 staticFile）
  data/<date>/audio/voiceover.mp3       整段配音时间轴（含静音间隔）
  data/<date>/timeline_report.json      时间轴核对报告

滚动目标（各段在所属视图/表格的滚动容器坐标系内）：
  jingjia（文档系统→竞价分析）: scrollTop = anchorTop - 90, clamp [0, doc.maxScroll]
  jjlive（竞价封单）            : 按 table 各自 rowTop - 90, clamp [0, 该表格 maxScroll]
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
HOLD = 24        # 语音结束后的鼠标/滚轮提示（0.8s）
SCROLL = 48      # 缓动滚动时长（1.6s）
SETTLE = 6       # 到位后停顿（0.2s）
TAIL = 45        # 收尾后停留
ANCHOR_GAP = 90  # 锚点停在视口上方 90px


def ffmpeg_concat(segments: list[dict], out_path: Path, total_sec: float) -> None:
    """把各段配音按时间轴错开混入同一音轨（含静音间隔）。"""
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
    """字幕帧为段内相对帧；snake_case → 组件使用的 camelCase。"""
    return [
        {
            "text": c["text"],
            "raw": c.get("raw", c["text"]),
            "startFrame": int(c["start_frame"]),
            "endFrame": int(c["end_frame"]),
        }
        for c in cues
    ]


def clamp_target(top: float, max_scroll: float) -> int:
    return round(max(0.0, min(top - ANCHOR_GAP, max_scroll)), 2)


def compute_targets(segments: list[dict], layout: dict) -> list[float]:
    """按段计算滚动目标；同视图/同表格内强制单调（不回滚顶部、不向上滚动）。"""
    doc = layout["jingjia"]
    tables = layout["jjlive"]["tables"]
    targets: list[float] = []
    last_by_key: dict[str, float] = {}
    for seg in segments:
        if seg["view"] == "jingjia":
            line = seg.get("line")
            if line is None:
                key = "jingjia"
                cur = last_by_key.get(key, 0)
                targets.append(cur)
                continue
            top = doc["anchorTops"].get(str(line), 0)
            cur = clamp_target(top, doc["maxScroll"])
            cur = max(cur, last_by_key.get("jingjia", 0))
            last_by_key["jingjia"] = cur
            targets.append(cur)
        else:
            table = seg.get("table") or "daban"
            t = tables.get(table)
            if not t:
                targets.append(0)
                continue
            code = seg.get("rowCode")
            top = t["rowTops"].get(str(code), 0)
            cur = clamp_target(top, t["maxScroll"])
            key = f"jjlive:{table}"
            cur = max(cur, last_by_key.get(key, 0))
            last_by_key[key] = cur
            targets.append(cur)
    return targets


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
    meta = read_json(d / "meta.json")
    layout = read_json(d / "layout_report.json")
    jjlive = read_json(d / "jjlive.json")
    doc_html = (pub / "doc.html").read_text(encoding="utf-8")

    audio_segs = {s["index"]: s for s in audio["segments"]}
    segments = []
    voice_start = LEAD
    for idx in range(len(audio["segments"])):
        seg = audio["segments"][idx]
        # 源音频在 data/ 下，复制到 public/data 供 Remotion staticFile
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
            "line": seg.get("line"),
            "anchor": seg.get("anchor", ""),
            "view": seg.get("view", "jingjia"),
            "table": seg.get("table"),
            "rowCode": seg.get("rowCode"),
            "hlStart": seg.get("hlStart"),
            "hlEnd": seg.get("hlEnd"),
            "audioFile": seg["audio_file"],
            "audioSrc": f"data/{date}/audio/{seg['audio_file']}",
            "voiceStart": voice_start,
            "audioFrames": frames,
            "durationFrames": frames,
            "cues": to_cues(seg["cues"]),
        })
        voice_start += frames + (HOLD + SCROLL + SETTLE if idx < len(audio["segments"]) - 1 else 0)

    transitions = []
    for i in range(len(segments) - 1):
        from_seg = segments[i]
        to_seg = segments[i + 1]
        hold_start = from_seg["voiceStart"] + from_seg["durationFrames"]
        transitions.append({
            "fromIndex": i,
            "toIndex": i + 1,
            "holdStart": hold_start,
            "scrollStart": hold_start + HOLD,
            "scrollEnd": hold_start + HOLD + SCROLL,
            "settleEnd": hold_start + HOLD + SCROLL + SETTLE,
            "nextStart": hold_start + HOLD + SCROLL + SETTLE,
        })

    last_end = segments[-1]["voiceStart"] + segments[-1]["durationFrames"]
    total_frames = last_end + TAIL

    targets = compute_targets(segments, layout)

    props = {
        "date": date,
        "title": meta.get("title") or script.get("title") or "A股集合竞价复盘",
        "durationInFrames": total_frames,
        "fps": FPS,
        "width": 1920,
        "height": 1080,
        "scale": 1.2,
        "softwareTop": 104,
        "docHtml": doc_html,
        "jjlive": jjlive,
        "segments": segments,
        "transitions": transitions,
        "layout": {
            "targets": targets,
            "jingjia": {
                "clientHeight": layout["jingjia"]["clientHeight"],
                "scrollHeight": layout["jingjia"]["scrollHeight"],
                "maxScroll": layout["jingjia"]["maxScroll"],
                "anchorTops": layout["jingjia"]["anchorTops"],
                "tables": {},
            },
            "jjlive": {
                "clientHeight": 1,
                "scrollHeight": 1,
                "maxScroll": 0,
                "anchorTops": {},
                "tables": layout["jjlive"]["tables"],
            },
        },
        "lead": LEAD,
        "tail": TAIL,
    }
    write_json(pub / "video_props.json", props)

    # voiceover 整轨
    total_sec = total_frames / FPS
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
        "scroll": SCROLL,
        "settle": SETTLE,
        "tail": TAIL,
        "total_frames": total_frames,
        "duration_sec": round(total_sec, 3),
        "segments": [
            {
                "index": s["index"],
                "title": s["title"],
                "view": s["view"],
                "table": s["table"],
                "rowCode": s["rowCode"],
                "line": s["line"],
                "voiceStart": s["voiceStart"],
                "durationFrames": s["durationFrames"],
                "audio_sec": round(s["durationFrames"] / FPS, 3),
                "voiceEnd": s["voiceStart"] + s["durationFrames"],
                "target": targets[s["index"]],
            }
            for s in segments
        ],
        "transitions": transitions,
    }
    write_json(d / "timeline_report.json", report)

    print(f"[timeline] 总时长 {report['duration_sec']}s（{total_frames} 帧）")
    for s in report["segments"]:
        print(
            f"   段{s['index']} [{s['title']}] view={s['view']}"
            f"{'/' + s['table'] + ' #' + str(s['rowCode']) if s['view'] == 'jjlive' else ''}"
            f" 语音 {s['voiceStart']}..{s['voiceEnd']} ({s['audio_sec']}s) 滚动目标 {s['target']}"
        )
    print(f"[timeline] props -> {pub / 'video_props.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
