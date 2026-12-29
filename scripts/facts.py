# -*- coding: utf-8 -*-
"""共享事实层 facts.json / entities.json + 视图回填。

用法:
    python scripts/facts.py --date 20261225

数据来源（owner）:
  - 今日收盘指标: pmfp data/<D>/panmian.json overview.stats（shpan）
  - 上证日K: zjzhw data/<D>/views.json index（新浪日K）→ 保留 2 位小数
  - 支撑压力: pmfp panmian.indexTech.points
  - 竞价: jhjj data/<D>/jjlive.json daban.stats / limitUpStocks / limitDownStocks
  - 龙虎榜: lhbfp data/<D>/views.json
  - 个股板数/题材: pmfp panmian.ladder / sectors + jhjj + lhbfp
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from common import (
    date_cn,
    data_dir,
    module_data_dir,
    module_root,
    normalize_date,
    now_iso,
    read_json,
    run_cmd,
    setup_stdio,
    sha256_text,
    write_json,
)

STAT_KEYS = {
    "上涨家数": "up",
    "涨跌比": "ratio",
    "涨停家数": "limitUp",
    "跌停家数": "limitDown",
    "炸板率": "brokenRate",
    "连板家数": "lianban",
    "成交额": "amount",
}


def _int(v, default=None):
    if v is None:
        return default
    m = re.search(r"-?\d[\d,]*", str(v))
    if not m:
        return default
    try:
        return int(m.group(0).replace(",", ""))
    except Exception:
        return default


def _float(v, default=None):
    if v is None:
        return default
    m = re.search(r"-?\d+(?:\.\d+)?", str(v))
    if not m:
        return default
    try:
        return float(m.group(0))
    except Exception:
        return default


def _amount_yi(text: str | None) -> float | None:
    """'1.23万亿' / '1.20万亿' / '9800亿' → 亿元"""
    if not text:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(万亿|亿)", str(text))
    if not m:
        return None
    v = float(m.group(1))
    return round(v * 10000, 1) if m.group(2) == "万亿" else round(v, 1)


def _stat_map(stats: list[dict]) -> dict:
    out = {}
    for s in stats or []:
        key = STAT_KEYS.get(str(s.get("label", "")).strip())
        if key:
            out[key] = s
    return out


def parse_levels(points: list[dict]) -> dict:
    """从 pmfp indexTech.points 生成 canonical 支撑/压力字符串。"""
    parts = {"support": [], "resistance": []}
    for p in points or []:
        pos = str(p.get("pos", ""))
        level = str(p.get("level", ""))
        kind = "support" if "支撑" in pos else ("resistance" if "压力" in pos else None)
        if not kind or not level:
            continue
        parts[kind].append({"pos": pos, "level": level, "meaning": p.get("meaning", "")})

    def nums(text: str) -> list[float]:
        return [float(x) for x in re.findall(r"\d+(?:\.\d+)?", text)]

    support = " / ".join(x["level"].split("（")[0].split("(")[0].strip() for x in parts["support"])
    res = ""
    res_items = [x["level"] for x in parts["resistance"]]
    if res_items:
        all_nums = [n for it in res_items for n in nums(it)]
        if len(res_items) >= 2 and all_nums and max(all_nums) > min(all_nums):
            res = f"{_fmt_num(min(all_nums))}-{_fmt_num(max(all_nums))}"
        else:
            res = res_items[0]
    return {
        "support": support,
        "resistance": res,
        "supportText": " 及 ".join(support.split(" / ")),
        "resistanceText": res,
        "points": parts,
    }


def _fmt_num(n: float) -> str:
    return str(int(n)) if abs(n - round(n)) < 1e-9 else f"{n:.2f}".rstrip("0").rstrip(".")


def parse_auction_stat(stats: dict, key: str) -> dict | None:
    raw = stats.get(key)
    if raw is None:
        return None
    s = str(raw)
    m = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*(?:[（(]\s*([+-]?\d+(?:\.\d+)?)\s*[）)])?", s)
    if not m:
        return None
    val = float(m.group(1))
    delta = float(m.group(2)) if m.group(2) is not None else None
    return {"value": val, "delta": delta, "raw": s}


def _clean_swing_text(s: str) -> str:
    if not isinstance(s, str):
        return s
    rep = [
        ("全天最高点", "盘中高点"),
        ("全天最低点", "盘中低点"),
        ("全天最高", "盘中高点"),
        ("全天最低", "盘中低点"),
        ("摸全天高点", "摸盘中高点"),
        ("见全天最低", "见盘中低点"),
        ("见全天最高", "见盘中高点"),
        ("全天高点", "盘中高点"),
        ("全天低点", "盘中低点"),
    ]
    for a, b in rep:
        s = s.replace(a, b)
    return s


def _walk_clean(obj):
    if isinstance(obj, dict):
        return {k: _walk_clean(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_walk_clean(v) for v in obj]
    if isinstance(obj, str):
        return _clean_swing_text(obj)
    return obj


def extract_facts(date: str) -> dict:
    date = normalize_date(date)
    prev_date = ""
    pqjy_manifest = read_json(module_data_dir("pqjy", date) / "audio_manifest.json") or {}
    pqjy_script = read_json(module_data_dir("pqjy", date) / "script.json") or {}
    pqjy_text = ""
    for seg in pqjy_manifest.get("segments", []) or []:
        pqjy_text += str(seg.get("narration", ""))
    if not pqjy_text:
        pqjy_text = json.dumps(pqjy_script, ensure_ascii=False)
    m = re.search(r"上一交易日[（(](\d{1,2})月(\d{1,2})日[）)]", pqjy_text)
    if m:
        prev_date = f"{date[:4]}{int(m.group(1)):02d}{int(m.group(2)):02d}"
    else:
        # 回退：上一工作日
        from datetime import date as _d, timedelta

        dt = _d(int(date[:4]), int(date[4:6]), int(date[6:8])) - timedelta(days=1)
        while dt.weekday() >= 5:
            dt -= timedelta(days=1)
        prev_date = dt.strftime("%Y%m%d")

    panmian = read_json(module_data_dir("pmfp", date) / "panmian.json") or {}
    pmfp_views = read_json(module_data_dir("pmfp", date) / "views.json") or {}
    zj_views = read_json(module_data_dir("zjzhw", date) / "views.json") or {}
    jjlive = read_json(module_data_dir("jhjj", date) / "jjlive.json") or {}
    lhb = read_json(module_data_dir("lhbfp", date) / "views.json") or {}

    # ---- close (owner: pmfp panmian.overview.stats)
    stats = _stat_map((panmian.get("overview") or {}).get("stats") or [])
    close = {
        "up": _int((stats.get("up") or {}).get("today")),
        "upPrev": _int((stats.get("up") or {}).get("yesterday")),
        "upDelta": _int((stats.get("up") or {}).get("change")),
        "ratio": str((stats.get("ratio") or {}).get("today") or ""),
        "ratioPrev": str((stats.get("ratio") or {}).get("yesterday") or ""),
        "limitUp": _int((stats.get("limitUp") or {}).get("today")),
        "limitUpPrev": _int((stats.get("limitUp") or {}).get("yesterday")),
        "limitUpDelta": _int((stats.get("limitUp") or {}).get("change")),
        "limitDown": _int((stats.get("limitDown") or {}).get("today")),
        "limitDownPrev": _int((stats.get("limitDown") or {}).get("yesterday")),
        "limitDownDelta": _int((stats.get("limitDown") or {}).get("change")),
        "brokenRate": _int((stats.get("brokenRate") or {}).get("today")),
        "brokenRatePrev": _int((stats.get("brokenRate") or {}).get("yesterday")),
        "lianban": _int((stats.get("lianban") or {}).get("today")),
        "lianbanPrev": _int((stats.get("lianban") or {}).get("yesterday")),
        "amountText": str((stats.get("amount") or {}).get("today") or ""),
        "amountPrevText": str((stats.get("amount") or {}).get("yesterday") or ""),
        "amountDeltaText": str((stats.get("amount") or {}).get("change") or ""),
        "amountYi": _amount_yi((stats.get("amount") or {}).get("today")),
        "amountPrevYi": _amount_yi((stats.get("amount") or {}).get("yesterday")),
        "sentiment": str((zj_views.get("sentiment") or {}).get("headline") or ""),
    }
    if close["amountYi"] is not None and close["amountPrevYi"] is not None:
        close["amountDeltaYi"] = round(close["amountYi"] - close["amountPrevYi"], 1)
    else:
        close["amountDeltaYi"] = None

    # maxBoard: 连板梯队最高板
    ladder = panmian.get("ladder") or []
    max_board = None
    for row in ladder:
        h = _int(row.get("height"))
        if h is not None and (max_board is None or h > max_board):
            max_board = h
    if max_board is None:
        m2 = re.search(r"(\d+)\s*连板", str(zj_views.get("sentiment", {}).get("summary", "")))
        max_board = _int(m2.group(1)) if m2 else None
    close["maxBoard"] = max_board

    prev = {
        "limitUp": close["limitUpPrev"],
        "limitDown": close["limitDownPrev"],
        "brokenRate": close["brokenRatePrev"],
        "lianban": close["lianbanPrev"],
        "amountText": close["amountPrevText"],
        "amountYi": close["amountPrevYi"],
        "maxBoard": None,
    }
    m3 = re.search(r"连板高度[^0-9]{0,6}(\d+)\s*板", pqjy_text)
    if m3:
        prev["maxBoard"] = int(m3.group(1))

    # ---- index (owner: zjzhw views.index，来自新浪日K)
    zi = zj_views.get("index") or {}
    it = panmian.get("indexTech") or {}
    ov = it.get("overview") or {}
    sh = {
        "open": round(float(zi.get("open", 0)), 2),
        "high": round(float(zi.get("high", 0)), 2),
        "low": round(float(zi.get("low", 0)), 2),
        "close": round(float(zi.get("close", 0)), 2),
        "prevClose": round(float(zi.get("prevClose", 0)), 2),
        "change": round(float(zi.get("change", 0)), 2),
        "changePct": round(float(zi.get("changePct", 0)), 2),
        "intradayHighTouch": _float(ov.get("最高价")),
        "intradayLowTouch": _float(ov.get("最低价")),
        "intradayHighTime": "",
        "intradayLowTime": "",
        "intradayPct": _float(ov.get("涨跌幅")),
        "shape": str(zi.get("shape") or it.get("shape", {}).get("label", "") or ""),
    }
    mh = re.search(r"(\d{1,2}:\d{2})", str(ov.get("最高价", "")))
    ml = re.search(r"(\d{1,2}:\d{2})", str(ov.get("最低价", "")))
    sh["intradayHighTime"] = mh.group(1) if mh else ""
    sh["intradayLowTime"] = ml.group(1) if ml else ""

    levels = parse_levels(it.get("points") or [])

    # ---- auction (owner: jhjj)
    daban = jjlive.get("daban") or {}
    ds = daban.get("stats") or {}
    lu = parse_auction_stat(ds, "竞价涨停家数") or {}
    ld = parse_auction_stat(ds, "竞价跌停家数") or {}
    up = parse_auction_stat(ds, "竞价上涨") or {}
    seal = parse_auction_stat(ds, "竞价涨停总封单(亿)") or {}
    a_all = parse_auction_stat(ds, "全A指数开盘(%)") or {}
    a_sh = parse_auction_stat(ds, "上证开盘(%)") or {}
    a_sz = parse_auction_stat(ds, "深证开盘(%)") or {}
    a_cyb = parse_auction_stat(ds, "创业板开盘(%)") or {}
    a_kc = parse_auction_stat(ds, "科创50开盘(%)") or {}
    a_bz = parse_auction_stat(ds, "北证50开盘(%)") or {}
    auction = {
        "limitUpCount": _int(lu.get("value")),
        "limitUpDelta": _int(lu.get("delta")),
        "limitDownCount": _int(ld.get("value")),
        "limitDownDelta": _int(ld.get("delta")),
        "upCount": _int(up.get("value")),
        "upDelta": _int(up.get("delta")),
        "sealAmount": round(float(seal.get("value", 0)), 2) if seal else None,
        "sealAmountDelta": round(float(seal.get("delta", 0)), 2) if seal.get("delta") is not None else None,
        "openPctAll": round(float(a_all.get("value", 0)), 2) if a_all else None,
        "openPctSh": round(float(a_sh.get("value", 0)), 2) if a_sh else None,
        "openPctSz": round(float(a_sz.get("value", 0)), 2) if a_sz else None,
        "openPctCyb": round(float(a_cyb.get("value", 0)), 2) if a_cyb else None,
        "openPctKc50": round(float(a_kc.get("value", 0)), 2) if a_kc else None,
        "openPctBz50": round(float(a_bz.get("value", 0)), 2) if a_bz else None,
        "limitUpStocks": [
            {
                "code": s.get("code", ""),
                "name": s.get("name", ""),
                "concept": s.get("concept", ""),
                "attribute": s.get("attribute", ""),
                "changePercent": s.get("change_percent", ""),
            }
            for s in (daban.get("limitUpStocks") or [])
        ],
        "limitDownStocks": [
            {
                "code": s.get("code", ""),
                "name": s.get("name", ""),
                "concept": s.get("concept", ""),
                "attribute": s.get("attribute", ""),
                "changePercent": s.get("change_percent", ""),
            }
            for s in (daban.get("limitDownStocks") or [])
        ],
        "day2": jjlive.get("day2") or {},
        "topSeal": str(ds.get("竞价最大封单(亿)", "") or ""),
        "overnightTopSeal": str(ds.get("隔夜最大封单(亿)", "") or ""),
        "topPlate": str(ds.get("竞价涨幅最大板块", "") or ""),
        "title": daban.get("title", ""),
    }

    # ---- stocks
    stocks: dict[str, dict] = {}

    def stock(name: str) -> dict:
        return stocks.setdefault(name, {"name": name, "board": None, "themes": [], "tags": [], "lhb": None})

    for st in auction["limitUpStocks"]:
        if st["name"]:
            stock(st["name"])["tags"].append("竞价涨停")
            if st["concept"] and st["concept"] not in stock(st["name"])["themes"]:
                stock(st["name"])["themes"].append(st["concept"])
    for st in auction["limitDownStocks"]:
        if st["name"]:
            stock(st["name"])["tags"].append("竞价跌停")
    for row in (auction["day2"].get("stocks") or []):
        b = _int(row.get("lianban"))
        if row.get("name"):
            s = stock(row["name"])
            if b and s["board"] is None:
                s["board"] = b
            s["tags"].append("昨日封单")
            s["sealFunds"] = row.get("seal_funds", "")
    for row in ladder:
        h = _int(row.get("height"))
        names = [n.strip() for n in re.split(r"[、,，]", str(row.get("stocks", ""))) if n.strip()]
        direction = str(row.get("direction", ""))
        for n in names:
            s = stock(n)
            s["board"] = h if h is not None else s["board"]
            if h:
                s["tags"].append(f"收盘{h}连板")
            if direction and direction not in s["themes"]:
                s["themes"].append(direction)
    for row in panmian.get("sectors") or []:
        h = _int(row.get("height"))
        if h and h >= 2 and row.get("name"):
            # sector-level info only; keep in facts.sectors
            pass
    for row in (lhb.get("netBuy") or []) + (lhb.get("netSell") or []):
        n = row.get("name")
        if not n:
            continue
        s = stock(n)
        lb = s.get("lhb") or {}
        lb["net"] = row.get("net")
        lb["netYi"] = row.get("netYi")
        lb["change"] = row.get("change")
        lb["netType"] = "buy" if row in (lhb.get("netBuy") or []) else "sell"
        lb["rank"] = row.get("rank")
        s["lhb"] = lb
    for row in (lhb.get("orgBuy") or []):
        if row.get("name"):
            s = stock(row["name"])
            lb = s.get("lhb") or {}
            lb["orgNet"] = row.get("net")
            lb["orgNetYi"] = row.get("netYi")
            lb["orgSide"] = "buy"
            lb["orgRank"] = row.get("rank")
            s["lhb"] = lb
    for row in (lhb.get("orgSell") or []):
        if row.get("name"):
            s = stock(row["name"])
            lb = s.get("lhb") or {}
            lb["orgNet"] = row.get("net")
            lb["orgNetYi"] = row.get("netYi")
            lb["orgSide"] = "sell"
            lb["orgRank"] = row.get("rank")
            s["lhb"] = lb
    for row in (lhb.get("coop") or []):
        n = row.get("target")
        if n:
            s = stock(n)
            lb = s.get("lhb") or {}
            lb["coopSeats"] = len(row.get("seats") or [])
            s["lhb"] = lb
    for d in (lhb.get("resonance") or []):
        for n in (d.get("stocks") or []):
            s = stock(n)
            if d.get("direction") and d["direction"] not in s["themes"]:
                s["themes"].append(d["direction"])
    for lv in ((zj_views.get("outlook") or {}).get("directions") or []):
        for n in (lv.get("stocks") or []):
            s = stock(n)
            if lv.get("name") and lv["name"] not in s["themes"]:
                s["themes"].append(lv["name"])

    def lhb_list(key: str, n: int = 10) -> list[dict]:
        return [
            {"rank": r.get("rank"), "name": r.get("name"), "net": r.get("net"), "netYi": r.get("netYi"), "change": r.get("change")}
            for r in (lhb.get(key) or [])[:n]
        ]

    lhb_fact = {
        "topNetBuy": lhb_list("netBuy", 5),
        "topNetSell": lhb_list("netSell", 5),
        "orgBuy": lhb_list("orgBuy", 5),
        "orgSell": lhb_list("orgSell", 5),
        "leaders": (lhb.get("overview") or {}).get("leaders") or [],
        "exits": (lhb.get("overview") or {}).get("exits") or [],
        "coop": [
            {"target": c.get("target"), "seats": c.get("seats") or [], "note": c.get("note", "")}
            for c in (lhb.get("coop") or [])
        ],
        "resonance": [
            {"direction": r.get("direction"), "stocks": r.get("stocks") or [], "note": r.get("note", "")}
            for r in (lhb.get("resonance") or [])
        ],
        "reasons": [
            {"name": r.get("name"), "count": r.get("count")}
            for r in (lhb.get("reasons") or [])[:5]
        ],
    }

    facts = {
        "date": date,
        "dateText": date[:4] + "-" + date[4:6] + "-" + date[6:8],
        "dateCn": date_cn(date),
        "title": f"{date_cn(date)} A 股复盘",
        "prevDate": prev_date,
        "generatedAt": now_iso(),
        "prev": prev,
        "close": close,
        "index": {"sh": sh},
        "levels": {
            "support": levels["support"],
            "resistance": levels["resistance"],
            "supportText": levels["supportText"],
            "resistanceText": levels["resistanceText"],
            "points": levels["points"],
        },
        "auction": auction,
        "stocks": stocks,
        "lhb": lhb_fact,
        "sectors": [
            {
                "rank": s.get("rank"),
                "name": s.get("name"),
                "limitUpCount": _int(s.get("limitUpCount")),
                "height": s.get("height"),
                "rating": s.get("rating"),
            }
            for s in (panmian.get("sectors") or [])
        ],
        "resonance": panmian.get("resonance") or {},
        "news": panmian.get("news") or [],
        "outlook": zj_views.get("outlook") or {},
        "catalysts": [],
    }
    return facts


def build_entities(facts: dict) -> dict:
    names = sorted(facts.get("stocks", {}).keys())
    aliases = {}
    for n in names:
        aliases[n] = n
    return {
        "date": facts["date"],
        "stocks": names,
        "aliases": aliases,
        "generatedAt": facts["generatedAt"],
    }


def backfill_views(date: str, facts: dict) -> dict:
    """把 canonical 值回填到各模块视图（画面与口播同源）。返回回填摘要。"""
    date = normalize_date(date)
    changes: list[str] = []
    sh = facts["index"]["sh"]
    lv = facts["levels"]
    close = facts["close"]

    # ---- zjzhw views
    zj_path = module_data_dir("zjzhw", date) / "views.json"
    zj = read_json(zj_path)
    if isinstance(zj, dict):
        idx = zj.setdefault("index", {})
        for k in ("open", "high", "low", "close", "prevClose", "change", "changePct"):
            new = sh[k]
            if idx.get(k) != new:
                changes.append(f"zjzhw.index.{k}: {idx.get(k)} -> {new}")
                idx[k] = new
        if idx.get("support") != lv["support"]:
            changes.append(f"zjzhw.index.support: {idx.get('support')} -> {lv['support']}")
            idx["support"] = lv["support"]
        if idx.get("resistance") != lv["resistance"]:
            changes.append(f"zjzhw.index.resistance: {idx.get('resistance')} -> {lv['resistance']}")
            idx["resistance"] = lv["resistance"]
        out = zj.setdefault("outlook", {})
        if out.get("support") != lv["support"]:
            changes.append(f"zjzhw.outlook.support: {out.get('support')} -> {lv['support']}")
            out["support"] = lv["support"]
        if out.get("resistance") != lv["resistance"]:
            changes.append(f"zjzhw.outlook.resistance: {out.get('resistance')} -> {lv['resistance']}")
            out["resistance"] = lv["resistance"]
        # metrics 与 close 对齐
        sen = zj.get("sentiment") or {}
        metric_map = {
            "上涨家数": close.get("up"),
            "涨跌比": close.get("ratio"),
            "涨停家数": close.get("limitUp"),
            "跌停家数": close.get("limitDown"),
            "炸板率": f"{close.get('brokenRate')}%" if close.get("brokenRate") is not None else None,
            "连板家数": close.get("lianban"),
            "成交额": close.get("amountText"),
        }
        for m in sen.get("metrics") or []:
            want = metric_map.get(m.get("key") or m.get("label"))
            if want is not None and str(m.get("today")) != str(want):
                changes.append(f"zjzhw.metrics.{m.get('label')}: {m.get('today')} -> {want}")
                m["today"] = str(want)
        write_json(zj_path, zj)

    # ---- pmfp panmian + views
    pm_path = module_data_dir("pmfp", date) / "panmian.json"
    pm = read_json(pm_path)
    if isinstance(pm, dict):
        it = pm.setdefault("indexTech", {})
        kline = it.setdefault("kline", {})
        want_k = {
            "开盘": f"{sh['open']:.2f}",
            "最高": f"{sh['high']:.2f}",
            "最低": f"{sh['low']:.2f}",
            "收盘": f"{sh['close']:.2f}",
            "涨跌幅": f"{sh['changePct']:.2f}%（{sh['change']:+.2f}点）",
        }
        for k, v in want_k.items():
            if str(kline.get(k)) != v:
                changes.append(f"pmfp.indexTech.kline.{k}: {kline.get(k)} -> {v}")
                kline[k] = v
        ov = it.get("overview") or {}
        if ov:
            pct = f"{sh['changePct']:.2f}%"
            if str(ov.get("涨跌幅")) != pct:
                changes.append(f"pmfp.indexTech.overview.涨跌幅: {ov.get('涨跌幅')} -> {pct}")
                ov["涨跌幅"] = pct
        new_pm = _walk_clean(pm)
        write_json(pm_path, new_pm)

    pv_path = module_data_dir("pmfp", date) / "views.json"
    pv = read_json(pv_path)
    if isinstance(pv, dict):
        new_pv = _walk_clean(pv)
        # 分时指标与 close 对齐
        ind = ((new_pv.get("monitor") or {}).get("indicators") or {})
        if ind:
            if close.get("amountText") and not str(ind.get("turnover", "")).startswith(str(close["amountText"]).replace("亿", "")):
                changes.append(f"pmfp.indicators.turnover: {ind.get('turnover')} -> {close['amountText']}")
                ind["turnover"] = close["amountText"]
        write_json(pv_path, new_pv)

    return {"date": date, "changes": changes, "count": len(changes)}


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser(description="生成共享事实层 facts.json / entities.json 并回填视图")
    ap.add_argument("--date", required=True)
    ap.add_argument("--no-backfill", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)

    facts = extract_facts(date)
    # 缺关键字段直接失败（阻断）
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
        print(f"[facts] 关键事实缺失，阻断: {missing}")
        return 2
    # 保留已有 catalysts（若 links.py 已写入）
    old = read_json(data_dir(date) / "facts.json") or {}
    if old.get("catalysts"):
        facts["catalysts"] = old["catalysts"]
    facts["factsDigest"] = sha256_text(
        json.dumps({k: facts[k] for k in ("close", "index", "levels", "auction", "lhb")}, ensure_ascii=False, sort_keys=True)
    )[:16]
    write_json(data_dir(date) / "facts.json", facts)
    write_json(data_dir(date) / "entities.json", build_entities(facts))
    print(f"[facts] 写入 facts.json: 收盘 涨停{facts['close']['limitUp']}/跌停{facts['close']['limitDown']} "
          f"上证 {facts['index']['sh']['close']} ({facts['index']['sh']['changePct']}%) "
          f"支撑 {facts['levels']['support']} 压力 {facts['levels']['resistance']}")
    if not args.no_backfill:
        res = backfill_views(date, facts)
        write_json(data_dir(date) / "backfill_report.json", res)
        print(f"[facts] 视图回填 {res['count']} 处")
        for c in res["changes"]:
            print("   -", c)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
