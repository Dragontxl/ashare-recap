# -*- coding: utf-8 -*-
"""跨模块呼应：从 pqjy 盘前催化出发匹配 jhjj/pmfp/lhbfp/zjzhw。

用法:
    python scripts/links.py --date 20261225

输出:
    data/<date>/links.json      呼应详情（catalysts + 证据 + 分级）
    data/<date>/links_report.json 覆盖报告（A/B 级 + runtime.echoHit）

分级规则：
  A：催化主题在 pmfp（板块/共振/新闻/涨停）与 zjzhw（outlook 方向）双确认；
  B：仅出现在 jhjj（竞价涨停概念/昨日封单）或 lhbfp（净买入/共振）；
  C：仅有 pqjy 提及（未跨模块验证）。
runtime.echoHit：改写前各模块 narration 是否已提及该催化（供 rewrite 补回声）。
"""
from __future__ import annotations

import argparse
import json
import re

from common import (
    MODULES,
    data_dir,
    module_data_dir,
    normalize_date,
    now_iso,
    read_json,
    setup_stdio,
    write_json,
)

STOP_WORDS = {
    "中国", "市场", "板块", "概念", "方向", "主题", "个股", "资金", "指数",
    "公司", "行业", "机构", "游资", "今日", "昨日", "全天", "日内", "成交",
    "涨停", "跌停", "上涨", "下跌", "整体", "维持", "关注", "观察", "主要",
    "龙头", "高标", "低位", "高位", "题材", "主线", "预期", "影响", "支撑",
    "压力", "反弹", "回落", "震荡", "修复", "扩散", "聚焦", "集中", "活跃",
    "持续", "表现", "强势", "弱势", "分化", "退潮", "放量", "缩量", "资金面",
}

CN_NUM = "零一二三四五六七八九十百"


def _norm(s: str) -> str:
    return re.sub(r"[\s，。；、：！？,.;:!?（）()“”\"'《》·/]+", "", s or "")


def iter_stock_names(facts: dict) -> list[tuple[str, dict]]:
    return [(n, s) for n, s in facts.get("stocks", {}).items()]


def text_contains(text: str, needle: str) -> bool:
    return bool(needle) and _norm(needle) in _norm(text)


MACRO_KEYWORDS = [
    "MLF", "降准", "降息", "稳市", "央行", "汇率", "外资", "IPO", "减持", "回购",
    "关税", "出口", "消费", "地产", "医药", "半导体", "芯片", "人工智能", "机器人",
    "低空", "稀土永磁", "固态电池", "网络安全", "国产替代", "数字货币", "高股息",
    "大金融", "军工", "新能源", "光伏", "储能", "汽车零部件", "医药商业", "消费电子",
    "信创", "数据要素", "算力", "卫星", "核电", "氢能", "农业", "水产", "贵金属",
]


def _clean_name(nm: str) -> str:
    # 「种植业与林业（0.37%）（昨日贵金属（0.50%））」 → 「种植业与林业」
    if "（" in nm or "(" in nm:
        nm = re.split(r"[（(]", nm)[0]
    return nm.strip()


def extract_catalysts(date: str, facts: dict, scripts: dict) -> list[dict]:
    """从 pqjy 各段抽取催化（个股→主题→板块/方向）。"""
    pq = scripts.get("pqjy") or {}
    sections = pq.get("sections") or []
    stocks = facts.get("stocks", {})
    sectors = facts.get("sectors", [])
    out = facts.get("outlook") or {}
    dir_names = [d.get("name", "") for d in out.get("directions", [])]
    res_dirs = [d.get("direction", "") for d in facts.get("lhb", {}).get("resonance", [])]
    top_plate = _clean_name((facts.get("auction") or {}).get("topPlate", "") or "")

    # 主题池：个股 themes + 方向名 + 板块名 + 共振方向 + 策略条目
    theme_pool: set[str] = set()
    for n, s in iter_stock_names(facts):
        for t in s.get("themes") or []:
            if t:
                theme_pool.add(t)
    for d in dir_names + res_dirs:
        if d:
            theme_pool.add(_clean_name(d))
    for s in sectors:
        nm = s.get("name", "")
        if nm:
            theme_pool.add(_clean_name(nm))
    for d in out.get("directions", []):
        for nm in d.get("stocks", []) or []:
            if nm:
                theme_pool.add(nm)
    for st in out.get("strategies", []):
        for it in st.get("items", []) or []:
            for kw in re.findall(r"[\u4e00-\u9fa5]{2,6}", str(it.get("text", ""))):
                if kw and kw not in STOP_WORDS and len(kw) >= 2:
                    theme_pool.add(kw)
    theme_pool.update(MACRO_KEYWORDS)

    catalysts: list[dict] = []
    seen_keys: set[str] = set()

    def add(key: str, kind: str, name: str, stocks_list: list[str], note: str, pq_ref: dict):
        if not name or key in seen_keys:
            return
        seen_keys.add(key)
        catalysts.append({
            "key": key, "kind": kind, "name": name, "stocks": stocks_list[:6],
            "note": note, "pq": pq_ref,
        })

    for sec in sections:
        title = sec.get("title", "")
        text = f"{title} {sec.get('narration', '')} {sec.get('anchor', '')} {sec.get('why_selected', '')}"
        pq_ref = {
            "part": sec.get("part", ""), "title": title,
            "anchor": sec.get("anchor", ""), "why": sec.get("why_selected", ""),
        }
        # 1) 个股
        found_stocks = [n for n, _ in iter_stock_names(facts) if text_contains(text, n)]
        for n in found_stocks:
            s = stocks.get(n, {})
            themes = (s.get("themes") or [])[:3]
            add(f"stock:{n}", "stock", n, [n], f"盘前提及个股 {n}（{'、'.join(themes) or '—'}）", pq_ref)
            for t in themes:
                add(f"theme:{t}", "theme", t, [n], f"盘前主题 {t} 关联 {n}", pq_ref)
        # 2) 板块/方向
        for sec_item in sectors:
            nm = sec_item.get("name", "")
            if nm and text_contains(text, nm):
                add(f"sector:{_clean_name(nm)}", "sector", _clean_name(nm), found_stocks[:4],
                    f"盘前板块 {_clean_name(nm)}（涨停{sec_item.get('limitUpCount', '—')}家）", pq_ref)
        for d in res_dirs + dir_names:
            dc = _clean_name(d)
            if dc and text_contains(text, dc):
                add(f"direction:{dc}", "direction", dc, found_stocks[:4], f"盘前方向 {dc}", pq_ref)
        # 3) 主题词（来自主题池，出现在该段文本）
        for tp in theme_pool:
            tc = _clean_name(tp)
            if tc and len(tc) >= 2 and text_contains(text, tc):
                add(f"theme:{tc}", "theme", tc, found_stocks[:4], f"盘前主题 {tc}", pq_ref)
        # 4) 标题关键词
        for kw in re.findall(r"[\u4e00-\u9fa5]{2,6}", title):
            if kw in STOP_WORDS or kw in seen_keys:
                continue
            if any(k in kw for k in ("催化", "利好", "政策", "消息", "预期", "主线", "机会")):
                add(f"kw:{kw}", "keyword", kw, found_stocks[:3], f"盘前关键词 {kw}", pq_ref)

    # 兜底：竞价最强板块
    if top_plate and not any(c["kind"] == "sector" and c["name"] == top_plate for c in catalysts):
        add(f"sector:{top_plate}", "sector", top_plate, [], f"竞价最强板块 {top_plate}", {"part": "竞价", "title": "竞价观察"})
    return catalysts


def grade_catalysts(date: str, catalysts: list[dict], facts: dict, scripts: dict) -> list[dict]:
    pm = facts.get("sectors") or []
    res = facts.get("resonance") or {}
    out = facts.get("outlook") or {}
    lhb = facts.get("lhb") or {}
    auc = facts.get("auction") or {}

    def _texts(items) -> list[str]:
        out_l = []
        for x in items:
            if isinstance(x, dict):
                out_l.append(str(x.get("name", "")))
                out_l.append(str(x.get("direction", "")))
                out_l.append(str(x.get("title", "")))
                out_l.append(str(x.get("text", "")))
                out_l.append(str(x.get("note", "")))
            else:
                out_l.append(str(x))
        return out_l

    pm_names = _texts(pm) + _texts(res.get("directions") or []) + _texts(facts.get("news") or [])
    pm_names += _texts((facts.get("stocks") or {}).values())
    zj_names = _texts(out.get("directions") or []) + [out.get("structure", "")]
    for st in out.get("strategies", []):
        zj_names += _texts(st.get("items") or []) + [str(st.get("risk", "")), str(st.get("tagline", ""))]
    lhb_names = _texts(lhb.get("topNetBuy") or []) + _texts(lhb.get("topNetSell") or []) + \
                _texts(lhb.get("orgBuy") or []) + _texts(lhb.get("orgSell") or []) + \
                _texts(lhb.get("resonance") or []) + _texts(lhb.get("coop") or []) + \
                [str(x) for x in lhb.get("leaders") or []] + [str(x) for x in lhb.get("exits") or []]
    jh_names = _texts(auc.get("limitUpStocks") or []) + _texts(auc.get("limitDownStocks") or []) + \
               _texts((auc.get("day2") or {}).get("stocks") or []) + [auc.get("topPlate", "") or ""]

    for c in catalysts:
        name, stocks_list = c["name"], c["stocks"]
        probe = [name] + stocks_list
        ev = {"pmfp": [], "zjzhw": [], "lhbfp": [], "jhjj": []}
        for p in probe:
            if any(text_contains(x, p) for x in pm_names):
                ev["pmfp"].append(p)
            if any(text_contains(x, p) for x in zj_names):
                ev["zjzhw"].append(p)
            if any(text_contains(x, p) for x in lhb_names):
                ev["lhbfp"].append(p)
            if any(text_contains(x, p) for x in jh_names):
                ev["jhjj"].append(p)
        in_pm = bool(ev["pmfp"])
        in_zj = bool(ev["zjzhw"])
        in_lhb = bool(ev["lhbfp"])
        in_jh = bool(ev["jhjj"])
        if in_pm and in_zj:
            c["grade"] = "A"
        elif in_pm or in_zj or in_lhb or in_jh:
            c["grade"] = "B"
        else:
            c["grade"] = "C"
        c["evidence"] = ev
        # runtime.echoHit：改写前各模块 narration 是否提及
        c["echoHit"] = {
            m: any(text_contains((scripts.get(m) or {}).get("_all_text", ""), p)
                   for p in probe)
            for m in MODULES
        }
    return catalysts


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)

    facts = read_json(data_dir(date) / "facts.json")
    if not facts:
        raise SystemExit("facts.json 缺失，请先运行 build_views.py")

    def seg_text(sec) -> str:
        if isinstance(sec, dict):
            v = sec.get("narration") or sec.get("text") or ""
            return v if isinstance(v, str) else ""
        return ""

    scripts = {}
    for m in MODULES:
        sp = module_data_dir(m, date) / "script.json"
        if sp.exists():
            s = read_json(sp)
            parts = []
            if isinstance(s.get("opening"), dict):
                parts.append(seg_text(s["opening"]))
            for sec in s.get("sections", []) or []:
                parts.append(seg_text(sec))
            closing = s.get("closing")
            if isinstance(closing, dict):
                parts.append(seg_text(closing))
            else:
                parts.append(str(closing or ""))
            s["_all_text"] = "".join(parts)
            scripts[m] = s

    catalysts = extract_catalysts(date, facts, scripts)
    catalysts = grade_catalysts(date, catalysts, facts, scripts)

    grade_counts = {"A": 0, "B": 0, "C": 0}
    for c in catalysts:
        grade_counts[c["grade"]] = grade_counts.get(c["grade"], 0) + 1
    uncovered_a = [c for c in catalysts if c["grade"] == "A" and
                   not any(c["echoHit"].get(m) for m in ("pmfp", "zjzhw", "lhbfp", "jhjj"))]

    links = {"date": date, "generatedAt": now_iso(), "catalysts": catalysts}
    report = {
        "date": date, "generatedAt": now_iso(),
        "catalystCount": len(catalysts),
        "gradeCounts": grade_counts,
        "aCovered": len([c for c in catalysts if c["grade"] == "A"]) - len(uncovered_a),
        "aTotal": grade_counts.get("A", 0),
        "uncoveredA": [c["name"] for c in uncovered_a],
        "echoHit": {
            m: len([c for c in catalysts if c["echoHit"].get(m)]) for m in MODULES
        },
    }
    write_json(data_dir(date) / "links.json", links)
    write_json(data_dir(date) / "links_report.json", report)
    print(f"[links] 催化 {len(catalysts)} 条 | A{grade_counts['A']} B{grade_counts['B']} C{grade_counts['C']} "
          f"| A 未覆盖 {len(uncovered_a)}")
    for c in catalysts[:12]:
        print(f"   {c['grade']} {c['kind']} {c['name']} 股票{len(c['stocks'])} "
              f"ev_pm={len(c['evidence']['pmfp'])} ev_zj={len(c['evidence']['zjzhw'])} "
              f"echo={sum(1 for v in c['echoHit'].values() if v)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
