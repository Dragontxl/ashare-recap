# -*- coding: utf-8 -*-
"""视图阶段：五模块数据解析/布局测量 → facts.json → 视图回填 → 图表重绘。

用法:
    python scripts/build_views.py --date 20261225
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed

from common import (
    MODULES,
    DATA_DIR,
    data_dir,
    module_data_dir,
    module_public_dir,
    normalize_date,
    setup_stdio,
    write_json,
)
from modules_runner import views_module
import facts as facts_mod
import common


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser(description="视图阶段（解析/布局 → facts → 回填 → 图表）")
    ap.add_argument("--date", required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)

    errors = {}
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = {ex.submit(views_module, m, date, stage="parse"): m for m in MODULES}
        for fut in as_completed(futs):
            m = futs[fut]
            try:
                fut.result()
                print(f"[views] {m} 解析/布局完成")
            except Exception as e:  # noqa: BLE001
                errors[m] = str(e)
                print(f"[views] {m} 失败: {e}")
    if errors:
        print("[views] 失败：", errors)
        return 2

    # ---- facts + backfill
    facts = facts_mod.extract_facts(date)
    missing = []
    for path, val in [
        ("close.limitUp", facts["close"]["limitUp"]),
        ("close.limitDown", facts["close"]["limitDown"]),
        ("close.amountText", facts["close"]["amountText"]),
        ("index.sh.close", facts["index"]["sh"]["close"] or None),
        ("levels.support", facts["levels"]["support"] or None),
        ("levels.resistance", facts["levels"]["resistance"] or None),
        ("auction.limitUpCount", facts["auction"]["limitUpCount"]),
        ("lhb.topNetBuy", facts["lhb"]["topNetBuy"] or None),
    ]:
        if val in (None, ""):
            missing.append(path)
    if missing:
        print(f"[views] 关键事实缺失，阻断: {missing}")
        return 3
    old = common.read_json(data_dir(date) / "facts.json") or {}
    if old.get("catalysts") and old.get("date") == date:
        facts["catalysts"] = old["catalysts"]
    import json as _json
    from common import sha256_text

    facts["factsDigest"] = sha256_text(
        _json.dumps({k: facts[k] for k in ("close", "index", "levels", "auction", "lhb")}, ensure_ascii=False, sort_keys=True)
    )[:16]
    write_json(data_dir(date) / "facts.json", facts)
    write_json(data_dir(date) / "entities.json", facts_mod.build_entities(facts))
    print(f"[views] facts: 收盘 涨停{facts['close']['limitUp']}/跌停{facts['close']['limitDown']} "
          f"上证 {facts['index']['sh']['close']} ({facts['index']['sh']['changePct']}%) "
          f"支撑 {facts['levels']['support']} / 压力 {facts['levels']['resistance']}")

    res = facts_mod.backfill_views(date, facts)
    write_json(data_dir(date) / "backfill_report.json", res)
    print(f"[views] 视图回填 {res['count']} 处")
    for c in res["changes"]:
        print("   -", c)

    # ---- 非 25 日期：LLM 生成 zjzhw outlook（观察性，去建议化）
    import outlook_gen

    zj_views = common.read_json(module_data_dir("zjzhw", date) / "views.json")
    if (zj_views.get("outlook") or {}).get("source") != "curated":
        try:
            outlook_gen.generate(date)
            print("[views] zjzhw outlook 已生成")
        except Exception as e:  # noqa: BLE001
            print(f"[views] zjzhw outlook 生成失败（继续）: {e}")

    # ---- 图表重绘（依赖回填后的 views.index.support/resistance）
    views_module("zjzhw", date, stage="charts")

    # ---- 产出检查
    need = [
        module_data_dir("pqjy", date) / "layout_report.json",
        module_public_dir("pqjy", date) / "doc.html",
        module_data_dir("jhjj", date) / "layout_report.json",
        module_public_dir("jhjj", date) / "doc.html",
        module_data_dir("pmfp", date) / "panmian.json",
        module_data_dir("pmfp", date) / "views.json",
        module_data_dir("lhbfp", date) / "views.json",
        module_data_dir("zjzhw", date) / "views.json",
        module_public_dir("zjzhw", date) / "charts" / "kline.png",
        module_public_dir("zjzhw", date) / "charts" / "intraday.png",
    ]
    lost = [str(p) for p in need if not p.exists() or p.stat().st_size == 0]
    if lost:
        print("[views] 缺少产物：")
        for p in lost:
            print("   -", p)
        return 4
    print("[views] 完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
