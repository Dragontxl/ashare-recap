# -*- coding: utf-8 -*-
"""Download the jingjia analyz txt, zt CSV, analyz CSV, auction JSON, the same-day review docx
and the A-share stock list.

Usage: python scripts/fetch_docs.py --date 20261225 [--force]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone, timedelta

from common import (
    DATA_DIR,
    cfg,
    data_dir,
    date_dash,
    http_request,
    normalize_date,
    parse_docx_text,
    setup_stdio,
    sha256_bytes,
    write_json,
    build_jjlive_data,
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
    jingjia_url = f"{base}/jingjia/{date}_analyz_jj.txt"
    analyz_csv_url = f"{base}/jingjia/{date}_analyz_jj.csv"
    zt_url = f"{base}/jingjia/zt/{date}_jingjiazt.csv"
    auction_url = f"{base}/jingjia/auction/{date}.json"
    review_url = f"{base}/summary_today/{date}_summary_today.docx"
    stock_url = cfg("STOCK_LIST_URL", "https://ashare.goodluckdragon.us.ci/A_stock_list.csv")

    # 竞价分析文档（画面滚动展示的唯一事实来源）
    jingjia_path = d / "jingjia.txt"
    if args.force or not jingjia_path.exists():
        print(f"[fetch] 竞价分析文档 {jingjia_url}", flush=True)
        status, raw, _ = http_request(jingjia_url, timeout=45, retries=3)
        jingjia_path.write_bytes(raw)
        jingjia_hash = sha256_bytes(raw)
        text = raw.decode("utf-8-sig")
        print(f"[fetch] 竞价分析文档：{len(text)} 字", flush=True)
    else:
        text = jingjia_path.read_text(encoding="utf-8")
        jingjia_hash = sha256_bytes(jingjia_path.read_bytes())
        print(f"[fetch] 竞价分析文档已缓存（{len(text)} 字）", flush=True)

    # 竞价解析 CSV（列3 竞价解析）
    analyz_csv = d / "analyz_jj.csv"
    if args.force or not analyz_csv.exists():
        print(f"[fetch] 竞价解析 CSV {analyz_csv_url}", flush=True)
        _, raw, _ = http_request(analyz_csv_url, timeout=45, retries=3)
        analyz_csv.write_bytes(raw)
        print(f"[fetch] 竞价解析 CSV：{len(raw)} 字节", flush=True)
    else:
        print("[fetch] 竞价解析 CSV 已缓存", flush=True)

    # 封单 CSV（列2 昨日竞价封单）
    zt_csv = d / "zt.csv"
    if args.force or not zt_csv.exists():
        print(f"[fetch] 封单 CSV {zt_url}", flush=True)
        _, raw, _ = http_request(zt_url, timeout=45, retries=3)
        zt_csv.write_bytes(raw)
        print(f"[fetch] 封单 CSV：{len(raw)} 字节", flush=True)
    else:
        print("[fetch] 封单 CSV 已缓存", flush=True)

    # 实时面板 JSON（可缺省，历史日期 404 → auction_available=False 空态）
    auction_available = False
    auction = None
    auction_path = d / "auction.json"
    if args.force or not auction_path.exists():
        print(f"[fetch] 实时面板 {auction_url}", flush=True)
        try:
            status, raw, _ = http_request(auction_url, timeout=30, retries=2)
            auction = json.loads(raw.decode("utf-8-sig"))
            auction_path.write_bytes(raw)
            auction_available = True
            print(f"[fetch] 实时面板可用（HTTP {status}）", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[fetch] 实时面板不可用（可缺省）：{str(e)[:120]}", flush=True)
            auction_available = False
    else:
        auction_raw = auction_path.read_bytes()
        auction_available = bool(auction_raw.strip())
        if auction_available:
            auction = json.loads(auction_raw.decode("utf-8-sig"))
        print(f"[fetch] 实时面板已缓存（available={auction_available}）", flush=True)

    # 当日复盘 docx（why_selected 依据）
    review_docx = d / "review.docx"
    review_txt = d / "review.txt"
    if args.force or not review_txt.exists() or not review_docx.exists():
        print(f"[fetch] 当日复盘 {review_url}", flush=True)
        _, raw, _ = http_request(review_url, timeout=60, retries=3)
        review_docx.write_bytes(raw)
        review_hash = sha256_bytes(raw)
        paras = parse_docx_text(review_docx)
        review_txt.write_text("\n".join(paras) + "\n", encoding="utf-8", newline="\n")
        print(f"[fetch] 复盘文件解析完成：{len(paras)} 段，{sum(len(p) for p in paras)} 字", flush=True)
    else:
        paras = [p for p in review_txt.read_text(encoding="utf-8").splitlines() if p.strip()]
        review_hash = sha256_bytes(review_docx.read_bytes())
        print(f"[fetch] 复盘文件已缓存（{len(paras)} 段）", flush=True)

    # 股票列表（文档内股票名链接）
    stock_csv = DATA_DIR / "A_stock_list.csv"
    if args.force or not stock_csv.exists():
        print(f"[fetch] 股票列表 {stock_url}", flush=True)
        _, raw, _ = http_request(stock_url, timeout=60, retries=3)
        stock_csv.write_bytes(raw)
        print(f"[fetch] 股票列表已缓存：{len(raw)} 字节", flush=True)
    else:
        print("[fetch] 股票列表已缓存", flush=True)

    # 汇总 jjlive 视图数据
    zt_text = zt_csv.read_text(encoding="utf-8-sig")
    analyz_text = analyz_csv.read_text(encoding="utf-8-sig")
    jjlive = build_jjlive_data(date, zt_text, analyz_text, auction)
    write_json(d / "jjlive.json", jjlive)

    # 文档标题
    first_line = next((l.strip() for l in text.splitlines() if l.strip()), "A股竞价分析")
    title = first_line.replace("A股竞价分析", "A股竞价复盘").strip() or f"{date} A股竞价复盘"
    meta = {
        "date": date,
        "date_dash": date_dash(date),
        "fetched_at": datetime.now(CN_TZ).isoformat(timespec="seconds"),
        "doc_title": first_line,
        "title": title,
        "jingjia_url": jingjia_url,
        "jingjia_sha256": jingjia_hash,
        "jingjia_chars": len(text),
        "jingjia_lines": len(text.splitlines()),
        "analyz_csv_url": analyz_csv_url,
        "zt_url": zt_url,
        "auction_url": auction_url,
        "auction_available": auction_available,
        "review_url": review_url,
        "review_sha256": review_hash,
        "review_paragraphs": len(paras),
        "review_chars": sum(len(p) for p in paras),
        "stock_list_count": sum(1 for _ in open(stock_csv, encoding="utf-8-sig", errors="ignore")) - 1,
        "jjlive": {
            "limit_up_count": len(jjlive["daban"]["limitUpStocks"]),
            "limit_down_count": len(jjlive["daban"]["limitDownStocks"]),
            "day2_stocks": len(jjlive["day2"]["stocks"]),
        },
    }
    write_json(d / "meta.json", meta)
    print(
        f"[fetch] 完成：{title} | 文档 {meta['jingjia_chars']} 字 | "
        f"涨停 {meta['jjlive']['limit_up_count']} / 跌停 {meta['jjlive']['limit_down_count']} | "
        f"auction_available={auction_available}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
