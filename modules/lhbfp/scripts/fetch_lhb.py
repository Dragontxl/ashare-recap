# -*- coding: utf-8 -*-
"""拉取当日龙虎榜分析文档（txt）到 data/<date>/lhb_raw.txt。

URL: {DOC_BASE_URL}/lhb/{date}_analyz_lhb.txt
用法: python scripts/fetch_lhb.py --date 20261225 [--force]
"""
from __future__ import annotations

import argparse
import sys

from common import cfg, data_dir, http_request, normalize_date, setup_stdio


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)
    out = d / "lhb_raw.txt"
    if out.exists() and not args.force:
        print(f"[fetch-lhb] 已存在 {out}，跳过（--force 重拉）")
        return 0
    base = cfg("DOC_BASE_URL", "https://ashare.ldragon.xyz").rstrip("/")
    url = f"{base}/lhb/{date}_analyz_lhb.txt"
    print(f"[fetch-lhb] GET {url}")
    status, body, _ = http_request(url, timeout=60, retries=3)
    text = body.decode("utf-8", "replace")
    out.write_text(text, encoding="utf-8")
    print(f"[fetch-lhb] OK {status} {len(text)}字 → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
