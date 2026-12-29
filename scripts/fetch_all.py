# -*- coding: utf-8 -*-
"""统一抓取五模块素材 + 就绪 preflight。

用法:
    python scripts/fetch_all.py --date 20261225 [--force]

流程:
  1. 必需源 HEAD 预检（404/未就绪重试 3 次，间隔 FETCH_RETRY_WAIT 秒，默认 60）；
  2. 并行调用五模块原生 fetch 脚本（各自写入 modules/<m>/data/<D>）；
  3. 校验关键落盘文件并写 data/<D>/meta/fetch.json（URL/状态/sha256/字符数）。
"""
from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from common import (
    MODULES,
    cfg,
    data_dir,
    date_dash,
    http_request,
    module_data_dir,
    normalize_date,
    now_iso,
    read_json,
    sha256_file,
    setup_stdio,
    write_json,
)
from modules_runner import fetch_module


def required_sources(date: str) -> list[tuple[str, str]]:
    base = cfg("DOC_BASE_URL", "https://ashare.ldragon.xyz").rstrip("/")
    ymd = date_dash(date)
    items = [
        ("pqjy_panqian", f"{base}/pqian/{date}_analyz_panq.txt"),
        ("jhjj_jingjia", f"{base}/jingjia/{date}_analyz_jj.txt"),
        ("jhjj_csv", f"{base}/jingjia/{date}_analyz_jj.csv"),
        ("jhjj_zt", f"{base}/jingjia/zt/{date}_jingjiazt.csv"),
        ("pmfp_panzh", f"{base}/panzh/{date}_analyz_panzh.txt"),
        ("pmfp_shpan", f"{base}/shpan/{date}_analyz_shpan.txt"),
        ("pmfp_archive", f"{base}/archive/{ymd}.json"),
        ("lhbfp_lhb", f"{base}/lhb/{date}_analyz_lhb.txt"),
        ("zjzhw_summary", f"{base}/summary_today/{date}_summary_today.docx"),
    ]
    return items


def preflight(date: str, *, log=print) -> dict:
    retries = int(cfg("FETCH_RETRIES", "3"))
    wait = float(cfg("FETCH_RETRY_WAIT", "60"))
    results = {}
    missing = []
    for name, url in required_sources(date):
        status = None
        last_err = ""
        for attempt in range(retries):
            try:
                st, body, _ = http_request(url, method="GET", timeout=60, retries=1)
                status = st
                if st == 200 and body:
                    break
                last_err = f"HTTP {st} empty={not body}"
            except Exception as e:  # noqa: BLE001
                status = getattr(e, "code", None)
                last_err = str(e)[:200]
            if attempt < retries - 1:
                log(f"[preflight] {name} 第 {attempt + 1}/{retries} 次失败（{last_err}），{wait:.0f}s 后重试")
                if wait > 0:
                    time.sleep(wait)
        ok = status == 200
        results[name] = {"url": url, "status": status, "ok": ok, "error": "" if ok else last_err}
        if not ok:
            missing.append(f"{name}: {url} -> {last_err}")
    return {"ok": not missing, "missing": missing, "sources": results}


def module_files(date: str) -> dict[str, list[str]]:
    return {
        "pqjy": ["panqian.txt", "review.docx", "meta.json"],
        "jhjj": ["jingjia.txt", "analyz_jj.csv", "zt.csv", "jjlive.json", "review.docx", "meta.json"],
        "pmfp": ["meta.json", "panzh.txt", "shpan.txt", "archive.json"],
        "lhbfp": ["lhb_raw.txt"],
        "zjzhw": [
            "summary_today.docx",
            "summary_today.txt",
            "shpan.txt",
            "market/market_meta.json",
            "market/sh000001_kline.json",
            "market/sh000001_trends.json",
        ],
    }


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser(description="统一抓取五模块素材 + 就绪 preflight")
    ap.add_argument("--date", required=True)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--skip-preflight", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)

    pre = {"ok": True, "missing": [], "sources": {}}
    if not args.skip_preflight:
        pre = preflight(date)
        if not pre["ok"]:
            print("[fetch] 素材未就绪（缺失清单）：")
            for m in pre["missing"]:
                print("   -", m)
            write_json(data_dir(date) / "meta" / "fetch.json", {"date": date, "ok": False, "preflight": pre, "checkedAt": now_iso()})
            return 2
        print(f"[fetch] preflight OK（{len(pre['sources'])} 个必需源均 200）")

    errors: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = {ex.submit(fetch_module, m, date, args.force): m for m in MODULES}
        for fut in as_completed(futs):
            m = futs[fut]
            try:
                fut.result()
                print(f"[fetch] {m} 完成")
            except Exception as e:  # noqa: BLE001
                errors[m] = str(e)
                print(f"[fetch] {m} 失败: {e}")

    files_info = {}
    missing_files = []
    for m, rels in module_files(date).items():
        for rel in rels:
            p = module_data_dir(m, date) / rel
            if p.exists() and p.stat().st_size > 0:
                files_info[f"{m}/{rel}"] = {
                    "path": str(p.relative_to(module_data_dir(m, date))),
                    "size": p.stat().st_size,
                    "sha256": sha256_file(p),
                }
            else:
                missing_files.append(f"{m}/data/{date}/{rel}")

    ok = not errors and not missing_files
    report = {
        "date": date,
        "ok": ok,
        "checkedAt": now_iso(),
        "preflight": pre,
        "moduleErrors": errors,
        "missingFiles": missing_files,
        "files": files_info,
    }
    write_json(data_dir(date) / "meta" / "fetch.json", report)
    if not ok:
        print("[fetch] 失败：")
        for k, v in errors.items():
            print(f"   - {k}: {v[:300]}")
        for f in missing_files:
            print(f"   - 缺少文件: {f}")
        return 3
    print(f"[fetch] 完成：{len(files_info)} 个文件已就绪")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
