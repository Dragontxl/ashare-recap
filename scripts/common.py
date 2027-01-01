# -*- coding: utf-8 -*-
"""combine 公共工具：路径、环境变量、日期、HTTP、Agnes LLM、JSON。"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
DATA_DIR = ROOT / "data"
PUBLIC_DATA_DIR = ROOT / "public" / "data"
OUT_DIR = ROOT / "out"
MODULES_DIR = ROOT / "modules"
META_DIR = ROOT / "meta"

CN_TZ = timezone(timedelta(hours=8))

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

MODULES = ["pqjy", "jhjj", "pmfp", "lhbfp", "zjzhw"]
MODULE_CN = {
    "pqjy": "盘前纪要复盘",
    "jhjj": "集合竞价复盘",
    "pmfp": "盘面复盘",
    "lhbfp": "龙虎榜复盘",
    "zjzhw": "总结展望",
}

# 模块内部常量（与各模块 build_timeline.py 保持一致，用于合并时间轴）
MODULE_TIMING = {
    "pqjy": {"lead": 30, "hold": 24, "xfade": 48, "settle": 6, "tail": 45},
    "jhjj": {"lead": 30, "hold": 24, "xfade": 48, "settle": 6, "tail": 45},
    "pmfp": {"lead": 30, "hold": 24, "xfade": 18, "settle": 6, "tail": 45},
    "lhbfp": {"lead": 30, "hold": 24, "xfade": 18, "settle": 6, "tail": 45},
    "zjzhw": {"lead": 30, "hold": 24, "xfade": 18, "settle": 6, "tail": 45},
}
FPS = 30
LEAD = 30

# 桥段/开场卡时间轴常量（帧）
CARD_LEAD = 24      # 卡片开始到语音开始
CARD_TAIL = 24      # 语音结束后停留
CARD_FADE = 12      # 卡片淡入/淡出帧数

# ---------------------------------------------------------------------------
# 语气词清洗（用户要求：全片去掉所有语气词）
# 含语气字但属专名/实词的词需保护，避免误伤「哈药股份」「酒吧」等。
# ---------------------------------------------------------------------------
TONE_WORDS = set("哈呢哦吧啊嘛哟咯耶哇呐咧嘞喽呀喔唉哎嗯唔呃呗啦诶")
TONE_PROTECT = (
    # 股票名/专名（含 A_stock_list 中的 哈* 股票）
    "哈药股份", "哈三联", "哈尔斯", "哈投股份", "哈森股份", "哈焊华通",
    "哈空调", "哈铁科技", "广哈通信", "哈尔滨", "哈工大", "哈啰",
    # 含语气字的普通词
    "酒吧", "网吧", "水吧", "茶吧", "吧台", "吧嗒", "呢绒", "呢子", "毛呢", "呢喃",
    "咯血", "咯吱", "咧嘴", "啦啦队", "哗啦", "哇啦",
)
_TONE_RE = re.compile("[" + "".join(sorted(TONE_WORDS)) + "]+")
_TONE_PROTECT_RE = re.compile("|".join(re.escape(w) for w in sorted(TONE_PROTECT, key=len, reverse=True)))
_TONE_PH_RE = re.compile(r"\x00(\d+)\x00")


def _tone_mask(text: str) -> tuple[str, list[str]]:
    saved: list[str] = []

    def _prot(m):
        saved.append(m.group(0))
        return f"\x00{len(saved) - 1}\x00"

    return _TONE_PROTECT_RE.sub(_prot, text), saved


def _tone_restore(text: str, saved: list[str]) -> str:
    return _TONE_PH_RE.sub(lambda m: saved[int(m.group(1))], text)


def strip_tone_words(text: str) -> str:
    """确定性删除语气词（嗯/啊/呢/哈/吧/哦/嘛/呀/啦…），并清理悬空/重复标点。"""
    if not isinstance(text, str) or not text:
        return text or ""
    masked, saved = _tone_mask(text)
    out = _TONE_RE.sub("", masked)
    if out == masked:
        return text
    # 清理删除后产生的悬空/重复标点
    out = re.sub(r"([，、；：])\1+", r"\1", out)
    out = re.sub(r"([。！？])\1+", r"\1", out)
    out = re.sub(r"[，、；：]+(?=[。；！？])", "", out)
    out = re.sub(r"(^|(?<=[。！？；：\n]))[，、；：]+", "", out)
    out = re.sub(r"[，、；：]+$", "", out)
    return _tone_restore(out, saved)


def find_tone_words(text: str) -> list[str]:
    """返回文本中出现的语气词字符（去重、按出现顺序；保护专名内的字不算）。"""
    if not isinstance(text, str) or not text:
        return []
    masked, _ = _tone_mask(text)
    hits: list[str] = []
    for ch in masked:
        if ch in TONE_WORDS and ch not in hits:
            hits.append(ch)
    return hits


def has_tone_words(text: str) -> bool:
    return bool(find_tone_words(text))


def setup_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except Exception:
            pass


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if path.exists():
        for raw in path.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            values[k] = v
    return values


_ENV: dict[str, str] = {}
for _p in (ROOT / ".env",):
    _ENV.update(_read_env_file(_p))
# 进程环境变量（CI Secrets）优先
for _k, _v in os.environ.items():
    if _k in _ENV or _k.startswith((
        "AGNES_", "TTS_", "DOC_", "STOCK_LIST_", "TARGET_", "RENDER_", "CHROME",
        "R2_", "CLOUDFLARE_", "GITHUB_", "WORKER_", "PLATFORM_", "VOICE_", "ARTICLE_",
    )):
        _ENV[_k] = _v
# 同时把 .env 中的键注入 os.environ，供子进程（vendored 模块脚本）继承
for _k, _v in _ENV.items():
    os.environ.setdefault(_k, _v)


def cfg(key: str, default: str = "") -> str:
    return _ENV.get(key, default)


def cfg_bool(key: str, default: bool = False) -> bool:
    v = _ENV.get(key)
    if v is None:
        return default
    return str(v).strip().lower() not in ("0", "false", "no", "off", "")


def normalize_date(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) != 8:
        raise ValueError(f"日期格式应为 YYYYMMDD 或 YYYY-MM-DD，收到: {value!r}")
    return digits


def date_dash(date: str) -> str:
    d = normalize_date(date)
    return f"{d[0:4]}-{d[4:6]}-{d[6:8]}"


def date_cn(date: str) -> str:
    d = normalize_date(date)
    return f"{int(d[4:6])}月{int(d[6:8])}日"


def date_title(date: str) -> str:
    return f"{date_cn(date)} A 股复盘"


def today_cn() -> str:
    return datetime.now(CN_TZ).strftime("%Y%m%d")


def now_iso() -> str:
    return datetime.now(CN_TZ).isoformat(timespec="seconds")


def data_dir(date: str) -> Path:
    d = DATA_DIR / normalize_date(date)
    d.mkdir(parents=True, exist_ok=True)
    return d


def public_dir(date: str) -> Path:
    d = PUBLIC_DATA_DIR / normalize_date(date)
    d.mkdir(parents=True, exist_ok=True)
    return d


def out_dir(date: str) -> Path:
    d = OUT_DIR / normalize_date(date)
    d.mkdir(parents=True, exist_ok=True)
    return d


def module_root(name: str) -> Path:
    return MODULES_DIR / name


def module_data_dir(name: str, date: str) -> Path:
    return module_root(name) / "data" / normalize_date(date)


def module_public_dir(name: str, date: str) -> Path:
    return module_root(name) / "public" / "data" / normalize_date(date)


def read_json(path: Path | str, default=None):
    p = Path(path)
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8-sig"))


def write_json(path: Path | str, obj) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path | str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def http_request(
    url: str,
    *,
    method: str = "GET",
    data: bytes | None = None,
    headers: dict | None = None,
    timeout: int = 60,
    retries: int = 3,
    retry_wait: float = 2.0,
) -> tuple[int, bytes, dict]:
    hdrs = {"User-Agent": BROWSER_UA, "Accept": "*/*"}
    if headers:
        hdrs.update(headers)
    last_err = None
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as e:
            body = e.read()
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                last_err = f"HTTP {e.code}: {body[:200]!r}"
                time.sleep(retry_wait * (attempt + 1))
                continue
            raise RuntimeError(f"HTTP {e.code} for {url}: {body[:300]!r}") from e
        except Exception as e:  # noqa: BLE001
            last_err = repr(e)
            if attempt < retries - 1:
                time.sleep(retry_wait * (attempt + 1))
                continue
            raise RuntimeError(f"request failed for {url}: {last_err}") from e
    raise RuntimeError(f"request failed for {url}: {last_err}")


# ---------------------------------------------------------------------------
# Agnes (OpenAI compatible)
# ---------------------------------------------------------------------------

def agnes_chat(
    messages: list[dict],
    *,
    model: str | None = None,
    max_tokens: int = 4000,
    temperature: float = 0.2,
    json_mode: bool = True,
    max_attempts: int | None = None,
    timeout: int = 150,
    verbose: bool = True,
) -> tuple[str, dict]:
    base = cfg("AGNES_BASE_URL", "https://api.agnes-ai.cn/v1").rstrip("/")
    url = base + "/chat/completions"
    keys = []
    primary = cfg("AGNES_API_KEY")
    if primary:
        keys.append(primary)
    backup = cfg("AGNES_BACKUP_API_KEY")
    if backup and backup not in keys:
        keys.append(backup)
    if not keys:
        raise RuntimeError("AGNES_API_KEY 未配置（请在 combine/.env 或环境变量中设置）")
    model = model or cfg("AGNES_MODEL", "agnes-3.0-flash")
    wait = float(cfg("AGNES_RETRY_WAIT", "20"))
    attempts = max_attempts or int(cfg("AGNES_MAX_ATTEMPTS", "7"))
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    last = ""
    for attempt in range(1, attempts + 1):
        # 多 key 时按尝试轮换，规避单 key 低 RPM（429）/认证失败
        key = keys[(attempt - 1) % len(keys)]
        if len(keys) > 1:
            ki = keys.index(key)
            tag = "主key" if ki == 0 else f"备key{ki}"
        else:
            tag = "主key"
        t0 = time.time()
        try:
            _, body, _ = http_request(
                url,
                method="POST",
                data=data,
                headers={
                    "Authorization": "Bearer " + key,
                    "Content-Type": "application/json",
                    "User-Agent": "Mozilla/5.0",
                },
                timeout=timeout,
                retries=1,
            )
            j = json.loads(body.decode("utf-8"))
            content = j["choices"][0]["message"]["content"]
            usage = j.get("usage") or {}
            if verbose:
                print(
                    f"  Agnes OK（第 {attempt} 次，{time.time() - t0:.2f}s，"
                    f"tokens: {usage.get('prompt_tokens')}+{usage.get('completion_tokens')}）",
                    flush=True,
                )
            return content, usage
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            last = msg
            is_429 = "429" in msg
            if verbose:
                print(f"  Agnes 第 {attempt}/{attempts} 次失败（{tag}）: {msg[:180]}", flush=True)
            if attempt >= attempts:
                break
            delay = wait if is_429 else min(wait, 6)
            delay += random.uniform(0, 2)
            time.sleep(delay)
    raise RuntimeError(f"Agnes 调用失败（已重试 {attempts} 次，{len(keys)} 个 key）: {last[:300]}")


def extract_json_object(text: str) -> dict:
    if text is None:
        raise ValueError("model output is empty")
    s = text.strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\s*", "", s)
        s = re.sub(r"\s*```\s*$", "", s)
    try:
        return json.loads(s)
    except Exception:
        pass
    start = s.find("{")
    end = s.rfind("}")
    if start >= 0 and end > start:
        return json.loads(s[start : end + 1])
    raise ValueError(f"无法从模型输出解析 JSON: {s[:200]!r}")


def run_cmd(args: list[str], cwd: Path, *, env: dict | None = None, check: bool = True) -> int:
    print(f"\n>>> ({cwd.name}) {' '.join(args)}", flush=True)
    full_env = os.environ.copy()
    if env:
        full_env.update(env)
    proc = subprocess.run(args, cwd=str(cwd), env=full_env)
    if check and proc.returncode != 0:
        raise RuntimeError(f"命令失败（rc={proc.returncode}）: {' '.join(args)}")
    return proc.returncode
