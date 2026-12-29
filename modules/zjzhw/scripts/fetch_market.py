# -*- coding: utf-8 -*-
"""抓取上证指数真实行情（分时 + 日K）作为自绘图表的唯一数据源。

数据源：新浪公开接口（无密钥、稳定、可回看历史交易日）。
  - 分时：https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData
        scale=1（1分钟），datalen 覆盖目标交易日。
  - 日K：同上 scale=240（日线），过滤到目标交易日及之前。
  （东方财富 trends2/kline 亦可，但偶发限流；新浪更稳，故为主源。）

产出 data/<date>/market/index_sh000001_kline.json + *_trends.json + market_meta.json。
数字由代码自接口计算，保证分时/K线/解说词同源一致。

用法: python scripts/fetch_market.py --date 20261225
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from common import cfg, data_dir, http_request, normalize_date, setup_stdio, write_json

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
INDEX_CODE = "sh000001"
INDEX_NAME = "上证指数"
SINA_SYMBOL = "sh000001"
SINA_API = (
    "https://quotes.sina.cn/cn/api/json_v2.php/"
    "CN_MarketDataService.getKLineData?symbol={symbol}&scale={scale}&ma=no&datalen={datalen}"
)


def get_text(url: str, retries: int = 4) -> str:
    last: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read().decode("utf-8")
        except Exception as e:  # noqa: BLE001
            last = e
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"新浪行情接口请求失败: {last}")


def fetch_kline(trade_date: str, limit: int = 40) -> list[dict]:
    """日K（scale=240），过滤 date <= 目标交易日，取最近 limit 根。"""
    text = get_text(SINA_API.format(symbol=SINA_SYMBOL, scale=240, datalen=40))
    raw = json.loads(text)
    target = f"{trade_date[0:4]}-{trade_date[4:6]}-{trade_date[6:8]}"
    rows: list[dict] = []
    for item in raw:
        day = item.get("day", "")[:10]
        if day > target:
            continue
        rows.append({
            "date": day,
            "open": float(item["open"]),
            "close": float(item["close"]),
            "high": float(item["high"]),
            "low": float(item["low"]),
            "volume": float(item.get("volume") or 0),
        })
    return rows[-limit:]


def fetch_trends(trade_date: str, datalen: int = 1023) -> list[dict]:
    """1分钟分时，过滤到目标交易日（datalen=1023 覆盖约 4 个交易日）。"""
    text = get_text(SINA_API.format(symbol=SINA_SYMBOL, scale=1, datalen=datalen))
    raw = json.loads(text)
    target = f"{trade_date[0:4]}-{trade_date[4:6]}-{trade_date[6:8]}"
    points: list[dict] = []
    for item in raw:
        day = item.get("day", "")
        if not day.startswith(target):
            continue
        points.append({
            "time": day[11:16],
            "price": float(item["close"]),
            "open": float(item["open"]),
            "high": float(item["high"]),
            "low": float(item["low"]),
            "volume": float(item.get("volume") or 0),
        })
    return points


def fetch_trends_from_archive(trade_date: str) -> list[dict]:
    """历史分时回退：新浪 1 分钟接口只覆盖最近约 4 个交易日，
    更早日期从 pmfp archive.json 的 monitor.market.sse_trend.candle["000001.SS"].lines
    （全天 241 个分钟收盘价，时间戳为北京时间 09:30 起）重建分时点。"""
    archive = None
    modules_dir = Path(__file__).resolve().parents[2]
    local = modules_dir / "pmfp" / "data" / trade_date / "archive.json"
    if local.exists() and local.stat().st_size > 100:
        try:
            archive = json.loads(local.read_text(encoding="utf-8-sig"))
        except Exception:  # noqa: BLE001
            archive = None
    if archive is None:
        base = cfg("DOC_BASE_URL", "https://ashare.ldragon.xyz").rstrip("/")
        url = f"{base}/archive/{trade_date[0:4]}-{trade_date[4:6]}-{trade_date[6:8]}.json"
        try:
            _, body, _ = http_request(url, timeout=60, retries=3)
            archive = json.loads(body.decode("utf-8-sig"))
        except Exception as e:  # noqa: BLE001
            print(f"[fetch-market] archive 分时回退下载失败: {url} -> {e}", flush=True)
            return []
    lines = (
        ((archive.get("monitor") or {}).get("market") or {})
        .get("sse_trend", {})
        .get("candle", {})
        .get("000001.SS", {})
        .get("lines")
        or []
    )
    tz = timezone(timedelta(hours=8))
    points: list[dict] = []
    prev_price: float | None = None
    for item in lines:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        try:
            ts, px = int(item[0]), float(item[1])
        except Exception:  # noqa: BLE001
            continue
        dt = datetime.fromtimestamp(ts, tz=tz)
        if dt.strftime("%Y%m%d") != trade_date:
            continue
        o = prev_price if prev_price is not None else px
        points.append({
            "time": dt.strftime("%H:%M"),
            "price": px,
            "open": o,
            "high": max(o, px),
            "low": min(o, px),
            "volume": 0.0,
        })
        prev_price = px
    return points


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)
    md = d / "market"
    md.mkdir(parents=True, exist_ok=True)

    kline = fetch_kline(date, 40)
    trends = fetch_trends(date, 1023)
    if len(trends) < 120:
        fb = fetch_trends_from_archive(date)
        if len(fb) > len(trends):
            print(f"[fetch-market] 新浪分时仅 {len(trends)} 点，回退 archive 分时 {len(fb)} 点", flush=True)
            trends = fb

    target_rows = [r for r in kline if r["date"].replace("-", "") == date]
    if not target_rows:
        raise SystemExit(f"[fetch-market] 未找到 {date} 日K，请确认该日为交易日")
    last = target_rows[-1]
    idx = kline.index(last)
    prev = kline[idx - 1] if idx > 0 else None
    prev_close = prev["close"] if prev else last["open"]
    change = round(last["close"] - prev_close, 2)
    change_pct = round((last["close"] / prev_close - 1) * 100, 2)

    write_json(md / f"{INDEX_CODE}_kline.json", {"code": INDEX_CODE, "name": INDEX_NAME, "kline": kline})
    write_json(md / f"{INDEX_CODE}_trends.json", {"code": INDEX_CODE, "name": INDEX_NAME, "date": date, "trends": trends})
    write_json(md / "market_meta.json", {
        "trade_date": date,
        "index_code": INDEX_CODE,
        "index_name": INDEX_NAME,
        "sina_symbol": SINA_SYMBOL,
        "source": "sina",
        "prev_close": prev_close,
        "open": last["open"],
        "high": last["high"],
        "low": last["low"],
        "close": last["close"],
        "change": change,
        "change_pct": change_pct,
        "trend_points": len(trends),
        "kline_rows": len(kline),
        "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    print(
        f"[fetch-market] {date} 上证指数 开{last['open']} 高{last['high']} "
        f"低{last['low']} 收{last['close']} 昨收{prev_close} "
        f"涨跌{change}（{change_pct}%）分时{len(trends)}点 日K{len(kline)}行"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
