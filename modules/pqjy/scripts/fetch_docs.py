# -*- coding: utf-8 -*-
"""Download the panqian txt, the same-day review docx and the A-share stock list.

Usage: python scripts/fetch_docs.py --date 20261225
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, timezone, timedelta

from common import (
    DATA_DIR,
    cfg,
    data_dir,
    date_dash,
    doc_title_from_text,
    http_request,
    normalize_date,
    parse_docx_text,
    setup_stdio,
    sha256_bytes,
    video_title_from_doc_title,
    write_json,
)

CN_TZ = timezone(timedelta(hours=8))


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True, help="YYYYMMDD or YYYY-MM-DD")
    ap.add_argument("--force", action="store_true", help="re-download even if cached")
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)

    base = cfg("DOC_BASE_URL", "https://ashare.ldragon.xyz").rstrip("/")
    panqian_url = f"{base}/pqian/{date}_analyz_panq.txt"
    review_url = f"{base}/summary_today/{date}_summary_today.docx"
    stock_url = cfg("STOCK_LIST_URL", "https://ashare.goodluckdragon.us.ci/A_stock_list.csv")

    panqian_path = d / "panqian.txt"
    if args.force or not panqian_path.exists():
        print(f"[fetch] 盘前纪要 {panqian_url}", flush=True)
        status, raw, _ = http_request(panqian_url, timeout=45, retries=3)
        text = raw.decode("utf-8-sig")
        panqian_path.write_text(text, encoding="utf-8", newline="\n")
        panqian_raw_hash = sha256_bytes(raw)
    else:
        text = panqian_path.read_text(encoding="utf-8")
        panqian_raw_hash = sha256_bytes(panqian_path.read_bytes())
        print(f"[fetch] 盘前纪要已缓存 ({len(text)} 字)", flush=True)

    review_docx = d / "review.docx"
    review_txt = d / "review.txt"
    if args.force or not review_txt.exists() or not review_docx.exists():
        print(f"[fetch] 当日复盘 {review_url}", flush=True)
        status, raw, _ = http_request(review_url, timeout=60, retries=3)
        review_docx.write_bytes(raw)
        review_hash = sha256_bytes(raw)
        paras = parse_docx_text(review_docx)
        review_txt.write_text("\n".join(paras) + "\n", encoding="utf-8", newline="\n")
        print(f"[fetch] 复盘文件解析完成：{len(paras)} 段，{sum(len(p) for p in paras)} 字", flush=True)
    else:
        paras = [p for p in review_txt.read_text(encoding="utf-8").splitlines() if p.strip()]
        review_hash = sha256_bytes(review_docx.read_bytes())
        print(f"[fetch] 复盘文件已缓存（{len(paras)} 段）", flush=True)

    stock_csv = DATA_DIR / "A_stock_list.csv"
    if args.force or not stock_csv.exists():
        print(f"[fetch] 股票列表 {stock_url}", flush=True)
        _, raw, _ = http_request(stock_url, timeout=60, retries=3)
        stock_csv.write_bytes(raw)
        print(f"[fetch] 股票列表已缓存：{len(raw)} 字节", flush=True)
    else:
        print("[fetch] 股票列表已缓存", flush=True)

    doc_title = doc_title_from_text(text)
    title = video_title_from_doc_title(doc_title)
    meta = {
        "date": date,
        "date_dash": date_dash(date),
        "fetched_at": datetime.now(CN_TZ).isoformat(timespec="seconds"),
        "doc_title": doc_title,
        "title": title,
        "panqian_url": panqian_url,
        "panqian_sha256": panqian_raw_hash,
        "panqian_chars": len(text),
        "panqian_lines": len(text.splitlines()),
        "review_url": review_url,
        "review_sha256": review_hash,
        "review_paragraphs": len(paras),
        "review_chars": sum(len(p) for p in paras),
        "stock_list_count": sum(1 for _ in open(stock_csv, encoding="utf-8-sig", errors="ignore")) - 1,
    }
    write_json(d / "meta.json", meta)
    print(f"[fetch] 完成：{title} | 纪要 {meta['panqian_chars']} 字 / {meta['panqian_lines']} 行 | 复盘 {meta['review_chars']} 字（{meta['review_paragraphs']} 段）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
