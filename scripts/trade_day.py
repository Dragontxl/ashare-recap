# -*- coding: utf-8 -*-
"""交易日判定（东财财经早餐法，沿用 anlyze_jj 语义）。

用法:
    python scripts/trade_day.py --date 20261229        # 判定并打印 JSON
    python scripts/trade_day.py --date 20261229 --write # 同时写 data/<date>/meta/gate.json

规则:
  - 请求东财资讯列表 JSONP，解析 data.list[].title；
  - 存在标题同时含「早餐」与当日日期（兼容 12月9日 / 12月09日）→ 交易日；
  - 否则 → 非交易日；
  - 接口异常 / 解析失败 / 空响应 → 抛错（非 0 退出），不静默当作非交易日。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
import uuid
from datetime import datetime

from common import (
    BROWSER_UA,
    CN_TZ,
    cfg,
    data_dir,
    now_iso,
    normalize_date,
    setup_stdio,
    today_cn,
    write_json,
)

DEFAULT_LIST_URL = "https://np-listapi.eastmoney.com/comm/web/getNewsByColumns"
DEFAULT_REFERER = "https://stock.eastmoney.com/a/czpnc.html"


class TradingDayApiError(RuntimeError):
    """交易日判定接口异常（必须失败，不得当作非交易日）。"""


def build_url(date: str) -> str:
    base = cfg("TRADING_DAY_API", DEFAULT_LIST_URL)
    params = {
        "client": "web",
        "biz": "web_news_col",
        "column": cfg("TRADING_DAY_COLUMN", "1207"),
        "order": "1",
        "needInteractData": "0",
        "page_index": "1",
        "page_size": "100",
        "req_trace": str(uuid.uuid4()),
        "fields": "code,showTime,title,mediaName,summary,image,url,uniqueUrl,Np_dst",
        "types": "1,20",
        "callback": "_emcb",
    }
    return base + "?" + urllib.parse.urlencode(params)


def parse_jsonp(body: str) -> dict:
    s = (body or "").strip()
    if not s:
        raise TradingDayApiError("交易日接口返回空响应")
    m = re.match(r"^[A-Za-z_$][\w$]*\((.*)\)\s*;?\s*$", s, re.S)
    payload = m.group(1) if m else s
    try:
        obj = json.loads(payload)
    except Exception as e:  # noqa: BLE001
        raise TradingDayApiError(f"交易日接口 JSON 解析失败: {e}; head={s[:120]!r}") from e
    if not isinstance(obj, dict):
        raise TradingDayApiError("交易日接口返回结构异常（非对象）")
    return obj


def fetch_news_list(date: str, *, sleep=time.sleep, timeout: int = 30) -> list[dict]:
    import urllib.request
    import urllib.error

    url = build_url(date)
    headers = {
        "User-Agent": BROWSER_UA,
        "Referer": cfg("TRADING_DAY_REFERER", DEFAULT_REFERER),
        "Accept": "*/*",
    }
    waits = [2, 4, 8]
    last = ""
    for attempt in range(4):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", "replace")
            if not body.strip():
                raise TradingDayApiError("交易日接口返回空响应")
            data = parse_jsonp(body)
            lst = (data.get("data") or {}).get("list")
            if not isinstance(lst, list) or not lst:
                raise TradingDayApiError(f"交易日接口 data.list 为空: code={data.get('code')}")
            return lst
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
            if attempt < len(waits):
                time.sleep(waits[attempt])
                continue
            raise TradingDayApiError(f"交易日接口请求失败（已重试 4 次）: {last[:300]}") from e
    raise TradingDayApiError(f"交易日接口请求失败: {last[:300]}")


def title_matches_date(title: str, date: str) -> bool:
    y, m, d = int(date[:4]), int(date[4:6]), int(date[6:8])
    candidates = [
        f"{m}月{d}日",
        f"{m}月{d:02d}日",
        f"{m:02d}月{d}日",
        f"{m:02d}月{d:02d}日",
    ]
    return any(c in title for c in candidates)


def judge_from_list(items: list[dict], date: str) -> tuple[bool, list[str]]:
    hits: list[str] = []
    for it in items:
        title = str(it.get("title") or "")
        if "早餐" in title and title_matches_date(title, date):
            hits.append(title)
    return bool(hits), hits


def is_trading_day(date: str, *, fetch=fetch_news_list) -> tuple[bool, dict]:
    date = normalize_date(date)
    items = fetch(date)
    is_td, hits = judge_from_list(items, date)
    detail = {
        "date": date,
        "isTradingDay": is_td,
        "method": "eastmoney_breakfast",
        "checkedAt": now_iso(),
        "matchedTitles": hits[:5],
        "listCount": len(items),
    }
    return is_td, detail


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser(description="交易日判定（东财财经早餐法）")
    ap.add_argument("--date", default="", help="YYYYMMDD（默认北京时间今天）")
    ap.add_argument("--write", action="store_true", help="写 data/<date>/meta/gate.json")
    args = ap.parse_args()
    date = normalize_date(args.date) if args.date else today_cn()
    try:
        td, detail = is_trading_day(date)
    except TradingDayApiError as e:
        print(f"[trade-day] 接口异常（不静默当作非交易日）: {e}", file=sys.stderr)
        return 2
    print(json.dumps(detail, ensure_ascii=False, indent=2))
    if args.write:
        gate = {
            "date": date,
            "isToday": date == datetime.now(CN_TZ).strftime("%Y%m%d"),
            "checked": True,
            "isTradingDay": td,
            "method": "eastmoney_breakfast",
            "checkedAt": detail["checkedAt"],
            "matchedTitles": detail["matchedTitles"],
        }
        write_json(data_dir(date) / "meta" / "gate.json", gate)
    print(f"[trade-day] {date}: {'交易日' if td else '非交易日'}")
    return 0 if td else 1


if __name__ == "__main__":
    raise SystemExit(main())
