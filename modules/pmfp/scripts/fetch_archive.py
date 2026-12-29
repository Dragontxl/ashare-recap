# -*- coding: utf-8 -*-
"""下载 R2 归档（monitor/review/jinji 三 tab 数据）→ data/<date>/archive.json。

用法:
    python scripts/fetch_archive.py --date 20261225 [--force]
    python scripts/fetch_archive.py --date 20261225 --check-trading-day

来源（CDN 直供、无需鉴权、需浏览器 UA，http_request 自带）：
- 归档:        {base}/archive/{YYYY-MM-DD}.json   （仅此格式存在，YYYYMMDD 返回 404）
- 交易日标记:  {base}/meta/trading-day/{YYYYMMDD}.json   （{"trading":true}，404=非交易日）

build_views.py 依赖本产物（archive.json），内容与原程序 monitor/review/jinji 三 tab
的 R2 归档一致：monitor.market.sse_trend.candle['000001.SS'].lines（上证分时）、
jinji.stats/details（晋级率）、review.stocks/hot_stocks、monitor.events/indicators。
"""
from __future__ import annotations

import argparse
import json

from common import (
    cfg,
    data_dir,
    date_dash,
    http_request,
    normalize_date,
    setup_stdio,
    sha256_bytes,
    write_json,
)


def archive_url(base: str, date: str) -> str:
    return f"{base}/archive/{date_dash(date)}.json"


def trading_day_url(base: str, date: str) -> str:
    return f"{base}/meta/trading-day/{normalize_date(date)}.json"


def is_trading_day(base: str, date: str) -> bool:
    """查询交易日标记：200 且 trading:true → 交易日；404/失败 → 非交易日（不抛错）。"""
    u = trading_day_url(base, date)
    try:
        _, raw, _ = http_request(u, timeout=30, retries=2)
        mark = json.loads(raw.decode("utf-8"))
        return bool(mark.get("trading"))
    except RuntimeError:
        return False


def validate(arc: dict, date: str) -> None:
    """校验 build_views 依赖的关键结构，缺失即抛错，避免产出坏 views.json。"""
    def need(obj, key, where):
        if not isinstance(obj, dict) or key not in obj:
            raise ValueError(f"archive 缺少 {where}.{key}（date={date}）")

    need(arc, "meta", "")
    need(arc, "monitor", "")
    need(arc, "review", "")
    need(arc, "jinji", "")
    mon = arc["monitor"]
    for k in ("events", "indicators", "market"):
        need(mon, k, "monitor")
    sse = mon.get("market", {}).get("sse_trend", {})
    lines = sse.get("candle", {}).get("000001.SS", {}).get("lines")
    if not lines:
        raise ValueError(f"archive 缺少 monitor.market.sse_trend.candle['000001.SS'].lines（date={date}）")
    for k in ("stocks", "hot_stocks"):
        need(arc["review"], k, "review")
    for k in ("stats", "details", "html", "date"):
        need(arc["jinji"], k, "jinji")


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--force", action="store_true", help="已存在时强制重新下载")
    ap.add_argument("--check-trading-day", action="store_true", help="仅查询该日期是否为交易日并退出")
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)
    base = cfg("DOC_BASE_URL", "https://ashare.ldragon.xyz").rstrip("/")

    if args.check_trading_day:
        trading = is_trading_day(base, date)
        print(f"[archive] {date_dash(date)} 交易日：{trading}")
        return 0

    path = d / "archive.json"
    if path.exists() and not args.force:
        print(f"[archive] 已缓存 {path}（--force 覆盖）", flush=True)
        return 0

    u = archive_url(base, date)
    print(f"[archive] 下载归档 {u}", flush=True)
    _, raw, _ = http_request(u, timeout=60, retries=3)
    arc = json.loads(raw.decode("utf-8"))
    validate(arc, date)

    path.write_bytes(raw)
    h = sha256_bytes(raw)
    print(
        f"[archive] 完成：{len(raw)} 字节 sha256={h[:16]}… | "
        f"meta={arc.get('meta', {}).get('agent_id')}@{arc.get('meta', {}).get('date')} | "
        f"jinji 晋级率 {len(arc.get('jinji', {}).get('stats', []))} 行",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
