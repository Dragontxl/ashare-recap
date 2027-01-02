# -*- coding: utf-8 -*-
"""统一 TTS：五模块 narration + 开场卡，生成全局音频清单。

用法:
    python scripts/build_audio.py --date 20261225 [--force]

流程:
    1. 各模块：读 audio_manifest.json（缺失时按 script.json 构造 segment spec）；
       逐段按 text_hash+cfg_key 复用/重生成 TTS（http 主 + SAPI 兜底）；
       回写模块 audio_manifest（更新 text_hash/duration/cues）。
    2. 开场卡：读 combined/cards.json，生成卡片 TTS（所有章节过渡页已去掉，仅 card_00）。
    3. 汇总 combined/audio_manifest.json：全局顺序
       [card_00, pqjy..., jhjj..., pmfp..., lhbfp..., zjzhw...]。
       音频统一落盘 public/data/<date>/audio/<module>_<idx>.mp3 / card_XX.mp3。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from common import (
    BROWSER_UA,
    MODULES,
    cfg,
    data_dir,
    module_data_dir,
    module_public_dir,
    normalize_date,
    now_iso,
    public_dir,
    read_json,
    setup_stdio,
    write_json,
)

PUNCT = "，。；：、！？,.;:!?…—（）()“”\"'《》"
SENT_END = "。；！？;!?"
CLAUSE_BREAK = "，、：,:"
FPS = 30


def text_hash(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]


def ffprobe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if out.returncode != 0:
        raise RuntimeError(f"ffprobe 失败: {out.stderr[:200]}")
    return float(out.stdout.strip())


def tts_http(text: str, out_path: Path, *, voice: str, speed: float, pitch: float) -> bytes:
    url = cfg("TTS_API_URL", "http://ttv.yugongtxl.dpdns.org/v1/audio/speech")
    key = cfg("TTS_API_KEY", "123456")
    timeout = int(cfg("TTS_TIMEOUT", "90"))
    payload = {"input": text, "voice": voice, "speed": speed, "pitch": pitch, "stream": False}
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
                raise RuntimeError(f"返回异常 status={status} ctype={ctype} bytes={len(body)} head={body[:40]!r}")
            out_path.write_bytes(body)
            print(f"  [tts-http] OK {out_path.name} {len(body)}B {time.time() - t0:.2f}s", flush=True)
            return body
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}: {e.read()[:200]!r}"
            print(f"  [tts-http] 第 {attempt} 次失败: {last}", flush=True)
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
            print(f"  [tts-http] 第 {attempt} 次失败: {last[:200]}", flush=True)
        if attempt < 3:
            time.sleep(1.5 * attempt)
    raise RuntimeError(f"TTS HTTP 失败: {last}")


def tts_sapi(text: str, out_wav: Path, *, speed: float, tmp_dir: Path) -> None:
    txt = tmp_dir / (out_wav.stem + ".txt")
    ps1 = tmp_dir / (out_wav.stem + ".ps1")
    txt.write_text(text, encoding="utf-8")
    rate = max(-10, min(10, int(round((speed - 1.0) * 10))))
    script = f"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {{ $s.SelectVoice('Microsoft Huihui Desktop') }} catch {{}}
$s.Rate = {rate}
$s.SetOutputToWaveFile('{str(out_wav).replace("'", "''")}')
$s.Speak([IO.File]::ReadAllText('{str(txt).replace("'", "''")}', [Text.Encoding]::UTF8))
$s.Dispose()
"""
    ps1.write_text(script, encoding="utf-8-sig")
    res = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    if res.returncode != 0 or not out_wav.exists() or out_wav.stat().st_size < 1000:
        raise RuntimeError(f"SAPI 兜底失败: rc={res.returncode} {res.stderr[:300]}")
    print(f"  [tts-sapi] OK {out_wav.name} {out_wav.stat().st_size}B", flush=True)


def split_into_cues(text: str, max_len: int = 26, min_len: int = 8) -> list[str]:
    text = re.sub(r"\s+", "", text).strip()
    if not text:
        return []
    sentences: list[str] = []
    buf = ""
    for ch in text:
        buf += ch
        if ch in SENT_END:
            sentences.append(buf)
            buf = ""
    if buf:
        sentences.append(buf)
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
    pieces: list[str] = []
    for cl in clauses:
        while len(cl) > max_len:
            cut = max_len
            while cut > 6 and cl[cut - 1].isdigit() and cl[cut].isdigit():
                cut -= 1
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
        w += 0.35 if ch in PUNCT else 1.0
    return max(w, 0.5)


def display_text(s: str) -> str:
    s = s.strip()
    return re.sub(r"[，。；、：,;:]+$", "", s)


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
        cues.append({"text": display_text(c), "raw": c,
                     "start_frame": prev, "end_frame": max(end, prev + 1), "weight": round(w, 2)})
        prev = end
    return cues


def ensure_tts(text: str, audio_path: Path, *, voice: str, speed: float, pitch: float,
               allow_sapi: bool, tmp_dir: Path) -> tuple[str, float, str]:
    """返回 (engine, duration_sec, audio_ext)。"""
    try:
        tts_http(text, audio_path, voice=voice, speed=speed, pitch=pitch)
        return "http", ffprobe_duration(audio_path), "mp3"
    except Exception as e:  # noqa: BLE001
        if not allow_sapi:
            raise
        print(f"  [audio] HTTP TTS 失败（{e}），改用本机离线语音兜底", flush=True)
        wav = audio_path.with_suffix(".wav")
        tts_sapi(text, wav, speed=speed, tmp_dir=tmp_dir)
        return "sapi", ffprobe_duration(wav), "wav"


# ---------------------------------------------------------------------------
# 模块 segment spec 构造（manifest 缺失时按 script.json）
# ---------------------------------------------------------------------------

def _build_segments_from_script(script: dict) -> list[dict]:
    """按 script.json 组装模块段落（顺序：opening → jjlive → sections → closing）。

    必须保留 view/table/rowCode 等视图字段，并纳入 script["jjlive"] 佐证段
    （jhjj 的竞价涨停/竞价跌停段），否则模块 build_timeline 取不到 table/rowCode。
    """
    segs = []
    opening = script.get("opening")
    if isinstance(opening, dict) and opening.get("text"):
        segs.append({"index": 0, "kind": "opening", "chapter": opening.get("chapter", "盘面总览"),
                     "part": opening.get("part", ""), "title": opening.get("title", "盘面总览"),
                     "narration": opening["text"], "line": opening.get("line"),
                     "anchor": opening.get("anchor", ""), "hlStart": opening.get("hlStart"),
                     "hlEnd": opening.get("hlEnd"), "view": opening.get("view", "timeaxis"),
                     "table": opening.get("table"), "rowCode": opening.get("rowCode"),
                     "focus": opening.get("focus", {"mode": "full"})})
    # 模块自带的分支段（如 jhjj 的竞价涨停/竞价跌停 jjlive 佐证段）紧跟 opening
    for j in script.get("jjlive") or []:
        if not isinstance(j, dict):
            continue
        segs.append({"index": len(segs), "kind": j.get("kind", "jjlive"),
                     "chapter": j.get("chapter") or j.get("title", ""), "part": j.get("part", ""),
                     "title": j.get("title", ""), "narration": j.get("narration", ""),
                     "line": j.get("line"), "anchor": j.get("anchor", ""),
                     "why_selected": j.get("why_selected", ""), "hlStart": j.get("hlStart"),
                     "hlEnd": j.get("hlEnd"), "view": j.get("view", "jjlive"),
                     "table": j.get("table"), "rowCode": j.get("rowCode")})
    for i, sec in enumerate(script.get("sections") or []):
        if not isinstance(sec, dict):
            continue
        segs.append({"index": len(segs), "kind": sec.get("kind", "sec"),
                     "chapter": sec.get("chapter") or sec.get("title", ""), "part": sec.get("part", ""),
                     "title": sec.get("title", str(i)), "narration": sec.get("narration", ""),
                     "line": sec.get("line"), "anchor": sec.get("anchor", ""),
                     "why_selected": sec.get("why_selected", ""), "hlStart": sec.get("hlStart"),
                     "hlEnd": sec.get("hlEnd"), "view": sec.get("view", "yidong"),
                     "table": sec.get("table"), "rowCode": sec.get("rowCode"),
                     "focus": sec.get("focus", {"mode": "all"})})
    closing = script.get("closing")
    cv = script.get("closingView", "timeaxis")
    cf = script.get("closingFocus", {"mode": "close"})
    ctext = ""
    if isinstance(closing, str):
        ctext = closing.strip()
    elif isinstance(closing, dict):
        ctext = (closing.get("text") or closing.get("narration") or "").strip()
    if ctext:
        segs.append({"index": len(segs), "kind": "closing", "chapter": "收尾", "part": "",
                     "title": "收尾", "narration": ctext, "line": None, "anchor": "",
                     "hlStart": None, "hlEnd": None, "view": cv, "focus": cf})
    return segs


def _module_segments(module: str, date: str) -> tuple[list[dict], dict]:
    mp = module_data_dir(module, date) / "audio_manifest.json"
    manifest = read_json(mp) if mp.exists() else None
    if manifest and manifest.get("segments"):
        return manifest["segments"], manifest
    # 首次构建（全新 checkout 无模块 manifest）：从 script.json 生成 segments，
    # 并返回带 segments 的非空 manifest，使 process_module 能回写 audio_manifest.json。
    # 否则 process_module 的 `if manifest:` 因空 dict 为 falsy 而跳过写入，
    # 后续 timeline 阶段各模块 build_timeline.py 读取 audio_manifest.json 会 FileNotFoundError。
    script = read_json(module_data_dir(module, date) / "script.json")
    segs = _build_segments_from_script(script or {})
    return segs, {"segments": segs}


def process_module(module: str, date: str, *, voice: str, speed: float, pitch: float,
                   allow_sapi: bool, force: bool, cfg_key: str) -> list[dict]:
    """处理一个模块：确保音频存在，返回全局段（含 audioSrc 指向 public）。"""
    segs, manifest = _module_segments(module, date)
    m_audio_dir = module_data_dir(module, date) / "audio"
    m_audio_dir.mkdir(parents=True, exist_ok=True)
    pub_audio = public_dir(date) / "audio"
    pub_audio.mkdir(parents=True, exist_ok=True)

    out = []
    for seg in segs:
        idx = seg.get("index", 0)
        text = seg.get("narration", "")
        th = text_hash(text)
        old = seg
        ext = "mp3"
        engine = "http"
        local_path = m_audio_dir / f"seg_{idx:02d}.mp3"
        reusable = (
            not force
            and old.get("text_hash") == th
            and old.get("cfg_key") == cfg_key
            and (m_audio_dir / old.get("audio_file", "")).exists()
        )
        if reusable:
            local_path = m_audio_dir / old["audio_file"]
            engine = old.get("engine", "http")
            ext = old.get("audio_format", "mp3")
            duration = float(old.get("duration_sec", 0))
        else:
            print(f"[audio] {module} 段落{idx} [{seg.get('kind')}] {seg.get('title')} {len(text)}字 → TTS", flush=True)
            engine, duration, ext = ensure_tts(text, local_path, voice=voice, speed=speed,
                                               pitch=pitch, allow_sapi=allow_sapi, tmp_dir=m_audio_dir)
            if engine == "sapi":
                local_path = local_path.with_suffix(".wav")
        dur_sec = round(float(duration), 3)
        audio_frames = int(math.ceil(dur_sec * FPS))
        cues = allocate_cues(text, dur_sec, FPS)
        # 复制到 public，统一命名
        pub_name = f"{module}_{idx:02d}.{ext}"
        pub_path = pub_audio / pub_name
        src_path = local_path
        if src_path.exists() and (not pub_path.exists() or src_path.stat().st_mtime > pub_path.stat().st_mtime):
            shutil.copy2(src_path, pub_path)
        seg = dict(seg)
        seg.update({
            "module": module, "localIndex": idx,
            "text_hash": th, "cfg_key": cfg_key, "engine": engine,
            "audio_format": ext, "duration_sec": dur_sec, "audio_frames": audio_frames,
            "audioSrc": f"data/{date}/audio/{pub_name}",
            "audio_file": local_path.name, "cues": cues,
        })
        out.append(seg)
        seg.pop("index", None)  # 全局 index 由汇总统一编号

    # 回写模块 manifest（供模块自身复用）
    if manifest:
        manifest["date"] = date
        manifest["fps"] = FPS
        manifest["voice"] = voice
        manifest["speed"] = speed
        manifest["pitch"] = pitch
        manifest["voiceover_sec"] = round(sum(s.get("duration_sec", 0) for s in out), 3)
        for i, seg in enumerate(out):
            if i >= len(manifest["segments"]):
                break
            manifest["segments"][i].update({
                "narration": seg["narration"], "text_hash": seg["text_hash"],
                "cfg_key": seg["cfg_key"], "engine": seg["engine"],
                "audio_file": seg["audio_file"], "audio_format": seg["audio_format"],
                "audio_rel": f"data/{date}/audio/{seg['audio_file']}",
                "duration_sec": seg["duration_sec"], "audio_frames": seg["audio_frames"],
                "cues": seg["cues"],
            })
        write_json(module_data_dir(module, date) / "audio_manifest.json", manifest)
    return out


def process_card_one(date: str, card: dict, *, voice: str, speed: float, pitch: float,
                     allow_sapi: bool, force: bool, cfg_key: str,
                     old_text_hash: str | None = None) -> dict:
    ck = card["cardKey"]
    text = card.get("narration", "")
    th = text_hash(text)
    card_dir = data_dir(date) / "combined" / "audio"
    card_dir.mkdir(parents=True, exist_ok=True)
    local_path = card_dir / f"{ck}.mp3"
    # 卡片复用需同时校验文本 hash（解说词被编辑后必须重新 TTS）
    if (not force and local_path.exists() and local_path.stat().st_size > 500
            and old_text_hash == th):
        engine, duration, ext = "http", ffprobe_duration(local_path), "mp3"
    else:
        print(f"[audio] card {ck} {len(text)}字 → TTS", flush=True)
        engine, duration, ext = ensure_tts(text, local_path, voice=voice, speed=speed,
                                           pitch=pitch, allow_sapi=allow_sapi, tmp_dir=card_dir)
    dur_sec = round(float(duration), 3)
    audio_frames = int(math.ceil(dur_sec * FPS))
    cues = allocate_cues(text, dur_sec, FPS)
    pub_audio = public_dir(date) / "audio"
    pub_audio.mkdir(parents=True, exist_ok=True)
    pub_name = f"{ck}.mp3"
    pub_path = pub_audio / pub_name
    src_path = local_path if local_path.exists() else local_path.with_suffix(".wav")
    if src_path.exists() and (not pub_path.exists() or src_path.stat().st_mtime > pub_path.stat().st_mtime):
        shutil.copy2(src_path, pub_path)
    return {**card, "module": "card", "localIndex": None,
            "text_hash": th, "cfg_key": cfg_key, "engine": engine,
            "audio_format": "mp3", "duration_sec": dur_sec, "audio_frames": audio_frames,
            "audioSrc": f"data/{date}/audio/{pub_name}", "cues": cues}


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)
    voice = cfg("TTS_VOICE", "zh-CN-YunjianNeural")
    speed = float(cfg("TTS_SPEED", "1.0"))
    pitch = float(cfg("TTS_PITCH", "1.0"))
    allow_sapi = cfg("TTS_ALLOW_SAPI_FALLBACK", "1") not in ("0", "false", "False")
    cfg_key = f"{voice}|{speed}|{pitch}"

    global_segments: list[dict] = []
    # 所有章节过渡页（card_01..card_04）已去掉，仅保留 card_00 开场卡。
    MODULE_CARDS: dict[str, str] = {}
    order = [("card", "card_00")]
    for m in ("pqjy", "jhjj", "pmfp", "lhbfp", "zjzhw"):
        order.append(("module", m))
        bridge = MODULE_CARDS.get(m)
        if bridge:
            order.append(("card", bridge))
    cards = (read_json(data_dir(date) / "combined" / "cards.json") or {}).get("cards", [])
    card_by_key = {c["cardKey"]: c for c in cards}
    old_combined = read_json(data_dir(date) / "combined" / "audio_manifest.json") or {}
    old_card_hash = {
        s.get("cardKey"): s.get("text_hash")
        for s in (old_combined.get("segments") or [])
        if s.get("module") == "card" and s.get("cardKey")
    }

    for kind, payload in order:
        if kind == "card":
            if payload in card_by_key:
                global_segments.append(process_card_one(date, card_by_key[payload], voice=voice, speed=speed,
                                                        pitch=pitch, allow_sapi=allow_sapi,
                                                        force=args.force, cfg_key=cfg_key,
                                                        old_text_hash=old_card_hash.get(payload)))
        else:
            global_segments.extend(process_module(payload, date, voice=voice, speed=speed,
                                                  pitch=pitch, allow_sapi=allow_sapi,
                                                  force=args.force, cfg_key=cfg_key))

    # 统一编号 + 章节/标题
    for i, seg in enumerate(global_segments):
        seg["index"] = i
    total = sum(s["duration_sec"] for s in global_segments)
    manifest = {
        "date": date, "generatedAt": now_iso(), "fps": FPS,
        "voice": voice, "speed": speed, "pitch": pitch,
        "voiceover_sec": round(total, 3), "segments": global_segments,
    }
    write_json(data_dir(date) / "combined" / "audio_manifest.json", manifest)
    n_cards = sum(1 for s in global_segments if s.get("module") == "card")
    print(f"[audio] 完成：{len(global_segments)} 段（含 {n_cards} 卡），纯语音合计 {total:.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
