# -*- coding: utf-8 -*-
"""下载盘面复盘数据源：盘中表现(panzh) + 收盘分析(shpan) + A股股票列表。

用法: python scripts/fetch_docs.py --date 20261225 [--force]
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone, timedelta

from common import (
    DATA_DIR,
    cfg,
    data_dir,
    date_dash,
    http_request,
    normalize_date,
    setup_stdio,
    sha256_bytes,
    write_json,
)

CN_TZ = timezone(timedelta(hours=8))


def fetch_text(url: str, path, force: bool, label: str) -> tuple[str, str]:
    """下载文本到 path（utf-8-sig），返回 (text, sha256)。"""
    if force or not path.exists():
        print(f"[fetch] {label} {url}", flush=True)
        _, raw, _ = http_request(url, timeout=45, retries=3)
        text = raw.decode("utf-8-sig")
        path.write_text(text, encoding="utf-8", newline="\n")
        h = sha256_bytes(raw)
        print(f"[fetch] {label}：{len(text)} 字", flush=True)
    else:
        text = path.read_text(encoding="utf-8")
        h = sha256_bytes(path.read_bytes())
        print(f"[fetch] {label} 已缓存（{len(text)} 字）", flush=True)
    return text, h


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)

    base = cfg("DOC_BASE_URL", "https://ashare.ldragon.xyz").rstrip("/")
    panzh_url = f"{base}/panzh/{date}_analyz_panzh.txt"
    shpan_url = f"{base}/shpan/{date}_analyz_shpan.txt"
    stock_url = cfg("STOCK_LIST_URL", "https://ashare.goodluckdragon.us.ci/A_stock_list.csv")

    panzh, panzh_hash = fetch_text(panzh_url, d / "panzh.txt", args.force, "盘中表现")
    shpan, shpan_hash = fetch_text(shpan_url, d / "shpan.txt", args.force, "收盘分析")

    stock_csv = DATA_DIR / "A_stock_list.csv"
    if args.force or not stock_csv.exists():
        print(f"[fetch] 股票列表 {stock_url}", flush=True)
        _, raw, _ = http_request(stock_url, timeout=60, retries=3)
        stock_csv.write_bytes(raw)
        print(f"[fetch] 股票列表已缓存：{len(raw)} 字节", flush=True)
    else:
        print("[fetch] 股票列表已缓存", flush=True)

    title = f"{date_dash(date)} A股盘面复盘"
    meta = {
        "date": date,
        "date_dash": date_dash(date),
        "fetched_at": datetime.now(CN_TZ).isoformat(timespec="seconds"),
        "title": title,
        "panzh_url": panzh_url,
        "panzh_sha256": panzh_hash,
        "panzh_chars": len(panzh),
        "panzh_lines": len(panzh.splitlines()),
        "shpan_url": shpan_url,
        "shpan_sha256": shpan_hash,
        "shpan_chars": len(shpan),
        "shpan_lines": len(shpan.splitlines()),
        "stock_list_count": sum(1 for _ in open(stock_csv, encoding="utf-8-sig", errors="ignore")) - 1,
    }
    write_json(d / "meta.json", meta)
    print(
        f"[fetch] 完成：{title} | 盘中 {meta['panzh_chars']} 字（{meta['panzh_lines']} 行）| "
        f"收盘 {meta['shpan_chars']} 字（{meta['shpan_lines']} 行）"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
