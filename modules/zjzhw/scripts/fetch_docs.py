# -*- coding: utf-8 -*-
"""下载双源材料到 data/<date>/：shpan.txt（收盘分析）+ summary_today.txt（复盘文件）。

源基址 ashare.ldragon.xyz（pmfp 同源）：
  shpan  : /shpan/<date>_analyz_shpan.txt
  复盘docx: /summary_today/<date>_summary_today.docx（解析为 summary_today.txt）

用法: python scripts/fetch_docs.py --date 20261225 [--force]
"""
from __future__ import annotations

import argparse
import re
import sys
import zipfile
from pathlib import Path

from common import cfg, data_dir, http_request, normalize_date, setup_stdio, write_json


def fetch_text(url: str, path: Path, force: bool, label: str) -> str:
    if force or not path.exists():
        print(f"[fetch] {label} {url}", flush=True)
        _, raw, _ = http_request(url, timeout=45, retries=3)
        text = raw.decode("utf-8-sig")
        path.write_text(text, encoding="utf-8", newline="\n")
        print(f"[fetch] {label}：{len(text)} 字", flush=True)
    else:
        text = path.read_text(encoding="utf-8")
        print(f"[fetch] {label} 已缓存（{len(text)} 字）", flush=True)
    return text


def docx_to_text(docx_path: Path, txt_path: Path) -> str:
    """解 docx 文本段落（word/document.xml → 纯文本行）。"""
    with zipfile.ZipFile(docx_path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "ignore")
    paras: list[str] = []
    for pm in re.finditer(r"<w:p[ >][\s\S]*?</w:p>", xml):
        block = pm.group(0)
        texts = re.findall(r"<w:t[^>]*>([^<]*)</w:t>", block)
        t = "".join(texts).strip()
        if t:
            paras.append(t)
    text = "\n".join(paras)
    txt_path.write_text(text, encoding="utf-8", newline="\n")
    return text


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)

    base = cfg("DOC_BASE_URL", "https://ashare.ldragon.xyz").rstrip("/")
    shpan_url = f"{base}/shpan/{date}_analyz_shpan.txt"
    docx_url = f"{base}/summary_today/{date}_summary_today.docx"

    shpan = fetch_text(shpan_url, d / "shpan.txt", args.force, "收盘分析")

    docx_path = d / "summary_today.docx"
    txt_path = d / "summary_today.txt"
    if args.force or not txt_path.exists():
        print(f"[fetch] 复盘docx {docx_url}", flush=True)
        _, raw, _ = http_request(docx_url, timeout=60, retries=3)
        docx_path.write_bytes(raw)
        text = docx_to_text(docx_path, txt_path)
        print(f"[fetch] 复盘docx → txt：{len(text)} 字", flush=True)
    else:
        text = txt_path.read_text(encoding="utf-8")
        print(f"[fetch] 复盘docx 已缓存（{len(text)} 字）", flush=True)

    print(f"[fetch] 完成：{date} 收盘分析 {len(shpan)} 字 | 复盘文件 {len(text)} 字")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
