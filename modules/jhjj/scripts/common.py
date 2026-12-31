# -*- coding: utf-8 -*-
"""Shared helpers: config, HTTP, docx parsing, panqian HTML rendering, stock linking."""
from __future__ import annotations

import hashlib
import html as html_lib
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
PUBLIC_DATA_DIR = ROOT / "public" / "data"
OUT_DIR = ROOT / "out"

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def setup_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except Exception:
            pass


def load_env() -> dict:
    env_path = ROOT / ".env"
    values: dict[str, str] = {}
    if env_path.exists():
        for raw in env_path.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            values[k] = v
    for k, v in os.environ.items():
        if k in values or k.startswith(
            ("AGNES_", "TTS_", "DOC_", "STOCK_LIST_", "TARGET_", "RENDER_")
        ):
            values[k] = v
    return values


_ENV = load_env()


def cfg(key: str, default: str = "") -> str:
    return _ENV.get(key, default)


def normalize_date(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) != 8:
        raise ValueError(f"日期格式应为 YYYYMMDD 或 YYYY-MM-DD，收到: {value!r}")
    return digits


def date_dash(date: str) -> str:
    d = normalize_date(date)
    return f"{d[0:4]}-{d[4:6]}-{d[6:8]}"


def data_dir(date: str) -> Path:
    d = DATA_DIR / normalize_date(date)
    d.mkdir(parents=True, exist_ok=True)
    return d


def public_dir(date: str) -> Path:
    d = PUBLIC_DATA_DIR / normalize_date(date)
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_json(path: Path | str, obj) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_json(path: Path | str):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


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
    max_tokens: int = 3000,
    temperature: float = 0.2,
    json_mode: bool = True,
    max_attempts: int | None = None,
    verbose: bool = True,
) -> tuple[str, dict]:
    """Call Agnes chat completions with 429 backoff. Returns (content, usage)."""
    base = cfg("AGNES_BASE_URL", "https://api.agnes-ai.cn/v1").rstrip("/")
    url = base + "/chat/completions"
    keys = []
    _primary = cfg("AGNES_API_KEY")
    if _primary:
        keys.append(_primary)
    _backup = cfg("AGNES_BACKUP_API_KEY")
    if _backup and _backup not in keys:
        keys.append(_backup)
    if not keys:
        raise RuntimeError("AGNES_API_KEY 未配置，请在项目根目录 .env 中设置")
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
                timeout=150,
                retries=1,
            )
            j = json.loads(body.decode("utf-8"))
            content = j["choices"][0]["message"]["content"]
            usage = j.get("usage") or {}
            if verbose:
                print(
                    f"  Agnes 调用成功（第 {attempt} 次尝试，{time.time() - t0:.2f}s，"
                    f"tokens: {usage.get('prompt_tokens')}+{usage.get('completion_tokens')}）",
                    flush=True,
                )
            return content, usage
        except RuntimeError as e:
            msg = str(e)
            last = msg
            is_429 = "HTTP 429" in msg
            if verbose:
                print(f"  Agnes 第 {attempt}/{attempts} 次失败（{tag}）: {msg[:180]}", flush=True)
            if attempt >= attempts:
                break
            delay = wait if is_429 else min(wait, 6)
            # 轻微抖动，避免撞在同一秒
            delay += random.uniform(0, 2)
            if verbose:
                print(f"  {delay:.1f}s 后重试…", flush=True)
            time.sleep(delay)
    raise RuntimeError(f"Agnes 调用失败（已重试 {attempts} 次，{len(keys)} 个 key）: {last[:300]}")


def extract_json_object(text: str) -> dict:
    """Parse a JSON object from model output, tolerating code fences / extra prose."""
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
        candidate = s[start : end + 1]
        return json.loads(candidate)
    raise ValueError(f"无法从模型输出解析 JSON: {s[:200]!r}")


# ---------------------------------------------------------------------------
# DOCX parsing
# ---------------------------------------------------------------------------

def parse_docx_text(path: Path | str) -> list[str]:
    """Return non-empty paragraph texts from a .docx file (python-docx or raw XML)."""
    p = Path(path)
    try:
        import docx  # type: ignore

        doc = docx.Document(str(p))
        paras = [para.text.strip() for para in doc.paragraphs]
        paras = [t for t in paras if t]
        if paras:
            return paras
    except Exception:
        pass
    with zipfile.ZipFile(p) as z:
        xml = z.read("word/document.xml").decode("utf-8", "ignore")
    # Split paragraphs, then extract text runs.
    paras = []
    for pm in re.finditer(r"<w:p[ >][\s\S]*?</w:p>", xml):
        block = pm.group(0)
        texts = re.findall(r"<w:t[^>]*>([^<]*)</w:t>", block)
        t = html_lib.unescape("".join(texts)).strip()
        if t:
            paras.append(t)
    return paras


# ---------------------------------------------------------------------------
# Stock linking (port of backend/doc-viewer/stock_match.go)
# ---------------------------------------------------------------------------

_SPACE_CHARS = {" ", "\t", "\u00a0", "\u3000"}


def _fold_char(ch: str) -> str:
    o = ord(ch)
    if 0xFF01 <= o <= 0xFF5E:
        return chr(o - 0xFEE0)
    if o == 0x3000:
        return " "
    return ch


def fold_stock_name(s: str) -> str:
    out = []
    for ch in s:
        ch = _fold_char(ch)
        if ch in _SPACE_CHARS:
            continue
        out.append(ch)
    return "".join(out)


class StockLinker:
    def __init__(self, csv_path: Path | str | None = None):
        self.buckets: dict[str, list[tuple[str, str, str]]] = {}
        self.count = 0
        if csv_path and Path(csv_path).exists():
            self.load(csv_path)

    def load(self, csv_path: Path | str) -> None:
        text = Path(csv_path).read_text(encoding="utf-8-sig", errors="ignore")
        lines = text.splitlines()
        buckets: dict[str, list[tuple[str, str, str]]] = {}
        for line in lines[1:]:
            line = line.strip()
            if not line or "," not in line:
                continue
            code, name = line.split(",", 1)
            code = code.strip().strip('"')
            name = name.strip().strip('"').strip()
            if not code or not name:
                continue
            digits = re.sub(r"\D", "", code)
            code = digits.zfill(6) if len(digits) < 6 else digits[:6]
            norm = fold_stock_name(name)
            if len(norm) < 2:
                continue
            buckets.setdefault(norm[0], []).append((name, code, norm))
        for k in buckets:
            buckets[k].sort(key=lambda e: len(e[2]), reverse=True)
        self.buckets = buckets
        self.count = sum(len(v) for v in buckets.values())

    def link_text(self, raw: str) -> str:
        """Greedy-longest stock-name matching on a plain text line.

        Mirrors buildStockBuckets + processStockRun: whitespace is ignored while
        matching (a stock name may span spaces in the document) and the displayed
        slice keeps the document's original characters.
        """
        if not self.buckets or not raw:
            return html_lib.escape(raw, quote=False)
        chars: list[str] = []
        orig_idx: list[int] = []
        for idx, ch in enumerate(raw):
            f = _fold_char(ch)
            if f in _SPACE_CHARS:
                continue
            chars.append(f)
            orig_idx.append(idx)
        n = len(chars)
        spans: list[tuple[int, int, str, str]] = []  # start_orig, end_orig, name, code
        i = 0
        while i < n:
            cands = self.buckets.get(chars[i])
            hit = None
            if cands:
                for name, code, norm in cands:
                    L = len(norm)
                    if i + L > n:
                        continue
                    if "".join(chars[i : i + L]) == norm:
                        hit = (name, code, norm)
                        break
            if hit is None:
                i += 1
                continue
            name, code, norm = hit
            L = len(norm)
            start = orig_idx[i]
            end = orig_idx[i + L - 1] + 1
            spans.append((start, end, name, code))
            i += L
        if not spans:
            return html_lib.escape(raw, quote=False)
        out: list[str] = []
        pos = 0
        for start, end, name, code in spans:
            if start > pos:
                out.append(html_lib.escape(raw[pos:start], quote=False))
            display = raw[start:end]
            out.append(
                '<span class="stock-link-wrapper">'
                f'<span class="stock-link" data-code="{html_lib.escape(code, quote=True)}" '
                f'data-stock-name="{html_lib.escape(name, quote=True)}">'
                f"{html_lib.escape(display, quote=False)}</span>"
                f'<span class="stock-csv-triangle" data-stock-name="{html_lib.escape(name, quote=True)}">▼</span>'
                "</span>"
            )
            pos = end
        if pos < len(raw):
            out.append(html_lib.escape(raw[pos:], quote=False))
        return "".join(out)


def _escape_html_text(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_panqian_html(
    text: str, linker: StockLinker | None = None
) -> tuple[str, list[dict]]:
    """Reproduce backend convertTxtToHTML + InjectStockCodes.

    Returns (html, blocks) where each block records source line number (1-based),
    tag type and plain text. `data-line` attributes (no visual effect) are added
    to each block for scroll anchoring/measurement.
    """
    if text.startswith("\ufeff"):
        text = text[1:]
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = ["<div class='panqian-content'>"]
    blocks: list[dict] = []
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("【"):
            out.append(
                f"<h3 data-line=\"{idx}\" style='color: #c2410c; margin: 16px 0 8px 0;'>"
                f"{_escape_html_text(line)}</h3>"
            )
            blocks.append({"line": idx, "tag": "h3", "text": line})
        elif stripped == "":
            out.append(f"<br data-line=\"{idx}\">")
            blocks.append({"line": idx, "tag": "br", "text": ""})
        else:
            if linker is not None:
                inner = linker.link_text(line)
            else:
                inner = _escape_html_text(line)
            out.append(f"<p data-line=\"{idx}\" style='margin: 4px 0;'>{inner}</p>")
            blocks.append({"line": idx, "tag": "p", "text": line, "plain_html": inner})
    out.append("</div>")
    return "\n".join(out), blocks


def doc_title_from_text(text: str, fallback: str = "A股盘前纪要") -> str:
    for line in text.splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            return s
    return fallback


def video_title_from_doc_title(doc_title: str) -> str:
    t = doc_title.strip()
    if "盘前纪要" in t:
        return t.replace("盘前纪要", "盘前纪要复盘")
    return t + "复盘"


# ---------------------------------------------------------------------------
# 集合竞价：解析 zt CSV / analyz CSV / auction JSON → jjlive 视图数据
# ---------------------------------------------------------------------------

def parse_zt_csv(text: str, date: str) -> dict:
    """解析 jingjia/zt/{D}_jingjiazt.csv → 列2“昨日竞价封单”视图数据。

    列位置（与后端 app.go getJJliveZTDataFromR2 一致）：
      0 股票代码  1 股票名称  3 涨跌幅(%)  6 连板数  9 封板资金(元)  15 涨停原因
    封板资金转为 “X.XX亿”；竞价涨停数量 = 行数；总封单金额 = 各行封板资金合计。
    """
    lines = [l for l in text.replace("\r\n", "\n").split("\n") if l.strip()]
    stocks: list[dict] = []
    total = 0.0
    if len(lines) >= 2:
        for row in lines[1:]:
            parts = row.split(",")
            if len(parts) < 2:
                continue
            code = parts[0].strip()
            name = parts[1].strip()
            if not code and not name:
                continue

            def col(i: int) -> str:
                return parts[i].strip() if i < len(parts) else ""

            seal = ""
            s = col(9)
            if s:
                try:
                    yuan = float(s)
                    total += yuan
                    seal = f"{yuan / 1e8:.2f}亿"
                except ValueError:
                    seal = s
            stocks.append({
                "code": code,
                "name": name,
                "lianban": col(6),
                "seal_funds": seal,
                "limit_up_reason": col(15),
            })
    return {
        "date": date,
        "title": f"昨日竞价封单 - {date}",
        "yi_zi_count": f"{len(stocks)}个",
        "fengdan_amount": f"{total / 1e8:.2f}亿" if stocks else "--",
        "stocks": stocks,
    }


def parse_analyz_csv(text: str, date: str) -> dict:
    """解析 jingjia/{D}_analyz_jj.csv → 列3“竞价解析”视图数据。

    顶部为 竞价统计（每行 1-2 对 key,value，兼容“同花顺全A开盘(%)”归一），
    其后是 “=== 涨停股票详情 ===” 与 “=== 跌停股票详情 ===” 两段内嵌 CSV。
    字段：代码/名称/涨幅%(change_percent)/概念/属性（属性可能为空）。
    """
    lines = text.replace("\r\n", "\n").split("\n")
    stats: dict[str, str] = {}
    up: list[dict] = []
    down: list[dict] = []
    in_up = in_down = False
    in_stats = True

    def norm(k: str) -> str:
        return "全A指数开盘(%)" if k == "同花顺全A开盘(%)" else k

    for raw in lines:
        t = raw.strip()
        if t.startswith("=== 涨停股票详情"):
            in_up, in_down, in_stats = True, False, False
            continue
        if t.startswith("=== 跌停股票详情"):
            in_up, in_down, in_stats = False, True, False
            continue
        if t.startswith("==="):
            in_up = in_down = in_stats = False
            continue
        if not t or t.startswith("一、") or t.startswith("代码"):
            continue
        if in_stats:
            parts = t.split(",")
            if len(parts) >= 2:
                k = norm(parts[0].strip())
                v = parts[1].strip()
                if k:
                    stats[k] = v
            if len(parts) >= 4:
                k = norm(parts[2].strip())
                v = parts[3].strip()
                if k and v:
                    stats[k] = v
            continue
        if not (in_up or in_down):
            continue
        parts = t.split(",")
        if len(parts) < 4:
            continue
        code = parts[0].strip()
        if "." in code:
            base, suf = code.rsplit(".", 1)
            if suf.upper() in ("SS", "SZ"):
                code = base
        rec = {
            "code": code,
            "name": parts[1].strip(),
            "change_percent": parts[2].strip(),
            "concept": parts[3].strip(),
            "attribute": parts[4].strip() if len(parts) >= 5 else "",
        }
        (up if in_up else down).append(rec)
    return {
        "date": date,
        "title": f"竞价解析 - {date}",
        "stats": stats,
        "limitUpStocks": up,
        "limitDownStocks": down,
    }


def empty_auction_panel(date: str) -> dict:
    return {
        "available": False,
        "date": date,
        "phase": "",
        "note": "数据正在生成",
        "sealTotal": "--",
        "amountTotal": "--",
        "limitUpCount": "--",
        "rows": [],
    }


def build_jjlive_data(
    date: str,
    zt_text: str | None,
    analyz_text: str | None,
    auction_json: dict | None,
) -> dict:
    """汇总三源为 jjlive 视图数据（panel 可缺省 → available=False 空态）。"""
    panel = empty_auction_panel(date)
    if auction_json:
        try:
            variants = (auction_json.get("variants") or {}).get("exclude_st") or {}
            panel = {
                "available": True,
                "date": (auction_json.get("date") or date),
                "phase": (auction_json.get("phase") or ""),
                "note": (auction_json.get("notice") or ""),
                "sealTotal": _fmt_auction_money(variants.get("seal_total")),
                "amountTotal": _fmt_auction_money(variants.get("amount_total")),
                "limitUpCount": str(variants.get("limit_up_count", "--")),
                "rows": _auction_rows(variants),
            }
        except Exception:  # noqa: BLE001
            panel = empty_auction_panel(date)
    day2 = parse_zt_csv(zt_text or "", date) if zt_text else {
        "date": date, "title": f"昨日竞价封单 - {date}",
        "yi_zi_count": "--", "fengdan_amount": "--", "stocks": [],
    }
    daban = parse_analyz_csv(analyz_text or "", date) if analyz_text else {
        "date": date, "title": f"竞价解析 - {date}",
        "stats": {}, "limitUpStocks": [], "limitDownStocks": [],
    }
    return {"date": date, "panel": panel, "day2": day2, "daban": daban}


def _fmt_auction_money(v) -> str:
    """实时面板金额：元 → “X.XX亿 / X.XX万”，与源后端一致。"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "--"
    if f >= 1e8:
        return f"{f / 1e8:.2f}亿"
    if f >= 1e4:
        return f"{f / 1e4:.2f}万"
    return f"{f:.0f}"


def _auction_rows(variants: dict) -> list[dict]:
    """把实时面板 seal_top 等榜单映射为展示行（与源前端字段一致）。

    源 auction JSON 的每个 item 含 ``slots`` 字典（如 ``{"0915": {"seal_amount": ...},
    "0920": ..., "0925": ...}``），9:15/9:20/9:25 封单取 ``slots[<HHMM>]["seal_amount"]``。
    早期代码误读顶层 ``slot0915/slot0920/slot0925``（不存在）导致恒为 None → 显示 ``--``。
    竞价成交额（amount 列）取 ``open_amount``（9:25 撮合成交额），缺失时回退
    ``matched_amount_est`` / ``slots["0925"]["amount"]``。
    """
    rows: list[dict] = []
    for item in variants.get("seal_top") or []:
        slots = item.get("slots") or {}

        def _slot_money(key: str) -> str:
            s = slots.get(key) or {}
            return _fmt_auction_money(s.get("seal_amount"))

        amount_val = item.get("open_amount")
        if amount_val is None:
            amount_val = item.get("matched_amount_est")
        if amount_val is None:
            amount_val = (slots.get("0925") or {}).get("amount")
        rows.append({
            "code": item.get("code", ""),
            "name": item.get("name", ""),
            "concept": item.get("concept", ""),
            "lianban": item.get("lianban", ""),
            "price": item.get("price", ""),
            "amount": _fmt_auction_money(amount_val),
            "turnover": item.get("turnover_rate", ""),
            "ratio": item.get("prev_amount_ratio", ""),
            "change": item.get("change_pct", ""),
            "s0915": _slot_money("0915"),
            "s0920": _slot_money("0920"),
            "s0925": _slot_money("0925"),
        })
    return rows


if __name__ == "__main__":
    setup_stdio()
    print("cfg loaded keys:", sorted(_ENV.keys()))
