# -*- coding: utf-8 -*-
"""Synthesize narration audio with the OpenAI-compatible TTS HTTP API used by one_minute_recap.

Reference: F:/Programs/asharesource/one_minute_recap/{tts_api.go,audio.go,srt.go}
- POST {TTS_API_URL} JSON {"input","voice","speed","pitch","stream":false}
- Browser User-Agent is REQUIRED (otherwise Cloudflare returns 403 error code: 1010)
- Chinese JSON body must be UTF-8 encoded bytes
- Duration comes from ffprobe; subtitles are split from each narration by character weight
- Fallback: Windows SAPI (Microsoft Huihui Desktop) when HTTP TTS fails

Usage: python scripts/build_audio.py --date 20261225 [--force]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from common import (
    BROWSER_UA,
    cfg,
    data_dir,
    normalize_date,
    read_json,
    setup_stdio,
    write_json,
)

PUNCT = "，。；：、！？,.;:!?…—（）()“”\"'《》"
SENT_END = "。；！？;!?"
CLAUSE_BREAK = "，、：,:"


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def ffprobe_duration(path: Path) -> float:
    out = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if out.returncode != 0:
        raise RuntimeError(f"ffprobe 失败: {out.stderr[:200]}")
    return float(out.stdout.strip())


def tts_http(text: str, out_path: Path, *, voice: str, speed: float, pitch: float) -> bytes:
    url = cfg("TTS_API_URL", "http://ttv.yugongtxl.dpdns.org/v1/audio/speech")
    key = cfg("TTS_API_KEY", "123456")
    timeout = int(cfg("TTS_TIMEOUT", "90"))
    payload = {
        "input": text,
        "voice": voice,
        "speed": speed,
        "pitch": pitch,
        "stream": False,
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Authorization": "Bearer " + key,
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "*/*",
        "User-Agent": BROWSER_UA,
    }
    last = ""
    for attempt in range(1, 4):
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read()
                ctype = (resp.headers.get("content-type") or "").lower()
                status = resp.status
            ok_magic = body[:3] == b"ID3" or (len(body) > 1 and body[0] == 0xFF and (body[1] & 0xE0) == 0xE0)
            if status != 200 or not body or len(body) < 500 or "audio" not in ctype or not ok_magic:
                raise RuntimeError(
                    f"返回异常 status={status} ctype={ctype} bytes={len(body)} head={body[:40]!r}"
                )
            out_path.write_bytes(body)
            print(
                f"  [tts-http] OK {out_path.name} {len(body)}B {ctype} {time.time() - t0:.2f}s",
                flush=True,
            )
            return body
        except urllib.error.HTTPError as e:
            detail = e.read()[:200]
            last = f"HTTP {e.code}: {detail!r}"
            print(f"  [tts-http] 第 {attempt} 次失败: {last}", flush=True)
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
            print(f"  [tts-http] 第 {attempt} 次失败: {last[:200]}", flush=True)
        if attempt < 3:
            time.sleep(1.5 * attempt)
    raise RuntimeError(f"TTS HTTP 失败: {last}")


def tts_sapi(text: str, out_wav: Path, *, speed: float, tmp_dir: Path) -> None:
    """Offline Windows fallback: System.Speech Microsoft Huihui Desktop -> WAV."""
    txt_path = tmp_dir / (out_wav.stem + ".txt")
    ps1_path = tmp_dir / (out_wav.stem + ".ps1")
    txt_path.write_text(text, encoding="utf-8")
    rate = max(-10, min(10, int(round((speed - 1.0) * 10))))
    ps1 = f"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {{ $s.SelectVoice('Microsoft Huihui Desktop') }} catch {{}}
$s.Rate = {rate}
$s.SetOutputToWaveFile('{str(out_wav).replace("'", "''")}')
$s.Speak([IO.File]::ReadAllText('{str(txt_path).replace("'", "''")}', [Text.Encoding]::UTF8))
$s.Dispose()
"""
    ps1_path.write_text(ps1, encoding="utf-8-sig")
    res = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    if res.returncode != 0 or not out_wav.exists() or out_wav.stat().st_size < 1000:
        raise RuntimeError(f"SAPI 兜底失败: rc={res.returncode} {res.stderr[:300]}")
    print(f"  [tts-sapi] OK {out_wav.name} {out_wav.stat().st_size}B", flush=True)


# ---------------------------------------------------------------------------
# Subtitle cues: split narration into <= 26-char chunks, allocate time by weight
# ---------------------------------------------------------------------------

def split_into_cues(text: str, max_len: int = 26, min_len: int = 8) -> list[str]:
    text = re.sub(r"\s+", "", text).strip()
    if not text:
        return []
    # 1) split into sentences at strong punctuation (keep punctuation)
    sentences: list[str] = []
    buf = ""
    for ch in text:
        buf += ch
        if ch in SENT_END:
            sentences.append(buf)
            buf = ""
    if buf:
        sentences.append(buf)
    # 2) split long sentences by clause punctuation
    clauses: list[str] = []
    for sent in sentences:
        if len(sent) <= max_len:
            clauses.append(sent)
            continue
        cur = ""
        for ch in sent:
            cur += ch
            if ch in CLAUSE_BREAK and len(cur) >= 4:
                clauses.append(cur)
                cur = ""
        if cur:
            clauses.append(cur)
    # 3) hard-split remaining long clauses
    pieces: list[str] = []
    for cl in clauses:
        while len(cl) > max_len:
            cut = max_len
            # avoid cutting inside a decimal number like 3583.72
            while cut > 6 and cl[cut - 1].isdigit() and cl[cut].isdigit():
                cut -= 1
            # try to cut at a natural boundary
            window = cl[:cut]
            for sep in ["，", "、", "：", ",", " "]:
                idx = window.rfind(sep)
                if idx >= 6:
                    cut = idx + 1
                    break
            pieces.append(cl[:cut])
            cl = cl[cut:]
        if cl:
            pieces.append(cl)
    # 4) merge tiny adjacent pieces
    merged: list[str] = []
    for p in pieces:
        if merged and len(merged[-1]) < min_len and len(merged[-1]) + len(p) <= max_len:
            merged[-1] += p
        else:
            merged.append(p)
    return merged


def cue_weight(s: str) -> float:
    w = 0.0
    for ch in s:
        if ch in PUNCT:
            w += 0.35
        else:
            w += 1.0
    return max(w, 0.5)


def display_text(s: str) -> str:
    s = s.strip()
    s = re.sub(r"[，。；、：,;:]+$", "", s)
    return s


def allocate_cues(narration: str, duration_sec: float, fps: int) -> list[dict]:
    chunks = split_into_cues(narration)
    if not chunks:
        return []
    weights = [cue_weight(c) for c in chunks]
    total_w = sum(weights)
    total_frames = int(math.ceil(duration_sec * fps))
    cues = []
    acc_w = 0.0
    prev = 0
    for i, (c, w) in enumerate(zip(chunks, weights)):
        acc_w += w
        if i == len(chunks) - 1:
            end = total_frames
        else:
            end = int(round(total_frames * acc_w / total_w))
            end = max(end, prev + 1)
            end = min(end, total_frames - (len(chunks) - 1 - i))
        cues.append(
            {
                "text": display_text(c),
                "raw": c,
                "start_frame": prev,
                "end_frame": max(end, prev + 1),
                "weight": round(w, 2),
            }
        )
        prev = end
    return cues


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)
    out_dir = d / "audio"
    out_dir.mkdir(parents=True, exist_ok=True)
    script = read_json(d / "script.json")
    fps = 30
    voice = cfg("TTS_VOICE", "zh-CN-YunxiNeural")
    speed = float(cfg("TTS_SPEED", "1.3"))
    pitch = float(cfg("TTS_PITCH", "1.0"))
    allow_sapi = cfg("TTS_ALLOW_SAPI_FALLBACK", "1") not in ("0", "false", "False")

    segments: list[dict] = []
    # opening 可选：无开场段时直接从 sections 开始（指数复盘放第一）
    opening = script.get("opening") or {}
    if opening.get("text"):
        segments.append(
            {
                "index": 0,
                "kind": "opening",
                "chapter": opening.get("chapter", "盘面总览"),
                "part": opening.get("part", "盘面总览"),
                "title": opening.get("title", "盘面总览"),
                "narration": opening["text"],
                "line": opening.get("line"),
                "anchor": opening.get("anchor", ""),
                "hlStart": opening.get("hlStart"),
                "hlEnd": opening.get("hlEnd"),
                "view": opening.get("view", "timeaxis"),
                "focus": opening.get("focus", {"mode": "full"}),
            }
        )
    for i, sec in enumerate(script["sections"], start=len(segments)):
        segments.append(
            {
                "index": i,
                "kind": sec["kind"],
                "chapter": sec.get("chapter") or sec["title"],
                "part": sec.get("part", ""),
                "title": sec["title"],
                "narration": sec["narration"],
                "line": sec.get("line"),
                "anchor": sec.get("anchor", ""),
                "why_selected": sec.get("why_selected", ""),
                "mandatory_key": sec.get("mandatory_key"),
                "hlStart": sec.get("hlStart"),
                "hlEnd": sec.get("hlEnd"),
                "view": sec.get("view", "yidong"),
                "focus": sec.get("focus", {"mode": "all"}),
            }
        )
    closing_view = script.get("closingView", "timeaxis")
    closing_focus = script.get("closingFocus", {"mode": "close"})
    segments.append(
        {
            "index": len(segments),
            "kind": "closing",
            "chapter": "收尾",
            "part": "",
            "title": "收尾",
            "narration": script["closing"],
            "line": None,
            "anchor": "",
            "hlStart": None,
            "hlEnd": None,
            "view": closing_view,
            "focus": closing_focus,
        }
    )

    manifest_path = d / "audio_manifest.json"
    old_manifest = read_json(manifest_path) if manifest_path.exists() else {}
    old_segs = {s["index"]: s for s in old_manifest.get("segments", [])}
    manifest_segments: list[dict] = []
    # invalidate cache when voice/speed changes
    cfg_key = f"{voice}|{speed}|{pitch}"

    for seg in segments:
        idx = seg["index"]
        text = seg["narration"]
        th = text_hash(text)
        old = old_segs.get(idx)
        ext = "mp3"
        engine = "http"
        audio_path = out_dir / f"seg_{idx:02d}.mp3"
        reusable = (
            not args.force
            and old is not None
            and old.get("text_hash") == th
            and old.get("cfg_key") == cfg_key
            and (out_dir / old.get("audio_file", "")).exists()
        )
        if reusable:
            audio_path = out_dir / old["audio_file"]
            engine = old.get("engine", "http")
            ext = old.get("audio_format", "mp3")
            print(f"[audio] 段落{idx} 复用缓存 {audio_path.name} ({old['duration_sec']}s, {engine})", flush=True)
            duration = float(old["duration_sec"])
        else:
            print(f"[audio] 段落{idx} [{seg['kind']}] {seg['title']} {len(text)}字 → TTS(voice={voice}, speed={speed})", flush=True)
            try:
                tts_http(text, audio_path, voice=voice, speed=speed, pitch=pitch)
                engine = "http"
                ext = "mp3"
            except Exception as e:  # noqa: BLE001
                if not allow_sapi:
                    raise
                print(f"[audio] HTTP TTS 失败（{e}），改用本机离线语音兜底", flush=True)
                audio_path = out_dir / f"seg_{idx:02d}.wav"
                tts_sapi(text, audio_path, speed=speed, tmp_dir=out_dir)
                engine = "sapi"
                ext = "wav"
            duration = ffprobe_duration(audio_path)
            print(f"[audio] 段落{idx} 时长 {duration:.3f}s ({engine})", flush=True)

        dur_sec = round(float(duration), 3)
        audio_frames = int(math.ceil(dur_sec * fps))
        cues = allocate_cues(text, dur_sec, fps)
        manifest_segments.append(
            {
                **seg,
                "text_hash": th,
                "cfg_key": cfg_key,
                "engine": engine,
                "audio_file": audio_path.name,
                "audio_format": ext,
                "audio_rel": f"data/{date}/audio/{audio_path.name}",
                "duration_sec": dur_sec,
                "audio_frames": audio_frames,
                "cues": cues,
            }
        )

    total = sum(s["duration_sec"] for s in manifest_segments)
    manifest = {
        "date": date,
        "fps": fps,
        "voice": voice,
        "speed": speed,
        "pitch": pitch,
        "voiceover_sec": round(total, 3),
        "segments": manifest_segments,
    }
    write_json(manifest_path, manifest)
    print(f"[audio] 完成：{len(manifest_segments)} 段，纯语音合计 {total:.2f}s；manifest={manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
